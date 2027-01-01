"""Reading and checking the script of an issue."""

from __future__ import annotations

import re
from pathlib import Path

from .checks import Problems, read_yaml
from .model import Character, Matter, Page, Panel, Row, Script, Words
from .presets import PRESETS, apply_preset

ANCHORS = {
    f"{v}-{h}" if h else v: (x, y)
    for v, y in (("top", 0.0), ("middle", 0.5), ("bottom", 1.0))
    for h, x in (("left", 0.0), ("", 0.5), ("right", 1.0))
}
COVER, BACK = 0, -1  # their page numbers, as the story starts at 1
MATTER = {"cover": COVER, "back": BACK}
BALLOONS = ("speech", "thought", "whisper", "shout")
TILT = 8.0  # degrees that a sound effect climbs, unless it says otherwise


def load_script(path: Path) -> Script:
    data = read_yaml(path)
    problems = Problems(path)
    known = {"title", "tagline", "author", "cover", "pages", "back"}
    data = problems.mapping(data, known, "")
    title, tagline, author = (
        _text(data.get(key), key, problems) for key in ("title", "tagline", "author")
    )
    pages = [
        _page(p, n, problems)
        for n, p in enumerate(problems.items(data.get("pages"), "pages"), start=1)
    ]
    script = Script(title, pages, tagline=tagline, author=author)
    if "cover" in data:
        words = Matter("cover", "top", title, tagline, author)
        script.cover = _matter(data["cover"], words, problems)
    if "back" in data:
        script.back = _matter(data["back"], Matter("back", "bottom"), problems)
    places: dict[str, str] = {}
    for panel in (panel for page in script.book for panel in page.panels()):
        # Compared without case, because many disks see Boat.png and boat.png as one file.
        first = places.setdefault(panel.id.lower(), panel.position)
        if first != panel.position:
            problems.add(panel.position, f"the name '{panel.id}' is already used by {first}")
    if not pages:
        problems.add("", "the script has no pages")
    problems.stop_if_any()
    return script


def _matter(data, words: Matter, problems: Problems) -> Page:
    """A cover or a back page: one picture that fills the page, and the book's own words."""
    where = words.kind
    own = {"at"} if where == "cover" else {"at", "text", "credits", "ai"}
    drawn = {"scene", "characters", "things", "picture", "focus", "refs"}
    data = problems.mapping({} if data is None else data, own | drawn, where)
    at = data.get("at", words.at)
    if at in ("top", "middle", "bottom"):
        words.at = at
    else:
        problems.add(where, f"unknown place {at!r} (known: top, middle, bottom)")
    words.text = _text(data.get("text"), f"{where}, text", problems)
    words.ai = _text(data.get("ai"), f"{where}, ai", problems)
    for n, line in enumerate(problems.items(data.get("credits"), f"{where}, credits"), 1):
        words.credits.append(_text(line, f"{where}, credit {n}", problems))
    panel = _panel({k: v for k, v in data.items() if k in drawn}, where, problems)
    panel.id = panel.position = where
    return Page(MATTER[where], [Row([panel])], matter=words)


def _page(data, number: int, problems: Problems) -> Page:
    where = f"page {number}"
    data = problems.mapping(data, {"rows", "layout", "panels"}, where)
    rows: list[Row] = []
    if "layout" in data:
        if "rows" in data:
            problems.add(where, "has both `layout` and `rows`. Use one")
        panels = []
        for n, p in enumerate(problems.items(data.get("panels"), f"{where}, panels"), 1):
            spot = f"{where}, panel {n}"
            if isinstance(p, dict) and "width" in p:
                problems.add(spot, "`width` does nothing here, because the layout sets it")
            panels.append(_panel(p, spot, problems))
        name = data["layout"]
        if not isinstance(name, str) or name not in PRESETS:
            problems.add(where, f"unknown layout {name!r} (known: {', '.join(PRESETS)})")
        else:
            least, most, _ = PRESETS[name]
            if len(panels) < least or (most and len(panels) > most):
                if least == most:
                    wanted = str(least)
                else:
                    wanted = f"{least} to {most}" if most else f"{least} or more"
                problems.add(where, f"layout '{name}' takes {wanted} panels, found {len(panels)}")
            else:
                rows = apply_preset(name, panels)
    elif "panels" in data:
        problems.add(where, "`panels` on a page needs a `layout`. Without one, use `rows`")
    else:
        rows = _rows(data.get("rows"), where, problems)
    page = Page(number, rows, str(data.get("layout") or ""))
    for n, panel in enumerate(page.panels(), start=1):
        panel.position = f"p{number:02d}-{n:02d}"
        panel.id = panel.id or panel.position
    return page


def _rows(data, where: str, problems: Problems) -> list[Row]:
    rows = []
    for n, r in enumerate(problems.items(data, f"{where}, rows"), start=1):
        spot = f"{where}, row {n}"
        r = problems.mapping(r, {"height", "panels"}, spot)
        panels = [
            _panel(p, f"{spot}, panel {m}", problems)
            for m, p in enumerate(problems.items(r.get("panels"), f"{spot}, panels"), start=1)
        ]
        if not panels:
            problems.add(spot, "has no panels")
        rows.append(Row(panels, problems.number(r.get("height", 1), f"{spot}, height", 1.0)))
    if not rows:
        problems.add(where, "has no rows")
    return rows


