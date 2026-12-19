"""Bounded, local text history. Audio and model context never enter this file."""
import json
from collections import deque
from datetime import datetime
from pathlib import Path
from queue import SimpleQueue
from threading import Thread


class TurnLog:
    limit = 100

    def __init__(self, path, on_error):
        self.path = Path(path)
        self.on_error = on_error
        self.queue = SimpleQueue()
        self.writer = Thread(target=self._write, name="conversation-log", daemon=True)
        self.writer.start()

    def record(self, question, spoken, status):
        self.queue.put(dict(time=datetime.now().astimezone().isoformat(timespec="seconds"),
                            user=question, assistant=spoken, status=status))

    def close(self):
        self.queue.put(None)
        self.writer.join()

    def _write(self):
        rows = deque(maxlen=self.limit)
        loaded = False
        temp = self.path.with_suffix(".tmp")
        while (row := self.queue.get()) is not None:
            try:
                if not loaded:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    if self.path.exists():
                        data = json.loads(self.path.read_text(encoding="utf-8"))
                        if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
                            raise ValueError("Unexpected log format")
                        rows.extend(data)
                    loaded = True
                rows.append(row)
                temp.write_text(json.dumps(list(rows), ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
                temp.replace(self.path)
            except (OSError, ValueError) as exc:
                self.on_error(type(exc).__name__)
