"""Speculative work must never have irreversible effects before the silence gate."""
from concurrent.futures import Future
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import local_env
import numpy as np

from anticipation import Anticipation, promising
from context import Context
from preferences import Preferences
from test_realtime import fixture, batch, VOICE, QUIET
from voice_session import VoiceSession
import settings


class Jobs:
    def __init__(self, *results):
        self.values = iter(results)
        self.calls = []

    def submit(self, data, rate, *, during_reply=False):
        self.calls.append(len(data))
        result = next(self.values)
        if isinstance(result, Future):
            return result
        job = Future()
        if isinstance(result, Exception):
            job.set_exception(result)
        else:
            job.set_result((result, 48.))
        return job


def controlled(*transcripts):
    result = fixture(worker=Jobs(*transcripts))
    result.anticipation = Anticipation()
    result.rate = 24000
    result.context = Context(result.prefs)
    result.last_tail = None
    result.local_action = False
    return result


def prime(s):
    batch(s, [VOICE]*25)
    batch(s, [VOICE]*2)
    assert s.provisional and not s.busy
    assert s.player.append(s.epoch, "提前起草", np.full(240, .4, np.float32))
    out = np.empty(240, np.float32)
    s.player.fill(out)
    assert not out.any()
    assert not s.history
    return s.epoch


class AnticipationTests(unittest.TestCase):
    def test_managed_only(self):
        for name, owned, asr, enabled, eligible in (
                ("strata", False, "sensevoice", True, False),
                ("api", True, "sensevoice", True, False),
                ("gguf", True, "whisper", True, False),
                ("gguf", True, "sensevoice", False, False),
                ("gguf", True, "sensevoice", True, True)):
            selected = dict(settings.preset("starter"), chat=name, asr=asr)
            with patch("voice_session.settings.selected", return_value=selected), \
                    patch("voice_session.voice_options", return_value=(True, "1.7B", "", False)), \
                    patch("voice_session.chat_for", return_value=Mock(external=not owned)), \
                    patch("voice_session.threading.Thread"):
                s = VoiceSession(Preferences(private_mode=True, anticipate=enabled))
                self.assertEqual(s.anticipation is not None, eligible, name)

    def test_waits_for_identical_transcript_and_gate(self):
        s = controlled("明天几点开会吗", "明天几点开会吗")
        key = prime(s)
        batch(s, [QUIET]*4)
        self.assertFalse(s.busy)
        self.assertFalse(s.provisional)
        self.assertTrue(s.timing.anticipated)
        batch(s, [QUIET]*3)
        self.assertTrue(s.busy)
        self.assertEqual(s.epoch, key)
        self.assertEqual(s.requests.qsize(), 1)
        self.assertEqual(s.timing.drafts, 1)
        self.assertIsNotNone(s.timing.committed)
        self.assertEqual(s.timing.asr_ms, 48.)
        out = np.zeros(240, np.float32)
        s.player.fill(out)
        self.assertTrue(out.any())

    def test_change_in_one_character_rejects_all_prepared_audio(self):
        s = controlled("开会时间是周三吗", "开会时间是周四吗")
        first = prime(s)
        batch(s, [QUIET]*32)
        self.assertTrue(s.busy)
        self.assertEqual(s.question, "开会时间是周四吗")
        self.assertGreater(s.epoch, first)
        self.assertFalse(s.player.append(first, "旧语段", np.ones(240)))
        self.assertFalse(s.timing.anticipated)
        self.assertEqual(s.timing.drafts, 2)
        out = np.ones(240)
        s.player.fill(out)
        self.assertFalse(out.any())
        s.journal.record.assert_not_called()

    def test_pending_probe_cannot_replace_final_asr(self):
        probe = Future()
        s = controlled(probe, "最后一句")
        batch(s, [VOICE]*25)
        batch(s, [QUIET]*32)
        self.assertEqual(s.question, "最后一句")
        self.assertTrue(probe.cancelled())
        self.assertIsNone(s.anticipation.job)
        self.assertFalse(s.timing.anticipated)

    def test_probe_failure_has_no_observable_effect(self):
        s = controlled(ValueError("probe"), "明天星期几")
        batch(s, [VOICE]*25)
        batch(s, [VOICE])
        self.assertTrue(s.requests.empty())
        batch(s, [QUIET]*32)
        self.assertEqual(s.question, "明天星期几")

    def test_long_continuation_releases_gpu_and_limits_attempts(self):
        s = controlled("开会时间是周三吗", "开会时间是周三吗还是周四")
        key = prime(s)
        batch(s, [VOICE]*24)
        self.assertIsNone(s.draft)
        self.assertGreater(s.epoch, key)
        batch(s, [VOICE]*8)
        self.assertEqual(len(s.turns.worker.calls), 1)
        batch(s, [QUIET]*32)
        self.assertEqual(s.question, "开会时间是周三吗还是周四")
        self.assertEqual(len(s.turns.worker.calls), 2)

    def test_overflow_revokes_probe_and_draft(self):
        s = controlled("你好吗")
        prime(s)
        batch(s, [VOICE]*33)
        self.assertFalse(s.player.staged())
        self.assertFalse(s.provisional)
        self.assertFalse(s.busy)
        self.assertEqual(s.anticipation.attempts, 0)
        self.assertEqual(s.draft_count, 0)
        self.assertFalse(s.history)

    def test_no_persistent_action_from_unconfirmed_phrase(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = controlled("记住我的称呼是小明吗", "记住我的称呼是小林")
            path = Path(tmp)/"notes.json"
            s.prefs = Preferences(remember=True)
            s.context = Context(s.prefs, path=path)
            batch(s, [VOICE]*25)
            batch(s, [VOICE]*2)
            batch(s, [QUIET]*4)
            self.assertFalse(path.exists())
            self.assertTrue(s.requests.empty())
            batch(s, [QUIET]*28)
            self.assertIn("小林", path.read_text(encoding="utf-8"))
            self.assertTrue(s.local_action)
            self.assertTrue(s.requests.get_nowait()[4])
            s.journal.record.assert_not_called()

    def test_holding_the_floor_never_creates_another_question(self):
        s = controlled()
        s.heard("讲个故事吧")
        before = s.requests.qsize()
        s.heard("嗯")
        self.assertTrue(s.busy)
        s.heard("我还没说完")
        self.assertFalse(s.busy)
        self.assertEqual(s.requests.qsize(), before)
        self.assertEqual(len(s.history), 0)

    def test_rejects_obvious_incomplete_and_filler(self):
        for text in ("嗯嗯", "你继续", "我想", "等一下", "我想知道", "我刚学会了一个",
                     "如果下雨", "那么是不是", "我叫", "我刚开始说"):
            self.assertFalse(promising(text), text)


if __name__ == "__main__":
    unittest.main()
