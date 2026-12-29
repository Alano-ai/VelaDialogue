"""Small Mandarin end-of-turn classifier with per-call timing and prosody cues.

The character model is trained once from the examples below. It advises the
silence gate only on ambiguous turns. Explicit commands and unfinished sentence
rules always take priority. No user recordings, model download or disk state.
"""
from collections import Counter, deque
from functools import lru_cache
import math
import re

import numpy as np

# Authored prototypes, not user examples. Focus on the final grammatical unit.
_OPEN = """
要不咱们 你觉得要是 我刚才说到 我打算明天 出发的时候 还有一个问题 我希望你能
不对应该 我得先 我买了一个 你可以帮我 你能不能 能不能把 这次如果 我忘了说
今天本来 我本来想说 我想想看 让我想一下 下一步要 重点在于 放在桌子上面那个
我说的是 这件事其实 但是后来 因为昨天 除了小王还有 不仅如此 首先要 第一件事
等到周末 想请你帮忙 能给我讲一下 我不知道该怎么 我们一起 把日期改到 我想问问
要是一会儿 还有就是 那之后呢我 我比较喜欢 比如说 同事跟我说 我想去一趟
我刚收到一个 假如你是 先别着急 一个是 另一个是 还有一点 我刚刚发现
我想来一杯 我还在想 让我再想想 刚才提到的 等我说完 先说前半句 这个问题是这样
"""
_DONE = """
听起来很不错 我已经学会了 这件事终于做完了 我到家了 今天就到这儿吧 我明白了
我也一样 好的谢谢你 说完啦 这就够了 挺好的 我不想去了 已经结束了 知道啦
我有点困 我有点累 今日天气真好 我真高兴 我现在很开心 感觉好多了 我很难过
帮我解释一下 讲个笑话吧 继续讲下去 可以呀 那就这么定了 我喜欢这个名字
一起去吧 我选第二个 就用这个 讲慢一点 请再说一遍 差不多就行 这个非常有趣
这个主意挺好 我刚回到家 今天工作很顺利 你好呀 早上好 晚安 下次再聊
我不会游泳 我也想试试 我想学做饭 可以继续了 嗯没问题 真有意思 我懂你的意思
换个话题吧 我听不清 我赞同 我完全同意 我刚通过了考试 我想休息一会儿
"""


def _features(s):
    s = s[-9:] + "$"
    for size in (2, 3, 4):
        for i in range(len(s) - size + 1):
            yield s[i:i + size]


@lru_cache(maxsize=1)
def _weights():
    yes = Counter(t for label in _DONE.split() for t in set(_features(label)))
    no = Counter(t for label in _OPEN.split() for t in set(_features(label)))
    return {k: math.log((yes[k] + .6)/(no[k] + .6)) * (1.1 if k.endswith("$") else .35)
            for k in yes.keys() | no.keys()}


def confidence(text):
    model = _weights()
    score = sum(model.get(t, 0) for t in set(_features(text)))
    return 1 / (1 + math.exp(-max(-12, min(12, score))))


def pitch(block):
    """Autocorrelation peak with a voicing check, in Hz for 16 kHz audio."""
    x = block - block.mean()
    energy = float(x @ x)
    if energy < .001:
        return None
    corr = np.correlate(x, x, mode="full")[len(x)-1:]
    lo, hi = 42, min(210, len(x)//2)
    if lo >= hi:
        return None
    lag = int(np.argmax(corr[lo:hi])) + lo
    return 16000/lag if corr[lag] > .42 * energy else None


def contour(voiced):
    if len(voiced) < 7:
        return 0
    a, b = pitch(voiced[-6]), pitch(voiced[-2])
    if a is None or b is None:
        return 0
    ratio = b/a
    if not .65 < ratio < 1.55:
        return 0
    return 1 if ratio > 1.15 else -1 if ratio < .86 else 0


class PausePolicy:
    def __init__(self, mode):
        self.mode = mode
        self.clear()

    def clear(self):
        self.pauses = deque(maxlen=10)
        self.paces = deque(maxlen=8)

    def resumed(self, silence):
        if 5 <= silence <= 40:
            self.pauses.append(silence)

    def completed(self, text, frames):
        if len(text) >= 4 and frames >= 20:
            self.paces.append(min(12, len(text) / (.032 * frames)))

    def frames(self, base, text, voice, continued):
        # A speaker who resumes just to retract the preceding phrase may
        # need another pause to formulate its replacement. Leave standalone
        # "算了", explicit questions and already corrected sentences alone.
        if (continued and base > 10 and len(text) >= 4
                and text.endswith(("算了", "不对", "说错了", "我改一下", "更正一下", "我重新说"))
                and not text.endswith(("对不对", "就算了", "也算了"))):
            return 61 if self.mode == "patient" else 56
        if self.mode == "standard" or not text or base == 6 and len(text) <= 3:
            return base
        if base >= 27:  # Do not sacrifice a condition, number or a correction.
            return base + (5 if self.mode == "patient" else 0)
        if self.mode == "patient":
            return min(32, base+6)
        if self.mode == "quick":
            return max(6, base-4)
        if base <= 10:
            return base
        p = confidence(text)
        if p < .23 or re.search(r"(?:我说的|本来想|说到|好像|要不|要不要我|好比|再就是|主要是|问题是|还有一点)$",text):
            return 29
        n = base
        if p >= .82:
            n = min(n, 14)
        elif text.endswith(("了", "吧", "啦", "呀", "啊")):
            n = min(n, 17)
        elif re.search(r"(?:有点|很|挺|特别)(?:开心|难过|高兴|累|困|紧张|冷|难|好)$",text):
            n = 14
        # Tone is weak evidence in Mandarin. It can move a decision by at most 32 ms.
        n += contour(voice)
        if len(self.paces) >= 3:
            pace = float(np.median(self.paces))
            n += 2 if pace < 3 else -1 if pace > 6 else 0
        if self.pauses:
            n = max(n, min(29, int(np.percentile(self.pauses, 80)) + 4))
        if continued:
            n = max(22, n)
        return max(12,min(29,n))
