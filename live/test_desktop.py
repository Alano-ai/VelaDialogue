"""Privacy, locally managed context and device lifecycle. No real inputs or history."""
from dataclasses import asdict
from pathlib import Path
import queue
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
import weakref
from unittest.mock import Mock, patch

import local_env
from arithmetic import calculate, operand
from speech_text import integer
from audio_stream import DeviceLost, Playback
from context import Context, note_action, notes_at, save_notes
from preferences import Preferences
from turn_log import TurnLog, history_at
from voice_app import Controller, Orb
from voice_session import VoiceSession


class ArithmeticTests(unittest.TestCase):
    def test_canonical_round_trip(self):
        for value in range(10000):
            phrase = integer(str(value))
            self.assertEqual(operand(phrase), value, phrase)

    def test_exact_and_bounded(self):
        for text, result in (
                ("这是一道数学题，八加九等于几？", "八加九等于十七。"),
                ("请问十减去十二是多少呀", "十减十二等于负二。"),
                ("帮我算一算６ × １７", "六乘以十七等于一百零二。"),
                ("算算七除以八", "七除以八等于零点八七五。"),
                ("两百除以三等于多少", "二百除以三等于三分之二百。"),
                ("十除以零等于什么", "零不能作为除数。"),
                ("9/6=?", "九除以六等于一点五。"),
                ("9999乘9999等于几", "九千九百九十九乘以九千九百九十九等于九千九百九十八万零一。")):
            self.assertEqual(calculate(text), result, text)

    def test_relative_weekday_requires_an_explicit_anchor(self):
        for anchor, expected in (
                ("假如今天是星期五，那后天是星期几？", "后天是星期日。"),
                ("如果今天周日明天周几", "明天是星期一。"),
                ("昨天是礼拜天，前天是礼拜几", "前天是星期六。"),
                ("今天星期一，三天前周几", "三天前是星期五。"),
                ("今天是周3，十天后星期几呢", "十天后是星期六。"),
                ("如果今天是周五，后天我该怎么安排行程", None),
                ("今天星期几", None), ("昨天是周六三天后是周几", None)):
            self.assertEqual(calculate(anchor), expected)

    def test_no_accidental_calculation_in_free_speech(self):
        for text in ("八加九", "一百二加三等于几", "明天下午三点半", "2026-12-30",
                     "我问他八加九等于几", "不要告诉我一加二等于几", "一加二等于几再乘三",
                     "1 2+3是多少", "七除二等于几", "一万加一等于多少", "01+3=?",
                     "八加九等于几，解释一下", "把八加九等于几翻译成英文", "0.2加零点一等于几"):
            self.assertIsNone(calculate(text), text)


class MemoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/"测试"/"notes.json"

    def session(self, **kwargs):
        s = VoiceSession.__new__(VoiceSession)
        s.prefs = Preferences.parse(kwargs)
        s.context = Context(s.prefs, path=self.path)
        s.epoch, s.rate, s.busy = 0, 24000, False
        s.requests, s.bus = queue.SimpleQueue(), queue.SimpleQueue()
        s.history, s.journal, s.turns = [], Mock(), Mock(asr_ms=20)
        s.interruptions, s.player = True, Playback()
        s.audio = Mock()
        return s

    def test_settings_formats_ranges_and_window_privacy(self):
        prefs = Preferences(persona="温和", microphone="录音端点", position=False)
        prefs.save(self.path)
        self.assertEqual(Preferences.load(self.path), prefs)
        self.assertTrue({"microphone", "speaker", "persona", "remember"}.isdisjoint(prefs.window()))
        for patchset in (dict(speed=True), dict(audio="x"), dict(history_limit=-1),
                         dict(idle_fps=120), dict(cpu_threads=0), dict(memory=True),
                         dict(color="other"), dict(audio="compat"), dict(speaker="bad\0")):
            with self.assertRaises(ValueError):
                Preferences.parse({**asdict(prefs), **patchset})
        self.assertEqual(Preferences(private_mode=True, remember=True).keep, 0)
        self.assertEqual(Preferences(history_limit=0).keep, 0)
        self.assertTrue(Preferences(interruptions="on").override("interruptions", False))

    def test_private_no_disk_or_prompt_leak(self):
        s = self.session(private_mode=True, remember=True)
        save_notes({"称呼": "小王"}, self.path)
        original = self.path.read_bytes()
        self.assertEqual(s.context.prompt("我叫什么"), "")
        s.heard("请记住我叫小林")
        self.assertIn("关闭", s.requests.get()[4])
        self.assertEqual(self.path.read_bytes(), original)
        s.spoken = "没有修改。"
        s.cancel()
        self.assertFalse(s.history)
        s.journal.record.assert_not_called()
        with patch("voice_session.settings.selected") as selected, patch("voice_session.chat_for"), \
                patch("voice_session.TurnLog") as log, patch("voice_session.threading.Thread"):
            from settings import preset
            selected.return_value = preset("starter")
            live = VoiceSession(s.prefs)
            log.assert_not_called()
            self.assertTrue(live.chat.private_mode)

    def test_no_write_until_commit_no_model_side_effect(self):
        s = self.session(remember=True)
        s.prepare("请记住我叫小林")
        self.assertTrue(s.requests.empty())
        self.assertFalse(self.path.exists())
        s.heard("请记住我叫小林")
        assert "记住" in s.requests.get()[4]
        self.assertEqual(notes_at(self.path), {"称呼": "小林"})
        s.spoken = "记住了。"
        s.cancel()
        self.assertFalse(s.history)
        self.assertIn("称呼=小林", s.context.prompt("你知道我叫什么吗"))
        s.heard("记住我的名字改为小陈")
        self.assertEqual(notes_at(self.path), {"称呼": "小陈"})
        s.cancel()
        s.heard("忘记我的名字")
        self.assertFalse(notes_at(self.path))
        self.assertNotIn("小陈", s.context.prompt("我的名字"))
        s.journal.record.assert_not_called()

    def test_correction_and_field_limits(self):
        self.assertEqual(note_action("记住我叫林林，不对，我叫小云"), ("set", "称呼", "小云"))
        self.assertEqual(note_action("记住我叫林林，不对，改成小云"), ("set", "称呼", "小云"))
        self.assertEqual(note_action("记住我喜欢喝茶，不对，喝水"), ("set", "偏好", "喝水"))
        for suffix in ("，不对", "，算了", "吗", "？", "，说错了", "，算了别记了", "，不对，不用记"):
            self.assertEqual(note_action("记住我叫林林"+suffix), ("clarify", "", ""), suffix)
        self.assertIsNone(note_action("如果我说记住我叫林林"))
        self.assertIsNone(note_action("我喜欢喝茶"))
        for bad in [{" ": "空"}, {"x": ""}, {"x": 0}, {"x": "值"*101}, {"x": "1", " x": "2"}]:
            with self.assertRaises(ValueError):
                save_notes(bad, self.path)
        self.assertFalse(self.path.exists())

    def test_note_visibility_is_explicit_for_external_services(self):
        save_notes({"偏好": "茶叶"}, self.path)
        for allow in (True, False):
            c = Context(Preferences(remember=True, share_notes=allow), external=True, path=self.path)
            self.assertEqual("茶叶" in c.prompt("偏好"), allow)

    def test_external_chat_only_receives_final_turns(self):
        s = self.session(remember=True, share_notes=True)
        s.context.external = True
        s.prepare("我原本想说")
        self.assertTrue(s.requests.empty())
        self.assertIsNone(s.draft)
        s.heard("还是明天再说吧")
        self.assertEqual(s.requests.get_nowait()[2], "还是明天再说吧")
        self.assertTrue(s.requests.empty())

    def test_history_keeps_complete_recent_pairs_within_budget(self):
        entries = [dict(role=("user", "assistant")[i%2], content=str(i)) for i in range(12)]
        self.assertEqual(Context.recent(entries), entries[-8:])
        self.assertEqual(Context.recent(entries[:-1]), entries[2:-2])
        self.assertFalse(Context.recent(entries[:1]))
        entries[-1]["content"] = "长"*2000 + "修正"
        entries[-2]["content"] = "问"*1800
        recent = Context.recent(entries)
        self.assertEqual([v["role"] for v in recent], ["user", "assistant"])
        self.assertLessEqual(sum(len(v["content"]) for v in recent), 1400)
        self.assertTrue(recent[-1]["content"].endswith("修正"))
        self.assertEqual(len(entries[-2]["content"]), 1800)

    def test_failed_device_initialization_releases_both_endpoints(self):
        s = self.session()
        s.audio = None
        original = s.player
        with patch("voice_session.Audio") as factory:
            device = factory.return_value
            device.native.reset.side_effect = OSError("device lost")
            with self.assertRaises(OSError):
                s.start()
            device.close.assert_called_once()
            self.assertIs(s.player, original)
            self.assertIsNone(s.audio)

    def test_calculated_answers_obey_playback_and_history_policy(self):
        s = self.session()
        s.prepare("一加九等于几")
        self.assertEqual(s.requests.get_nowait()[4], "一加九等于十。")
        s.heard("一加八等于几")
        reply = s.requests.get_nowait()[4]
        self.assertEqual(reply, "一加八等于九。")
        s.journal.record.assert_not_called()
        s.spoken = reply
        s.remember()
        s.journal.record.assert_called_once_with("一加八等于几", reply, "complete")
        self.assertEqual(s.history[-1]["content"], reply)
        external = self.session()
        external.context.external = True
        external.heard("一加九等于几")
        self.assertIsNone(external.requests.get_nowait()[4])

    def test_temporary_summary_bounded_and_corrected(self):
        c = Context(Preferences(persona="直截了当"), path=self.path)
        c.observe("周四下午三点开会", "好。")
        c.observe("不对，改到周五，不是周四", "周五。")
        c.observe("我叫小李", "知道了。")
        for i in range(40):
            c.observe("今天好开心", "好呀。", "话题" + str(i))
        prompt = c.prompt("哪天开会")
        self.assertNotIn("周四", prompt)
        for detail in ("周五", "下午三点", "小李", "话题39", "直截了当"):
            self.assertIn(detail, prompt)
        self.assertEqual(len(c.excerpts), 5)
        c.reset()
        self.assertNotIn("周五", c.prompt("哪天开会"))
        self.assertFalse(self.path.exists())

    def test_question_changes_backchannel_meaning(self):
        s = self.session()
        for piece in ("哼", "嗯嗯", "哦"):
            s.prepare(piece)
            s.heard(piece)
        self.assertTrue(s.requests.empty())
        s.context.last_answer = "还需要听一个例子吗？"
        s.heard("嗯")
        self.assertTrue(s.busy)
        self.assertEqual(s.requests.get()[2], "嗯")

    def test_clipped_interruption_yields_the_floor_only_during_an_answer(self):
        s = self.session()
        s.heard("给我讲个故事")
        s.requests.get_nowait()
        s.spoken = "从前有一座山。"
        s.heard("一下。")
        self.assertFalse(s.busy)
        self.assertTrue(s.requests.empty())
        s.heard("一下")
        self.assertEqual(s.requests.get_nowait()[2], "一下")
        s.spoken = "需要敲几下？"
        s.heard("一下")
        self.assertEqual(s.requests.get_nowait()[2], "一下")
        s.spoken = "然后我们继续。"
        s.heard("帮我算一下")
        self.assertEqual(s.requests.get_nowait()[2], "帮我算一下")

    def test_emphatic_endings_and_hums_do_not_start_a_reply(self):
        s = self.session()
        for previous in ("它能吃好几个小时呢。", "你知道吗？它住在竹林里。"):
            s.context.last_answer = previous
            for piece in ("哼", "嗯", "唔", "呃"):
                s.prepare(piece)
                s.heard(piece)
                self.assertTrue(s.requests.empty(), (previous, piece))
        for previous in ("要不要接着听？", "还想听一个吗。", "我喜欢夏天，你呢？"):
            s.context.last_answer = previous
            self.assertFalse(s.context.accepts("哼"))
            self.assertTrue(s.context.accepts("嗯"))
        s.heard("这盆薄荷终于发芽了")
        self.assertEqual(s.requests.get_nowait()[2], "这盆薄荷终于发芽了")

    def test_failure_before_commit_retains_speech(self):
        s = self.session()
        s.prepare("让我来介绍这本书")
        self.assertFalse(s.handle_failure())
        self.assertIsNone(s.draft)
        self.assertTrue(s.draft_failed)
        s.turns.reset.assert_not_called()
        s.journal.record.assert_not_called()

    def test_hangup_releases_stream_even_if_settling_an_answer_fails(self):
        s = self.session()
        s.context.observe("我叫小林", "你好。")
        s.history.append({"role": "user", "content": "测试内容"})
        s.requests.put((0, [], "尚未生成的回答"))
        s.player = Mock()
        s.player.reset.side_effect = OSError("test failure")
        s.thread, s.chat, s.closed = Mock(), Mock(), Mock()
        device = s.audio
        with self.assertRaises(OSError):
            s.close()
        device.close.assert_called_once()
        self.assertIsNone(s.audio)
        self.assertIsNone(s.requests.get_nowait())
        self.assertFalse(s.history or s.context.details)
        s.thread.join.assert_called_once()
        s.journal.close.assert_called_once()
        s.chat.close.assert_called_once()

    def test_hangup_discards_queued_text_even_before_the_worker_catches_up(self):
        s = self.session()
        s.history = [dict(role="user", content="前文"), dict(role="assistant", content="好。")]
        s.prepare("这句话还未说完")
        self.assertEqual(s.requests.qsize(), 1)
        s.disconnect()
        self.assertTrue(s.requests.empty())
        self.assertFalse(s.history)
        self.assertFalse(s.context.excerpts)
        self.assertIsNone(s.draft)
        s.journal.record.assert_not_called()

    def test_failed_close_discards_unfinished_input(self):
        s = self.session()
        s.audio.close.side_effect = OSError("disconnected")
        with self.assertRaises(OSError):
            s.disconnect()
        self.assertIsNone(s.audio)
        s.turns.reset.assert_called_once()
        s.turns.policy.clear.assert_called_once()

    def test_writer_drops_completed_history_after_flush(self):
        class Question(str):
            pass
        log = TurnLog(self.path, self.fail, limit=3)
        self.addCleanup(log.close)
        line = Question("一条模拟记录")
        ref = weakref.ref(line)
        log.record(line, "好。", "complete")
        del line
        log.flush()
        self.assertIsNone(ref())
        self.assertEqual(history_at(self.path)[0]["user"], "一条模拟记录")

    def test_history_uses_user_limit(self):
        log = TurnLog(self.path, self.fail, limit=3)
        for i in range(7):
            log.record(str(i), "嗯", "complete")
        log.close()
        self.assertEqual([v["user"] for v in history_at(self.path)], ["4", "5", "6"])


