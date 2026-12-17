"""How this computer's printer turns paper over, found with a test sheet and kept for every comic.

It belongs to the printer and not to a comic, so it is kept in the person's home folder."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import yaml
from reportlab.lib.colors import HexColor

from . import helper
from .book import SHEETS, sheet_canvas, sheets_for
from .checks import ComicError
from .lettering import use_font
from .project import builtin_font
from .render import Pen

WAYS = ("duplex", "manual")  # the printer turns the paper over, or the person does


@dataclass(frozen=True)
class Printing:
    way: str = "duplex"
    turn: bool = False  # the back of each sheet has to be drawn upside down
    reverse: bool = False  # the backs have to be printed last sheet first. Only when by hand
    sheet: str = ""  # the paper, or nothing for the best fit
    tested: bool = False


def place() -> Path:
    own = helper.place()
    return own.with_name(f"{own.stem}-printer.yaml")


def check(printing: Printing) -> Printing:
    flags = (printing.turn, printing.reverse, printing.tested)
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


# The test. It is always drawn plainly, so the answers do not depend on the ones before.


def write_test_pdf(target, way: str, part: str, sheet: str) -> None:
    """`part` is `all` for a printer that does both sides, or else `fronts` or `backs`."""
    if way not in WAYS or part not in (("all",) if way == "duplex" else ("fronts", "backs")):
        raise ComicError("unknown printer test")
    size = SHEETS[sheet]
    canvas = sheet_canvas(target, size, "Printer test")
    sheets = 1 if way == "duplex" else 2
    for n in range(1, sheets + 1):
        for side in ("FRONT", "BACK"):
            if part in ("all", f"{side.lower()}s"):
                _test_side(Pen(canvas, size[1]), size, side, n if sheets > 1 else None)
                canvas.showPage()
    canvas.save()


def _test_side(pen: Pen, size: tuple[float, float], side: str, n: int | None) -> None:
    plain, bold = use_font(builtin_font("comic-neue")), use_font(builtin_font("comic-neue-bold"))
    w, h = size
    middle, ink = w / 2, "#111111"
    pen.c.setFillColor(HexColor(ink))
    pen.polygon([(middle, 18), (middle - 12, 34), (middle + 12, 34)], ink)
    pen.text(["This way up"], (middle, 42), plain, 16, ink, 1)
    pen.text([f"{side} {n}" if n else side], (middle, h / 2 - 8), bold, 96, ink, 1)
    if side == "FRONT":
        lines = ["Turn this over from left to right, like a page in a book."]
    else:
        lines = ["Now answer the questions in Panelwright."]
    pen.text(lines, (middle, h / 2 + 22), plain, 16, ink, 1.2)
    if side == "FRONT":
        y = h - 32
        pen.pen(ink, 0.4)
        pen.line((middle - 50, y), (middle + 50, y))
        for x in (middle - 50, middle + 50):
            pen.line((x, y - 3), (x, y + 3))
        said = ["This line is 100 mm long. If yours is shorter, choose",
                "“Actual size” or “Scale 100%” when you print."]  # fmt: skip
        pen.text(said, (middle, y + 11), plain, 12, ink, 1.2)
