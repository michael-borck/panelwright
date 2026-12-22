"""The app's server, with the fake limn from test_pictures."""

import io
import json
import threading
import time

import pytest
from fastapi.testclient import TestClient
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)

from panelwright.project import Project
from panelwright.serve import create_app

COAT = {"kind": "character", "name": "ann", "look": "coat"}


@pytest.fixture
def app(comic, limn, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("PANELWRIGHT_CONFIG", str(tmp_path / "help.yaml"))
    with TestClient(
        create_app(Project(comic)), base_url="http://127.0.0.1", headers={"X-Panelwright": "1"}
    ) as client:
        client.root = comic
        yield client


def finish(app):
    for _ in range(200):
        jobs = app.get("/api/jobs").json()
        if all(j["state"] not in ("waiting", "working") for j in jobs):
            return jobs
        time.sleep(0.02)
    raise AssertionError(jobs)


def ok(reply):
    assert reply.status_code == 200, reply.text
    return reply.json()


def base(app):
    cast = {c["name"]: c for c in ok(app.get("/api/state"))["cast"]}
    return cast["ann"]["looks"][0]["views"][0]


def test_only_the_app_on_this_computer_may_use_it(app):
    assert app.get("/").status_code == 200
    assert app.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    bare = TestClient(app.app, base_url="http://127.0.0.1")
    assert bare.post("/api/pick", json={"slot": COAT, "number": 1}).status_code == 403
    for path in ("style.yml", "../secret.png", "%2e%2e/secret.png", "issues/one/script.yml"):
        (app.root.parent / "secret.png").write_bytes(png())
        assert app.get(f"/file/{path}").status_code in (400, 404)


def test_make_pick_change_and_make_more(app, limn):  # noqa: F811
    ok(app.post("/api/make", json={"slot": COAT, "count": 2}))
    assert finish(app)[0]["made"] == [1, 2]
    ok(app.post("/api/pick", json={"slot": COAT, "number": 2}))
    assert base(app)["number"] == 2
    assert app.get(base(app)["chosen"]).headers["content-type"] == "image/png"

    ok(app.post("/api/make", json={"slot": COAT, "count": 1}))
    ok(app.post("/api/make", json={"slot": COAT, "count": 1, "change": "a hat", "start": 1}))
    finish(app)
    seeds = [c["settings"]["seed"] for c in limn.calls]
    assert seeds == [7, 8, 9, 10]  # the character's own seed, then on from it
    assert limn.calls[-1]["prompt"].startswith("A hat.")
    assert len(base(app)["candidates"]) == 4


def test_mistakes_are_explained_and_bad_jobs_do_not_stop_the_queue(app, limn):  # noqa: F811
    view = {**COAT, "view": "front"}
    reply = app.post("/api/make", json={"slot": view})
    assert reply.status_code == 400 and "no base picture" in reply.json()["error"]
    limn.fail_after = 0
    ok(app.post("/api/make", json={"slot": COAT, "count": 1}))
    assert "went away" in finish(app)[0]["error"]
    limn.fail_after = None
    ok(app.post("/api/make", json={"slot": COAT, "count": 1}))
    assert finish(app)[1]["state"] == "done"


def test_upload_then_use_it_in_a_panel(app, limn):  # noqa: F811
    query = "kind=character&name=ann&look=coat"
    assert ok(app.post(f"/api/upload?{query}", content=png("#123456")))["number"] == 1
    assert app.post(f"/api/upload?{query}", content=b"words").status_code == 400
    ok(app.post("/api/make", json={"slot": {"kind": "panel", "name": "hello"}, "count": 1}))
    job = finish(app)[0]
    assert job["state"] == "done" and any("only a base" in n for n in job["notes"])


def test_edits_keep_comments_and_refuse_what_cannot_be_read(app):
    style = app.root / "style.yml"
    ok(app.post("/api/look", json={"art": "pixel", "words": "my: own words"}))
    assert "# How this comic looks" in style.read_text()
    assert ok(app.get("/api/state"))["look"]["words"] == "my: own words"
    before = style.read_text()
    assert app.post("/api/look", json={"art": "crayon"}).status_code == 400
    assert app.post("/api/look", json={"candidates": 99}).status_code == 400
    assert style.read_text() == before
    ok(app.post("/api/look", json={"words": None}))
    assert "pixel art" in Project(app.root).style().words

    ok(app.post("/api/describe", json={**COAT, "description": "yes"}))
    assert ok(app.get("/api/state"))["cast"][0]["looks"][0]["description"] == "yes"
    new = {"kind": "thing", "name": "lamp", "description": "a brass lamp"}
    ok(app.post("/api/cast", json=new))
    assert app.post("/api/cast", json=new).status_code == 400
    assert app.post("/api/cast", json={**new, "name": "../x"}).status_code == 400


def test_the_script_is_saved_only_if_it_loads_and_nobody_else_changed_it(app):
    issue = ok(app.get("/api/state"))["issue"]
    path = app.root / "issues/one/script.yml"
    save = {"issue": "one", "version": issue["version"]}
    reply = app.post("/api/script", json={**save, "text": "pages: [{rows: 3}]"})
    assert reply.status_code == 400 and "script.yml" in reply.json()["error"]
    assert path.read_text() == issue["text"]
    scene = {"issue": "one", "position": "p01-02", "scene": "rain: heavy"}
    ok(app.post("/api/scene", json=scene))
    panels = ok(app.get("/api/state"))["issue"]["pages"][0]["panels"]
    assert [p["scene"] for p in panels][:2] == ["she waves", "rain: heavy"]
    assert app.post("/api/script", json={**save, "text": issue["text"]}).status_code == 409
    assert not list(path.parent.glob(".*.new"))


def test_pages_and_books_are_drawn(app):
    (app.root / "map.png").write_bytes(png())
    reply = app.get("/api/page/one/1.png")
    assert reply.status_code == 200 and reply.content.startswith(b"\x89PNG")
    made = ok(app.post("/api/book", json={"issue": "one"}))
    assert app.get(made["reading"]).content.startswith(b"%PDF")
    assert app.get("/api/page/one/9.png").status_code == 400
    assert app.get("/sample/newsprint.jpg").status_code == 200
    assert io.BytesIO(app.get("/sample/pixel.jpg").content).read(2) == b"\xff\xd8"


def test_removing_a_picture_and_putting_it_back(app, limn):  # noqa: F811
    ok(app.post("/api/make", json={"slot": COAT, "count": 2}))
    finish(app)
    ok(app.post("/api/pick", json={"slot": COAT, "number": 2}))
    was = {p: p.read_bytes() for p in (app.root / "characters").rglob("*") if p.is_file()}
    gone = ok(app.post("/api/picture/remove", json={"slot": COAT, "number": 2}))["token"]
    now = base(app)  # the one in use, so nothing is now
    assert now["chosen"] is None and [c["number"] for c in now["candidates"]] == [1]
    ok(app.post("/api/restore", json={"token": gone}))
    assert {p: p.read_bytes() for p in (app.root / "characters").rglob("*") if p.is_file()} == was
    ok(app.post("/api/pick", json={"slot": COAT, "number": 1}))
    ok(app.post("/api/picture/remove", json={"slot": COAT, "number": 2}))
    assert base(app)["number"] == 1
    for bad in (9, 2):
        assert (
            app.post("/api/picture/remove", json={"slot": COAT, "number": bad}).status_code == 400
        )
    for token in (gone, "../characters", "removed-1"):
        assert app.post("/api/restore", json={"token": token}).status_code == 400


def test_removing_somebody_and_putting_them_back(app, limn):  # noqa: F811
    names = lambda: [c["name"] for c in ok(app.get("/api/state"))["cast"]]  # noqa: E731
    ann = {"kind": "character", "name": "ann"}
    gone = ok(app.post("/api/cast/remove", json=ann))["token"]
    assert "ann" not in names() and "error" not in ok(app.get("/api/state"))["issue"]
    ok(app.post("/api/cast", json=ann | {"description": "somebody else"}))
    reply = app.post("/api/restore", json={"token": gone})
    assert reply.status_code == 400 and "not replaced" in reply.json()["error"]
    ok(app.post("/api/cast/remove", json=ann))
    ok(app.post("/api/restore", json={"token": gone}))
    assert (app.root / "characters/ann/character.yml").read_text().startswith("description: a tall")
    for bad in ({"name": "../.."}, {"name": "nobody"}, {"kind": "issue"}):
        assert app.post("/api/cast/remove", json=ann | bad).status_code == 400


def test_a_thing_in_several_states(app, limn):  # noqa: F811
    shelf = {"kind": "thing", "name": "shelf"}
    ok(app.post("/api/cast", json=shelf | {"description": "a tall pine bookshelf"}))
    ok(app.post("/api/make", json={"slot": shelf, "count": 2}))
    finish(app)
    ok(app.post("/api/pick", json={"slot": shelf, "number": 2}))
    side = shelf | {"view": "side"}  # made from the first picture, so its record names it
    ok(app.post("/api/make", json={"slot": side, "count": 1}))
    finish(app)
    script = app.root / "issues/one/script.yml"
    script.write_text(
        "# mine\npages:\n  - layout: strips\n    panels:\n"
        "      - {scene: a room, things: [shelf]}\n      - {scene: a wall, things: [{name: shelf}]}\n"
    )
    new = shelf | {"look": "in-pieces", "description": "a heap of pine planks"}
    for bad in ({"first": ""}, {"first": "in-pieces"}, {"first": "base"}, {"first": "side"}):
        assert app.post("/api/look/new", json=new | bad).status_code == 400
    assert (app.root / "things/shelf/base.png").is_file()  # so nothing has moved
    ok(app.post("/api/look/new", json=new | {"first": "finished"}))

    state = ok(app.get("/api/state"))
    (found,) = [c for c in state["cast"] if c["name"] == "shelf"]
    assert [x["look"] for x in found["looks"]] == ["finished", "in-pieces"]
    whole, pieces = found["looks"]
    assert whole["description"] == "a tall pine bookshelf" and not found["description"]
    assert whole["views"][0]["number"] == 2 and len(whole["views"][1]["candidates"]) == 1
    record = app.root / "things/shelf/candidates/finished/side/1.json"
    path = json.loads(record.read_text())["refs"][0]["path"]
    assert (app.root / path).is_file() and "finished" in path
    assert "# mine" in script.read_text()
    assert [p["cast"][0]["look"] for p in state["issue"]["pages"][0]["panels"]] == ["finished"] * 2

    # The new state is made from the picture of the first.
    ok(app.post("/api/make", json={"slot": shelf | {"look": "in-pieces"}, "count": 1}))
    assert finish(app)[-1]["state"] == "done"
    asked = limn.calls[-1]
    assert asked["refs"] == [(app.root / "things/shelf/finished/base.png").read_bytes()]
    assert "heap of pine planks" in asked["prompt"] and "bookshelf" not in asked["prompt"]
    half = {"look": "half-built", "description": "half a shelf"}
    ok(app.post("/api/look/new", json=new | half))
    ok(app.post("/api/look/new", json=new | {"look": "burnt", "alike": False}))
    assert app.post("/api/look/new", json=new).status_code == 400  # there is one
    from panelwright.characters import load_look

    assert load_look(app.root, "shelf", "half-built", "thing").source.parent.name == "finished"
    assert load_look(app.root, "shelf", "burnt", "thing").source is None


def test_models_that_do_as_they_are_told():
    from panelwright.pictures import edits

    for name in ("flux-2-klein-4b", "qwen_image_edit_2511", "FLUX.1-Kontext-dev"):
        assert edits(name)
    for name in ("juggernautXL_v9", "flux1-dev", None):
        assert not edits(name)


def test_a_split_keeps_the_title(app):  # noqa: F811
    made = ok(app.post("/api/issue", json={"title": "One Screw Short"}))["issue"]
    state = lambda: ok(app.get("/api/state", params={"issue": made}))["issue"]  # noqa: E731
    story = {"issue": made, "text": "He builds.", "version": state()["story_version"]}
    ok(app.post("/api/story", json=story))
    ok(app.post("/api/split", json={"issue": made, "how": "rules"}))
    ok(app.post("/api/split/use", json={"issue": made, "version": state()["version"]}))
    assert state()["title"] == "One Screw Short"


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/look", {"words": "ink"}),
        ("/api/lettering", {"name": "caption", "size": 11}),
        ("/api/describe", {**COAT, "description": "a red coat"}),
    ],
)
def test_a_change_waits_for_the_one_before_it(app, path, body):
    """Each reads a file and then writes it, so two at once could lose one."""
    replies = []
    sent = threading.Thread(target=lambda: replies.append(app.post(path, json=body)))
    with app.app.state.story.editing:
        sent.start()
        sent.join(0.3)
        assert not replies
    sent.join(10)
    ok(replies[0])
