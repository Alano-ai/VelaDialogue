"""Audio callbacks, playback scheduling and device lifecycle."""
from collections import deque
import queue
import threading
import time

import numpy as np

from echo_guard import EchoGuard
from voice_turns import FRAME, RATE

clock = time.perf_counter


class DeviceLost(RuntimeError):
    """A previously opened stream stopped while a call was active."""


class Playback:
    """Persistent stream. Invalidate pending PCM immediately on a new generation."""
    def __init__(self):
        self.lock = threading.Lock()
        self.events = deque()
        self.reset(0)

    def reset(self, key):
        with self.lock:
            settled = self._due(clock())
            self.key = key
            self.clips = deque()
            self.offset = 0
            self.paused = False
            self.done = False
            self.started = False
            self.events = deque()
            self.play_through = 0.
            return settled

    def staged(self):
        with self.lock:
            return bool(self.clips) or self.done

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

    def fill(self, out, delay=0, rate=0):
        """Schedule phrase completion at its estimated DAC time, not buffer fill time.

        In-memory tests can pass rate=0 to consume a buffer instantaneously.
        """
        out.fill(0)
        with self.lock:
            if self.paused:
                return
            begin = max(self.play_through, clock() + max(0., delay))
            cursor = 0
            while self.clips and cursor < len(out):
                text, pcm = self.clips[0]
                n = min(len(out)-cursor, len(pcm)-self.offset)
                out[cursor:cursor+n] = pcm[self.offset:self.offset+n]
                if not self.started:
                    self.started = True
                    self.events.append((begin, "first", begin))
                cursor += n
                self.play_through = begin + (cursor / rate if rate else 0.)
                self.offset += n
                if self.offset == len(pcm):
                    if text:
                        self.events.append((self.play_through, "phrase", text))
                    self.offset = 0
                    self.clips.popleft()
            if self.done and not self.clips:
                self.events.append((self.play_through, "end", None))
                self.done = False

    def _due(self, now):
        pending = []
        while self.events and self.events[0][0] <= now:
            _, kind, value = self.events.popleft()
            pending.append((kind, value))
        return pending

    def drain(self):
        with self.lock:
            return self._due(clock())


class Audio:
    """Open devices only after the user starts a call. Prefer the WASAPI default pair."""
    def __init__(self, player, rate, interruptions=True, prefs=None):
        self.prefs = prefs
        self.native = None
        self.backend = ""
        self.echo = EchoGuard(rate) if interruptions else None
        self.player, self.rate = player, rate
        self.q = queue.Queue(32)
        self.mic = self.speaker = None
        self.overrun = False
        self.input_level = self.output_level = 0.

    def start(self):
        from preferences import Preferences
        prefs = self.prefs or Preferences()
        if prefs.audio != "compat" and self.rate == 24000:
            from native_audio import NativeStream
            try:
                self.native = NativeStream(prefs)
            except (OSError, AttributeError):
                if prefs.audio == "wasapi" or prefs.microphone or prefs.speaker:
                    raise  # Never open a different microphone after explicit selection.
            else:
                self.player = self.mic = self.speaker = self.native
                self.backend = "WASAPI"
                return
        if prefs.audio == "wasapi" or prefs.microphone or prefs.speaker:
            raise ValueError("原生音频需要 24 kHz 单声道模型")
        import sounddevice as sd
        self.backend = "PortAudio"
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
        if self.overrun or getattr(status, "input_overflow", False) or frames != FRAME:
            self.overrun = True
            return
        try:
            reference = self.echo.snapshot() if self.echo is not None else None
            self.q.put_nowait((data[:, 0].copy(), reference))
        except queue.Full:
            self.overrun = True

    def play(self, data, frames, timing, status):
        self.player.fill(data[:, 0], max(0, timing.outputBufferDacTime-timing.currentTime), self.rate)
        self.output_level = float(np.max(np.abs(data)))
        if self.echo is not None:
            self.echo.reference(data[:, 0])

    def close(self):
        if self.native is not None:
            self.native.close()
            self.native = self.mic = self.speaker = None
            return
        for stream in (self.mic, self.speaker):
            if stream:
                try:
                    stream.close()
                except Exception:
                    # A lost device must not prevent the other stream closing.
                    continue
        self.mic = self.speaker = None
