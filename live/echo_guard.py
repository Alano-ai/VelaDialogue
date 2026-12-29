"""In-memory echo suppression ahead of endpoint detection, without muting double talk."""
from collections import deque
from math import gcd

import numpy as np
from scipy.signal import firwin, resample_poly

from voice_turns import RATE, FRAME
from echo_path import EchoPath


class EchoGuard:
    """Match the reference, subtract direct sound, then reject reflected speech."""
    def __init__(self, speaker_rate):
        div = gcd(speaker_rate, RATE)
        self.up, self.down = RATE // div, speaker_rate // div
        self.window = np.hanning(FRAME).astype(np.float32)
        self.path = EchoPath()
        self.played = deque(maxlen=60)
        self._blocks, self._samples = (), None
        scale = max(self.up, self.down)
        self._fir = (firwin(20 * scale + 1, 1 / scale, window=("kaiser", 5.)).astype(np.float32)
                     if scale > 1 else None)
        self.delays = deque(maxlen=25)
        self.gains = deque(maxlen=19)
        self.recent = 0
        self.leak = self.near = False

    def reference(self, samples):
        # Only copy in the output callback. Keep 600 ms to cover device latency.
        self.played.append(samples.copy())

    def snapshot(self):
        # Capture the current references with each mic frame. The session may drain
        # several frames in a burst after recognition or a delayed timer tick.
        return tuple(self.played)

    def _resample(self, blocks):
        samples = np.concatenate(blocks)
        if self._fir is None or not np.any(samples):
            return samples if self._fir is None else np.zeros(
                (len(samples)*self.up+self.down-1)//self.down, dtype=np.float32)
        return resample_poly(samples, self.up, self.down, window=self._fir)

    def _reference_window(self, blocks):
        """Reuse the unchanged middle of overlapping 10 ms speaker snapshots.

        Each input block is immutable and longer than the FIR half-width. Recompute
        the first and last retained blocks because their neighbours changed.
        Irregular block sizes, missing snapshots and resets use a full resample.
        """
        old, cached = self._blocks, self._samples
        width = len(blocks[0])
        fixed = (width >= 32 and width % self.down == 0 and
                 all(len(block) == width for block in blocks))
        if fixed and old and len(old[0]) == width:
            start = next((i for i, b in enumerate(old) if b is blocks[0]), len(old))
            overlap = len(old) - start
            if (3 <= overlap <= len(blocks) and
                    all(a is b for a, b in zip(old[start:], blocks))):
                if not start and overlap == len(blocks):
                    return cached
                step = width*self.up//self.down
                result = np.empty(step*len(blocks), dtype=np.float32)
                result[:step] = self._resample(blocks[:2])[:step] if start else cached[:step]
                result[step:(overlap-1)*step] = cached[(start+1)*step:-step]
                result[(overlap-1)*step:] = self._resample(blocks[overlap-2:])[step:]
                self._blocks, self._samples = blocks, result
                return result
        result = self._resample(blocks)
        self._blocks, self._samples = (blocks, result) if fixed else ((), None)
        return result

    def filter(self, mic, reference=None):
        self.leak = self.near = False
        power = float(mic @ mic)
        self.recent = max(0, self.recent-1)
        n = len(mic)
        if reference is None:
            reference = self.snapshot()
        if not reference:
            return mic
        ref = self._reference_window(reference)
        near = self.path.observe(mic, ref, reference)
        if near is not None:
            self.near = True
            return near
        if not np.any(ref):
            self.delays.clear()
            self.gains.clear()
            self.recent = 0
            return mic
        if power < n*1e-8 or len(ref) < n:
            return mic
        # Normalised correlation, also handling reversed loudspeaker polarity.
        energy = np.cumsum(np.r_[0., ref*ref], dtype=np.float64)
        norm = energy[n:] - energy[:-n]
        dot = np.correlate(ref, mic, mode="valid")
        score = (dot*dot) / (power * np.maximum(norm, n*1e-7))
        # The best match can jump to an unrelated vowel in a previous syllable.
        # Follow the device delay across callbacks, allowing for 10 ms blocks.
        best = int(np.argmax(score))
        end = len(ref)-n
        envelope = norm[best]
        center = best
        if self.delays:
            lag = sorted(self.delays)[len(self.delays)//2]
            center = end-lag
            lo, hi = max(0,center-360), min(end,center+360)
            if hi > lo:
                envelope = max(norm[lo:hi+1].max(), .23*norm[max(0,lo-900):hi+1].max())
                near = lo+int(np.argmax(score[lo:hi+1]))
                if score[best] < .91 or score[near] > .80:
                    best = near
        direct = score[best]
        gain = np.sqrt(power/max(norm[best],1e-10))
        known = len(self.gains) >= 2
        typical = sorted(self.gains)[int(.61*len(self.gains))] if known else gain
        # Look for harmonics from a simultaneous voice
        # that were missing from the reference around the tracked path delay.
        novel_voice = False
        if len(self.gains) >= 7 and n == FRAME and direct < .52 and power > n*.004**2:
            bank = np.lib.stride_tricks.sliding_window_view(ref, n)
            idx = np.clip(center+np.arange(-640,321,160), 0, end)
            bands = np.abs(np.fft.rfft(bank[idx]*self.window,axis=1))[:,3:160]
            limit = bands.max(axis=0)*typical
            voice = np.abs(np.fft.rfft(mic*self.window))[3:160]
            novel = np.maximum(voice-1.35*limit,0)
            novel_voice = direct < .32 and novel@novel > .22*(voice@voice)
        # Use a robust gain estimate over ~0.6 s of matches. Hold the echo
        # estimate for five capture frames to cover short reflection tails.
        if direct > .29 and (not known or gain < 2.35*typical or direct > .66):
            self.delays.append(end-best)
            self.gains.append(gain)
            self.recent = 5

        # Enter the suppression branch only with a coherent recent reference.
        # Larger independent onsets bypass subtraction to preserve consonants.
        if not novel_voice and (self.recent and power < 2.05*typical**2*envelope
                and direct > .055 and (known or direct < .42)):
            return np.zeros_like(mic)
        # A change in speaker level can defeat a gain threshold. Phase-only
        # correlation checks for the same waveform even after coloration.
        if known and n == FRAME and direct > .14:
            src = np.fft.rfft(ref[best:best+n]*self.window)[3:170]
            dst = np.fft.rfft(mic*self.window)[3:170]
            cross = src*dst.conj()
            peak = np.max(np.abs(np.fft.irfft(cross/(np.abs(cross)+1e-5))))
            if peak > .32 and (direct > .45 or not novel_voice):
                return np.zeros_like(mic)
        # Compare recent speech spectra when reflections lose phase coherence.
        # Use the tracked region first. A high match outside it is a veto for
        # a new onset only, not a reason to remove samples from ongoing speech.
        if n == FRAME and direct < .56:
            bank = np.lib.stride_tricks.sliding_window_view(ref, n)
            idx = np.clip(center+np.arange(-2700,721,150), 0, end)
            if known and self.recent and power < 2.6*typical**2*norm[idx].max():
                if self._matches(bank[idx], mic, .84):
                    return np.zeros_like(mic)
            limit = 3.25*typical**2 if known else 1.
            valid = power <= limit*norm[::128]
            if np.any(valid):
                # One direct match already warrants checking softer reflected
                # vowels, before the rolling gain estimate has stabilised.
                self.leak = self._matches(bank[::128][valid], mic, .86 if self.gains else .90)
        # A large onset unrelated to predicted playback need not wait for
        # additional confirmation just because it is soft in absolute terms.
        self.near = known and power > 3.6*typical**2*envelope and direct < .12
        if novel_voice:
            return mic
        if known and power > 3.6*typical**2*envelope and direct < .69:
            return mic
        if direct < .32**2:
            return mic
        bank = np.lib.stride_tricks.sliding_window_view(ref, n)
        taps = bank[max(0,best-4):best+5].T
        weights = np.linalg.lstsq(taps, mic, rcond=.005)[0]
        residual = mic - taps @ weights
        # Residual speech at the same propagation delay and gain usually consists
        # of room reflections. Pass new energy or incoherent speech to the VAD.
        if float(residual @ residual) < .09*power:
            return np.zeros_like(mic)
        if known and direct > .56 and gain < 3*typical:
            return np.zeros_like(mic)
        if self.recent and gain < 1.65*typical and direct > .16 and (known or direct > .64):
            return np.zeros_like(mic)
        return residual.astype(np.float32,copy=False)

    def _matches(self, refs, mic, threshold):
        bands = np.abs(np.fft.rfft(refs*self.window, axis=1))[:,3:160]
        current = np.abs(np.fft.rfft(mic*self.window))[3:160]
        similarity = (bands@current)/(np.linalg.norm(bands,axis=1)*np.linalg.norm(current)+1e-8)
        return bool(similarity.max() > threshold)
