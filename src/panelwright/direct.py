"""Moving words, tails and panel edges on the page itself.

The app's page sends where something was dropped, as shares of the page. What that means for the
script is worked out here, from the same layout and lettering code that draws the page."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .checks import ComicError
from .edit import place_words, share_out
from .layout import Edge, Placed, edges, lay_out
from .lettering import GAP, Box, set_words
from .model import Page, Panel, Script, Words
from .project import Style

Point = tuple[float, float]
STILL = 0.05  # mm: less than this is not a move


@dataclass(frozen=True)
class Spot:
    """Which words: the panel's position, or g1 for the first group of panels, then its list."""

    holder: str
    list: str  # "captions" or "balloons"
    index: int


def _holders(placed: list[Placed]) -> dict[str, Placed]:
    groups, found = 0, {}
    for item in placed:
        if item.panel.rows:
            groups += 1
        found[f"g{groups}" if item.panel.rows else item.panel.position] = item
    return found


def _spots(holder: str, panel: Panel) -> dict[Spot, Words]:
    found = {}
    for key, caption in (("captions", True), ("balloons", False)):
        words = [w for w in panel.words if (w.kind == "caption") is caption]
        found |= {Spot(holder, key, i): w for i, w in enumerate(words)}
    return found


def _boxes(placed: list[Placed], style: Style) -> tuple[dict[Spot, Box], list[str]]:
    boxes, warnings = set_words(placed, style)
    by_words = {id(b.words): b for b in boxes}
    found = {}
    for holder, item in _holders(placed).items():
        for spot, words in _spots(holder, item.panel).items():
            if id(words) in by_words:
                found[spot] = by_words[id(words)]
    return found, warnings


def handles(page: Page, placed: list[Placed], style: Style) -> dict:
    """Everything on a page that can be taken hold of, measured in shares of the page."""
    across, down = style.size
    boxes, warnings = _boxes(placed, style)
    return {
        "words": [
            {
                "holder": spot.holder,
                "list": spot.list,
                "index": spot.index,
                "text": box.words.text,
                "placed": not isinstance(box.words.at, str),
                "rect": [
                    box.rect.x / across,
                    box.rect.y / down,
                    box.rect.w / across,
                    box.rect.h / down,
                ],
                "tip": box.tip and [box.tip[0] / across, box.tip[1] / down],
            }
            for spot, box in boxes.items()
        ],
        "edges": [
            {
                "path": list(e.path),
                "across": e.across,
                "at": e.at / (across if e.across else down),
                "from": e.start / (down if e.across else across),
                "to": e.end / (down if e.across else across),
                "low": e.low / (across if e.across else down),
                "high": e.high / (across if e.across else down),
            }
            for e in edges(page, style.size, style.margin, style.gutter)
        ],
        "warnings": warnings,
    }


def _page(script: Script, number: int) -> Page:
    for page in script.pages:
        if page.number == number:
            return page
    raise ComicError(f"there is no page {number} any more")


def _share(value: float) -> float:
    return round(max(0.0, min(value, 1.0)), 3)


def move_words(
    path: Path, script: Script, style: Style, number: int, spot: Spot, what: str, to: Point | None,
    check: Callable[[Path], object],
) -> None:  # fmt: skip
    """Put words somewhere (`move`), let them find their own place (`auto`), or aim or take away
    a balloon's tail (`tail`, `no-tail`)."""
    page = _page(script, number)
    placed = lay_out(page, style.size, style.margin, style.gutter)
    holders, (before, _) = _holders(placed), _boxes(placed, style)
    box = before.get(spot)
    if box is None:
        raise ComicError("those words are not on the page any more")
    if what in ("move", "tail") and to is None:
        raise ComicError("say where to")
    point = to and (to[0] * style.size[0], to[1] * style.size[1])

    def within(middle: Point, holder: str) -> Point:
        room = holders[holder].rect.inset(GAP)
        return _share((middle[0] - room.x) / room.w), _share((middle[1] - room.y) / room.h)

    changes: dict[Spot, dict] = {}
    if what == "move":
        box.words.at = within(point, spot.holder)
        changes[spot] = {"at": box.words.at}
    elif what == "auto":
        box.words.at = "top-left" if spot.list == "captions" else "top-right"  # as in script.py
        changes[spot] = {"at": None}
    elif what == "tail" and spot.list == "balloons":
        rect = holders[spot.holder].rect
        tail = _share((point[0] - rect.x) / rect.w), _share((point[1] - rect.y) / rect.h)
        changes[spot] = {"tail": tail}
    elif what == "no-tail" and spot.list == "balloons":
        changes[spot] = {"tail": None}
    else:
        raise ComicError(f"unknown change '{what}'")
    # Words that share a corner make room for each other. Hold the others where the person sees
    # them, or moving one would make another jump.
    after, _ = _boxes(placed, style)
    for other, was in before.items():
        now = after.get(other)
        if other != spot and now:
            if abs(now.rect.x - was.rect.x) + abs(now.rect.y - was.rect.y) > STILL:
                changes[other] = {"at": within(was.rect.at(0.5, 0.5), other.holder)}
    place_words(path, number, [(s.holder, s.list, s.index, c) for s, c in changes.items()], check)


def move_edge(
    path: Path, script: Script, style: Style, number: int, along: list[int], to: float,
    check: Callable[[Path], Script],
) -> None:  # fmt: skip
    """Give more of the page to the panels on one side of a gutter, and less to the other."""
    page = _page(script, number)
    found: Edge | None = next(
        (e for e in edges(page, style.size, style.margin, style.gutter) if e.path == tuple(along)),
        None,
    )
    if found is None:
        raise ComicError("that edge is not on the page any more")
    at = to * style.size[0 if found.across else 1]
    at = max(found.low, min(at, found.high))

    def fits(draft: Path) -> None:
        for p in check(draft).pages:
            lay_out(p, style.size, style.margin, style.gutter)

    share_out(path, number, found.path, found.shares(at), fits)
