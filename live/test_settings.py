"""Isolated settings bridge, history races and owned service lifetime."""
from contextlib import ExitStack
from dataclasses import asdict
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import local_env
from child_process import guard_process, stop_process
import manage
import settings
from context import notes_at
from local_chat import strata_port
from preferences import Preferences, write_json
from turn_log import TurnLog, history_at
from voice_app import single_instance
from voice_session import voice_options


class SettingsTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        for key in ("HISTORY", "PREFERENCES", "MEMORY"):
            stack.enter_context(patch.object(manage, key, root/(key+".json")))
        stack.enter_context(patch.object(settings, "SELECTION", root/"model.json"))
        stack.enter_context(patch.object(settings, "TOOLS", root))
        self.backend = manage.Backend()

    def request(self, action, **kw):
        return self.backend.dispatch(json.dumps(dict(action=action, **kw)))

    def test_deployed_python_is_isolated_from_legacy_packages(self):
        root = settings.TOOLS
        for prefix in (root/"desktop", root/"runtime-backup", root.parent, root):
            self.assertEqual(local_env.legacy_paths(prefix, root), [])
        legacy = local_env.legacy_paths(root/"runtime"/"cpython-3.11", root)
        self.assertIn(str(root/"site-packages"), legacy)
        self.assertIn(str(root/"cuda-lib"), legacy)
        (root/"qwen-voice"/"qwen_tts").mkdir(parents=True)
        with patch.object(local_env, "tools", root), patch.object(settings, "missing", return_value=[]), \
                patch("importlib.util.find_spec", return_value=None):
            profile = settings.preset("qwen4")
            with patch.object(local_env, "legacy", []), self.assertRaisesRegex(ValueError, "serena"):
                manage.check(profile)
            with patch.object(local_env, "legacy", legacy):
                manage.check(profile)

    def test_no_notes_or_history_in_initial_bundle(self):
        write_json(manage.HISTORY, [dict(user="会话内容")])
        write_json(manage.MEMORY, {"称呼": "本地称呼"})
        data = json.dumps(self.backend.initial(), ensure_ascii=False)
        self.assertNotIn("会话内容", data)
        self.assertNotIn("本地称呼", data)
        self.assertEqual(self.request("history")["rows"], [dict(user="会话内容")])
        self.assertEqual(self.request("memory")["notes"], {"称呼": "本地称呼"})

    def test_preferences_only_never_creates_or_changes_selection(self):
        s = self.backend.selection
        with patch("manage.check") as check:
            result = self.request("save", selection=s, prefs=dict(size=123, captions=True))
            self.assertEqual(result["kind"], "saved")
            self.assertEqual(Preferences.load(manage.PREFERENCES).size, 123)
            self.assertFalse(settings.SELECTION.exists())
            check.assert_not_called()
            earlier = manage.PREFERENCES.read_bytes()
            self.assertEqual(self.request("save", selection=s, prefs=dict(size=-1))["kind"], "error")
            self.assertEqual(manage.PREFERENCES.read_bytes(), earlier)

    def test_stale_settings_and_partial_write(self):
        s = settings.preset("starter")
        with patch("manage.check"), patch.object(Preferences, "save", side_effect=OSError()):
            outcome = self.request("save", selection=s, prefs=dict(captions=True))
            self.assertEqual(outcome["kind"], "error")
            self.assertIn("模型选择已保存", outcome["message"])
            self.assertEqual(settings.selected(settings.SELECTION, environment=False), s)
            self.assertFalse(manage.PREFERENCES.exists())
        self.assertEqual(self.request("save", selection=s, prefs=dict(captions=True))["kind"], "saved")
        write_json(manage.PREFERENCES, asdict(Preferences(size=71)))
        self.assertEqual(self.request("save", selection=s, prefs=dict(size=80))["kind"], "error")
        self.assertEqual(Preferences.load(manage.PREFERENCES).size, 71)

    def test_bom_configuration(self):
        path = settings.TOOLS/"config.toml"
        path.write_text("[voice]\ninterruptions = false\n[chat]\nstrata_port = 8723\n",
                        encoding="utf-8-sig")
        self.assertFalse(voice_options(path)[0])
        self.assertEqual(strata_port(path), 8723)

    def test_deeply_nested_history_does_not_kill_writer_or_stall_hangup(self):
        body = b"[" * 2500 + b"]" * 2500
        manage.HISTORY.write_bytes(body)
        errors = []
        writer = TurnLog(manage.HISTORY, errors.append)
        try:
            writer.record("模拟", "", "interrupted")
            writer.flush()
            self.assertEqual(errors, ["ValueError"])
            self.assertEqual(manage.HISTORY.read_bytes(), body)
            write_json(manage.HISTORY, [])
            writer.record("恢复后", "嗯", "complete")
            writer.flush()
            self.assertEqual(history_at(manage.HISTORY)[0]["user"], "恢复后")
        finally:
            writer.close()
        with self.assertRaises(RuntimeError):
            writer.flush()

    def test_malformed_ipc_and_loopback_only(self):
        for bad in ("{", "[]", '{"action": "execute"}', '{"action": "save"}'):
            self.assertEqual(self.backend.dispatch(bad)["kind"], "error")
        with patch("compat.http.client.HTTPConnection") as conn:
            self.assertEqual(self.request("list", url="http://example.org:1234/v1")["kind"], "error")
            conn.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows lock")
    def test_history_lock_staleness_and_clear_during_idle(self):
        log = TurnLog(manage.HISTORY, self.fail)
        self.addCleanup(log.close)
        log.record("旧提问", "旧回答", "complete")
        log.flush()
        self.assertEqual(self.request("clear_history", confirmed=True)["kind"], "error")
        self.assertEqual(self.request("history")["rows"][0]["user"], "旧提问")
        self.assertEqual(self.request("clear_history", confirmed=1)["kind"], "error")
        with single_instance(settings.TOOLS/"call.lock") as acquired:
            self.assertTrue(acquired)
            self.assertEqual(self.request("clear_history", confirmed=True)["kind"], "error")
            self.request("memory")
            self.assertEqual(self.request("save_memory", notes={"称呼":"小林"})["kind"], "error")
        log.record("中途新增", "", "interrupted")
        log.flush()
        self.assertEqual(self.request("clear_history", confirmed=True)["kind"], "error")
        self.assertEqual(len(self.request("history")["rows"]), 2)
        self.assertEqual(self.request("clear_history", confirmed=True)["rows"], [])
        log.record("新的", "回答", "complete")
        log.flush()
        self.assertEqual([r["user"] for r in history_at(manage.HISTORY)], ["新的"])

    @unittest.skipUnless(os.name == "nt", "Windows lock")
    def test_editor_limits_and_staleness(self):
        self.assertEqual(self.request("save_memory", notes={})["kind"], "error")
        self.assertEqual(self.request("memory")["notes"], {})
        self.assertEqual(self.request("save_memory", notes={" ": "abc"})["kind"], "error")
        self.assertEqual(self.request("save_memory", notes={"称呼": "小林"})["kind"], "memory")
        write_json(manage.MEMORY, {"新内容": "内容已变化"})
        self.assertEqual(self.request("save_memory", notes={})["kind"], "error")
        self.assertEqual(notes_at(manage.MEMORY), {"新内容":"内容已变化"})

    @unittest.skipUnless(os.name == "nt", "Windows lock")
    def test_unreadable_data_never_authorizes_a_clear(self):
        for file, read, change in ((manage.MEMORY, "memory", "save_memory"),
                                   (manage.HISTORY, "history", "clear_history")):
            file.write_bytes(b"{invalid")
            self.assertEqual(self.request(read)["kind"], "error")
            self.assertEqual(self.request(change, confirmed=True, notes={})["kind"], "error")
            self.assertEqual(file.read_bytes(), b"{invalid")


class OwnedServiceTests(unittest.TestCase):
    def test_external_endpoint_has_no_job_or_process(self):
        self.assertIsNone(guard_process(None))
        stop_process(None, None)

    def test_release_even_when_parent_exited(self):
        proc, release = Mock(), Mock()
        proc.poll.return_value = 0
        stop_process(proc, release)
        proc.terminate.assert_not_called()
        release.assert_called_once()

    @unittest.skipUnless(os.name == "nt", "Windows job")
    def test_only_test_process_exits_on_job_close(self):
        # No model, network, device, shared process name or existing service.
        with subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(15)"],
                              creationflags=subprocess.CREATE_NO_WINDOW) as proc:
            try:
                release = guard_process(proc)
                if not release:
                    self.skipTest("Parent job does not allow nested jobs")
                self.assertIsNone(proc.poll())
                release()
                self.assertIsNotNone(proc.wait(timeout=4))
            finally:
                stop_process(proc, None)


if __name__ == "__main__":
    unittest.main()