def _panel(data, where: str, problems: Problems) -> Panel:
    known = {
        "name", "width", "scene", "characters", "things", "captions", "balloons", "effects", "picture", "focus",
        "refs", "rows",
    }  # fmt: skip
    data = problems.mapping(data, known, where)
    panel = Panel(
        width=problems.number(data.get("width", 1), f"{where}, width", 1.0),
        scene=_text(data.get("scene", ""), f"{where}, scene", problems),
    )
    for n, w in enumerate(problems.items(data.get("captions"), f"{where}, captions"), 1):
        panel.words.append(_caption(w, f"{where}, caption {n}", problems))
    for n, w in enumerate(problems.items(data.get("balloons"), f"{where}, balloons"), 1):
        panel.words.append(_balloon(w, f"{where}, balloon {n}", problems))
    for n, w in enumerate(problems.items(data.get("effects"), f"{where}, effects"), 1):
        panel.words.append(_effect(w, f"{where}, effect {n}", problems))
    if "rows" in data:
        for key in ("name", "scene", "characters", "things", "picture", "focus", "refs"):
            if key in data:
                problems.add(where, f"holds rows, so it cannot also have `{key}`")
        panel.rows = _rows(data["rows"], where, problems)
        return panel
    if "name" in data:
        name = data["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", name):
            problems.add(where, f"name {name!r} may have only letters, digits, - and _")
        elif re.fullmatch(r"p\d+-\d+", name, re.IGNORECASE):
            problems.add(where, f"name '{name}' looks like a position. Use words")
        else:
            panel.id = name
    for n, ref in enumerate(problems.items(data.get("refs"), f"{where}, refs"), 1):
        panel.refs.append(_text(ref, f"{where}, ref {n}", problems))
    panel.characters = _cast(data.get("characters"), f"{where}, character", problems)
    panel.things = _cast(data.get("things"), f"{where}, thing", problems)
    if data.get("picture") is not None:
        panel.picture = _text(data["picture"], f"{where}, picture", problems)
    if "focus" in data:
        panel.focus = problems.point(data["focus"], f"{where}, focus") or panel.focus
    return panel


def _cast(data, where: str, problems: Problems) -> list[Character]:
    """Characters or things: a name alone, or with a look and a view."""
    cast = []
    for n, c in enumerate(problems.items(data, f"{where}s"), start=1):
        spot = f"{where} {n}"
        c = (
            {"name": c}
            if isinstance(c, str)
            else problems.mapping(c, {"name", "look", "view"}, spot)
        )
        if not c.get("name"):
            problems.add(spot, "has no name")
        cast.append(Character(str(c.get("name")), c.get("look"), c.get("view")))
    return cast


def _text(value, where: str, problems: Problems) -> str:
    if isinstance(value, (dict, list)):
        # `- Quiet: eyes` is a mapping to YAML, which is seldom what was meant.
        problems.add(where, "expected words. If they contain a colon, put quotes round them")
        return ""
    return "" if value is None else str(value).strip()


def _caption(data, where: str, problems: Problems) -> Words:
    if isinstance(data, dict) and "text" in data:
        data = problems.mapping(data, {"text", "style", "at", "width", "size"}, where)
    else:
        data = {"text": data}
    return _words(data, "caption", "caption", "top-left", where, problems)


def _balloon(data, where: str, problems: Problems) -> Words:
    if isinstance(data, dict) and "text" in data:
        known = {"text", "style", "at", "width", "size", "kind", "tail", "who"}
        data = problems.mapping(data, known, where)
    else:
        data = {"text": data}
    kind = data.get("kind", "speech")
    if kind not in BALLOONS:
        problems.add(where, f"unknown kind {kind!r} (known: {', '.join(BALLOONS)})")
    words = _words(data, str(kind), "balloon", "top-right", where, problems)
    if "tail" in data:
        words.tail = problems.point(data["tail"], f"{where}, tail")
    words.who = data.get("who")
    return words


def _effect(data, where: str, problems: Problems) -> Words:
    if isinstance(data, dict) and "text" in data:
        data = problems.mapping(data, {"text", "style", "at", "size", "tilt"}, where)
    else:
        data = {"text": data}
    words = _words(data, "effect", "effect", "middle", where, problems)
    tilt = data.get("tilt", TILT)
    if isinstance(tilt, (int, float)) and not isinstance(tilt, bool) and -90 <= tilt <= 90:
        words.tilt = float(tilt)
    else:
        problems.add(where, f"`tilt` is from -90 to 90 degrees, found {tilt!r}")
    return words


def _words(data: dict, kind: str, style: str, at: str, where: str, problems: Problems) -> Words:
    text = _text(data["text"], where, problems)
    if not text and not isinstance(data["text"], (dict, list)):
        problems.add(where, "has no words")
    spot = data.get("at", at)
    if isinstance(spot, list):
        spot = problems.point(spot, f"{where}, at") or at
    elif not isinstance(spot, str) or spot not in ANCHORS:
        problems.add(where, f"unknown place {spot!r} (known: {', '.join(ANCHORS)}, or [x, y])")
        spot = at
    width = data.get("width")
    if width is not None:
        width = problems.number(width, f"{where}, width", 1.0)
        if width > 1:
            problems.add(where, "`width` is a share of the panel, so 1 is the most")
    size = data.get("size")
    if size is not None:
        size = problems.number(size, f"{where}, size", 8.0)
    return Words(text, kind, str(data.get("style", style)), spot, width, size)
