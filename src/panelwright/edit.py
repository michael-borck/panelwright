"""Changing a project's YAML files for the app, keeping the person's comments and layout.

A file is only replaced by one that loads, so the app cannot leave a comic it cannot open."""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import yaml
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from .checks import ComicError
from .model import Panel, Row
from .presets import apply_preset, arrange, fits
from .project import LETTERING


def new_yaml() -> YAML:
    kept = YAML()
    kept.preserve_quotes = True
    kept.width = 10_000  # leave long lines as they are
    kept.indent(mapping=2, sequence=4, offset=2)
    return kept


def word(text: str) -> str:
    """A name, quoted only if YAML would take it for something else, as it does `yes` and `1984`."""
    try:
        plain = yaml.safe_load(text) == text
    except yaml.YAMLError:
        plain = False
    return text if plain else DoubleQuotedScalarString(text)


def replace_file(path: Path, text: str, check: Callable[[Path], object]) -> None:
    """Put `text` in place of a file once `check` has loaded it without complaint."""
    draft = path.with_name(f".{path.name}.new")
    try:
        draft.write_text(text, encoding="utf-8")
        check(draft)
        os.replace(draft, path)
    except ComicError as e:
        raise ComicError(str(e).replace(str(draft), path.name)) from None
    finally:
        draft.unlink(missing_ok=True)


def _edit(path: Path, change: Callable[[dict], None], check: Callable[[Path], object]) -> None:
    kept = new_yaml()
    try:
        data = kept.load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError) as e:
        raise ComicError(f"{path.name} could not be read\n  {e}") from None
    data = {} if data is None else data
    change(data)
    out = io.StringIO()
    kept.dump(data, out)
    replace_file(path, out.getvalue(), check)


def set_values(
    path: Path, values: dict, check: Callable[[Path], object], under: tuple[str, ...] = ()
) -> None:
    """Set keys in a mapping, or remove those given as None or as no words at all."""

    def change(data: dict) -> None:
        for key in under:
            data = data[key]
        for key, value in values.items():
            if value is None or value == "":
                data.pop(key, None)
            else:
                # Always quoted, so that words such as `yes` and `Quiet: eyes` stay words.
                data[key] = DoubleQuotedScalarString(value) if isinstance(value, str) else value

    _edit(path, change, check)


OWN = ("title", "tagline", "author", "cover", "pages", "back")  # in the order they are written
COVER_KEYS = {"": OWN[:3], "cover": ("at",), "back": ("at", "text", "credits", "ai")}


def set_cover(path: Path, part: str, values: dict | None, check: Callable[[Path], object]) -> None:
    """Change the book's own words, or those of its cover or back page. None removes the page,
    and any values at all make it. What it shows is changed as a panel's scene is."""
    if part not in COVER_KEYS or (not part and values is None):
        raise ComicError(f"unknown part '{part}'")

    def put(data: dict, key: str, value, order: tuple[str, ...]) -> None:
        if not value:
            data.pop(key, None)
            return
        if isinstance(value, str):
            value = word(value) if key == "at" else DoubleQuotedScalarString(value)
        elif isinstance(value, list):
            value = [DoubleQuotedScalarString(v) for v in value]
        if key in data:
            data[key] = value
            return
        after = order[order.index(key) + 1 :]
        place = next((i for i, k in enumerate(data) if k in after), len(data))
        data.insert(place, key, value)

    def change(data: dict) -> None:
        if part and values is None:
            data.pop(part, None)
            return
        if part and not data.get(part):
            data.pop(part, None)
            put(data, part, CommentedMap(at="top" if part == "cover" else "bottom"), OWN)
        for key, value in values.items():
            if key not in COVER_KEYS[part]:
                raise ComicError(f"unknown part '{key}'")
            put(data[part] if part else data, key, value, COVER_KEYS[part] if part else OWN)

    _edit(path, change, check)


def keep_covers(text: str, old: str) -> str:
    """A new script with the cover, back page and credits of the one it replaces."""
    kept = new_yaml()
    new, before = kept.load(text), kept.load(old)
    for key in ("tagline", "author", "cover"):
        if key in before:
            new.insert(list(new).index("pages"), key, before[key])
    if "back" in before:
        new["back"] = before["back"]
    out = io.StringIO()
    kept.dump(new, out)
    return out.getvalue()


