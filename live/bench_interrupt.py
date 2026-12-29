"""Synthetic duplex regression through the Rust virtual stream. No device I/O."""
import argparse
from contextlib import closing
import csv
import hashlib
from pathlib import Path
import queue
import time

import local_env
import numpy as np
from scipy.signal import resample_poly

import settings
from bench_echo import room_echo, background
from bench_voice import fixture_audio, start_virtual
from context import Context
from preferences import Preferences
from providers import VitsVoice
from voice_session import VoiceSession, Playback
from voice_turns import RATE, Silero, Turns

COMMANDS = {"stop": "等一下。", "halt": "停一下。", "ack": "嗯嗯。", "agree": "对。",
            "change": "不对，改成周五。"}
ROOMS = ("headset", "direct", "room", "speaker", "drift", "desk", "hall", "far")
REPLIES = ("院子里的花又开了，等天气暖和一些，就能看见蝴蝶飞来飞去。",
           "沿着这条路一直走，到第二个路口左转，就会看到蓝色的车站。",
           "下雨以后，阳光照在空中的小水滴上，就有机会看见彩虹。")
ALT_REPLIES = ("一到秋天，果园里就飘着香甜的味道，路边还有金黄色的落叶。",
               "我们得在九点之前出发，路上留点时间，看看有没有合适的地方吃饭。",
               "你可以先试一试用铅笔画个大概，再慢慢把云朵的轮廓补上。")
DEFAULT = local_env.tools / "bench" / "interrupt.npz"


def validate_audio(arrays):
    expected = set(COMMANDS) | {f"reply{i}" for i in range(len(REPLIES))}
    if set(arrays) != expected:
        raise ValueError("打断样本缺失或含未知片段")
    for key, data in arrays.items():
        length_ok = len(data) <= RATE*4 if key in COMMANDS else len(data) == 144000
        if (data.ndim != 1 or data.dtype != np.float32 or not length_ok
                or not np.isfinite(data).all() or not np.any(abs(data) > .008)):
            raise ValueError(f"测试样本无效或超长：{key}")


