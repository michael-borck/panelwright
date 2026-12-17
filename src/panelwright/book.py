"""Putting pages into files: pictures of pages, a PDF to read and a PDF to fold."""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import pypdfium2
from reportlab.pdfgen.canvas import Canvas

from .checks import ComicError
from .layout import Rect
from .lettering import MM
from .project import INCH, Style
from .render import ComposedPage, Pen, draw_page

# Across and down, as they lie when the booklet is open. Smallest first.
SHEETS = {
    "letter": (11 * INCH, 8.5 * INCH),
    "a4": (297.0, 210.0),
    "a3": (420.0, 297.0),
}
SLACK = 2.0  # mm. A sheet this close to the size of two pages needs no trimming


def _canvas(target, size: tuple[float, float], title: str) -> Canvas:
    # `invariant` leaves out the date, so the same comic always makes the same file.
    canvas = Canvas(target, pagesize=(size[0] * MM, size[1] * MM), invariant=1)
    canvas.setTitle(title)
    canvas.setCreator("Panelwright")
    return canvas


def write_reading_pdf(target, pages: list[ComposedPage], style: Style, title: str) -> None:
    canvas = _canvas(target, style.size, title)
    for page in pages:
        draw_page(Pen(canvas, style.size[1]), page, style)
        canvas.showPage()
    canvas.save()


def write_page_pngs(folder: Path, pages: list[ComposedPage], style: Style) -> list[Path]:
    data = io.BytesIO()
    write_reading_pdf(data, pages, style, "")
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    pdf = pypdfium2.PdfDocument(data.getvalue())
    try:
        for page, drawn in zip(pages, pdf, strict=True):
            path = folder / f"{page.name}.png"
            image = drawn.render(scale=style.dpi / 72).to_pil().convert("RGB")
            image.save(path, dpi=(style.dpi, style.dpi))
            paths.append(path)
    finally:
        pdf.close()
    return paths


@dataclass
class Booklet:
    sheet: str
    sheets: int
    blanks: int  # empty pages added to make fours
    trim: bool


def booklet_order(count: int) -> list[tuple[int, int]]:
    """Page numbers (left, right) for each side of each sheet, outermost sheet first."""
    total = -(-count // 4) * 4
    sides = []
    for i in range(total // 2):
        low, high = i + 1, total - i
        sides.append((high, low) if i % 2 == 0 else (low, high))
    return sides


def for_folding(pages: list[ComposedPage]) -> list[ComposedPage | None]:
    """The pages with blanks, None, to make fours. They go inside the covers, as in a shop's
    comics, so that the back page is on the outside."""
    spare = -len(pages) % 4
    whole: list[ComposedPage | None] = list(pages)
    if spare and pages[0].name == "cover":
        whole.insert(1, None)
        spare -= 1
    end = len(whole) - (pages[-1].name == "back")
    whole[end:end] = [None] * spare
    return whole


def choose_sheet(size: tuple[float, float], name: str | None) -> str:
    w, h = size[0] * 2, size[1]
    if name is not None:
        if name not in SHEETS:
            raise ComicError(f"unknown sheet '{name}' (known: {', '.join(SHEETS)})")
        fits = [name] if w <= SHEETS[name][0] + 0.1 and h <= SHEETS[name][1] + 0.1 else []
    else:
        fits = [n for n, s in SHEETS.items() if w <= s[0] + 0.1 and h <= s[1] + 0.1]
        exact = [n for n in fits if not _trims(size, n)]
        # Letter only when it fits exactly. Otherwise A4, which more of the world has.
        fits = exact or [n for n in fits if n != "letter"] or fits
    if not fits:
        raise ComicError(
            f"two {size[0]:.0f} x {size[1]:.0f} mm pages side by side do not fit on "
            f"{name.upper() if name else 'A3, the largest sheet Panelwright knows'}"
        )
    return fits[0]


def _trims(size: tuple[float, float], sheet: str) -> bool:
    w, h = SHEETS[sheet]
    return w - 2 * size[0] > SLACK or h - size[1] > SLACK


def write_booklet_pdf(
    target, pages: list[ComposedPage], style: Style, title: str, sheet: str | None = None
) -> Booklet:
    """Two pages on each side of a landscape sheet, to print double-sided along the short edge."""
    name = choose_sheet(style.size, sheet)
    w, h = SHEETS[name]
    page_w, page_h = style.size
    left, top = w / 2 - page_w, (h - page_h) / 2
    trim = _trims(style.size, name)
    whole = for_folding(pages)
    order = booklet_order(len(whole))
    canvas = _canvas(target, (w, h), f"{title} (booklet)")
    for side in order:
        for n, x in zip(side, (left, w / 2), strict=True):
            if page := whole[n - 1]:
                draw_page(Pen(canvas, h, x, top), page, style)
        if trim:
            _marks(Pen(canvas, h), Rect(left, top, page_w * 2, page_h))
        canvas.showPage()
    canvas.save()
    return Booklet(name, len(order) // 2, len(order) * 2 - len(pages), trim)


def _marks(pen: Pen, r: Rect) -> None:
    """Corner marks to cut along, and dashed marks at the fold, all outside the pages."""
    pen.pen("#000000", 0.15)
    for x, out in ((r.x, -1), (r.right, 1)):
        for y in (r.y, r.bottom):
            pen.line((x + 2 * out, y), (x + 7 * out, y))
    for y, out in ((r.y, -1), (r.bottom, 1)):
        for x in (r.x, r.right):
            pen.line((x, y + 2 * out), (x, y + 7 * out))
    pen.pen("#000000", 0.15, (1, 1))
    for y, out in ((r.y, -1), (r.bottom, 1)):
        pen.line((r.x + r.w / 2, y + 2 * out), (r.x + r.w / 2, y + 7 * out))
