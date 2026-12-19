"""Offline synthetic replay. No audio devices, user data or transcript files."""
import argparse
import json
import time
from math import gcd
import local_env
from voice_session import clock
from voice_turns import RATE, FRAME, STEP
from scipy.signal import resample_poly
import numpy as np

QUESTIONS = [
    "你今天想聊点什么？", "我本来想去公园，结果下雨了。", "如果只剩十分钟，你会先做什么？",
    "我说的是周五，不是周四。", "嗯，我还没想好呢。", "能不能先听我说完？",
    "我明天早上八点半要出门。", "我最近刚学会了骑自行车。", "我今天有点累，不想听建议。",
    "请用一句话解释彩虹是怎么来的。",
]


def replay(turns, wav):
    turns.reset()
    last = np.flatnonzero(abs(wav) > .01)[-1] / RATE
    samples = np.pad(wav, (0, 2*RATE))
    start = clock()
    onsets = []
    for pos in range(0, len(samples)-FRAME+1, FRAME):
        due = start + pos/RATE + STEP
        time.sleep(max(0, due-clock()))
        result = turns.feed(samples[pos:pos+FRAME], lambda: onsets.append(clock()))
        if result is not None:
            if not result or not onsets:
                raise RuntimeError("Empty speech detection")
            return result, clock()-start-last
    raise RuntimeError("No endpoint")


def simulate(session, wav, history=()):
    """Exercise the actual worker and playback gate, replacing only the sound devices."""
    import queue
    from types import SimpleNamespace
    from unittest.mock import patch
    from voice_session import Audio

    last = (np.flatnonzero(abs(wav) > .01)[-1] + 1) / RATE
    samples = np.pad(wav, (0, RATE * 3))
    session.history = list(history)
    with patch.object(Audio, "start"):
        session.start()
    a = session.audio
    a.mic = a.speaker = SimpleNamespace(active=True, close=lambda: None)
    session.turns.noise = .001
    block = np.zeros((session.rate // 100, 1), np.float32)
    timing = SimpleNamespace(currentTime=0., outputBufferDacTime=0.)
    pos, endpoint = 0, None
    start = clock()
    try:
        while clock() < start + last + 10:
            elapsed = clock() - start
            while pos + FRAME <= min(len(samples), elapsed * RATE):
                a.capture(samples[pos:pos+FRAME, None], FRAME, None, None)
                pos += FRAME
            session.tick()
            if session.busy and endpoint is None:
                endpoint = clock() - start - last
            while True:
                try:
                    kind, value = session.bus.get_nowait()
                except queue.Empty:
                    break
                if kind == "fatal" or (kind == "failed" and value[0] == session.epoch):
                    raise RuntimeError(str(value))
            a.play(block, len(block), timing, None)
            active = np.flatnonzero(abs(block[:, 0]) > .01)
            if active.size:
                assert session.busy and endpoint is not None
                onset = clock() - start - last + active[0] / session.rate
                return dict(question=session.question, endpoint=endpoint, onset=float(onset),
                            request=session.sent - start - last, epoch=session.epoch)
            time.sleep(.01)
        raise TimeoutError("没有收到可播放的回复")
    finally:
        session.disconnect()

def main(rounds):
    from unittest.mock import patch
    from voice_session import VoiceSession
    from local_env import tools
    if (tools / "dialogue.lock").exists():
        raise RuntimeError("先退出语音球，避免重复加载模型")
    with patch("voice_session.TurnLog"):
        session = VoiceSession()
    try:
        while True:
            kind, value = session.bus.get(timeout=160)
            if kind == "fatal":
                raise RuntimeError(value)
            if kind == "ready":
                break
        div = gcd(RATE, session.rate)
        inputs = [resample_poly(session.voice.render(q), RATE//div, session.rate//div).astype(np.float32)
                  for q in QUESTIONS[:rounds]]
        results = []
        for i in range(rounds):
            row = simulate(session, inputs[i % len(inputs)])
            print(i + 1, row, flush=True)
            if row["endpoint"] >= 0:
                results.append([row[k] for k in ("request", "endpoint", "onset")])
        print("ms from tail: request | turn committed | audible playback (overlap, not additive)")
        print(json.dumps({"rounds": rounds, "valid": len(results), "early": rounds-len(results),
                          "p50_p95": np.round(np.percentile(results, [50, 95], axis=0)*1000, 1).tolist()
                          if results else None}))
    finally:
        session.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=20)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    main(args.rounds)
