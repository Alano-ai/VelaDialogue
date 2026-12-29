"""Local voice conversation with streaming playback and configurable interruptions."""
import queue
import tomllib
import threading
import time
from contextlib import closing, ExitStack

from local_env import base
import settings
from audio_stream import Audio, Playback, DeviceLost
from arithmetic import calculate
from context import Context, is_reply
from anticipation import Anticipation
from metrics import Timings
from preferences import Preferences, HISTORY
from recognition import Recognition
from serena import grouped_clauses
from providers import chat_for, speech_for
from turn_log import TurnLog
from delivery import Delivery
from voice_turns import STEP, STOP_WORDS, Turns, compact, interjection

import numpy as np

clock = time.perf_counter


def voice_options(path=base.parent/"config.toml", selection=None):
    try:
        with path.open("rb") as f:
            config = tomllib.loads(f.read().decode("utf-8-sig"))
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


def answer(chat, history, question, cancelled, delivery=None):
    delivery = delivery or Delivery(None, False)
    return chat.reply(history, question, cancelled, prompt=delivery.prompt,
                      splitter=delivery.split)


class VoiceSession:
    journal = None
    draft = None
    recognition = None

    timing = context = None
    prefs = Preferences()
    local_action = False
    calculations = True
    last_tail = None
    anticipation = None
    provisional = False
    draft_count = 0
    draft_failed = False
    feedback_pcm = None
    feedback_active = False
    feedback_at = -100.

    def __init__(self, prefs=None):
        self.prefs = prefs if prefs is not None else Preferences.load()
        self.selection = settings.selected()
        self.interruptions, self.tts_size, self.instruct, self.dynamic = voice_options(selection=self.selection)
        self.interruptions = self.prefs.override("interruptions", self.interruptions)
        self.dynamic = (self.selection["voice"] == "serena" and self.tts_size == "1.7B"
                        and self.prefs.override("dynamic_tone", self.dynamic))
        self.bus = queue.SimpleQueue()
        self.requests = queue.SimpleQueue()
        self.player = Playback()
        self.chat = chat_for(self.selection)
        external = self.selection["chat"] == "api" or getattr(self.chat, "external", False)
        self.context = Context(self.prefs, external=external)
        if self.prefs.anticipate and not external and self.selection["asr"] == "sensevoice":
            self.anticipation = Anticipation()
        self.chat.private_mode = self.prefs.private_mode
        self.closed = threading.Event()
        self.epoch = 0
        self.audio = None
        self.history = []
        self.busy = False
        self.mute_until = 0
        if self.prefs.keep:
            self.journal = TurnLog(HISTORY, lambda reason: self.emit("log_error", reason),
                                   limit=self.prefs.keep)
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def emit(self, kind, data=""):
        self.bus.put((kind, data))

    def run(self):
        try:
            self.emit("progress", "检查模型文件")
            absent = settings.missing(self.selection)
            if absent:
                raise FileNotFoundError("缺少模型或运行文件，请先运行安装脚本或 Models.cmd。\n" + "\n".join(absent[:4]))
            self.emit("progress", "加载对话模型")
            self.chat.load()
            if self.closed.is_set():
                return
            self.emit("progress", "加载语音识别与合成")
            self.voice, vad, ear = speech_for(self.selection, self.tts_size, self.instruct, self.prefs)
            self.emit("progress", "预热语音模型")
            self.rate = self.voice.rate
            ear.transcribe(self.voice.render("你好，今天过得怎么样？"), self.rate)
            if self.closed.is_set():
                return
            if self.prefs.feedback and self.interruptions:
                # Cache only a short, quiet acknowledgement. Never use a recorded voice.
                ack = self.voice.render("嗯。")
                idx = np.flatnonzero(abs(ack) > .01)
                if len(idx):
                    ack = ack[max(0, idx[0]-int(.025*self.rate)):idx[-1]+int(.05*self.rate)]
                    if .06*self.rate <= len(ack) <= .8*self.rate:
                        self.feedback_pcm = ack * np.float32(.42)
            self.emit("progress", "预热对话模型")
            warmup = list(answer(self.chat, [], "请只回答好", self.closed.is_set,
                                 Delivery(self.instruct, self.dynamic)))
            if not warmup and not self.closed.is_set():
                raise RuntimeError("对话模型预热未返回可朗读的文本，请检查模型 ID、思考模式与流式输出。")
            if self.closed.is_set():
                return
            self.recognition = Recognition(ear)
            self.turns = Turns(vad, ear, self.recognition, patience=self.prefs.patience)
            self.emit("ready")
            while not self.closed.is_set():
                request = self.requests.get()
                if request is None:
                    break
                key = request[0]
                try:
                    self.generate(*request)
                except Exception as exc:
                    if key == self.epoch:
                        self.emit("failed", (key, str(exc)))
                finally:
                    # Do not keep a transcript and note snapshot across idle calls.
                    del request
        except Exception as exc:
            self.emit("fatal", str(exc))
        finally:
            if self.recognition:
                self.recognition.close()
            self.chat.close()

    def generate(self, key, history, question, extra="", local=None, timing=None):
        def cancelled():
            return key != self.epoch or self.closed.is_set()

        if cancelled():
            return
        produced = False
        waiting = 0.
        streaming = getattr(self.voice, "device", "") == "torch-cuda"

        def enqueue(pcm, completed):
            nonlocal produced, waiting
            while not cancelled():
                accepted = self.player.append(key, completed, pcm)
                if accepted is not None:
                    if timing and accepted:
                        if timing.pcm is None:
                            timing.pcm = clock()
                            if self.prefs.metrics and streaming:
                                import torch
                                free, total = torch.cuda.mem_get_info()
                                timing.vram_mb = (total-free)//(1024*1024)
                        timing.samples += len(pcm)
                    produced = produced or accepted
                    return
                blocked = clock()
                time.sleep(.005)
                waiting += clock() - blocked

        def speak(text, instruction=None):
            if timing and timing.clause is None:
                timing.clause = clock()
            begin, blocked = clock(), waiting
            options = {"opening": not produced and local is None} if streaming else {}
            self.voice.stream(text, enqueue, cancelled, instruct=instruction, **options)
            if timing:
                # Exclude time spent waiting for space in the playback queue.
                timing.synthesis += max(0., clock() - begin - (waiting - blocked))
                timing.synthesized = timing.samples

        if local:
            speak(local)
            self.player.finish(key)
            return
        # A tag alone or a rejected metadata block cannot be spoken. Retry
        # once without style selection, but never replay an audible answer.
        for attempt in range(2):
            if cancelled():
                return
            delivery = Delivery(self.instruct, self.dynamic and attempt == 0, question=question)
            delivery.prompt += extra
            delivery.timing = timing
            if timing:
                self.chat.timing = timing
            with closing(answer(self.chat, history, question, cancelled, delivery)) as chunks:
                for text in grouped_clauses(chunks) if streaming else chunks:
                    if cancelled():
                        return
                    if timing:
                        timing.tone = delivery.name
                    speak(text, delivery.instruction)
            if produced:
                break
        if not produced and not cancelled():
            speak("抱歉，刚才没组织好这句话。")
        self.player.finish(key)

    def start(self):
        self.turns.reset()
        self.draft_failed = False
        self.draft_count = 0
        self.mute_until = 0
        audio = Audio(self.player, self.rate, self.interruptions, self.prefs)
        try:
            audio.start()
            if audio.native is not None:
                audio.native.reset(self.epoch)
                self.player = audio.native
        except Exception:
            audio.close()
            raise
        self.audio = audio
        self.emit("state", "listen")

    def release_device(self):
        try:
            self.cancel()
        finally:
            # A failure while settling the last phrase must not leave a mic open.
            device, self.audio = self.audio, None
            try:
                if device is not None:
                    self.player = Playback()
                    self.player.reset(self.epoch)
                    device.close()
            finally:
                if hasattr(self, "turns"):
                    self.turns.reset()

    def disconnect(self):
        try:
            self.release_device()
        finally:
            self._clear_call()

    def _clear_call(self):
        self.busy = self.provisional = self.feedback_active = False
        self.draft = None
        # Queued drafts are already invalidated. Release them even while a
        # cancelled model is finishing its last inference step.
        if hasattr(self, "requests"):
            while True:
                try:
                    if self.requests.get_nowait() is None:
                        self.requests.put(None)
                        break
                except queue.Empty:
                    break
        self.history.clear()
        self.question = self.spoken = ''
        self.timing = self.last_tail = None
        self.feedback_at = -100.
        if self.context:
            self.context.reset()
        if hasattr(self, "turns"):
            self.turns.policy.clear()
            self.turns.noise = .001

    def invalidate(self):
        self.feedback_active = self.provisional = False
        self.epoch += 1
        pending = self.player.reset(self.epoch)
        abort = getattr(getattr(self, "chat", None), "cancel_pending", None)
        if abort:
            abort()
        return pending

    def cancel(self, status="interrupted"):
        if self.anticipation:
            self.anticipation.reset()
        if self.draft is not None:
            self.turns.reset()
            self.draft = None
        pending = self.invalidate()
        if self.busy:
            # Atomically settle only the text audible by the cancellation cutoff.
            for kind, value in pending:
                if kind == "phrase":
                    self.spoken += value
                elif kind == "end":
                    status = "complete"
            self.remember(status)
        self.busy = False
        self.mute_until = clock() + .18 if self.audio and not self.interruptions else 0

    def remember(self, status="complete"):
        if self.local_action:
            return
        if self.journal is not None:
            self.journal.record(self.question, self.spoken, status)
        if self.spoken:
            if self.context:
                self.context.observe(self.question, self.spoken, self.history[0]["content"]
                                     if len(self.history) >= 8 else None)
                if self.timing:
                    self.context.tone = self.timing.tone
            self.history.extend([dict(role="user", content=self.question),
                                 dict(role="assistant", content=self.spoken)])
            self.history = self.history[-8:]

    def onset(self):
        if self.busy and not self.interruptions:
            return
        if self.busy:
            self.player.pause(True)
        self.emit("state", "listen")

    def _request(self, text, *, committed):
        extra, local = "", None
        self.local_action = False
        if self.context:
            action = self.context.action(text)
            if action:
                assert committed
                self.local_action = True
                try:
                    local = self.context.apply(action)
                    # Do not reintroduce a forgotten or replaced detail from recent turns.
                    if self.prefs.notes_enabled and action[0] != "clarify":
                        self.history.clear()
                        self.context.reset()
                except (OSError, ValueError):
                    self.emit("log_error", "长期记忆没有更新")
                    local = "这次没能更新记忆，请检查设置。"
            elif self.calculations and not self.context.external and (result := calculate(text)):
                # Unlike a note operation this is an ordinary, recordable answer.
                local = result
            else:
                try:
                    extra = self.context.prompt(text)
                except (OSError, ValueError):
                    self.emit("log_error", "无法读取长期记忆")
        self.sent = clock()
        args = (self.epoch, Context.recent(self.history), text)
        if self.context:
            self.timing = Timings(self.sent, self.turns.asr_ms, self.last_tail, rate=self.rate)
            self.timing.computed = bool(local and not self.local_action)
            if committed:
                self.timing.committed = self.sent
            args += (extra, local, self.timing)
        self.requests.put(args)

    def prepare(self, text):
        """Only tick() may commit. The worker cannot unpause a draft."""
        if (self.busy or self.draft or self.feedback_active or not isinstance(text, str)
                or compact(text) in STOP_WORDS):
            return
        if self.context and (self.context.external or self.context.action(text)
                             or not self.context.accepts(text)):
            return
        self.epoch += 1
        self.player.reset(self.epoch)
        self.player.pause(True)
        self.draft = text
        self.draft_count += 1
        self._request(text, committed=False)

    def handle_failure(self):
        if self.draft is not None:
            self.discard_draft()
            self.draft_failed = True
            return False  # The speaker can still resume. Retry only on commit.
        self.cancel("failed")
        return True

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
        attempts, self.draft_count = self.draft_count, 0
        if not compact(text) or (self.busy and interjection(text)):
            self.player.pause(False)
            self.emit("state", "speak" if self.busy else "listen")
            return
        # A clipped "…一下" over playback can be the end of a stop request.
        # Yield the floor without inventing the missing verb. Preserve counted
        # answers ("敲几下？") and complete requests such as "帮我算一下".
        if self.busy and compact(text) == "一下" and not is_reply(self.spoken):
            self.cancel()
            self.emit("state", "listen")
            return
        if self.context and not self.context.accepts(text):
            # A deliberate request for the floor ends the old answer without
            # generating a reply. An acknowledgement above only resumes it.
            if self.busy:
                self.cancel()
            self.emit("state", "listen")
            return
        if not prepared:
            self.cancel()
        if compact(text) in STOP_WORDS:
            self.emit("state", "listen")
            return
        self.busy = True
        self.spoken = ""
        self.question = text
        if self.prefs.captions:
            self.emit("caption", ("你", text))
        self.emit("state", "think")
        if prepared:
            if self.timing:
                self.timing.committed = clock()
            self.draft = None
            self.player.pause(False)
        else:
            self._request(text, committed=True)
        if self.timing:
            self.timing.drafts = attempts

    def _feedback(self):
        # Only on a long, explicit thinking pause, never during a correction,
        # a memory operation, a stop command, or another spoken answer.
        turns = self.turns
        if (self.feedback_pcm is None or self.busy or self.feedback_active or self.draft is not None
                or not self.interruptions or self.audio.overrun or turns.quiet < 18
                or turns.required - turns.quiet < 9 or clock() - self.feedback_at < 15
                or not compact(turns.preview).endswith(("让我想想", "我想一下", "我还在想", "我想想看"))):
            return
        if self.player.append(self.epoch, "", self.feedback_pcm):
            self.feedback_active = True
            self.feedback_at = clock()
            self.player.finish(self.epoch)

    def tick(self):
        """Called by the session owner, independently of rendering and audio callbacks."""
        if not self.audio:
            return
        if not self.audio.mic.active or not self.audio.speaker.active:
            raise DeviceLost("音频设备已断开，请重新连接")
        if getattr(self.audio, "native", None) is not None:
            self.audio.native.transfer(self.audio)
        for kind, value in self.player.drain():
            if self.feedback_active:
                if kind == "end":
                    self.feedback_active = False
                continue
            if kind == "first":
                if self.timing:
                    self.timing.playback = value
                self.emit("latency", max(0, round(1000*(value-self.sent))))
                self.emit("state", "speak")
            elif kind == "phrase":
                self.spoken += value
                if self.prefs.captions:
                    self.emit("caption", ("Vela", self.spoken[-180:]))
            elif kind == "end":
                self.remember()
                self.busy = False
                self.mute_until = 0 if self.interruptions else clock()+.22
                self.emit("state", "listen")
        if self.audio.overrun:
            self._discontinuity()
            return
        # Consume a bounded batch without committing on a prefix. A resumption
        # captured in the same batch can still revoke even a fully buffered reply.
        for _ in range(32):
            if self.turns.forced:
                break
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
            if self.busy and echo and echo.path.strong and self.audio.input_level >= .045:
                confirm = 1
            if self.busy and self.audio.input_level < .065 and not (echo and echo.near):
                if echo and echo.recent:
                    confirm = 4
                elif self.audio.input_level < .035:
                    confirm = 3
            self.turns.feed(frame, self.onset, confirm=confirm, during_reply=self.busy,
                            playback_match=bool(echo and echo.leak), defer=True)
            if self.feedback_active and self.turns.preview is None:
                self.invalidate()
            if (self.draft is not None and self.turns.preview is None
                    and (not self.provisional or (
                        len(self.turns.frames) - self.turns.quiet > self.anticipation.at + 21))):
                self.discard_draft()
        if self.audio.overrun:
            self._discontinuity()
            return
        turns = self.turns
        turns.poll()
        if not turns.forced and not self.audio.q.empty():
            return
        if turns.preview is None:
            self.draft_failed = False
            if self.anticipation and not self.busy and self.draft is None:
                text = self.anticipation.poll(turns)
                if text:
                    self.last_tail = None
                    self.prepare(text)
                    self.provisional = self.draft is not None
            return
        self.last_tail = clock() - turns.quiet * STEP
        if self.provisional:
            if self.draft != turns.preview:
                self.discard_draft()
            elif self.timing:
                self.timing.asr_ms = turns.asr_ms
                self.timing.tail = self.last_tail
                self.timing.anticipated = True
            self.provisional = False
        self._feedback()
        if not self.busy and self.draft is None and not turns.forced and not self.draft_failed:
            self.prepare(self.turns.candidate)
        if self.draft is not None and not turns.forced and turns.quiet < 32 and not self.player.staged():
            return
        text = turns.take_ready(force=turns.forced)
        if text is not None:
            if self.anticipation:
                self.anticipation.reset()
            self.heard(text)

    def _discontinuity(self):
        # Never stitch pre-overflow audio to the next utterance.
        while True:
            try:
                self.audio.q.get_nowait()
            except queue.Empty:
                break
        self.discard_draft()
        if self.anticipation:
            self.anticipation.reset()
        if self.feedback_active:
            self.invalidate()
        self.turns.reset()
        self.player.pause(False)
        self.draft_count = 0
        self.audio.overrun = False
        self.emit("state", "overrun")

    def close(self):
        self.closed.set()
        with ExitStack() as cleanup:
            cleanup.callback(self.thread.join, 2)
            if self.journal is not None:
                cleanup.callback(self.journal.close)
            cleanup.callback(self.chat.close)
            cleanup.callback(self.requests.put, None)
            self.disconnect()
