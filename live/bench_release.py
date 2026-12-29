"""Fictional v1 acceptance set, wall-clock virtual duplex. No microphone or history."""
import argparse
from contextlib import closing
import csv
from decimal import Decimal
import hashlib
from math import gcd
import os
from pathlib import Path
from statistics import median, quantiles
import time

import local_env
import settings
import numpy as np
from scipy.signal import resample_poly

from bench_voice import fixture_audio, simulate
from local_chat import strata_port
from preferences import Preferences
from voice_app import single_instance
from voice_session import VoiceSession, voice_options

DEFAULT = local_env.tools / "bench" / "voice.npz"
REGULAR = 12
LINES = [
('今天星期三，明天星期几？',),
('我今天有点累。',),
('蓝色和黄色混合是什么颜色？',),
('我刚学会了游泳。',),
('单车和自行车是一样的吗？',),
('我明天早上八点半出门。',),
('什么动物喜欢吃竹子？',),
('能给我讲个笑话吗？',),
('这盆薄荷终于发芽了。',),
('请用一句话解释什么是彩虹。',),
('晚饭吃面还是吃米饭？',),
('你好。',),
('假如今天是星期五',640,'那后天是星期几？'),
('我想喝杯咖啡',580,'算了，还是喝茶吧。'),
('先等我一下',820,'你觉得明天会下雨吗？'),
('如果要种薄荷',650,'每天需要多少阳光？'),
('我本来想说',720,'是周日，不是周六。'),
('这是一道数学题',480,'八加九等于几？'),
]


def prepare(profile, path):
    """Load only the requested speech generator and save a complete input set."""
    if path.exists():
        raise FileExistsError("测试样本已存在，请用 --fixture 指定新文件。")
    model = settings.preset(profile)
    if profile == "starter":
        from providers import VitsVoice
        voice = VitsVoice(settings.resolve(model["vits"]), model["sid"])
    else:
        import torch
        from serena import Serena
        size = voice_options(selection=model)[1]
        voice = Serena(size, folder=settings.voice_dir(model), speaker="Ryan")
        torch.manual_seed(1647)
    data = []
    for words in LINES:
        waves = []
        for part in words:
            if type(part) is int:
                samples = np.zeros(16*part, np.float32)
            else:
                samples = resample_poly(fixture_audio(voice, part), 2, 3).astype("f")
                if len(words) > 1:
                    active = np.flatnonzero(abs(samples) > .005)
                    samples = samples[max(0,active[0]-160):active[-1]+160]
            waves.append(samples)
        combined = np.concatenate(waves)
        if combined.size > 16_000 * 18 or not np.any(abs(combined) > .01):
            raise ValueError("测试输入无效，请重新合成。")
        data.append(combined)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as output:
        np.savez(output, *data)


def inputs(path):
    with np.load(path, allow_pickle=False) as data:
        if len(data) != len(LINES):
            raise ValueError("回放样本数量不匹配")
        for i in range(len(LINES)):
            x = data[f"arr_{i}"]
            if (x.ndim != 1 or x.dtype != np.float32 or x.size > 16_000 * 18
                    or not np.isfinite(x).all() or not np.any(abs(x) > .01)):
                raise ValueError(f"第 {i+1} 句不是有效的 16 kHz 单声道语音")
            yield x


