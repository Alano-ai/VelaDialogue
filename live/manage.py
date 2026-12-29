"""Choose local backends without touching the microphone or running session."""
import argparse
from dataclasses import asdict
import http.client
import json
import os
import subprocess
import sys

import local_env
import settings as cfg
from compat import model_ids
from context import notes_at, save_notes
from preferences import HISTORY, MEMORY, PREFERENCES, Preferences, write_json
from turn_log import history_at


def check(s):
    cfg.validate(s)
    absent = cfg.missing(s)
    if absent:
        raise ValueError("还缺少以下文件，请先完成部署。\n" + "\n".join(absent[:6]))
    if s["voice"] == "serena":
        import importlib.util
        bundled = local_env.legacy and (local_env.tools/"qwen-voice/qwen_tts").is_dir()
        if not (bundled or importlib.util.find_spec("qwen_tts")):
            raise ValueError("请运行 Setup.cmd --serena 安装 CUDA 语音依赖。")


SECTIONS = ("models", "audio", "conversation", "appearance", "privacy", "history", "memory")


def executable():
    for folder in ("dist", "orb/target/release", ".tools/orb-rust/target/release"):
        file = cfg.ROOT / folder / "vela-settings.exe"
        if file.is_file():
            return file
    raise FileNotFoundError("请运行 Build-Orb.cmd 构建 Rust 设置窗口。")


def stamp(path):
    try:
        stat = path.stat()
        return [stat.st_mtime_ns, stat.st_size]
    except FileNotFoundError:
        return None


def revision(paths):
    return [stamp(p) for p in paths]


class Backend:
    """Narrow IPC actions. The UI never needs API keys, arbitrary reads or a network."""
    def __init__(self, section="models"):
        self.section = section
        self.paths = [cfg.SELECTION, PREFERENCES]
        self.last = revision(self.paths)
        self.history_revision = self.memory_revision = "unread"
        self.invalid = set()
        try:
            self.selection = cfg.selected(cfg.SELECTION, environment=False)
        except (ValueError, OSError):
            self.selection = cfg.preset("starter")
            self.invalid.add("模型")
        try:
            self.prefs = Preferences.load(PREFERENCES)
        except (ValueError, OSError):
            self.prefs = Preferences()
            self.invalid.add("偏好")

    def initial(self):
        notices = []
        if self.invalid:
            notices.append("、".join(sorted(self.invalid)) + "设置无法读取，保存会替换异常配置。")
        if os.getenv("VELA_PROFILE"):
            notices.append("VELA_PROFILE 会覆盖已保存的模型。")
        return dict(kind="init", section=self.section, selection=self.selection,
                    prefs=asdict(self.prefs), root=str(cfg.library()),
                    presets={name: cfg.preset(name) for name in ("starter", "qwen4")},
                    notice=" ".join(notices))

    def save(self, request):
        model = cfg.validate(request["selection"])
        prefs = Preferences.parse(request["prefs"])
        model_dirty = model != self.selection or "模型" in self.invalid
        prefs_dirty = self.prefs != prefs or "偏好" in self.invalid
        if model_dirty:
            check(model)
        if self.last != revision(self.paths):
            raise ValueError("设置已由其他窗口更新，请重新打开后再保存。")
        # Never overwrite a model selection just to edit appearance. Each file
        # is atomic. Preserve actual progress if the second disk write fails.
        if model_dirty:
            cfg.save(model, cfg.SELECTION)
            self.selection = model
            self.invalid.discard("模型")
            self.last = revision(self.paths)
        if prefs_dirty:
            try:
                prefs.save(PREFERENCES)
            except OSError as exc:
                if model_dirty:
                    raise ValueError("模型选择已保存，其他偏好保存失败。请检查目录写入权限后重试。") from exc
                raise
            self.prefs = prefs
            self.invalid.discard("偏好")
            self.last = revision(self.paths)
        return dict(kind="saved", info="设置已保存。通话中修改的设置会在挂断后应用。")

    def request(self, data):
        if not isinstance(data, dict):
            raise ValueError("设置请求格式不正确。")
        action = data["action"]
        if action == "list":
            ids = model_ids(data["url"].strip())
            if not ids:
                raise ValueError("本机服务没有返回模型 ID，请手动输入。")
            return dict(kind="list", models=ids)
        if action == "devices":
            from native_audio import devices
            return dict(kind=action, devices=devices())
        if action == "check":
            check(data["selection"])
            return dict(kind="checked", info="已找到所选模型需要的文件。")
        if action == "save":
            return self.save(data)
        if action == "history":
            current = stamp(HISTORY)
            rows = history_at(HISTORY)[-500:][::-1]
            self.history_revision = current
            return dict(kind=action, rows=rows)
        if action == "memory":
            current = stamp(MEMORY)
            notes = notes_at(MEMORY)
            self.memory_revision = current
            return dict(kind=action, notes=notes)
        if action in ("clear_history", "save_memory"):
            from voice_app import single_instance
            with single_instance(cfg.TOOLS / "call.lock") as owner:
                if not owner:
                    raise ValueError("请挂断通话后再修改记录或记忆。")
                if action == "clear_history":
                    if data.get("confirmed") is not True:
                        raise ValueError("请再次确认清空操作。")
                    if self.history_revision != stamp(HISTORY):
                        raise ValueError("记录有变化，请刷新并重新确认。")
                    write_json(HISTORY, [])
                    self.history_revision = stamp(HISTORY)
                    return dict(kind="history", rows=[], info="会话记录已清空。")
                if self.memory_revision != stamp(MEMORY):
                    raise ValueError("记忆有变化，请刷新并重新编辑。")
                notes = data["notes"]
                save_notes(notes, MEMORY)
                self.memory_revision = stamp(MEMORY)
                return dict(kind="memory", notes=notes_at(MEMORY), info="长期记忆已保存。")
        raise ValueError("不支持的设置操作。")

    def dispatch(self, line):
        try:
            return self.request(json.loads(line))
        except (ValueError, TypeError, KeyError, OSError, RuntimeError, AttributeError,
                http.client.HTTPException) as exc:
            return dict(kind="error", message=str(exc)[:900])


