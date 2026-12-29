"""Measure Serena synthesis against a four-clip playback clock. No devices or audio files."""
import argparse
from collections import deque
import json
from pathlib import Path
from time import perf_counter, sleep

import local_env
from delivery import STYLES
from serena import Serena, grouped_clauses
from voice_app import single_instance

# Boundaries stand in for model output. The first segment is intentionally short.
CASES = (
    ("趣", "好呀。|小鱼准备出门，|却一直找不到伞。|后来呢？|它想了想，|自己都住在水里，|还怕什么雨啊？|于是它一路游到了学校。"),
    ("清", "你看，|先叠一层，|再对折一次。|对准两边，|向下轻轻一压，|最后把两只翅膀展开。|这只纸飞机就折好了。"),
    ("常", "可以。|好的。|有啊。|真的吗？|那当然了。|怎么啦？|这里。|我在。|慢慢说。|不着急。"),
    ("柔", "我知道。|你准备了那么久，|本来以为这一次，|可以和大家一起，|去看山上的那场初雪了。"),
)


def measure(voice, style, parts, *, clock=perf_counter, wait=sleep):
    """Account for backpressure without retaining any PCM or generated text."""
    deadlines = deque()
    gaps = []
    through = blocked = duration = 0.
    first = None
    boundary = False
    started = clock()

    def enqueue(pcm, done):
        nonlocal first, boundary, through, blocked, duration
        now = clock() - started
        while deadlines and deadlines[0] <= now:
            deadlines.popleft()
        if len(deadlines) == 4:
            until = deadlines.popleft()
            wait(until-now)
            blocked += until-now
        now = clock() - started
        if first is None:
            first = now
        elif now - through > .005:
            gaps.append(dict(boundary=boundary, gap_ms=round(1000*(now-through), 1)))
        length = len(pcm) / voice.rate
        duration += length
        through = max(now, through) + length
        deadlines.append(through)
        boundary = bool(done)

    for i, part in enumerate(grouped_clauses(parts)):
        voice.stream(part, enqueue, instruct=STYLES[style] or None, opening=i == 0)
    if not duration or first is None or not boundary:
        raise RuntimeError("合成未完整结束")
    return dict(first_ms=round(first*1000, 1), rtf=round((clock()-started-blocked)/duration, 3),
                internal=sum(not g["boundary"] for g in gaps), gaps=gaps)


def run(speed, seed, out):
    import settings
    profile = dict(settings.preset("qwen4"), size="1.7B")
    voice = Serena("1.7B", folder=settings.voice_dir(profile))
    import torch
    voice.render("你好呀，今天过得怎么样？")
    voice.speed = speed / 100
    rows = []
    for i, (style, body) in enumerate(CASES):
        torch.manual_seed(seed+i)
        row = dict(case=i+1, speed=speed, seed=seed+i, **measure(voice, style, body.split("|")))
        rows.append(row)
        print(json.dumps(row, allow_nan=False), flush=True)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf8") as target:
            json.dump(rows, target, allow_nan=False, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--speed", type=int, choices=range(85, 121), default=100, metavar="85..120")
    parser.add_argument("--seed", type=int, default=491)
    parser.add_argument("--out", type=Path, help="new numerical JSON file")
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("--out must point to a new file")
    with single_instance(local_env.tools/"dialogue.lock") as own:
        if not own:
            parser.error("请先关闭语音球再运行验收")
        run(args.speed, args.seed, args.out)