class CallPreferencesTests(unittest.TestCase):
    def simulate_start(self, reads, *, selection=None):
        # Both reads share a stamp to exercise a save in the idle polling window.
        orb = Orb.__new__(Orb)
        orb.process, orb.closed = Mock(), Mock()
        orb.closed.is_set.return_value = False
        orb.events = Mock()
        orb.events.get.side_effect = ["start", "closed"]
        session = Mock(audio=None, prefs=Preferences(position=False),
                       selection={"chat": "gguf"}, bus=queue.SimpleQueue())
        session.bus.put(("ready", ""))
        c = Controller(session)
        with patch("manage.revision", return_value=[None, None]), \
                patch("settings.selected", return_value=selection or session.selection), \
                patch.object(Preferences, "load", side_effect=reads):
            status = orb.serve(c)
        return status, session, c

    def test_just_saved_privacy_and_device_settings_take_effect_before_open(self):
        for change in (dict(private_mode=True), dict(microphone="chosen"), dict(history_limit=0)):
            status, session, _ = self.simulate_start(
                [Preferences(position=False), Preferences(position=False, **change)])
            self.assertEqual(status, "reload")
            session.start.assert_not_called()

    def test_changed_during_warmup_and_failed_read_must_not_open(self):
        status, session, _ = self.simulate_start([Preferences(position=False)], selection={"chat": "api"})
        self.assertEqual(status, "reload")
        session.start.assert_not_called()
        _, session, controller = self.simulate_start([Preferences(position=False), OSError("test")])
        session.start.assert_not_called()
        self.assertEqual(controller.snapshot()[0], "error")
        self.assertIn("未接通", controller.panel()["status"])

    def test_appearance_only_change_keeps_session(self):
        updated = Preferences(position=False, size=80, captions=True)
        status, session, _ = self.simulate_start([Preferences(position=False), updated])
        self.assertIsNone(status)
        session.start.assert_called_once()
        self.assertEqual(session.prefs, updated)


