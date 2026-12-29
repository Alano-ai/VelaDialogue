"""Streaming waveform-similarity overlap/add for small changes in Serena's pace."""
import numpy as np


class Tempo:
    # 20 ms synthesis hop, 10 ms overlap and 8 ms alignment search at 24 kHz.
    hop, overlap, search = 480, 240, 192

    def __init__(self, speed):
        self.speed = speed
        self.position = 0.
        self.offset = 0
        self.data = np.empty(0, np.float32)
        self.previous = None
        self.fade = (.5 - .5*np.cos(np.linspace(0, np.pi, self.overlap))).astype(np.float32)

    def feed(self, pcm, final=False):
        if self.speed == 1:
            return pcm
        self.data = np.concatenate((self.data, np.asarray(pcm, np.float32)))
        chunks = []
        length = self.hop + self.overlap
        while round(self.position) - self.offset + length + self.search <= len(self.data):
            center = round(self.position) - self.offset
            i = max(center - self.search, 0)
            if self.previous is not None:
                area = self.data[i:center+self.search+self.overlap]
                power = np.cumsum(np.r_[np.float32(0.), area*area], dtype=np.float64)
                norms = np.maximum(power[self.overlap:] - power[:-self.overlap], 1.e-10)
                scores = np.correlate(area, self.previous, "valid") / np.sqrt(norms)
                # Prefer a small shift when multiple pitch periods match.
                distance = abs(np.arange(len(scores)) + i - center) / self.search
                i += int(np.argmax(scores - .005 * distance))
            frame = self.data[i:i+length]
            part = frame[:self.hop].copy()
            if self.previous is not None:
                part[:self.overlap] = self.previous*(1.-self.fade) + part[:self.overlap]*self.fade
            chunks.append(part)
            self.previous = frame[self.hop:].copy()
            self.position += self.hop * self.speed
            self.tail_at = i + self.hop + self.offset
        if final:
            rest = self.data[getattr(self, "tail_at", 0)-self.offset:]
            if len(rest):
                chunks.append(rest)
        else:
            drop = max(0, round(self.position) - self.offset - self.search)
            if self.previous is not None:
                drop = min(drop, self.tail_at-self.offset)
            self.data = self.data[drop:].copy()
            self.offset += drop
        return np.concatenate(chunks) if chunks else np.empty(0,np.float32)
