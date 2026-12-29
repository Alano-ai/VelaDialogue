"""Run with the project runtime. No devices, microphone access, or network."""
import queue
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

import local_env
from voice_turns import FRAME, Turns, interjection, phrases, wait_frames
from voice_session import Playback, VoiceSession
import numpy as np


class VoiceTests(unittest.TestCase):
    def test_phrases(self):
        samples = ["彩虹是阳光穿过雨滴发生折射和反", "射后形成的。", "明天 12:", "30，行吗？"]
        self.assertEqual(list(phrases(samples)), [
            "彩虹是阳光穿过雨滴发生折射和反射后形成的。", "明天 12:30，", "行吗？"])

    def test_spoken_lead_in(self):
        self.assertEqual(list(phrases(["好呀，", "一起走走吧。"])), ["好呀，一起走走吧。"])
        self.assertEqual(list(phrases(["先去公园吧，", "再去吃饭。"])), ["先去公园吧，", "再去吃饭。"])

    def test_ellipsis_in_stream(self):
        self.assertEqual(list(phrases(["这个…", "…我想想。"])), ["这个…", "我想想。"])

    def test_serena_segments(self):
        from serena import Serena, short_parts
        voice = Serena.__new__(Serena)
        voice.engine = Mock()
        voice.instruct = None
        def say(text, emit, *, cancelled, tail, instruct):
            emit(np.ones(4))
            tail(np.ones(5))
        voice.engine.say.side_effect = say
        packets = []
        voice.stream("好呀。", lambda data, done: packets.append((len(data), done)))
        self.assertEqual(packets, [(4, ""), (5, "好呀。")])
        self.assertEqual(voice.render("好呀。").size, 9)
        long_text = "你想从哪儿开始，" * 14
        parts = list(short_parts(long_text))
        self.assertEqual("".join(parts), long_text)
        self.assertLessEqual(max(map(len, parts)), 32)
        voice.stream("不用读。", self.fail, cancelled=lambda: True)
        self.assertEqual(voice.engine.say.call_count, 2)

    def test_streamed_phrase_history(self):
        p = Playback()
        p.append(0, "", np.ones(5))
        p.append(0, "说完了。", np.ones(5))
        p.fill(np.zeros(5))
        self.assertEqual([k for k, _ in p.drain()], ["first"])
        p.fill(np.zeros(5))
        self.assertEqual(list(p.drain()), [("phrase", "说完了。")])
        p.append(0, "", np.ones(3))
        p.fill(np.zeros(3))
        p.reset(1)
        self.assertFalse(p.append(0, "未说完。", np.ones(3)))
        self.assertFalse(p.drain())

    def test_short_clauses_remain_together(self):
        from voice_session import answer
        chat = Mock()
        answer(chat, [], '今天呢', lambda: False)
        split = chat.reply.call_args.kwargs['splitter']
        self.assertEqual(list(split(['今天有点累，', '想早点睡。'])), ['今天有点累，想早点睡。'])

    def test_tone_stream_and_fallback(self):
        from delivery import Delivery, STYLES
        for tokens, expected, name in [
            (["【","悦","】太好","了。","【趣】聊聊吧。"],["太好了。","聊聊吧。"],"悦"),
            (["[柔]","\n","我在听呢。"],["我在听呢。"],"柔"),
            (["【其他】你好。"],["你好。"],"常"),
            (["你好。"],["你好。"],"常")]:
            d = Delivery("放松")
            self.assertEqual(list(d.split(tokens)),expected)
            self.assertEqual(d.name,name)
            self.assertEqual(d.instruction,STYLES[name] or "放松")

    def test_adaptive_pause_does_not_leak_to_next_question(self):
        s = self.turn_session("我刚才说", "我刚才说的是蓝色", "今天星期几")
        self.push_frames(s, 6, True)
        self.push_frames(s, 8)
        self.push_frames(s, 6, True)
        self.push_frames(s, 20)
        self.assertTrue(s.turns.continued)
        s.player.append(s.epoch, "好的", np.ones(120))
        self.push_frames(s, 3)
        self.assertFalse(s.busy)
        self.push_frames(s, 1)
        self.assertTrue(s.busy)
        self.assertFalse(s.turns.continued)
        s.cancel()
        self.push_frames(s, 6, True)
        self.push_frames(s, 7)
        s.player.append(s.epoch, "星期日", np.ones(120))
        self.push_frames(s, 1)
        self.assertEqual(s.question, "今天星期几")

    def test_turn_semantics(self):
        for text in ("假如明天有空", "一个箱子里有四个球", "八点出发路上三十分钟", "我是说如果", "不对"):
            self.assertGreater(wait_frames(text), 20, text)
        for text in ("我应该几点出发", "要选哪一个呢", "等一下", "那明天星期几"):
            self.assertLessEqual(wait_frames(text), 8, text)
        self.assertGreater(wait_frames("今天好累"), wait_frames("今天好累呀"))
        self.assertGreater(wait_frames("我还没说完"), wait_frames("我买了跑步机"))

    def test_metadata_does_not_reach_voice(self):
        from delivery import Delivery
        for field in ['"categories": [{"severity": "low"}]', '【清】{"response": 3}', '"content": "文字"']:
            result = list(Delivery("").split(iter(field)))
            self.assertEqual(result, [])
        self.assertEqual(list(Delivery("").split(["（悦）今天真好。"])), ["今天真好。"])
        self.assertEqual(list(Delivery("").split(["<清>下午三点。"])), ["下午三点。"])
        self.assertEqual(list(Delivery("").split(["【清】>你说的是绿色。"])), ["你说的是绿色。"])
        self.assertEqual(list(Delivery("").split(["[(clear)]先走。"])), ["先走。"])
        self.assertEqual(list(Delivery("").split(["[(multimodalchatthink1)]", "\n", "知道了。"])), ["知道了。"])
        self.assertEqual(list(Delivery("").split(["下午 3:20 再来。"])), ["下午 3:20 再来。"])

    def test_empty_reply_retries_only_before_audio(self):
        from voice_turns import PROMPT
        s = self.turn_session()
        s.closed = Mock()
        s.closed.is_set.return_value = False
        s.instruct, s.dynamic = "", True
        s.voice, s.chat = Mock(), Mock()
        def speak(text, emit, cancelled, **kwargs):
            emit(np.ones(120), text)
        s.voice.stream.side_effect = speak
        attempts = iter([["【清】"], ["有空去走走。"]])
        def reply(*args, splitter, **kwargs):
            return splitter(next(attempts))
        s.chat.reply.side_effect = reply
        s.generate(0, [], "你想做什么")
        self.assertEqual(s.chat.reply.call_count, 2)
        self.assertEqual(s.chat.reply.call_args.kwargs["prompt"], PROMPT)
        self.assertEqual(s.voice.stream.call_count, 1)
        self.assertEqual(s.player.clips[0][0], "有空去走走。")
        s.chat.reply.reset_mock()
        s.player.reset(0)
        attempts = iter([["【悦】你好。"]])
        s.generate(0, [], "你好")
        self.assertEqual(s.chat.reply.call_count, 1)

    def turn_session(self, *transcripts):
        s = VoiceSession.__new__(VoiceSession)
        s.requests, s.bus = queue.SimpleQueue(), queue.SimpleQueue()
        s.interruptions, s.epoch, s.busy = True, 0, False
        s.history, s.player, s.journal = [], Playback(), Mock()
        ear = Mock()
        ear.transcribe.side_effect = transcripts
        s.turns = Turns(Mock(side_effect=lambda x: float(x.max())), ear)
        device = SimpleNamespace(active=True)
        s.audio = SimpleNamespace(q=queue.Queue(), overrun=False, speaker=device, mic=device, echo=None)
        return s

    def push_frames(self, s, count, speech=False):
        block = np.tile([.1, .9], FRAME//2).astype(np.float32) if speech else np.zeros(FRAME, np.float32)
        for _ in range(count):
            s.audio.q.put((block, None))
            s.tick()

    def test_draft_waits_and_commits_exactly_once(self):
        for enabled in (True, False):
            s = self.turn_session("今天好累")
            s.interruptions, s.mute_until = enabled, 0
            self.push_frames(s, 7, True)
            self.push_frames(s, 6)
            key, _, question = s.requests.get_nowait()
            self.assertFalse(s.busy)
            self.assertEqual(question, "今天好累")
            s.player.append(key, "辛苦了", np.ones(240))
            s.player.finish(key)
            block = np.ones(240)
            s.player.fill(block)
            self.assertFalse(block.any())
            self.assertFalse(s.player.drain())
            self.push_frames(s, 16)
            self.assertFalse(s.busy)
            self.push_frames(s, 1)
            self.assertTrue(s.busy)
            self.assertTrue(s.requests.empty())
            s.player.fill(block)
            self.assertTrue(block.all())
            s.tick()
            s.journal.record.assert_called_once_with(question, "辛苦了", "complete")

    def test_resumption_revokes_unheard_audio_without_history(self):
        s = self.turn_session("我买了跑步机", "我买了跑步机现在晾衣服方便了")
        self.push_frames(s, 8, True)
        self.push_frames(s, 13)
        key = s.requests.get_nowait()[0]
        self.assertTrue(s.player.append(key, "旧", np.ones(80)))
        self.push_frames(s, 6, True)
        self.assertFalse(s.player.append(key, "旧", np.ones(80)))
        block = np.ones(80)
        s.player.fill(block)
        self.assertFalse(block.any())
        self.push_frames(s, 22)
        self.assertFalse(s.busy)
        s.player.append(s.epoch, "新", np.ones(240))
        s.tick()
        self.assertFalse(s.busy)
        self.assertTrue(s.player.paused)
        self.push_frames(s, 2)
        self.assertEqual(s.question, "我买了跑步机现在晾衣服方便了")
        self.assertEqual(s.requests.get_nowait(), (s.epoch, [], s.question))
        s.journal.record.assert_not_called()
        self.assertFalse(s.history)

    def test_incomplete_condition_and_stop_are_not_sent_early(self):
        s = self.turn_session("假如今天是星期五", "假如今天是星期五后天是星期几")
        self.push_frames(s, 7, True)
        self.push_frames(s, 18)
        self.assertTrue(s.requests.empty())
        self.push_frames(s, 8, True)
        self.push_frames(s, 9)
        s.player.append(s.epoch, "星期日", np.ones(240))
        s.tick()
        self.assertEqual(s.question, "假如今天是星期五后天是星期几")
        s = self.turn_session("等一下")
        self.push_frames(s, 8, True)
        self.push_frames(s, 15)
        self.assertTrue(s.requests.empty())
        self.assertFalse(s.busy)

    def test_resume_after_endpoint_before_first_audio(self):
        s = self.turn_session("今天好累", "今天好累我想安静一下")
        self.push_frames(s, 8, True)
        self.push_frames(s, 25)
        key = s.requests.get_nowait()[0]
        self.assertFalse(s.busy)
        self.assertTrue(s.player.append(key, "旧", np.ones(240)))
        # The audio thread delivered PCM and two input frames between UI ticks.
        block = np.tile([.1, .9], FRAME//2).astype(np.float32)
        for _ in range(2):
            s.audio.q.put((block, None))
        s.tick()
        self.assertFalse(s.player.clips)
        self.assertFalse(s.busy)
        self.push_frames(s, 34)
        self.assertEqual(s.question, "今天好累我想安静一下")
        self.assertTrue(s.busy)
        s.journal.record.assert_not_called()

    def test_draft_cancel_or_overrun_never_plays(self):
        for action in ("cancel", "overrun"):
            s = self.turn_session("刚出地铁")
            self.push_frames(s, 7, True)
            self.push_frames(s, 8)
            key = s.requests.get_nowait()[0]
            s.player.append(key, "旧", np.ones(240))
            if action == "overrun":
                s.audio.overrun = True
                s.tick()
            else:
                s.cancel()
            self.assertFalse(s.player.clips)
            self.assertFalse(s.player.append(key, "过期", np.ones(80)))
            s.tick()
            self.assertIsNone(s.draft)
            s.journal.record.assert_not_called()

    def test_wait(self):
        self.assertLess(wait_frames("好了吗？"), wait_frames("我打算明天去"))
        self.assertLess(wait_frames("我打算明天去"), wait_frames("我觉得……"))
        self.assertTrue(interjection("嗯嗯。"))
        self.assertFalse(interjection("嗯，等一下"))

    def test_continuation_invalidates_early_transcript(self):
        vad = Mock(side_effect=lambda x: float(np.max(x)))
        ear = Mock()
        ear.transcribe.side_effect = ["我觉得", "我觉得还不错"]
        turns = Turns(vad, ear)
        start = Mock()
        results = []
        voice = np.tile([.1, .9], FRAME//2).astype(np.float32)
        silence = np.zeros(FRAME, np.float32)
        for frame in [voice]*6+[silence]*14+[voice]*6+[silence]*10:
            result = turns.feed(frame, start)
            if result is not None:
                results.append(result)
        self.assertEqual(results, ["我觉得还不错"])
        start.assert_called_once()

    def test_suppressed_echo_cannot_complete_an_onset(self):
        turns = Turns(Mock(return_value=.94), Mock())
        start = Mock()
        sound = np.tile([.01, -.01], FRAME//2).astype(np.float32)
        for x in (sound,sound,np.zeros_like(sound),sound,sound):
            turns.feed(x,start,confirm=3)
        start.assert_not_called()
        turns.feed(sound,start,confirm=3)
        start.assert_called_once()

    def test_matching_playback_cannot_start_a_turn(self):
        turns = Turns(Mock(return_value=.92), Mock())
        start = Mock()
        sound = np.tile([.03, -.03], FRAME//2).astype(np.float32)
        for _ in range(7):
            turns.feed(sound,start,during_reply=True,playback_match=True)
        start.assert_not_called()
        turns.feed(sound,start,during_reply=True)
        turns.feed(sound,start,during_reply=True)
        start.assert_called_once()
        turns.feed(sound,start,during_reply=True,playback_match=True)
        self.assertGreaterEqual(len(turns.frames), 10)

    def test_noise_floor_stops_quiet_false_hits(self):
        turns = Turns(Mock(return_value=.96), Mock())
        turns.noise = .004
        start = Mock()
        noise = np.tile([.002,-.002],FRAME//2).astype(np.float32)
        for _ in range(12):
            turns.feed(noise,start,during_reply=True)
        start.assert_not_called()
        for _ in range(2):
            turns.feed(noise*4,start,during_reply=True)
        start.assert_called_once()

    def test_reference_is_captured_before_delayed_tick(self):
        from voice_session import Audio
        from scipy.signal import resample_poly
        a = Audio(Playback(),24000)
        x = np.random.default_rng(9).normal(0,.05,2400).astype(np.float32)
        for chunk in x.reshape(-1,240):
            a.echo.reference(chunk)
        mic = .4*resample_poly(x,2,3)[100:100+FRAME]
        a.capture(mic[:,None],FRAME,None,None)
        for _ in range(65):
            a.echo.reference(np.zeros(240,np.float32))
        frame,reference = a.q.get_nowait()
        self.assertFalse(a.echo.filter(frame, reference).any())
        self.assertTrue(a.echo.filter(frame).any())

    def test_silence_never_triggers(self):
        turns = Turns(Mock(return_value=0.), Mock())
        start = Mock()
        for _ in range(700):
            self.assertIsNone(turns.feed(np.zeros(FRAME, np.float32), start))
        start.assert_not_called()
        self.assertLessEqual(len(turns.pre), 9)

    def test_playback_continuity_and_cancel(self):
        p = Playback()
        p.append(0, "甲", np.ones(12))
        p.append(0, "乙", np.full(14, 2.))
        p.finish(0)
        buf = np.zeros(16)
        p.fill(buf)
        np.testing.assert_equal(buf, [1]*12+[2]*4)
        self.assertEqual([kind for kind, _ in p.drain()], ["first", "phrase"])
        p.pause(True)
        p.fill(buf)
        self.assertFalse(buf.any())
        p.pause(False)
        p.fill(buf)
        np.testing.assert_equal(buf, [2]*10+[0]*6)
        self.assertEqual(list(p.drain()), [("phrase", "乙"), ("end", None)])
        p.append(0, "旧", np.ones(50))
        p.reset(1)
        self.assertFalse(p.append(0, "旧", np.ones(50)))
        p.finish(0)
        p.fill(buf)
        self.assertFalse(buf.any())
        self.assertFalse(p.drain())

    def test_interruption_and_history(self):
        s = VoiceSession.__new__(VoiceSession)
        s.requests = queue.SimpleQueue()
        s.bus = queue.SimpleQueue()
        s.interruptions = True
        s.epoch, s.audio, s.busy, s.history = 0, None, True, []
        s.player = Playback()
        s.journal = Mock()
        s.question, s.spoken = "天气呢", "我看不到实时天气。"
        s.onset()
        self.assertTrue(s.player.paused)
        s.heard("嗯嗯")
        self.assertFalse(s.player.paused)
        self.assertEqual(s.epoch, 0)
        s.journal.record.assert_not_called()
        s.heard("等一下")
        s.journal.record.assert_called_once_with("天气呢", "我看不到实时天气。", "interrupted")
        self.assertFalse(s.busy)
        self.assertEqual(s.history[-1]["content"], "我看不到实时天气。")
        self.assertTrue(s.requests.empty())

    def test_new_question_replaces_pending_voice(self):
        s = VoiceSession.__new__(VoiceSession)
        s.requests, s.bus = queue.SimpleQueue(), queue.SimpleQueue()
        s.interruptions, s.busy = True, True
        s.epoch, s.audio, s.history = 0, None, []
        s.player = Playback()
        s.question, s.spoken = "上一句", "已经播完。"
        s.player.append(0, "还没播。", np.ones(256))
        s.onset()
        s.heard("等下，换个话题。")
        self.assertEqual(s.requests.get_nowait(), (1, s.history, "等下，换个话题。"))
        self.assertEqual(s.history[-1]["content"], "已经播完。")
        self.assertFalse(s.player.append(0, "过期音频", np.ones(256)))
        self.assertFalse(s.player.paused)
        self.assertTrue(s.busy)
        s.onset()
        s.heard("停一下！")
        self.assertFalse(s.busy)
        self.assertTrue(s.requests.empty())
        s.disconnect()
        self.assertFalse(s.question or s.spoken or s.history)

    def test_interruptions_config(self):
        import io
        from voice_session import voice_options
        path = Mock()
        path.open.side_effect = FileNotFoundError
        self.assertTrue(voice_options(path)[0])
        path.open.side_effect = None
        for contents, expected in ((b'', True), (b'[voice]\ninterruptions=true', True),
                                   (b'[voice]\ninterruptions=false', False)):
            path.open.return_value = io.BytesIO(contents)
            self.assertEqual(voice_options(path)[0], expected)
        path.open.return_value = io.BytesIO(b'[voice]\ninterruptions="no"')
        with self.assertRaises(ValueError):
            voice_options(path)[0]

    def test_default_voice_and_static_override(self):
        import io
        from voice_session import voice_options
        path = Mock()
        path.open.side_effect = FileNotFoundError
        self.assertEqual(voice_options(path), (True,"1.7B","",True))
        path.open.side_effect = None
        path.open.return_value = io.BytesIO(b'[voice]\ndynamic_tone=false\ninstruct="plain"')
        self.assertEqual(voice_options(path), (True,"1.7B","plain",False))
        path.open.return_value = io.BytesIO(b'[voice]\ndynamic_tone="false"')
        with self.assertRaises(ValueError):
            voice_options(path)

    def test_serena_options(self):
        import io
        from voice_session import voice_options
        path = Mock()
        for size in ("0.6B", "1.7B"):
            path.open.return_value = io.BytesIO(
                f'[voice]\ntts_size="{size}"\ninstruct="轻声说"'.encode())
            self.assertEqual(voice_options(path), (True,size,"轻声说" if size=="1.7B" else "",size=="1.7B"))
        path.open.return_value = io.BytesIO(b'[voice]\ntts_size="other"')
        with self.assertRaises(ValueError):
            voice_options(path)

    def test_interruptions_off(self):
        s = VoiceSession.__new__(VoiceSession)
        s.interruptions = False
        s.busy = True
        s.player = Playback()
        s.turns = Mock(forced=False, preview=None)
        s.bus = queue.SimpleQueue()
        active = SimpleNamespace(active=True)
        s.audio = SimpleNamespace(q=queue.Queue(), overrun=False, speaker=active, mic=active)
        s.audio.q.put((np.ones(FRAME, dtype=np.float32),None))
        s.tick()
        s.onset()
        s.heard("等一下")
        s.turns.feed.assert_not_called()
        self.assertFalse(s.player.paused)
        self.assertTrue(s.busy)
        s.busy, s.mute_until = False, 0
        s.turns.feed.return_value = None
        s.audio.q.put((np.ones(FRAME, dtype=np.float32),None))
        s.tick()
        s.turns.feed.assert_called_once()

    def test_echo_and_double_talk(self):
        from echo_guard import EchoGuard
        from scipy.signal import resample_poly
        rng = np.random.default_rng(15)
        ref = rng.normal(0, .08, 14400).astype(np.float32)
        guard = EchoGuard(24000)
        for frame in ref.reshape(-1,240):
            guard.reference(frame)
        echo = resample_poly(ref, 2,3)[6851:6851+FRAME] * -.32
        voice = rng.normal(0,.022,FRAME).astype(np.float32)
        self.assertFalse(guard.filter(echo).any())
        self.assertGreater(np.corrcoef(voice,guard.filter(echo+voice))[0,1],.95)
        np.testing.assert_array_equal(guard.filter(voice),voice)

    def test_echo_reflections_and_new_voice(self):
        from echo_guard import EchoGuard
        from scipy.signal import resample_poly
        rng = np.random.default_rng(297)
        guard = EchoGuard(24000)
        track = rng.normal(0, .05, 24000).astype(np.float32)
        direct = resample_poly(track,2,3)
        reflected = .24*direct + .15*np.roll(direct,123) - .08*np.roll(direct,347)
        mic = np.pad(reflected,(1280,0))
        played = 0
        for i in range(6,27):
            while played*160 < (i+1)*FRAME:
                guard.reference(track[played*240:(played+1)*240])
                played += 1
            frame = mic[i*FRAME:(i+1)*FRAME]
            if i < 9:
                guard.filter(frame)
            elif i < 20:
                self.assertLess(np.std(guard.filter(frame)), .002)
            else:
                voice = rng.normal(0,.05,FRAME).astype(np.float32)
                self.assertGreater(np.corrcoef(voice,guard.filter(frame+voice))[0,1],.9)

    def test_native_interruption_without_mode_switch(self):
        from voice_session import Audio
        from unittest.mock import patch
        for enabled in (True,False):
            s = VoiceSession.__new__(VoiceSession)
            s.interruptions, s.rate = enabled, 24000
            s.bus, s.player, s.turns = queue.SimpleQueue(), Playback(), Mock()
            with patch.object(Audio, 'start'):
                s.start()
            self.assertEqual(s.audio.echo is not None, enabled)
            s.busy = True
            s.onset()
            self.assertEqual(s.player.paused, enabled)

    def test_live_orb_controls(self):
        from voice_app import Controller
        for enabled in (True, False):
            s = Mock(audio=None, busy=False, draft=None, interruptions=enabled, bus=queue.SimpleQueue())
            w = Controller(s)
            w.command("start")
            s.start.assert_not_called()
            s.bus.put(("ready", ""))
            w.tick()
            self.assertEqual(w.snapshot(), ("idle", 0))
            s.start.assert_not_called()
            w.command("start")
            s.start.assert_called_once()
            s.audio = SimpleNamespace(input_level=.0625, output_level=.6)
            w.command("start")
            s.start.assert_called_once()
            s.busy = True
            for mode, energy in [("listen", 500), ("think", 0), ("speak", 1000)]:
                s.bus.put(("state", mode))
                w.tick()
                self.assertEqual(w.snapshot(), (mode, energy))
            w.command("interrupt")
            self.assertEqual(s.cancel.called, enabled)
            w.command("hangup")
            s.disconnect.assert_called_once()

    def test_live_interrupt_before_first_pcm(self):
        from voice_app import Controller
        s = self.turn_session("你好")
        w = Controller(s)
        s.bus.put(("ready", ""))
        w.tick()
        self.push_frames(s, 8, True)
        self.push_frames(s, 4)
        key = s.epoch
        self.assertEqual(s.draft, "你好")
        self.assertFalse(s.busy)
        w.command("interrupt")
        self.assertIsNone(s.draft)
        self.assertFalse(s.player.append(key, "过期", np.ones(240)))
        s.journal.record.assert_not_called()

    def test_live_device_failure_and_hangup(self):
        from voice_app import Controller
        s = Mock(audio=None, bus=queue.SimpleQueue())
        w = Controller(s)
        s.bus.put(("ready", ""))
        w.tick()
        s.start.side_effect = OSError("device")
        w.command("start")
        self.assertEqual(w.snapshot(), ("error", 0))
        w.error_until = 0
        s.audio = SimpleNamespace(input_level=0.)
        s.bus.put(("state", "overrun"))
        w.tick()
        self.assertEqual(w.snapshot(), ("error-open", 0))
        s.disconnect.side_effect = lambda: setattr(s, 'audio', None)
        w.command("hangup")
        self.assertEqual(w.snapshot(), ("idle", 0))
        s.bus.put(("fatal", "test"))
        with self.assertRaisesRegex(RuntimeError, "test"):
            w.tick()

    def test_live_window_exit_closes_session(self):
        from voice_app import run_session
        from unittest.mock import patch
        orb = Mock()
        orb.closed.is_set.return_value = False
        orb.serve.side_effect = BrokenPipeError()
        with patch("voice_session.VoiceSession") as session:
            with self.assertRaises(BrokenPipeError):
                run_session(orb)
            session.return_value.close.assert_called_once()

    @unittest.skipUnless(sys.platform == "win32", "Win32 file handles")
    def test_live_single_instance(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from voice_app import single_instance
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "dialogue.lock"
            with single_instance(path) as first:
                self.assertTrue(first and path.exists())
                with single_instance(path) as duplicate:
                    self.assertFalse(duplicate)
            self.assertFalse(path.exists())

    def test_log_retention_across_launches(self):
        from turn_log import TurnLog
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import json
        errors = []
        with TemporaryDirectory() as folder:
            path = Path(folder)/"private"/"conversations.json"
            for start in (0, 55):
                log = TurnLog(path, errors.append)
                for i in range(start, start+55):
                    log.record(str(i), "播完的内容", "complete")
                log.close()
            rows = json.loads(path.read_text(encoding="utf8"))
            self.assertEqual([r["user"] for r in rows], list(map(str, range(10,110))))
            self.assertEqual(rows[-1]["assistant"], "播完的内容")
            self.assertFalse(errors)
            self.assertFalse(path.with_suffix(".tmp").exists())
            path.write_text("invalid", encoding="utf8")
            log = TurnLog(path, errors.append)
            log.record("test", "", "failed")
            log.close()
            self.assertTrue(errors)
            self.assertEqual(path.read_text(encoding="utf8"), "invalid")

    def test_strata_loopback(self):
        from local_chat import LocalChat
        from unittest.mock import patch
        import io, json
        info = io.BytesIO(b'{"data":[{"id":"qwen4-35b-a3b-ud-iq4_xs"}]}')
        info.status = 200
        stream = io.BytesIO(('data: {"choices":[{"delta":{"content":"你好。"}}]}\n'
                             'data: [DONE]\n').encode())
        stream.status = 200
        with patch("local_chat.strata_port", return_value=8181), patch(
                "local_chat.http.client.HTTPConnection") as http, patch("local_chat.subprocess.Popen") as start:
            connection = http.return_value
            connection.getresponse.side_effect = [info, stream]
            chat = LocalChat()
            chat.load()
            self.assertEqual(list(chat.reply([], "你好", lambda: False)), ["你好。"])
            chat.close()
            start.assert_not_called()
            for call in http.call_args_list:
                self.assertEqual(call.args, ("127.0.0.1",8181))
            payload = json.loads(connection.request.call_args.args[2])
            self.assertEqual(payload["model"], "qwen4-35b-a3b-ud-iq4_xs")
            self.assertFalse(payload["chat_template_kwargs"]["enable_thinking"])

    def test_managed_qwen4(self):
        import json, tempfile
        from pathlib import Path
        from unittest.mock import patch
        import local_chat
        with tempfile.TemporaryDirectory() as d, patch.object(local_chat, "STATE", Path(d)), \
                patch.object(local_chat, "strata_port", return_value=0), \
                patch("local_chat.subprocess.Popen") as start:
            start.return_value.poll.return_value = None
            chat = local_chat.LocalChat()
            with patch.object(chat, "_check_model", side_effect=[ConnectionRefusedError(), None]):
                chat.load()
            opts = start.call_args.kwargs
            cfg = json.loads((Path(d)/"voice.json").read_text(encoding="utf8"))
            self.assertIn("serve.server", start.call_args.args[0])
            self.assertEqual(cfg["host"], "127.0.0.1")
            self.assertEqual(cfg["port"], chat.port)
            self.assertGreater(chat.port, 0)
            self.assertEqual(cfg["model_name"], "qwen4-35b-a3b-ud-iq4_xs")
            self.assertEqual(cfg["effort"], "off")
            self.assertEqual(cfg["args"][cfg["args"].index("--vram-reserve-mib")+1], "6144")
            token = opts["env"]["STRATA_API_KEY"]
            self.assertTrue(token)
            self.assertEqual(chat.headers["Authorization"], "Bearer " + token)
            self.assertNotIn(token, str(cfg))
            chat.close()
            start.return_value.terminate.assert_called_once()
            start.return_value.wait.assert_called_once()

    def test_reject_other_chat_model(self):
        import io
        from unittest.mock import patch
        import local_chat
        with patch.object(local_chat, "strata_port", return_value=8181), \
                patch("local_chat.http.client.HTTPConnection") as http:
            info = io.BytesIO(b'{"data":[{"id":"other"}]}')
            info.status = 200
            http.return_value.getresponse.return_value = info
            chat = local_chat.LocalChat()
            self.addCleanup(chat.close)
            with self.assertRaisesRegex(RuntimeError, "qwen4"):
                chat.load()

    def test_cancel_during_model_load(self):
        from unittest.mock import patch
        import local_chat
        with patch.object(local_chat, "strata_port", return_value=0):
            chat = local_chat.LocalChat()
            chat.close()
            with patch.object(chat, "_start") as start:
                chat.load()
            start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
