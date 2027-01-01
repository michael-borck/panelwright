import json

import pytest
from test_direct import kettle  # noqa: F401  (fixture)
from test_pictures import comic, good, limn, png, run  # noqa: F401  (fixtures)
from test_serve import app  # noqa: F401  (fixture)

from panelwright.book import for_folding
from panelwright.checks import ComicError
from panelwright.edit import keep_covers, set_cover
from panelwright.layout import lay_out
from panelwright.matter import draft_ai_note
from panelwright.project import load_style
from panelwright.render import ComposedPage, compose
from panelwright.script import load_script

STORY = """\
title: The Tide
pages:
  - layout: splash
    panels: [{name: sea, scene: the sea}]
"""


@pytest.fixture
def path(comic):  # noqa: F811
    path = comic / "issues/one/script.yml"
    path.write_text(STORY)
    return path


def test_a_cover_is_made_changed_and_removed(path):
    set_cover(path, "cover", {}, load_script)
    set_cover(path, "", {"tagline": "It comes back: always", "author": "A. Person"}, load_script)
    set_cover(path, "back", {"ai": "None.", "credits": ["Story: A. Person", "Tea: B"]}, load_script)
    assert [line.split(":")[0] for line in path.read_text().splitlines() if line[0] not in " -"] == [
        "title", "tagline", "author", "cover", "pages", "back",
    ]  # fmt: skip
    script = load_script(path)
    assert [p.name for p in script.book] == ["cover", "page-01", "back"]
    assert [p.number for p in script.pages] == [1]
    assert script.cover.matter.tagline == "It comes back: always"
    assert script.back.matter.credits == ["Story: A. Person", "Tea: B"]
    set_cover(path, "cover", None, load_script)
    set_cover(path, "back", {"credits": []}, load_script)
    script = load_script(path)
    assert script.cover is None and script.back.matter.credits == []
    for part, values in (("spine", {}), ("cover", {"ai": "no"}), ("", None)):
        with pytest.raises(ComicError):
            set_cover(path, part, values, load_script)


def test_a_cover_fills_the_page_and_its_words_fit(comic, path):  # noqa: F811
    set_cover(
        path, "", {"title": "An Extraordinarily Long Title about Lighthousekeeping"}, load_script
    )
    set_cover(path, "cover", {}, load_script)
    set_cover(path, "back", {"text": "word " * 900}, load_script)
    style, script = load_style(comic / "style.yml"), load_script(path)
    [item] = lay_out(script.cover, style.size, style.margin, style.gutter)
    assert (item.rect.w, item.rect.h) == style.size
    page = compose(script.cover, style, comic, path.parent)
    assert not page.warnings
    assert all(b.rect.x >= 0 and b.rect.bottom <= style.size[1] for b in page.blocks)
    assert "more words" in compose(script.back, style, comic, path.parent).warnings[-1]


def test_a_title_shrinks_a_little_before_it_takes_another_line(comic, path):  # noqa: F811
    set_cover(path, "cover", {}, load_script)
    style = load_style(comic / "style.yml")
    found = []
    for title in ("Tide", "The Tide Comes Back", "The Night the Tide Did Not Come Back at All"):
        set_cover(path, "", {"title": title}, load_script)
        line = compose(load_script(path).cover, style, comic, path.parent).blocks[0].parts[0]
        found.append((len(line.lines), line.size))
    assert found[0] == (1, 72) and found[1][0] == 1 and found[1][1] < 72
    assert found[2][0] > 1


def test_only_a_cover_asks_for_room_for_the_title(comic, path, limn):  # noqa: F811
    path.write_text(STORY + "cover: {scene: a gull}\nback: {scene: a shell}\n")
    asked = {}
    for name in ("cover", "sea", "back"):
        good(run(comic, "panel", name, "-c", 1))
        asked[name] = limn.calls[-1]["prompt"]
    assert "lower two thirds" in asked["cover"] and "title" not in asked["cover"].lower()
    assert "thirds" not in asked["sea"] + asked["back"]


@pytest.mark.parametrize(
    ("names", "whole"),
    [
        (["cover", "1", "2", "back"], ["cover", "1", "2", "back"]),
        (["cover", "1", "2", "3", "4", "back"], ["cover", None, "1", "2", "3", "4", None, "back"]),
        (["cover", "1", "back"], ["cover", None, "1", "back"]),
        (["1", "back"], ["1", None, None, "back"]),
        (["1", "2", "3"], ["1", "2", "3", None]),
    ],
)
def test_blanks_go_inside_the_covers(names, whole):
    pages = [ComposedPage(0, [], [], {}, [], name=n) for n in names]
    assert [p and p.name for p in for_folding(pages)] == whole


def test_the_ai_note_says_only_what_the_records_show(path):
    panels = path.parent / "panels"
    panels.mkdir(exist_ok=True)
    (panels / "sea.png").write_bytes(png())
    assert draft_ai_note(load_script(path), path.parent) == ""
    (panels / "sea.json").write_text(json.dumps({"model": "Flux/klein.safetensors"}))
    assert draft_ai_note(load_script(path), path.parent).startswith(
        "The pictures were made with an AI image model (klein)."
    )
    set_cover(path, "cover", {}, load_script)
    (panels / "cover.png").write_bytes(png())
    assert "1 of the 2 pictures was made" in draft_ai_note(load_script(path), path.parent)


def test_a_new_split_keeps_the_covers(path):
    old = STORY + "author: A\ncover: {scene: a gull}\nback: {ai: Yes}\n"
    path.write_text(keep_covers(STORY.replace("Tide", "Ebb"), old))
    script = load_script(path)
    assert (script.title, script.author) == ("The Ebb", "A")
    assert script.cover.matter.title == "The Ebb" and script.back.matter.ai


def test_the_app_shows_and_changes_the_covers(kettle, app):  # noqa: F811
    pages = kettle.look()["pages"]
    assert [p["name"] for p in pages] == [
        "Cover",
        "Page 1",
        "Page 2",
        "Page 3",
        "Page 4",
        "Back page",
    ]
    for number in (0, -1):
        assert app.get(f"/api/page/kettle/{number}.png").status_code == 200
    assert kettle.post("/api/cover", part="back", values=None).status_code == 200
    made = kettle.post("/api/cover", part="back", values={})
    assert made.status_code == 200
    assert kettle.look()["pages"][-1]["name"] == "Back page"
    # The cover's picture is changed as any panel's is.
    new = {
        "position": "cover",
        "name": "",
        "scene": "a gull",
        "characters": [],
        "things": [],
        "captions": [],
        "balloons": [],
        "effects": [],
    }
    assert kettle.post("/api/panel", **new).status_code == 200
    assert kettle.look()["pages"][0]["panels"][0]["scene"] == "a gull"
