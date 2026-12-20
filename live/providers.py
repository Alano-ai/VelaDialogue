"""Factories shared by the orb and offline checks. CUDA imports stay lazy."""
import math
import re

import numpy as np
from scipy.signal import resample_poly

import settings
from serena import Serena, short_parts
from voice_turns import Silero


def chat_for(s):
    if s["chat"] == "strata":
        from local_chat import LocalChat
        return LocalChat(settings.library())
    from compat import CompatibleChat
    return CompatibleChat(s)


def speech_for(s, size, instruct):
    from engine.speech import Ear
    ear = Ear(settings.library(), threads=2, folder=settings.asr_dir(s), backend=s["asr"])
    vad = Silero(settings.vad_dir())
    if s["voice"] == "serena":
        voice = Serena(size, instruct, folder=settings.voice_dir(s), speaker=s["speaker"])
    else:
        voice = VitsVoice(settings.resolve(s["vits"]), s["sid"])
    return voice, vad, ear


class VitsVoice:
    """Phrase-by-phrase CPU speech at the same playback rate as Serena."""
    rate = 24000
    device = "cpu"

    def __init__(self, path, sid):
        import sherpa_onnx as sherpa
        folder = path.parent
        self.sid = sid
        vits = sherpa.OfflineTtsVitsModelConfig(
            model=str(path), tokens=str(folder/"tokens.txt"), lexicon=str(folder/"lexicon.txt"))
        model = sherpa.OfflineTtsModelConfig(vits=vits, num_threads=2, provider="cpu")
        rules = [folder/(name+".fst") for name in ("phone", "date", "number", "new_heteronym")]
        config = sherpa.OfflineTtsConfig(model=model, rule_fsts=",".join(str(p) for p in rules if p.is_file()))
        if not config.validate():
            raise ValueError("VITS 模型配置无效")
        self.tts = sherpa.OfflineTts(config)
        if sid >= max(1, self.tts.num_speakers):
            raise ValueError("VITS 音色编号超出范围")

    def stream(self, text, emit, cancelled=lambda: False, *, instruct=None):
        for part in short_parts(text):
            if cancelled():
                return
            if not re.search(r"\w", part):
                continue
            audio = self.tts.generate(part, sid=self.sid, speed=1.)
            if cancelled():
                return
            samples = np.asarray(audio.samples, dtype=np.float32)
            if not samples.size:
                continue
            if audio.sample_rate != self.rate:
                div = math.gcd(self.rate, audio.sample_rate)
                samples = resample_poly(samples, self.rate//div, audio.sample_rate//div)
            emit(samples, part)

    def render(self, text, cancelled=lambda: False):
        samples = []
        self.stream(text, lambda pcm, _: samples.append(pcm), cancelled)
        if not samples:
            raise ValueError("没有可朗读的语音")
        return np.concatenate(samples)