def set_lettering(
    path: Path, name: str, values: dict | None, check: Callable[[Path], object]
) -> None:
    """Change how one kind of words looks. None goes back to how Panelwright would draw them."""
    if values is None and name not in LETTERING:
        raise ComicError(f"the style '{name}' is your own, so there is nothing to go back to")

    def change(data: dict) -> None:
        if not data.get("lettering"):
            data["lettering"] = CommentedMap()
        styles = data["lettering"]
        if values is None:
            styles.pop(name, None)
            if not styles:
                del data["lettering"]
            return
        if not styles.get(name):
            styles[name] = CommentedMap()
            styles[name].fa.set_flow_style()
        for key, value in values.items():
            styles[name][key] = word(value) if isinstance(value, str) else value

    _edit(path, change, check)


def set_scene(path: Path, position: str, scene: str, check: Callable[[Path], object]) -> None:
    """Change the scene of the panel at a position such as p01-03."""

    def change(data: dict) -> None:
        find(data, position).panel["scene"] = DoubleQuotedScalarString(scene)

    _edit(path, change, check)


# Panels


@dataclass
class Spot:
    """A panel that holds a picture, and the list it is in."""

    page: int  # from 0
    position: str
    within: list | dict
    index: int | str
    above: list[tuple[list, int]]  # the rows and groups it is inside, outermost first

    @property
    def panel(self) -> dict:
        return self.within[self.index]


def spots(data: dict) -> Iterator[Spot]:
    """Every panel with a picture, in the same order as `model.Page.panels`."""
    for number, page in enumerate(data["pages"]):
        for n, spot in enumerate(_leaves(page, number, []), start=1):
            spot.position = f"p{number + 1:02d}-{n:02d}"
            yield spot


def _covers(data: dict) -> list[Spot]:
    """The cover and the back page, which hold one picture each and are no part of the story."""
    return [Spot(-1, key, data, key, []) for key in ("cover", "back") if data.get(key)]


def _leaves(holder: dict, page: int, above: list) -> Iterator[Spot]:
    if "layout" in holder:
        for i in range(len(holder["panels"])):
            yield Spot(page, "", holder["panels"], i, above)
        return
    for r, row in enumerate(holder["rows"]):
        inside = [*above, (holder["rows"], r)]
        for i, panel in enumerate(row["panels"]):
            if "rows" in panel:
                yield from _leaves(panel, page, [*inside, (row["panels"], i)])
            else:
                yield Spot(page, "", row["panels"], i, inside)


def find(data: dict, position: str) -> Spot:
    for spot in (*_covers(data), *spots(data)):
        if spot.position == position:
            return spot
    raise ComicError(f"there is no panel {position} any more")


def name_panels(path: Path, names: Callable[[dict, set[str]], str], check) -> dict[str, str]:
    """Name every panel that has no name, so that moving panels leaves their pictures alone.

    Returns each old position with its new name, for the pictures to be renamed to match."""
    given: dict[str, str] = {}

    def change(data: dict) -> None:
        every = list(spots(data))
        taken = {str(s.panel["name"]).lower() for s in every if "name" in s.panel}
        now = {}
        for s in every:
            if "name" not in s.panel:
                s.panel["name"] = given[s.position] = word(names(s.panel, taken))
            now[s.position] = s.panel["name"]
        _rename_refs([*_covers(data), *every], now)

    _edit(path, change, check)
    return given


def _rename_refs(every: list[Spot], names: dict[str, str]) -> None:
    for spot in every:
        refs = spot.panel.get("refs") or []
        for i, ref in enumerate(refs):
            if ref in names:
                refs[i] = names[ref]


def set_panel(path: Path, position: str, new: dict, check: Callable[[Path], object]) -> None:
    """Change what a panel holds. Anything the app does not show, such as a tail, is kept."""

    def change(data: dict) -> None:
        panel = find(data, position).panel
        old = str(panel.get("name") or position)
        if new["name"] and new["name"] != old:
            name = panel["name"] = word(new["name"])
            _rename_refs([*_covers(data), *spots(data)], {old: name, position: name})
        _set_or_drop(panel, "scene", new["scene"] and DoubleQuotedScalarString(new["scene"]))
        for key in ("characters", "things"):
            before = list(panel.get(key) or [])
            _set_or_drop(panel, key, [_member(c, before) for c in new[key]])
        for key in ("captions", "balloons"):
            before = list(panel.get(key) or [])
            _set_or_drop(panel, key, [_words(w, before) for w in new[key]])

    _edit(path, change, check)


