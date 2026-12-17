"""The words on the cover and the back page. They are the book's own, and not part of the story."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from reportlab.pdfbase import pdfmetrics

from .layout import Rect
from .lettering import MM, text_width, use_font, wrap
from .model import Matter, Script
from .project import Lettering, Style, builtin_font
from .story import drafted_by

EDGE = 10.0  # mm from the words to the edge of the page
PAD = 5.0  # mm inside the box on the back page
LEADING, TIGHT = 1.25, 1.0  # of ordinary lines, and of a title's
MOST_LINES = 3  # in a title
SHRINK = 0.6  # of its size: smaller than this, and a title takes another line instead


@dataclass
class Line:
    """Lines of one size, one under another."""

    lines: list[str]
    font: str
    size: float
    leading: float
    gap: float  # mm above it
    look: Lettering  # for its colours

    @property
    def high(self) -> float:
        return len(self.lines) * self.size * self.leading / MM


@dataclass
class Block:
    """Lines that sit together, centred across the page."""

    parts: list[Line]
    rect: Rect
    boxed: bool  # on a see-through box, as on the back page


def set_matter(matter: Matter, style: Style) -> tuple[list[Block], list[str]]:
    return _cover(matter, style) if matter.kind == "cover" else _back(matter, style)


def _cover(matter: Matter, style: Style) -> tuple[list[Block], list[str]]:
    look, line = style.lettering["title"], style.lettering["tagline"]
    font, small = use_font(look.font), use_font(line.font)
    wide = style.size[0] - 2 * EDGE
    top, warnings = [], []
    if matter.title:
        shown = matter.title.upper() if look.caps else matter.title
        warnings += _missing("the title", shown, font)
        lines, size = _fit_title(shown, font, look.size, wide, style.min_size)
        top.append(Line(lines, font, size, TIGHT, 0, look))
    if matter.tagline:
        top.append(_small("the tagline", matter.tagline, line, small, wide, 2, warnings))
    blocks = [_block(top, matter.at, style, wide)] if top else []
    if matter.author:
        # At the far end from the title, as on most covers.
        end = "top" if matter.at == "bottom" else "bottom"
        author = _small("the author", matter.author, line, small, wide, 0, warnings)
        blocks.append(_block([author], end, style, wide))
    return blocks, warnings


def _fit_title(
    text: str, font: str, size: float, wide: float, least: float
) -> tuple[list[str], float]:
    """On one line if it need not shrink much for that, or else on two, or else on more."""
    for most in range(1, MOST_LINES + 1):
        now, enough = size, least if most == MOST_LINES else size * SHRINK
        while now >= enough:
            lines = wrap(text, font, now, wide)
            if len(lines) <= most and all(text_width(t, font, now) <= wide for t in lines):
                return lines, now
            now -= 1
    return wrap(text, font, least, wide), least


def _small(
    where: str, text: str, look: Lettering, font: str, wide: float, gap: float, warnings: list[str]
) -> Line:
    shown = text.upper() if look.caps else text
    warnings += _missing(where, shown, font)
    return Line(wrap(shown, font, look.size, wide), font, look.size, LEADING, gap, look)


def _back(matter: Matter, style: Style) -> tuple[list[Block], list[str]]:
    look = style.lettering["back"]
    plain = bold = use_font(look.font)
    if look.font == builtin_font("comic-neue"):
        bold = use_font(builtin_font("comic-neue-bold"))
    size, small = look.size, look.size * 0.82
    wide = style.size[0] - 2 * EDGE
    said = [(matter.text, plain, size, 0.0)] if matter.text else []
    if matter.credits:
        said += [("Credits", bold, small, 4.0), ("\n".join(matter.credits), plain, small, 0.5)]
    if matter.ai:
        said += [("How AI was used", bold, small, 4.0), (matter.ai, plain, small, 0.5)]
    if not said:
        return [], []
    if look.caps:
        said = [(text.upper(), *rest) for text, *rest in said]
    warnings = [w for text, font, *_ in said for w in _missing("the back page", text, font)]
    most = style.size[1] - 2 * EDGE
    for less in (0, 1, 2, 3):
        parts = [
            Line(wrap(text, font, max(size - less, style.min_size), wide - 2 * PAD), font,
                 max(size - less, style.min_size), LEADING, gap if i else 0, look)
            for i, (text, font, size, gap) in enumerate(said)
        ]  # fmt: skip
        block = _block(parts, matter.at, style, wide, PAD)
        if block.rect.h <= most:
            return [block], warnings
    return [block], [*warnings, "the back page: more words than it has room for"]


def _block(parts: list[Line], at: str, style: Style, wide: float, pad: float = 0) -> Block:
    high = sum(p.high + p.gap for p in parts) + 2 * pad
    room = style.size[1] - 2 * EDGE - high
    down = EDGE + room * {"top": 0.0, "middle": 0.5, "bottom": 1.0}[at]
    return Block(parts, Rect(EDGE, down, wide, high), bool(pad))


def _missing(where: str, text: str, font: str) -> list[str]:
    known = pdfmetrics.getFont(font).face.charToGlyph
    lost = sorted({c for c in text if not c.isspace() and ord(c) not in known})
    return [f"{where}: its font has no {' '.join(lost)}"] if lost else []


# Saying how AI was used


def made_by_models(script: Script, issue: Path) -> tuple[list[str], int, int]:
    """The models that made the pictures in use, how many they made, and how many have no record.

    A picture of the person's own has no record, and neither has one a script names by its file."""
    models, made, others = [], 0, 0
    for panel in (p for page in script.book for p in page.panels()):
        picture = issue / "panels" / f"{panel.id}.png"
        if not panel.picture and not picture.is_file():
            continue
        try:
            record = json.loads(picture.with_suffix(".json").read_text(encoding="utf-8"))
            name = "" if panel.picture else str(record["model"])
        except (OSError, ValueError, KeyError, TypeError):
            name = ""
        if not name:
            others += 1
            continue
        made += 1
        name = Path(name.replace("\\", "/")).name.removesuffix(".safetensors")
        if name not in models:
            models.append(name)
    return models, made, others


def draft_ai_note(script: Script, issue: Path) -> str:
    """What the records show, and no more. They know of a story this app drafted, and not of one
    written with AI somewhere else."""
    models, made, others = made_by_models(script, issue)
    writer = drafted_by(issue)
    said = []
    if writer is not None:
        which = f" ({writer})" if writer else ""
        said.append(f"The first draft of the story was written by an AI language model{which}.")
    if not made:
        return " ".join(said)
    which = " and ".join([", ".join(models[:-1]), models[-1]] if len(models) > 1 else models)
    some = f"{made} of the {made + others} pictures" if others else "The pictures"
    was = "was" if others and made == 1 else "were"
    said.append(f"{some} {was} made with an AI image model ({which}).")
    said.append("The lettering and the page layouts were not made by the image model.")
    return " ".join(said)
