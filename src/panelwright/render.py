"""Drawing a page as vectors, so that type and borders print sharply at any size."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from reportlab import rl_config
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen.canvas import Canvas

from .checks import ComicError
from .finish import DOTS, finished
from .layout import Placed, Rect, lay_out
from .lettering import (
    LEAST_OUTLINE,
    MM,
    OUTLINE,
    ROUNDNESS,
    Box,
    set_words,
    text_width,
    use_font,
    wrap,
)
from .matter import LEADING, PAD, Block, set_matter
from .model import Matter, Page
from .project import Style, builtin_font
from .trim import trimmed

rl_config.useA85 = 0  # keep pictures as plain bytes: a quarter smaller
PLACEHOLDER, PLACEHOLDER_INK = "#e4e4e4", "#777777"
LEAST_DOTS = 140  # an inch. Fewer look soft in print
EDGE = 0.3  # mm, the line round captions and balloons
TAIL = 14.0  # mm, the longest a balloon's tail gets: it points at a far speaker, not all the way


@dataclass
class ComposedPage:
    """A page with everything decided, ready to be drawn anywhere on a sheet."""

    number: int
    placed: list[Placed]
    boxes: list[Box]
    pictures: dict[str, ImageReader]  # by panel id
    warnings: list[str]
    matter: Matter | None = None
    blocks: list[Block] = field(default_factory=list)  # the words of a cover or a back page
    name: str = ""


def compose(page: Page, style: Style, root: Path, issue: Path) -> ComposedPage:
    placed = lay_out(page, style.size, style.margin, style.gutter)
    boxes, warnings = set_words(placed, style)
    pictures = {}
    for item in placed:
        panel = item.panel
        if panel.rows:
            continue
        path = root / panel.picture if panel.picture else issue / "panels" / f"{panel.id}.png"
        if path.is_file():
            pictures[panel.id], dots = _crop(path, item.rect, panel.focus, style)
            if dots < LEAST_DOTS:
                warnings.append(f"{panel.id}: {path.name} prints at only {dots:.0f} dots an inch")
        elif panel.picture:
            raise ComicError(f"{panel.id}: there is no picture at {path}")
    made = ComposedPage(page.number, placed, boxes, pictures, warnings, page.matter, name=page.name)
    if page.matter:
        made.blocks, more = set_matter(page.matter, style)
        warnings += more
    return made


def _crop(path: Path, rect: Rect, focus: tuple[float, float], style: Style):
    """The picture cut to the panel's shape round its focus point, and its dots an inch."""
    try:
        with Image.open(path) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGBA")
    except (UnidentifiedImageError, OSError) as e:
        raise ComicError(f"{path} could not be read as a picture ({e})") from None
    flat = Image.new("RGB", image.size, style.paper)
    flat.paste(image, mask=image.getchannel("A"))
    if style.trim:
        flat = trimmed(flat)
    scale = min(flat.width / rect.w, flat.height / rect.h)  # dots in a millimetre
    w, h = rect.w * scale, rect.h * scale
    left = max(0, min(focus[0] * flat.width - w / 2, flat.width - w))
    top = max(0, min(focus[1] * flat.height - h / 2, flat.height - h))
    used = min(scale, style.dpi / 25.4)  # never enlarged here: that adds bytes and no detail
    size = (max(1, round(rect.w * used)), max(1, round(rect.h * used)))
    box = (left, top, left + w, top + h)
    if style.print_look == "none":
        flat = flat.resize(size, Image.Resampling.LANCZOS, box=box)
    else:
        # Even from a small picture, as its dots have to be as sharp as those in the next panel.
        full, least = (
            (round(rect.w * d / 25.4), round(rect.h * d / 25.4)) for d in (DOTS, style.dpi)
        )
        flat = flat.resize(full, Image.Resampling.LANCZOS, box=box)
        flat = finished(flat, style.print_look, min(full, least))
    data = io.BytesIO()
    flat.save(data, "JPEG", quality=93, subsampling=0)
    data.seek(0)
    return ImageReader(data), scale * 25.4