def _set_or_drop(panel: dict, key: str, value) -> None:
    if not value:
        panel.pop(key, None)
    elif panel.get(key) != value:
        panel[key] = value


def _member(new: dict, before: list):
    """A character or thing as it was written, if it still says the same."""
    wanted = {k: word(v) for k, v in new.items() if v}
    for old in before:
        if (dict(old) if isinstance(old, dict) else {"name": old}) == wanted:
            return old
    return wanted["name"] if len(wanted) == 1 else wanted


def _words(new: dict, before: list):
    """A caption or balloon. `was` is its place in the list before, so its other keys are kept."""
    text = DoubleQuotedScalarString(new["text"])
    was = new.get("was")
    old = before[was] if was is not None and 0 <= was < len(before) else None
    words = old if isinstance(old, dict) else {}
    extra = {k: new[k] and word(new[k]) for k in ("who", "kind") if k in new}
    if extra.get("kind") == "speech" and "kind" not in words:
        del extra["kind"]
    if not words and not any(extra.values()):
        return old if old == new["text"] else text
    for key, value in extra.items():
        if value:
            words[key] = value
        else:
            words.pop(key, None)
    if words.get("text") != new["text"]:
        words["text"] = text
    return words


# Moving things about


def rearrange(
    path: Path, what: str, position: str, page: int, layout: str, name: str, check
) -> None:
    """Add, remove or move a panel or a page, or lay a page out another way."""

    name = word(name)

    def change(data: dict) -> None:
        pages = data["pages"]
        if what.startswith("page") or what == "layout":
            if not 1 <= page <= len(pages):
                raise ComicError(f"there is no page {page} any more")
            here = page - 1
            if what == "page-add":
                pages.insert(here + 1, {"layout": "splash", "panels": [{"name": name}]})
            elif what == "page-remove":
                _not_the_last(pages)
                del pages[here]
            elif what == "layout":
                _lay_out(pages[here], layout)
            else:
                _swap(pages, here, here + (1 if what == "page-down" else -1))
            return
        spot = find(data, position)
        if what == "panel-add":
            spot.within.insert(spot.index + 1, {"name": name})
        elif what == "panel-remove":
            _remove(pages, spot)
        elif what in ("panel-up", "panel-down"):
            every = list(spots(data))
            at = next(i for i, s in enumerate(every) if s.position == position)
            to = at + (1 if what == "panel-down" else -1)
            if not 0 <= to < len(every):
                raise ComicError("it is already at the end")
            _trade(spot, every[to])
        else:
            raise ComicError(f"unknown change '{what}'")
        for p in pages:
            if "layout" in p and not fits(p["layout"], len(p["panels"])):
                _replace(p, arrange(p["panels"]))

    _edit(path, change, check)


def _not_the_last(pages: list) -> None:
    if len(pages) == 1:
        raise ComicError("a comic needs at least one page")


def _swap(pages: list, a: int, b: int) -> None:
    if not 0 <= b < len(pages):
        raise ComicError("it is already at the end")
    pages[a], pages[b] = pages[b], pages[a]


def _trade(a: Spot, b: Spot) -> None:
    """Two panels change places. Their widths belong to the places, so those stay."""
    one, two = a.panel, b.panel
    wide = one.pop("width", None), two.pop("width", None)
    a.within[a.index], b.within[b.index] = two, one
    for panel, width in ((two, wide[0]), (one, wide[1])):
        if width is not None:
            panel["width"] = width


def _remove(pages: list, spot: Spot) -> None:
    page = pages[spot.page]
    if len(list(_leaves(page, 0, []))) == 1:
        _not_the_last(pages)
        del pages[spot.page]
        return
    del spot.within[spot.index]
    # A row or a group with nothing left in it goes too.
    for holder, i in reversed(spot.above):
        inside = holder[i].get("panels", holder[i].get("rows"))
        if inside:
            break
        del holder[i]


