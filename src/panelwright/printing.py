"""How this computer's printer turns paper over, found with a test sheet and kept for every comic.

It belongs to the printer and not to a comic, so it is kept in the person's home folder."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import yaml
from reportlab.lib.colors import HexColor

from . import helper
from .book import SHEETS, sheets_for, write_booklet_pdf
from .checks import ComicError
from .layout import Rect
from .lettering import MM, use_font
from .project import Style, builtin_font
from .render import Pen

WAYS = ("duplex", "manual")  # the printer turns the paper over, or the person does
# How the person put the paper back: its printed side up or down, and the title page's end of the
# sheet going in first or last. Only they can repeat it, so it is kept to remind them.
LOADS = ("", "up-first", "up-last", "down-first", "down-last")


@dataclass(frozen=True)
class Printing:
    way: str = "manual"  # as most home printers need
    turn: bool = False  # the back of each sheet has to be drawn upside down
    reverse: bool = False  # the backs have to be printed last sheet first. Only when by hand
    sheet: str = ""  # the paper, or nothing for the best fit
    load: str = ""  # one of LOADS
    tested: bool = False
    ordered: bool = False  # `reverse` has been found too, for more than one sheet by hand


def place() -> Path:
    own = helper.place()
    return own.with_name(f"{own.stem}-printer.yaml")


def check(printing: Printing) -> Printing:
    flags = (printing.turn, printing.reverse, printing.tested, printing.ordered)
    if printing.load not in LOADS:
        raise ComicError("unknown way to load the paper")
    if printing.way not in WAYS or (printing.sheet and printing.sheet not in SHEETS):
        raise ComicError("unknown way to print, or unknown paper")
    if not all(isinstance(f, bool) for f in flags):
        raise ComicError("expected true or false")
    return printing


def load_printing() -> Printing:
    try:
        data = yaml.safe_load(place().read_text(encoding="utf-8")) or {}
        return check(Printing(**{k: v for k, v in data.items() if k in Printing.__annotations__}))
    except (OSError, yaml.YAMLError, AttributeError, TypeError, ComicError):
        return Printing()  # as if never tested


def paper(printing: Printing, size: tuple[float, float]) -> str | None:
    """The paper the person chose, if this comic fits on it."""
    return printing.sheet if printing.sheet in sheets_for(size) else None


def save_printing(printing: Printing) -> None:
    text = yaml.safe_dump(asdict(check(printing)), sort_keys=False)
    note = "# How Panelwright prints booklets here, from its printer test. Written by the app.\n"
    place().write_text(note + text, encoding="utf-8")


# The test: a small comic with nothing in it, folded by the same code as a real one. It is always
# drawn plainly, so the answers do not depend on the ones before.

PANELS = (  # for each page in turn, as shares of the space inside its margin
    ((0, 0, 1, 0.48), (0, 0.52, 0.48, 0.48), (0.52, 0.52, 0.48, 0.48)),
    ((0, 0, 0.48, 1), (0.52, 0, 0.48, 0.48), (0.52, 0.52, 0.48, 0.48)),
)


@dataclass(frozen=True)
class TestPage:
    name: str  # cover, back, page, sheet or title end
    number: int = 0


def write_test_pdf(target, way: str, part: str, style: Style, sheet: str | None) -> None:
    """`part` is `all` for a printer that does both sides, or else `fronts` or `backs`.

    The test is one sheet: a title page, pages 1 and 2, and a back page. The way `order` is two
    numbered sheets, as one cannot show whether a stack goes through in reverse."""
    if way not in (*WAYS, "order") or part not in (
        ("all",) if way == "duplex" else ("fronts", "backs")
    ):
        raise ComicError("unknown printer test")
    if way == "order":
        # The sheet that each of a booklet's eight pages is on. Pages 1 and 3 are where a title is.
        pages = [
            TestPage("title end" if n in (0, 2) else "sheet", on)
            for n, on in enumerate((1, 1, 2, 2, 2, 2, 1, 1))
        ]
    else:
        pages = [TestPage("cover"), TestPage("page", 1), TestPage("page", 2), TestPage("back")]
    write_booklet_pdf(target, pages, style, "Printer test", sheet, part, draw=_draw_test)


def _draw_test(pen: Pen, page: TestPage, style: Style) -> None:
    """Thin black lines alone, for any printer and little ink."""
    plain, bold = use_font(builtin_font("comic-neue")), use_font(builtin_font("comic-neue-bold"))
    ink = "#111111"
    w, h = style.size
    frame = Rect(0, 0, w, h).inset(8)  # clear of the edge no printer reaches
    middle = w / 2
    pen.pen(ink, 0.5)
    pen.rect(frame, stroke=True)
    if page.name == "page":
        room = Rect(frame.x, frame.y, frame.w, frame.h - 12).inset(5)
        for x, y, wide, high in PANELS[page.number - 1]:
            pen.rect(
                Rect(room.x + x * room.w, room.y + y * room.h, wide * room.w, high * room.h),
                stroke=True,
            )
        # On the panels, big enough to see across a room.
        pen.c.setFillColor(HexColor("#ffffff"))
        pen.c.circle(*pen.xy(middle, h * 0.45), 19 * MM, fill=1, stroke=1)
        pen.text([str(page.number)], (middle, h * 0.45), bold, 72, ink, 1)
        pen.text([f"Page {page.number}"], (middle, frame.bottom - 8), plain, 12, ink, 1)
        return
    if page.name in ("sheet", "title end"):
        pen.text(["SHEET", str(page.number)], (middle, h * 0.36), bold, 48, ink, 1.1)
        if page.name == "title end":
            pen.text(["Title end"], (middle, h * 0.6), plain, 14, ink, 1)
        return
    if page.name == "back":
        pen.text(["BACK", "PAGE"], (middle, h * 0.4), bold, 40, ink, 1.1)
        return
    pen.text(["TITLE", "PAGE"], (middle, h * 0.28), bold, 48, ink, 1.1)
    pen.text(["A printer test", "from Panelwright"], (middle, h * 0.5), plain, 14, ink, 1.3)
    y, half = h * 0.75, 40
    pen.pen(ink, 0.4)
    pen.line((middle - half, y), (middle + half, y))
    for x in (middle - half, middle + half):
        pen.line((x, y - 3), (x, y + 3))
    said = ["This line is 80 mm long. If yours is shorter,", "print at “Actual size” or “100%”."]
    pen.text(said, (middle, y + 11), plain, 11, ink, 1.2)
