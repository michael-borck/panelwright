"""Characters and things: what they look like in words, and the pictures that hold them steady."""

from __future__ import annotations

import random
import re
from dataclasses import dataclass
from pathlib import Path

from .checks import ComicError, Problems, read_yaml
from .edit import name_look, set_values
from .script import load_script
from .unfinished import FOLDER, all_or_nothing

BASE = "base"  # the first picture of a character. The views are made from it
VIEWS = {
    "front": "full figure, standing, seen straight from the front",
    "3q": "full figure, standing, turned three-quarters to one side",
    "profile": "full figure, standing, seen exactly from the side",
    "back": "full figure, standing, seen from behind",
    "face": "a close portrait seen from the front, the head and shoulders filling the whole picture",
}
THING_VIEWS = {
    "side": "the whole object, seen exactly from the side",
    "back": "the whole object, seen from behind",
    "top": "the whole object, seen from straight above",
}
FOLDERS = {"character": "characters", "thing": "things"}


@dataclass(frozen=True)
class Look:
    """One character in one set of clothes or at one age, or one thing in one state."""

    name: str
    look: str | None
    description: str
    seed: int | None
    model: str | None
    folder: Path  # where its pictures are
    candidates: Path
    kind: str = "character"  # or "thing"
    source: Path | None = None  # another look's first picture, which this look's is made from

    @property
    def label(self) -> str:
        return f"{self.name}, {self.look}" if self.look else self.name

    @property
    def views(self) -> dict[str, str]:
        return VIEWS if self.kind == "character" else THING_VIEWS

    def picture(self, view: str) -> Path:
        return self.folder / (f"{BASE}.png" if view == BASE else f"ref_{view}.png")

    def best(self, view: str | None) -> tuple[str, Path] | None:
        """The picture for a view, or the nearest thing to it that has been made.

        A character's base comes last: it often has scenery, which then turns up in the panels.
        A thing's base comes first, as it shows the thing best and most need no other."""
        rest = ("front", *VIEWS, BASE) if self.kind == "character" else (BASE, *THING_VIEWS)
        for option in (view, *rest):
            if option and self.picture(option).is_file():
                return option, self.picture(option)
        return None


def load_look(root: Path, name: str, look: str | None, kind: str = "character") -> Look:
    folder = root / FOLDERS[kind] / name
    path = folder / f"{kind}.yml"
    if not path.is_file():
        raise ComicError(f"there is no {kind} '{name}'. Write its description in {path}")
    problems = Problems(path)
    shared = {"description", "seed", "model", "notes"}
    data = problems.mapping(read_yaml(path), shared | {"looks"}, "")
    looks = data.get("looks") or {}
    if not isinstance(looks, dict):
        problems.add("looks", "expected a name and a description for each")
        looks = {}
    for key, value in looks.items():
        problems.mapping(value, shared | {"from"}, f"looks, {key}")
        if isinstance(value, dict) and "from" in value and value["from"] not in looks:
            problems.add(f"looks, {key}, from", f"there is no look '{value['from']}'")
    problems.stop_if_any()

    if look is None and len(looks) == 1:
        look = next(iter(looks))
    if looks and look not in looks:
        said = f"has no look '{look}'" if look else "has several looks, so say which"
        raise ComicError(f"{name} {said}: {', '.join(map(str, looks))}")
    if look and not looks:
        raise ComicError(f"{name} has no looks in {path}, but '{look}' was asked for")
    chosen = looks.get(look, {})
    parts = (data.get("description"), chosen.get("description"))
    description = ", ".join(str(p).strip().rstrip(".,") for p in parts if p)
    if not description:
        problems.add("", "has no description")
    seed = chosen.get("seed", data.get("seed"))
    if seed is not None and (not isinstance(seed, int) or isinstance(seed, bool) or seed < 0):
        problems.add("seed", f"expected a whole number, found {seed!r}")
    problems.stop_if_any()
    return Look(
        name=name,
        look=look,
        description=description,
        seed=seed,
        model=chosen.get("model", data.get("model")),
        folder=folder / look if look else folder,
        candidates=folder / "candidates" / (look or ""),
        kind=kind,
        source=folder / str(chosen["from"]) / f"{BASE}.png" if chosen.get("from") else None,
    )