def _lay_out(page: dict, layout: str) -> None:
    for holder in list(_groups(page)):
        # Words across a group of panels go to its first panel, so that none are lost.
        first = next(_leaves(holder, 0, [])).panel
        for key in ("captions", "balloons"):
            if holder.get(key):
                first[key] = [*holder[key], *(first.get(key) or [])]
    panels = [s.panel for s in _leaves(page, 0, [])]
    if not fits(layout, len(panels)):
        raise ComicError(f"the layout '{layout}' does not take {len(panels)} panels")
    for panel in panels:
        panel.pop("width", None)
    _replace(page, {"layout": layout, "panels": panels})


def _groups(holder: dict) -> Iterator[dict]:
    """The innermost first, so words two levels up still end on the first panel."""
    for row in holder.get("rows") or []:
        for panel in row["panels"]:
            if "rows" in panel:
                yield from _groups(panel)
                yield panel


def _replace(page: dict, new: dict) -> None:
    for key in ("layout", "rows", "panels"):
        page.pop(key, None)
    page.update(new)


# On the page itself


def place_words(
    path: Path, page: int, changes: list[tuple[str, str, int, dict | None]], check
) -> None:
    """Change words on the page: each change names the panel or group, the list, the index and what
    to set. None takes a key away. The index of new words is the list's length, and None in place
    of the keys removes the words."""

    def change(data: dict) -> None:
        for holder, key, index, values in changes:
            if holder.startswith("g"):
                panel = list(_groups(data["pages"][page - 1]))[int(holder[1:]) - 1]
            else:
                panel = find(data, holder).panel
            if values is None:
                del panel[key][index]
                if not panel[key]:
                    del panel[key]
                continue
            if index == len(panel.get(key) or []):
                if not panel.get(key):
                    panel[key] = []
                panel[key].append({})
            words = panel[key][index]
            if not isinstance(words, dict):
                words = panel[key][index] = {"text": words}
            for name, value in values.items():
                if value is None:
                    words.pop(name, None)
                elif isinstance(value, tuple):
                    words[name] = CommentedSeq(value)
                    words[name].fa.set_flow_style()
                elif name == "text":
                    words[name] = DoubleQuotedScalarString(value)
                else:
                    words[name] = word(value) if isinstance(value, str) else value

    _edit(path, change, check)


def share_out(
    path: Path, page: int, along: tuple[int, ...], shares: tuple[float, float], check
) -> None:
    """Set the shares of two rows, or two panels in a row. A named layout is written out as rows
    first, as it has no shares to change."""

    def change(data: dict) -> None:
        here = data["pages"][page - 1]
        if "layout" in here:
            here_panels = here["panels"]
            marks = [Panel(id=str(i)) for i in range(len(here_panels))]
            _replace(here, {"rows": _written(apply_preset(here["layout"], marks), here_panels)})
        *way, last = along
        inside, key = here["rows"], "height"
        for step in way:
            inside = inside[step]["panels" if key == "height" else "rows"]
            key = "width" if key == "height" else "height"
        inside[last][key], inside[last + 1][key] = shares

    _edit(path, change, check)


def _written(rows: list[Row], panels: list) -> list[dict]:
    """A named layout's rows as they are in a script, round the panels already there."""
    written = []
    for row in rows:
        inside = [{"rows": _written(p.rows, panels)} if p.rows else panels[int(p.id)]
                  for p in row.panels]  # fmt: skip
        written.append({"height": row.height, "panels": inside} if row.height != 1
                       else {"panels": inside})  # fmt: skip
    return written


def name_look(path: Path, group: str, name: str, look: str, check: Callable) -> None:
    """Say which look a member of the cast has, in every panel that does not."""
    found = []

    def walk(node) -> None:
        if isinstance(node, dict):
            members = node.get(group)
            for i, m in enumerate(members if isinstance(members, list) else []):
                if m == name:
                    members[i] = CommentedMap(name=name, look=look)
                    found.append(i)
                elif isinstance(m, dict) and m.get("name") == name and not m.get("look"):
                    m["look"] = look
                    found.append(i)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(new_yaml().load(path.read_text(encoding="utf-8")))
    if found:  # or leave the file alone
        _edit(path, walk, check)
