"""Exact answers to bounded spoken arithmetic and relative weekday questions."""
from fractions import Fraction
import re
import unicodedata

from speech_text import DIGITS, integer, number

_OPERAND = r"(?:0|[1-9][0-9]{0,3}|[零〇一二两三四五六七八九十百千]{1,9})"
_OPERATORS = {
    "+": "加", "加": "加", "加上": "加",
    "-": "减", "−": "减", "减": "减", "减去": "减",
    "*": "乘以", "×": "乘以", "乘": "乘以", "乘上": "乘以", "乘以": "乘以",
    "÷": "除以", "/": "除以", "除以": "除以",
}
_OP = "|".join(re.escape(op) for op in _OPERATORS)
_QUESTION = re.compile(
    r"(?:请问|请你|请|能不能|能否)?(?:帮我|给我)?"
    r"(?P<task>(?:计算|算一算|算算|算一下|口算)|"
    r"(?:这|那|来|再来|测试|考你|问你|出|做)(?:是|试)?(?:一)?道(?:简单的)?(?:数学|算术|口算)题)?"
    rf"[,:]?(?P<left>{_OPERAND})(?P<op>{_OP})(?P<right>{_OPERAND})"
    r"(?P<question>(?:等于|得|是|结果是)?(?:几|多少|什么)|等于|=)?(?:呢|呀|啊)?"
)


def operand(text):
    if text.isascii():
        return int(text)
    text = text.replace("〇", "零").replace("两", "二")
    # Reject ambiguous shorthand ("一百二"), omitted digits and repeated units.
    value = 0
    digit = None
    for char in text:
        if char in DIGITS:
            digit = DIGITS.index(char)
        else:
            value += (1 if digit is None else digit) * {"十": 10, "百": 100, "千": 1000}[char]
            digit = None
    value += digit or 0
    if value <= 9999 and integer(str(value)) == text:
        return value


def quotient(a, b):
    rational = Fraction(a, b)
    n, d = rational.numerator, rational.denominator
    for places in range(5):
        scaled, remainder = divmod(n * 10**places, d)
        if not remainder:
            digits = str(scaled).zfill(places+1)
            return number(digits[:-places]+"."+digits[-places:] if places else digits)
    return f"{integer(str(d))}分之{integer(str(n))}"


_RELATIVE = {"大前天": -3, "前天": -2, "昨天": -1, "今天": 0, "明天": 1, "后天": 2, "大后天": 3}
_DAYS = "一二三四五六日"
_WHEN = "|".join(_RELATIVE)
_WEEK = re.compile(
    rf"(?:请问)?(?:(?:假如|假设|如果|要是)(?:说)?)?({_WHEN})(?:是)?"
    rf"(?:周|星期|礼拜)([一二三四五六日天1-7])[,。]?(?:那么|那|请问)?"
    rf"({_WHEN}|{_OPERAND}天[前后])(?:是)?(?:周|星期|礼拜)几(?:啊|呀|呢)?"
)


def weekday(match):
    # No wall clock. The question must supply both the anchor and its weekday.
    source, day, target = match.groups()
    if target in _RELATIVE:
        offset = _RELATIVE[target] - _RELATIVE[source]
    elif source == "今天":
        count = operand(target[:-2])
        if count is None:
            return None
        offset = count if target.endswith("后") else -count
    else:
        return None
    index = int(day)-1 if day.isascii() else _DAYS.index(day.replace("天", "日"))
    return f"{target}是星期{_DAYS[(index + offset) % 7]}。"


def calculate(text):
    """Return a speakable answer, or leave the entire turn to the chosen model."""
    if len(text) > 64:
        return None
    text = unicodedata.normalize("NFKC", text).strip(" 。!?,")
    # Do not silently join separately dictated Arabic numbers.
    if re.search(r"[0-9]\s+[0-9]", text):
        return None
    text = re.sub(r"\s+", "", text)
    relative = _WEEK.fullmatch(text)
    if relative:
        return weekday(relative)
    m = _QUESTION.fullmatch(text)
    if not m or not (m["question"] or m["task"]):
        return None
    a, b = operand(m["left"]), operand(m["right"])
    if a is None or b is None:
        return None
    op = _OPERATORS[m["op"]]
    if op == "除以":
        if b == 0:
            return "零不能作为除数。"
        result = quotient(a, b)
    else:
        result = number(str({"加": a+b, "减": a-b, "乘以": a*b}[op]))
    return f"{integer(str(a))}{op}{integer(str(b))}等于{result}。"
