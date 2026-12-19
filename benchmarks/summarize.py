"""Recompute the v0.1.0 paired synthetic replay figures using the standard library."""
import csv
from pathlib import Path
from statistics import median, quantiles


def read_rows():
    with Path(__file__).with_name("turns.csv").open(encoding="utf-8", newline="") as src:
        return list(csv.DictReader(src))


def group(rows, version, suite):
    return [r for r in rows if r["version"] == version and r["suite"] == suite]


def report(rows):
    medians = []
    for version in ("before", "after"):
        regular = group(rows, version, "regular")
        times = [float(r["onset_ms"]) for r in regular]
        p95 = quantiles(times, n=100, method="inclusive")[94]
        medians.append(median(times))
        print(f"{version:6}  P50 {median(times):.0f} ms   P95 {p95:.0f} ms   "
              f"under 1 s {sum(0 <= t < 1000 for t in times)}/{len(times)}")
        for suite in ("regular", "pause", "question", "extended"):
            data = group(rows, version, suite)
            if not data:
                continue
            early = sum(float(r["commit_ms"]) < 0 for r in data)
            spoke = sum(float(r["onset_ms"]) < 0 for r in data)
            print(f"  {suite:9}  early commits {early}/{len(data)}   early audio {spoke}/{len(data)}")
    print(f"Median reduction: {100*(1-medians[1]/medians[0]):.1f}%")


if __name__ == "__main__":
    report(read_rows())
