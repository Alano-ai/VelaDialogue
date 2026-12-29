"""Collect license files from the exact Cargo graph used by a Windows build."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def rust_notices():
    cwd = ROOT/"orb"
    host = next(line[6:] for line in subprocess.check_output(
        ["rustc", "-vV"], cwd=cwd, text=True).splitlines() if line.startswith("host: "))
    if not host.startswith("x86_64-pc-windows-"):
        raise ValueError("Build with an x64 Windows Rust host.")
    meta = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--format-version", "1", "--locked", "--offline",
         "--filter-platform", host], cwd=cwd))
    texts = {}
    index = []
    for package in sorted(meta["packages"], key=lambda p: (p["name"], p["version"])):
        if not package.get("source"):
            continue
        name, version, license_id = (package[k] for k in ("name", "version", "license"))
        license_id = license_id or package.get("license_file") or "see bundled texts"
        directory = Path(package["manifest_path"]).parent
        rows = []
        files = sorted(p for p in directory.iterdir() if p.is_file() and
                       p.name.lower().startswith(("license", "notice", "copyright", "copying")))
        if name == "epaint_default_fonts":
            files.extend(sorted((directory/"fonts").glob("*.txt")))
        for file in files:
            text = file.read_text(encoding="utf-8-sig").strip()
            if not text:
                continue
            if text not in texts:
                texts[text] = len(texts) + 1
            rows.append(f"{file.name} [{texts[text]}]")
        # Some workspace packages ship only an SPDX expression in Cargo.toml.
        if "Apache-2.0" in license_id:
            rows.append("Apache-2.0 [see LICENSE in this package]")
        index.extend([f"{name} {version}  ({license_id})",
                      f"https://crates.io/crates/{name}/{version}",
                      "  ".join(rows), ""])
    index.extend(["License texts from the local Cargo registry", ""])
    for text, number in texts.items():
        index.extend([f"----- [{number}] -----", text, ""])
    return ("VelaDialogue · Windows desktop dependencies\n\n" + "\n".join(index)).encode("utf8")


if __name__ == "__main__":
    sys.stdout.buffer.write(rust_notices())
