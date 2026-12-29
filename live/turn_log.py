"""Bounded, local text history. Audio and model context never enter this file."""
from collections import deque
from datetime import datetime
from pathlib import Path
from queue import SimpleQueue
from threading import Event, Thread
from preferences import read_json, write_json


def history_at(path):
    data = read_json(path, [])
    if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
        raise ValueError("会话记录格式不正确，已保留原文件")
    return data


class TurnLog:
    limit = 100

    def __init__(self, path, on_error, limit=100):
        if not 1 <= limit <= 500:
            raise ValueError("记录上限必须在 1 到 500 之间")
        self.limit = limit
        self.path = Path(path)
        self.on_error = on_error
        self.queue = SimpleQueue()
        self.writer = Thread(target=self._write, name="conversation-log", daemon=True)
        self.writer.start()

    def record(self, question, spoken, status):
        self.queue.put(dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
                            user=question, assistant=spoken, status=status))

    def flush(self):
        # Release the call lock only after queued writes are visible to Settings.
        event = Event()
        self.queue.put(event)
        while not event.wait(.1):
            if not self.writer.is_alive():
                raise RuntimeError("会话记录写入线程已停止")

    def close(self):
        self.queue.put(None)
        self.writer.join()

    def _write(self):
        while (row := self.queue.get()) is not None:
            if isinstance(row, Event):
                row.set()
                continue
            try:
                # An idle user can clear history without restarting this process.
                rows = deque(history_at(self.path), maxlen=self.limit)
                rows.append(row)
                write_json(self.path, list(rows))
            except (OSError, ValueError, RecursionError) as exc:
                self.on_error(type(exc).__name__)
            finally:
                # History can be cleared from the settings window while idle.
                rows = row = None
