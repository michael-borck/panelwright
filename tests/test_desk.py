"""The start screen, the settings, and changing from one comic to another."""

import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)
from test_serve import ok

from panelwright import service, shelf
from panelwright.desk import create_desk
from panelwright.project import Project, create_project


@pytest.fixture
def desk():
    with TestClient(
        create_desk(), base_url="http://127.0.0.1", headers={"X-Panelwright": "1"}
    ) as client:
        yield client


def put(desk, path, body):
    """As the page does, which says which comic it shows."""
    comic_ = ok(desk.get("/api/state")).get("comic") or "1"
    return desk.post(path, json=body, headers={"X-Panelwright": comic_})


def test_it_starts_with_no_comic(desk):
    assert "Panelwright" in desk.get("/").text
    assert ok(desk.get("/api/state"))["home"] is True
    assert ok(desk.get("/api/jobs")) == []
    assert desk.post("/api/look", json={}).status_code == 409
    assert desk.get("/sample/pixel.jpg").headers["content-type"] == "image/jpeg"
    assert desk.get("/api/home", headers={"Host": "evil.example"}).status_code == 403
    bare = TestClient(desk.app, base_url="http://127.0.0.1")
    assert bare.post("/api/comic", json={"title": "x"}).status_code == 403


def test_a_new_comic_is_made_and_listed(desk):
    ok(desk.post("/api/comic", json={"title": "The Long Night", "art": "pixel"}))
    state = ok(desk.get("/api/state"))
    assert state["issue"]["title"] == "The Long Night" and state["look"]["art"] == "pixel"
    root = Path.home() / "Documents/Panelwright/the-long-night"
    assert (root / "issues/the-long-night/script.yml").is_file()
    ok(put(desk, "/api/comic", {"title": "The Long Night"}))  # never over the first
    home = ok(desk.get("/api/home"))
    assert [Path(c["where"]).name for c in home["comics"]] == ["the-long-night-2", "the-long-night"]
    assert home["open"] == home["comics"][0]["id"]
    for bad in ({"title": "!!"}, {"title": "x", "size": "huge"}, {"title": "x", "art": "oil"}):
        assert put(desk, "/api/comic", bad).status_code == 400


def test_a_tab_left_on_another_comic_cannot_change_this_one(desk, comic, tmp_path):  # noqa: F811
    ok(desk.post("/api/open", json={"path": str(comic)}))
    first = ok(desk.get("/api/state"))["comic"]
    create_project(tmp_path / "other", "a5", "one")
    ok(put(desk, "/api/open", {"path": str(tmp_path / "other")}))
    old = desk.post("/api/look", json={"words": "x"}, headers={"X-Panelwright": first})
    assert old.status_code == 409 and "Reload" in old.json()["error"]
    ok(put(desk, "/api/look", {"words": "x"}))
    assert "\nwords:" in (tmp_path / "other/style.yml").read_text()
    assert "\nwords:" not in (comic / "style.yml").read_text()


def test_not_while_pictures_are_being_made(desk, comic, tmp_path, monkeypatch):  # noqa: F811
    create_project(tmp_path / "other", "a5", "one")
    ok(desk.post("/api/open", json={"path": str(comic)}))
    from panelwright.queue import Queue

    monkeypatch.setattr(Queue, "list", lambda self: [{"state": "working"}])
    reply = put(desk, "/api/open", {"path": str(tmp_path / "other")})
    assert reply.status_code == 400 and "still being made" in reply.json()["error"]
    ok(put(desk, "/api/open", {"path": str(comic)}))  # the same one is fine


def test_a_key_not_written_down_lasts_from_comic_to_comic(desk, comic, tmp_path):  # noqa: F811
    ok(desk.post("/api/open", json={"path": str(comic)}))
    ok(put(desk, "/api/helper", {"level": "tutor", "key": "sk-x", "remember": False}))
    create_project(tmp_path / "other", "a5", "one")
    ok(put(desk, "/api/open", {"path": str(tmp_path / "other")}))
    assert ok(desk.get("/api/state"))["helper"]["key"] is True


