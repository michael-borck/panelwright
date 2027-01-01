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
from .model import WORD_LISTS, Page, Panel, Script, Words
from .project import Style
from .script import BALLOONS, TILT

Point = tuple[float, float]
STILL = 0.05  # mm: less than this is not a move
NEW = {"captions": "New words", "balloons": "New words", "effects": "Bang!"}
# What words have when a script does not say, as in script.py
USUAL = {
    "captions": {"at": "top-left"},
    "balloons": {"at": "top-right", "kind": "speech"},
    "effects": {"at": "middle", "tilt": TILT},
}
MOST = {"effects": 300}  # points. Other words may be up to 72


@dataclass(frozen=True)
class Spot:
    """Which words: the panel's position, or g1 for the first group of panels, then its list."""

    holder: str
    list: str  # one of WORD_LISTS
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
    for key in WORD_LISTS:
        words = [w for w in panel.words if w.list == key]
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
                "kind": box.words.kind,
                "size": box.size,
                "sized": box.words.size is not None,
                "tilt": box.words.tilt,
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


def change_words(
    path: Path, script: Script, style: Style, number: int, spot: Spot, what: str, to: Point | None,
    value: float | None, text: str, check: Callable[[Path], object],
) -> None:  # fmt: skip
    """Change words where they are on the page.

    `move` puts them somewhere, and `auto` lets them find their own place. `tail` aims a balloon's
    tail, and `no-tail` takes it away. `width` is a share of the page. `size` is in points, or
    nothing for the lettering style's own. `kind` is the shape of a balloon, and `tilt` is how many
    degrees a sound effect climbs. `text` and `remove` are what they say."""
    page = _page(script, number)
    placed = lay_out(page, style.size, style.margin, style.gutter)
    holders, (before, _) = _holders(placed), _boxes(placed, style)
    box = before.get(spot)
    if box is None:
        raise ComicError("those words are not on the page any more")
    if what in ("move", "tail") and to is None:
        raise ComicError("say where to")
    point = to and (to[0] * style.size[0], to[1] * style.size[1])
    words, holder = box.words, holders[spot.holder]
    balloon, effect = spot.list == "balloons", spot.list == "effects"

    def within(middle: Point, holder: str) -> Point:
        room = holders[holder].rect.inset(GAP)
        return _share((middle[0] - room.x) / room.w), _share((middle[1] - room.y) / room.h)

    mine: dict | None
    if what == "move":
        mine = {"at": within(point, spot.holder)}
    elif what == "auto":
        mine = {"at": None}
    elif what == "tail" and balloon:
        rect = holder.rect
        mine = {
            "tail": (_share((point[0] - rect.x) / rect.w), _share((point[1] - rect.y) / rect.h))
        }
    elif what == "no-tail" and balloon:
        mine = {"tail": None}
    elif what == "width" and value is not None:
        wider = _enlarge if effect else _widen
        mine = wider(box, spot, value * style.size[0], placed, style)
        mine["at"] = within(mine["at"], spot.holder)
    elif what == "size":
        most = MOST.get(spot.list, 72)
        if value is not None and not style.min_size <= value <= most:
            raise ComicError(f"a size from {style.min_size:g} to {most} points")
        mine = {"size": value}
    elif what == "tilt" and effect and value is not None and -90 <= value <= 90:
        mine = {"tilt": None if value == TILT else round(value, 1)}
    elif what == "kind" and balloon and text in BALLOONS:
        mine = {"kind": None if text == "speech" else text}
    elif what == "text" and text.strip():
        mine = {"text": text.strip()}
    elif what == "remove":
        mine = None
        holder.panel.words[:] = [w for w in holder.panel.words if w is not words]
    else:
        raise ComicError(f"that cannot be done here ('{what}')")
    for key, new in (mine or {}).items():
        if new is None:  # as in script.py
            new = USUAL[spot.list].get(key)
        setattr(words, key, new)

    # Words that share a corner make room for each other. Hold the others where the person sees
    # them, or changing one would make another jump. The one removed goes last, as it renumbers.
    held = [(spot, mine)] if mine is not None else []
    after = {id(b.words): b for b in set_words(placed, style)[0]}
    for other, was in before.items():
        now = after.get(id(was.words))
        if other != spot and now:
            if abs(now.rect.x - was.rect.x) + abs(now.rect.y - was.rect.y) > STILL:
                held.append((other, {"at": within(was.rect.at(0.5, 0.5), other.holder)}))
    if mine is None:
        held.append((spot, None))
    place_words(path, number, [(s.holder, s.list, s.index, c) for s, c in held], check)


def _widen(box: Box, spot: Spot, wide: float, placed: list[Placed], style: Style) -> dict:
    """The width that comes nearest without making the letters smaller, with the top left corner
    staying put. The place is the middle, in millimetres."""
    words, room = box.words, _holders(placed)[spot.holder].rect.inset(GAP)
    share = max(0.05, min(wide / room.w, 1.0))
    while True:
        words.width = round(share, 3)
        now = _boxes(placed, style)[0].get(spot)
        if (now and now.size >= box.size) or share >= 1:
            break
        share = min(share + 0.02, 1.0)
    rect = now.rect if now else box.rect
    return {
        "width": words.width,
        "at": (box.rect.x + rect.w / 2, box.rect.y + rect.h / 2),
    }


def _enlarge(box: Box, spot: Spot, wide: float, placed: list[Placed], style: Style) -> dict:
    """A sound effect has no width of its own, so its letters change size, as far as the panel
    allows. The top left corner stays put, as in `_widen`."""
    words, most = box.words, MOST[spot.list]
    words.size = max(style.min_size, min(round(box.size * wide / box.rect.w * 2) / 2, most))
    now = _boxes(placed, style)[0].get(spot) or box
    words.size = now.size
    return {
        "size": words.size,
        "at": (box.rect.x + now.rect.w / 2, box.rect.y + now.rect.h / 2),
    }


def add_words(
    path: Path, script: Script, style: Style, number: int, kind: str, to: Point,
    check: Callable[[Path], object],
) -> Spot:  # fmt: skip
    """A new caption, balloon or sound effect, in the panel it was put on."""
    page = _page(script, number)
    placed = lay_out(page, style.size, style.margin, style.gutter)
    x, y = to[0] * style.size[0], to[1] * style.size[1]
    for item in placed:
        r = item.rect
        if not item.panel.rows and r.x <= x <= r.right and r.y <= y <= r.bottom:
            break
    else:
        raise ComicError("put it on a panel")
    if kind not in WORD_LISTS:
        raise ComicError(f"unknown kind of words '{kind}'")
    room, panel = r.inset(GAP), item.panel
    new: dict = {"text": NEW[kind]}
    if kind == "balloons" and len(panel.characters) == 1:
        new = {"who": panel.characters[0].name, **new}
    new["at"] = _share((x - room.x) / room.w), _share((y - room.y) / room.h)
    if kind == "balloons":
        # Towards the middle of the panel, for the person to aim.
        down = min((y - r.y + 22) / r.h, 0.95) if y < r.y + r.h / 2 else (y - r.y - 22) / r.h
        new["tail"] = _share((x - r.x) / r.w), _share(down)
    index = len([w for w in panel.words if w.list == kind])
    place_words(path, number, [(panel.position, kind, index, new)], check)
    return Spot(panel.position, kind, index)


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
