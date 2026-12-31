"""The app's page itself, in Chrome with no window, with the fake limn from test_pictures.

It needs Playwright, from the `browser` group, and Chrome: `uv run --group browser pytest`."""

import socket
import threading
import time

import pytest
import uvicorn
import yaml
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)

from panelwright.desk import create_desk
from panelwright.project import Project

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

SCRIPT = """# mine
title: Two Rooms
pages:
  - layout: strips
    panels:
      - {name: one, scene: a room, captions: ["It was late."], things: [shelf]}
      - {name: two, scene: a wall}
"""


@pytest.fixture(scope="module")
def chrome():
    with playwright.sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        yield browser
        browser.close()


@pytest.fixture
def visit(chrome):
    """Opens the app, on a comic or on the start screen. A script error on the page fails the test."""
    servers, errors = [], []
    context = chrome.new_context(viewport={"width": 1400, "height": 1000})

    def start(root=None):
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        app = create_desk(Project(root) if root else None)
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        servers.append((server, thread))
        page = context.new_page()
        page.set_default_timeout(10_000)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"http://127.0.0.1:{sock.getsockname()[1]}/")
        return page

    yield start
    context.close()
    for server, thread in servers:
        server.should_exit = True
        thread.join(10)
    assert not errors


@pytest.fixture
def rooms(comic):  # noqa: F811
    """A comic of one page with two panels, and a shelf that has no pictures yet."""
    (comic / "issues/one/script.yml").write_text(SCRIPT)
    (comic / "things/shelf").mkdir(parents=True)
    (comic / "things/shelf/thing.yml").write_text("description: a pine bookshelf\nseed: 3\n")
    return comic


def script(root, issue="one"):
    return yaml.safe_load((root / f"issues/{issue}/script.yml").read_text(encoding="utf-8"))


def until(true):
    """Wait for the server to have written something."""
    for _ in range(200):
        if true():
            return
        time.sleep(0.05)
    raise AssertionError("it did not happen")


def tab(page, name):
    page.get_by_role("tab", name=name, exact=True).click()


def button(page, name, **more):
    return page.get_by_role("button", name=name, exact=True, **more)


def drag(page, handle, across, down):
    # Until the page's picture is there, what lies over it has no size and may be drawn again.
    page.wait_for_load_state("networkidle")
    page.wait_for_function("document.querySelector('.sheet img')?.naturalWidth > 0")
    box = handle.bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + across / 2, y + down / 2)
    page.mouse.move(x + across, y + down)
    page.mouse.up()


def test_from_a_title_to_a_script(visit, tmp_path):
    page = visit()
    page.get_by_label("Title", exact=True).fill("The Long Night")
    button(page, "Start the comic").click()
    story = page.get_by_label("Type it, paste it or open a file")
    # What is typed must stay words, even when it looks like part of a web page.
    story.fill("It was <b>late</b>.\n\n(A dark hall.)\nMia: Hello?")
    button(page, "One panel for each paragraph").click()
    expect(page.get_by_role("heading", name="The split: 1 page, 2 panels")).to_be_visible()
    button(page, "Use this as the script").click()
    expect(page.get_by_text("Done.")).to_be_visible()
    expect(page.get_by_text("It was <b>late</b>.").first).to_be_visible()
    expect(page.get_by_role("img", name="Page 1")).to_be_visible()
    root = tmp_path / "home/Documents/Panelwright/the-long-night"
    one, two = [p for q in script(root, "the-long-night")["pages"] for p in q["panels"]]
    assert one["captions"] == ["It was <b>late</b>."]
    assert two["scene"] == "A dark hall." and two["balloons"][0]["text"] == "Hello?"


def test_typed_words_are_kept_until_they_are_saved(visit, rooms):
    page = visit(rooms)
    button(page, "Pages and panels").click()
    page.locator('[data-key="open-two"]').click()
    scene = page.get_by_label("Scene: what the picture shows")
    scene.fill("a wall with a clock")
    tab(page, "Look")
    tab(page, "Story")
    expect(scene).to_have_value("a wall with a clock")
    assert script(rooms)["pages"][0]["panels"][1]["scene"] == "a wall"
    button(page, "Save panel").click()
    expect(button(page, "Save panel")).to_have_count(0)
    assert script(rooms)["pages"][0]["panels"][1]["scene"] == "a wall with a clock"
    assert "# mine" in (rooms / "issues/one/script.yml").read_text()


