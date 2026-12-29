"""Replay synthetic speaker leakage and double talk, without using devices."""
from types import SimpleNamespace as NS
from unittest.mock import patch
import json
import queue
import time
import argparse
import local_env
import numpy as np
from scipy.signal import fftconvolve, resample_poly, butter, sosfilt
from voice_session import Audio, VoiceSession, Playback
from voice_turns import Turns, Silero, FRAME, RATE

DEST=local_env.base.parent/"private"/"serena-ab"


def read(name):
    import soundfile as sf
    x, rate = sf.read(DEST/name, dtype="float32")
    assert rate==24000
    return x


def room_echo(track, room, rng):
    # Synthetic propagation, reflections, soft saturation and microphone noise.
    x=resample_poly(track,2,3)
    delay = {"direct":80,"room":62,"speaker":132,"far":215,"drift":47,"desk":95,"hall":165,"buffer":102}[room]
    if room != "direct":
        x=sosfilt(butter(2,[170,5800],fs=RATE,btype="bandpass",output="sos"),x)
        h=np.zeros(4000)
        h[[0,123,314,643,1279]]=[1., .48,-.33,.22,.13]
        h += rng.normal(0,.012 if room!="far" else .025,len(h))*np.exp(-np.arange(len(h))/870)
        x=fftconvolve(x,h)
    if room in ("desk","hall","buffer"):
        # Stronger multi-path sound than the standard suite, with a quiet room.
        ir = rng.normal(0,.027 if room=="hall" else .012,5400)*np.exp(-np.arange(5400)/1750)
        ir[[0,197,549,1043]] = [1.,-.52,.34,.26]
        x=fftconvolve(x,ir)
        x=np.tanh(x*8)/6
    if room=="speaker":
        x=np.tanh(x*11)/5
    if room=="drift":
        x=np.interp(np.arange(len(x))*1.00018,np.arange(len(x)),x)
    x=np.pad(x,(delay*16,16000))*.31
    return (x+rng.normal(0,.00035,len(x))).astype("float32"),delay*16


def background(kind, n, rng):
    """Repeatable acoustic stressors. None are live microphone recordings."""
    t = np.arange(n)/RATE
    white = rng.standard_normal(n)
    x = np.zeros(n)
    if kind == "fan":
        x = sosfilt(butter(2, 800, fs=RATE, output="sos"), white) * .02
        x += .005*np.sin(t*2*np.pi*117)
    elif kind == "keys":
        for pos in rng.integers(1000, n-1600, 26):
            x[pos:pos+1600] += .07*white[pos:pos+1600]*np.exp(-np.arange(1600)/110)
    elif kind == "rustle":
        x = .024*white*np.maximum(0,np.sin(18*t))**3
    elif kind == "chime":
        for hz in [587,880,1175,1760]:
            x += .018*np.sin(2*np.pi*hz*t)*np.exp(-6*(t%1.1))
    elif kind in ("distant","tv"):
        speech = resample_poly(read("06-4-0.wav"),2,3)
        speech *= (.0014 if kind=="distant" else .012)/np.std(speech)
        start = int(.42*RATE)
        x[start:start+len(speech)] = speech[:n-start]
    else:
        raise ValueError(kind)
    return x.astype("float32")


def replay(turns,track,room,cmd,seed,volume=1.,noise=None):
    rng=np.random.default_rng(seed)
    echo,delay=room_echo(track,room,rng)
    source=background(noise,len(echo),rng) if noise else np.zeros_like(echo)
    start=int(RATE*(.66+.17*(seed%3)))
    if cmd:
        speech=resample_poly(read(cmd+".wav"),2,3)*volume
        source[start:start+len(speech)]+=speech[:len(source)-start]
        start+=np.flatnonzero(abs(speech)>.008)[0]
    s=VoiceSession.__new__(VoiceSession)
    s.player=Playback()
    s.rate=24000
    s.epoch=0
    s.turns=turns
    s.bus,s.requests=queue.SimpleQueue(),queue.SimpleQueue()
    s.interruptions=True
    s.history=[]
    s.mute_until=0
    with patch.object(Audio,"start"):
        s.start()
    s.audio.mic=s.audio.speaker=NS(active=True,close=lambda:None)
    s.busy=True
    s.question="原问题"
    s.spoken=""
    s.sent=time.perf_counter()
    s.player.append(0,"原回答",track)
    s.player.finish(0)
    first=0
    played=0
    heard=[]
    original=s.heard
    def capture(text):
        heard.append(text)
        original(text)
    s.heard=capture
    for t in range(0,len(echo)-FRAME,FRAME):
        while played*160 < t+FRAME:
            s.audio.play(np.empty((240,1),np.float32),240,NS(currentTime=0,outputBufferDacTime=0),None)
            played+=1
        s.audio.capture((echo[t:t+FRAME]+source[t:t+FRAME])[:,None],FRAME,None,None)
        if room=="buffer" and t//FRAME%4!=3:
            continue
        s.tick()
        if s.player.paused and not first:
            first=t+FRAME
            cut=played*160+delay
            # Stop sending the speaker signal when playback pauses. Keep a decay tail.
            echo[cut:]*=np.exp(-np.arange(len(echo)-cut)/260)
        if s.epoch:break
    return dict(room=room,noise=noise,cmd=cmd,seed=seed,volume=volume,pause=bool(first),
                ms=round((first-start)/16,1) if first and cmd else None,
                cancelled=bool(s.epoch),heard=heard,new=s.question!="原问题",busy=s.busy)


