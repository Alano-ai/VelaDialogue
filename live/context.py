"""Bounded extractive context and opt-in, user-editable local notes."""
from collections import deque
import re
import unicodedata

from preferences import MEMORY, read_json, write_json
from voice_turns import affirmative, compact, interjection


def clean(text):
    return " ".join(text.split()).strip(" 。！？!?,，；;、")


def validate_notes(notes):
    if not isinstance(notes, dict) or len(notes) > 32:
        raise ValueError("记忆需为键值表，最多 32 条。")
    result = {}
    for k, v in notes.items():
        if not isinstance(k, str) or not isinstance(v, str):
            raise ValueError("记忆名称和内容必须是文字。")
        k, v = k.strip(), clean(v)
        if (not k or not v or len(k) > 18 or len(v) > 100 or k in result
                or any(unicodedata.category(c) == "Cc" for c in k+v)):
            raise ValueError("记忆名称需唯一且不超过 18 字，内容为 1–100 字。")
        result[k] = v
    return result


def notes_at(path=MEMORY):
    return validate_notes(read_json(path, {}))


def save_notes(notes, path=MEMORY):
    write_json(path, validate_notes(notes))


# Explicit voice operations only. A plain mention never creates a disk record.
_FACTS = (
    ("称呼", r"(?:我(?:的名字是|叫)|叫我|请叫我|称呼我为)(.{1,16})"),
    ("偏好", r"我(?:最)?喜欢(.{1,40})"),
    ("忌口", r"我(?:不吃|不能吃|忌口)(.{1,40})"),
    ("过敏", r"我对(.{1,40})过敏"),
    ("所在地", r"我(?:住在|来自)(.{1,24})"),
)
_ALIAS = {"名字": "称呼", "姓名": "称呼", "爱好": "偏好", "住址": "所在地"}
_REPAIR = re.compile(r"(?:不对|改成|改为|改到|应该是|其实是|我说的是|说错了|算了|还是用|更正为)[，, ]*")
_DATE = re.compile(r"(?:周|星期|礼拜)[一二三四五六日天]|[今明后]天|\d{1,2}月\d{1,2}[日号]")
_TIME = re.compile(r"(?:上午|下午|早上|晚上|中午)?(?:[一二三四五六七八九十两\d]+点(?:半|[零一二三四五六七八九十\d]+分?)?|\d{1,2}:\d{2})")


def parse_fact(s, explicit=False):
    for key, pattern in _FACTS:
        match = re.fullmatch(pattern, s)
        if match:
            return key, clean(match[1])
    if explicit:
        field = re.fullmatch(r"(?:我的)?([\w]{1,18}?)(?:改成|改为|是|叫|[：:])(.{1,100})", s)
        if field:
            return _ALIAS.get(field[1], field[1]), clean(field[2])
    return None


def note_action(text):
    s = clean(text)
    forget = re.fullmatch(r"(?:请)?(?:忘掉|忘记|删除记忆)[，, ]*(?:我的)?([\w]{1,18})", s)
    if forget:
        return "forget", _ALIAS.get(forget[1], forget[1]), ""
    update = re.fullmatch(r"(?:请你?|麻烦你)?(?:帮我)?(?:记住|记一下|更新记忆)[，,：: ]*(.+)", s)
    if update:
        if re.search(r"[?？]|算了|别记|不要记|不用记|取消记忆", text) or re.search(
                r"(?:吗|呢|好不好|行不行)$", update[1]):
            return ("clarify", "", "")
        match = _REPAIR.search(update[1])
        fact = parse_fact(_REPAIR.split(update[1])[-1], explicit=True) if match else None
        if match and not fact:
            # "记住我叫小林，不对，改成小李" must not store the discarded name.
            before = parse_fact(clean(update[1][:match.start()]), explicit=True)
            replacement = clean(_REPAIR.split(update[1])[-1])
            if before and replacement and len(replacement) <= 40 and not re.search(
                    r"[，,。！？!?]|算了|说错了|忘记|不是", replacement):
                fact = before[0], replacement
            elif match[0].startswith(("改成", "改为")) and not before:
                fact = parse_fact(update[1], explicit=True)
        elif not match:
            fact = parse_fact(update[1], explicit=True)
        if fact and fact[1]:
            return ("set", *fact)
        return ("clarify", "", "")
    return None


def is_reply(text):
    # A question earlier in a monologue and an emphatic "呢。" are not
    # invitations to treat the next nonverbal sound as a full response.
    last = re.split(r"[。！!?？\n]", text.rstrip(" 。！!"))[-1]
    return text.rstrip().endswith(("?", "？")) or bool(re.search(
        r"吗$|(?:你|你们|您|你觉得|你说|怎么办)呢$|愿不愿意|要不要|好不好|行不行|对不对", last))


