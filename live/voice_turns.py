"""16 kHz turn detector and Chinese spoken phrasing. No device or network access."""
from collections import deque
import hashlib
import re
import time

import numpy as np

from pause_model import PausePolicy
from recognition import recognize

FRAME = 512
RATE = 16000
STEP = FRAME / RATE
PROMPT = (
    "你是运行在本机的语音对话助手。没有固定人名、性别、年龄或虚构的个人经历。"
    "用自然的普通话与用户交流，优先回答对方刚才的问题。根据上下文接话，别照搬用户的话。"
    "通常说一两句短句。需要解释时分开讲，先说最有用的内容。"
    "听到纠正就采用新信息。没有联网或查看用户环境的能力。"
    "只输出可以直接说出口的内容，不用 Markdown、表情符号或动作描写。"
)


def phrases(tokens, *, min_clause=4):
    """Emit at punctuation, never after an arbitrary count of Chinese characters."""
    buf = ""
    for token in tokens:
        for ch in token:
            if ch in "*#_~\x60":
                continue
            if ch in ",:" and buf[-1:].isdigit():
                buf += ch
                continue
            buf += ch
            if (ch in "。！？!?；;…\n" or
                    (ch in "，,：:" and len(compact(buf)) >= min_clause)):
                if re.search(r"\w", buf):
                    yield buf.strip()
                buf = ""
    if re.search(r"\w", buf):
        yield buf.strip()


def compact(text):
    return re.sub(r"[\W_]+", "", text)


STOP_WORDS = frozenset({
    "停", "停止", "停一下", "先停一下", "暂停", "打住", "先别说", "等一下", "等下",
    "稍等", "先听我说", "让我说完", "别说了", "停下", "停一停", "先停", "先等等",
    "请等一下", "请停一下", "先等一下", "打断一下", "请停下", "稍等一下", "先别说了",
})
_QUESTION = re.compile(
    r"谁|什么|怎么|为什么|哪[个里儿边种天杯位些家条]|几[点个天分月岁次颗时]|星期几|"
    r"多少|多久|多远|如何|能否|是否|可不可以|好不好|要不要|行不行|是不是")
_SCENARIO = re.compile(r"^(?:假如|假设|如果|要是|比如|因为|虽然|只要|当我|有一天)")
_QUANTITY = re.compile(r"(?:[零一二两三四五六七八九十百千万半\d]+(?:点半?|分钟|小时|天|月|年|次|个.{0,3}))$")


def wait_frames(text):
    """Silence required to commit. A frame is 32 ms, not an ASR token."""
    s = compact(text)
    if not s or s in STOP_WORDS or interjection(s) or s in {"你好", "再见", "谢谢"}:
        return 6
    if s.endswith(("让我想想", "我想一下", "等我一下", "我还没说完", "我还没有说完", "先听我说完")):
        return 40
    if s.endswith(("我觉得", "我想说", "我想", "那个", "因为", "如果", "但是", "然后",
                   "还有", "所以", "就是", "比如", "呃", "的话", "本来", "和", "要是",
                   "其实", "还是说", "不对", "说的是", "我的意思是", "首先", "接下来", "改成", "或者", "我想问", "我想问一下",
                   "我想知道", "我打算", "等我说完", "我还想", "能不能帮我")):
        return 30
    if s.endswith(("吗", "呢", "么")) or text.rstrip().endswith(("？", "?")):
        return 6
    if _QUESTION.search(s) and not s.endswith(("去", "在", "把", "给", "从", "到", "跟")):
        return 8
    if _SCENARIO.search(s) and not re.search(r"那就|所以|但是|就会|那我", s):
        # Leave room for an unspoken consequence, including VAD onset lag
        # after a breath. A complete question has already returned above.
        return 33 if s.startswith(("假如", "假设", "如果", "要是", "只要")) else 28
    if _QUANTITY.search(s) or s.endswith(("去", "从", "到", "给", "跟", "把", "打算")):
        return 27
    if s.endswith(("不错", "就这样", "说完了", "可以了", "行了", "知道了")):
        return 10
    # A fast model must not decide how much room the user gets to continue.
    return 19 if s.endswith(("了", "啦", "呀", "吧", "哦", "啊")) else 23


_AFFIRMATIVE = re.compile(
    r"嗯{1,3}|嗯哼|[嗯哦噢啊呵哈哎诶唔呃]{0,3}(?:对{1,3}[啊呀的]?|是的|没错|好的?)")


def affirmative(text):
    """Match the entire reply so a correction or a new question cannot be swallowed."""
    return bool(_AFFIRMATIVE.fullmatch(compact(text)))


def interjection(text):
    s = compact(text)
    return bool(_AFFIRMATIVE.fullmatch(s)) or s in {
        "哼", "唔", "呃", "哦", "哦哦", "啊", "呵", "呵呵", "呵呵呵", "你继续"}


class Silero:
    def __init__(self, models):
        import onnxruntime as ort
        path = models / "silero-vad-v6.2/silero_vad.onnx"
        if hashlib.sha256(path.read_bytes()).hexdigest() != (
                "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"):
            raise ValueError("Silero v6.2 权重校验失败")
        opt = ort.SessionOptions()
        opt.intra_op_num_threads = opt.inter_op_num_threads = 1
        opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.model = ort.InferenceSession(str(path), opt, providers=["CPUExecutionProvider"])
        self.rate = np.array(RATE, dtype=np.int64)
        self.reset()

    def reset(self):
        self.state = np.zeros((2, 1, 128), dtype=np.float32)
        self.window = np.zeros((1, FRAME + 64), dtype=np.float32)

    def __call__(self, frame):
        self.window[0, 64:] = frame
        value, self.state = self.model.run(None, {
            "input": self.window, "state": self.state, "sr": self.rate})
        self.window[0, :64] = frame[-64:]
        return float(value[0, 0])


