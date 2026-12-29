"""Build and independently verify an allowlisted, deterministic Windows ZIP."""
import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import struct
import tempfile
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT/"dist"
VERSION = "1.0.0"
NAME = f"VelaDialogue-v{VERSION}-Windows"
# This is deliberately a fixed inventory, not a recursive copy or git archive.
PUBLIC = """
Build-Orb.cmd Start-Voice.cmd Preview-Orb.cmd Models.cmd Setup.cmd Setup-Qwen4.cmd
README.md CHANGELOG.md CODE_OF_CONDUCT.md CONTRIBUTING.md LICENSE SECURITY.md THIRD_PARTY.md
requirements-test.txt site/brand/banner.png site/brand/mark.svg site/brand/social.png
site/brand/idle.png site/brand/listen.png site/brand/speak.png site/media/zh.vtt site/media/en.vtt
dist/Vela-Orb.exe dist/Vela-Settings.exe dist/vela_audio.dll
deploy/bootstrap.cmd deploy/assets.json deploy/install.py deploy/release.py deploy/notices.py
deploy/desktop.txt deploy/desktop.lock deploy/gpu.txt deploy/gpu.lock deploy/default.toml
orb/Cargo.toml orb/Cargo.lock orb/README.md
orb/src/main.rs orb/src/live.rs orb/src/window.rs orb/src/render.rs orb/src/orb.wgsl
orb/src/tray.rs orb/src/panel.rs
orb/audio/Cargo.toml orb/audio/src/engine.rs orb/audio/src/lib.rs orb/audio/src/wasapi.rs
orb/settings/Cargo.toml orb/settings/src/main.rs orb/settings/src/pages.rs
orb/settings/src/personal.rs orb/settings/src/nav.rs orb/settings/src/dialog.rs
orb/settings/src/preview.rs orb/settings/src/theme.rs
docs/ACCEPTANCE.md docs/DEMO.md docs/EN.md docs/SETUP.md docs/QWEN4.md docs/SERENA.md
docs/TURN_TIMING.md docs/VOICE.md docs/voice-orb.png docs/launch/README.md docs/orb-states.png docs/settings.png
benchmarks/turns.csv benchmarks/README.md benchmarks/summarize.py
benchmarks/voice-v1.csv benchmarks/native-v1.csv benchmarks/continuous-v1.csv
benchmarks/interrupt-v1.csv benchmarks/summarize_v1.py
live/engine/__init__.py live/engine/speech.py live/engine/paths.py
""".split() + [f"live/{p}.py" for p in """
anticipation arithmetic audio_stream bench_conversation bench_echo bench_interrupt bench_release bench_serena bench_stream bench_voice
child_process compat context delivery echo_guard echo_path
local_chat local_env manage metrics native_audio pause_model preferences providers qwen_voice
recognition serena settings speech_text tempo turn_log voice_app voice_session voice_turns
test_anticipation test_audio_engine test_desktop test_echo_path test_language test_models
test_realtime test_release test_settings test_voice
""".split()]
GENERATED = ["config.toml", "RUST-NOTICES.txt"]
CHECKS = "SHA256SUMS.txt"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verify_binary(path, data):
    if len(data) < 512 or data[:2] != b"MZ":
        raise ValueError(f"Missing Windows executable header: {path}")
    pe, = struct.unpack_from("<I", data, 60)
    if data[pe:pe+6] != b"PE\0\0\x64\x86" or data[pe+24:pe+26] != b"\x0b\x02":
        raise ValueError(f"Expected AMD64 PE32+ file: {path}")
    folded = data.lower()
    for directory in (ROOT, Path.home()):
        if len(directory.parts) <= 1:
            continue
        for prefix in (str(directory), directory.as_posix()):
            # Compare bytes consistently. UTF-16 code units can contain an
            # ASCII uppercase byte even in a Chinese directory name.
            if any(value.encode(encoding).lower() in folded
                   for value in {prefix, prefix.lower()} for encoding in ("utf8", "utf-16-le")):
                raise ValueError(f"Build path in {path}. Use Build-Orb.cmd with Cargo path remapping.")


def check_path(path):
    parts = PurePosixPath(path).parts
    if (not parts or path != "/".join(parts) or path.startswith("/") or "\\" in path or ":" in path
            or any(x.lower() in {".tools", ".git", "private", "recordings", "user"}
                   or x != x.rstrip(" .") for x in parts)):
        raise ValueError(f"Disallowed path: {path}")


