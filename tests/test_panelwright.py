from pathlib import Path

import pypdfium2
import pytest
from PIL import Image
from typer.testing import CliRunner

from panelwright.arts import ARTS
from panelwright.book import booklet_order, choose_sheet
from panelwright.checks import ComicError
from panelwright.cli import app
from panelwright.layout import lay_out
from panelwright.lettering import set_words
from panelwright.project import SIZES, Project, create_project, load_style, parse_size
from panelwright.script import load_script

EXAMPLE = Path(__file__).parent.parent / "example"


@pytest.fixture
def comic(tmp_path):
    create_project(tmp_path / "comics", "a5", "one")
    return tmp_path / "comics"


def write(comic: Path, text: str) -> Path:
    path = comic / "issues" / "one" / "script.yml"
    path.write_text(text, encoding="utf-8")
    return path


def placed(comic: Path, text: str):
    return lay_out(load_script(write(comic, text)).pages[0], (148, 210), 8, 3)


def run(*args):
    return CliRunner().invoke(app, [str(a) for a in args])


# Layout


def test_shares_fill_the_page(comic):
    a, b, c = placed(
        comic,
        "pages: [{rows: [{height: 2, panels: [{scene: a}]}, {panels: [{width: 3}, {width: 1}]}]}]",
    )
    assert a.rect.h == pytest.approx(2 * b.rect.h)
    assert b.rect.w == pytest.approx(3 * c.rect.w)
    assert a.rect.right == pytest.approx(140) and c.rect.right == pytest.approx(140)
    assert c.rect.bottom == pytest.approx(202)
    assert b.rect.y - a.rect.bottom == pytest.approx(3)


def test_nested_rows_line_up_and_are_numbered_in_reading_order(comic):
    items = placed(
        comic,
        "pages: [{rows: [{panels: [{scene: t}, {rows: [{panels: [{}]}, {panels: [{}]}]}, {}]}]}]",
    )
    assert [p.panel.id for p in items] == ["p01-01", "p01-02", "p01-03", "", "p01-04"]
    tall, top, low = items[:3]
    assert tall.rect.y == top.rect.y
    assert tall.rect.bottom == pytest.approx(low.rect.bottom)


@pytest.mark.parametrize(
    ("layout", "count", "good"),
    [("splash", 1, True), ("splash", 2, False), ("grid-2x2", 4, True), ("grid-3x3", 8, False),
     ("tall-left", 4, True), ("tall-right", 3, True), ("tall-left", 1, False), ("strips", 5, True)],
)  # fmt: skip
def test_presets(comic, layout, count, good):
    text = f"pages: [{{layout: {layout}, panels: [{', '.join(['{}'] * count)}]}}]"
    if good:
        ids = [p.panel.id for p in placed(comic, text) if p.panel.id]
        assert ids == [f"p01-{n:02d}" for n in range(1, count + 1)]
    else:
        with pytest.raises(ComicError, match=layout):
            placed(comic, text)


def test_panels_too_small_to_use_are_refused(comic):
    with pytest.raises(ComicError, match="smaller than"):
        placed(comic, "pages: [{rows: [{height: 100, panels: [{}]}, {height: 1, panels: [{}]}]}]")


# Checking


def test_every_mistake_is_reported_at_once(comic):
    path = write(
        comic,
        """
pages:
  - rows:
      - height: 0
        panels:
          - {captoins: [x], focus: [2, 0]}
          - captions: [{text: hello, at: nowhere}, Quiet: eyes]
            balloons: [{text: hi, kind: yell}]
  - layout: spiral
    panels: [{}]
""",
    )
    with pytest.raises(ComicError) as e:
        load_script(path)
    for part in ("row 1, height", "captoins", "focus", "nowhere", "colon", "yell", "spiral"):
        assert part in str(e.value)


@pytest.mark.parametrize(
    "text", ["", "pages: []", "[1, 2]", "pages: 3", "pages: [x]", "a: [", "pages: [{layout: [a]}]"]
)
def test_odd_files_give_messages(comic, text):
    with pytest.raises(ComicError):
        load_script(write(comic, text))


