"""Exercise the real native buffer ABI with virtual handles. Never open a device."""
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch, Mock
import sys
import threading
import time
import unittest

import local_env
import numpy as np
from scipy.signal import resample_poly
from audio_stream import Audio, Playback
from echo_guard import EchoGuard
from native_audio import NativeStream, binary
from preferences import Preferences


def installed():
    try:
        return sys.platform == "win32" and binary().is_file()
    except FileNotFoundError:
        return False


class AudioSelection(unittest.TestCase):
    def test_explicit_device_never_falls_back(self):
        for prefs in (Preferences(audio="wasapi"), Preferences(microphone="specified"),
                      Preferences(speaker="specified")):
            with patch("native_audio.NativeStream", side_effect=OSError("offline")), \
                    patch.dict(sys.modules, {"sounddevice": Mock()}) as modules:
                device = Audio(Playback(), 24000, prefs=prefs)
                with self.assertRaises(OSError):
                    device.start()
                modules["sounddevice"].query_hostapis.assert_not_called()

    def test_default_fallback_and_compat(self):
        for mode in ("auto", "compat"):
            driver = Mock()
            driver.query_hostapis.return_value = []
            with patch("native_audio.NativeStream", side_effect=OSError("offline")) as native, \
                    patch.dict(sys.modules, {"sounddevice": driver}):
                device = Audio(Playback(), 24000, prefs=Preferences(audio=mode))
                device.start()
                self.assertEqual(native.called, mode == "auto")
                self.assertEqual(device.backend, "PortAudio")
                driver.InputStream.return_value.start.assert_called_once()
                driver.OutputStream.return_value.start.assert_called_once()
                device.close()
                driver.InputStream.return_value.close.assert_called_once()

    def test_echo_resampling_interior_matches_full_reference(self):
        rng = np.random.default_rng(159)
        guard = EchoGuard(24000)
        for i in range(160):
            for _ in range(1+i%5):
                guard.reference(rng.normal(0, .1, 240).astype(np.float32))
            blocks = guard.snapshot()
            expected = resample_poly(np.concatenate(blocks), 2, 3)
            np.testing.assert_allclose(guard._reference_window(blocks), expected, atol=1e-7)
            np.testing.assert_allclose(guard._reference_window(blocks), expected, atol=1e-7)
        guard.reference(rng.normal(0, .1, 203).astype(np.float32))
        blocks = guard.snapshot()
        np.testing.assert_allclose(guard._reference_window(blocks),
                                    resample_poly(np.concatenate(blocks), 2, 3), atol=1e-7)


@unittest.skipUnless(installed(), "Build-Orb.cmd supplies the Windows audio DLL")
class NativeTests(unittest.TestCase):
    def virtual(self):
        s = NativeStream(Preferences(), simulate=True)
        self.addCleanup(s.close)
        return s

    def test_multiple_generations_and_scheduled_phrase_completion(self):
        s = self.virtual()
        self.assertTrue(s.active)
        for key in range(1, 101):
            self.assertFalse(s.reset(key))
            s.pause(True)
            self.assertFalse(s.append(key-1, "旧", np.ones(10)))
            self.assertTrue(s.append(key, "", np.ones(120)))
            self.assertTrue(s.append(key, "新", np.full(120, .5)))
            s.finish(key)
            self.assertFalse(s.simulate(np.ones(240), play=True).any())
            s.pause(False)
            self.assertTrue(s.staged())
            data = s.simulate(np.empty(240), play=True, delay_ms=100)
            self.assertAlmostEqual(float(np.sum(data)), 180.)
            self.assertFalse(s.drain())
        s.reset(101)
        self.assertFalse(s.tags)
        s.append(101, "尾句", np.ones(240))
        s.finish(101)
        s.simulate(np.zeros(240), play=True)
        time.sleep(.025)
        events = s.drain()
        self.assertEqual(events[0][0], "first")
        self.assertEqual(events[1:], [("phrase", "尾句"), ("end", None)])
        self.assertFalse(s.staged())

    def test_reference_order_overflow_and_recovery(self):
        s = self.virtual()
        audio = Audio(Playback(), 24000)
        s.append(0, "", np.ones(720)*.2)
        s.simulate(np.zeros(240), play=True)
        s.simulate(np.ones(512)*.05)
        s.simulate(np.zeros(480), play=True)
        s.simulate(np.ones(512)*.01)
        s.transfer(audio)
        self.assertEqual(len(audio.q.get_nowait()[1]), 1)
        self.assertEqual(len(audio.q.get_nowait()[1]), 3)
        s.simulate(np.ones(512*165))
        s.transfer(audio)
        self.assertTrue(audio.overrun)
        self.assertTrue(audio.q.empty())
        audio.overrun = False
        s.simulate(np.ones(512)*.8)
        s.transfer(audio)
        self.assertAlmostEqual(float(audio.q.get_nowait()[0][0]), .8)

    def test_concurrent_close_and_write_is_safe(self):
        s = self.virtual()
        ready, stop = threading.Event(), threading.Event()
        errors = []
        def producer():
            try:
                while not stop.is_set():
                    s.append(0, "语音", np.ones(240))
                    ready.set()
            except Exception as exc:
                errors.append(exc)
        t = threading.Thread(target=producer, daemon=True)
        t.start()
        try:
            self.assertTrue(ready.wait(1))
            s.close()
            self.assertFalse(s.active)
            self.assertFalse(s.append(0, "", np.ones(10)))
        finally:
            stop.set()
            t.join(1)
        self.assertFalse(t.is_alive() or errors)

    def test_disconnect_replaces_queue_before_reconnection(self):
        from voice_session import VoiceSession
        import queue
        s = VoiceSession.__new__(VoiceSession)
        s.epoch, s.player, s.turns = 0, Playback(), Mock()
        s.interruptions, s.rate, s.busy = True, 24000, False
        s.bus = queue.SimpleQueue()
        a, b = self.virtual(), self.virtual()
        with patch("native_audio.NativeStream", side_effect=(a,b)):
            s.start()
            self.assertIs(s.player, a)
            s.player.append(0, "旧句", np.ones(720))
            s.release_device()
            self.assertFalse(a.active)
            s.start()
            self.assertIs(s.player, b)
            self.assertFalse(b.append(0, "", np.ones(240)))
            self.assertFalse(b.simulate(np.ones(240), play=True).any())
            s.release_device()


if __name__ == "__main__":
    unittest.main()
