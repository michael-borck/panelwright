"""Sound effects, and the print look over the pictures."""

import io

import pytest
from PIL import Image
from test_direct import kettle, middle  # noqa: F401  (fixtures)
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)
from test_serve import app, ok  # noqa: F401  (fixtures)

from panelwright.checks import ComicError
from panelwright.finish import LOOKS, finished
from panelwright.layout import lay_out
from panelwright.lettering import set_words
from panelwright.project import load_style
from panelwright.render import compose
from panelwright.script import TILT, load_script
from panelwright.story import split

PANEL = """title: Noise
pages:
  - layout: splash
    panels:
      - scene: a bell
        captions: [{text: "It rang.", at: middle}]
        effects: %s
"""


def boxes(folder, effects, style=""):
    (folder / "script.yml").write_text(PANEL % effects)
    (folder / "style.yml").write_text(f"size: a5\n{style}")
    look = load_style(folder / "style.yml")
    page = load_script(folder / "script.yml").pages[0]
    return set_words(lay_out(page, look.size, look.margin, look.gutter), look)


def test_effects_are_read_and_mistakes_are_told(tmp_path):
    found, warnings = boxes(tmp_path, "[Clang, {text: Tap, at: [0.2, 0.2], size: 12, tilt: -20}]")
    by = {b.words.text: b for b in found}
    assert by["Clang"].words.tilt == TILT and by["Clang"].lines == ["CLANG"]
    assert (by["Tap"].words.tilt, by["Tap"].size) == (-20, 12) and not warnings
    for bad in (
        "[{text: x, tilt: 91}]",
        "[{text: x, tilt: yes}]",
        "[{text: x, tail: [0, 0]}]",
        "x",
    ):
        with pytest.raises(ComicError, match="effect"):
            boxes(tmp_path, bad)


def test_an_effect_never_moves_the_words_people_read(tmp_path):
    alone, _ = boxes(tmp_path, "[]")
    both, _ = boxes(tmp_path, "[{text: Clang, at: middle}]")
    assert alone[0].rect == both[0].rect
    assert not both[0].rect.overlaps(both[1].rect)  # it found room of its own
    over, warnings = boxes(tmp_path, "[{text: Clang, at: [0.5, 0.5]}]")
    assert over[0].rect.overlaps(over[1].rect) and not warnings  # put there on purpose


def test_an_effect_shrinks_to_the_panel_and_may_cross_its_edge(tmp_path):
    found, warnings = boxes(tmp_path, "[{text: Kaboooooom, size: 200}]")
    assert found[1].rect.w <= 148 - 16 and "made smaller" in warnings[0]
    found, _ = boxes(tmp_path, "[{text: Kaboom, at: [1, 1]}]")
    assert 148 - 8 < found[1].rect.right <= 148.01


def test_effects_on_the_page_in_the_app(kettle):  # noqa: F811
    first = kettle.path.read_text()
    made = ok(kettle.post("/api/words", page=1, list="effects", to=[0.5, 0.5]))
    assert made["spot"]["list"] == "effects"
    now = kettle.words(1, "Bang!")
    assert middle(now) == pytest.approx((0.5, 0.5), abs=0.005)
    kettle.place(1, "Bang!", "tilt", value=-16)
    assert kettle.words(1, "Bang!")["tilt"] == -16
    before = kettle.words(1, "Bang!")
    kettle.place(1, "Bang!", "width", value=before["rect"][2] * 1.5)
    bigger = kettle.words(1, "Bang!")
    assert bigger["size"] > before["size"] * 1.4 and not kettle.page(1)["warnings"]
    assert bigger["rect"][:2] == pytest.approx(before["rect"][:2], abs=0.005)
    kettle.place(1, "Bang!", "width", value=1)  # as far as the panel lets it
    assert not kettle.page(1)["warnings"]
    kettle.place(1, "Bang!", "tilt", value=TILT)
    assert "tilt" not in kettle.path.read_text()
    kettle.place(1, "Bang!", "remove")
    assert kettle.path.read_text() == first
    w = kettle.words(1, "Forty miles")
    where = {k: w[k] for k in ("holder", "list", "index")}
    assert kettle.post("/api/place", page=1, what="tilt", value=5, **where).status_code == 400


def test_sounds_in_a_story():
    plan = split(
        "Sound: Clang!\nMia: What was that?\n\n(Sound: Drip)\nIt was late.\n\nA sound: soft."
    )
    one, two, three = plan.pages[0].panels
    assert one.effects == ["Clang!"] and [b.who for b in one.balloons] == ["mia"]
    assert two.effects == ["Drip"] and two.captions == ["It was late."] and not two.scene
    assert three.captions == ["A sound: soft."] and not three.effects


def test_the_print_look_is_the_same_every_time_and_keeps_the_picture(tmp_path):
    grey = Image.linear_gradient("L").resize((300, 200)).convert("RGB")
    for look in set(LOOKS) - {"none"}:
        one, two = (finished(grey, look, (150, 100)) for _ in range(2))
        assert one.size == (150, 100) and one.tobytes() == two.tobytes()
        light, dark = (one.crop(b).resize((1, 1), Image.BOX).getpixel((0, 0))[1]
                       for b in ((0, 80, 150, 100), (0, 0, 150, 20)))  # fmt: skip
        assert light > 200 and dark < 60  # it is still that picture


def test_every_panel_gets_dots_of_one_size(tmp_path):
    """A picture of few dots is enlarged first, or its printed dots would be big and soft."""
    (tmp_path / "panels").mkdir()
    Image.new("RGB", (300, 426), "#88aacc").save(tmp_path / "panels/p01-01.png")
    for look, wide in (("none", 290), ("dots", 1559)):
        boxes(tmp_path, "[]", f"print_look: {look}\n")
        script, style = load_script(tmp_path / "script.yml"), load_style(tmp_path / "style.yml")
        picture = compose(script.pages[0], style, tmp_path, tmp_path).pictures["p01-01"]
        assert picture.getSize()[0] == pytest.approx(wide, abs=2)


def test_the_print_look_in_the_app(app):  # noqa: F811
    (app.root / "map.png").write_bytes(png())
    ok(app.post("/api/look", json={"print_look": "dots"}))
    assert ok(app.get("/api/state"))["look"]["print_look"] == "dots"
    assert app.post("/api/look", json={"print_look": "foil"}).status_code == 400
    page = app.get("/api/page/one/1.png")
    assert page.status_code == 200 and Image.open(io.BytesIO(page.content)).width > 500
    ok(app.post("/api/look", json={"print_look": None}))
    assert ok(app.get("/api/state"))["look"]["print_look"] == "none"