def test_sizes():
    assert parse_size("120x180") == (120, 180)
    assert parse_size([120, 180]) == (120, 180)
    for bad in ("a6", "0x10", [1], True, None):
        with pytest.raises(ComicError):
            parse_size(bad)


def test_bad_style_is_reported(comic):
    (comic / "style.yml").write_text("size: b5\nink: red\nlettering: {caption: {font: nope}}\nx: 1")
    with pytest.raises(ComicError) as e:
        load_style(comic / "style.yml")
    for part in ("page size", "ink", "nope", "'x'"):
        assert part in str(e.value)


# Lettering


def words(comic, panel: str):
    items = placed(comic, f"pages: [{{layout: splash, panels: [{panel}]}}]")
    return items, *set_words(items, Project(comic).style())


def test_boxes_at_one_anchor_stack_in_reading_order(comic):
    _, boxes, warnings = words(
        comic,
        "{captions: [a, b, {text: c, at: bottom-left}, {text: d, at: bottom-left}], "
        "balloons: [{text: e, at: top-left}]}",
    )
    assert not warnings
    top = sorted(boxes, key=lambda b: b.rect.y)
    assert [b.words.text for b in top] == ["a", "b", "e", "c", "d"]
    assert not any(a.rect.overlaps(b.rect) for a in boxes for b in boxes if a is not b)


def test_no_word_is_lost_and_boxes_stay_inside(comic):
    text = "one two three four five six seven eight nine ten " * 8
    for kind in ("speech", "thought", "whisper"):
        items, (box,), _ = words(
            comic, f"{{balloons: [{{text: {text}, kind: {kind}, at: [1, 1]}}]}}"
        )
        assert " ".join(box.lines).split() == text.split()
        panel = items[0].rect
        assert box.rect.right <= panel.right and box.rect.bottom <= panel.bottom
        assert len(box.lines) > 1


def test_words_shrink_then_give_up_with_a_warning(comic):
    _, (box,), warnings = words(comic, f"{{captions: [{'many words ' * 600}]}}")
    assert 6 <= box.size < 8 and "smaller" in warnings[0]
    _, boxes, warnings = words(comic, f"{{captions: [{'many words ' * 2000}]}}")
    assert not boxes and "left out" in warnings[0]


def test_other_warnings(comic):
    assert (
        "covers" in words(comic, "{captions: [{text: a, at: [0, 0]}, {text: b, at: [0, 0]}]}")[2][0]
    )
    assert "has no" in words(comic, "{captions: [漢]}")[2][0]
    assert (
        "inside" in words(comic, "{balloons: [{text: a, at: [0.5, 0.5], tail: [0.5, 0.5]}]}")[2][0]
    )
    with pytest.raises(ComicError, match="scrawl"):
        words(comic, "{captions: [{text: a, style: scrawl}]}")


# Books


def test_booklet_order():
    assert booklet_order(8) == [(8, 1), (2, 7), (6, 3), (4, 5)]
    assert booklet_order(3) == [(4, 1), (2, 3)]


def test_sheets():
    chosen = {name: choose_sheet(size, None) for name, size in SIZES.items()}
    assert chosen == {"a5": "a4", "half-letter": "letter", "pack-in": "a4", "us-comic": "a3"}
    assert choose_sheet(SIZES["pack-in"], "letter") == "letter"
    for size, name in ((SIZES["us-comic"], "a4"), ((300, 400), None), (SIZES["a5"], "napkin")):
        with pytest.raises(ComicError):
            choose_sheet(size, name)


# Commands


def test_new_never_overwrites(tmp_path):
    folder = tmp_path / "c"
    assert run("new", folder, "--size", "pack-in").exit_code == 0
    assert load_style(folder / "style.yml").size == SIZES["pack-in"]
    before = (folder / "style.yml").read_text()
    assert run("new", folder, "--size", "a5").exit_code == 1
    assert (folder / "style.yml").read_text() == before
    assert run("new", tmp_path / "d", "--issue", "../x").exit_code == 1
    assert not (tmp_path / "d").exists()