class RecoveryTests(unittest.TestCase):
    def setup_call(self, recover=True):
        s = Mock(audio=SimpleNamespace(input_level=0), prefs=Preferences(recover=recover),
                 bus=queue.SimpleQueue())
        s.release_device.side_effect = s.disconnect.side_effect = lambda: setattr(s, "audio", None)
        s.tick.side_effect = [DeviceLost(), None, None, None, None]
        c = Controller(s)
        c.ready = True
        c.tick()
        return c, s

    def test_recover_only_during_call_and_allow_hangup(self):
        c, s = self.setup_call()
        self.assertEqual(c.snapshot(), ("recover", 0))
        s.release_device.assert_called_once()
        s.disconnect.assert_not_called()
        c.command("hangup")
        self.assertEqual(c.snapshot(), ("idle", 0))
        c.tick()
        s.start.assert_not_called()
        s.disconnect.assert_called_once()

    def test_recover_and_resume(self):
        c, s = self.setup_call()
        c.retry_at = 0
        s.start.side_effect = lambda: setattr(s, "audio", SimpleNamespace(input_level=0))
        c.tick()
        self.assertEqual(c.snapshot(), ("listen", 0))
        self.assertIsNone(c.retry_at)
        s.disconnect.assert_not_called()

    def test_hangup_aborts_retry_and_releases_guard_if_cleanup_raises(self):
        for failure in ("device", "journal"):
            c, s = self.setup_call()
            guard = c.active_guard = Mock()
            guard.__exit__ = Mock()
            c.caption = "上次会话"
            if failure == "device":
                s.disconnect.side_effect = OSError("disconnect")
            else:
                s.journal.flush.side_effect = OSError("flush")
            with self.assertRaises(OSError):
                c.command("hangup")
            c.tick()
            self.assertIsNone(c.retry_at)
            self.assertIsNone(c.active_guard)
            self.assertFalse(c.caption)
            guard.__exit__.assert_called_once()
            s.journal.flush.assert_called_once()
            s.start.assert_not_called()

    def test_bounded_attempts_and_disabled_mode(self):
        c, s = self.setup_call(False)
        self.assertEqual(c.snapshot(), ("error", 0))
        self.assertIsNone(c.retry_at)
        c, s = self.setup_call()
        s.start.side_effect = OSError()
        for _ in c.backoff:
            c.retry_at = 0
            c.tick()
        self.assertIsNone(c.retry_at)
        self.assertEqual(c.snapshot(), ("error", 0))
        s.disconnect.assert_called_once()

    def test_caption_clears_on_hangup(self):
        s = Mock(audio=SimpleNamespace(input_level=0), prefs=Preferences(captions=True),
                 bus=queue.SimpleQueue())
        c = Controller(s)
        s.bus.put(("ready", ""))
        s.bus.put(("caption", ("你", "测试")))
        c.tick()
        self.assertIn("测试", c.panel()["caption"])
        c.command("hangup")
        self.assertFalse(c.panel()["caption"])


if __name__ == "__main__":
    unittest.main()
