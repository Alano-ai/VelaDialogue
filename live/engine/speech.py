"""Offline speech. No model downloads or audio recording at import time."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.signal import resample_poly
import sherpa_onnx as sherpa

ASR_FOLDER = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2025-09-09"


class Ear:
    def __init__(self, weights: Path, *, threads=4, folder=None, backend="sensevoice"):
        from engine.paths import model_folder
        with model_folder(folder or weights / ASR_FOLDER) as path:
            self._load(path, backend, threads)

    def _load(self, path, backend, threads):
        if backend == "whisper":
            self.rec = sherpa.OfflineRecognizer.from_whisper(
                encoder=str(path/"encoder.onnx"), decoder=str(path/"decoder.onnx"),
                tokens=str(path/"tokens.txt"), language="zh", num_threads=threads, provider="cpu")
            return
        self.rec = sherpa.OfflineRecognizer.from_sense_voice(
            model=str(path / "model.int8.onnx"), tokens=str(path / "tokens.txt"),
            use_itn=True, num_threads=threads, language="zh",
        )

    def transcribe(self, signal, rate):
        if not (8000 <= rate <= 192000 and .1 * rate <= len(signal) <= 21 * rate):
            raise ValueError("Unsupported recording length")
        div = math.gcd(16000, rate)
        mono = (np.asarray(signal, np.float32) if rate == 16000 else
                resample_poly(signal, 16000//div, rate//div).astype(np.float32))
        stream = self.rec.create_stream()
        stream.accept_waveform(16000, mono)
        self.rec.decode_stream(stream)
        return stream.result.text.strip()
