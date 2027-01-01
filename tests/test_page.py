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


def place(handle):
    """Where it is, asked in one go, as the page may be drawn again between two questions. Until
    the comic's page has its picture, what lies over it is not in its place, and while something
    dragged waits for a new picture there are two of it."""
    ask = """all => document.querySelector('.sheet img')?.naturalWidth > 0
        ? all.map(e => e.getBoundingClientRect()).map(r => [r.x, r.y, r.width, r.height]) : []"""
    found = []

    def settled():
        found[:] = handle.evaluate_all(ask)
        return len(found) == 1 and found[0][2] > 0

    until(settled)
    return found[0]


def drag(page, handle, across, down):
    page.wait_for_load_state("networkidle")
    page.wait_for_function("() => !busy.size && !waiting")  # or what is dragged is about to move
    left, top, wide, high = place(handle)
    x, y = left + wide / 2, top + high / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.evaluate("draw()")  # as when a picture arrives just then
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
    before = place(caption)
    drag(page, caption, 120, 60)
    until(lambda: isinstance(script(rooms)["pages"][0]["panels"][0]["captions"][0], dict))
    placed = script(rooms)["pages"][0]["panels"][0]["captions"][0]
    assert placed["text"] == "It was late." and len(placed["at"]) == 2
    expect(button(page, "Place it for me")).to_be_visible()
    after = place(caption)
    assert after[0] - before[0] == pytest.approx(120, abs=4)
    assert after[1] - before[1] == pytest.approx(60, abs=4)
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


def test_many_candidates_do_not_cover_each_other(visit, rooms, limn):  # noqa: F811
    page = visit(rooms)
    page.set_viewport_size({"width": 1400, "height": 300})  # too low for three rows of them
    tab(page, "Cast")
    button(page, "shelf").click()
    button(page, "Make pictures").click()
    expect(button(page, "Candidate 4")).to_be_visible()
    button(page, "Make more").click()
    expect(button(page, "Candidate 8")).to_be_visible()
    boxes = page.locator(".thumbs button").evaluate_all(
        "all => all.map(e => e.getBoundingClientRect()).map(r => [r.left, r.top, r.bottom])"
    )
    column = [b for b in boxes if b[0] == boxes[0][0]]
    assert len(column) > 2
    for above, below in zip(column, column[1:], strict=False):
        assert below[1] >= above[2]


def test_a_picture_that_comes_as_the_page_looks_is_shown(visit, rooms, limn, monkeypatch):  # noqa: F811
    """The page asks for the queue and for the comic. The pictures come while it asks for the first
    of the two, or, if that is the comic, just after it."""
    asked = threading.Event()

    def held_back(*args, **kwargs):
        asked.wait(20)
        return limn(*args, **kwargs)

    monkeypatch.setattr("panelwright.pictures.generate", held_back)
    page = visit(rooms)
    tab(page, "Cast")
    button(page, "shelf").click()
    page.wait_for_load_state("networkidle")

    def slowly(route):
        asked.set()
        until(lambda: len(list((rooms / "things/shelf/candidates/base").glob("4.json"))) == 1)
        time.sleep(0.3)  # for the queue to note that it is done
        route.continue_()

    page.route("**/api/jobs", slowly)
    button(page, "Make pictures").click()
    expect(button(page, "Candidate 4")).to_be_visible()


def test_a_sound_effect_is_added_tilted_and_made_bigger(visit, rooms):
    page = visit(rooms)
    sounds = lambda: script(rooms)["pages"][0]["panels"][1].get("effects")  # noqa: E731
    button(page, "+ Sound effect").click()
    page.get_by_role("button", name="Panel two").click()
    until(sounds)
    words = page.get_by_label("Sound effect", exact=True)
    words.fill("Crash!")

    def slowly(route):
        time.sleep(0.5)
        route.continue_()

    # Pressed at once, before the page has heard of the new words, the next button has to wait.
    page.route("**/api/state*", slowly)
    button(page, "Save words").click()
    until(lambda: sounds()[0]["text"] == "Crash!")
    page.evaluate("draw()")  # as when a picture arrives in between
    button(page, "Tilt right").click()
    until(lambda: sounds()[0].get("tilt") == 4)
    page.unroute("**/api/state*")
    grip = page.get_by_role("button", name="Size. Left and right arrow keys change it")
    drag(page, grip, 60, 0)
    until(lambda: sounds()[0].get("size", 0) > 32)
    expect(page.get_by_role("button", name="Sound effect: Crash!")).to_be_visible()


def test_a_print_look_is_chosen(visit, rooms):
    page = visit(rooms)
    tab(page, "Look")
    page.get_by_role("radio", name="Printed dots").click()
    until(lambda: "print_look: " in (rooms / "style.yml").read_text())
    expect(page.get_by_role("radio", name="Printed dots")).to_be_checked()
    page.get_by_role("radio", name="As they are").click()
    until(lambda: "print_look: " not in (rooms / "style.yml").read_text())


def test_the_web_page_is_made_and_flicked_through(visit, rooms):
    path = rooms / "issues/one/script.yml"
    path.write_text(SCRIPT + "  - {layout: splash, panels: [{name: three, scene: a sea}]}\n")
    page = visit(rooms)
    tab(page, "Book")
    button(page, "Make a web page").click()
    with page.expect_popup() as opened:
        page.get_by_role("link", name="Open the web page").click()
    reader = opened.value
    first = reader.get_by_role("img", name="Page 1. It was late.")
    expect(first).to_be_visible()
    assert first.evaluate("async i => { await i.decode(); return i.naturalHeight }") == 2000
    expect(button(reader, "Back")).to_be_disabled()
    reader.keyboard.press("ArrowRight")
    expect(reader.get_by_role("status")).to_have_text("2 of 2")
    expect(reader.get_by_role("img", name="Page 2")).to_be_visible()
    expect(first).to_be_hidden()
    reader.get_by_role("img", name="Page 2").click(position={"x": 20, "y": 200})
    expect(first).to_be_visible()
    # It came out of a folder, so it must not be able to act as the app.
    assert reader.evaluate("origin") == "null"

    button(page, "Make a CBZ file").click()
    link = page.get_by_role("link", name="Save the CBZ file")
    assert page.request.get(link.evaluate("a => a.href")).body().startswith(b"PK")


def test_making_the_book(visit, rooms):
    page = visit(rooms)
    tab(page, "Book")
    expect(page.get_by_text("2 panels have no picture yet")).to_be_visible()
    button(page, "Make the book").click()
    link = page.get_by_role("link", name="Open the PDF to read")
    expect(link).to_be_visible()
    reply = page.request.get(link.evaluate("a => a.href"))
    assert reply.ok and reply.body().startswith(b"%PDF")
