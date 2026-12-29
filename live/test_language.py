"""Synthetic Mandarin turn-taking and read-aloud regression cases."""
import queue
import unittest
from unittest.mock import Mock

import local_env
import numpy as np

from context import Context
from delivery import Delivery
from pause_model import PausePolicy, confidence, pitch, contour
from preferences import Preferences
from serena import Serena, grouped_clauses
from speech_text import pronounce, units, codec_budget
from tempo import Tempo
from voice_session import VoiceSession, Playback
from voice_turns import wait_frames, interjection


class LanguageTests(unittest.TestCase):
    def test_gpu_grouping_keeps_first_response_streaming_and_original_text(self):
        first = "我知道。"
        tail = ["没事。", "慢慢说。", "我一直在听。", "明天八点半再走也来得及。", "好。"]
        seen = []
        def pieces():
            yield first
            seen.append(True)
            yield from tail
        groups = grouped_clauses(pieces())
        self.assertEqual(next(groups), first)
        self.assertFalse(seen)
        rest = list(groups)
        self.assertEqual("".join(rest), "".join(tail))
        self.assertLess(len(rest), len(tail))
        self.assertTrue(all(len(part) <= 20 for part in rest))
        self.assertEqual(list(grouped_clauses([])), [])

    def test_only_streamed_gpu_answers_use_the_opening_buffer(self):
        s = VoiceSession.__new__(VoiceSession)
        s.epoch, s.closed, s.instruct, s.dynamic = 5, Mock(), "", False
        s.closed.is_set.return_value = False
        s.player = Mock()
        s.player.append.return_value = True
        s.voice, s.chat = Mock(device="torch-cuda"), Mock()
        s.voice.stream.side_effect = lambda text, emit, *_args, **_kw: emit(np.ones(240), text)
        def reply(*_args, splitter, **kwargs):
            return splitter(["好的。", "看这里。", "仔细听。", "听到了吗？"])
        s.chat.reply.side_effect = reply
        s.generate(5, [], "给个例子")
        self.assertEqual([(c.args[0], c.kwargs["opening"]) for c in s.voice.stream.call_args_list],
                         [("好的。", True), ("看这里。仔细听。听到了吗？", False)])
        s.voice.stream.reset_mock()
        s.generate(5, [], "一加二", local="三。")
        self.assertFalse(s.voice.stream.call_args.kwargs["opening"])
        s.voice.device = "cpu"
        s.voice.stream.reset_mock()
        s.generate(5, [], "再来一次")
        self.assertEqual(s.voice.stream.call_count, 4)
        self.assertNotIn("opening", s.voice.stream.call_args.kwargs)

    def test_serena_accelerated_lead_and_cancellation(self):
        voice = Serena.__new__(Serena)
        voice.engine = Mock()
        voice.instruct = None
        wave = np.sin(np.arange(4800) * .06).astype("f")
        for speed, text, opening, immediate in ((1., "好呀。", False, True),
                                                (1., "我刚学会了滑雪。", True, True),
                                                (1., "好呀。", True, False),
                                                (1.05, "没问题。", True, False),
                                                (1.2, "没问题。", False, False)):
            voice.speed = speed
            packets = []
            def say(_, emit, *, cancelled, tail, instruct):
                emit(wave)
                self.assertEqual(bool(packets), immediate)
                emit(wave)
                tail(wave)
            voice.engine.say.side_effect = say
            voice.stream(text, lambda data, end: packets.append((data, end)), opening=opening)
            self.assertEqual([s for _, s in packets if s], [text])
            self.assertAlmostEqual(sum(len(x) for x, _ in packets)*speed, len(wave)*3, delta=490)
            self.assertTrue(np.isfinite(np.concatenate([x for x, _ in packets])).all())
        stopped = False
        def revoked(_, emit, *, cancelled, tail, instruct):
            nonlocal stopped
            emit(wave)
            stopped = True
            tail(wave)
        voice.engine.say.side_effect = revoked
        voice.stream("新的片段。", self.fail, cancelled=lambda: stopped, opening=True)

    def test_streaming_loop_guard_and_explicit_repetition(self):
        text = "竹子是竹子，" * 10
        self.assertEqual("".join(Delivery(None, False).split(iter(text))), "竹子是竹子，" * 2)
        self.assertFalse(list(Delivery(None, True).split(["【常】", "春夏秋冬" * 40])))
        quoted = Delivery(None, False, question="重复十遍")
        self.assertEqual("".join(quoted.split([text])), text)
        number = "号码是123412341234。"
        self.assertEqual("".join(Delivery(None, False).split(iter(number))), number)
        ordinary = "到了山脚，风变小了。山脚有条小路，有人正沿着小路回家。"
        self.assertEqual("".join(Delivery(None, False).split(iter(ordinary))), ordinary)

    def test_acknowledgements_with_a_leading_filler_are_still_bounded(self):
        for s in ("呵，对。", "呵呵对", "啊对啊", "嗯没错", "嗯嗯", "哦，是的", "对对对"):
            self.assertTrue(interjection(s), s)
        for s in ("不对", "对了", "对了我想问", "对不对", "做得对", "嗯，还是改到明天", "好的请停一下"):
            self.assertFalse(interjection(s), s)
        c = Context(Preferences())
        self.assertFalse(c.accepts("呵呵对"))
        c.last_answer = "还想继续听吗？"
        self.assertTrue(c.accepts("呵呵对"))
        c.last_answer = "这件事要从头说起。"
        self.assertTrue(c.accepts("你继续"))

    def test_numbers_time_acronyms(self):
        for source, target in (
                ("2026-01-08", "二零二六年一月八日"),
                ("2024/2/29", "二零二四年二月二十九日"),
                ("现在 12:09", "现在 十二点零九分"),
                ("２０２７年", "二零二七年"),
                ("８：００", "八点整"),
                ("-1.5°C", "负一点五摄氏度"),
                ("95.5%", "百分之九十五点五"),
                ("12,000,006", "一千二百万零六"),
                ("100100001", "一亿零一十万零一"),
                ("12345678900", "一二三四五六七八九零零"),
                ("8+9=17", "八加九等于十七"),
                ("USB 和 GPU", "U S B 和 G P U"),
                ("OpenAI 在 2026 年", "OpenAI 在 二零二六年"),
                ("版本 v1.0.0", "版本 V 一点零点零"),
                ("音乐银行重庆", "音乐银行重庆")):
            self.assertEqual(pronounce(source), target)

    def test_leading_breath_is_not_a_question_or_an_affirmation(self):
        ctx = Context(Preferences())
        ctx.last_answer = "要继续听吗？"
        for word in ("呵", "呵呵", "呵，呵呵。", "哼"):
            self.assertTrue(interjection(word))
            self.assertFalse(ctx.accepts(word))
        self.assertTrue(ctx.accepts("呵呵，你说的对"))
        self.assertTrue(ctx.accepts("呵，对"))

    def test_bounded_units_preserve_captions(self):
        for text in ("明天 08:20 再见。", "这个城市有12345678人。" * 5, "地址" + "8"*120):
            parts = list(units(text))
            self.assertEqual("".join(source for _,source in parts), text)
            self.assertTrue(all(len(voice) <= 30 for voice,_ in parts))

    def test_codec_guard_and_punctuation_at_split(self):
        for value in ("晴"*30+"。", "。" * 31 + "再来。", "每年增长 89.25%，" * 6,
                      "从 2027 年到 2028 年日落时间一样吗？"*2, "1"*92+"！！"):
            parts = list(units(value))
            self.assertEqual("".join(original for _,original in parts), value)
            for spoken, _ in parts:
                self.assertRegex(spoken, r"\w")
                self.assertLessEqual(len(spoken), 30)
        self.assertEqual(list(units("！！ ... ")), [])
        self.assertEqual(codec_budget("等一下。"), 37)
        self.assertGreaterEqual(codec_budget("好。"), 20)
        self.assertEqual(codec_budget("长" * 50), 160)

    def test_tempo_preserves_pitch_and_stream_boundaries(self):
        wave = np.sin(np.arange(48000)*2*np.pi*200/24000).astype(np.float32)
        for speed in (.85, 1., 1.2):
            for step in (97, 1024, 99999):
                t = Tempo(speed)
                result = np.concatenate([t.feed(wave[i:i+step], i+step >= len(wave))
                                         for i in range(0,len(wave),step)])
                self.assertAlmostEqual(len(result)*speed/len(wave), 1, delta=.02)
                f = np.argmax(abs(np.fft.rfft(result))) * 24000 / len(result)
                self.assertAlmostEqual(f, 200., delta=1.)
                self.assertLess(np.max(abs(np.diff(result))), .06)

    def test_pitch_weak_evidence(self):
        voice = [np.sin(2*np.pi*np.arange(512)*hz/16000).astype("f")
                 for hz in [160,160,160,175,190,200,200]]
        self.assertIsNone(pitch(np.zeros(512, "f")))
        self.assertAlmostEqual(pitch(voice[-1]), 200, delta=4)
        self.assertEqual(contour(voice), 1)
        self.assertEqual(contour(voice[::-1]), -1)
        p = PausePolicy("adaptive")
        self.assertLessEqual(abs(p.frames(19,"到家了",voice,False)
                                 - p.frames(19,"到家了",[],False)), 1)

    def test_wait_gives_space_for_slow_speakers_and_corrections(self):
        p = PausePolicy("adaptive")
        def wait(text):
            return p.frames(wait_frames(text), text, [], False)
        self.assertLess(confidence("我刚才说到"), confidence("我懂了"))
        before = wait("我很开心")
        for _ in range(3):
            p.resumed(20)
            p.completed("我很开心", 76)
        self.assertGreaterEqual(wait("我很开心"), 24)
        self.assertGreater(wait("我很开心"), before)
        self.assertLessEqual(wait("明天星期几"), 8)
        self.assertLessEqual(wait("停一下"), 6)
        p.clear()
        self.assertEqual(wait("我很开心"), before)
        for mode in ("quick", "standard", "patient", "adaptive"):
            p = PausePolicy(mode)
            for unfinished in ("如果你有时间", "我刚才说的是", "改成", "不对", "我还没有说完"):
                self.assertGreaterEqual(wait(unfinished), 26, (mode,unfinished))

    def test_only_an_unresolved_mid_turn_retraction_gets_extra_time(self):
        for mode in ("quick", "standard", "patient", "adaptive"):
            policy = PausePolicy(mode)
            for text in ("算了", "等一下", "实在不行就算了", "这个对不对", "我是说错了吗",
                         "我想去看电影算了还是去散步吧", "听我说我说错了明天才开会"):
                self.assertLess(policy.frames(wait_frames(text), text, [], True), 40, (mode, text))
            self.assertLess(policy.frames(19, "这件事算了", [], False), 40)
            self.assertGreater(policy.frames(19, "这件事算了", [], True), 51)

    def test_backchannel_is_quiet_local_and_revocable(self):
        s = VoiceSession.__new__(VoiceSession)
        s.prefs = Preferences(feedback=True)
        s.context = Context(s.prefs)
        s.interruptions, s.busy, s.epoch = True, False, 0
        s.audio, s.player = Mock(overrun=False), Playback()
        s.turns = Mock(quiet=20, required=40, preview="让我想想")
        s.feedback_pcm = np.ones(480, "f")*.1
        s.requests, s.journal = queue.SimpleQueue(), Mock()
        s.bus = queue.SimpleQueue()
        s._feedback()
        self.assertTrue(s.feedback_active)
        s.invalidate()
        self.assertFalse(s.feedback_active)
        out = np.ones(240)
        s.player.fill(out)
        self.assertFalse(out.any())
        s._feedback()
        self.assertFalse(s.feedback_active)
        s.heard("让我想想")
        self.assertTrue(s.requests.empty())
        s.journal.record.assert_not_called()


if __name__ == "__main__":
    unittest.main()
