"""Characters: what they look like in words, and the reference pictures that hold them steady."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .checks import ComicError, Problems, read_yaml

BASE = "base"  # the first picture of a character. The views are made from it
VIEWS = {
    "front": "full figure, standing, seen straight from the front",
    "3q": "full figure, standing, turned three-quarters to one side",
    "profile": "full figure, standing, seen exactly from the side",
    "back": "full figure, standing, seen from behind",
    "face": "a close portrait seen from the front, the head and shoulders filling the whole picture",
}


@dataclass(frozen=True)
class Look:
    """One character in one set of clothes, or at one age."""

    name: str
    look: str | None
    description: str
    seed: int | None
    model: str | None
    folder: Path  # where its pictures are

    @property
    def label(self) -> str:
        return f"{self.name}, {self.look}" if self.look else self.name

    def picture(self, view: str) -> Path:
        return self.folder / (f"{BASE}.png" if view == BASE else f"ref_{view}.png")

    def best(self, view: str | None) -> tuple[str, Path] | None:
        """The picture for a view, or the nearest thing to it that has been made.

        The base comes last: it often has scenery, which then turns up in the panels."""
        for option in (view, "front", *VIEWS, BASE):
            if option and self.picture(option).is_file():
                return option, self.picture(option)
        return None


def load_look(root: Path, name: str, look: str | None) -> Look:
    folder = root / "characters" / name
    path = folder / "character.yml"
    if not path.is_file():
        raise ComicError(f"there is no character '{name}'. Describe them in {path}")
    problems = Problems(path)
    shared = {"description", "seed", "model", "notes"}
    data = problems.mapping(read_yaml(path), shared | {"looks"}, "")
    looks = data.get("looks") or {}
    if not isinstance(looks, dict):
        problems.add("looks", "expected a name and a description for each")
        looks = {}
    for key, value in looks.items():
        problems.mapping(value, shared, f"looks, {key}")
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
    )