def test_page_builds_replaces_and_clears(comic):
    pages = comic / "issues" / "one" / "pages"
    assert run("page", "--project", comic).exit_code == 0
    assert [p.name for p in sorted(pages.iterdir())] == ["page-01.png", "page-02.png"]
    with Image.open(pages / "page-01.png") as image:
        assert abs(image.width - 1748) <= 1 and abs(image.height - 2480) <= 1
    write(comic, "pages: [{layout: splash, panels: [{}]}]")
    assert run("page", "--project", comic).exit_code == 0
    assert [p.name for p in pages.iterdir()] == ["page-01.png"]
    assert run("page", "-n", 5, "--project", comic).exit_code == 1


def test_pictures_replace_placeholders_and_follow_the_focus(comic):
    picture = Image.new("RGB", (4000, 1000), "#ff0000")
    picture.paste("#0000ff", (2000, 0, 4000, 1000))
    picture.save(comic / "wide.png")
    panels = comic / "issues" / "one" / "panels"
    panels.mkdir()
    Image.new("RGB", (2000, 2000), "#00ff00").save(panels / "p02-01.png")
    write(
        comic,
        "pages: [{layout: splash, panels: [{picture: wide.png, focus: [0.9, 0.5]}]},"
        "{layout: splash, panels: [{}]}]",
    )
    result = run("page", "--project", comic)
    assert result.exit_code == 0 and "no picture" not in result.output
    assert "dots an inch" in result.output  # 1000 dots over 194 mm
    for n, channel in ((1, 2), (2, 1)):
        with Image.open(comic / "issues" / "one" / "pages" / f"page-{n:02d}.png") as page:
            assert page.getpixel((400, 1200))[channel] > 245
    write(comic, "pages: [{layout: splash, panels: [{picture: gone.png}]}]")
    assert "gone.png" in run("page", "--project", comic).output


def test_book(comic, monkeypatch):
    monkeypatch.chdir(comic.parent)  # finds ./comics
    result = run("book")
    assert result.exit_code == 0, result.output
    folder = comic / "issues" / "one" / "book"
    reading, booklet = folder / "one.pdf", folder / "one-booklet.pdf"
    first = booklet.read_bytes()
    pdf = pypdfium2.PdfDocument(reading)
    assert len(pdf) == 2
    assert "Words in a box." in pdf[0].get_textpage().get_text_range()
    pdf.close()
    pdf = pypdfium2.PdfDocument(booklet)
    assert len(pdf) == 2
    assert pdf[0].get_size() == pytest.approx((297 * 72 / 25.4, 210 * 72 / 25.4), abs=0.1)
    # Page 1 is on the right of the outer side.
    right = pdf[0].get_textpage().get_text_bounded(left=421)
    assert "Words in a box." in right
    pdf.close()
    run("book")
    assert booklet.read_bytes() == first


def test_example_has_no_warnings(tmp_path):
    import shutil

    shutil.copytree(EXAMPLE, tmp_path / "example")
    result = run("page", "--project", tmp_path / "example")
    assert result.exit_code == 0 and "Check" not in result.output


# Art styles


def test_a_comic_starts_from_an_art_style_and_may_use_its_own_words(tmp_path):
    folder = tmp_path / "c"
    assert run("new", folder, "--art", "newsprint").exit_code == 0
    path = folder / "style.yml"
    assert load_style(path).words == ARTS["newsprint"].words
    path.write_text("art: newsprint\nwords: charcoal on grey paper\n")
    style = load_style(path)
    assert (style.words, style.negative) == ("charcoal on grey paper", ARTS["newsprint"].negative)
    path.write_text("words: charcoal\n")
    assert load_style(path).negative == ""
    path.write_text("art: crayon\n")
    with pytest.raises(ComicError, match="newsprint"):
        load_style(path)
    assert "crayon" in run("new", tmp_path / "d", "--art", "crayon").output
    assert ARTS["photo"].words in run("styles").output