def test_a_save_over_someone_elses_change_is_refused_and_loses_nothing(visit, rooms):
    page = visit(rooms)
    button(page, "Pages and panels").click()
    page.locator('[data-key="open-two"]').click()
    scene = page.get_by_label("Scene: what the picture shows")
    scene.fill("mine")
    path = rooms / "issues/one/script.yml"
    path.write_text(SCRIPT.replace("a room", "a room changed elsewhere"))
    button(page, "Save panel").click()
    expect(page.get_by_role("status")).to_be_visible()
    expect(scene).to_have_value("mine")
    assert "changed elsewhere" in path.read_text() and "mine}" not in path.read_text()


def test_dragging_a_caption_and_undoing_it(visit, rooms):
    page = visit(rooms)
    caption = page.get_by_role("button", name="Caption: It was late.")
    before = caption.bounding_box()
    drag(page, caption, 120, 60)
    until(lambda: isinstance(script(rooms)["pages"][0]["panels"][0]["captions"][0], dict))
    placed = script(rooms)["pages"][0]["panels"][0]["captions"][0]
    assert placed["text"] == "It was late." and len(placed["at"]) == 2
    expect(button(page, "Place it for me")).to_be_visible()
    after = caption.bounding_box()
    assert after["x"] - before["x"] == pytest.approx(120, abs=4)
    assert after["y"] - before["y"] == pytest.approx(60, abs=4)
    button(page, "Undo the last change").click()
    until(lambda: script(rooms)["pages"][0]["panels"][0]["captions"] == ["It was late."])


def test_dragging_the_gap_between_two_panels(visit, rooms):
    page = visit(rooms)
    edge = page.get_by_role("button", name="Edge between two rows")
    drag(page, edge, 0, 80)
    until(lambda: "rows" in script(rooms)["pages"][0])
    top, bottom = script(rooms)["pages"][0]["rows"]
    assert top.get("height", 1) > bottom.get("height", 1)


def test_pictures_and_a_second_state(visit, rooms, limn):  # noqa: F811
    page = visit(rooms)
    tab(page, "Cast")
    button(page, "shelf").click()
    button(page, "Make pictures").click()
    button(page, "Candidate 4").click()
    button(page, "Use number 4").click()
    expect(page.get_by_text("Using number 4")).to_be_visible()
    first = (rooms / "things/shelf/base.png").read_bytes()

    button(page, "Remove number 4").click()
    until(lambda: not (rooms / "things/shelf/base.png").exists())
    page.get_by_role("status").get_by_role("button", name="Undo").click()
    until(lambda: (rooms / "things/shelf/base.png").exists())
    expect(page.get_by_text("Using number 4")).to_be_visible()

    button(page, "+ Another state").click()
    page.get_by_label("What to call the state there is now").fill("Finished")
    page.get_by_label("Name of the new state").fill("In pieces")
    page.get_by_label("What it looks like then").fill("a heap of planks")
    button(page, "Add").click()
    expect(button(page, "in-pieces")).to_be_visible()
    assert (rooms / "things/shelf/finished/base.png").read_bytes() == first
    assert script(rooms)["pages"][0]["panels"][0]["things"] == [
        {"name": "shelf", "look": "finished"}
    ]


def test_making_the_book(visit, rooms):
    page = visit(rooms)
    tab(page, "Book")
    expect(page.get_by_text("2 panels have no picture yet")).to_be_visible()
    button(page, "Make the book").click()
    link = page.get_by_role("link", name="Open the PDF to read")
    expect(link).to_be_visible()
    reply = page.request.get(link.evaluate("a => a.href"))
    assert reply.ok and reply.body().startswith(b"%PDF")
