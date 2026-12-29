"""Recompute the v1 synthetic benchmarks. Standard library only, no devices."""
import argparse
from collections import defaultdict
import csv
from decimal import Decimal
import json
import math
from pathlib import Path
from statistics import median, quantiles

ROOT = Path(__file__).resolve().parent
TURN_COLUMNS = ("version profile run case kind status request_ms endpoint_ms onset_ms asr_ms "
                "first_token_ms clause_ms tts_ms first_pcm_ms drafts anticipated computed").split()
CALL_COLUMNS = ("profile run turn case ok questions phrases history_pairs onset_ms gap_ms empty_ms "
                "max_late_ms asr_ms first_token_ms clause_ms tts_ms first_pcm_ms rtf computed "
                "offset blocks commit_ms").split()
INTERRUPT_COLUMNS = ("room case seed noise paused pause_ms cancelled redirected resumed passed").split()
ROOMS = ("headset", "direct", "room", "speaker", "drift", "desk", "hall", "far")
COMMANDS = ("echo", "stop", "halt", "ack", "agree", "change")
NOISES = ("", "fan", "keys", "rustle", "chime")


def rows(path):
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames not in (TURN_COLUMNS, CALL_COLUMNS, INTERRUPT_COLUMNS, ["voices", *INTERRUPT_COLUMNS]):
            raise ValueError(f"Unexpected columns in {path.name}")
        result = list(reader)
        if any(None in r or None in r.values() for r in result):
            raise ValueError(f"Wrong number of columns in {path.name}")
        return result


def stats(values):
    values = [float(x) for x in values]
    if not values:
        return "n/a"
    if not all(math.isfinite(x) for x in values):
        raise ValueError("Invalid observation")
    # Preserve decimal half-ties from the published one-decimal measurements.
    values = [Decimal(str(x)) for x in values]
    p95 = quantiles(values, n=100, method="inclusive")[94] if len(values) >= 2 else values[0]
    return f"{median(values):.1f} / {p95:.1f} ms"


