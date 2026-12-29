"""One bounded provisional ASR path. Never the source of a committed question."""
import re

import numpy as np
from pause_model import confidence
from voice_turns import RATE, STOP_WORDS, compact, interjection, wait_frames


def promising(text):
    word = compact(text)
    if (len(word) < 3 and word not in ("你好", "再见")) or word in STOP_WORDS or interjection(text):
        return False
    if word.endswith(("为什么", "多少", "怎么", "什么", "能不能", "我的", "是不是", "可以", "能否",
                      "就", "是", "和", "一个", "有点", "刚", "有", "最", "的", "到", "所以", "说",
                      "好像", "终于", "星期", "想", "太", "应该", "我", "你", "或者", "还是", "因为",
                      "想知道", "学会了", "获得了", "看见了", "发现了", "给了", "讲个",
                      "喜欢", "解释", "一下", "一种", "刚刚", "一件", "需要", "例如")):
        return False
    return wait_frames(text) <= 23


def complete_clause(text):
    word = compact(text)
    if re.search(r"(?:吗|呢|啦|吧|嘛|啊|呀|呗|你好|谢了|再见|拜拜|几|多远|怎么样|好不好|行不行)$", word):
        return True
    if re.search(r".+(?:什么是|什么(?!是)|还是).{2,4}$", word):
        return True
    if len(word) >= 6 and word.endswith(("了", "的呀", "挺好", "不错")):
        return True
    return len(word) >= 5 and confidence(word) > .9


class Anticipation:
    """Only for managed, on-device models. Reuse the existing ASR worker.

    Probes can be skipped or superseded by final recognition. They never
    shorten the silence gate, caption text or update context. The final
    transcript must match the provisional one exactly.
    """
    def __init__(self):
        self.job = None
        self.reset()

    def reset(self):
        if self.job is not None:
            self.job.cancel()
            self.job = None
        self.sent_at = self.attempts = self.at = 0
        self.last = ""
        self.interval = 7
        self.hint = None

    def poll(self, turns):
        n = len(turns.frames)
        if not n or turns.pending is not None or turns.forced or turns.preview is not None:
            return None
        if self.attempts:
            return None
        if self.job is not None and self.job.done():
            job, self.job = self.job, None
            if not job.cancelled():
                try:
                    text, elapsed = job.result()
                except Exception:
                    # Authoritative ASR will report an actual failure.
                    self.hint = None
                    return None
                self.interval = max(6, min(18, round(elapsed/12)))
                stable = text == self.last
                self.last = text
                self.hint = None
                if promising(text) and n - self.sent_at < 10 and elapsed < 180:
                    self.hint = (text, self.sent_at, stable)
        if self.hint:
            text, at, stable = self.hint
            if n - at > 8:
                self.hint = None
                return None
            if complete_clause(text) or (stable and turns.quiet and len(compact(text)) >= 7):
                self.hint = None
                self.attempts += 1
                self.at = at
                return text
        if (self.job is None and 25 <= n <= 186 and not turns.quiet
                and n - self.sent_at >= self.interval):
            signal = np.concatenate([*turns.frames, np.zeros(1024, np.float32)])
            self.job = turns.worker.submit(signal, RATE)
            self.sent_at = n
        return None
