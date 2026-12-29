"""Delay-aligned near-end evidence for hands-free conversations.

The reference is the PCM queued for playback. The two devices deliver different
block sizes, so correlate in a continuous sample clock, not callback counts.
"""
from collections import deque
from statistics import median

import numpy as np
from scipy.fft import rfft, irfft, next_fast_len

from voice_turns import FRAME


class EchoPath:
    def __init__(self):
        self.window = np.hanning(FRAME).astype("f")
        self.frames = deque(maxlen=6)
        self.taper = np.hanning(6 * FRAME).astype("f")
        self.reset_filter()
        self.peaks = deque(maxlen=12)
        self.levels = deque(maxlen=22)
        self.previous = None
        self.phase = 0
        self.offset = None
        self.quiet = self.unlocked = 0
        self.keep = 0
        self.absent = False
        self.last_novel = 0.
        self.strong = False

    def reset_filter(self):
        self.kernel = self.cross = self.power = None
        self.updates = 0

    def _fit(self, ref, end):
        """Estimate the room response only on far-end frames, in aligned time."""
        n = len(self.taper)
        if end < n or len(self.frames) < self.frames.maxlen:
            return
        x = rfft(ref[end-n:end] * self.taper)
        y = rfft(np.concatenate(self.frames) * self.taper)
        power = abs(x)**2
        if power.mean() < .012:
            return
        cross = y*x.conj()
        if self.power is None:
            self.cross, self.power = cross, power
        else:
            self.power = .9*self.power + power
            self.cross = .9*self.cross + cross
        self.updates += 1
        if self.updates < 4:
            return
        # Regularize quiet bins. Keep 90 ms of reflections plus 1.5 ms
        # either side of the direct path for sub-block device jitter.
        impulse = irfft(self.cross/(self.power + .0001*self.power.mean() + 1e-5))
        impulse[1440:-24] = 0
        self.kernel = rfft(impulse)

    def _residual(self, mic, ref, end):
        n = len(self.taper)
        if self.kernel is None or end < n or end+24 > len(ref):
            return mic, 0.
        x = rfft(ref[end+24-n:end+24])
        prediction = irfft(x*self.kernel)[-FRAME-24:-24]
        level = np.linalg.norm(mic)
        predicted = np.linalg.norm(prediction)
        corr = abs(mic@prediction) / (level*predicted + 1e-9)
        residual = mic - prediction
        if np.linalg.norm(residual) > level*1.2:
            return mic, corr
        return residual, corr

    def _align(self, ref):
        """GCC-PHAT with a noise floor. Require a cluster, not a similar vowel."""
        if len(self.frames) < self.frames.maxlen:
            return
        mic = np.concatenate(self.frames)
        if len(ref) < len(mic):
            return
        size = next_fast_len(len(ref))
        cross = rfft(ref, size) * rfft(mic, size).conj()
        power = abs(cross)
        gcc = irfft(cross/(power + .001*power.max() + 1e-9), size)
        n = len(ref) - len(mic)
        best = int(abs(gcc[:n+1]).argmax())
        candidate = n - best - self.phase
        self.peaks.append(candidate)
        close = [p for p in self.peaks if abs(p-candidate) <= 3]
        if len(close) >= 4:
            new = round(median(close[-5:]))
            if self.offset is None or abs(new-self.offset) > 3:
                self.reset_filter()
                self.levels.clear()
                self.offset = new
            self.absent = False

    def observe(self, mic, ref, blocks):
        """Return preserved near-end speech or None to use the regular echo filter."""
        self.strong = False
        if len(mic) != FRAME or not blocks or len(ref) % len(blocks):
            return
        # Locate the previous end by identity. Snapshots never mutate blocks.
        if self.previous is not None:
            step = len(ref) // len(blocks)
            for count, block in enumerate(reversed(blocks)):
                if block is self.previous:
                    self.phase += count * step - FRAME
                    break
            else:
                self.__init__()
        self.previous = blocks[-1]
        self.frames.append(mic)
        if not np.any(ref):
            self.keep = self.quiet = self.unlocked = 0
            self.last_novel = 0.
            self.levels.clear()
            self.peaks.clear()
            if self.offset is not None:
                self.reset_filter()
            self.offset = None
            self.absent = False
            return
        if self.offset is None and float(mic@mic) < FRAME * .0012**2:
            # Sustained playback with a quiet input is typical of headphones.
            if float(ref@ref) > len(ref) * .006**2:
                self.quiet += 1
            if self.quiet >= 14:
                self.absent = True
                self.peaks.clear()
                return mic
        if not self.keep:
            self._align(ref)
        if self.offset is None and float(ref@ref) > len(ref)*.01**2:
            # The microphone may have background noise even with headphones.
            # No coherent path in over half a second of substantial playback.
            self.unlocked += 1
            if self.unlocked >= 18:
                self.absent = True
        if self.absent:
            self.strong = float(mic@mic) > FRAME * .012**2
            return mic
        if self.offset is None:
            return
        k = len(ref) - FRAME - self.phase - self.offset
        if k < 1440 or k > len(ref)-FRAME:
            return
        # Reflections lag the direct signal. Sample the last 90 ms, weighting
        # recent energy more. Calibrate gain only before double talk starts.
        bank = np.lib.stride_tricks.sliding_window_view(ref, FRAME)
        idx = np.minimum(k + np.arange(-1440, 65, 128), len(bank)-1)
        spectra = abs(rfft(bank[idx]*self.window, axis=1))[:, 3:172]
        far = np.linalg.norm(spectra[-3:]) / 3**.5
        voice = abs(rfft(mic*self.window))[3:172]
        level = np.linalg.norm(voice)
        if not self.keep and far > .5:
            self.levels.append(float(level/far))
        if len(self.levels) < 4:
            self._fit(ref, k + FRAME)
            return
        scale = median(self.levels)
        # An independent talker can have the very same pitch as the speaker.
        # Look for energy at frequencies missing on the *aligned* path.
        limit = np.maximum(spectra[-5:].max(axis=0), .5*spectra[:-5].max(axis=0))*scale
        excess = np.maximum(0, voice - 1.2*limit)
        novel = np.linalg.norm(excess)
        strength = novel / (level + .05)
        # Wind, rustling and keyboard impulses have a broad spectrum.
        # Require some concentrated low/mid-frequency energy before allowing
        # the suppressed far end back into the recognizer.
        tonal = float(excess[:90].max()) > .29*novel
        residual, corr = self._residual(mic, ref, k + FRAME)
        self.strong = bool(tonal and novel > 3. and strength > .3 and corr < .86)
        if (self.strong or
                (tonal and novel > 1.25 and self.last_novel > 1.25 and strength > .24
                 and corr < .82 and (corr < .5 or novel > 2.5))):
            self.keep = 4
        self.last_novel = novel if tonal else 0.
        if self.keep:
            self.keep -= 1
            if strength > .08 or corr < .3 or self.keep == 3:
                return residual
            return np.zeros_like(mic)
        self._fit(ref, k + FRAME)