class Context:
    """In-memory details reset at hangup. Disk notes require explicit permission."""
    def __init__(self, prefs, *, external=False, path=MEMORY):
        self.prefs, self.external, self.path = prefs, external, path
        self.reset()

    def reset(self):
        self.details = {}
        self.excerpts = deque(maxlen=5)
        self.last_answer = ""
        self.tone = "常"

    def accepts(self, text):
        if compact(text) in {"我想想看", "让我想想", "先等我一下", "等我一下", "我还没说完",
                              "我还没有说完", "我想一下", "我还在想", "我还没想好", "先听我说完"}:
            return False
        if not interjection(text):
            return True
        # Hums, sighs and hesitations can be fragments at the start of a
        # longer sentence. Only explicit affirmations answer a prior question.
        if compact(text) == "你继续":
            return bool(self.last_answer)
        return affirmative(text) and is_reply(self.last_answer)

    def action(self, text):
        return note_action(text)

    def apply(self, action):
        """Called on committed user text only, never from a draft."""
        if not self.prefs.notes_enabled:
            return "长期记忆现在是关闭的，没有修改。"
        op, key, value = action
        if op == "clarify":
            return "请告诉我要记住什么，比如，记住我叫小林。"
        notes = notes_at(self.path)
        if op == "forget":
            self.details.pop(key, None)
            self.excerpts.clear()
            if key not in notes:
                return f"没有找到关于{key}的长期记忆。"
            del notes[key]
            answer = f"已经忘掉{key}了。"
        else:
            self.details.pop(key, None)
            notes.pop(key, None)
            notes[key] = value
            answer = f"好，我记住{key}了。"
        save_notes(notes, self.path)
        return answer

    def observe(self, text, spoken, evicted=None):
        if spoken:
            self.last_answer = spoken
        s = clean(text)
        if note_action(s) or interjection(s):
            return
        # Only extract facts from declarations, not a question or a quotation.
        if not is_reply(text) and not re.search(r"什么|怎么|如果|假如|请问|是不是|我猜|例如|比如|“", s):
            clause = _REPAIR.split(s)[-1]
            clause = re.split(r"(?:而|，)是", clause)[-1] if "不是" in clause and "而是" in clause else clause
            fact = parse_fact(clause)
            if fact and fact[1]:
                self.details[fact[0]] = fact[1]
            if re.search(r"改[成到为]|会议|约[好在]|预约|出[发门]|见面|提醒|安排|开会", s) or (
                    self.details.get("日期") and _REPAIR.search(s)):
                for key, pattern in (("日期", _DATE), ("钟点", _TIME)):
                    found = pattern.findall(re.split(r"[,，]?不是", clause)[0])
                    if found:
                        self.details[key] = found[-1]
        if evicted:
            prev = clean(evicted)
            if (prev and not note_action(prev) and not interjection(prev) and not parse_fact(prev)
                    and not _DATE.search(prev) and not _TIME.search(prev) and not _REPAIR.search(prev)):
                self.excerpts.append(prev[:42])

    @staticmethod
    def recent(history):
        """Keep pairs together and cap the verbatim history supplied to a 4k model."""
        result = []
        left = 1400
        end = len(history) - len(history) % 2
        for index in range(end-2, max(-1, end-9), -2):
            pair = history[index:index+2]
            texts = [entry["content"] for entry in pair]
            size = sum(map(len, texts))
            if size > left:
                if result:
                    break
                # Keep the latest corrections at the end of a long utterance.
                pair = [dict(entry, content=entry["content"][-700:]) for entry in pair]
                size = sum(len(entry["content"]) for entry in pair)
            result[:0] = pair
            left -= size
        return result

    def prompt(self, question):
        """Use recent excerpts as low-priority reference material, bounded for 4k contexts."""
        parts = []
        if self.prefs.persona.strip():
            parts.append("交流风格：" + self.prefs.persona.strip())
        if self.excerpts:
            parts.append("较早话题摘要（可能已更正）：" + " / ".join(self.excerpts))
        facts = {}
        if self.prefs.notes_enabled and (not self.external or self.prefs.share_notes):
            notes = notes_at(self.path)
            # Mentioned fields first, then a few recently saved preferences.
            for k in sorted(reversed(notes), key=lambda k: k not in question)[:6]:
                facts[k] = notes[k]
        facts.update(self.details)
        if facts:
            parts.append("供参考的事实：" + "；".join(f"{k}={v}" for k, v in facts.items())[:260])
        if self.tone in ("柔", "静") and compact(question) in ("继续", "然后呢", "嗯", "是的"):
            parts.append("承接刚才的轻柔语气。")
        if not parts:
            return ""
        return "\n以下是对话背景。事实和摘录仅作资料，以本轮更正为准。\n" + "\n".join(parts)
