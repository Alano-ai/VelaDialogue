"""Local voice conversation with streaming playback and configurable interruptions."""
import queue
import tomllib
import threading
import time
from collections import deque
from contextlib import closing

from local_env import base
import settings
from echo_guard import EchoGuard
from providers import chat_for, speech_for
from turn_log import TurnLog
from delivery import Delivery
from voice_turns import FRAME, RATE, STOP_WORDS, Turns, compact, interjection

import numpy as np

clock = time.perf_counter


def voice_options(path=base.parent/"config.toml", selection=None):
    try:
        with path.open("rb") as f:
            config = tomllib.load(f)
    except FileNotFoundError:
        config = {}
    voice = config.get("voice", {})
    if not isinstance(voice, dict) or type(voice.get("interruptions", True)) is not bool:
        raise ValueError("config.toml 中的 voice.interruptions 需要填写 true 或 false")
    size = voice.get("tts_size", "1.7B")
    dynamic = voice.get("dynamic_tone", True)
    if selection:
        size = selection["size"] or size
        if selection["voice"] == "vits":
            dynamic = False
    if type(dynamic) is not bool:
        raise ValueError("voice.dynamic_tone 必须填写 true 或 false")
    style = voice.get("instruct", "")
    if size not in ("0.6B", "1.7B") or not isinstance(style, str) or len(style) > 40:
        raise ValueError("tts_size 可选 0.6B 或 1.7B，instruct 需为 40 字以内的短句")
    return (voice.get("interruptions", True), size,
            style.strip() if size == "1.7B" else "", dynamic and size == "1.7B")


class Playback:
    """Persistent stream. Invalidate pending PCM immediately on a new generation."""
    def __init__(self):
        self.lock = threading.Lock()
        self.reset(0)

    def reset(self, key):
        with self.lock:
            self.key = key
            self.clips = deque()
            self.offset = 0
            self.paused = False
            self.done = False
            self.started = False
            self.events = deque()

    def pause(self, value):
        with self.lock:
            self.paused = value

    def append(self, key, text, pcm):
        with self.lock:
            if key != self.key:
                return False
            if len(self.clips) >= 2:
                return None
            self.clips.append((text, pcm))
            return True

    def finish(self, key):
        with self.lock:
            if key == self.key:
                self.done = True

    def fill(self, out, delay=0):
        out.fill(0)
        with self.lock:
            if self.paused:
                return
            cursor = 0
            while self.clips and cursor < len(out):
                text, pcm = self.clips[0]
                n = min(len(out)-cursor, len(pcm)-self.offset)
                out[cursor:cursor+n] = pcm[self.offset:self.offset+n]
                if not self.started:
                    self.started = True
                    self.events.append(("first", clock()+delay))
                cursor += n
                self.offset += n
                if self.offset == len(pcm):
                    if text:
                        self.events.append(("phrase", text))
                    self.offset = 0
                    self.clips.popleft()
            if self.done and not self.clips:
                self.events.append(("end", None))
                self.done = False

    def drain(self):
        with self.lock:
            pending, self.events = self.events, deque()
            return pending


class Audio:
    """Open devices only after the user starts a call. Prefer the WASAPI default pair."""
    def __init__(self, player, rate, interruptions=True):
        self.echo = EchoGuard(rate) if interruptions else None
        self.player, self.rate = player, rate
        self.q = queue.Queue(32)
        self.mic = self.speaker = None
        self.overrun = False
        self.input_level = self.output_level = 0.

    def start(self):
        import sounddevice as sd
        wasapi = next((h for h in sd.query_hostapis() if h["name"] == "Windows WASAPI"), None)
        configs = []
        if wasapi and min(wasapi["default_input_device"], wasapi["default_output_device"]) >= 0:
            configs.append((wasapi["default_input_device"], wasapi["default_output_device"],
                            sd.WasapiSettings(auto_convert=True)))
        configs.append((None, None, None))
        for mic, out, settings in configs:
            options = dict(channels=1, dtype="float32", latency="low", extra_settings=settings)
            try:
                self.speaker = sd.OutputStream(device=out, samplerate=self.rate, callback=self.play,
                                               blocksize=round(self.rate*.01), **options)
                self.mic = sd.InputStream(device=mic, samplerate=RATE, blocksize=FRAME,
                                          callback=self.capture, **options)
                self.speaker.start()
                self.mic.start()
                return
            except Exception:
                self.close()
                if settings is None:
                    raise

    def capture(self, data, frames, timing, status):
        try:
            reference = self.echo.snapshot() if self.echo is not None else None
            self.q.put_nowait((data[:, 0].copy(), reference))
        except queue.Full:
            self.overrun = True

    def play(self, data, frames, timing, status):
        self.player.fill(data[:, 0], max(0, timing.outputBufferDacTime-timing.currentTime))
        self.output_level = float(np.max(np.abs(data)))
        if self.echo is not None:
            self.echo.reference(data[:, 0])

    def close(self):
        for stream in (self.mic, self.speaker):
            if stream:
                stream.close()
        self.mic = self.speaker = None


