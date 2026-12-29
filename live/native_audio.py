"""Small, versioned ctypes boundary. No Python callback runs on the WASAPI thread."""
import ctypes as ct
from functools import lru_cache
import json
from pathlib import Path
import threading
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
HANDLE, NUM, TAG, SIZE = ct.c_void_p, ct.c_uint32, ct.c_uint64, ct.c_size_t
TEXT, FLOATS = ct.c_char_p, ct.POINTER(ct.c_float)


def binary():
    for folder in ("dist", "orb/target/release", ".tools/orb-rust/target/release"):
        path = ROOT / folder / "vela_audio.dll"
        if path.is_file():
            return path
    raise FileNotFoundError("未找到原生音频库，请运行 Build-Orb.cmd。")


@lru_cache(maxsize=1)
def library():
    dll = ct.CDLL(str(binary()))
    abi = {
        "audio_version": (NUM,),
        "endpoints": (ct.c_int32, HANDLE, SIZE),
        "open": (HANDLE, TEXT, TEXT, NUM, HANDLE, SIZE),
        "close": (None, HANDLE),
        "active": (NUM, HANDLE),
        "reset": (None, HANDLE, TAG),
        "pause": (None, HANDLE, NUM),
        "staged": (NUM, HANDLE),
        "finish": (None, HANDLE, TAG),
        "append": (ct.c_int32, HANDLE, TAG, TAG, FLOATS, SIZE),
        "event": (NUM, HANDLE, ct.POINTER(TAG), ct.POINTER(ct.c_double)),
        "next": (ct.c_int32, HANDLE, FLOATS),
        "simulate": (NUM, HANDLE, FLOATS, SIZE, NUM, NUM),
    }
    for name, (result, *args) in abi.items():
        f = getattr(dll, "vela_" + name)
        f.argtypes, f.restype = args, result
    if dll.vela_audio_version() != 1:
        raise OSError("音频库版本不兼容，请重新构建。")
    return dll


def devices():
    """List active endpoints, without initializing an audio client or microphone."""
    dll = library()
    buf = ct.create_string_buffer(16384)
    n = dll.vela_endpoints(buf, len(buf))
    if -1024 * 1024 < n < 0:
        buf = ct.create_string_buffer(-n)
        n = dll.vela_endpoints(buf, len(buf))
    if n < 0:
        raise RuntimeError("音频设备列表过长")
    result = json.loads(buf.value)
    if not isinstance(result, list):
        raise OSError(result.get("error", "无法读取音频设备"))
    return result


class NativeStream:
    """One duplex handle, also implements Playback. Serialize close against synthesis."""
    def __init__(self, prefs, *, simulate=False):
        self.lock = threading.Lock()
        self.dll = library()
        self.tags = {}
        self.serial = 0
        self.scratch = np.empty(512, np.float32)
        self.ptr = self.scratch.ctypes.data_as(FLOATS)
        error = ct.create_string_buffer(2048)
        self.handle = self.dll.vela_open(prefs.microphone.encode(), prefs.speaker.encode(),
                                         simulate, error, len(error))
        if not self.handle:
            raise OSError(error.value.decode("utf8", "replace") or "原生音频启动失败")

    @property
    def active(self):
        with self.lock:
            return bool(self.handle and self.dll.vela_active(self.handle))

    def close(self):
        with self.lock:
            if self.handle:
                self.dll.vela_close(self.handle)
                self.handle = None
                self.tags.clear()

    def reset(self, key):
        with self.lock:
            if not self.handle:
                return []
            self.dll.vela_reset(self.handle, key)
            events = self._due()
            self.tags.clear()
            return events

    def staged(self):
        with self.lock:
            return bool(self.handle and self.dll.vela_staged(self.handle))

    def pause(self, value):
        with self.lock:
            if self.handle:
                self.dll.vela_pause(self.handle, value)

    def append(self, key, text, pcm):
        data = np.ascontiguousarray(pcm, dtype=np.float32)
        if data.ndim != 1 or not data.size:
            raise ValueError("播放数据应为单声道")
        with self.lock:
            if not self.handle:
                return False
            tag = self.serial + 1 if text else 0
            accepted = self.dll.vela_append(self.handle, key, tag, data.ctypes.data_as(FLOATS), len(data))
            if accepted == -2:
                raise ValueError("无效的播放长度")
            if accepted == 1 and text:
                self.serial = tag
                self.tags[tag] = text
            return None if accepted == 0 else accepted == 1

    def finish(self, key):
        with self.lock:
            if self.handle:
                self.dll.vela_finish(self.handle, key)

    def _due(self):
        result = []
        tag, age = TAG(), ct.c_double()
        while self.handle:
            event = self.dll.vela_event(self.handle, ct.byref(tag), ct.byref(age))
            if not event:
                break
            if event == 1:
                result.append(("first", perf_counter()-age.value))
            elif event == 2:
                result.append(("phrase", self.tags.pop(tag.value)))
            elif event == 3:
                result.append(("end", None))
        return result

    def drain(self):
        with self.lock:
            return self._due()

    def transfer(self, audio):
        # Deliver microphone blocks and references in their original order.
        # capture and reference both take their own copy of the scratch buffer.
        for _ in range(160):
            with self.lock:
                if not self.handle:
                    return
                n = self.dll.vela_next(self.handle, self.ptr)
            if n == 0:
                return
            if n == 512:
                audio.capture(self.scratch[:, None], n, None, None)
            elif n == 240:
                data = self.scratch[:n]
                audio.output_level = float(np.max(np.abs(data)))
                if audio.echo is not None:
                    audio.echo.reference(data)
            else:
                audio.overrun = True

    def simulate(self, samples, *, play=False, delay_ms=0):
        """Feed a deterministic block into a virtual handle. Refused by hardware handles."""
        samples = np.require(samples, np.float32, ("C", "W"))
        with self.lock:
            if (not self.handle or samples.ndim != 1 or not 0 <= delay_ms <= 60000
                    or not self.dll.vela_simulate(self.handle, samples.ctypes.data_as(FLOATS),
                                                   len(samples), play, delay_ms)):
                raise RuntimeError("无效的虚拟音频测试")
        return samples
