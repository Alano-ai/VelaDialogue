"""Windows deployment. Only pinned assets are fetched. No microphone access."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "live"))
import settings as cfg

ARCHIVES = {"llama": (cfg.LLAMA.parent, cfg.LLAMA.name),
            "control": (cfg.STRATA/"control", "python/python.exe"),
            "engine": (cfg.STRATA/"q4engine", "strata.exe")}


def manifest():
    return json.loads((HERE/"assets.json").read_text(encoding="utf-8-sig"))


def destination(item):
    group = item["group"]
    base = cfg.TOOLS if group == "llama" else cfg.STRATA if group in ARCHIVES else cfg.library()
    path = Path(item["path"])
    if path.anchor or ".." in path.parts:
        raise ValueError("Unsafe asset path")
    return base / path


def matches(path, item):
    if not path.is_file() or path.stat().st_size != item["size"]:
        return False
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest() == item["sha256"]


def fetch(item, path):
    print("Checking", path)
    if path.exists():
        if not matches(path, item):
            raise ValueError(f"已有文件校验失败，已保留原件。请核对路径或另选 VELA_MODELS。\n{path}")
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    part = path.with_name(path.name + ".vela.part")
    for attempt in range(4):
        if matches(part, item):
            break
        if part.exists() and part.stat().st_size >= item["size"]:
            part.unlink()
        print(f'Fetching {item["size"]/1e6:.1f} MB, attempt {attempt+1}/4')
        progress = "-fLS#" if sys.stderr.isatty() else "-fLSs"
        status = subprocess.call(["curl.exe", "-q", progress, "--proto", "=https",
            "--connect-timeout", "25", "--speed-time", "90", "--speed-limit", "1024",
            "-C", "-", "-o", str(part), item["url"]])
        if status in (33, 36):  # server cannot resume
            part.unlink(missing_ok=True)
    if not matches(part, item):
        raise ValueError(f"下载未完成或 SHA-256 校验失败，请重试。\n{path}")
    part.rename(path)


def unpack(group, path):
    target, binary = ARCHIVES[group]
    if (target/binary).is_file():
        return
    if target.exists():
        raise ValueError(f"运行目录不完整，已保留，请核对 {target}")
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        stage = Path(tmp)/"runtime"
        stage.mkdir()
        if path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                archive.extractall(stage)
        else:
            with tarfile.open(path) as archive:
                archive.extractall(stage, filter="data")
        if not (stage/binary).is_file():
            raise ValueError(f"Missing {binary} in {path}")
        stage.rename(target)


def check_prepared(directory):
    for name, size in [(cfg.TRUNK, 19922402432), (cfg.PROFILE, 81944),
                       ("pack/dense.bin", 809652736), ("pack/index.txt", None),
                       ("pack/native_experts.txt", None), ("pack/tokenizer/vocab.json", None)]:
        path = directory / name
        if not path.is_file() or not path.stat().st_size or (size and path.stat().st_size != size):
            raise ValueError(f"请核对已有的 Strata 转换文件，未覆盖 {path}")


def prepare(shard):
    dest = cfg.library()/cfg.PREPARED
    if dest.exists():
        check_prepared(dest)
        return
    control = cfg.STRATA / "control"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(dest.parent).free < 22_000_000_000:
        raise OSError("转换 Qwen4 还需要约 22 GB 的可用空间")

    def run(*args):
        subprocess.run([control/"python/python.exe", "-B", "-X", "utf8", *args], cwd=control, check=True)

    print("Preparing Qwen4 trunk and experts, this may take several minutes...")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"prepared"
        stage.mkdir()
        trunk = stage/cfg.TRUNK
        run("tools/qwen4_split_gguf.py", "--gguf", shard, "--out", trunk)
        run("tools/iq_pack.py", "--gguf", trunk, "--out", stage/"pack", "--compat-bf16")
        run("-c", "import sys; from strata_control.qwen4_family import write_uniform_profile; "
            "write_uniform_profile(sys.argv[1])", stage/cfg.PROFILE)
        check_prepared(stage)
        stage.rename(dest)


def gpu():
    uv = cfg.TOOLS / "uv-0.13.15/uv.exe"
    subprocess.run([uv, "pip", "install", "--python", sys.executable, "--require-hashes", "-r", HERE/"gpu.lock"], check=True)
    subprocess.run([sys.executable, "-I", "-c",
        "import torch, qwen_tts; assert torch.cuda.is_available(), 'CUDA unavailable'"], check=True)


def deploy(full=False, serena=False):
    groups = {"vad", "asr"}
    groups.update({"qwen4", "control", "engine"} if full else {"llama", "chat", "tts"})
    if full or serena:
        groups.add("serena")
    items = [item for item in manifest() if item["group"] in groups]
    print("Model library:", cfg.library())
    needed = sum(i["size"] for i in items if i["group"] not in ARCHIVES and not destination(i).exists())
    if full and not (cfg.library()/cfg.PREPARED).exists():
        needed += 22_000_000_000
    cfg.library().mkdir(parents=True, exist_ok=True)
    print(f"Additional model disk space: {needed/1e9:.2f} GB")
    if shutil.disk_usage(cfg.library()).free < needed:
        raise OSError("模型库空间不足。可设置 VELA_MODELS 后重试。")
    if full or serena:
        gpu()
    for item in items:
        path = destination(item)
        fetch(item, path)
        if item["group"] in ARCHIVES:
            unpack(item["group"], path)
    if full:
        prepare(next(destination(i) for i in items if i["group"] == "qwen4" and "00001-of" in i["path"]))
    target = cfg.preset("qwen4" if full else "starter")
    absent = cfg.missing(target)
    if absent:
        raise FileNotFoundError("\n".join(absent))
    legacy = cfg.TOOLS / "runtime/cpython-3.11-windows-x86_64-none/python.exe"
    if full or (not cfg.SELECTION.exists() and not legacy.exists()):
        cfg.save(target)
    else:
        print("Keeping your existing selection. Use Models.cmd to switch.")
    (cfg.TOOLS/"deployed").write_text("ready\n", encoding="ascii")
    print("Ready. Start-Voice.cmd opens the orb. Models.cmd changes models.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--serena", action="store_true")
    parser.add_argument("--no-start", action="store_true")
    args = parser.parse_args()
    try:
        deploy(args.full, args.serena)
    except (ValueError, OSError, subprocess.CalledProcessError, zipfile.BadZipFile, tarfile.TarError) as error:
        sys.exit(f"Setup failed. {error}")