def bridge(section):
    backend = Backend(section)
    with subprocess.Popen([executable()], cwd=cfg.ROOT, text=True, encoding="utf-8",
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=1,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as ui:
        def send(message):
            ui.stdin.write(json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n")
            ui.stdin.flush()

        try:
            send(backend.initial())
            for line in ui.stdout:
                send(backend.dispatch(line))
        except BrokenPipeError:
            pass
        finally:
            ui.stdin.close()
        if ui.wait() != 0:
            raise RuntimeError("原生设置窗口未能正常启动，请检查 dist 目录并重新构建。")


def dialog(section):
    from voice_app import single_instance
    with single_instance(cfg.TOOLS/"settings.lock") as owner:
        if owner:
            bridge(section)
        else:
            import ctypes
            from ctypes import wintypes
            user = ctypes.windll.user32
            user.FindWindowW.restype = wintypes.HWND
            hwnd = user.FindWindowW(None, "VelaDialogue · 设置")
            if hwnd:
                user.ShowWindow(wintypes.HWND(hwnd), 9)
                user.SetForegroundWindow(wintypes.HWND(hwnd))



def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["doctor", "use", "list", "probe", "gui"], nargs="?", default="gui")
    parser.add_argument("name", nargs="?")
    parser.add_argument("--section", choices=SECTIONS, default="models")
    args = parser.parse_args()
    if args.action == "gui":
        dialog(args.section)
        return
    if args.action == "list":
        print(*model_ids(args.name or cfg.selected()["url"]), sep="\n")
        return
    if args.action == "use":
        s = cfg.preset(args.name)
        check(s)
        cfg.save(s)
        print("Saved for next launch:", args.name)
        return
    s = cfg.selected()
    print("Library:", cfg.library())
    print("Selection:", s["chat"], s["asr"], s["voice"])
    check(s)
    print("Required files found.")
    if args.action == "probe":
        from bench_voice import main as replay
        replay(1, native=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        if sys.stderr is None and os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, str(exc)[:800], "VelaDialogue", 0x10)
        sys.exit(str(exc))