def collect(root, notices):
    # Windows TEMP may use an 8.3 alias. Resolve the trusted root once
    # while still rejecting redirected files or directories below it.
    root = root.resolve(strict=True)
    payload = {}
    for path in PUBLIC:
        check_path(path)
        file = root/path
        if not file.is_file() or file.resolve() != file:
            raise ValueError(f"Missing file or unexpected link: {path}")
        data = file.read_bytes()
        if path.endswith((".exe", ".dll")):
            verify_binary(path, data)
        if path.endswith(".cmd"):
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        if path.endswith("Cargo.toml"):
            if tomllib.loads(data.decode("utf8"))["package"]["version"] != VERSION:
                raise ValueError(f"Unexpected version in {path}")
        payload[path] = data
    payload["config.toml"] = payload["deploy/default.toml"]
    payload["RUST-NOTICES.txt"] = notices
    validate(payload)
    return payload


def validate(files):
    expected = set(PUBLIC+GENERATED)
    if set(files) != expected or len({path.lower() for path in expected}) != len(PUBLIC)+len(GENERATED):
        raise ValueError("Unexpected inventory or duplicate entry")
    for path, data in files.items():
        check_path(path)
        if not data or len(data) > 80_000_000:
            raise ValueError(f"Disallowed size: {path}")
        if path.endswith((".exe", ".dll")):
            verify_binary(path, data)
    if files["deploy/default.toml"] != files["config.toml"]:
        raise ValueError("Only the public template can be shipped as config.toml")
    default = tomllib.loads(files["config.toml"].decode("utf8"))
    if default != {"voice": {"interruptions": True, "tts_size": "1.7B", "dynamic_tone": True,
                             "instruct": ""}, "chat": {"strata_port": 0}}:
        raise ValueError("Unexpected defaults")
    for name in ("desktop.lock", "gpu.lock"):
        lock = files["deploy/"+name].decode()
        if "--hash=sha256:" not in lock or "file:" in lock or "pyside" in lock.lower():
            raise ValueError(f"Invalid dependency lock: {name}")


def sums(payload):
    return "".join(f"{digest(data)}  {name}\n" for name,data in sorted(payload.items())).encode("utf8")


def write(path, payload):
    with zipfile.ZipFile(path,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=7) as z:
        for name, data in sorted({**payload,CHECKS:sums(payload)}.items()):
            item = zipfile.ZipInfo(f"{NAME}/{name}", (2026, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=7)


def verify(path, *, sidecar=True):
    archive_hash = digest(path.read_bytes())
    if sidecar:
        expected = path.with_suffix(".zip.sha256").read_text(encoding="ascii").strip()
        if expected != f"{archive_hash}  {path.name}":
            raise ValueError("Archive checksum mismatch")
    with zipfile.ZipFile(path) as z:
        expected = {NAME+"/"+p for p in PUBLIC+GENERATED+[CHECKS]}
        if len(z.namelist()) != len(expected) or set(z.namelist()) != expected:
            raise ValueError("Unexpected archive member")
        if any(info.file_size>80_000_000 or (info.external_attr>>16)&0o170000 != 0o100000
               for info in z.infolist()):
            raise ValueError("Unexpected member size or type")
        if sum(i.file_size for i in z.infolist()) > 180_000_000:
            raise ValueError("Archive is too large")
        files = {p:z.read(NAME+"/"+p) for p in PUBLIC+GENERATED}
        validate(files)
        if z.read(NAME+"/"+CHECKS) != sums(files):
            raise ValueError("Payload checksum mismatch")
    return archive_hash


def build():
    from notices import rust_notices
    payload = collect(ROOT,rust_notices())
    DIST.mkdir(exist_ok=True)
    dest = DIST/(NAME+".zip")
    with tempfile.TemporaryDirectory(dir=DIST) as temp:
        path = Path(temp)/dest.name
        write(path,payload)
        sha = verify(path,sidecar=False)
        checks = path.with_suffix(".zip.sha256")
        checks.write_text(f"{sha}  {path.name}\n",encoding="ascii",newline="\n")
        os.replace(path,dest)
        os.replace(checks,dest.with_suffix(".zip.sha256"))
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify",type=Path)
    args = parser.parse_args()
    path = args.verify or build()
    print(verify(path), path.name, f"{len(PUBLIC)+len(GENERATED)+1} entries")
