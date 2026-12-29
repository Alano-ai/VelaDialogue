"""Offline synthetic replay. No audio devices, user data or transcript files."""
import argparse
import json
import time
from math import gcd
import local_env
from voice_session import clock
from speech_text import SynthesisLimit
from voice_turns import RATE, FRAME, STEP
from scipy.signal import resample_poly
import numpy as np

QUESTIONS = [
    "你今天想聊点什么？", "我本来想去公园，结果下雨了。", "如果只剩十分钟，你会先做什么？",
    "我说的是周五，不是周四。", "嗯，我还没想好呢。", "能不能先听我说完？",
    "我明天早上八点半要出门。", "我最近刚学会了骑自行车。", "我今天有点累，不想听建议。",
    "请用一句话解释彩虹是怎么来的。",
]


def fixture_audio(voice, text, *, seconds=None):
    """Only for offline, unpublished stimuli. Never retry audible playback."""
    for attempt in range(1, 4):
        try:
            pcm = voice.render(text)
            if seconds and len(pcm) > seconds * voice.rate:
                raise SynthesisLimit("测试片段超过回放窗口")
            if pcm.ndim != 1 or not np.isfinite(pcm).all() or not np.any(abs(pcm) > .01):
                raise ValueError("合成的测试语音无效")
            return pcm
        except SynthesisLimit:
            print(f"Discarded overlong synthetic sample (attempt {attempt}/3)", flush=True)
            if attempt == 3:
                raise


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


def start_virtual(session, native):
    """Substitute the open step before starting. The DLL's virtual flag forbids devices."""
    from types import SimpleNamespace
    from unittest.mock import patch
    from voice_session import Audio

    def start(audio):
        if native:
            from native_audio import NativeStream
            audio.native = NativeStream(session.prefs, simulate=True)
            audio.player = audio.mic = audio.speaker = audio.native
        else:
            audio.mic = audio.speaker = SimpleNamespace(active=True, close=lambda: None)
        audio.backend = "virtual"

    with patch.object(Audio, "start", start):
        session.start()
    return session.audio


def simulate(session, wav, history=(), *, native=False):
    """Exercise the actual worker and playback gate, replacing only the sound devices."""
    import queue
    from types import SimpleNamespace

    last = (np.flatnonzero(abs(wav) > .01)[-1] + 1) / RATE
    samples = np.pad(wav, (0, RATE * 3))
    session.history = list(history)
    a = start_virtual(session, native)
    session.turns.noise = .001
    block = np.zeros((session.rate // 100, 1), np.float32)
    timing = SimpleNamespace(currentTime=0., outputBufferDacTime=0.)
    pos, endpoint = 0, None
    start = clock()
    try:
        while clock() < start + last + 20:
            elapsed = clock() - start
            while pos + FRAME <= min(len(samples), elapsed * RATE):
                if native:
                    a.native.simulate(samples[pos:pos+FRAME])
                else:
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
            if native:
                a.native.simulate(block[:, 0], play=True)
            else:
                a.play(block, len(block), timing, None)
            active = np.flatnonzero(abs(block[:, 0]) > .01)
            if active.size:
                assert session.busy and endpoint is not None
                onset = clock() - start - last + active[0] / session.rate
                return dict(question=session.question, endpoint=endpoint, onset=float(onset),
                            request=session.sent - start - last, epoch=session.epoch,
                            stages=session.timing.snapshot() if session.timing else {})
            time.sleep(.01)
        raise TimeoutError("没有收到可播放的回复")
    finally:
        session.disconnect()


def main(rounds, native=False):
    from contextlib import closing
    from voice_app import single_instance
    from voice_session import VoiceSession
    from preferences import Preferences
    with single_instance(local_env.tools / "dialogue.lock") as own:
        if not own:
            raise RuntimeError("先退出语音球，避免重复加载模型")
        with closing(VoiceSession(prefs=Preferences(private_mode=True))) as session:
            run(session, rounds, native)


def run(session, rounds, native):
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
        row = simulate(session, inputs[i % len(inputs)], native=native)
        print(i + 1, row, flush=True)
        if row["endpoint"] >= 0:
            results.append([row[k] for k in ("request", "endpoint", "onset")])
    print("ms from tail: request | turn committed | audible playback (overlap, not additive)")
    print(json.dumps({"rounds": rounds, "valid": len(results), "early": rounds-len(results),
                      "p50_p95": np.round(np.percentile(results, [50, 95], axis=0)*1000, 1).tolist()
                      if results else None}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--native", action="store_true", help="exercise Rust virtual audio queues")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("rounds must be positive")
    main(args.rounds, args.native)
