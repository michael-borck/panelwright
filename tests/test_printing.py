import io

import pypdfium2
import pytest
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)
from test_serve import app, ok  # noqa: F401  (fixture)

from panelwright.book import write_booklet_pdf, write_reading_pdf
from panelwright.checks import ComicError
from panelwright.printing import Printing, load_printing, place, save_printing, write_test_pdf
from panelwright.project import load_style
from panelwright.render import compose
from panelwright.script import load_script

PAGES = "pages:\n" + "".join(
    f"  - {{layout: splash, panels: [{{captions: [word{n}x]}}]}}\n" for n in range(1, 8)
)


def sides(data):
    """For each side printed: its words by half, and whether they are the right way up."""
    found = []
    with pypdfium2.PdfDocument(data.getvalue()) as pdf:
        for page in pdf:
            text, (wide, high) = page.get_textpage(), page.get_size()
            halves = []
            for left, right in ((0, wide / 2), (wide / 2, wide)):
                said = text.get_text_bounded(left=left, right=right)
                halves.append(next((n for n in range(1, 8) if f"word{n}x" in said), 0))
            # Captions are at the top of a page, so on a turned side they are at the bottom.
            said = text.get_text_bounded(bottom=high / 2)
            found.append((tuple(halves), "word" in said))
    return found


@pytest.fixture
def book(comic):  # noqa: F811
    path = comic / "issues/one/script.yml"
    path.write_text(PAGES)
    style = load_style(comic / "style.yml")
    pages = [compose(p, style, comic, path.parent) for p in load_script(path).pages]

    def make(part, **how):
        out = io.BytesIO()
        write_booklet_pdf(out, pages, style, "x", None, part, **how)
        return sides(out)

    make.pages, make.style = pages, style
    return make


WANTED = [((0, 1), (2, 7)), ((6, 3), (4, 5))]  # both sides of each sheet, as they should lie


def over(side):
    """A side as it lies once its sheet is turned end over end: upside down, and so swapped."""
    (left, right), upright = side
    return (right, left), not upright


@pytest.mark.parametrize("long_edge", [False, True])
def test_a_printer_that_does_both_sides(book, long_edge):
    made = book("all", turn=long_edge)
    for n, (front, back) in enumerate(WANTED):
        assert made[2 * n] == (front, True)
        printed = made[2 * n + 1]
        # A printer that flips on the long edge lays the back upside down.
        assert (over(printed) if long_edge else printed) == (back, True)


@pytest.mark.parametrize("turn", [False, True])
@pytest.mark.parametrize("reverse", [False, True])
def test_a_printer_that_does_one_side_at_a_time(book, turn, reverse):
    fronts, backs = book("fronts"), book("backs", turn=turn, reverse=reverse)
    stack = fronts[::-1] if reverse else fronts  # the order it takes the paper in again
    joined = {f: over(b) if turn else b for f, b in zip(stack, backs, strict=True)}
    assert joined == {(front, True): (back, True) for front, back in WANTED}


def test_single_pages_have_blanks(book):
    from panelwright.book import for_folding

    out = io.BytesIO()
    write_reading_pdf(out, for_folding(book.pages), book.style, "x")
    with pypdfium2.PdfDocument(out.getvalue()) as pdf:
        assert len(pdf) == 8 and not pdf[7].get_textpage().get_text_range().strip()


@pytest.mark.parametrize("both", [True, False])
def test_full_pages_leave_room_for_staples(book, both):
    from panelwright.book import write_stapled_pdf

    book.pages[0].name, book.pages[-1].name = "cover", "back"
    out = io.BytesIO()
    sheets = write_stapled_pdf(out, book.pages, book.style, "x", "a4", both)
    with pypdfium2.PdfDocument(out.getvalue()) as pdf:
        found = []
        for page in pdf:
            assert page.get_size() == pytest.approx((595.3, 841.9), abs=0.1)
            said = page.get_textpage().get_text_range()
            found.append(next((n for n in range(1, 8) if f"word{n}x" in said), 0))
            # Nothing is drawn on the strip along the stapled edge.
            strip = page.render(scale=1).to_pil().convert("L")
            right = both and len(found) % 2 == 0
            edge = (559, 0, 595, 842) if right else (0, 0, 36, 842)
            assert strip.crop(edge).getextrema() == (255, 255)
    # Seven pages: the blank goes before the back page, which is then on the outside.
    assert found == ([1, 2, 3, 4, 5, 6, 0, 7] if both else [1, 2, 3, 4, 5, 6, 7])
    assert sheets == (4 if both else 7)


def test_the_printer_test_is_a_small_comic(book):
    def said(way, part):
        out = io.BytesIO()
        write_test_pdf(out, way, part, book.style, None)
        with pypdfium2.PdfDocument(out.getvalue()) as pdf:
            words = [p.get_textpage().get_text_range().split() for p in pdf]
        return [[w for w in side if w in ("TITLE", "BACK", "1", "2")] for side in words]

    # Folded, it reads: title page, 1, 2, back page.
    wanted = [["BACK", "TITLE"], ["1", "2"]]
    for sides_ in (said("duplex", "all"), said("manual", "fronts") + said("manual", "backs")):
        assert [sorted(set(side)) for side in sides_] == wanted
    # Both sides of a numbered sheet have its number, unless the stack went through in reverse.
    for part in ("fronts", "backs"):
        assert [set(side) for side in said("order", part)] == [{"1"}, {"2"}]
    for way, part in (("manual", "all"), ("duplex", "backs"), ("order", "all"), ("fax", "all")):
        with pytest.raises(ComicError):
            said(way, part)


def test_settings_are_kept_and_a_broken_file_is_ignored():
    assert load_printing() == Printing()
    save_printing(Printing("manual", True, True, "a4", "down-first", True, True))
    assert load_printing() == Printing("manual", True, True, "a4", "down-first", True, True)
    for text in ("way: fax", "load: sideways", "turn: maybe", "- x", "{"):
        place().write_text(text)
        assert load_printing() == Printing()


def test_the_app_prints_as_the_test_found(app):  # noqa: F811
    (app.root / "map.png").write_bytes(png())
    first = ok(app.post("/api/book", json={"issue": "one"}))
    names = ("reading", "pages", "booklet", "fronts", "backs", "full", "full_single")
    files = {k: app.get(first[k]) for k in names}
    assert all(f.headers["content-type"] == "application/pdf" for f in files.values())
    ok(app.post("/api/printing", json={"way": "manual", "turn": True, "tested": True}))
    again = ok(app.post("/api/book", json={"issue": "one"}))
    assert app.get(again["backs"]).content != files["backs"].content
    assert app.get(again["fronts"]).content == files["fronts"].content
    assert ok(app.get("/api/state"))["printing"]["tested"] is True
    assert ok(app.get("/api/state"))["printing"]["papers"] == ["a4", "a3"]
    assert app.get("/api/print-test/manual-fronts.pdf").content.startswith(b"%PDF")
    assert app.get("/api/print-test/manual-sideways.pdf").status_code == 400
    assert app.post("/api/printing", json={"sheet": "tabloid"}).status_code == 400
