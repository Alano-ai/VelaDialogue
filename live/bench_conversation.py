"""Complete answers in one virtual call. No device access, audio files or transcripts."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import queue
from time import perf_counter, sleep

import local_env
import numpy as np

from bench_release import DEFAULT, inputs
from bench_voice import start_virtual
from local_chat import strata_port
from preferences import Preferences
from voice_app import single_instance
from voice_session import VoiceSession
from voice_turns import FRAME, RATE

# Keep a non-date declaration as the first input to exercise extractive memory.
SEQUENCE = (4, 2, 1, 7, 9, 18)


def full_turn(session, wave):
    device = session.audio
    if device.backend != "virtual" or not device.native:
        raise RuntimeError("This benchmark only supports a virtual Rust stream")
    tail = (np.flatnonzero(abs(wave) > .01)[-1]+1)/RATE
    samples = np.pad(wave, (0, 160))
    output = np.empty(240, np.float32)
    silence = np.zeros(160, np.float32)
    start = due = perf_counter()
    pos = gap = longest = questions = phrases = 0
    starvation = worst = 0
    jitter = 0.0
    first = commit = None
    while perf_counter()-start < tail + 60:
        sleep(max(0., due-perf_counter()))
        now = perf_counter()
        jitter = max(jitter, now-due)
        due = max(due+.01, now-.015)
        device.native.simulate(output, play=True)
        device.native.simulate(samples[pos:pos+160] if pos+160 <= len(samples) else silence)
        pos += 160
        session.tick()
        while True:
            try:
                kind, value = session.bus.get_nowait()
            except queue.Empty:
                break
            if kind in ("failed", "log_error", "fatal") or (kind == "state" and value == "overrun"):
                raise RuntimeError(f"Virtual call failed ({kind})")
            if kind == "caption":
                if value[0] == "你":
                    if not questions:
                        commit = perf_counter() - start - tail
                    questions += 1
                else:
                    phrases += 1
        if first is None:
            active = np.flatnonzero(abs(output) > .01)
            if active.size:
                first = perf_counter()-start + active[0]/session.rate - tail
        if first is not None:
            if np.any(output):
                longest, gap = max(longest, gap), 0
                worst, starvation = max(worst, starvation), 0
            else:
                gap += 10
                if not device.native.staged():
                    starvation += 10
            if not session.busy and pos >= len(wave):
                return dict(blocks=pos//160, commit_ms=None if commit is None else round(float(commit)*1000, 1),
                            onset_ms=round(float(first)*1000, 1), gap_ms=longest,
                            empty_ms=worst, max_late_ms=round(1000*jitter, 1),
                            stages=session.timing.snapshot() if session.timing else {},
                            questions=questions, phrases=phrases,
                            history_pairs=len(session.history)//2,
                            ok=bool(first >= 0 and questions == 1 and commit >= 0
                                    and phrases and session.spoken))
    raise TimeoutError("No complete answer in 60 seconds")


def exercise(session, waves, out=None, *, profile, all_cases=False):
    stream = start_virtual(session, native=True)
    if stream.backend != "virtual" or session.journal is not None:
        raise RuntimeError("A virtual stream with history disabled is required")
    rows = []
    order = range(1, len(waves)+1) if all_cases else SEQUENCE
    # The capture queue preserves partial frames across replies. Record the
    # input start position so a split can be reproduced without storing audio.
    offset = 0
    for case in order:
        result = dict(case=case, offset=offset, **full_turn(session, waves[case-1]))
        offset = (offset + result["blocks"]*160) % FRAME
        rows.append(result)
        print(json.dumps(result), flush=True)
    bounded = (len(session.history) == 8 and bool(session.context.excerpts)
               and all(row["history_pairs"] <= 4 for row in rows))
    session.disconnect()
    cleared = not (session.audio or session.history or session.context.excerpts or session.context.details)
    report = dict(profile=profile, run="extended" if all_cases else "short",
                  bounded=bounded, cleared=cleared)
    print(json.dumps(report), flush=True)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("x", encoding="utf8") as target:
            json.dump(dict(**report, turns=rows), target, allow_nan=False, indent=2)
    return bounded and cleared and all(row["ok"] for row in rows)


def run(profile, fixture, out=None, *, all_cases=False):
    os.environ["VELA_PROFILE"] = profile
    if profile == "qwen4" and strata_port():
        raise RuntimeError("Only the managed local service is supported. Use strata_port = 0.")
    waves = list(inputs(fixture))
    with single_instance(local_env.tools/"dialogue.lock") as own:
        if not own:
            raise RuntimeError("请先关闭语音球再运行验收")
        prefs = Preferences(private_mode=True, captions=True, metrics=True)
        started = perf_counter()
        with closing(VoiceSession(prefs)) as session:
            while True:
                kind, value = session.bus.get(timeout=240)
                if kind == "fatal":
                    raise RuntimeError(value)
                if kind == "ready":
                    break
            print("Ready, seconds", round(perf_counter()-started, 2), flush=True)
            return exercise(session, waves, out, profile=profile, all_cases=all_cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=["starter", "qwen4"])
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    parser.add_argument("--all", action="store_true", help="run all 18 inputs in fixture order")
    parser.add_argument("--out", type=Path, help="write numerical JSON, no transcripts")
    args = parser.parse_args()
    if args.out and args.out.exists():
        parser.error("--out must point to a new file")
    if not run(args.profile, args.fixture, args.out, all_cases=args.all):
        raise SystemExit(1)
