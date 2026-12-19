"""Isolated Serena A/B. Run each size in a fresh process, no audio devices."""
import argparse
import ctypes as ct
import json
import threading
import time
from pathlib import Path

from local_env import base
from serena import Serena
import numpy as np
import soundfile as sf
import torch

DEST = base.parent/"private"/"serena-ab"
CASES = [
    ("日常", "你回来啦，今天过得怎么样？", "清澈年轻的女声，像朋友见面一样轻松自然地说。"),
    ("惊喜", "你回来啦，今天过得怎么样？", "突然见到想念的人，惊喜地笑着说，前半句轻快上扬。"),
    ("困倦", "你回来啦，今天过得怎么样？", "刚睡醒，带着困意轻声慢慢说，声音放松。"),
    ("安慰", "没事，你慢慢说，我在听呢。", "用温柔安抚的语气，放慢一点，句间自然停顿。"),
    ("俏皮", "好啊，那你猜猜我带了什么？", "带着笑意，俏皮地卖个关子，像和朋友开玩笑。"),
    ("迟疑", "嗯，我想想，还是明天去吧。", "有些犹豫，先想一想，再轻声说出决定。"),
]


class Monitor:
    def __init__(self):
        self.samples = []
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.collect, daemon=True)

    def collect(self):
        try:
            nv = ct.CDLL("nvml.dll")
            dev = ct.c_void_p()
            if nv.nvmlInit_v2() or nv.nvmlDeviceGetHandleByIndex_v2(0, ct.byref(dev)):
                return
            power, util = ct.c_uint(), (ct.c_uint*2)()
            while not self.stop.is_set():
                if not (nv.nvmlDeviceGetPowerUsage(dev, ct.byref(power)) or
                        nv.nvmlDeviceGetUtilizationRates(dev, ct.byref(util))):
                    self.samples.append([power.value/1000., util[0]])
                self.stop.wait(.1)
            nv.nvmlShutdown()
        except (OSError, AttributeError):
            return


def run(size, repeats):
    DEST.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    voice = Serena(size)
    voice.render("你好，今天过得怎么样？")
    torch.cuda.synchronize()
    warm = time.perf_counter()-start
    print(size, "load+warm", round(warm, 2))
    from transformers.utils import logging
    logging.set_verbosity_error()
    for mode in (["06"] if size=="0.6B" else ["17","17-style"]):
        rows = []
        monitor = Monitor()
        torch.cuda.reset_peak_memory_stats()
        monitor.thread.start()
        for n in range(repeats):
            for i,(title,text,style) in enumerate(CASES):
                seed = 410+n*71+i
                torch.manual_seed(seed)
                pieces = []
                torch.cuda.synchronize()
                cpu = time.process_time()
                start = time.perf_counter()
                voice.engine.say(text,lambda x:pieces.append((time.perf_counter(),x)),
                                 cancelled=lambda:False,tail=lambda x:pieces.append((time.perf_counter(),x)),
                                 instruct=style if mode=="17-style" else None)
                torch.cuda.synchronize()
                total = time.perf_counter()-start
                cpu = time.process_time()-cpu
                audio = np.concatenate([x for _,x in pieces])
                first = pieces[0][0]-start
                name = f"{mode}-{i}-{n}.wav"
                sf.write(DEST/name,audio,voice.rate)
                rows.append(dict(file=name,case=title,text=text,style=style if mode=="17-style" else "",
                                 seed=seed,first=first,total=total,cpu=cpu,seconds=len(audio)/voice.rate,
                                 rtf=total*voice.rate/len(audio),peak=float(abs(audio).max())))
        monitor.stop.set()
        monitor.thread.join()
        report = dict(load_warm_s=warm,peak_allocated_MiB=torch.cuda.max_memory_allocated()/2**20,
                      peak_reserved_MiB=torch.cuda.max_memory_reserved()/2**20,
                      power_util_mean=np.mean(monitor.samples,axis=0).tolist() if monitor.samples else None,
                      results=rows)
        (DEST/(mode+".json")).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf8")
        print(mode, {k:v for k,v in report.items() if k!="results"})
        print(np.percentile([[r[k] for k in ("first","total","cpu","seconds","rtf")] for r in rows],[50,95],axis=0))
    if size=="0.6B":
        for label,phrase in (("stop","等一下。"),("change","等一下，我们换个话题吧。")):
            torch.manual_seed(567)
            sf.write(DEST/(label+".wav"),voice.render(phrase),voice.rate)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("size",choices=["0.6B","1.7B"])
    parser.add_argument("--repeats",type=int,default=3)
    args=parser.parse_args()
    run(args.size,args.repeats)
