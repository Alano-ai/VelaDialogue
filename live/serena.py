"""Local Serena output. One generator per session, run on its synthesis worker."""
from tempo import Tempo
from speech_text import units

import numpy as np


def grouped_clauses(clauses):
    """Deliver the opening immediately, then amortize repeated codec startup."""
    pending = ""
    for index, text in enumerate(clauses):
        if not index:
            yield text
            continue
        if pending and len(pending) + len(text) > 20:
            yield pending
            pending = ""
        pending += text
        if len(pending) >= 11:
            yield pending
            pending = ""
    if pending:
        yield pending


def short_parts(text):
    """Original caption segments for callers inspecting the decoder budget."""
    for _, part in units(text):
        if part:
            yield part


class Serena:
    rate = 24000
    device = "torch-cuda"
    speed = 1.

    def __init__(self, size="1.7B", instruct="", *, folder=None, speaker="Serena"):
        self.instruct = instruct or None
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("Serena 的本地加速版本需要 CUDA 显卡")
        torch.set_num_threads(2)
        from qwen_voice import QwenVoice
        self.engine = QwenVoice(size, folder, speaker)

    def stream(self, text, emit, cancelled=lambda: False, *, instruct=None, opening=False):
        """Emit (mono float32 PCM, completed phrase or empty string)."""
        for spoken, original in units(text):
            if cancelled():
                return
            tempo = Tempo(self.speed)
            # At accelerated playback, reserve more lead at punctuation so
            # the queue is less likely to run dry in the middle of a word.
            # At normal speed, only a very short opening needs extra lead.
            if self.speed > 1.:
                lead = 340 if self.speed > 1.1 else 245
            else:
                lead = 275 if opening and self.speed == 1. and len(spoken) <= 4 else 0
            opening = False
            pending = []

            def send(pcm, final=False):
                nonlocal lead
                if cancelled():
                    return
                audio = tempo.feed(pcm, final)
                if lead:
                    pending.append(audio)
                    if not final and sum(map(len, pending)) < self.rate * lead // 1000:
                        return
                    audio = np.concatenate(pending)
                    pending.clear()
                    lead = 0
                if audio.size and not cancelled():
                    emit(audio, original if final else "")

            self.engine.say(spoken, send, cancelled=cancelled, instruct=instruct or self.instruct,
                            tail=lambda pcm: send(pcm, final=True))

    def render(self, text, cancelled=lambda: False):
        samples = []
        self.stream(text, lambda pcm, _: samples.append(pcm), cancelled)
        if not samples:
            raise ValueError("没有可朗读的语音")
        return np.concatenate(samples)