def quiet(count=6):
    from engine.speech import Ear
    turns=Turns(Silero(local_env.models), Ear(local_env.models,threads=1))
    rows=[]
    for room in ("desk","hall","buffer"):
        for i in range(count):
            x=read(f"17-style-{i%6}-{(i//6)%3}.wav")
            x=np.r_[x,np.zeros(3600,np.float32),x]
            for cmd in ("","stop","change"):
                turns.noise=.001
                rows.append(replay(turns,x,room,cmd,i,volume=.55 if cmd=="change" else 1.))
        for cmd in ("","stop","change"):
            g=[r for r in rows if r["room"]==room and r["cmd"]==cmd]
            print(room,cmd or "only",len(g),"pause",sum(r["pause"] for r in g),
                  "cancel",sum(r["cancelled"] for r in g),"new",sum(r["new"] for r in g),
                  "early",sum((r["ms"] or 0)<0 for r in g),flush=True)
    return rows


def ambient(count=6):
    from engine.speech import Ear
    turns = Turns(Silero(local_env.models), Ear(local_env.models,threads=1))
    rows=[]
    for kind in ("fan","keys","rustle","chime","distant","tv"):
        for i in range(count):
            x=read(f"17-style-{i%6}-{(i//6)%3}.wav")
            x=np.r_[x,np.zeros(3600,np.float32),x]
            for room in ("direct","room","speaker"):
                for cmd in ("","stop"):
                    turns.noise=.001
                    rows.append(replay(turns,x,room,cmd,i,noise=kind))
        for cmd in ("","stop"):
            group=[r for r in rows if r["noise"]==kind and r["cmd"]==cmd]
            print(kind,cmd or "only",len(group),"pause",sum(r["pause"] for r in group),
                  "cancel",sum(r["cancelled"] for r in group),
                  "new",sum(r["new"] for r in group),
                  "early",sum((r["ms"] or 0)<0 for r in group),flush=True)
    return rows


def run(tag, count, sizes):
    from engine.speech import Ear
    turns=Turns(Silero(local_env.models), Ear(local_env.models,threads=1))
    rows=[]
    for size in sizes:
        for i in range(count):
            x=read(f"{size}-{i%6}-{(i//6)%3}.wav")
            x=np.r_[x,np.zeros(3600,np.float32),x]
            for room in ("direct","room","speaker","far","drift"):
                for cmd,vol in (("",1.),("stop",1.),("change",.42)):
                    row=replay(turns,x,room,cmd,i,vol)
                    row["model"]=size
                    rows.append(row)
    (DEST/(tag+".json")).write_text(json.dumps(rows,ensure_ascii=False,indent=1),encoding="utf8")
    for cmd in ("","stop","change"):
        sub=[r for r in rows if r['cmd']==cmd]
        onsets=[r["ms"] for r in sub if r["ms"] is not None and r["ms"]>=0]
        print(cmd or "echo",len(sub),"pauses",sum(r["pause"] for r in sub),
              "cancels",sum(r["cancelled"] for r in sub),"new",sum(r["new"] for r in sub),
              "latency",np.percentile(onsets,[50,95]) if onsets else "-")
        for room in ("direct","room","speaker","far","drift"):
            print(room,[(r["ms"],r["heard"]) for r in sub if r["room"]==room][:3])


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("tag",choices=["before","after","check","ambient","quiet"])
    parser.add_argument("--count",type=int,default=6)
    parser.add_argument("--sizes",nargs="+",choices=["06","17","17-style"],default=["06"])
    args=parser.parse_args()
    if args.tag=="quiet":
        quiet(args.count)
    elif args.tag=="ambient":
        print("Ambient regression")
        ambient(args.count)
    else:
        run(args.tag,args.count,args.sizes)