def synthesize(path, voices):
    """Generate both sides from public model assets and fictional lines only."""
    arrays = {}

    def incoming(voice, commands):
        for key, text in commands.items():
            wav = resample_poly(fixture_audio(voice, text, seconds=4), 2, 3).astype("f")
            active = np.flatnonzero(abs(wav) > .008)
            if not active.size:
                raise ValueError("合成的测试语句为空")
            arrays[key] = wav[max(0, active[0]-160):active[-1]+1600]

    def outgoing(voice, lines):
        for i, text in enumerate(lines):
            wav = fixture_audio(voice, text)
            arrays[f"reply{i}"] = np.tile(wav, 1 + 144000 // len(wav))[:144000]

    if voices == "melo":
        model = settings.preset("starter")
        voice = VitsVoice(settings.resolve(model["vits"]), model["sid"])
        incoming(voice, COMMANDS)
        outgoing(voice, REPLIES)
    else:
        import torch
        from serena import Serena
        voice = Serena(folder=settings.voice_dir(settings.preset("qwen4")))
        torch.manual_seed(8180)
        for line in ("你好，今天过得怎么样？", "这是一段虚构的测试。", "接下来，先把炉火调小。"):
            fixture_audio(voice, line)
        outgoing(voice, ALT_REPLIES)
        voice.engine.speaker = "Ryan"
        incoming(voice, dict(COMMANDS, change="不对，是周六，不是周五。"))
    validate_audio(arrays)
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as output:
        np.savez(output, **arrays)


def session(turns):
    s = VoiceSession.__new__(VoiceSession)
    s.prefs = Preferences(private_mode=True, anticipate=False)
    s.context = Context(s.prefs)
    s.bus = queue.SimpleQueue()
    s.requests = queue.SimpleQueue()
    s.player = Playback()
    s.turns = turns
    s.turns.policy.clear()
    s.turns.noise = .001
    s.epoch, s.rate = 0, 24000
    s.interruptions = True
    s.history = []
    start_virtual(s, native=True)
    s.busy = True
    s.question = "原问题"
    s.spoken = ""
    s.sent = time.perf_counter()
    return s


def replay(turns, track, room, source, seed, noise=""):
    rng = np.random.default_rng(seed)
    if room == "headset":
        echo, delay = rng.normal(0, .00035, 6 * RATE).astype("f"), 0
    else:
        echo, delay = room_echo(track, room, rng)
    near = background(noise, len(echo), rng) if noise else np.zeros_like(echo)
    start = int(RATE * (.85 + .19 * (seed % 3)))
    if source is not None:
        if len(source) > RATE * 4:
            raise ValueError("模拟插话过长，超出 4 秒验收窗口。请检查合成音频。")
        near[start:start+len(source)] += source
        start += np.flatnonzero(abs(source) > .008)[0]

    s = session(turns)
    with closing(s.player):
        if not s.player.append(0, "原回答", track):
            raise RuntimeError("虚拟扬声器无法接收测试数据")
        s.player.finish(0)
        output = np.empty(240, np.float32)
        first = None
        heard = []
        original = s.heard
        on_start = s.onset

        def capture(text):
            heard.append(text)
            original(text)

        def pause():
            nonlocal first
            if first is None:
                first = pos + 160
                cut = first + delay
                # Approximate the remaining room decay after the first pause.
                echo[cut:] *= np.exp(-np.arange(max(0, len(echo)-cut)) / 260)
            on_start()

        s.heard, s.onset = capture, pause
        resumed = False
        for pos in range(0, 6 * RATE, 160):
            s.player.simulate(output, play=True)
            if first is not None and heard and np.max(abs(output)) > .008:
                resumed = True
            s.player.simulate(echo[pos:pos+160] + near[pos:pos+160])
            s.tick()
            if s.epoch or resumed:
                break
        latency = round(float((first-start)/16), 1) if first and source is not None else None
        return dict(paused=int(bool(first)), pause_ms=latency, cancelled=int(bool(s.epoch)),
                    redirected=int(s.question != "原问题"), resumed=int(resumed)), heard


def passed(cmd, row):
    if cmd == "echo":
        return not row["paused"] and not row["cancelled"]
    if row["pause_ms"] is not None and row["pause_ms"] < 0:
        return False
    if cmd in ("ack", "agree"):
        return not row["cancelled"] and (not row["paused"] or row["resumed"])
    return bool(row["paused"] and row["cancelled"] and row["redirected"] == (cmd == "change"))


def main(path, count, output, noise, verbose, voices):
    from engine.speech import Ear
    if not path.exists():
        synthesize(path, voices)
    print("Synthetic fixture SHA-256", hashlib.sha256(path.read_bytes()).hexdigest(), flush=True)
    with np.load(path, allow_pickle=False) as fixture:
        audio = dict(fixture)
    validate_audio(audio)
    model = settings.preset("starter")
    turns = Turns(Silero(settings.vad_dir()), Ear(settings.library(), threads=2,
                  folder=settings.asr_dir(model)), patience="adaptive")
    rows = []
    for room in ROOMS:
        for i in range(count):
            track = audio[f"reply{i % len(REPLIES)}"]
            for cmd in ("echo", *COMMANDS):
                source = audio.get(cmd)
                if cmd == "change":
                    source = source * .55
                row, heard = replay(turns, track, room, source, i, noise)
                score = int(passed(cmd, row))
                rows.append(dict(room=room, case=cmd, seed=i, noise=noise, **row, passed=score))
                if verbose and not score:
                    print(room, i, cmd, row, heard, flush=True)
        group = [r for r in rows if r["room"] == room]
        print(room, sum(r["passed"] for r in group), "/", len(group), flush=True)
    if output:
        output.parent.mkdir(exist_ok=True, parents=True)
        with output.open("x", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)
    for cmd in ("echo", *COMMANDS):
        group = [r for r in rows if r["case"] == cmd]
        times = [r["pause_ms"] for r in group if r["pause_ms"] is not None and r["pause_ms"] >= 0]
        print(cmd, "passed", sum(r["passed"] for r in group), "/", len(group),
              "valid pauses", len(times), "median/P95 ms",
              np.round(np.percentile(times, [50, 95]), 1) if times else "-")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=3, choices=range(1, 31))
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--voices", choices=("melo", "ryan"), default="melo")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--noise", default="", choices=["", "fan", "keys", "rustle", "chime"])
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    from voice_app import single_instance
    path = args.fixture or (DEFAULT if args.voices == "melo" else DEFAULT.with_name("interrupt-ryan.npz"))
    if args.out and args.out.exists():
        parser.error("--out must point to a new file")
    with single_instance(local_env.tools / "dialogue.lock") as own:
        if not own:
            parser.error("请先关闭语音球再运行验收")
        main(path, args.count, args.out, args.noise, args.verbose, args.voices)