def test_the_list_bears_with_damage_and_forgets(desk, comic):  # noqa: F811
    (comic / "issues/one/panels").mkdir(exist_ok=True)
    (comic / "issues/one/panels/p1.png").write_bytes(png())
    shelf.remember(comic)
    shelf.remember(comic.parent / "gone")
    gone, here = ok(desk.get("/api/home"))["comics"]
    assert gone["missing"] and not here["missing"] and here["cover"]
    assert desk.get(f"/api/cover/{here['id']}.jpg").headers["content-type"] == "image/jpeg"
    assert desk.get("/api/cover/nothing.jpg").status_code == 400
    ok(desk.post("/api/forget", json={"id": gone["id"]}))
    assert [c["id"] for c in ok(desk.get("/api/home"))["comics"]] == [here["id"]]
    (comic / "issues/one/script.yml").write_text("{")
    assert ok(desk.get("/api/home"))["comics"][0]["title"] == "comics"
    shelf.place().write_text("[")
    assert ok(desk.get("/api/home"))["comics"] == []


def test_finding_a_folder(desk, comic):  # noqa: F811
    found = ok(desk.get("/api/folders", params={"path": str(comic.parent)}))
    assert {"name": "comics", "path": str(comic), "comic": True} in found["folders"]
    assert ok(desk.get("/api/folders"))["path"] == str(Path.home())  # the usual one is not made yet
    assert desk.get("/api/folders", params={"path": "up/here"}).status_code == 400
    assert desk.get("/api/folders", params={"path": "/no/such"}).status_code == 400
    assert desk.post("/api/open", json={"path": str(comic.parent)}).status_code == 400
    assert desk.post("/api/folder", json={"path": str(comic)}).status_code == 400
    ok(desk.post("/api/folder", json={"path": str(comic.parent)}))
    ok(desk.post("/api/comic", json={"title": "Here"}))
    assert (comic.parent / "here/style.yml").is_file()


# limn's settings

FILE = """\
# mine
provider: box
steps: 20  # keep
providers:
  box:
    type: swarmui
    base_url: https://one.example
    username: me
    password: "hush"   # secret
    model: klein
  gemini:
    model: imagen
"""


def given(text=FILE):
    path = Path.home() / ".limn.yaml"
    path.write_text(text)
    return path


def save(desk, **values):
    usual = {"name": "box", "kind": "swarmui", "address": "https://one.example", "model": "klein"}
    return desk.post(
        "/api/service", json=usual | {"sign_in": "password", "username": "me"} | values
    )


def test_settings_show_no_secret_and_keep_the_rest_of_the_file(desk):
    path = given()
    reply = desk.get("/api/home")
    assert "hush" not in reply.text
    box = ok(reply)["service"]["services"][0]
    assert box["sign_in"] == "password" and box["kind"] == "swarmui" and box["username"] == "me"
    ok(save(desk, model="other"))
    text = path.read_text()
    assert "# mine" in text and "# keep" in text
    data = yaml.safe_load(text)
    before = yaml.safe_load(FILE)
    before["providers"]["box"]["model"] = "other"
    assert data == before
    if os.name == "posix":  # Windows has no such permissions
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    ok(desk.post("/api/service/use", json={"name": "gemini"}))
    assert yaml.safe_load(path.read_text())["provider"] == "gemini"
    assert desk.post("/api/service/use", json={"name": "nope"}).status_code == 400


@pytest.mark.parametrize(
    "values",
    [
        {"address": "https://two.example"},
        {"address": "http://one.example"},
        {"address": "https://one.example:8443"},
        {"kind": "openai-compatible", "sign_in": "key"},
    ],
)
def test_a_password_does_not_follow_to_another_server(desk, values):
    path = given()
    reply = save(desk, **values)
    assert reply.status_code == 400 and "again" in reply.json()["error"]
    assert path.read_text() == FILE
    ok(save(desk, **values, secret="new"))
    assert "hush" not in path.read_text()


def test_a_secret_for_all_services_is_not_sent_to_a_new_one(desk):
    given(
        "provider: swarmui\napi_key: shared\nproviders:\n  swarmui: {base_url: https://a.example}\n"
    )
    made = ok(save(desk, name="", address="https://b.example", sign_in="none"))["name"]
    assert made == "swarmui-2"
    from limn.config import load_config, resolve_settings

    assert resolve_settings(load_config(), made)["api_key"] is None
    assert resolve_settings(load_config(), "swarmui")["api_key"] == "shared"


