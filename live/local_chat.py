"""Qwen4 through a loopback-only Strata server owned by this session."""
import atexit
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import threading
import time
import tomllib

from local_env import tools, base
from voice_turns import PROMPT, phrases

MODEL = "qwen4-35b-a3b-ud-iq4_xs"
HOST = "127.0.0.1"
BUNDLE = tools / "strata-0.2.34"
STATE = base.parent / "private" / "strata"


def server_config(port, root=Path("E:/Models")):
    source = root / "unsloth/Qwen4-35B-A3B-GGUF/UD-IQ4_XS"
    table = source / "Qwen4-35B-A3B-UD-IQ4_XS-00002-of-00002.gguf"
    prepared = root / "strata-engine/Qwen4-35B-A3B-UD-IQ4_XS-0.1.84"
    trunk = prepared / "trunk40-UD-IQ4_XS.gguf"
    profile = prepared / "expert-profile-40x256.bin"
    pack = prepared / "pack"
    engine = BUNDLE / "q4engine/strata.exe"
    return dict(
        exe=str(engine), cwd=str(BUNDLE / "control"), lib_dirs=[str(engine.parent)],
        arch="qwen4exp_q4_lite", model_name=MODEL, host=HOST, port=port,
        tokenizer=str(pack / "tokenizer"), own_gguf_dir=str(source),
        log=str(STATE / "engine.log"), drafting="off", effort="off",
        thinking="off", ui_thinking_written="off",
        args=[
            "--pack", str(pack), "--native", str(trunk), "--native-dense-gguf", str(trunk),
            "--ple-gguf", str(table), "--expert-profile", str(profile),
            "--expert-cache", "auto", "--prefill", "128",
            # Reuse stable system tokens. This process serves just one conversation.
            "--prompt-cache-every", "128", "--conversation-cache-mib", "0", "--short-read", "12",
            # Reserve space before loading Serena on the same 24 GiB GPU.
            "--vram-reserve-mib", "6144", "--kv", "int8", "--spec", "2",
            "--max-context", "4096",
        ],
    )


def strata_port(path=base.parent/"config.toml"):
    try:
        with path.open("rb") as f:
            chat = tomllib.load(f).get("chat", {})
    except FileNotFoundError:
        return 0
    port = chat.get("strata_port", 0) if isinstance(chat, dict) else None
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("chat.strata_port 需要填写 0 到 65535 之间的整数")
    return port


class LocalChat:
    def __init__(self, root=Path("E:/Models")):
        self.root = root
        self.lock = threading.Lock()
        self.proc = None
        self.stopped = threading.Event()
        self.port = strata_port()
        self.external = bool(self.port)
        self.model = MODEL
        self.token = os.environ.get("VELA_STRATA_API_KEY", "") if self.external else secrets.token_hex(24)
        self.headers = {"Content-Type": "application/json"}
        if self.token:
            self.headers["Authorization"] = "Bearer " + self.token
        atexit.register(self.close)

    def _start(self):
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            self.port = sock.getsockname()[1]
        cfg = server_config(self.port, self.root)
        control = BUNDLE / "control"
        python = control / "python/python.exe"
        STATE.mkdir(parents=True, exist_ok=True)
        config = STATE / "voice.json"
        config.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
        env = dict(os.environ, STRATA_API_KEY=self.token, STRATA_CONTROL_INSTALL="1",
                   STRATA_INSTALL_DIR=str(control), STRATA_NO_ACQUIRE="1",
                   STRATA_ARENA_RAM_WAIT_S="1", PYTHONNOUSERSITE="1", PYTHONUTF8="1")
        cmd = [str(python), "-B", "-X", "utf8", "-u", "-m", "serve.server",
               "--engine", "strata", "--host", HOST, "--port", str(self.port),
               "--parallel", "1", "--config", str(config)]
        with (STATE / "server.log").open("wb") as log:
            self.proc = subprocess.Popen(cmd, cwd=control, env=env, stdin=subprocess.DEVNULL,
                                         stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)

    def _check_model(self):
        conn = http.client.HTTPConnection(HOST, self.port, timeout=2)
        try:
            conn.request("GET", "/v1/models", headers=self.headers)
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"本机 Strata 服务返回 {response.status}")
            models = json.load(response).get("data", [])
            if len(models) != 1 or models[0].get("id") != MODEL:
                raise RuntimeError(f"需要 Strata 只加载 {MODEL}")
        finally:
            conn.close()

    def load(self):
        if self.external:
            self._check_model()
            return
        try:
            with self.lock:
                if self.stopped.is_set():
                    return
                if self.proc is None:
                    self._start()
            deadline = time.monotonic() + 120
            while not self.stopped.is_set():
                if self.proc.poll() is not None:
                    raise RuntimeError("Strata 启动失败，请查看 private/strata/server.log")
                try:
                    self._check_model()
                    return
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Qwen4 加载超时，请查看 private/strata/server.log")
                    self.stopped.wait(.25)
        except Exception:
            self.close()
            raise

    def close(self):
        self.stopped.set()
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                self.proc.wait(timeout=10)
        atexit.unregister(self.close)

    def reply(self,history,question,cancel,*,prompt=None,splitter=None):
        prompt = prompt or PROMPT
        data=dict(messages=[dict(role='system',content=prompt),*history[-8:],dict(role='user',content=question)],
            model=self.model,stream=True,max_tokens=180,temperature=.7,chat_template_kwargs={'enable_thinking':False})
        c=http.client.HTTPConnection(HOST,self.port,timeout=25)
        try:
            c.request('POST','/v1/chat/completions',json.dumps(data),self.headers)
            r=c.getresponse()
            if r.status!=200:raise RuntimeError(f'本地模型请求失败 {r.status}')
            def tokens():
                for line in r:
                    if cancel() or line.strip()==b'data: [DONE]':break
                    if line.startswith(b'data:'):
                        for choice in json.loads(line[5:]).get('choices',[]):
                            yield choice.get('delta',{}).get('content') or ''
            yield from (splitter or phrases)(tokens())
        finally:c.close()
