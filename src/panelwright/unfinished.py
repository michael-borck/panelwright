"""Changes to many files at once, made whole or not at all.

What is about to move or change is noted first in the comic's `.unfinished` folder, with copies.
A change that fails is undone from there at once. One that was cut off, by a crash or by a drive
that came loose, is undone when the comic is next opened."""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from .checks import ComicError
from .removed import take_out

FOLDER = ".unfinished"
PLAN = "plan.json"  # written last and removed first, so while it is there, there is work to undo


@contextmanager
def all_or_nothing(
    root: Path, moves: list[tuple[Path, Path]], changed: list[Path]
) -> Iterator[None]:
    """Make the moves, then let the caller write to `changed`, given as they are named before the
    moves. If any of it fails, everything goes back."""
    put_right(root)
    for _, target in moves:
        if target.exists():
            raise ComicError(f"there is already something at {target}")
    try:
        _note(root, moves, changed)
        for source, target in moves:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
        yield
        (root / FOLDER / PLAN).unlink()
    except BaseException as e:
        try:
            put_right(root, keep=False)
        except (OSError, ComicError):
            raise ComicError(
                f"that was cut off partway: {e}. Open the comic again to put it back as it was"
            ) from e
        if isinstance(e, OSError):
            raise ComicError(f"that could not be done, so nothing was changed: {e}") from e
        raise
    shutil.rmtree(root / FOLDER, ignore_errors=True)


def is_unfinished(root: Path) -> bool:
    return (root / FOLDER / PLAN).is_file()


def put_right(root: Path, keep: bool = True) -> None:
    """Undo a change that did not finish, if there is one. Being cut off here does no harm, as it
    can be done again.

    With `keep`, a script or a description that is not as it was goes to the `earlier` folder,
    in case a person has edited it since."""
    note = root / FOLDER
    if is_unfinished(root):
        try:
            plan = json.loads((note / PLAN).read_text(encoding="utf-8"))
            moves = [(_inside(root, a), _inside(root, b)) for a, b in plan["moves"]]
            changed = [_inside(root, name) for name in plan["changed"]]
            made = [_inside(root, name) for name in plan["made"]]
        except (ValueError, KeyError, TypeError) as e:
            raise ComicError(
                f"a change to this comic was cut off, and {note / PLAN} cannot be read to undo it "
                f"({e}). Move the {FOLDER} folder away to open the comic as it is"
            ) from None
        for source, target in reversed(moves):
            if target.exists() and not source.exists():
                target.rename(source)
        for number, path in enumerate(changed):
            was = (note / f"{number}.was").read_bytes()
            if path.is_file():
                if path.read_bytes() == was:
                    continue
                if keep and path.suffix == ".yml":
                    take_out(root, [path])
            _write(path, was)
        for folder in made:
            with suppress(OSError):  # something else is in it now
                folder.rmdir()
        (note / PLAN).unlink()
    if note.is_dir():
        shutil.rmtree(note, ignore_errors=True)


def _note(root: Path, moves: list[tuple[Path, Path]], changed: list[Path]) -> None:
    note = root / FOLDER
    note.mkdir()
    for number, path in enumerate(changed):
        _write(note / f"{number}.was", path.read_bytes())
    inside = lambda path: path.relative_to(root).as_posix()  # noqa: E731
    made = {target.parent for _, target in moves if not target.parent.exists()}
    plan = {
        "moves": [[inside(a), inside(b)] for a, b in moves],
        "changed": [inside(p) for p in changed],
        "made": sorted(inside(p) for p in made),
    }
    _write(note / PLAN, json.dumps(plan, indent=2).encode())


def _write(path: Path, data: bytes) -> None:
    """Whole or not at all, and on the disk itself before anything that depends on it."""
    draft = path.with_name(f".{path.name}.new")
    with draft.open("wb") as out:
        out.write(data)
        out.flush()
        os.fsync(out.fileno())
    os.replace(draft, path)


def _inside(root: Path, name: str) -> Path:
    """A path from the plan. A comic can come from somebody else, and so can its plan."""
    path = root / name
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"{name} is outside the comic")
    return path
