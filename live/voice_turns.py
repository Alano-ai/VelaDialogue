"""16 kHz turn detector and Chinese spoken phrasing. No device or network access."""
from collections import deque
import hashlib
import re

import numpy as np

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
    "稍等", "先听我说", "让我说完", "别说了",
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
    if s.endswith(("让我想想", "我想一下", "等我一下", "我还没说完", "先听我说完")):
        return 40
    if s.endswith(("我觉得", "我想说", "我想", "那个", "因为", "如果", "但是", "然后",
                   "还有", "所以", "就是", "比如", "呃", "的话", "本来", "和", "要是",
                   "其实", "还是说", "不对", "我的意思是", "首先", "接下来", "改成", "或者", "我想问", "我想问一下",
                   "我想知道", "我打算", "等我说完", "我还想", "能不能帮我")):
        return 30
    if s.endswith(("吗", "呢", "么")) or text.rstrip().endswith(("？", "?")):
        return 6
    if _QUESTION.search(s) and not s.endswith(("去", "在", "把", "给", "从", "到", "跟")):
        return 8
    if _SCENARIO.search(s) and not re.search(r"那就|所以|但是|就会|那我", s):
        return 28
    if _QUANTITY.search(s) or s.endswith(("去", "从", "到", "给", "跟", "把", "打算")):
        return 27
    if s.endswith(("不错", "就这样", "说完了", "可以了", "行了", "知道了")):
        return 10
    # A fast model must not decide how much room the user gets to continue.
    return 19 if s.endswith(("了", "啦", "呀", "吧", "哦", "啊")) else 23


def interjection(text):
    return compact(text) in {"嗯", "嗯嗯", "哦", "哦哦", "啊", "对", "对对", "对对对", "是的", "你继续"}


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
    """Run on the capture worker. ASR starts during silence and is invalidated on resumption."""
    def __init__(self, vad, ear):
        self.vad, self.ear = vad, ear
        self.noise = .001
        self.reset()

    def reset(self):
        self.vad.reset()
        self.pre = deque(maxlen=9)
        self.frames = []
        self.hits = self.quiet = 0
        self.preview = None
        self.peak = 0
        self.required = 0
        self.continued = False

    @property
    def candidate(self):
        """Start preparing ordinary turns early, but give unfinished clauses more time."""
        if not self.preview or self.required >= 30 or not compact(self.preview):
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
            self.hits = self.hits+1 if probability >= confidence and level > floor else 0
            if self.hits < confirm:
                return None
            self.frames = list(self.pre)
            on_start()
        else:
            self.frames.append(frame)
        self.peak = max(level, .975*self.peak)
        floor = max(.0004, min(self.noise*1.7, .006), self.peak*.028)
        active = probability > .28 and level > floor
        if active:
            if self.preview and self.quiet >= 4:
                self.continued = True
            self.quiet = 0
            self.preview = None
        else:
            self.quiet += 1
        force = len(self.frames) >= 600
        if self.preview is None and (self.quiet >= (4 if during_reply else 3) or force):
            self.preview = self.ear.transcribe(np.concatenate(self.frames), RATE)
            self.required = wait_frames(self.preview)
        # A withheld reply may still be invalidated by the next capture frame.
        if force or not defer or self.quiet >= 32:
            return self.take_ready(force)

    def take_ready(self, force=False):
        # Repeated pauses in one statement warrant a little more room.
        # Do not postpone draft generation or an explicit question / command.
        required = 24 if self.continued and self.required in (19, 23) else self.required
        if self.preview is None or (not force and self.quiet < required):
            return None
        result = self.preview
        self.reset()
        return result