class Pen:
    """Draws in millimetres from the top left of a page that may sit anywhere on the sheet."""

    def __init__(self, canvas: Canvas, sheet_height: float, left: float = 0, top: float = 0):
        self.c, self.sheet_height, self.left, self.top = canvas, sheet_height, left, top

    def xy(self, x: float, y: float) -> tuple[float, float]:
        return (self.left + x) * MM, (self.sheet_height - self.top - y) * MM

    def pen(self, colour: str, width: float, dash: tuple[float, ...] = ()) -> None:
        self.c.setStrokeColor(HexColor(colour))
        self.c.setLineWidth(width * MM)
        self.c.setDash([d * MM for d in dash])

    def rect(self, r: Rect, fill: str | None = None, stroke: bool = False) -> None:
        if fill:
            self.c.setFillColor(HexColor(fill))
        x, y = self.xy(r.x, r.bottom)
        self.c.rect(x, y, r.w * MM, r.h * MM, fill=int(bool(fill)), stroke=int(stroke))

    def polygon(self, points: list[tuple[float, float]], fill: str | None) -> None:
        """Filled when a colour is given, otherwise outlined."""
        path = self.c.beginPath()
        path.moveTo(*self.xy(*points[0]))
        for p in points[1:]:
            path.lineTo(*self.xy(*p))
        path.close()
        if fill:
            self.c.setFillColor(HexColor(fill))
        self.c.drawPath(path, fill=int(bool(fill)), stroke=int(not fill))

    def line(self, a: tuple[float, float], b: tuple[float, float]) -> None:
        self.c.line(*self.xy(*a), *self.xy(*b))

    def image(self, image: ImageReader, r: Rect) -> None:
        x, y = self.xy(r.x, r.bottom)
        self.c.drawImage(image, x, y, r.w * MM, r.h * MM)

    def text(self, lines: list[str], centre: tuple[float, float], font: str, size: float,
             colour: str, leading: float, left: float | None = None,
             outline: str | None = None) -> None:  # fmt: skip
        """Lines centred up and down on a point. Centred across too, unless `left` is given."""
        self.c.setFillColor(HexColor(colour))
        self.c.setFont(font, size)
        ascent, descent = (v / MM for v in pdfmetrics.getAscentDescent(font, size))
        step = size * leading / MM
        y = centre[1] - step * len(lines) / 2 + (step - (ascent - descent)) / 2 + ascent
        for line in lines:
            if outline:
                # Under the letters, so that it only shows outside them.
                self.pen(outline, max(size * OUTLINE, LEAST_OUTLINE) / MM)
                self.c.setLineJoin(1)
                self.c.drawCentredString(*self.xy(centre[0], y), line, mode=1)
            if left is None:
                self.c.drawCentredString(*self.xy(centre[0], y), line)
            else:
                self.c.drawString(*self.xy(left, y), line)
            y += step


def draw_page(pen: Pen, page: ComposedPage, style: Style) -> None:
    sheet = Rect(0, 0, *style.size)
    pen.c.saveState()
    clip = pen.c.beginPath()
    clip.rect(*pen.xy(0, sheet.h), sheet.w * MM, sheet.h * MM)
    pen.c.clipPath(clip, stroke=0, fill=0)
    pen.rect(sheet, fill=style.paper)
    for item in page.placed:
        if item.panel.rows:
            continue
        if item.panel.id in page.pictures:
            pen.image(page.pictures[item.panel.id], item.rect)
        elif not page.matter or page.matter.kind == "cover" or item.panel.scene:
            _placeholder(pen, item, page.boxes)
        if style.border and not page.matter:
            pen.pen(style.ink, style.border)
            pen.rect(item.rect, stroke=True)
    for box in sorted(page.boxes, key=lambda b: b.words.kind != "effect"):  # those go behind
        _draw_box(pen, box, style)
    for block in page.blocks:
        _draw_block(pen, block)
    if style.page_numbers and style.margin >= 5 and not page.matter:
        font = use_font(builtin_font("comic-neue"))
        pen.text(
            [str(page.number)], (sheet.w / 2, sheet.h - style.margin / 2), font, 7, style.ink, 1
        )
    pen.c.restoreState()


