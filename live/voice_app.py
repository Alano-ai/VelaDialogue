"""Windows session owner and private desktop IPC. The renderer never receives audio."""
import ctypes
from ctypes import wintypes
from contextlib import closing, contextmanager
import json
import math
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]


def executable():
    for path in (ROOT / "dist/Vela-Orb.exe", ROOT / "orb/target/release/vela-orb.exe"):
        if path.is_file():
            return path
    raise FileNotFoundError("未找到 Rust 语音球，请在项目根目录运行 Build-Orb.cmd。")


@contextmanager
def single_instance(path):
    """Keep the probe's lock file alive exactly as long as the session owner."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    # DELETE access, no sharing, OPEN_ALWAYS, FILE_FLAG_DELETE_ON_CLOSE.
    handle = create(str(path), 0x10000, 0, None, 4, 0x04000000, None)
    if handle == wintypes.HANDLE(-1).value:
        error = ctypes.get_last_error()
        if error not in (5, 32) or not path.exists():
            raise ctypes.WinError(error)
        yield False
        return
    try:
        yield True
    finally:
        kernel.CloseHandle(wintypes.HANDLE(handle))


def activate():
    user = ctypes.windll.user32
    user.FindWindowW.restype = wintypes.HWND
    for _ in range(25):
        handle = user.FindWindowW("VelaDialogueOrbLive", None)
        if handle:
            hwnd = wintypes.HWND(handle)
            if user.IsIconic(hwnd):
                user.ShowWindow(hwnd, 9)  # SW_RESTORE
            user.SetForegroundWindow(hwnd)
            return
        time.sleep(.08)
    raise RuntimeError("语音会话正在启动或退出，请稍后重试。")


class Controller:
    """Only a successful user-started call may be retried after device loss."""
    backoff = (.35, 1., 2.5)

    def __init__(self, session, call_guard=None):
        self.call_guard = call_guard
        self.active_guard = None
        self.session = session
        self.mode = "loading"
        self.ready = False
        self.error_until = 0.
        self.retry_at = None
        self.retries = 0
        self.status = "准备启动"
        self.caption = ""
        self.caption_until = 0.
        self.error = ""

    def fault(self, reason="请检查音频设备"):
        self.error_until = time.monotonic() + 3.
        self.error = reason

    def command(self, command):
        s = self.session
        if not self.ready:
            return
        if command == "hangup" and (s.audio is not None or self.retry_at is not None):
            self._hangup()
        elif (command == "start" and s.audio is None and self.retry_at is None
              and time.monotonic() >= self.error_until):
            try:
                if self.call_guard:
                    guard = self.call_guard()
                    if not guard.__enter__():
                        guard.__exit__(None, None, None)
                        self.fault("正在修改记录，请稍后再试")
                        return
                    self.active_guard = guard
                s.start()
                self.mode = "listen"
            except Exception:
                self.release_guard()
                self.fault("音频设备打开失败，请检查麦克风、扬声器和设备选择")
        elif command == "interrupt" and s.interruptions and s.audio is not None:
            if s.busy or s.draft is not None or getattr(s.turns, "frames", None):
                s.cancel()
                s.turns.reset()
                self.mode = "listen"
                self.caption = ""

    def release_guard(self):
        if self.active_guard is not None:
            self.active_guard.__exit__(None, None, None)
            self.active_guard = None

    def _hangup(self):
        self.retry_at = None
        self.retries = 0
        self.mode = "idle"
        self.caption = self.status = ""
        self.error_until = 0.
        try:
            try:
                self.session.disconnect()
            finally:
                if self.session.journal is not None:
                    self.session.journal.flush()
        finally:
            self.release_guard()

    def _lost(self):
        s = self.session
        if s.audio is not None and s.prefs.recover and self.retries < len(self.backoff):
            s.release_device()
            self.caption = ""
            self._retry_later()
        else:
            self._hangup()
            self.fault("设备断开，通话已结束")

    def _retry_later(self):
        if self.retries >= len(self.backoff):
            self._hangup()
            self.fault("未能重新连接设备，通话已结束")
            return
        self.mode = "recover"
        self.retry_at = time.monotonic() + self.backoff[self.retries]
        self.retries += 1
        self.error_until = 0.
        self.status = f"设备断开，正在重连 {self.retries}/{len(self.backoff)}"

    def tick(self):
        from audio_stream import DeviceLost
        s = self.session
        if self.retry_at is not None and time.monotonic() >= self.retry_at:
            try:
                s.start()
            except Exception:
                self._retry_later()
            else:
                self.retry_at = None
                self.mode = "listen"
                self.status = ""
                self.stable_after = time.monotonic() + 5
        if s.audio is not None and self.retries and time.monotonic() > self.stable_after:
            self.retries = 0
        try:
            s.tick()
        except DeviceLost:
            self._lost()
        except Exception:
            self._hangup()
            self.fault("处理语音时出错，通话已结束")
        while True:
            try:
                kind, value = s.bus.get_nowait()
            except queue.Empty:
                break
            if kind == "ready":
                self.ready = True
                self.mode = "idle"
                self.status = ""
            elif kind == "progress" and not self.ready:
                self.status = value
            elif kind == "state" and s.audio is not None:
                if value == "overrun":
                    self.mode = "speak" if s.busy else "listen"
                    self.fault("录音出现间断，请再说一次")
                elif value in ("listen", "think", "speak"):
                    self.mode = value
            elif kind == "caption" and s.audio is not None and s.prefs.captions:
                self.caption = f"{value[0]}  {value[1][-110:]}"
                self.caption_until = time.monotonic() + 6
            elif kind == "failed" and value[0] == s.epoch:
                if s.handle_failure():
                    self.mode = "listen" if s.audio else "idle"
                    self.fault("这次回复没有完成，可以继续说话")
            elif kind == "fatal":
                raise RuntimeError(f"加载失败，请用 Models.cmd 检查模型。\n{value}")
            elif kind == "log_error":
                self.fault("本地记录读写失败，原文件已保留")

    def panel(self):
        s, now = self.session, time.monotonic()
        if self.caption and now >= self.caption_until:
            self.caption = ""
        result = {"status": self.error if now < self.error_until else self.status,
                  "caption": self.caption if s.prefs.captions else ""}
        if s.prefs.metrics:
            result["metrics"] = s.timing.snapshot() if s.timing else {}
            result["backend"] = getattr(s.audio, "backend", "")
        return result

    def snapshot(self):
        audio = self.session.audio
        if time.monotonic() < self.error_until:
            return ("error-open" if audio is not None else "error", 0)
        level = 0.
        if audio is not None:
            if self.mode == "listen":
                level = audio.input_level * 4
            elif self.mode == "speak":
                level = audio.output_level * 1.8
        return self.mode, round(1000 * math.sqrt(min(1., max(0., level))))


class Orb:
    """One pair of private inherited pipes. EOF in either direction ends the call."""
    def __init__(self, binary):
        self.events = queue.SimpleQueue()
        self.closed = threading.Event()
        self.settings_process = None
        self.process = subprocess.Popen(
            [binary, "--live"], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1,
            creationflags=subprocess.CREATE_NO_WINDOW)
        self.reader = threading.Thread(target=self.read, name="orb-controls", daemon=True)
        self.reader.start()

    def read(self):
        try:
            for line in self.process.stdout:
                self.events.put(line.strip())
        finally:
            self.closed.set()
            self.events.put("closed")

    def wait_open(self):
        try:
            if self.events.get(timeout=30) == "opened":
                return
        except queue.Empty:
            pass
        raise RuntimeError("Rust 语音球未就绪，请检查显卡是否支持 Vulkan 或 Direct3D 12，或重新运行 Build-Orb.cmd。")

    def open_settings(self, section):
        if section not in ("models", "audio", "conversation", "appearance", "privacy", "history", "memory"):
            return
        self.settings_process = subprocess.Popen(
            [sys.executable, "-B", "-X", "utf8", str(ROOT/"live/manage.py"), "gui", "--section", section],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW)

    def serve(self, controller):
        from preferences import POSITION, PREFERENCES, write_json, Preferences
        import settings
        from dataclasses import asdict
        from manage import revision
        session = controller.session
        previous, next_level, next_panel, next_config = None, 0., 0., 0.
        paths = [settings.SELECTION, PREFERENCES]
        stamps = None
        panel = None
        display = {"size", "opacity", "color", "idle_fps", "metrics", "captions", "position", "topmost", "hotkey"}

        def message(command, body):
            self.process.stdin.write(command+" "+json.dumps(body,ensure_ascii=False,allow_nan=False)+"\n")

        def refresh(*, before_call=False):
            # The idle timer is only for UI responsiveness. A new call must
            # honor a just-saved privacy, model or device selection even if
            # a matching timestamp was observed before this session loaded.
            nonlocal stamps
            try:
                current = revision(paths)
                if not before_call and stamps == current:
                    return "ok"
                prefs = Preferences.load()
                new_selection = settings.selected()
                if revision(paths) != current:
                    raise ValueError("设置在读取期间发生变化")
            except (ValueError, OSError):
                if before_call:
                    controller.fault("无法读取最新设置，未接通。请检查设置后重试")
                elif stamps is not None:
                    controller.fault("读取新设置失败，请检查后再接通")
                return "invalid"
            stamps = current
            if new_selection == session.selection and prefs == session.prefs:
                return "ok"
            old, new = asdict(session.prefs), asdict(prefs)
            if (new_selection != session.selection or
                    any(old[k] != new[k] for k in old if k not in display)):
                self.process.stdin.write("loading 0\n")
                message("panel", {"status": "重新应用设置，待机后可接通", "caption": ""})
                return "reload"
            session.prefs = prefs
            options = prefs.window()
            options.pop("position", None)
            message("config", options)
            return "ok"

        message("config", session.prefs.window())
        while not self.closed.is_set():
            controller.tick()
            state = controller.snapshot()
            now = time.monotonic()
            if now >= next_config and controller.ready and state[0] == "idle":
                next_config = now + .4
                if refresh() == "reload":
                    return "reload"
            if now >= next_panel or not previous or previous[0] != state[0]:
                next_panel = now + .12
                data = controller.panel()
                if panel != data:
                    message("panel", data)
                    panel = data
            if previous is None or previous[0] != state[0] or (previous != state and now >= next_level):
                try:
                    self.process.stdin.write(f"{state[0]} {state[1]}\n")
                except BrokenPipeError:
                    break
                previous, next_level = state, now + .032
            try:
                action = self.events.get(timeout=.010 if controller.session.audio else .040)
            except queue.Empty:
                continue
            if action == "closed" or self.closed.is_set():
                break
            if action.startswith("settings "):
                try:
                    self.open_settings(action[9:])
                except OSError:
                    controller.fault("未能启动设置窗口")
            elif action.startswith("move ") and session.prefs.position:
                try:
                    point = list(map(int, action.split()[1:]))
                    if len(point) == 2 and all(abs(v) <= 100000 for v in point):
                        write_json(POSITION, point)
                except (ValueError, OSError):
                    controller.fault("窗口位置未保存")
            else:
                if (action == "start" and controller.ready and session.audio is None
                        and controller.retry_at is None):
                    refreshed = refresh(before_call=True)
                    if refreshed == "reload":
                        return "reload"
                    if refreshed != "ok":
                        continue
                controller.command(action)

    def close(self):
        try:
            self.process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            self.process.wait()
        self.reader.join()
        self.process.stdout.close()


def run_session(orb):
    # Delay heavy imports and model loading until a usable window exists.
    orb.wait_open()
    from voice_session import VoiceSession
    while not orb.closed.is_set():
        session = VoiceSession()
        controller = Controller(session, lambda: single_instance(ROOT/".tools/call.lock"))
        try:
            if orb.serve(controller) != "reload":
                break
        except BrokenPipeError:
            if not orb.closed.is_set():
                raise
            break
        finally:
            try:
                session.close()
            finally:
                controller.release_guard()
        # GPU generators and their callbacks can refer to each other. Reclaim
        # these cycles before creating a different model in the same process.
        del session, controller
        import gc
        gc.collect()
        if "torch" in sys.modules:
            sys.modules["torch"].cuda.empty_cache()


def main():
    with single_instance(ROOT / ".tools/dialogue.lock") as owner:
        if not owner:
            activate()
            return
        with closing(Orb(executable())) as orb:
            run_session(orb)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(None, str(exc)[:1000], "VelaDialogue", 0x10)
        sys.exit(1)
