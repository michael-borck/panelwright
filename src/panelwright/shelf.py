"""The comics on this computer: which were open lately, where new ones go, and finding others.

Kept in the person's home folder. Taking a comic off the list never touches the comic."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import helper
from .characters import FOLDERS
from .checks import ComicError
from .pictures import as_candidate
from .project import create_project
from .story import slug

MOST = 24


def comic_id(root: Path) -> str:
    """A short name for a comic's folder, for the page to say which comic it means."""
    return hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]


def place() -> Path:
    own = helper.place()
    return own.with_name(f"{own.stem}-comics.yaml")


@dataclass
class Shelf:
    folder: Path = field(default_factory=lambda: Path.home() / "Documents" / "Panelwright")
    recent: list[Path] = field(default_factory=list)  # the latest first


def load_shelf() -> Shelf:
    shelf = Shelf()
    try:
        data = yaml.safe_load(place().read_text(encoding="utf-8"))
        if isinstance(data.get("folder"), str) and Path(data["folder"]).is_absolute():
            shelf.folder = Path(data["folder"])
        shelf.recent = [Path(p) for p in data.get("recent") or [] if isinstance(p, str)]
    except (OSError, yaml.YAMLError, AttributeError, TypeError):
        pass  # as if new
    return shelf


def save_shelf(shelf: Shelf) -> None:
    data = {"folder": str(shelf.folder), "recent": [str(p) for p in shelf.recent[:MOST]]}
    note = "# The comics Panelwright opened lately, and where new ones go. Written by the app.\n"
    text = note + yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    draft = place().with_name(f"{place().name}.new")
    draft.write_text(text, encoding="utf-8")
    os.replace(draft, place())


def remember(root: Path) -> None:
    shelf, root = load_shelf(), root.resolve()
    shelf.recent = [root, *(p for p in shelf.recent if p != root)]
    save_shelf(shelf)


def find(name: str) -> Path:
    for root in load_shelf().recent:
        if comic_id(root) == name:
            return root
    raise ComicError("that comic is not on the list any more")


def forget(name: str) -> None:
    shelf, gone = load_shelf(), find(name)
    shelf.recent = [p for p in shelf.recent if p != gone]
    save_shelf(shelf)


def is_comic(folder: Path) -> bool:
    try:
        return (folder / "style.yml").is_file()
    except OSError:
        return False


def about(root: Path) -> dict:
    """Enough to know a comic by. One that is damaged or on a missing disk is still listed."""
    found = {"id": comic_id(root), "title": root.name, "where": short(root), "issues": 0}
    found |= {"missing": not is_comic(root), "cover": False}
    if found["missing"]:
        return found
    scripts = _scripts(root)
    found["issues"] = len(scripts)
    for path in scripts[:1]:
        try:
            title = yaml.safe_load(path.read_text(encoding="utf-8")).get("title")
            found["title"] = str(title or root.name)
        except (OSError, ValueError, yaml.YAMLError, AttributeError):
            pass
    found["cover"] = cover(root) is not None
    return found


def cover(root: Path) -> Path | None:
    """The cover's picture, or else the first there is."""
    for script in _scripts(root):
        made = sorted((script.parent / "panels").glob("[!.]*.png"))
        if made:
            return next((p for p in made if p.stem == "cover"), made[0])
    return None


def _scripts(root: Path) -> list[Path]:
    return sorted((root / "issues").glob("[!.]*/script.yml"))


def short(path: Path) -> str:
    """With ~ for the home folder, as people know it."""
    try:
        return str(Path("~") / path.relative_to(Path.home()))
    except ValueError:
        return str(path)


def new_comic(title: str, size: str, art: str) -> tuple[Path, Path]:
    """Start a comic in a folder of its own. Returns the folder and its first script."""
    name = slug(title)[:60].strip("-")
    if not name:
        raise ComicError("give it a title with some letters in it")
    parent = load_shelf().folder
    root, n = parent / name, 2
    while root.exists():
        root, n = parent / f"{name}-{n}", n + 1
    try:
        return root, create_project(root, size, name, art)
    except OSError as e:
        raise ComicError(f"could not start a comic in {short(parent)}: {e.strerror}") from None


