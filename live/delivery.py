"""Select one understated delivery per reply in the existing text stream."""
import re

from voice_turns import PROMPT, compact, phrases


STYLES = {
    "常": "",  # The configured conversational voice.
    "柔": "像跟熟人说话，声音稍微放柔，语速自然，不拖长。",
    "悦": "日常聊天的口吻，语调稍稍明快一点，音量平稳。",
    "静": "语气平静，稍慢一点，像在认真听朋友说话。",
    "趣": "像朋友间随口说笑，轻松一点，平常语速。",
    "清": "像当面给朋友解释，语速平稳，重点说清楚。",
}

STYLE_PROMPT = """你是本机普通话语音助手，不虚构身份和经历，不能联网或查看环境。
根据前文判断当前这句话的意思。开头输出一个不朗读的语气标记，后面直接写口语正文。一轮只用一个标记，别写动作、旁白、引号或表情。
【常】平常交流，没把握也选它。【悦】好消息、喜极而泣。【柔】失落、受挫。【静】疲惫、想安静。【趣】对方开玩笑，顺着接一句。【清】解释知识和步骤。
像朋友聊天，语气淡一点。通常一句短话，先说重点。对方分享心情时，回应让他有这种感受的那件具体事情，例如那些付出的时间或很小的差距。只说感受，不给建议，不用祈使句，不分析情绪本身。别泛泛鼓励、重复祝贺、主动安排下一步或追问。少用感叹号。事实、时间和数字要准确，不知道的别编。对方明确提问就直答，必要时才展开。遇到更正，按用户最后说的为准，保留其他细节。比如改期时只换日期，原先的钟点不变。"""

_TAG = re.compile(r"[【\[［]\s*([\u4e00-\u9fff]{1,6})\s*[】\]］]")


_EXTRA_TAG = re.compile(r"^(?:[（(<]([常柔悦静趣清])[）)>]|\[\([a-z][a-z0-9_ -]{0,48}\)\])\s*", re.I)
_FIELD = re.compile(r'(?:^|[,{，]\s*)["“][a-zA-Z_][\w.-]*["”]\s*[:：]')


# Compare a short suffix across token and phrase boundaries. Repetition can
# otherwise keep producing speech long after a small model loses its train of thought.
_LOOP = re.compile(r"([^\W\d_]\w{3,35}?)\1{2,}")


class Delivery:
    timing = None

    def __init__(self, default, dynamic=True, *, question=""):
        self.default = default or None
        self.dynamic = dynamic
        self.name = "常"
        self.allow_repeats = any(word in question for word in ("重复", "朗读", "遍", "连续说", "绕口令"))
        self.prompt = STYLE_PROMPT if dynamic else PROMPT

    @property
    def instruction(self):
        return STYLES.get(self.name) or self.default

    def split(self, tokens):
        first = True
        recent = ""
        if self.timing:
            tokens = self.timing.observe(tokens)
        for text in phrases(tokens, min_clause=6):
            if self.dynamic:
                extra = _EXTRA_TAG.match(text)
                if extra:
                    if first and extra[1]:
                        self.name = extra[1]
                    text = text[extra.end():]
                # Phrases buffer partial tokens. Metadata never reaches TTS or history.
                marker = _TAG.match(text)
                if marker:
                    if first:
                        self.name = marker[1] if marker[1] in STYLES else "常"
                    text = text[marker.end():].lstrip(" ：:，,")
                text = _TAG.sub(lambda m: "" if m[1] in STYLES else m[0], text).strip()
            text = _EXTRA_TAG.sub("", text).strip().lstrip(">＞ ")
            # Do this after stripping a possible style tag, before any PCM is made.
            if _FIELD.search(text) or text.lstrip().startswith(("{", "[{")):
                return
            if text and re.search(r"\w", text):
                if not self.allow_repeats:
                    recent += compact(text)
                    if _LOOP.search(recent):
                        return
                    recent = recent[-108:]
                first = False
                yield text