def _draw_block(pen: Pen, block: Block) -> None:
    r = block.rect
    if block.boxed:
        pen.c.saveState()
        pen.c.setFillColor(HexColor(block.parts[0].look.fill))
        pen.c.setFillAlpha(0.84)
        x, y = pen.xy(r.x, r.bottom)
        pen.c.roundRect(x, y, r.w * MM, r.h * MM, 3 * MM, fill=1, stroke=0)
        pen.c.restoreState()
    y = r.y + (PAD if block.boxed else 0)
    for part in block.parts:
        y += part.gap
        centre, look = (r.x + r.w / 2, y + part.high / 2), part.look
        if block.boxed:
            pen.text(part.lines, centre, part.font, part.size, look.colour, LEADING, left=r.x + PAD)
        else:
            pen.text(
                part.lines,
                centre,
                part.font,
                part.size,
                look.colour,
                part.leading,
                outline=look.fill,
            )
        y += part.high


def _placeholder(pen: Pen, item: Placed, boxes: list[Box]) -> None:
    """A grey panel that says what belongs in it, written where no caption will cover it."""
    rect, panel = item.rect, item.panel
    pen.rect(rect, fill=PLACEHOLDER)
    top, free = rect.y, []
    for r in sorted((b.rect for b in boxes if b.rect.overlaps(rect)), key=lambda r: r.y):
        free.append((top, r.y))
        top = max(top, r.bottom)
    top, bottom = max([*free, (top, rect.bottom)], key=lambda f: f[1] - f[0])

    font, size = use_font(builtin_font("comic-neue")), 6.5
    step, width = size * 1.15 / MM, rect.w - 4
    named = panel.id if panel.id == panel.position else f"{panel.id} ({panel.position})"
    lines = [f"{named}  {rect.w:.0f} x {rect.h:.0f} mm"]
    if panel.characters:
        who = (" ".join(filter(None, (c.name, c.look, c.view))) for c in panel.characters)
        lines += wrap("With " + ", ".join(who), font, size, width)
    if panel.scene:
        lines += wrap(panel.scene, font, size, width)
    room = int((bottom - top - 1) / step)
    if len(lines) > room:
        lines = lines[: max(room, 1)]
        if room > 1:
            lines[-1] += " ..."
    if room and text_width(lines[0], font, size) > width:
        lines[0] = panel.id
    if room:
        pen.text(
            lines, (rect.x + rect.w / 2, (top + bottom) / 2), font, size, PLACEHOLDER_INK, 1.15
        )


def _draw_box(pen: Pen, box: Box, style: Style) -> None:
    r, look = box.rect, box.look
    centre = r.at(0.5, 0.5)
    if box.words.kind == "effect":
        x, y = pen.xy(*centre)
        pen.c.saveState()
        pen.c.translate(x, y)
        pen.c.rotate(box.words.tilt)
        pen.c.translate(-x, -y)
        pen.text(box.lines, centre, box.font, box.size, look.colour, 1, outline=look.fill)
        pen.c.restoreState()
        return
    if box.words.kind == "caption":
        pen.pen(style.ink, EDGE)
        pen.rect(r, fill=look.fill, stroke=True)
        left = r.x + box.size / MM * 0.55
        pen.text(box.lines, centre, box.font, box.size, look.colour, 1.15, left=left)
        return
    shapes = _balloon_shapes(box)
    # Every outline first and every fill after, so that overlapping shapes join into one.
    # The fill hides the inner half of each line, hence the double width.
    pen.pen(style.ink, EDGE * 2, (1.2, 0.8) if box.words.kind == "whisper" else ())
    pen.c.setLineJoin(1)
    for shape in shapes:
        pen.polygon(shape, None)
    for shape in shapes:
        pen.polygon(shape, look.fill)
    pen.pen(style.ink, EDGE)
    pen.text(box.lines, centre, box.font, box.size, look.colour, 1.15)