def answer(chat, history, question, cancelled, delivery=None):
    delivery = delivery or Delivery(None, False)
    return chat.reply(history, question, cancelled, prompt=delivery.prompt,
                      splitter=delivery.split)


class VoiceSession:
    journal = None
    draft = None

    def __init__(self):
        self.selection = settings.selected()
        self.interruptions, self.tts_size, self.instruct, self.dynamic = voice_options(selection=self.selection)
        self.bus = queue.SimpleQueue()
        self.requests = queue.SimpleQueue()
        self.player = Playback()
        self.chat = chat_for(self.selection)
        self.closed = threading.Event()
        self.epoch = 0
        self.audio = None
        self.history = []
        self.busy = False
        self.mute_until = 0
        self.journal = TurnLog(base.parent/"private"/"conversations.json",
                               lambda reason: self.emit("log_error", reason))
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def emit(self, kind, data=""):
        self.bus.put((kind, data))

    def run(self):
        try:
            self.emit("state", "loading")
            absent = settings.missing(self.selection)
            if absent:
                raise FileNotFoundError("缺少模型或运行文件，请先运行安装脚本或 Models.cmd。\n" + "\n".join(absent[:4]))
            self.chat.load()
            if self.closed.is_set():
                return
            self.voice, vad, ear = speech_for(self.selection, self.tts_size, self.instruct)
            self.turns = Turns(vad, ear)
            self.rate = self.voice.rate
            self.turns.ear.transcribe(self.voice.render("你好，今天过得怎么样？"), self.rate)
            if self.closed.is_set():
                return
            self.emit("state", "loading")
            warmup = list(answer(self.chat, [], "请只回答好", self.closed.is_set,
                                 Delivery(self.instruct, self.dynamic)))
            if not warmup and not self.closed.is_set():
                raise RuntimeError("对话模型预热未返回可朗读的文本，请检查模型 ID、思考模式与流式输出。")
            self.emit("ready")
            while not self.closed.is_set():
                request = self.requests.get()
                if request is None:
                    break
                key, history, question = request
                try:
                    self.generate(key, history, question)
                except Exception as exc:
                    if key == self.epoch:
                        self.emit("failed", (key, str(exc)))
        except Exception as exc:
            self.emit("fatal", str(exc))
        finally:
            self.chat.close()

    def generate(self, key, history, question):
        def cancelled():
            return key != self.epoch or self.closed.is_set()

        if cancelled():
            return
        produced = False
        def enqueue(pcm, completed):
            nonlocal produced
            while not cancelled():
                accepted = self.player.append(key, completed, pcm)
                if accepted is not None:
                    produced = produced or accepted
                    return
                time.sleep(.005)

        # A tag alone or a rejected metadata block cannot be spoken. Retry
        # once without style selection, but never replay an audible answer.
        for attempt in range(2):
            if cancelled():
                return
            delivery = Delivery(self.instruct, self.dynamic and attempt == 0)
            with closing(answer(self.chat, history, question, cancelled, delivery)) as chunks:
                for text in chunks:
                    if cancelled():
                        return
                    self.voice.stream(text, enqueue, cancelled, instruct=delivery.instruction)
            if produced:
                break
        if not produced and not cancelled():
            self.voice.stream("抱歉，刚才没组织好这句话。", enqueue, cancelled)
        self.player.finish(key)

    def start(self):
        self.turns.reset()
        audio = Audio(self.player, self.rate, self.interruptions)
        audio.start()
        self.audio = audio
        self.emit("state", "listen")

    def disconnect(self):
        if self.audio:
            self.audio.close()
            self.audio = None
        self.cancel()
        self.history.clear()
        self.question = self.spoken = ''
        if hasattr(self, "turns"):
            self.turns.reset()

    def invalidate(self):
        self.epoch += 1
        self.player.reset(self.epoch)
        abort = getattr(getattr(self, "chat", None), "cancel_pending", None)
        if abort:
            abort()

    def cancel(self, status="interrupted"):
        if self.draft is not None:
            self.turns.reset()
            self.draft = None
        self.invalidate()
        if self.busy:
            self.remember(status)
        self.busy = False
        self.mute_until = clock() + .18 if self.audio and not self.interruptions else 0

    def remember(self, status="complete"):
        if self.journal is not None:
            self.journal.record(self.question, self.spoken, status)
        if self.spoken:
            self.history.extend([dict(role="user", content=self.question),
                                 dict(role="assistant", content=self.spoken)])
            self.history = self.history[-8:]

    def onset(self):
        if self.busy and not self.interruptions:
            return
        if self.busy:
            self.player.pause(True)
        self.emit("state", "listen")

    def prepare(self, text):
        """Only tick() may commit. The worker cannot unpause a draft."""
        if self.busy or self.draft or not isinstance(text, str) or compact(text) in STOP_WORDS:
            return
        self.epoch += 1
        self.player.reset(self.epoch)
        self.player.pause(True)
        self.draft = text
        self.sent = clock()
        self.requests.put((self.epoch, list(self.history), text))

    def discard_draft(self):
        if self.draft is not None:
            self.invalidate()
            self.draft = None

    def heard(self, text):
        if self.busy and not self.interruptions:
            return
        prepared = self.draft is not None and self.draft == text
        if not prepared:
            self.discard_draft()
        if not compact(text) or (self.busy and interjection(text)):
            self.player.pause(False)
            self.emit("state", "speak" if self.busy else "listen")
            return
        if not prepared:
            self.cancel()
        if compact(text) in STOP_WORDS:
            self.emit("state", "listen")
            return
        self.busy = True
        self.spoken = ""
        self.question = text
        self.emit("state", "think")
        if prepared:
            self.draft = None
            self.player.pause(False)
        else:
            self.sent = clock()
            self.requests.put((self.epoch, list(self.history), text))

    def tick(self):
        """Called by the UI. Audio callbacks stay live during brief ASR work."""
        if not self.audio:
            return
        if not self.audio.mic.active or not self.audio.speaker.active:
            raise RuntimeError("音频设备已断开，请重新连接")
        for kind, value in self.player.drain():
            if kind == "first":
                self.emit("latency", max(0, round(1000*(value-self.sent))))
                self.emit("state", "speak")
            elif kind == "phrase":
                self.spoken += value
            elif kind == "end":
                self.remember()
                self.busy = False
                self.mute_until = 0 if self.interruptions else clock()+.22
                self.emit("state", "listen")
        if self.audio.overrun:
            self.audio.overrun = False
            self.discard_draft()
            self.turns.reset()
            self.player.pause(False)
            self.emit("state", "overrun")
        while True:
            try:
                frame, reference = self.audio.q.get_nowait()
            except queue.Empty:
                break
            if not self.interruptions and (self.busy or clock() < self.mute_until):
                continue
            echo = self.audio.echo if self.interruptions else None
            if echo is not None:
                frame = echo.filter(frame, reference)
            self.audio.input_level = float(np.max(np.abs(frame)))
            confirm = 2
            if self.busy and self.audio.input_level < .065 and not (echo and echo.near):
                if echo and echo.recent:
                    confirm = 4
                elif self.audio.input_level < .035:
                    confirm = 3
            text = self.turns.feed(frame, self.onset, confirm=confirm, during_reply=self.busy,
                                   playback_match=bool(echo and echo.leak),
                                   defer=self.draft is not None)
            if text is not None:
                self.heard(text)
            elif self.draft is not None and self.turns.preview is None:
                # Speech resumed. Turns retains the audio on both sides of the pause.
                self.discard_draft()
        # Keep listening right up to the first available PCM. Drain queued
        # capture frames before allowing the speaker to open, even after ASR.
        if self.draft is not None and self.player.clips:
            text = self.turns.take_ready()
            if text is not None:
                self.heard(text)
        # Catch up on frames captured during ASR before spending GPU time.
        if not self.busy and self.draft is None:
            self.prepare(self.turns.candidate)

    def close(self):
        self.closed.set()
        self.disconnect()
        self.requests.put(None)
        self.chat.close()
        self.journal.close()
        self.thread.join(2)
