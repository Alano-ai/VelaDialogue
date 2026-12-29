"""Turn gate regressions, real blocked loopback reads and deterministic DAC timing."""
from contextlib import closing
import queue
import socket
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import local_env
import numpy as np

from audio_stream import Audio, Playback
from context import Context
from preferences import Preferences
from local_chat import LocalChat
from recognition import Recognition
from voice_session import VoiceSession
from voice_turns import Turns, FRAME


VOICE = np.tile([.08, .92], FRAME // 2).astype(np.float32)
QUIET = np.zeros(FRAME, np.float32)


def fixture(*texts, worker=None):
    s = VoiceSession.__new__(VoiceSession)
    s.requests, s.bus = queue.SimpleQueue(), queue.SimpleQueue()
    s.interruptions, s.epoch, s.busy = True, 0, False
    s.history, s.player, s.journal = [], Playback(), Mock()
    ear = Mock()
    ear.transcribe.side_effect = texts
    s.turns = Turns(Mock(side_effect=lambda x: float(x.max())), ear, worker)
    s.audio = Audio(s.player, 24000, False)
    s.audio.mic = s.audio.speaker = SimpleNamespace(active=True, close=lambda: None)
    return s


def batch(session, blocks):
    for frame in blocks:
        session.audio.capture(frame[:, None], FRAME, None, None)
    session.tick()


class TurnGateTests(unittest.TestCase):
    def test_hesitation_after_a_question_can_be_retracted_before_playback(self):
        final = "嗯，先等我一下，你觉得明天会下雨吗"
        s = fixture("嗯。", final)
        s.prefs, s.rate = Preferences(private_mode=True, captions=True), 24000
        s.context = Context(s.prefs)
        s.context.last_answer = "还有别的问题吗？"
        batch(s, [VOICE]*10 + [QUIET]*17)
        self.assertFalse(s.busy or s.draft)
        batch(s, [QUIET]*8)
        self.assertEqual(s.draft, "嗯。")
        provisional = s.epoch
        self.assertTrue(s.player.append(provisional, "不应播出", np.ones(240)))
        batch(s, [QUIET]*9)
        self.assertFalse(s.busy)
        self.assertTrue(s.player.paused)
        batch(s, [VOICE]*9)
        self.assertFalse(s.player.staged())
        self.assertFalse(s.player.append(provisional, "旧草稿", np.ones(240)))
        batch(s, [QUIET]*32)
        self.assertTrue(s.busy)
        self.assertEqual(s.question, final)
        captions = []
        while not s.bus.empty():
            kind, data = s.bus.get_nowait()
            if kind == "caption":
                captions.append(data)
        self.assertEqual(captions, [("你", final)])
        s.journal.record.assert_not_called()

    def test_single_hum_only_answers_an_actual_question_after_waiting(self):
        for previous, expected in (("还想继续听吗？", True), ("故事讲完了。", False)):
            s = fixture("嗯")
            s.context, s.rate = Context(Preferences(private_mode=True)), 24000
            s.context.last_answer = previous
            batch(s, [VOICE]*11 + [QUIET]*20)
            batch(s, [QUIET]*15)
            self.assertFalse(s.busy)
            batch(s, [QUIET])
            self.assertEqual(s.busy, expected)
            self.assertEqual(s.requests.qsize(), int(expected))
            if expected:
                self.assertEqual(s.requests.get_nowait()[2], "嗯")

    def test_hum_during_playback_keeps_short_resume_window(self):
        s = fixture("嗯")
        for frame in [VOICE]*10 + [QUIET]*12:
            self.assertIsNone(s.turns.feed(frame, lambda: None, during_reply=True))
        self.assertEqual(s.turns.feed(QUIET, lambda: None, during_reply=True), "嗯")

    def test_conditional_survives_vad_delay_after_a_breath(self):
        for prefix in ("要是明天下雨", "如果我迟到了", "假如要赶车"):
            final = prefix + "那怎么办"
            s = fixture(prefix, final)
            batch(s, [VOICE]*10)
            batch(s, [QUIET]*31)
            self.assertFalse(s.busy or s.draft)
            batch(s, [VOICE]*10)
            batch(s, [QUIET]*32)
            self.assertTrue(s.busy)
            self.assertEqual(s.question, final)

    def test_retraction_can_have_a_second_long_pause(self):
        for repair in ("算了", "不对", "说错了", "我改一下", "我重新说"):
            with self.subTest(repair=repair):
                start = "我选星期六"
                final = start + repair + "还是星期天"
                s = fixture(start, start + repair, final)
                s.turns.policy.mode = "adaptive"
                batch(s, [VOICE]*12 + [QUIET]*12)
                previous = s.epoch
                s.player.append(previous, "旧答案", np.ones(240))
                batch(s, [VOICE]*8 + [QUIET]*20)
                batch(s, [QUIET]*31)
                self.assertFalse(s.busy)
                self.assertIsNone(s.draft)
                self.assertFalse(s.player.staged())
                self.assertFalse(s.player.append(previous, "旧答案", np.ones(1)))
                s.journal.record.assert_not_called()
                batch(s, [VOICE]*10)
                batch(s, [QUIET]*32)
                self.assertTrue(s.busy)
                self.assertEqual(s.question, final)

    def test_retraction_without_replacement_is_bounded(self):
        s = fixture("先去公园", "先去公园算了")
        batch(s, [VOICE]*10 + [QUIET]*10)
        batch(s, [VOICE]*6 + [QUIET]*24)
        batch(s, [QUIET]*32)
        self.assertTrue(s.busy)
        self.assertEqual(s.question, "先去公园算了")

    def test_batching_does_not_split_a_continuation(self):
        blocks = [VOICE]*8 + [QUIET]*6 + [VOICE]*7
        for group in (1, 2, 6, 17, 32):
            with self.subTest(group=group):
                s = fixture("你好吗？", "你好吗？刚才没听清")
                for i in range(0, len(blocks), group):
                    batch(s, blocks[i:i+group])
                self.assertFalse(s.busy)
                self.assertIsNone(s.draft)
                self.assertEqual(len(s.turns.frames), len(blocks))
                self.assertFalse(s.history)
                batch(s, [QUIET]*32)
                self.assertEqual(s.question, "你好吗？刚才没听清")
                self.assertTrue(s.busy)

    def test_resume_after_deadline_in_same_batch(self):
        s = fixture("你好吗？", "你好吗？我很想你")
        batch(s, [VOICE]*9 + [QUIET]*5)
        first = s.epoch
        s.player.append(first, "丢弃", np.ones(240))
        batch(s, [QUIET]*29+[VOICE]*3)
        self.assertFalse(s.busy)
        self.assertFalse(s.player.staged())
        self.assertFalse(s.player.append(first, "忽略", np.ones(1)))
        s.journal.record.assert_not_called()

    def test_queue_overflow_discards_old_prefix_and_recovers(self):
        s = fixture("新问题")
        batch(s, [VOICE]*8+[QUIET]*24+[VOICE])
        self.assertFalse(s.busy)
        self.assertTrue(s.requests.empty())
        self.assertTrue(s.audio.q.empty())
        self.assertFalse(s.audio.overrun)
        batch(s, [VOICE]*8)
        batch(s, [QUIET]*32)
        self.assertEqual(s.question, "新问题")

    def test_device_overflow_drops_ready_draft(self):
        s = fixture("过期")
        batch(s, [VOICE]*8+[QUIET]*6)
        self.assertIsNotNone(s.draft)
        s.audio.capture(VOICE[:, None], FRAME, None, SimpleNamespace(input_overflow=True))
        s.tick()
        self.assertIsNone(s.draft)
        self.assertFalse(s.turns.frames)

    def test_async_asr_does_not_block_control_and_cannot_reuse_stale_results(self):
        entered, release = threading.Event(), threading.Event()
        lengths = []

        def decode(signal, _rate):
            lengths.append(len(signal))
            entered.set()
            if len(lengths) == 1:
                release.wait(2)
                return "先去吃饭"
            return "先去吃饭然后看电影"

        ear = SimpleNamespace(transcribe=decode)
        with closing(Recognition(ear)) as worker:
            s = fixture(worker=worker)
            try:
                batch(s, [VOICE]*10+[QUIET]*5)
                self.assertTrue(entered.wait(1))
                self.assertFalse(s.turns.pending.done())
                batch(s, [VOICE]*8 + [QUIET]*7)
                self.assertFalse(s.busy)
                self.assertTrue(s.requests.empty())
            finally:
                release.set()
            s.turns.pending.result(timeout=1)
            s.tick()  # No new mic block is needed to pick up the latest result.
            self.assertEqual(s.draft, "先去吃饭然后看电影")
            self.assertEqual(len(lengths), 2)
            self.assertGreater(lengths[1], lengths[0])

    def test_forced_boundary_is_bounded_while_waiting_for_recognition(self):
        s = fixture("长句")
        for _ in range(20):
            batch(s, [VOICE]*30)
        self.assertTrue(s.busy)
        self.assertEqual(s.question, "长句")
        self.assertFalse(s.turns.frames)

    def test_rapid_replacement(self):
        s = fixture()
        for i in range(64):
            s.heard(str(i))
            self.assertTrue(s.player.append(s.epoch, str(i), np.ones(240)))
        for i in range(1, s.epoch):
            self.assertFalse(s.player.append(i, "旧", np.ones(240)))
            s.player.finish(i)
        self.assertFalse(s.player.done)
        self.assertEqual(list(s.player.clips)[0][0], "63")


class DacTests(unittest.TestCase):
    def test_cancel_settles_only_phrases_past_device_clock(self):
        for cutoff, spoken in [(1.049, ""), (1.061, "甲"), (1.071, "甲乙")]:
            with self.subTest(cutoff=cutoff), patch("audio_stream.clock", return_value=1.) as now:
                s = fixture()
                s.heard("问题")
                for text in ("甲", "乙"):
                    s.player.append(s.epoch, text, np.ones(240))
                s.player.finish(s.epoch)
                s.player.fill(np.empty(480), delay=.05, rate=24000)
                now.return_value = cutoff
                s.cancel()
                s.journal.record.assert_called_once_with(
                    "问题", spoken, "complete" if spoken == "甲乙" else "interrupted")
                self.assertFalse(s.player.drain())
                self.assertEqual(s.history[-1]["content"] if s.history else "", spoken)

    def test_end_is_not_committed_until_estimated_dac_time(self):
        s = fixture()
        s.heard("问题")
        s.player.append(s.epoch, "你好", np.ones(240))
        s.player.finish(s.epoch)
        with patch("audio_stream.clock", return_value=3.) as now:
            s.player.fill(np.empty(240), delay=.02, rate=24000)
            s.tick()
            self.assertTrue(s.busy)
            s.journal.record.assert_not_called()
            now.return_value += .04
            s.tick()
            s.tick()
            s.journal.record.assert_called_once_with("问题", "你好", "complete")


class CancelTests(unittest.TestCase):
    def test_strata_interrupts_a_stalled_http_read(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            server.settimeout(3)
            stop = threading.Event()
            failures = []
            port = server.getsockname()[1]
            with patch("local_chat.strata_port", return_value=port), closing(LocalChat()) as chat:
                def ask():
                    try:
                        list(chat.reply([], "测试", stop.is_set))
                    except Exception as exc:
                        failures.append(exc)
                task = threading.Thread(target=ask, daemon=True)
                task.start()
                connection, _ = server.accept()
                with connection:
                    connection.settimeout(3)
                    self.assertIn(b"POST", connection.recv(8192))
                    stop.set()
                    chat.cancel_pending()
                    task.join(timeout=1)
                    self.assertFalse(task.is_alive())
                    self.assertIsNone(chat.active_socket)
                    self.assertFalse(failures)

    def test_no_request_if_already_cancelled(self):
        with patch("local_chat.http.client.HTTPConnection") as conn, closing(LocalChat()) as chat:
            self.assertEqual(list(chat.reply([], "测试", lambda: True)), [])
            conn.assert_not_called()


if __name__ == "__main__":
    unittest.main()