def _balloon_shapes(box: Box) -> list[list[tuple[float, float]]]:
    r, (cx, cy) = box.rect, box.rect.at(0.5, 0.5)
    if box.words.kind == "shout":
        return [_burst(box), *_tail(box, 0)]
    thought = box.words.kind == "thought"
    puff = box.size / MM * 0.8 if thought else 0  # radius of a bump on a thought's edge
    edge = _rounded(cx, cy, r.w / 2 - puff, r.h / 2 - puff)
    shapes = [edge]
    if thought:
        around = sum(math.dist(a, b) for a, b in zip(edge, edge[1:] + edge[:1], strict=True))
        count = max(8, round(around / (puff * 1.5)))
        walked, due = 0.0, 0.0
        for a, b in zip(edge, edge[1:] + edge[:1], strict=True):
            if walked >= due and due < around - 0.01:
                shapes.append(_circle(*a, puff))
                due += around / count
            walked += math.dist(a, b)
    return [*shapes, *_tail(box, puff)]


def _burst(box: Box) -> list[tuple[float, float]]:
    """A jagged outline, whose points reach the edge of the box."""
    r, (cx, cy) = box.rect, box.rect.at(0.5, 0.5)
    deep = box.size / MM * 1.1
    edge = _rounded(cx, cy, r.w / 2, r.h / 2)
    steps = [math.dist(a, b) for a, b in zip(edge, edge[1:] + edge[:1], strict=True)]
    count = 2 * max(8, round(sum(steps) / (deep * 2)))
    points, walked = [], 0.0
    for (x, y), step in zip(edge, steps, strict=True):
        if walked >= len(points) * sum(steps) / count and len(points) < count:
            if len(points) % 2:
                far = math.dist((x, y), (cx, cy))
                x, y = cx + (x - cx) * (1 - deep / far), cy + (y - cy) * (1 - deep / far)
            points.append((x, y))
        walked += step
    return points


def _tail(box: Box, puff: float) -> list[list[tuple[float, float]]]:
    """What joins a balloon to its speaker: a point, or shrinking puffs from a thought."""
    r, (cx, cy) = box.rect, box.rect.at(0.5, 0.5)
    length = math.dist((cx, cy), box.tip) if box.tip else 0
    if length < 0.1:
        return []
    shapes = []
    ux, uy = (box.tip[0] - cx) / length, (box.tip[1] - cy) / length
    # How far the balloon's edge is from its middle, in the tail's direction.
    out = ((abs(ux) / (r.w / 2)) ** ROUNDNESS + (abs(uy) / (r.h / 2)) ** ROUNDNESS) ** (
        -1 / ROUNDNESS
    )
    length = min(length, out + TAIL)
    if puff:
        # Three shrinking puffs between the balloon's edge and the thinker.
        for share, size in ((0.25, 0.6), (0.6, 0.42), (0.95, 0.28)):
            if length > out:
                d = out + (length - out) * share
                shapes.append(_circle(cx + ux * d, cy + uy * d, puff * size))
        return shapes
    tx, ty = cx + ux * length, cy + uy * length
    half = min(r.w, r.h) * 0.14
    shapes.append([(cx - uy * half, cy + ux * half), (tx, ty), (cx + uy * half, cy - ux * half)])
    return shapes


def _rounded(cx: float, cy: float, a: float, b: float, n: int = 180) -> list[tuple[float, float]]:
    power = 2 / ROUNDNESS
    points = []
    for i in range(n):
        c, s = math.cos(2 * math.pi * i / n), math.sin(2 * math.pi * i / n)
        x = math.copysign(abs(c) ** power, c)
        y = math.copysign(abs(s) ** power, s)
        points.append((cx + a * x, cy + b * y))
    return points


def _circle(cx: float, cy: float, r: float) -> list[tuple[float, float]]:
    return [
        (cx + r * math.cos(math.pi * i / 18), cy + r * math.sin(math.pi * i / 18))
        for i in range(36)
    ]
