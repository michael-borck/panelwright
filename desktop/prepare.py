"""Gather what goes inside the desktop app, before Tauri builds it.

- the Panelwright package, so the window and what it shows are always the same version
- the exact versions of everything it needs, from uv.lock
- uv itself, which sets up a private Python the first time the app opens

Run it with uv from anywhere: `uv run --no-project python desktop/prepare.py`. With `--check` it
only compares the versions, and the tag when GitHub is building one."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAURI = ROOT / "desktop" / "src-tauri"


def versions() -> dict[str, str]:
    def first(path: Path, pattern: str) -> str:
        return re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE).group(1)

    quoted = r'^version = "([^"]+)"'
    found = {
        "pyproject.toml": first(ROOT / "pyproject.toml", quoted),
        "__init__.py": first(ROOT / "src/panelwright/__init__.py", r'^__version__ = "([^"]+)"'),
        "Cargo.toml": first(TAURI / "Cargo.toml", quoted),
    }
    if os.environ.get("GITHUB_REF_TYPE") == "tag":
        found["the tag"] = os.environ["GITHUB_REF_NAME"].removeprefix("v")
    return found


def check() -> None:
    found = versions()
    if len(set(found.values())) != 1:
        sys.exit("These must all be the same version: " + ", ".join(map(" ".join, found.items())))
    config = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))
    if "the tag" in found and not config["plugins"]["updater"]["pubkey"]:
        sys.exit("tauri.conf.json has no updater pubkey yet. See desktop/README.md")
    print("version", found["pyproject.toml"])


def run(*command: str) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def gather() -> None:
    uv = os.environ.get("UV") or shutil.which("uv")
    if not uv:
        sys.exit("uv is needed: https://docs.astral.sh/uv/")
    parts, tools = TAURI / "parts", TAURI / "binaries"
    for folder in (parts, tools):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
    run(uv, "build", "--wheel", "--out-dir", str(parts))
    (parts / ".gitignore").unlink(missing_ok=True)
    run(uv, "export", "--quiet", "--locked", "--no-dev", "--no-emit-project",
        "--output-file", str(parts / "requirements.txt"))  # fmt: skip
    # The app sets its Python up again when this changes.
    total = hashlib.sha256()
    for path in sorted(p for p in parts.iterdir() if not p.name.startswith(".")):
        total.update(path.read_bytes())
    (parts / "build-id").write_text(total.hexdigest(), encoding="utf-8")

    told = subprocess.run(["rustc", "-vV"], capture_output=True, text=True, check=True).stdout
    target = os.environ.get("TAURI_TARGET") or re.search(r"^host: (\S+)", told, re.M).group(1)
    end = ".exe" if "windows" in target else ""
    copy = tools / f"panelwright-uv-{target}{end}"
    shutil.copyfile(Path(uv).resolve(), copy)
    copy.chmod(0o755)
    print("gathered for", target)


if __name__ == "__main__":
    check()
    if "--check" not in sys.argv:
        gather()
