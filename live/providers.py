"""Factories shared by the orb and offline checks. CUDA imports stay lazy."""
import math
import os

import numpy as np
from scipy.signal import resample_poly

import settings
from serena import Serena
from speech_text import units
from voice_turns import Silero


def chat_for(s):
    if s["chat"] == "strata":
        from local_chat import LocalChat
        return LocalChat(settings.library())
    from compat import CompatibleChat
    return CompatibleChat(s)


def speech_for(s, size, instruct, prefs=None):
    from preferences import Preferences
    prefs = prefs or Preferences()
    from engine.speech import Ear
    ear = Ear(settings.library(), threads=2, folder=settings.asr_dir(s), backend=s["asr"])
    vad = Silero(settings.vad_dir())
    if s["voice"] == "serena":
        voice = Serena(size, instruct, folder=settings.voice_dir(s), speaker=s["speaker"])
    else:
        voice = VitsVoice(settings.resolve(s["vits"]), s["sid"], min(prefs.cpu_threads, os.cpu_count() or 2))
    voice.speed = prefs.speed / 100.
    return voice, vad, ear


class VitsVoice:
    """Phrase-by-phrase CPU speech at the same playback rate as Serena."""
    rate = 24000
    device = "cpu"

    speed = 1.

    def __init__(self, path, sid, threads=4):
        from engine.paths import model_folder
        with model_folder(path.parent) as directory:
            self._load(directory/path.name, sid, threads)

    def _load(self, path, sid, threads):
        import sherpa_onnx as sherpa
        folder = path.parent
        self.sid = sid
        vits = sherpa.OfflineTtsVitsModelConfig(
            model=str(path), tokens=str(folder/"tokens.txt"), lexicon=str(folder/"lexicon.txt"))
        model = sherpa.OfflineTtsModelConfig(vits=vits, num_threads=threads, provider="cpu")
        rules = [folder/(name+".fst") for name in ("phone", "date", "number", "new_heteronym")]
        config = sherpa.OfflineTtsConfig(model=model, rule_fsts=",".join(str(p) for p in rules if p.is_file()))
        if not config.validate():
            raise ValueError("VITS 模型配置无效")
        self.tts = sherpa.OfflineTts(config)
        if sid >= max(1, self.tts.num_speakers):
            raise ValueError("VITS 音色编号超出范围")

    def stream(self, text, emit, cancelled=lambda: False, *, instruct=None):
        for part, original in units(text):
            if cancelled():
                return
            audio = self.tts.generate(part, sid=self.sid, speed=self.speed)
            if cancelled():
                return
            samples = np.asarray(audio.samples, dtype=np.float32)
            if not samples.size:
                continue
            if audio.sample_rate != self.rate:
                div = math.gcd(self.rate, audio.sample_rate)
                samples = resample_poly(samples, self.rate//div, audio.sample_rate//div)
            emit(samples, original)

    def render(self, text, cancelled=lambda: False):
        samples = []
        self.stream(text, lambda pcm, _: samples.append(pcm), cancelled)
        if not samples:
            raise ValueError("没有可朗读的语音")
        return np.concatenate(samples)
