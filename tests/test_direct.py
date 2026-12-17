"""Dragging words, tails and panel edges on the page."""

import shutil
from pathlib import Path

import pytest
from test_pictures import comic, limn  # noqa: F401  (fixtures)
from test_serve import app, ok  # noqa: F401  (fixtures)

from panelwright import pictures

KETTLE = Path(__file__).parent.parent / "example" / "issues" / "kettle"


@pytest.fixture
def kettle(app):  # noqa: F811
    (app.root / "issues" / "kettle").mkdir()
    shutil.copyfile(KETTLE / "script.yml", app.root / "issues" / "kettle" / "script.yml")

    class Comic:
        path = app.root / "issues" / "kettle" / "script.yml"

        def look(self):
            found = ok(app.get("/api/state?issue=kettle"))["issue"]
            assert "error" not in found, found
            return found

        def page(self, number):
            return next(p for p in self.look()["pages"] if p["number"] == number)

        def words(self, number, text):
            return next(w for w in self.page(number)["words"] if text in w["text"])

        def post(self, url, **body):
            return app.post(
                url, json={"issue": "kettle", "version": self.look()["version"], **body}
            )

        def place(self, number, said, what, to=None, **more):
            w = self.words(number, said)
            where = {k: w[k] for k in ("holder", "list", "index")}
            return ok(self.post("/api/place", page=number, what=what, to=to, **where, **more))

        def edge(self, number, n, to):
            edge = self.page(number)["edges"][n]
            return ok(self.post("/api/edge", page=number, path=edge["path"], to=to))

    return Comic()


def middle(words):
    x, y, w, h = words["rect"]
    return x + w / 2, y + h / 2


def test_words_go_where_they_are_dropped_and_back(kettle):
    first = kettle.path.read_text()
    made = kettle.place(1, "Forty miles", "move", [0.5, 0.4])
    now = kettle.words(1, "Forty miles")
    assert middle(now) == pytest.approx((0.5, 0.4), abs=0.005) and now["placed"]
    text = kettle.path.read_text()
    assert "# A panel can hold rows of its own." in text  # the person's comments are kept
    body = {"issue": "kettle", "version": made["version"], "text": made["undo"]}
    assert made["undo"] == first and body["version"] == kettle.look()["version"]
    kettle.place(1, "Forty miles", "auto")
    assert not kettle.words(1, "Forty miles")["placed"]


def test_a_caption_over_a_group_of_panels_moves(kettle):
    kettle.place(2, "better time", "move", [0.5, 0.8])
    assert middle(kettle.words(2, "better time")) == pytest.approx((0.5, 0.8), abs=0.005)


def test_a_tail_is_aimed_taken_away_and_put_back(kettle):
    kettle.place(2, "Ten minutes", "tail", [0.3, 0.5])
    assert kettle.words(2, "Ten minutes")["tip"] == pytest.approx([0.3, 0.5], abs=0.005)
    kettle.place(2, "Ten minutes", "no-tail")
    assert kettle.words(2, "Ten minutes")["tip"] is None
    words = kettle.words(1, "Forty miles")
    where = {k: words[k] for k in ("holder", "list", "index")}
    reply = kettle.post("/api/place", page=1, what="tail", to=[0.5, 0.5], **where)
    assert reply.status_code == 400  # a caption has none


def test_words_are_made_wider_and_narrower_from_their_left_side(kettle):
    was = kettle.words(2, "Ten minutes")
    kettle.place(2, "Ten minutes", "move", [0.5, 0.2])
    left, top, wide, high = kettle.words(2, "Ten minutes")["rect"]
    kettle.place(2, "Ten minutes", "width", value=0.45)
    now = kettle.words(2, "Ten minutes")
    assert now["rect"][0] == pytest.approx(left, abs=0.005)
    assert now["rect"][1] == pytest.approx(top, abs=0.005)
    assert now["rect"][2] > wide * 1.4 and now["rect"][3] < high
    kettle.place(2, "Ten minutes", "width", value=0.01)  # too narrow for its longest word
    now = kettle.words(2, "Ten minutes")
    assert now["size"] == was["size"] and now["rect"][2] < wide


