"""What a script holds: pages, rows, panels and words."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

WORD_LISTS = ("captions", "balloons", "effects")  # as a panel holds them in a script


@dataclass
class Words:
    """A caption, a balloon or a sound effect."""

    text: str
    kind: str  # "caption", "effect" or one of BALLOONS
    style: str  # a name under `lettering` in style.yml
    at: str | tuple[float, float]  # an anchor, or the middle of the box
    width: float | None = None  # how much of the panel's width to take
    size: float | None = None  # points, in place of its lettering style's
    tail: tuple[float, float] | None = None
    who: str | None = None
    tilt: float = 0  # degrees that a sound effect climbs

    @property
    def list(self) -> str:
        """Which of WORD_LISTS it is written in."""
        return {"caption": "captions", "effect": "effects"}.get(self.kind, "balloons")


@dataclass
class Character:
    """A character in a panel, or a thing."""

    name: str
    look: str | None = None
    view: str | None = None


@dataclass
class Panel:
    width: float = 1.0
    scene: str = ""
    characters: list[Character] = field(default_factory=list)
    things: list[Character] = field(default_factory=list)
    words: list[Words] = field(default_factory=list)
    picture: str | None = None
    focus: tuple[float, float] = (0.5, 0.5)
    rows: list[Row] = field(default_factory=list)  # a panel that holds rows has no picture
    refs: list[str] = field(default_factory=list)  # other panels, or pictures in the project
    id: str = ""  # its own name if it has one, otherwise its position
    position: str = ""  # page and number, such as p01-03


@dataclass
class Row:
    panels: list[Panel]
    height: float = 1.0


@dataclass
class Matter:
    """The words of a cover or a back page."""

    kind: str  # "cover" or "back"
    at: str  # top, middle or bottom: where the title goes, or the box on the back
    title: str = ""
    tagline: str = ""
    author: str = ""
    text: str = ""
    credits: list[str] = field(default_factory=list)
    ai: str = ""  # how AI was used


@dataclass
class Page:
    number: int
    rows: list[Row]
    layout: str = ""  # the named layout it was written with, if any
    matter: Matter | None = None  # only on a cover and a back page, which have one picture

    @property
    def name(self) -> str:
        return self.matter.kind if self.matter else f"page-{self.number:02d}"

    def panels(self) -> Iterator[Panel]:
        """The panels that hold a picture, in reading order."""
        return _leaves(self.rows)


@dataclass
class Script:
    title: str
    pages: list[Page]  # of the story
    cover: Page | None = None
    back: Page | None = None
    tagline: str = ""
    author: str = ""

    @property
    def book(self) -> list[Page]:
        """Every page in order, with the cover and the back page."""
        return [p for p in (self.cover, *self.pages, self.back) if p]


def _leaves(rows: list[Row]) -> Iterator[Panel]:
    for row in rows:
        for panel in row.panels:
            if panel.rows:
                yield from _leaves(panel.rows)
            else:
                yield panel
