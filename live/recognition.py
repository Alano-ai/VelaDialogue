"""Single-owner ASR worker with a replaceable pending utterance."""
from concurrent.futures import Future
import threading
import time

import numpy as np


def recognize(ear, signal, rate, during_reply=False):
    """Recheck ambiguous, very short interruptions at a different ASR boundary.

    A second view may confirm an explicit stop or backchannel. It can never
    introduce a new question, write a note, or reinterpret an ordinary turn.
    """
    text = ear.transcribe(signal, rate)
    if not during_reply or not text or len(signal) > 1.65*rate:
        return text
    from voice_turns import STOP_WORDS, compact, interjection
    word = compact(text)
    if word in STOP_WORDS or interjection(word):
        return text
    stop_like = len(word) <= 4 and word.endswith(("下", "停", "等", "说了"))
    short = len(word) == 1 and word not in "谁啥哪几不否错好行慢快重换"
    if not (stop_like or short):
        return text
    active = np.flatnonzero(abs(signal) > max(.0015, .06*float(np.max(abs(signal)))))
    if not active.size or short and not stop_like and active[-1]-active[0] > .32*rate:
        return text
    # Preserve the weaker initial consonant before the first loud vowel.
    before, lead, after = (.08, .12, .25) if stop_like else (.04, .15, .2)
    view = signal[max(0,active[0]-int(before*rate)):active[-1]+int(.06*rate)]
    alternate = ear.transcribe(np.pad(view, (int(lead*rate), int(after*rate))), rate)
    if (stop_like and compact(alternate) in STOP_WORDS) or (short and interjection(alternate)):
        return alternate
    return text


class Recognition:
    def __init__(self, ear):
        self.ear = ear
        self.changed = threading.Condition()
        self.next_job = None
        self.stopped = False
        self.thread = threading.Thread(target=self._run, name="speech-recognition", daemon=True)
        self.thread.start()

    def submit(self, signal, rate, *, during_reply=False):
        future = Future()
        with self.changed:
            if self.stopped:
                raise RuntimeError("识别线程已停止")
            if self.next_job is not None:
                self.next_job[0].cancel()
            self.next_job = (future, signal, rate, during_reply)
            self.changed.notify()
        return future

    def _run(self):
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.stopped or self.next_job is not None)
                if self.stopped:
                    return
                job, self.next_job = self.next_job, None
            self._recognize(*job)
            # Do not retain the last utterance while idle.
            del job

    def _recognize(self, future, signal, rate, during_reply):
        if not future.set_running_or_notify_cancel():
            return
        start = time.perf_counter()
        try:
            text = recognize(self.ear, signal, rate, during_reply)
            future.set_result((text, 1000 * (time.perf_counter() - start)))
        except Exception as exc:
            future.set_exception(exc)

    def close(self):
        with self.changed:
            self.stopped = True
            if self.next_job is not None:
                self.next_job[0].cancel()
                self.next_job = None
            self.changed.notify()
        self.thread.join(timeout=2)
