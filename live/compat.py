"""OpenAI-compatible chat on loopback, optionally owning a CPU llama.cpp process."""
import atexit
import http.client
import io
import json
import math
import os
import secrets
import select
import socket
import subprocess
import threading
import time

from settings import ROOT, LLAMA, endpoint, resolve
from child_process import guard_process, stop_process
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


def events(response, cancel, timing=None):
    if getattr(response, "getheader", lambda *_: "")("Content-Type", "").startswith("application/json"):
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
            if timing:
                stats = obj.get("timings")
                rate = stats.get("predicted_per_second") if isinstance(stats, dict) else None
                if isinstance(rate, (float, int)) and math.isfinite(rate) and rate > 0:
                    timing.token_rate = round(rate, 1)
                usage = obj.get("usage")
                if not timing.token_rate and isinstance(usage, dict) and timing.token:
                    count = usage.get("completion_tokens")
                    span = time.perf_counter() - timing.token
                    if isinstance(count, int) and count > 1 and span > 0:
                        timing.token_rate = round((count - 1) / span, 1)
            if "error" in obj:
                raise RuntimeError("本机服务返回生成错误")
            for choice in obj.get("choices", [])[:1]:
                yield choice.get("delta", {}).get("content") or ""


class _CancellableRead(io.RawIOBase):
    """Windows shutdown() alone need not wake an in-progress timed recv."""
    def __init__(self, sock, stopped, timeout):
        super().__init__()
        self.sock, self.stopped, self.timeout = sock, stopped, timeout
        # Retain a file reference even if HTTPConnection sees Connection: close.
        self.raw = sock.makefile("rb", buffering=0)

    def readable(self):
        return True

    def close(self):
        self.raw.close()
        super().close()

    def readinto(self, buf):
        deadline = time.monotonic() + self.timeout
        while not self.stopped():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("等待本机对话服务超时")
            ready, _, _ = select.select([self.sock], [], [], min(.02, remaining))
            if ready:
                return self.raw.readinto(buf)
        raise ConnectionAbortedError("已取消生成")


class StreamingChat:
    """One outstanding request per session. Wake a blocked response read on cancel."""
    active_socket = timing = None
    private_mode = False

    def cancel_pending(self):
        sock = self.active_socket
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def stream(self, host, port, path, payload, auth, cancel, splitter, timeout):
        def stopped():
            return cancel() or self.stopped.is_set()

        if stopped():
            return
        conn = http.client.HTTPConnection(host, port, timeout=timeout)

        class ResponseSocket:
            def __init__(self, sock):
                self.sock = sock

            def makefile(self, _mode):
                return io.BufferedReader(_CancellableRead(self.sock, stopped, timeout))

        conn.response_class = lambda sock, **kw: http.client.HTTPResponse(ResponseSocket(sock), **kw)
        try:
            conn.connect()
            self.active_socket = conn.sock
            if stopped():
                return
            conn.request("POST", path, json.dumps(payload), auth)
            if stopped():
                return
            response = conn.getresponse()
            if response.status != 200:
                raise RuntimeError(f"本机模型请求失败，HTTP {response.status}")
            for piece in (splitter or phrases)(visible(events(response, stopped, self.timing))):
                if stopped():
                    return
                yield piece
        except (OSError, http.client.HTTPException, ValueError):
            if not stopped():
                raise
        finally:
            self.active_socket = None
            conn.close()


class CompatibleChat(StreamingChat):
    def __init__(self, s):
        self.path = resolve(s["gguf"]) if s["chat"] == "gguf" else None
        self.model = "vela-local" if self.path else s["model"].strip()
        self.url = "" if self.path else s["url"]
        self.key = secrets.token_hex(24) if self.path else os.getenv("VELA_LOCAL_API_KEY", "")
        self.proc = None
        self.release_job = None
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
                with open(os.devnull if self.private_mode else log, "wb") as out:
                    self.proc = subprocess.Popen(cmd, cwd=LLAMA.parent, stdin=subprocess.DEVNULL,
                        stdout=out, stderr=out, env=dict(os.environ, LLAMA_API_KEY=self.key),
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    self.release_job = guard_process(self.proc)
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

    def close(self):
        self.stopped.set()
        self.cancel_pending()
        with self.lock:
            release, self.release_job = self.release_job, None
            stop_process(self.proc, release)
        atexit.unregister(self.close)

    def reply(self, history, question, cancel, *, prompt=None, splitter=None):
        if cancel() or self.stopped.is_set():
            return
        host, port, prefix = endpoint(self.url)
        payload = dict(model=self.model, stream=True, max_tokens=180, temperature=.7,
                       messages=[dict(role="system", content=prompt or PROMPT), *history[-8:],
                                 dict(role="user", content=question)])
        if self.path:
            payload["stream_options"] = {"include_usage": True}
            payload["chat_template_kwargs"] = {"enable_thinking": False}
        yield from self.stream(host, port, prefix + "/chat/completions", payload,
                               headers(self.key), cancel, splitter, timeout=30)