class Turns:
    """Mutable VAD/endpoint state belongs to the session, never the ASR worker."""
    def __init__(self, vad, ear, worker=None, *, patience="standard"):
        self.policy = PausePolicy(patience)
        self.vad, self.ear = vad, ear
        self.worker = worker
        self.pending = None
        self.asr_ms = 0.
        self.noise = .001
        self.reset()

    def reset(self):
        self._revoke()
        self.vad.reset()
        self.pre = deque(maxlen=9)
        self.frames = []
        self.hits = self.quiet = 0
        self.peak = 0
        self.required = 0
        self.continued = False
        self.forced = False
        self.during_reply = False

    def _revoke(self):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        self.preview = None

    def _accept(self, text, elapsed):
        self.asr_ms = elapsed
        self.preview = text
        voice = self.frames[:-self.quiet] if self.quiet else self.frames
        word = compact(text)
        self.required = self.policy.frames(wait_frames(text), word, voice, self.continued)
        if word == "嗯" and not self.during_reply:
            # One hum may answer a question or start a much longer utterance.
            # Permit the next syllable to retract it, even after a long breath.
            self.required = max(self.required, 36)

    def poll(self):
        if self.pending is not None and self.pending.done():
            job, self.pending = self.pending, None
            self._accept(*job.result())

    @property
    def candidate(self):
        """Start preparing ordinary turns early, but give unfinished clauses more time."""
        if self.preview and not self.during_reply and compact(self.preview) == "嗯":
            # VoiceSession still requires a preceding question to prepare this
            # answer. Keep a possible affirmative inaudible until the gate opens.
            return self.preview if self.quiet >= 18 else None
        if not self.preview or self.required >= 30 or not compact(self.preview):
            return None
        if re.fullmatch("[哼呵呃唔啊嗯]+", compact(self.preview)):
            return None
        if self.required > 23 and self.quiet < self.required - 8:
            return None
        return self.preview

    def feed(self, frame, on_start, *, confirm=2, during_reply=False, playback_match=False, defer=False):
        level = float(np.std(frame))
        probability = self.vad(frame)
        if not self.frames:
            self.pre.append(frame)
            if probability < .12:
                self.noise = .97*self.noise + .03*min(.01, level)
            # VAD state may stay high after an echo frame has been suppressed.
            floor = max(.0004, min(.005, self.noise*1.65)) if during_reply else .0004
            if playback_match:
                self.hits = 0
                return None
            confidence = .60 if during_reply else .52
            if during_reply and confirm == 1 and level >= .04:
                # Clear, high-energy independent speech need not wait for a full vowel.
                confidence = .30
            elif during_reply and confirm == 2 and level >= .028:
                # A sustained aspirated onset (e.g. "停") can precede a vowel
                # by 100 ms. Still require two frames and positive VAD evidence.
                if np.count_nonzero(np.diff(np.signbit(frame))) > .35 * len(frame):
                    confidence = .26
            self.hits = self.hits+1 if probability >= confidence and level > floor else 0
            if self.hits < confirm:
                return None
            self.during_reply = during_reply
            self.frames = list(self.pre)
            on_start()
        else:
            self.frames.append(frame)
        self.peak = max(level, .975*self.peak)
        floor = max(.0004, min(self.noise*1.7, .006), self.peak*.028)
        active = probability > .28 and level > floor
        if active:
            if self.quiet >= 4 and (self.preview or self.pending is not None):
                self.continued = True
                self.policy.resumed(self.quiet)
            self.quiet = 0
            self._revoke()
        else:
            self.quiet += 1
        self.forced = len(self.frames) >= 600
        if self.preview is None and self.pending is None and (
                self.quiet >= (4 if during_reply else 3) or self.forced):
            signal = np.concatenate(self.frames)
            if during_reply and len(signal) < RATE * 2:
                # Include enough trailing silence for a final short consonant.
                signal = np.pad(signal, (0, 1600))
            if self.worker is not None:
                self.pending = self.worker.submit(signal, RATE, during_reply=during_reply)
            else:
                # Deterministic, accelerated offline replays have no wall clock.
                start = time.perf_counter()
                self._accept(recognize(self.ear, signal, RATE, during_reply),
                             1000 * (time.perf_counter() - start))
        if not defer:
            self.poll()
            return self.take_ready(self.forced)

    def take_ready(self, force=False):
        # Repeated pauses in one statement warrant a little more room.
        # Do not postpone draft generation or an explicit question / command.
        required = 24 if self.continued and self.required in (19, 23) else self.required
        if self.during_reply and self.preview and interjection(self.preview):
            # A short “对” may be followed by a correction, e.g. “不对，改到周五”.
            required = max(required, 13)
        if self.preview is None or (not force and self.quiet < required):
            return None
        result = self.preview
        self.policy.completed(compact(result), max(1, len(self.frames)-self.quiet-7))
        self.reset()
        return result
