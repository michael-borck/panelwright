import struct

import pytest
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)
from test_serve import app, ok  # noqa: F401  (fixture)

from panelwright import fonts
from panelwright.checks import ComicError
from panelwright.project import builtin_font, load_style


def collection(*files):
    """Fonts packed in one file, as macOS keeps many of its own."""
    head = b"ttcf" + struct.pack(">HHI", 1, 0, len(files))
    at, starts, body = len(head) + 4 * len(files), [], b""
    for data in files:
        start = at + len(body)
        starts.append(start)
        (count,) = struct.unpack(">H", data[4:6])
        rows = b""
        for n in range(count):
            tag, check, place, size = struct.unpack(">4sIII", data[12 + 16 * n : 28 + 16 * n])
            rows += struct.pack(">4sIII", tag, check, place + start, size)
        body += data[:12] + rows + data[12 + 16 * count :]
        body += b"\0" * (-len(body) % 4)
    return head + struct.pack(f">{len(starts)}I", *starts) + body


@pytest.fixture
def computer(tmp_path, monkeypatch):
    """A computer with a font by itself, two in a collection, and one broken file."""
    folder = tmp_path / "system"
    folder.mkdir()
    plain, bold, hand = (
        builtin_font(n).read_bytes() for n in ("comic-neue", "comic-neue-bold", "patrick-hand")
    )
    (folder / "hand.ttf").write_bytes(hand)
    (folder / "neue.ttc").write_bytes(collection(plain, bold))
    (folder / "broken.ttf").write_bytes(b"\x00\x01\x00\x00\xff")
    monkeypatch.setattr(fonts, "_places", lambda: [folder, tmp_path / "none"])
    fonts.installed.cache_clear()
    yield folder
    fonts.installed.cache_clear()


def test_installed_fonts_are_found_and_taken_out_of_collections(computer, tmp_path):
    assert list(fonts.installed()) == ["Comic Neue", "Comic Neue Bold", "Patrick Hand"]
    kept = {n: fonts.keep_font(tmp_path, n, fonts.read_installed(n)) for n in fonts.installed()}
    assert kept["Comic Neue Bold"] == "fonts/Comic-Neue-Bold.ttf"
    bold, plain = (fonts.read_installed(n) for n in ("Comic Neue Bold", "Comic Neue"))
    assert bold != plain
    with pytest.raises(ComicError):
        fonts.read_installed("../hand")


def test_only_a_font_that_works_is_kept_and_none_is_replaced(tmp_path):
    hand, bangers = (builtin_font(n).read_bytes() for n in ("patrick-hand", "bangers"))
    for data in (b"", b"OTTO rest", b"not a font at all", hand[:3000], png()):
        with pytest.raises(ComicError):
            fonts.keep_font(tmp_path, "x.ttf", data)
    assert not list(tmp_path.glob("fonts/*"))
    assert fonts.keep_font(tmp_path, "../../My Font!.ttf", hand) == "fonts/My-Font.ttf"
    assert fonts.keep_font(tmp_path, "My Font.ttf", hand) == "fonts/My-Font.ttf"
    assert fonts.keep_font(tmp_path, "My Font.ttf", bangers) == "fonts/My-Font-2.ttf"


def test_the_app_sets_and_resets_lettering(app, computer):  # noqa: F811
    path = app.root / "style.yml"

    def shown(name):
        look = ok(app.get("/api/state"))["look"]
        return next(x for x in look["lettering"] if x["name"] == name)

    assert (shown("title")["font"], shown("title")["changed"]) == ("bangers", False)
    ok(app.post("/api/lettering", json={"name": "title", "size": 40, "colour": "#ffcc00"}))
    now = load_style(path).lettering["title"]
    assert (now.size, now.colour, now.font) == (40, "#ffcc00", builtin_font("bangers"))
    made = ok(app.post("/api/font/installed", json={"name": "Comic Neue Bold"}))
    ok(app.post("/api/lettering", json={"name": "balloon", **made}))
    assert load_style(path).lettering["balloon"].font == app.root / "fonts/Comic-Neue-Bold.ttf"
    sent = ok(
        app.post("/api/font?name=mine.ttf", content=builtin_font("patrick-hand").read_bytes())
    )
    ok(app.post("/api/lettering", json={"name": "back", **sent}))
    assert shown("back")["font"] == "fonts/mine.ttf" and shown("back")["changed"]
    ok(app.post("/api/lettering", json={"name": "back", "reset": True}))
    assert shown("back")["font"] == "comic-neue" and not shown("back")["changed"]
    before = path.read_text()
    for bad in ({"name": "title", "font": "fonts/none.ttf"}, {"name": "title", "colour": "red"},
                {"name": "hand", "reset": True}):  # fmt: skip
        assert app.post("/api/lettering", json=bad).status_code == 400
    assert path.read_text() == before