def test_the_first_service_is_used_and_tried(desk, monkeypatch):
    assert ok(desk.get("/api/home"))["service"]["services"] == []
    assert ok(save(desk, name="", secret="pw"))["name"] == "swarmui"
    assert ok(desk.get("/api/home"))["service"]["used"] == "swarmui"
    asked = []
    monkeypatch.setattr(service.limn.core, "list_models", lambda s: asked.append(s) or ["a"])
    assert ok(desk.post("/api/service/test", json={"name": "swarmui"})) == {"models": ["a"]}
    monkeypatch.setattr(service.limn.core, "list_models", lambda s: "odd".get("x"))
    odd = desk.post("/api/service/test", json={"name": "swarmui"})
    assert odd.status_code == 400 and "does not understand" in odd.json()["error"]
    assert asked[0]["password"] == "pw" and asked[0]["base_url"] == "https://one.example"


def test_settings_are_written_as_utf_8(desk):
    path = given()
    ok(save(desk, username="José"))
    assert "José" in path.read_text(encoding="utf-8")
    assert ok(desk.get("/api/home"))["service"]["services"][0]["username"] == "José"


@pytest.mark.parametrize(
    "address", ["", "one.example", "ftp://x", "https://me:pw@x.example", "https://x?k=1"]
)
def test_addresses_are_checked(desk, address):
    given()
    assert save(desk, address=address, secret="x").status_code == 400


def test_a_file_that_cannot_be_read_is_left_alone(desk):
    path = given("providers: [")
    assert "cannot be read" in ok(desk.get("/api/home"))["service"]["error"]
    assert save(desk, secret="x").status_code == 400
    assert path.read_text() == "providers: ["


def test_serve_without_a_comic_opens_the_start_screen(comic):  # noqa: F811
    with TestClient(create_desk(Project(comic)), base_url="http://127.0.0.1") as client:
        assert ok(client.get("/api/state"))["folder"] == "comics"
    assert shelf.load_shelf().recent == [comic.resolve()]


def test_exploring_the_example(desk):
    assert ok(desk.get("/api/home"))["example"] == {"here": True, "copy": False}
    assert desk.get("/api/example.jpg").headers["content-type"] == "image/jpeg"
    ok(desk.post("/api/example", json={}))
    root = Path.home() / "Documents/Panelwright/the-kettle-example"
    state = ok(desk.get("/api/state"))
    assert state["issue"]["title"] == "The Kettle" and state["issue"]["story"].startswith("Page 1")
    assert all(
        q["chosen"] and q["number"] == 1 for p in state["issue"]["pages"] for q in p["panels"]
    )
    views = [v for c in state["cast"] for x in c["looks"] for v in x["views"] if v["chosen"]]
    assert len(views) == 7 and all(v["number"] == 1 and not v["stale"] for v in views)
    assert not list(root.rglob("._*")) and not (root / "issues/kettle/book").exists()

    (root / "issues/kettle/story.txt").write_text("Mine.")
    ok(put(desk, "/api/example", {}))  # the same copy, with what was done to it
    assert ok(desk.get("/api/state"))["issue"]["story"] == "Mine."
    ok(put(desk, "/api/example", {"fresh": True}))
    assert ok(desk.get("/api/state"))["issue"]["story"].startswith("Page 1")
    home = ok(desk.get("/api/home"))
    names = [Path(c["where"]).name for c in home["comics"]]
    assert names == ["the-kettle-example-2", "the-kettle-example"] and home["example"]["copy"]


def test_the_example_story_matches_its_script():
    from panelwright.script import load_script
    from panelwright.story import split

    issue = shelf.example() / "issues/kettle"
    script, plan = load_script(issue / "script.yml"), split((issue / "story.txt").read_text())
    for page, planned in zip(script.pages, plan.pages, strict=True):
        assert len(list(page.panels())) == len(planned.panels) and all(
            p.scene for p in planned.panels
        )
    said = [c.text for p in plan.pages for q in p.panels for c in (*q.balloons,)]
    assert said == ["Ten minutes. Then the lamp, then the log.", "The kettle.", "Still whistling."]


def test_it_stops_with_the_desktop_app():
    """Which holds its standard input open, and may crash."""
    command = [sys.executable, "-m", "panelwright", "serve", "--no-open", "--until-closed"]
    with subprocess.Popen(
        command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=Path.home()
    ) as server:
        assert "http://127.0.0.1:" in server.stdout.readline()
        assert server.poll() is None
        server.stdin.close()
        assert server.wait(10) == 0


def test_the_desktop_app_is_the_same_version():
    root = Path(__file__).parent.parent
    subprocess.run([sys.executable, root / "desktop/prepare.py", "--check"], check=True)
