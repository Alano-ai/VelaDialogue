"""Check links and the small, explicit public media inventory without network access."""
from pathlib import Path
from html.parser import HTMLParser
import argparse
import hashlib
import json
import re
import subprocess
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT/"site"
HOST = "https://alano-ai.github.io/VelaDialogue/"
REPO = "https://github.com/Alano-ai/VelaDialogue/"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--worktree", action="store_true",
                    help="check public files on disk without verifying the Git index")
args = parser.parse_args()
if args.worktree:
    allowed = ("site", "docs", "benchmarks", "orb/src", "orb/audio/src", "orb/settings/src",
               "live", "deploy", ".github")
    paths = [p for p in ROOT.iterdir() if p.is_file()]
    paths.extend(p for name in allowed for p in (ROOT/name).rglob("*") if p.is_file())
    for name in ("orb", "orb/settings", "orb/audio"):
        paths.extend(p for p in (ROOT/name).iterdir() if p.is_file())
    files = {p.relative_to(ROOT).as_posix() for p in paths if "__pycache__" not in p.parts}
    print("Checking local public files only. CI checks the tracked inventory.")
else:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode("utf8")
    files = set(tracked.rstrip("\0").split("\0"))
expected = {"site/" + p for p in (
    "index.html", "app.js", "style.css", ".nojekyll", "brand/mark.svg", "brand/banner.png",
    "brand/idle.png", "brand/listen.png", "brand/speak.png", "brand/social.png",
    "media/clips.js", "media/VelaDialogue.mp4", "media/zh.vtt", "media/en.vtt",
    "media/pause.mp3", "media/stop.mp3", "media/mint.mp3", "media/calm.mp3")}
assert {p for p in files if p.startswith("site/")} == expected
assert not any(p.startswith((".tools/", "private/", "recordings/")) for p in files)
assert hashlib.sha256((SITE/"media/VelaDialogue.mp4").read_bytes()).hexdigest() == (
    "5b547611eb7e9561dbdd563122a7c85089b38c2d78c198072caf034f56d3f2f6")
assert (SITE/"brand/social.png").stat().st_size < 1_000_000
clips = json.loads((SITE/"media/clips.js").read_text(encoding="utf8").split("const clips = ")[1].strip(";\n"))
assert [item["id"] for item in clips] == ["pause", "stop", "mint", "calm"]
assert all(len(item["peaks"]) == 175 and item["cues"][-1][1] <= item["duration"] for item in clips)
tracks = []
for lang in ("zh", "en"):
    body = (SITE/f"media/{lang}.vtt").read_text(encoding="utf8")
    assert body.startswith("WEBVTT\n")
    tracks.append([line for line in body.splitlines() if " --> " in line])
assert tracks[0] == tracks[1] and len(tracks[0]) == 12
ids, refs = set(), []


class Markup(HTMLParser):
    def handle_starttag(self, tag, attrs):
        for name, val in attrs:
            if name == "id":
                assert val not in ids
                ids.add(val)
            if name in ("href", "src", "poster"):
                refs.append((SITE/"index.html", val))


Markup().feed((SITE/"index.html").read_text(encoding="utf8"))
for name in files:
    if name.endswith(".md"):
        doc = ROOT/name
        refs.extend((doc, link) for link in re.findall(r'\]\(([^)]*)\)', doc.read_text(encoding="utf8")))
for src, link in refs:
    if link.startswith(HOST):
        src, link = SITE/"index.html", link[len(HOST):]
    elif link.startswith((REPO+"blob/main/", REPO+"tree/main/")):
        src, link = ROOT/"README.md", link.split("/main/", 1)[1]
    url = urlsplit(link)
    if url.scheme:
        assert url.scheme == "https", link
        continue
    if src.parent == SITE and url.fragment:
        assert url.fragment in ids, link
    if url.path:
        path = (src.parent/url.path).resolve().relative_to(ROOT).as_posix()
        assert path in files or any(p.startswith(path + "/") for p in files), (src, link)
print(f"Checked {len(refs)} references, {len(expected)} public files, four clips and two caption tracks.")
