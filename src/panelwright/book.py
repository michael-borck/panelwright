"""Putting pages into files: pictures of pages, a PDF to read and a PDF to fold."""

from __future__ import annotations

import io
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pypdfium2
from PIL import Image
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
STAPLES, EDGE = 14.0, 5.0  # mm. Room for staples, and the edge most printers cannot reach
SLACK = 2.0  # mm. A sheet this close to the size of two pages needs no trimming


def sheet_canvas(target, size: tuple[float, float], title: str) -> Canvas:
    # `invariant` leaves out the date, so the same comic always makes the same file.
    canvas = Canvas(target, pagesize=(size[0] * MM, size[1] * MM), invariant=1)
    canvas.setTitle(title)
    canvas.setCreator("Panelwright")
    return canvas


def write_reading_pdf(target, pages: list[ComposedPage | None], style: Style, title: str) -> None:
    """One page after another. None is a blank one."""
    canvas = sheet_canvas(target, style.size, title)
    for page in pages:
        if page:
            draw_page(Pen(canvas, style.size[1]), page, style)
        canvas.showPage()
    canvas.save()


def page_images(pages: list[ComposedPage], style: Style, dpi: float) -> Iterator[Image.Image]:
    data = io.BytesIO()
    write_reading_pdf(data, pages, style, "")
    pdf = pypdfium2.PdfDocument(data.getvalue())
    try:
        for drawn in pdf:
            yield drawn.render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        pdf.close()


def write_page_pngs(folder: Path, pages: list[ComposedPage], style: Style) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for page, image in zip(pages, page_images(pages, style, style.dpi), strict=True):
        path = folder / f"{page.name}.png"
        image.save(path, dpi=(style.dpi, style.dpi))
        paths.append(path)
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


def sheets_for(size: tuple[float, float]) -> list[str]:
    """The papers that two pages fit on, side by side."""
    w, h = size[0] * 2, size[1]
    return [n for n, s in SHEETS.items() if w <= s[0] + 0.1 and h <= s[1] + 0.1]


def choose_sheet(size: tuple[float, float], name: str | None) -> str:
    if name is not None:
        if name not in SHEETS:
            raise ComicError(f"unknown sheet '{name}' (known: {', '.join(SHEETS)})")
        fits = [name] if name in sheets_for(size) else []
    else:
        fits = sheets_for(size)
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
    target,
    pages: list[ComposedPage],
    style: Style,
    title: str,
    sheet: str | None = None,
    part: str = "all",
    turn: bool = False,
    reverse: bool = False,
    draw: Callable = draw_page,
) -> Booklet:
    """Two pages on each side of a landscape sheet, to fold and staple.

    `part` is `all` to print on both sides, or `fronts` or `backs` to print those alone. `turn`
    draws the backs upside down, for a printer that flips the paper on its long edge. `reverse`
    puts the backs' last sheet first."""
    name = choose_sheet(style.size, sheet)
    w, h = SHEETS[name]
    page_w, page_h = style.size
    left, top = w / 2 - page_w, (h - page_h) / 2
    trim = _trims(style.size, name)
    whole = for_folding(pages)
    order = booklet_order(len(whole))
    fronts, backs = order[::2], order[1::2]
    if reverse:
        backs.reverse()
    sides = {
        "all": [(side, n % 2 == 1) for n, side in enumerate(order)],
        "fronts": [(side, False) for side in fronts],
        "backs": [(side, True) for side in backs],
    }[part]
    canvas = sheet_canvas(target, (w, h), f"{title} (booklet)")
    for side, back in sides:
        canvas.saveState()
        if back and turn:
            canvas.translate(w * MM, h * MM)
            canvas.rotate(180)
        for n, x in zip(side, (left, w / 2), strict=True):
            if page := whole[n - 1]:
                draw(Pen(canvas, h, x, top), page, style)
        if trim:
            _marks(Pen(canvas, h), Rect(left, top, page_w * 2, page_h))
        canvas.restoreState()
        canvas.showPage()
    canvas.save()
    return Booklet(name, len(order) // 2, len(order) * 2 - len(pages), trim)


def write_stapled_pdf(
    target, pages: list[ComposedPage], style: Style, title: str, sheet: str, both: bool
) -> int:
    """Each page as large as fits on an upright sheet, with room for staples on its left.

    With `both`, for printing on both sides, the room is on the right of every second page, which
    is the same edge of the paper. Returns how many sheets it takes."""
    high, wide = SHEETS[sheet]
    page_w, page_h = style.size
    scale = min((wide - STAPLES - EDGE) / page_w, (high - 2 * EDGE) / page_h)
    top = (high - page_h * scale) / 2
    whole: list[ComposedPage | None] = list(pages)
    if both and len(whole) % 2 and whole[-1].name == "back":
        whole.insert(-1, None)  # so that the back page is on the outside
    canvas = sheet_canvas(target, (wide, high), f"{title} (full pages)")
    for n, page in enumerate(whole):
        # In the middle of what the staples leave.
        spare = (wide - STAPLES - EDGE - page_w * scale) / 2
        left = spare + (EDGE if both and n % 2 else STAPLES)
        if page:
            canvas.saveState()
            canvas.translate(left * MM, top * MM)
            canvas.scale(scale, scale)
            draw_page(Pen(canvas, page_h), page, style)
            canvas.restoreState()
        canvas.showPage()
    canvas.save()
    return -(-len(whole) // 2) if both else len(whole)


@dataclass
class Files:
    reading: Path
    pages: Path  # single pages, with blanks, for a booklet program
    booklet: Path  # both sides of each sheet
    fronts: Path
    backs: Path
    full: Path  # large pages to staple on the left, printed on both sides
    full_single: Path  # the same, printed on one side
    made: Booklet
    full_sheets: int


def write_book(
    folder: Path, name: str, pages: list[ComposedPage], style: Style, title: str,
    sheet: str | None, turn: bool, reverse: bool,
) -> Files:  # fmt: skip
    """Every way to read or print a comic."""
    choose_sheet(style.size, sheet)  # before anything is written
    folder.mkdir(exist_ok=True)
    ends = ("", "-pages", "-booklet", "-fronts", "-backs", "-full", "-full-one-sided")
    paths = [folder / f"{name}{end}.pdf" for end in ends]
    write_reading_pdf(str(paths[0]), pages, style, title)
    write_reading_pdf(str(paths[1]), for_folding(pages), style, title)
    for path, part in zip(paths[2:5], ("all", "fronts", "backs"), strict=True):
        # Only the backs printed by hand can need another order.
        back = reverse and part == "backs"
        made = write_booklet_pdf(str(path), pages, style, title, sheet, part, turn, back)
    # Letter for those who fold letter. Nobody staples A3 by the side.
    size = "letter" if made.sheet == "letter" else "a4"
    full = write_stapled_pdf(str(paths[5]), pages, style, title, size, True)
    write_stapled_pdf(str(paths[6]), pages, style, title, size, False)
    return Files(*paths, made, full)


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
