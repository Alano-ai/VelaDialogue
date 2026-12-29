"""No network, build toolchain, private assets or sound devices required."""
import contextlib
import importlib.util
import io
import queue
from pathlib import Path
import re
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock
from urllib.parse import urlsplit
import zipfile

import local_env
import numpy as np
from bench_conversation import full_turn
from bench_interrupt import validate_audio, COMMANDS
from bench_release import row_for, inputs, prepare, endpoint_sweep, percentiles, LINES
from bench_stream import measure
from bench_voice import fixture_audio
from speech_text import SynthesisLimit

ROOT = local_env.base.parent


def script(name):
    spec = importlib.util.spec_from_file_location(Path(name).stem, ROOT/name)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


release = script("deploy/release.py")
summary = script("benchmarks/summarize_v1.py")


class ReleaseTests(unittest.TestCase):
    def test_public_files_and_internal_document_links(self):
        paths = release.PUBLIC + release.GENERATED + [release.CHECKS]
        self.assertEqual(len(paths), len({p.casefold() for p in paths}))
        for name in paths:
            release.check_path(name)
        for name in release.PUBLIC:
            if not name.startswith("dist/"):
                self.assertTrue((ROOT/name).is_file(), name)
            if not name.endswith(".md"):
                continue
            src = ROOT/name
            for link in re.findall(r'\]\(([^)]*)\)', src.read_text(encoding="utf8")):
                url = urlsplit(link)
                if url.scheme or not url.path:
                    continue
                path = (src.parent/url.path).resolve().relative_to(ROOT).as_posix()
                self.assertTrue(path in paths or any(p.startswith(path+"/") for p in paths),
                                (name, link))
        for name in ("voice_session", "anticipation", "native_audio", "echo_path", "child_process"):
            self.assertIn(f"live/{name}.py", paths)
        for name in ("config.toml", "private/conversations.json", ".tools/models", ".env"):
            self.assertNotIn(name, release.PUBLIC)

    def test_reject_nonportable_or_private_names(self):
        for name in ("", "/x", "a//file", "../test", "a/../b", "a/./b", "b/.", "C:/Users/test",
                     "a\\b", ".git/HEAD", "PRIVATE/a", "x/user/c", "a. /test", ".tools/test",
                     "a/b:stream", "recordings/wave"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                release.check_path(name)

    def test_amd64_pe_required_for_executables(self):
        data = bytearray(512)
        data[:2] = b"MZ"
        struct.pack_into("<I", data, 60, 128)
        data[128:134] = b"PE\x00\x00\x64\x86"
        data[152:154] = b"\x0b\x02"
        release.verify_binary("test.exe", data)
        for root in (ROOT, ROOT/"测试 Écho"):
            for encoding in ("utf8", "utf-16-le"):
                with self.subTest(root=root, encoding=encoding), patch.object(release, "ROOT", root):
                    with self.assertRaisesRegex(ValueError, "Build path"):
                        release.verify_binary("test.exe", data+str(root).encode(encoding))
        for offset in (0, 128, 132, 153):
            invalid = data.copy()
            invalid[offset] ^= 1
            with self.assertRaises(ValueError):
                release.verify_binary("test.exe", invalid)

    def mini_release(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root/"deploy").mkdir()
        public = ["deploy/default.toml", "deploy/desktop.lock", "deploy/gpu.lock", "Start.cmd"]
        for name in public[:3]:
            (root/name).write_bytes((ROOT/name).read_bytes())
        (root/"Start.cmd").write_bytes(b"@echo off\n")
        (root/"config.toml").write_bytes(b"personal-test-marker = true")
        (root/"private").mkdir()
        (root/"private"/"preferences.json").write_bytes(b"personal-test-marker")
        self.enterContext(patch.object(release, "PUBLIC", public))
        return root, release.collect(root, b"test notices")

    def test_collect_accepts_an_alias_for_the_root(self):
        root, files = self.mini_release()
        alias = root/"deploy"/".."
        self.assertEqual(release.collect(alias, b"test notices"), files)

    def test_collect_rejects_redirected_members(self):
        root, _ = self.mini_release()
        member = (root/"deploy/default.toml").resolve()
        resolve = Path.resolve

        def redirect(path, *args, **kwargs):
            actual = resolve(path, *args, **kwargs)
            return member.with_name("other.toml") if actual == member else actual

        with patch.object(Path, "resolve", redirect), self.assertRaisesRegex(ValueError, "unexpected link"):
            release.collect(root, b"test notices")

    def test_repeatable_archive_and_checksum_sidecar(self):
        root, files = self.mini_release()
        self.assertFalse(any(b"personal-test-marker" in v for v in files.values()))
        self.assertEqual(files["config.toml"], files["deploy/default.toml"])
        self.assertEqual(files["Start.cmd"], b"@echo off\r\n")
        a, b = root/"one.zip", root/"two.zip"
        release.write(a, files)
        release.write(b, files)
        self.assertEqual(a.read_bytes(), b.read_bytes())
        sha = release.verify(a, sidecar=False)
        sidecar = a.with_suffix(".zip.sha256")
        sidecar.write_text(f"{sha}  {a.name}\n", encoding="ascii")
        self.assertEqual(sha, release.verify(a))
        sidecar.write_text(f"{sha}  {b.name}\n", encoding="ascii")
        with self.assertRaisesRegex(ValueError, "checksum"):
            release.verify(a)

    def test_reject_archive_with_wrong_payload_or_extras(self):
        root, files = self.mini_release()
        for changes in ({"config.toml": b"[voice]"}, {"deploy/desktop.lock": b"file:///local"},
                        {"private/notes": b"no"}, {"Start.cmd": b""}):
            with self.assertRaises(ValueError):
                release.validate({**files, **changes})
        a = root/"a.zip"
        with patch.object(release, "sums", return_value=b"incorrect manifest"):
            release.write(a, files)
        with self.assertRaisesRegex(ValueError, "Payload checksum"):
            release.verify(a, sidecar=False)
        release.write(a, files)
        with zipfile.ZipFile(a, "a") as z:
            z.writestr(release.NAME+"/unexpected", b"extra")
        with self.assertRaisesRegex(ValueError, "Unexpected archive member"):
            release.verify(a, sidecar=False)


class ReplayDataTests(unittest.TestCase):
    def test_virtual_replay_rejects_hardware_and_invalid_fixtures(self):
        session = Mock()
        session.audio.backend = "WASAPI"
        with self.assertRaisesRegex(RuntimeError, "only supports a virtual"):
            full_turn(session, np.ones(160, np.float32))
        session.audio.native.simulate.assert_not_called()
        fixture = {f"reply{i}": np.ones(144000, np.float32) for i in range(3)}
        fixture.update({key: np.ones(1000, np.float32) for key in COMMANDS})
        validate_audio(fixture)
        for bad in (np.ones(64001, np.float32), np.zeros(160, np.float32),
                    np.ones((2, 2), np.float32), np.array([np.nan], np.float32)):
            with self.assertRaises(ValueError):
                validate_audio(dict(fixture, stop=bad))
        with TemporaryDirectory() as temp:
            path = Path(temp)/"fixture.npz"
            waves = [np.array([.1, .2], np.float32) for _ in LINES]
            np.savez(path, *waves)
            self.assertEqual(len(list(inputs(path))), len(waves))
            waves[0][1] = np.nan
            np.savez(path, *waves)
            with self.assertRaises(ValueError):
                list(inputs(path))

    def test_early_submission_fails_even_if_playback_starts_after_input(self):
        for submit_at in (1, 4):
            now = 0.
            def wait(delay):
                nonlocal now
                now += delay
            session = Mock(rate=24000, bus=queue.SimpleQueue(), busy=True,
                           timing=None, spoken="", history=[])
            session.audio.backend = "virtual"
            def simulate(pcm, *, play=False):
                if play:
                    pcm.fill(.1 if session.tick.call_count == 4 else 0.)
            session.audio.native.simulate.side_effect = simulate
            def tick():
                if session.tick.call_count == submit_at:
                    session.bus.put(("caption", ("你", "测试输入")))
                if session.tick.call_count == 6:
                    session.spoken = "模拟回答"
                    session.bus.put(("caption", ("Vela", session.spoken)))
                    session.busy = False
            session.tick.side_effect = tick
            with patch("bench_conversation.sleep", wait), patch("bench_conversation.perf_counter", lambda: now):
                result = full_turn(session, np.full(320, .2, np.float32))
            self.assertEqual(result["blocks"], 6)
            self.assertEqual(result["commit_ms"], -20 if submit_at == 1 else 10)
            self.assertGreater(result["onset_ms"], 0)
            self.assertEqual(result["ok"], submit_at == 4)
            self.assertNotIn("模拟回答", str(result))
            self.assertNotIn("测试输入", str(result))

    def test_stream_clock_separates_boundaries_from_within_phrase_gaps(self):
        voice = Mock(rate=1000)
        now = 0.
        def wait(delay):
            nonlocal now
            now += delay
        def stream(part, enqueue, *, opening, instruct):
            wait(.2 if opening else .14)
            enqueue(range(100), "")
            wait(.12)
            enqueue(range(100), part)
        voice.stream.side_effect = stream
        report = measure(voice, "常", ["你好。", "继续。"], clock=lambda: now, wait=wait)
        self.assertEqual(report["first_ms"], 200)
        self.assertEqual(report["internal"], 2)
        self.assertEqual([g["gap_ms"] for g in report["gaps"]], [20, 40, 20])
        self.assertEqual([g["boundary"] for g in report["gaps"]], [False, True, False])
        self.assertNotIn("你好", str(report))

    def test_stream_clock_excludes_time_blocked_by_a_full_queue(self):
        voice = Mock(rate=1000)
        now = 0.
        def wait(delay):
            nonlocal now
            now += delay
        def stream(part, enqueue, **_):
            wait(.1)
            for i in range(10):
                enqueue(range(100), "" if i < 9 else part)
        voice.stream.side_effect = stream
        result = measure(voice, "常", ["短句。"], clock=lambda: now, wait=wait)
        self.assertAlmostEqual(now, .7)
        self.assertEqual(result["rtf"], .1)
        self.assertFalse(result["gaps"])
        voice.stream.side_effect = lambda *_, **kw: None
        with self.assertRaises(RuntimeError):
            measure(voice, "常", ["没有输出。"])

    def test_alignment_sweep_flags_early_and_duplicate_turns_without_text(self):
        def sweep(prefix):
            turns = Mock()
            def reset():
                turns.pos = 0
            def feed(frame, _onset):
                turns.pos += len(frame)
                if turns.pos == 512:
                    return prefix
                if turns.pos == 2560:
                    return "完整问题"
            turns.reset.side_effect = reset
            turns.feed.side_effect = feed
            return list(endpoint_sweep(turns, [np.full(1600, .2, np.float32)]))
        # All possible 160-sample phases within one 512-sample capture frame.
        phases = sorted({i*160 % 512 for i in range(16)})
        pairs = [(pos, after) for pos in phases for after in (False, True)]
        self.assertEqual(sweep("呵呵"), [(pos, 1, after, 1, False) for pos, after in pairs])
        self.assertEqual(sweep("第一段"), [(pos, 1, after, 2, True) for pos, after in pairs])
        self.assertEqual(sweep("嗯"), [(pos, 1, after, 1+after, after) for pos, after in pairs])

    def test_offline_synthesis_retries_only_overlong_test_input(self):
        pcm = np.full(2400, .1, np.float32)
        voice = Mock(rate=24000)
        voice.render.side_effect = [SynthesisLimit(), np.ones(48000), pcm]
        with contextlib.redirect_stdout(io.StringIO()) as log:
            self.assertIs(fixture_audio(voice, "模拟", seconds=1), pcm)
            self.assertEqual(log.getvalue().count("Discarded"), 2)
            voice.render.reset_mock()
            voice.render.side_effect = SynthesisLimit()
            with self.assertRaises(SynthesisLimit):
                fixture_audio(voice, "模拟")
            self.assertEqual(voice.render.call_count, 3)
        voice.render.reset_mock()
        voice.render.side_effect = RuntimeError("other")
        with self.assertRaisesRegex(RuntimeError, "other"):
            fixture_audio(voice, "模拟")
        voice.render.assert_called_once()

    def test_cpu_fixture_generation_has_no_chat_or_device_dependency(self):
        with TemporaryDirectory() as temp, patch("providers.VitsVoice") as factory, \
                patch("bench_release.VoiceSession") as session:
            path = Path(temp)/"中文"/"tests.npz"
            factory.return_value.render.return_value = np.full(6000, .1, np.float32)
            prepare("starter", path)
            self.assertEqual(len(list(inputs(path))), len(LINES))
            with self.assertRaises(FileExistsError):
                prepare("starter", path)
            factory.assert_called_once()
            session.assert_not_called()

    def test_no_transcript_or_private_error_in_numerical_results(self):
        stats = dict(question="synthetic-input", stages={"drafts": 1, "computed": True},
                     request=-.08, endpoint=.2, onset=.5)
        row = row_for("1.0.0", "starter", 0, 0, stats)
        self.assertEqual(row["computed"], 1)
        self.assertEqual(row["status"], "ok")
        self.assertNotIn("synthetic-input", str(row))
        row = row_for("1.0.0", "starter", 0, 1, {"error": "synthetic-detail"})
        self.assertEqual(row["status"], "error")
        self.assertNotIn("synthetic-detail", str(row))

    def test_call_report_conversion_requires_cleanup_and_excludes_text(self):
        entries = [dict(case=idx, questions=1, phrases=1, history_pairs=min(i+1, 4),
                        onset_ms=700, gap_ms=0, empty_ms=0, max_late_ms=.5,
                        stages=dict(asr=60, first_pcm=601, token="test-only"),
                        ok=True, caption="test-only")
                   for i, idx in enumerate([4, 2, 1, 7, 9, 18])]
        data = dict(profile="starter", run="short", turns=entries, bounded=True, cleared=True)
        rows = summary.call_rows(data)
        self.assertEqual(list(rows[0]), summary.CALL_COLUMNS)
        self.assertEqual(rows[0]["first_pcm_ms"], "601")
        self.assertNotIn("test-only", str(rows))
        with contextlib.redirect_stdout(io.StringIO()):
            summary.continuous(rows)
        for key in ("bounded", "cleared"):
            with self.assertRaises(ValueError):
                summary.call_rows({**data, key: False})
        for change in (dict(empty_ms="10"), dict(questions="2"), dict(onset_ms="-1"),
                       dict(case="1"), dict(history_pairs="5"), dict(rtf="nan")):
            with self.assertRaises(ValueError):
                summary.continuous([{**rows[0], **change}] + rows[1:])

    def test_continuous_capture_phase_and_commit_timing(self):
        entries = [dict(case=idx, questions=1, phrases=1, history_pairs=min(i+1, 4),
                        offset=i*160 % 512, blocks=17, onset_ms=730, commit_ms=500,
                        gap_ms=0, empty_ms=0, ok=True)
                   for i, idx in enumerate([4, 2, 1, 7, 9, 18])]
        rows = summary.call_rows(dict(profile="qwen4", run="short", turns=entries,
                                      bounded=True, cleared=True))
        with contextlib.redirect_stdout(io.StringIO()):
            summary.continuous(rows)
        for bad in ({"offset": "32"}, {"blocks": "16"}, {"commit_ms": "-1"}, {"commit_ms": ""}):
            with self.assertRaises(ValueError):
                summary.continuous([{**rows[0], **bad}] + rows[1:])

    def test_timing_percentiles_match_the_published_decimal_precision(self):
        self.assertEqual(percentiles([]), "-")
        for values in ([300], [986.1, 991.0], [100.1, 150.8, 265.3], [0, .1, .2, .3, .4, .5]):
            self.assertEqual(percentiles(values) + " ms", summary.stats(values))

    def test_published_benchmarks(self):
        with contextlib.redirect_stdout(io.StringIO()):
            turns = summary.rows(ROOT/"benchmarks/voice-v1.csv")
            native = summary.rows(ROOT/"benchmarks/native-v1.csv")
            calls = summary.rows(ROOT/"benchmarks/continuous-v1.csv")
            interruptions = summary.rows(ROOT/"benchmarks/interrupt-v1.csv")
            self.assertEqual(len(turns), 144)
            self.assertEqual(len(native), 72)
            self.assertEqual(sum(int(row["computed"]) for row in native), 12)
            self.assertEqual(len(interruptions), 768)
            self.assertEqual(len(calls), 168)
            self.assertEqual({(r["profile"], r["run"]) for r in calls},
                             {(profile, group) for profile in ("starter", "qwen4")
                              for group in ("short", "repeat", "extended", "retest", "buffered", "final")})
            self.assertEqual([r["case"] for r in calls if r["ok"] == "0"], ["14", "15", "14"])
            latest = [r for r in calls if r["run"] == "final"]
            self.assertEqual(len(latest), 36)
            self.assertTrue(all(r["ok"] == "1" and float(r["commit_ms"]) >= 0 for r in latest))
            summary.turns(turns)
            summary.turns(native)
            summary.continuous(calls)
            summary.interruption(interruptions)
            with self.assertRaises(ValueError):
                summary.continuous(calls[1:])
            with self.assertRaises(ValueError):
                summary.continuous(calls + calls[-1:])
            with self.assertRaises(ValueError):
                summary.turns(turns[:-1]+turns[:1])
            with self.assertRaises(ValueError):
                summary.interruption(interruptions[:-1])
            bad = dict(interruptions[0], passed=str(1-int(interruptions[0]["passed"])))
            with self.assertRaises(ValueError):
                summary.interruption([bad]+interruptions[1:])


if __name__ == "__main__":
    unittest.main()
