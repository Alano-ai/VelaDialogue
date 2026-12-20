"""OpenAI-compatible chat on loopback, optionally owning a CPU llama.cpp process."""
import atexit
import http.client
import json
import os
import secrets
import socket
import subprocess
import threading
import time

from settings import ROOT, LLAMA, endpoint, resolve
from voice_turns import PROMPT, phrases


def headers(token):
    result = {"Content-Type": "application/json"}
    if token:
        result["Authorization"] = "Bearer " + token
    return result


def model_ids(url, token=None):
    host, port, prefix = endpoint(url)
    conn = http.client.HTTPConnection(host, port, timeout=3)
    try:
        key = os.getenv("VELA_LOCAL_API_KEY") if token is None else token
        conn.request("GET", prefix + "/models", headers=headers(key))
        response = conn.getresponse()
        if response.status != 200:
            raise RuntimeError(f"读取本机模型列表失败，HTTP {response.status}")
        return [m["id"] for m in json.load(response)["data"] if isinstance(m.get("id"), str)]
    finally:
        conn.close()


def visible(tokens):
    """Withhold partial reasoning delimiters even when split across events."""
    hidden, pending = False, ""
    for token in tokens:
        pending += token
        while pending:
            tag = "</think>" if hidden else "<think>"
            before, match, after = pending.partition(tag)
            if match:
                if before and not hidden:
                    yield before
                hidden, pending = not hidden, after
                continue
            n = next(i for i in range(len(tag)-1, -1, -1) if pending.endswith(tag[:i]))
            cut = len(pending) - n
            if cut and not hidden:
                yield pending[:cut]
            pending = pending[cut:]
            break


def events(response, cancel):
    if response.getheader("Content-Type", "").startswith("application/json"):
        if not cancel():
            yield json.load(response)["choices"][0]["message"]["content"] or ""
        return
    for line in response:
        if cancel():
            return
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            return
        if data:
            obj = json.loads(data)
            if "error" in obj:
                raise RuntimeError("本机服务返回生成错误")
            for choice in obj.get("choices", [])[:1]:
                yield choice.get("delta", {}).get("content") or ""


class CompatibleChat:
    def __init__(self, s):
        self.path = resolve(s["gguf"]) if s["chat"] == "gguf" else None
        self.model = "vela-local" if self.path else s["model"].strip()
        self.url = "" if self.path else s["url"]
        self.key = secrets.token_hex(24) if self.path else os.getenv("VELA_LOCAL_API_KEY", "")
        self.proc = None
        self.active_socket = None
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        atexit.register(self.close)

    def load(self):
        if not self.path:
            endpoint(self.url)
            return  # /models discovery is optional for external servers
        try:
            with self.lock:
                if self.stopped.is_set() or self.proc:
                    return
                with socket.socket() as sock:
                    sock.bind(("127.0.0.1", 0))
                    port = sock.getsockname()[1]
                self.url = f"http://127.0.0.1:{port}/v1"
                cmd = [str(LLAMA), "--host", "127.0.0.1", "--port", str(port),
                       "-m", str(self.path), "--alias", self.model, "--ctx-size", "4096",
                       "--threads", "4", "--parallel", "1", "--no-webui", "--offline",
                       "--no-mmproj", "--reasoning", "off"]
                log = ROOT / "private/llama.log"
                log.parent.mkdir(exist_ok=True)
                with log.open("wb") as out:
                    self.proc = subprocess.Popen(cmd, cwd=LLAMA.parent, stdin=subprocess.DEVNULL,
                        stdout=out, stderr=out, env=dict(os.environ, LLAMA_API_KEY=self.key),
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            deadline = time.monotonic() + 180
            while not self.stopped.is_set():
                if self.proc.poll() is not None:
                    raise RuntimeError("GGUF 加载失败，请查看 private/llama.log")
                try:
                    if self.model in model_ids(self.url, self.key):
                        return
                except (OSError, RuntimeError, http.client.HTTPException):
                    pass
                if time.monotonic() > deadline:
                    raise TimeoutError("GGUF 加载超时，请查看 private/llama.log")
                self.stopped.wait(.2)
        except BaseException:
            self.close()
            raise

    def cancel_pending(self):
        # Wake a blocked read even if the server is still preparing its first token.
        sock = self.active_socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def close(self):
        self.stopped.set()
        self.cancel_pending()
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
        atexit.unregister(self.close)

    def reply(self, history, question, cancel, *, prompt=None, splitter=None):
        if cancel() or self.stopped.is_set():
            return
        host, port, prefix = endpoint(self.url)
        payload = dict(model=self.model, stream=True, max_tokens=180, temperature=.7,
                       messages=[dict(role="system", content=prompt or PROMPT), *history[-8:],
                                 dict(role="user", content=question)])
        if self.path:
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        conn = http.client.HTTPConnection(host, port, timeout=30)
        try:
            conn.request("POST", prefix + "/chat/completions", json.dumps(payload), headers(self.key))
            self.active_socket = conn.sock
            if cancel() or self.stopped.is_set():
                return
            r = conn.getresponse()
            if r.status != 200:
                raise RuntimeError(f"本机模型请求失败，HTTP {r.status}")
            for piece in (splitter or phrases)(visible(events(r, cancel))):
                if cancel() or self.stopped.is_set():
                    return
                yield piece
        finally:
            self.active_socket = None
            conn.close()