def test_letters_and_shapes_change(kettle):
    kettle.place(2, "Ten minutes", "size", value=12)
    kettle.place(2, "Ten minutes", "kind", text="shout")
    now = kettle.words(2, "Ten minutes")
    assert (now["size"], now["sized"], now["kind"]) == (12, True, "shout")
    kettle.place(2, "Ten minutes", "size")
    kettle.place(2, "Ten minutes", "kind", text="speech")
    assert kettle.words(2, "Ten minutes")["size"] == 8
    assert "size:" not in kettle.path.read_text() and "kind: speech" not in kettle.path.read_text()


def test_words_are_added_changed_and_removed(kettle):
    first = kettle.page(2)["words"]
    made = ok(kettle.post("/api/words", page=2, list="balloons", to=[0.5, 0.3]))
    assert made["spot"] == {"holder": "p02-01", "list": "balloons", "index": 1}
    new = kettle.words(2, "New words")
    assert middle(new) == pytest.approx((0.5, 0.3), abs=0.005) and new["tip"]
    assert "who: keeper" in kettle.path.read_text()
    kettle.place(2, "New words", "text", text="yes: no")
    assert kettle.words(2, "yes: no")
    kettle.place(2, "yes: no", "remove")
    assert kettle.page(2)["words"] == first
    made = ok(kettle.post("/api/words", page=3, list="captions", to=[0.8, 0.5]))
    assert made["spot"] == {"holder": "p03-03", "list": "captions", "index": 0}  # its first
    kettle.place(3, "New words", "remove")
    for to in ([0.01, 0.01], [0.5, 0.2]):
        reply = kettle.post("/api/words", page=2, list="nonsense", to=to)
        assert reply.status_code == 400


def test_moving_one_leaves_the_others_where_they_are(kettle):
    text = kettle.path.read_text().replace(
        '- {text: "The other was the kettle.", at: bottom-right}', '- "The other was the kettle."'
    )
    kettle.path.write_text(text)
    before = kettle.words(1, "The other")["rect"]
    kettle.place(1, "Forty miles", "move", [0.5, 0.6])
    assert kettle.words(1, "The other")["rect"] == pytest.approx(before, abs=0.002)


@pytest.mark.parametrize("page", [2, 3, 4])
def test_every_edge_moves_and_nothing_else_does(kettle, page):
    """Page 3 is a named layout, with a group inside it, and is written out as rows."""
    for n in range(len(kettle.page(page)["edges"])):
        before = kettle.page(page)
        edge = before["edges"][n]
        to = (edge["at"] + edge["high"]) / 2
        kettle.edge(page, n, to)
        after = kettle.page(page)
        assert [p["id"] for p in after["panels"]] == [p["id"] for p in before["panels"]]
        assert [w["text"] for w in after["words"]] == [w["text"] for w in before["words"]]
        assert after["edges"][n]["at"] == pytest.approx(to, abs=0.003)
        inside = tuple(edge["path"])
        for old, new in zip(before["edges"], after["edges"], strict=True):
            assert old["path"] == new["path"]
            nested = len(old["path"]) > len(inside)
            if old is not edge and not nested:
                assert new["at"] == pytest.approx(old["at"], abs=0.003)
    assert kettle.page(page)["layout"] == ""


def test_an_edge_stops_before_a_panel_is_too_small(kettle):
    kettle.edge(3, 0, 0.0)
    page = kettle.page(3)
    assert min(p["rect"][2] for p in page["panels"]) * 148 == pytest.approx(12, abs=0.2)


def test_an_old_view_of_the_script_changes_nothing(app, kettle):  # noqa: F811
    first = kettle.path.read_text()
    body = {"issue": "kettle", "version": "old", "page": 3, "path": [0, 0], "to": 0.5}
    assert app.post("/api/edge", json=body).status_code == 409
    assert kettle.path.read_text() == first


def test_services_that_ignore_references_are_known():
    assert pictures.takes_refs({"provider": "swarmui"})
    assert pictures.takes_refs({"provider": "shed", "type": "swarmui"})
    for name in ("openai", "openai-compatible", "gemini", "imagen"):
        assert not pictures.takes_refs({"provider": name})
