"""Unit-level path calibration and short-command recognition. No audio hardware."""
import unittest
from unittest.mock import Mock

import local_env
import numpy as np
from scipy.signal import resample_poly

from echo_guard import EchoGuard
from recognition import Recognition, recognize
from voice_turns import FRAME, RATE


class EchoPathTests(unittest.TestCase):
    def test_headphones_do_not_erase_same_pitch(self):
        t = np.arange(48000)/24000
        track = (.07*np.sin(2*np.pi*225*t)).astype("f")
        guard = EchoGuard(24000)
        rng = np.random.default_rng(90)
        voice = (.035*np.sin(2*np.pi*225*np.arange(FRAME)/RATE)).astype("f")
        played = 0
        for step in range(32):
            while played*160 < (step+1)*FRAME:
                guard.reference(track[played*240:(played+1)*240])
                played += 1
            mic = rng.normal(0, .00035, FRAME).astype("f")
            if step >= 27:
                mic += voice
            out = guard.filter(mic)
            if step >= 27:
                self.assertTrue(guard.near)
                np.testing.assert_equal(out, mic)

    def test_aligned_cancellation_continues_as_callback_sizes_differ(self):
        rng = np.random.default_rng(8)
        track = rng.normal(0, .045, 48000).astype("f")
        reference = resample_poly(track, 2, 3)
        echo = np.pad(.31*reference, (1430, 0))
        guard = EchoGuard(24000)
        played = 0
        tone = (.048*np.sin(2*np.pi*195*np.arange(FRAME)/RATE)).astype("f")
        for step in range(41):
            while played*160 < (step+1)*FRAME:
                guard.reference(track[played*240:(played+1)*240])
                played += 1
            mic = echo[step*FRAME:(step+1)*FRAME]
            if step >= 37:
                mic = mic + tone
            out = guard.filter(mic)
            if 20 <= step < 37:
                self.assertLess(np.std(out), .001)
            if step >= 37:
                self.assertIsNotNone(guard.path.kernel)
                self.assertGreater(np.corrcoef(out, tone)[0,1], .94)
        for i in range(60):
            guard.reference(np.zeros(240, "f"))
        np.testing.assert_array_equal(guard.filter(tone), tone)
        self.assertIsNone(guard.path.offset)

    def test_discontinuous_speaker_clock_requires_reacquisition(self):
        guard = EchoGuard(24000)
        rng = np.random.default_rng(37)
        for _ in range(60):
            guard.reference(rng.normal(0,.1,240).astype("f"))
        guard.filter(np.zeros(FRAME,"f"))
        guard.path.offset, guard.path.keep = 800, 4
        for _ in range(60):
            guard.reference(rng.normal(0,.1,240).astype("f"))
        guard.filter(np.zeros(FRAME,"f"))
        self.assertIsNone(guard.path.offset)
        self.assertFalse(guard.path.keep)


class RecheckTests(unittest.TestCase):
    def setUp(self):
        self.mic = np.pad(np.full(3100,.1,np.float32),(3000,3000))

    def test_only_during_reply_and_only_a_confirmed_command(self):
        for enabled, second, expected in [(True, "等一下", "等一下"), (False, "等一下", "提一下"),
                                          (True, "记住我叫小李", "提一下"), (True, "嗯", "提一下")]:
            ear = Mock()
            ear.transcribe.side_effect = ["提一下", second]
            self.assertEqual(recognize(ear, self.mic, RATE, enabled), expected)
            self.assertEqual(ear.transcribe.call_count, 2 if enabled else 1)

    def test_normal_questions_and_commands_are_not_rewritten(self):
        for word in ("明天早上几点出发", "等一下", "停", "谁", "告诉我一下", "不"):
            ear = Mock()
            ear.transcribe.return_value = word
            self.assertEqual(recognize(ear, self.mic, RATE, True), word)
            self.assertEqual(ear.transcribe.call_count, 1)

    def test_worker_path_matches_accelerated_replay(self):
        ear = Mock()
        ear.transcribe.side_effect = ["提一下", "停一下"]
        worker = Recognition(ear)
        self.addCleanup(worker.close)
        text, elapsed = worker.submit(self.mic, RATE, during_reply=True).result(2)
        self.assertEqual(text, "停一下")
        self.assertGreaterEqual(elapsed, 0)


if __name__ == "__main__":
    unittest.main()
