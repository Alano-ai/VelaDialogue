"""Per-request monotonic timestamps. No audio, text or persistence."""
from dataclasses import dataclass
from time import perf_counter as clock


def ms(a, b):
    if a is not None and b is not None:
        return max(0, round((b - a) * 1000))


@dataclass
class Timings:
    sent: float
    asr_ms: float = 0
    tail: float | None = None
    token: float | None = None
    clause: float | None = None
    pcm: float | None = None
    committed: float | None = None
    playback: float | None = None
    chars_per_second: float | None = None
    token_rate: float | None = None
    samples: int = 0
    synthesized: int = 0
    rate: int = 24000
    synthesis: float = 0.
    vram_mb: int | None = None
    tone: str = "常"
    computed: bool = False
    anticipated: bool = False
    drafts: int = 0

    def observe(self, tokens):
        count = 0
        paused = 0.
        for piece in tokens:
            now = clock()
            if piece:
                if self.token is None:
                    self.token = now
                count += len(piece)
                span = now - self.token - paused
                if span >= .080:
                    self.chars_per_second = round(count / span, 1)
            yield piece
            # Streaming is backpressured while the synthesizer is busy.
            paused += clock() - now

    def snapshot(self):
        fields = dict(asr=round(self.asr_ms), first_token=ms(self.sent, self.token),
                      clause=ms(self.sent, self.clause), tts=ms(self.clause, self.pcm),
                      gate=ms(self.tail, self.committed), first_pcm=ms(self.sent, self.pcm),
                      playback=ms(self.sent, self.playback), tail_to_play=ms(self.tail, self.playback),
                      vram_mb=self.vram_mb, token_rate=self.token_rate, chars_s=self.chars_per_second)
        fields["drafts"] = self.drafts
        if self.computed:
            fields["computed"] = True
        if self.anticipated:
            fields["anticipated"] = True
        if self.synthesized and self.synthesis:
            fields["rtf"] = round(self.synthesis * self.rate / self.synthesized, 2)
        return {key: v for key, v in fields.items() if v is not None}
