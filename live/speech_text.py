"""Mandarin read-aloud normalization. Captions and history keep original spelling."""
from datetime import date
import re
import unicodedata

DIGITS = "零一二三四五六七八九"
UNIT = ("", "十", "百", "千")


def digits(text):
    return "".join(DIGITS[int(c)] for c in text)


def group(n):
    buf = ""
    for pos in range(3, -1, -1):
        d = n // (10**pos) % 10
        if d:
            buf += DIGITS[d] + UNIT[pos]
        elif buf and not buf.endswith("零"):
            buf += "零"
    return buf.rstrip("零")


def integer(s):
    if (s.startswith("0") and len(s) > 1) or len(s) > 10:
        return digits(s)
    n = int(s)
    if n == 0:
        return "零"
    answer = ""
    gap = False
    for unit, divisor in (("亿", 10**8), ("万", 10**4), ("", 1)):
        value, n = divmod(n, divisor)
        if value:
            if answer and (gap or value < 1000):
                answer += "零"
            answer += group(value) + unit
            gap = False
        elif answer:
            gap = True
    return answer[1:] if answer.startswith("一十") else answer


def number(text):
    text = text.replace(",", "")
    sign = ""
    if text.startswith(("-", "+")):
        sign, text = ("负" if text[0] == "-" else "正"), text[1:]
    whole, dot, fraction = text.partition(".")
    return sign + integer(whole) + ("点" + digits(fraction) if dot else "")


def _date(m):
    try:
        value = date(int(m[1]), int(m[3]), int(m[4]))
    except ValueError:
        return m[0]
    return f"{digits(m[1])}年{integer(str(value.month))}月{integer(str(value.day))}日"


def _time(m):
    h, minutes, sec = int(m[1]), int(m[2]), m[3]
    if h >= 24 or minutes >= 60 or sec and int(sec) >= 60:
        return m[0]
    result = integer(str(h)) + "点"
    if not minutes and not sec:
        return result + "整"
    result += integer(m[2]) + "分" if minutes else "零分"
    if sec:
        result += integer(str(int(sec))) + "秒"
    return result


_UNITS = {"GB": "吉字节", "MB": "兆字节", "kg": "千克", "km": "千米", "km/h": "千米每小时", "cm": "厘米", "mm": "毫米",
          "°C": "摄氏度", "MHz": "兆赫", "Hz": "赫兹", "ms": "毫秒", "m²": "平方米"}
_UNIT_PATTERN = "|".join(map(re.escape, sorted(_UNITS, key=len, reverse=True)))
_NUMBER = r"(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"


def pronounce(text):
    text = unicodedata.normalize("NFC", text)
    text = re.sub(r"[０-９％：]", lambda m: unicodedata.normalize("NFKC", m[0]), text)
    text = re.sub(r"(?<!\d)([12][0-9]{3})([-/])([0-9]{1,2})\2([0-9]{1,2})(?!\d)", _date, text)
    text = re.sub(r"(?<!\d)([0-9]{4})\s*(?=年)", lambda m: digits(m[1]), text)
    text = re.sub(r"(?<!\d)([0-9]{1,2}):([0-9]{2})(?::([0-9]{2}))?(?!\d)", _time, text)
    text = re.sub(r"(?<![A-Za-z\d])([vV]?[0-9]+(?:\.[0-9]+){2,})(?!\d)",
                  lambda m: ("V " if m[1][0] in "vV" else "") +
                  "点".join(digits(p) for p in m[1].lstrip("vV").split(".")), text)
    text = re.sub(rf"(?<=\d)\s*({_UNIT_PATTERN})(?![A-Za-z])", lambda m: _UNITS[m[1]], text)
    text = re.sub(rf"(?<![\d.])([+-]?{_NUMBER})\s*%", lambda m: "百分之" + number(m[1]), text)
    text = re.sub(r"(?<=\d)-(?=\d)", "到", text)
    text = re.sub(r"(?<=\d)\+(?=\d)", "加", text)
    text = re.sub(rf"(?<![A-Za-z0-9])([+-]?{_NUMBER})", lambda m: number(m[1]), text)
    # Spell short initialisms, keep English words, brand names and ASR text intact.
    text = re.sub(r"(?<![A-Za-z])(AI|API|GPU|CPU|USB|HTTP|HTTPS|SQL|PDF|TTS|ASR|VR|UI|SDK|ID|URL)(?![A-Za-z])",
                  lambda m: " ".join(m[1]), text)
    text = re.sub(r"(?<=[零一二三四五六七八九十百千万亿])=(?=[零一二三四五六七八九十])", "等于", text)
    return text.strip()


def _parts(text, budget):
    """Split before expansion overflows the decoder, preserving original boundaries."""
    if not re.search(r"\w", text):
        return
    spoken = pronounce(text)
    if len(spoken) <= budget:
        yield spoken, text
        return
    # Prefer a source punctuation boundary. Numbers and English stay together.
    tokens = re.findall(
        rf"[+-]?[0-9０-９]+(?:[./:+,：-][0-9０-９]+)*(?:\s*(?:年|%|％|{_UNIT_PATTERN}))?"
        r"|[A-Za-z]+(?:[./:-]?[A-Za-z0-9]+)*|.", text, re.S)
    current = ""
    for token in tokens:
        if len(pronounce(token)) > budget:
            if current:
                yield pronounce(current), current
                current = ""
            read = pronounce(token)
            for index in range(0,len(read),budget):
                yield read[index:index+budget], token if index+budget >= len(read) else ""
            continue
        if current and len(pronounce(current+token)) > budget:
            yield pronounce(current), current
            current = ""
        current += token
        if token in "，。？！；：、,!?" and len(current) >= 12:
            yield pronounce(current), current
            current = ""
    if current:
        yield pronounce(current), current


def units(text, budget=30):
    """Keep orphan punctuation in the transcript without synthesizing it alone."""
    if budget < 1:
        raise ValueError("合成分段上限必须为正数")
    pending = None
    leading = ""
    for spoken, original in _parts(text, budget):
        if not re.search(r"\w", spoken):
            if pending:
                pending = pending[0], pending[1] + original
            else:
                leading += original
            continue
        if pending:
            yield pending
        pending = spoken, leading + original
        leading = ""
    if pending:
        yield pending


class SynthesisLimit(RuntimeError):
    """A sampled utterance ran past its bounded codec budget."""


def codec_budget(text):
    """Ceiling in 80 ms frames, allowing time for short, expressive Mandarin."""
    syllables = len(re.findall(r"\w", text))
    # Never relax the talker KV bound. A very short sentence should not
    # run on for the full 12.8 seconds even if the model fails to emit EOS.
    return min(160, 16 + 7 * syllables)
