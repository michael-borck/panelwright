"""Setting words: breaking lines, sizing boxes and finding room for them in a panel.

Positions are in millimetres from the top left of the page. Type sizes are in points.
"""

from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFError, TTFont

from .checks import ComicError
from .layout import Placed, Rect
from .model import Words
from .project import Lettering, Style
from .script import ANCHORS

MM = 72 / 25.4  # points in a millimetre
LEADING = 1.15
GAP = 1.2  # mm left between boxes, and between a box and the panel's edge
ROUNDNESS = 2.6  # of a balloon: 2 is an ellipse, more is squarer
SHAPE = 1.7  # how much wider than tall a balloon would like to be


@dataclass
class Box:
    """Words with their size and place decided."""

    words: Words
    rect: Rect
    lines: list[str]
    font: str
    size: float
    look: Lettering
    tip: tuple[float, float] | None = None  # the point of a balloon's tail


def use_font(path: Path) -> str:
    """Register a font file with the PDF library, once, and return its name there."""
    name = "pw-" + hashlib.sha1(str(path).encode()).hexdigest()[:10]
    if name not in pdfmetrics.getRegisteredFontNames():
        try:
            pdfmetrics.registerFont(TTFont(name, str(path)))
        except TTFError as e:
            raise ComicError(f"{path} cannot be used: only TrueType fonts work ({e})") from None
    return name


def text_width(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(text, font, size) / MM


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """Break into lines, then even them up so that no short word is left alone on the last."""
    lines: list[str] = []
    for paragraph in text.split("\n"):
        broken = _greedy(paragraph, font, size, width)
        low, high = 0.0, width
        while high - low > 0.2 and len(broken) > 1:
            middle = (low + high) / 2
            trial = _greedy(paragraph, font, size, middle)
            if len(trial) == len(broken) and _widest(trial, font, size) <= middle:
                high = middle
            else:
                low = middle
        lines += _greedy(paragraph, font, size, high)
    return lines


def _greedy(text: str, font: str, size: float, width: float) -> list[str]:
    lines = [""]
    for word in text.split():
        longer = f"{lines[-1]} {word}".strip()
        if lines[-1] and text_width(longer, font, size) > width:
            lines.append(word)
        else:
            lines[-1] = longer
    return lines


def _widest(lines: list[str], font: str, size: float) -> float:
    return max(text_width(line, font, size) for line in lines)


def _measure(words: Words, look: Lettering, font: str, size: float, room: Rect):
    """(width, height, lines) of the box at this size, or None when it will not fit."""
    text = words.text.upper() if look.caps else words.text
    most = room.w * (words.width or (1.0 if words.kind == "caption" else 0.7))
    em, leading = size / MM, size * LEADING / MM
    if words.kind == "caption":
        pad = em * 0.55
        lines = wrap(text, font, size, most - 2 * pad)
        w, h = _widest(lines, font, size) + 2 * pad, len(lines) * leading + 1.5 * pad
        return (w, h, lines) if w <= most + 0.01 and h <= room.h else None

    # A balloon: the words' rectangle has to fit inside the rounded outline.
    grow = 2 ** (1 / ROUNDNESS)
    pad = em * {"thought": 1.3, "shout": 1.5}.get(words.kind, 0.4)
    best = None
    for share in range(20, 101, 5):
        lines = wrap(text, font, size, (most - 2 * pad) / grow * share / 100)
        w = _widest(lines, font, size) * grow + 2 * pad
        h = len(lines) * leading * grow + 2 * pad
        if w > most + 0.01 or h > room.h:
            continue
        # A width of its own is the width to have. Otherwise, the best-looking shape.
        miss = most - w if words.width else abs(math.log(w / h / SHAPE))
        if best is None or miss < best[0]:
            best = (miss, w, h, lines)
    return best and best[1:]


def _place(words: Words, w: float, h: float, room: Rect, taken: list[Rect]) -> Rect:
    """The box at its anchor, moved down (or up, from the bottom) past any boxes in its way."""
    if not isinstance(words.at, str):
        x, y = room.at(*words.at)
        return Rect(
            _clamp(x - w / 2, room.x, room.right - w),
            _clamp(y - h / 2, room.y, room.bottom - h),
            w,
            h,
        )
    across, down = ANCHORS[words.at]
    rect = Rect(room.x + across * (room.w - w), room.y + down * (room.h - h), w, h)
    while True:
        hit = next((t for t in taken if rect.overlaps(t)), None)
        if hit is None:
            return rect
        y = hit.y - GAP - h if down == 1 else hit.bottom + GAP
        rect = Rect(rect.x, y, w, h)
        if y < room.y - 0.01 or rect.bottom > room.bottom + 0.01:
            return Rect(rect.x, _clamp(y, room.y, room.bottom - h), w, h)


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(value, high))


def set_words(placed: list[Placed], style: Style) -> tuple[list[Box], list[str]]:
    """Every box on a page, and a warning for each that could not be set well."""
    boxes: list[Box] = []
    warnings: list[str] = []
    for item in placed:
        name = item.panel.id or "a group of panels"
        room = item.rect.inset(GAP)
        # Fixed places first, then from the top down, then from the bottom up, so that
        # several boxes at one anchor still read in the order they were written.
        fixed = [w for w in item.panel.words if not isinstance(w.at, str)]
        named = [w for w in item.panel.words if isinstance(w.at, str)]
        falling = [w for w in named if ANCHORS[w.at][1] < 1]
        rising = [w for w in reversed(named) if ANCHORS[w.at][1] == 1]
        for words in fixed + falling + rising:
            short = words.text if len(words.text) < 30 else words.text[:27] + "..."
            look = style.lettering.get(words.style)
            if look is None:
                raise ComicError(
                    f"{name}: no lettering style '{words.style}' in style.yml "
                    f"(known: {', '.join(style.lettering)})"
                )
            font = use_font(look.font)
            shown = words.text.upper() if look.caps else words.text
            known = pdfmetrics.getFont(font).face.charToGlyph
            missing = sorted({c for c in shown if not c.isspace() and ord(c) not in known})
            if missing:
                warnings.append(f"{name}: {look.font.name} has no {' '.join(missing)} ({short!r})")

            size = wanted = words.size or look.size
            while (
                fit := _measure(words, look, font, size, room)
            ) is None and size > style.min_size:
                size = max(size - 0.25, style.min_size)
            if fit is None:
                warnings.append(f"{name}: no room for {short!r}, so it was left out")
                continue
            w, h, lines = fit
            rect = _place(words, w, h, room, [b.rect for b in boxes])
            if any(rect.overlaps(b.rect) for b in boxes):
                warnings.append(f"{name}: {short!r} covers other words")
            if size < wanted:
                warnings.append(f"{name}: {short!r} was made smaller to fit, {size:g} pt")
            box = Box(words, rect, lines, font, size, look)
            if words.tail:
                box.tip = item.rect.at(*words.tail)
                x, y = box.tip
                if rect.x <= x <= rect.right and rect.y <= y <= rect.bottom:
                    warnings.append(f"{name}: the tail of {short!r} ends inside its own balloon")
            boxes.append(box)
    return boxes, warnings