def endpoint_sweep(turns, waves):
    """Check every alignment of 10 ms capture blocks within a 32 ms VAD frame.

    Decode each block once and score it with and without a preceding question.
    A short acknowledgement can become a submission only in the former case.
    """
    from context import Context
    from voice_turns import FRAME, RATE, STOP_WORDS, compact
    waves = list(waves)
    contexts = (Context(Preferences(private_mode=True)), Context(Preferences(private_mode=True)))
    contexts[1].last_answer = "你觉得呢？"
    for offset in range(0, FRAME, gcd(FRAME, RATE // 100)):
        turns.reset()
        turns.policy.clear()
        turns.noise = .001
        for case, wave in enumerate(waves, 1):
            samples = np.pad(wave, (offset, RATE*2))
            last = np.flatnonzero(abs(samples) > .01)[-1]+1
            submissions = [[], []]
            for i in range(0, len(samples)-FRAME+1, FRAME):
                text = turns.feed(samples[i:i+FRAME], lambda: None)
                if text and compact(text) and compact(text) not in STOP_WORDS:
                    for ctx, accepted in zip(contexts, submissions):
                        if ctx.accepts(text):
                            accepted.append(i+FRAME)
            for after_question, accepted in enumerate(submissions):
                yield offset, case, bool(after_question), len(accepted), bool(accepted and accepted[0] < last)


def check_endpoints(path):
    from engine.speech import Ear
    from voice_turns import Silero, Turns
    ear = Ear(settings.library(), threads=2, folder=settings.asr_dir(settings.preset("starter")))
    turns = Turns(Silero(settings.vad_dir()), ear, patience="adaptive")
    rows = list(endpoint_sweep(turns, inputs(path)))
    bad = [row for row in rows if row[3] != 1 or row[4]]
    print("Synthetic fixture SHA-256", hashlib.sha256(path.read_bytes()).hexdigest())
    for offset, case, after_question, count, early in bad:
        print("offset", offset, "case", case, "after question", after_question,
              "submissions", count, "early", early)
    print("Endpoint checks passed", len(rows)-len(bad), "/", len(rows))
    if bad:
        raise SystemExit(1)


def row_for(tag, profile, run, case, data):
    # Store only aggregate timings and indices. No ASR, reply or diagnostic text.
    stages = data.get("stages", {})
    status = "error" if "onset" not in data else "early" if data["endpoint"] < 0 else "ok"
    row = dict(version=tag, profile=profile, run=run+1, case=case+1,
               kind="regular" if case < REGULAR else "pause", status=status)
    for field in ("request", "endpoint", "onset"):
        row[field+"_ms"] = round(data[field]*1000, 1) if field in data else None
    for field in ("asr", "first_token", "clause", "tts", "first_pcm"):
        row[field+"_ms"] = stages.get(field)
    row["drafts"] = stages.get("drafts")
    row["anticipated"] = int(bool(stages.get("anticipated"))) if "drafts" in stages else None
    row["computed"] = int(bool(stages.get("computed")))
    return row


def percentiles(times):
    if not times:
        return "-"
    values = [Decimal(str(t)) for t in times]
    high = quantiles(values, n=100, method="inclusive")[94] if len(values) > 1 else values[0]
    return f"{median(values):.1f} / {high:.1f}"


def save(rows, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as out:
        csv_file = csv.DictWriter(out, fieldnames=rows[0])
        csv_file.writeheader()
        csv_file.writerows(rows)


def run(args):
    if args.prepare:
        prepare(args.profile, args.fixture)
        print("Synthetic fixture SHA-256", hashlib.sha256(args.fixture.read_bytes()).hexdigest(), flush=True)
        return
    if args.endpoints:
        check_endpoints(args.fixture)
        return
    if args.profile == "qwen4" and strata_port():
        raise RuntimeError("验收只使用程序自行启动的本机模型，请将 strata_port 设为 0。")
    if not args.fixture.is_file():
        raise FileNotFoundError("缺少合成输入。请先用 starter --prepare 或 qwen4 --prepare 生成样本。")
    os.environ["VELA_PROFILE"] = args.profile
    options = Preferences(private_mode=True, metrics=True, anticipate=args.anticipate)
    start = time.perf_counter()
    with closing(VoiceSession(prefs=options)) as session:
        while True:
            kind, value = session.bus.get(timeout=240)
            if kind == "fatal":
                raise RuntimeError(value)
            if kind == "ready":
                break
        print("Ready, seconds", round(time.perf_counter()-start, 2), flush=True)
        print("Synthetic fixture SHA-256", hashlib.sha256(args.fixture.read_bytes()).hexdigest(), flush=True)
        session.calculations = not args.model_only
        rows = []
        for repeat in range(args.repeat):
            for case, samples in enumerate(inputs(args.fixture)):
                if repeat % 2:
                    samples = np.pad(samples, (7520, 0))
                try:
                    result = simulate(session, samples, native=args.native)
                except Exception as exc:
                    print("Error in case", case+1, type(exc).__name__, flush=True)
                    result = {}
                row = row_for("1.0.0", args.profile, repeat, case, result)
                print(row["run"], row["case"], row["status"], row["onset_ms"], flush=True)
                rows.append(row)
                time.sleep(.25)
        regular = [r["onset_ms"] for r in rows if r["kind"] == "regular" and r["status"] == "ok"]
        print("Valid regular", len(regular), "P50/P95 ms",
              percentiles(regular),
              "early", sum(r["status"] == "early" for r in rows),
              "errors", sum(r["status"] == "error" for r in rows))
        if args.out:
            save(rows, args.out)
        if any(r["status"] != "ok" for r in rows):
            raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=("starter", "qwen4"))
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--prepare", action="store_true", help="synthesize the fixture then exit")
    modes.add_argument("--endpoints", action="store_true", help="test 16 frame alignments and two prior contexts with VAD and ASR")
    parser.add_argument("--out", type=Path, help="write numerical CSV, no transcripts")
    parser.add_argument("--native", action="store_true", help="use Rust virtual audio instead of Python")
    parser.add_argument("--model-only", action="store_true", help="disable built-in arithmetic and weekday answers")
    parser.add_argument("--anticipate", action=argparse.BooleanOptionalAction,
                        default=Preferences().anticipate)
    parser.add_argument("--repeat", type=int, default=2, choices=range(1, 11))
    args = parser.parse_args()
    if args.out and (args.prepare or args.endpoints):
        parser.error("--out is only for wall-clock replays")
    if args.out and args.out.exists():
        parser.error("--out must point to a new file")
    with single_instance(local_env.tools / "dialogue.lock") as acquired:
        if not acquired:
            parser.error("请先关闭语音球再运行验收")
        run(args)
