"""Offline deployment, provider and model picker regression checks."""
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

import local_env
import settings as cfg
import compat
from voice_session import voice_options

spec = importlib.util.spec_from_file_location("deploy_install", cfg.ROOT/"deploy/install.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class ModelTests(unittest.TestCase):
    def test_legacy_and_presets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"selection.json"
            self.assertEqual(cfg.selected(path, environment=False)["chat"], "strata")
            s = cfg.preset("starter")
            cfg.save(s, path)
            self.assertEqual(cfg.selected(path, environment=False), s)
            with patch.dict(os.environ, VELA_PROFILE="qwen4"):
                self.assertEqual(cfg.selected(path)["voice"], "serena")
                self.assertEqual(cfg.selected(path, environment=False), s)
            with self.assertRaises(ValueError):
                cfg.save(dict(s, chat="api", model=""), path)
            self.assertEqual(cfg.selected(path, environment=False), s)

    def test_voice_mode(self):
        lite, full = cfg.preset("starter"), cfg.preset("qwen4")
        self.assertFalse(voice_options(selection=lite)[3])
        self.assertFalse(voice_options(selection=dict(full, size="0.6B"))[3])
        self.assertEqual(cfg.voice_dir(dict(full, size="0.6B")).name, "Qwen3-TTS-12Hz-0.6B-CustomVoice")

    def test_paths(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, VELA_MODELS=tmp):
            s = dict(cfg.preset("starter"), asr="whisper", recognition="tiny")
            root = Path(tmp).resolve()  # Windows TEMP may use an 8.3 alias.
            paths = list(cfg.speech_files(s))
            self.assertIn(root/"tiny/encoder.onnx", paths)
            self.assertIn(root/"tiny/decoder.onnx", paths)
            self.assertIn(root/cfg.MELO, paths)
            self.assertNotIn(cfg.LLAMA, list(cfg.required(dict(s, chat="api"))))

    def test_loopback_only(self):
        for url in ("http://example.com/v1", "http://127.0.0.1:0", "https://localhost:1234",
                    "http://127.0.0.1@host:8000", "http://key@localhost:8000", "http://localhost:78?a=1",
                    "http://localhost.evil:1", "http://localhost:777/v1#token"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                cfg.endpoint(url)
        self.assertEqual(cfg.endpoint("http://localhost:1234/"), ("127.0.0.1", 1234, "/v1"))
        self.assertEqual(cfg.endpoint("http://[::1]:1234/api/v1/"), ("::1", 1234, "/api/v1"))

    def test_hidden_reasoning(self):
        tokens = ["<th", "ink>private。", "</th", "ink>你好！", "今天<", "think>hidden"]
        self.assertEqual("".join(compat.visible(tokens)), "你好！今天")
        self.assertEqual("".join(compat.visible(["a<b", "c"])), "a<bc")

    @patch("compat.http.client.HTTPConnection")
    def test_custom_api(self, http):
        s = dict(cfg.preset("starter"), chat="api", model="custom:8b")
        response = io.BytesIO(('data: {"choices":[{"delta":{"reasoning_content":"hidden"}}]}\n'
                              'data: {"choices":[{"delta":{"content":"你好！"}}]}\n'
                              'data: [DONE]\n').encode())
        response.getheader = lambda *a: "text/event-stream"
        response.status = 200
        http.return_value.getresponse.return_value = response
        with patch.dict(os.environ, {"VELA_STRATA_API_KEY": "private", "VELA_LOCAL_API_KEY": ""}):
            chat = compat.CompatibleChat(s)
        self.addCleanup(chat.close)
        chat.load()
        self.assertEqual(list(chat.reply([], "你好", lambda: False)), ["你好！"])
        method, url, body, headers = http.return_value.request.call_args.args
        self.assertEqual((method, url), ("POST", "/v1/chat/completions"))
        self.assertEqual(json.loads(body)["model"], "custom:8b")
        self.assertNotIn("chat_template_kwargs", json.loads(body))
        self.assertNotIn("Authorization", headers)
        http.return_value.close.assert_called_once()

    def test_json_and_cancellation(self):
        response = io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')
        response.getheader = lambda *a: "application/json; charset=utf-8"
        self.assertEqual(list(compat.events(response, lambda: False)), ["ok"])
        with patch("compat.http.client.HTTPConnection") as http:
            chat = compat.CompatibleChat(cfg.preset("starter"))
            self.addCleanup(chat.close)
            self.assertEqual(list(chat.reply([], "你好", lambda: True)), [])
            http.assert_not_called()

    def test_abort_pending_socket(self):
        from voice_session import VoiceSession, Playback
        session = VoiceSession.__new__(VoiceSession)
        session.chat = compat.CompatibleChat(cfg.preset("starter"))
        self.addCleanup(session.chat.close)
        session.chat.active_socket = Mock()
        session.epoch, session.player, session.draft = 0, Playback(), "问题"
        session.discard_draft()
        session.chat.active_socket.shutdown.assert_called_once()
        self.assertEqual(session.epoch, 1)

    def test_vits_cancel_and_rate(self):
        import numpy as np
        from providers import VitsVoice
        voice = VitsVoice.__new__(VitsVoice)
        voice.sid = 0
        voice.tts = Mock()
        voice.tts.generate.return_value = Mock(sample_rate=16000, samples=np.ones(1600))
        self.assertEqual(voice.render("你好。").shape, (2400,))
        emit = Mock()
        voice.stream("你好。", emit, lambda: True)
        emit.assert_not_called()
        voice.tts.generate.assert_called_once()

    def test_native_panel(self):
        import manage
        with tempfile.TemporaryDirectory() as d, patch.object(cfg, "SELECTION", Path(d)/"m.json"), \
                patch.object(cfg, "selected", return_value=cfg.preset("starter")), \
                patch.object(manage, "PREFERENCES", Path(d)/"prefs.json"), \
                patch.object(manage, "check") as check:
            backend = manage.Backend()
            init = backend.initial()
            self.assertFalse({"notes", "rows", "token", "key"} & init.keys())
            model = init["presets"]["qwen4"]
            model["chat"] = "api"
            with patch.object(manage, "model_ids", return_value=["test-llm"]):
                model["model"] = backend.request(dict(action="list", url=model["url"]))["models"][0]
            prefs = dict(init["prefs"], color="ocean")
            backend.request(dict(action="save", selection=model, prefs=prefs))
            check.assert_called_once_with(model)
            state = json.loads(cfg.SELECTION.read_text(encoding="utf8"))
            self.assertEqual((state["chat"],state["model"],state["voice"]), ("api","test-llm","serena"))
            self.assertEqual(manage.Preferences.load(manage.PREFERENCES).color,"ocean")
            manage.PREFERENCES.write_text("{}",encoding="utf8")
            with self.assertRaisesRegex(ValueError,"更新"):
                backend.request(dict(action="save", selection=model, prefs=prefs))
            self.assertEqual(backend.dispatch('{"action":"bad"}')["kind"], "error")


class InstallerTests(unittest.TestCase):
    def test_manifest(self):
        items = installer.manifest()
        self.assertEqual(len({i["path"] for i in items}), len(items))
        for i in items:
            self.assertRegex(i["sha256"], r"^[a-f0-9]{64}$")
            self.assertTrue(i["url"].startswith("https://"))
            self.assertNotIn("/main/", i["url"])
            self.assertGreater(i["size"], 0)
        paths = {i["path"] for i in items}
        self.assertTrue({cfg.SMALL, cfg.MELO, cfg.ASR_DIR+"/tokens.txt"} <= paths)
        with self.assertRaises(ValueError):
            installer.destination(dict(group="chat", path="../outside"))

    @patch.object(installer.subprocess, "call")
    def test_verified_resume_and_no_overwrite(self, curl):
        item = dict(size=3, sha256=hashlib.sha256(b"abc").hexdigest(), url="https://example.invalid")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"model"
            part = Path(d)/"model.vela.part"
            part.write_bytes(b"abc")
            installer.fetch(item, path)
            installer.fetch(item, path)
            self.assertEqual(path.read_bytes(), b"abc")
            path.write_bytes(b"bad")
            with self.assertRaises(ValueError):
                installer.fetch(item, path)
            self.assertEqual(path.read_bytes(), b"bad")
            curl.assert_not_called()

    def test_reject_invalid_download(self):
        item = dict(size=3, sha256=hashlib.sha256(b"abc").hexdigest(), url="https://example.invalid")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"model"
            def corrupt(*args):
                (Path(d)/"model.vela.part").write_bytes(b"bad")
                return 0
            with patch.object(installer.subprocess, "call", side_effect=corrupt), self.assertRaises(ValueError):
                installer.fetch(item, path)
            self.assertFalse(path.exists())