# The example. People work on a copy, so there is always a fresh one to be had.

EXAMPLE = "the-kettle-example"
LEFT_OUT = ("candidates", "earlier", "book", "pages", ".git*", "._*", ".DS_Store")


def example() -> Path | None:
    """The one that comes with Panelwright: inside the package, or beside it in a checkout."""
    here = Path(__file__).resolve()
    return next(
        (p for p in (here.parent / "example", here.parents[2] / "example") if is_comic(p)), None
    )


def example_copy() -> Path | None:
    """The copy made last."""
    kept = load_shelf()
    copies = [p for p in kept.recent if re.fullmatch(rf"{EXAMPLE}(-\d+)?", p.name)]
    return next((p for p in [*copies, kept.folder / EXAMPLE] if is_comic(p)), None)


def copy_example() -> Path:
    source = example()
    if source is None:
        raise ComicError("the example did not come with this copy of Panelwright")
    parent = load_shelf().folder
    root, n = parent / EXAMPLE, 2
    while root.exists():
        root, n = parent / f"{EXAMPLE}-{n}", n + 1
    draft = root.with_name(f".{root.name}.new")
    try:
        shutil.rmtree(draft, ignore_errors=True)  # from a time it was cut short
        shutil.copytree(source, draft, ignore=shutil.ignore_patterns(*LEFT_OUT))
        (draft / ".gitignore").write_text("candidates/\nearlier/\n", encoding="utf-8")
        for picture in _pictures(draft):
            as_candidate(*picture)  # so that each can be changed, and gone back to
        draft.rename(root)
    except OSError as e:
        shutil.rmtree(draft, ignore_errors=True)
        raise ComicError(f"could not copy the example to {short(parent)}: {e.strerror}") from None
    return root


def _pictures(root: Path) -> list[tuple[Path, Path]]:
    """Each picture in use, with the folder its candidates go in."""
    found = []
    for path in sorted(root.glob("issues/*/panels/*.png")):
        found.append((path.parent.parent / "candidates" / path.stem, path))
    for group in FOLDERS.values():
        for member in sorted(p for p in (root / group).glob("*") if p.is_dir()):
            for path in sorted([*member.glob("*.png"), *member.glob("*/*.png")]):
                look = path.parent.relative_to(member)
                view = path.stem.removeprefix("ref_")
                found.append((member / "candidates" / look / view, path))
    return found


def whole(path: str | None) -> Path:
    if not path or not Path(path).is_absolute():
        raise ComicError("that is not a whole path")
    return Path(path)


# Choosing a folder. A web page cannot be told where a folder is, so the app shows them itself.


def look_in(asked: str | None) -> dict:
    folder = whole(asked) if asked else load_shelf().folder
    while not asked and not folder.is_dir():
        folder = folder.parent
    try:
        inside = sorted(
            (p for p in folder.iterdir() if not p.name.startswith(".") and _is_folder(p)),
            key=lambda p: p.name.lower(),
        )
    except OSError as e:
        raise ComicError(f"{short(folder)} cannot be opened: {e.strerror}") from None
    return {
        "path": str(folder),
        "shown": short(folder),
        "parent": str(folder.parent) if folder.parent != folder else None,
        "comic": is_comic(folder),
        "folders": [{"name": p.name, "path": str(p), "comic": is_comic(p)} for p in inside],
        "places": [{"name": n, "path": str(p)} for n, p in _places()],
    }


def _is_folder(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _places() -> list[tuple[str, Path]]:
    home = Path.home()
    found = [("Home", home), ("Documents", home / "Documents"), ("Desktop", home / "Desktop")]
    if sys.platform == "darwin":
        found.append(("Disks", Path("/Volumes")))
    elif sys.platform == "win32":
        found += [(f"{d}:", Path(f"{d}:/")) for d in "CDEFGH"]
    return [(n, p) for n, p in found if _is_folder(p)]


def set_folder(path: str) -> None:
    folder = Path(path)
    if not folder.is_absolute() or not folder.is_dir():
        raise ComicError("that folder is not there")
    if is_comic(folder):
        raise ComicError("that folder is a comic. Choose the one it is in")
    shelf = load_shelf()
    shelf.folder = folder
    save_shelf(shelf)