def add_cast(root: Path, kind: str, name: str, description: str) -> None:
    """Start a character or a thing from a description of what can be seen."""
    if kind not in FOLDERS:
        raise ComicError(f"unknown kind '{kind}'")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ComicError("a name may have only letters, digits, - and _")
    if not description.strip():
        raise ComicError("describe it in a few words first")
    folder = root / FOLDERS[kind] / name
    if folder.exists():
        raise ComicError(f"there is already a {kind} called '{name}'")
    folder.mkdir(parents=True)
    path = folder / f"{kind}.yml"
    path.write_text("# Written by the app. Edit it here or there.\n", encoding="utf-8")
    values = {"description": description.strip(), "seed": random.randrange(1, 100_000)}
    set_values(path, values, read_yaml)


def add_look(
    root: Path,
    kind: str,
    name: str,
    look: str,
    description: str,
    first: str = "",
    alike: bool = True,
) -> None:
    """Give somebody another set of clothes, or a thing another state.

    With the second look, what there was becomes a look as well, called `first`. Its pictures move
    to a folder of their own, and the panels that had no look to name are given that one.

    `alike` makes its first picture from the first look's, so that they match. Without it the words
    alone decide, for something too different to start from there."""
    from .pictures import repoint  # which needs this module

    _known(root, kind, name)
    folder = root / FOLDERS[kind] / name
    path = folder / f"{kind}.yml"
    data = read_yaml(path)
    looks = data.get("looks") or {}
    for new in (look, *([] if looks else [first])):
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", new) or new in (BASE, "candidates"):
            raise ComicError("give each look a short name, such as finished or in-pieces")
        if new in VIEWS or new in THING_VIEWS:
            raise ComicError(f"'{new}' is the name of a view. Choose another")
    if look in looks or look == first:
        raise ComicError(f"{name} already has a look called '{look}'")
    if not description.strip():
        raise ComicError("describe it in a few words first")
    if looks:
        source = next(iter(looks))
        values = {"description": description.strip(), **({"from": source} if alike else {})}
        set_values(path, {look: values}, read_yaml, ("looks",))
        return
    scripts = sorted((root / "issues").glob("[!.]*/script.yml"))
    for script in scripts:
        load_script(script)  # before anything moves, so that all of it can be done
    inside = f"{FOLDERS[kind]}/{name}"
    files, moves = [], {}  # what moves on the disk, and the same as the records name it
    views = (BASE, *(f"ref_{v}" for v in (VIEWS if kind == "character" else THING_VIEWS)))
    for view in views:
        bare = view.removeprefix("ref_")
        for end in (".png", ".json"):
            files.append((folder / f"{view}{end}", folder / first / f"{view}{end}"))
        files.append((folder / "candidates" / bare, folder / "candidates" / first / bare))
        moves[f"{inside}/{view}.png"] = f"{inside}/{first}/{view}.png"
        moves[f"{inside}/candidates/{bare}/"] = f"{inside}/candidates/{first}/{bare}/"
    files = [(source, target) for source, target in files if source.exists()]

    def records() -> list[Path]:
        every = [p for p in root.rglob("[!.]*.json") if not {"earlier", FOLDER} & {*p.parts}]
        return [p for p in every if f'"{inside}/' in p.read_text(encoding="utf-8", errors="ignore")]

    was = str(data.get("description") or "").strip()
    # All of it goes to the first look. "Tall, with five shelves" is not true of a heap of planks.
    both = {
        first: {"description": was},
        look: {"description": description.strip(), **({"from": first} if alike else {})},
    }
    with all_or_nothing(root, files, [path, *scripts, *records()]):
        repoint(records(), moves)
        set_values(path, {"description": None, "looks": both}, read_yaml)
        for script in scripts:
            name_look(script, FOLDERS[kind], name, first, load_script)


def _known(root: Path, kind: str, name: str) -> None:
    if kind not in FOLDERS or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
        raise ComicError(f"unknown {kind} '{name}'")
    if not (root / FOLDERS[kind] / name / f"{kind}.yml").is_file():
        raise ComicError(f"there is no {kind} '{name}'")