def turns(data):
    groups = defaultdict(list)
    for row in data:
        if row["profile"] not in ("starter", "qwen4") or row["version"] not in ("before", "1.0.0"):
            raise ValueError("Unknown version or profile")
        for field in TURN_COLUMNS[6:]:
            if row[field] and not math.isfinite(float(row[field])):
                raise ValueError(f"Invalid timing in {field}")
        if row["computed"] not in ("0", "1") or row["computed"] == "1" and row["first_token_ms"]:
            raise ValueError("Invalid calculation marker")
        if row["anticipated"] not in ("", "0", "1") or (row["drafts"] and int(row["drafts"]) < 0):
            raise ValueError("Unexpected draft counter")
        if row["status"] not in ("early", "ok", "error"):
            raise ValueError(row)
        if row["status"] != "error":
            timing = [float(row[f+"_ms"]) for f in ("request", "endpoint", "onset")]
            if (not all(map(math.isfinite, timing)) or timing[2] < timing[1] or
                    (timing[1] < 0) != (row["status"] == "early")):
                raise ValueError(row)
        expected = "regular" if 1 <= int(row["case"]) <= 12 else "pause"
        if row["kind"] != expected or not 1 <= int(row["case"]) <= 18:
            raise ValueError(row)
        groups[row["profile"], row["version"]].append(row)
    if not groups:
        raise ValueError("No turns")
    for (profile, version), series in groups.items():
        ids = {(int(r["run"]), int(r["case"])) for r in series}
        reference = {(i+1, j+1) for i in range(len(series)//18) for j in range(18)}
        if ids != reference or len(ids) != len(series):
            raise ValueError(f"Missing/duplicate row in {version} {profile}")
        regular = [r for r in series if r["kind"] == "regular"]
        valid = [r for r in regular if r["status"] == "ok"]
        onset = [float(r["onset_ms"]) for r in valid]
        print(f"{profile} {version}   P50 / P95 {stats(onset)}   valid {len(valid)}/{len(regular)}"
              f"   within 1 s {sum(0 <= x < 1000 for x in onset)}/{len(regular)}")
        print("  built-in answers", sum(int(r["computed"]) for r in series), "/", len(series))
        model = [float(r["onset_ms"]) for r in valid if r["computed"] == "0"]
        if len(model) != len(valid):
            print(f"  regular, model answers only P50 / P95 {stats(model)} (n={len(model)})")
        for group in ("regular", "pause"):
            part = [r for r in series if r["kind"] == group]
            early = sum(r["status"] == "early" for r in part)
            error = sum(r["status"] == "error" for r in part)
            audio = sum(bool(r["onset_ms"]) and float(r["onset_ms"]) < 0 for r in part)
            print(f"  {group}: {len(part)}  early commits {early}, early playback {audio}, errors {error}")
        if valid and valid[0].get("asr_ms"):
            fields = ("asr_ms", "first_token_ms", "clause_ms", "tts_ms", "first_pcm_ms")
            print("  medians", " ".join(f"{k}={median(float(x[k]) for x in valid if x[k]):.1f}"
                                        for k in fields if any(x[k] for x in valid)))
            print("  exact anticipations", sum(int(r["anticipated"]) for r in valid), "/", len(valid),
                  "drafts", sum(int(r["drafts"]) for r in valid))


def call_rows(report):
    """Project the continuous-call JSON onto the published numerical columns."""
    if report.get("bounded") is not True or report.get("cleared") is not True:
        raise ValueError("Call history was not bounded and cleared")
    result = []
    for turn, item in enumerate(report["turns"], 1):
        if type(item["ok"]) is not bool:
            raise ValueError("Invalid turn status")
        row = dict(profile=report["profile"], run=report["run"], turn=turn,
                   case=item["case"], ok=int(item["ok"]))
        for key in ("questions", "phrases", "history_pairs", "onset_ms", "gap_ms"):
            row[key] = item[key]
        for key in ("empty_ms", "max_late_ms"):
            row[key] = item.get(key)
        stages = item.get("stages", {})
        for name in ("asr", "first_token", "clause", "tts", "first_pcm"):
            row[name+"_ms"] = stages.get(name)
        row["rtf"] = stages.get("rtf")
        row["computed"] = int(stages.get("computed", False)) if stages else None
        for key in ("offset", "blocks", "commit_ms"):
            row[key] = item.get(key)
        result.append({k: "" if v is None else str(v) for k, v in row.items()})
    return result


def continuous(data):
    groups = defaultdict(list)
    for row in data:
        if (row["profile"] not in ("starter", "qwen4") or
                row["run"] not in ("short", "repeat", "extended", "retest", "buffered", "final")):
            raise ValueError("Unknown call condition")
        if row["ok"] not in ("0", "1") or row["computed"] not in ("", "0", "1"):
            raise ValueError("Invalid call flags")
        for key in CALL_COLUMNS[2:]:
            if not row[key] and key in CALL_COLUMNS[10:]:
                continue
            if not math.isfinite(float(row[key])) or (key not in ("onset_ms", "commit_ms") and float(row[key]) < 0):
                raise ValueError(f"Invalid {key}")
        if not 0 <= int(row["history_pairs"]) <= 4 or int(row["empty_ms"] or 0) > int(row["gap_ms"]):
            raise ValueError("Invalid context or gap")
        if int(row["ok"]) and (int(row["questions"]) != 1 or not int(row["phrases"]) or float(row["onset_ms"]) < 0):
            raise ValueError("Inconsistent call status")
        if row["commit_ms"] and int(row["ok"]) and float(row["commit_ms"]) < 0:
            raise ValueError("Early submission marked as a successful turn")
        groups[row["profile"], row["run"]].append(row)
    if not groups:
        raise ValueError("No continuous calls")
    for (profile, run), group in groups.items():
        cases = list(range(1, 19)) if run in ("extended", "retest", "buffered", "final") else [4, 2, 1, 7, 9, 18]
        if [(int(r["turn"]), int(r["case"])) for r in group] != list(enumerate(cases, 1)):
            raise ValueError(f"Missing or out of order rows in {profile} {run}")
        if any(r[k] for r in group for k in ("offset", "blocks", "commit_ms")):
            offset = 0
            for row in group:
                if (int(row["offset"]) != offset or int(row["blocks"]) < 1 or
                        bool(row["commit_ms"]) != bool(int(row["questions"]))):
                    raise ValueError("Inconsistent capture alignment or first submission")
                offset = (offset + int(row["blocks"])*160) % 512
        ok = [r for r in group if r["ok"] == "1"]
        empty = [int(r["empty_ms"]) for r in group if r["empty_ms"]]
        peak_empty = f"{max(empty)} ms" if len(empty) == len(group) else "n/a"
        print(f"{profile} {run}   complete {len(ok)}/{len(cases)}"
              f"   P50 / P95 {stats(r['onset_ms'] for r in ok)}"
              f"   max digital gap {max(int(r['gap_ms']) for r in group)} ms"
              f"   max empty queue during a gap {peak_empty}")


def interruption(data):
    groups = defaultdict(list)
    for row in data:
        case = row["case"]
        if (row.get("voices", "test") not in ("MeloTTS", "Ryan-Serena", "MeloTTS-2", "Ryan-Serena-2", "test")
                or row["room"] not in ROOMS or row["noise"] not in NOISES
                or any(row[k] not in ("0", "1") for k in
                       ("paused", "cancelled", "redirected", "resumed", "passed"))):
            raise ValueError("Unexpected condition or decision flag")
        pause = bool(int(row["paused"]))
        if (bool(row["pause_ms"]) != (pause and case != "echo") or
                row["pause_ms"] and not math.isfinite(float(row["pause_ms"]))):
            raise ValueError("Invalid pause timing")
        early = bool(row["pause_ms"]) and float(row["pause_ms"]) < 0
        cancel = bool(int(row["cancelled"]))
        if case == "echo":
            result = not pause and not cancel
        elif case in ("ack", "agree"):
            result = not cancel and (not pause or bool(int(row["resumed"])))
        elif case in ("stop", "halt", "change"):
            result = pause and cancel and bool(int(row["redirected"])) == (case == "change")
        else:
            raise ValueError(case)
        if (result and not early) != bool(int(row["passed"])):
            raise ValueError(row)
        groups[row.get("voices", "test"), row["noise"] or "quiet"].append(row)
    if not groups:
        raise ValueError("No interruptions")
    total = 0
    for key, group in groups.items():
        indices = {(r["room"], r["case"], r["seed"]) for r in group}
        expected = {(room, case, str(i)) for room in ROOMS for case in COMMANDS
                    for i in range(len(group)//(len(ROOMS)*len(COMMANDS)))}
        if len(indices) != len(group) or indices != expected:
            raise ValueError(f"Missing/duplicate interruption in {key}")
        passed = sum(int(r["passed"]) for r in group)
        total += passed
        print("/".join(key), f"{passed}/{len(group)}")
        for category, commands in [("echo", ("echo",)), ("stop", ("stop","halt")),
                                   ("ack", ("ack","agree")), ("change", ("change",))]:
            part = [r for r in group if r["case"] in commands]
            valid = [float(r["pause_ms"]) for r in part if r["pause_ms"] and float(r["pause_ms"]) >= 0]
            print(f"  {category:6} {sum(int(r['passed']) for r in part)}/{len(part)}"
                  f"  pauses {sum(int(r['paused']) for r in part)}"
                  f"  cancels {sum(int(r['cancelled']) for r in part)}"
                  + (f"  P50 / P95 {stats(valid)} (n={len(valid)})" if category in ("change", "stop") else ""))
    quiet = [r for r in data if not r["noise"]]
    for title, series in (("Quiet", quiet), ("Noise", [r for r in data if r["noise"]])):
        if series:
            stops = [r for r in series if r["case"] in ("stop", "halt")]
            times = [float(r["pause_ms"]) for r in stops if r["pause_ms"] and float(r["pause_ms"]) >= 0]
            print(f"{title} {sum(int(r['passed']) for r in series)}/{len(series)}"
                  f"   stop P50 / P95 {stats(times)}   within 150 ms {sum(t <= 150 for t in times)}/{len(stops)}")
    print(f"Total decisions {total}/{len(data)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--turns", type=Path)
    parser.add_argument("--interrupt", type=Path)
    parser.add_argument("--calls", type=Path, help="continuous-call CSV or a bench_conversation.py JSON report")
    options = parser.parse_args()
    default = not (options.turns or options.interrupt or options.calls)
    if default:
        print("Paired development replay")
        turns(rows(ROOT/"voice-v1.csv"))
        print("Release package, Rust virtual queues")
        turns(rows(ROOT/"native-v1.csv"))
    elif options.turns:
        turns(rows(options.turns))
    if options.calls or default:
        print("Continuous calls")
        calls = options.calls or ROOT/"continuous-v1.csv"
        continuous(call_rows(json.loads(calls.read_text(encoding="utf8"))) if calls.suffix.lower() == ".json"
                   else rows(calls))
    if options.interrupt or default:
        interruption(rows(options.interrupt or ROOT/"interrupt-v1.csv"))
