"""What a script holds: pages, rows, panels and words."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field


@dataclass
class Words:
    """A caption or a balloon."""

    text: str
    kind: str  # "caption" or one of BALLOONS
    style: str  # a name under `lettering` in style.yml
    at: str | tuple[float, float]  # an anchor, or the middle of the box
    width: float | None = None  # how much of the panel's width to take
    size: float | None = None  # points, in place of its lettering style's
    tail: tuple[float, float] | None = None
    who: str | None = None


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
class Page:
    number: int
    rows: list[Row]
    layout: str = ""  # the named layout it was written with, if any

    def panels(self) -> Iterator[Panel]:
        """The panels that hold a picture, in reading order."""
        return _leaves(self.rows)


@dataclass
class Script:
    title: str
    pages: list[Page]


def _leaves(rows: list[Row]) -> Iterator[Panel]:
    for row in rows:
        for panel in row.panels:
            if panel.rows:
                yield from _leaves(panel.rows)
            else:
                yield panel
