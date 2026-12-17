"""Taking things out of a comic without losing them.

They move to the project's `earlier` folder, under the time, and can be put back from there."""

from __future__ import annotations

import re
import shutil
from datetime import datetime
from pathlib import Path

from .checks import ComicError

FOLDER = "earlier"
TOKEN = re.compile(r"removed-\d{8}-\d{6}-\d{6}")


def take_out(root: Path, paths: list[Path]) -> str:
    """Move these out of the way. Returns what `put_back` needs."""
    token = datetime.now().strftime("removed-%Y%m%d-%H%M%S-%f")
    for path in paths:
        if path.exists():
            kept = root / FOLDER / token / path.relative_to(root)
            kept.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(path, kept)
    return token


def put_back(root: Path, token: str) -> None:
    kept = root / FOLDER / token
    if not TOKEN.fullmatch(token) or not kept.is_dir():
        raise ComicError("there is nothing to put back")
    files = [p for p in kept.rglob("*") if p.is_file() and not p.name.startswith("._")]
    if taken := next((p for p in files if (root / p.relative_to(kept)).exists()), None):
        raise ComicError(
            f"something new is at {taken.relative_to(kept).as_posix()} now, so it was not replaced. "
            f"What you removed is still in {FOLDER}/{token}"
        )
    for path in files:
        target = root / path.relative_to(kept)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(path, target)
    shutil.rmtree(kept)
