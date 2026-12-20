"""Local Serena output. One generator per session, run on its synthesis worker."""
import re

import numpy as np

def short_parts(text):
    """Respect the fixed decode budget even for long, unpunctuated replies."""
    text = text.strip()
    while len(text) > 32:
        cuts = [i + 1 for i, c in enumerate(text[:32]) if c in "，。？！；：、,.!?; "]
        end = cuts[-1] if cuts and cuts[-1] >= 12 else 30
        yield text[:end].strip()
        text = text[end:].strip()
    if text:
        yield text


class Serena:
    rate = 24000
    device = "torch-cuda"

    def __init__(self, size="1.7B", instruct="", *, folder=None, speaker="Serena"):
        self.instruct = instruct or None
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("Serena 的本地加速版本需要 CUDA 显卡")
        torch.set_num_threads(2)
        from qwen_voice import QwenVoice
        self.engine = QwenVoice(size, folder, speaker)

    def stream(self, text, emit, cancelled=lambda: False, *, instruct=None):
        """Emit (mono float32 PCM, completed phrase or empty string)."""
        for part in short_parts(text):
            if cancelled():
                return
            if not re.search(r"\w", part):
                continue
            self.engine.say(part, lambda pcm: emit(pcm, ""), cancelled=cancelled,
                            instruct=instruct or self.instruct, tail=lambda pcm: emit(pcm, part))

    def render(self, text, cancelled=lambda: False):
        samples = []
        self.stream(text, lambda pcm, _: samples.append(pcm), cancelled)
        if not samples:
            raise ValueError("没有可朗读的语音")
        return np.concatenate(samples)
