"""Splitting a story, editing panels, and the AI help with a stand-in for the service."""

import json
import os
import stat

import anthropic
import httpx2
import pytest
from test_pictures import comic, limn, png  # noqa: F401  (fixtures)
from test_serve import app, finish, ok  # noqa: F401

from panelwright import helper
from panelwright.checks import ComicError
from panelwright.project import Project
from panelwright.script import load_script
from panelwright.story import is_theirs, left_out, shown, split, spot_cast, tidy, to_script

STORY = """# The Lamp

Page 1 (splash)

(a lighthouse at dusk)
Forty miles out, the keeper had two duties.

Page two: the kitchen

Ann: “Ten minutes.”

Ann (thinks): The kettle.
[she looks up]

At last: it was dark.
Page two of the log was blank.
"""


def test_a_story_is_split_by_its_headings_and_paragraphs():
    plan = split(STORY)
    assert plan.title == "The Lamp"
    assert [len(p.panels) for p in plan.pages] == [1, 3]
    first, (said, thought, last) = plan.pages[0].panels[0], plan.pages[1].panels
    assert first.scene == "a lighthouse at dusk"
    assert first.captions == ["Forty miles out, the keeper had two duties."]
    assert (said.balloons[0].who, said.balloons[0].text) == ("ann", "Ten minutes.")
    assert thought.balloons[0].kind == "thought" and thought.scene == "she looks up"
    assert last.captions == ["At last: it was dark. Page two of the log was blank."]
    assert shown(plan, STORY, "rules")["changed"] == 0 and left_out(plan, STORY) == []


def test_panel_headings_and_stories_with_no_headings():
    plan = split("Page 1\nPanel 1: the sea\nat dawn\n\nCaption: Cold.\nPanel 2\nA gull.")
    assert [p.scene for p in plan.pages[0].panels] == ["the sea at dawn", "A gull."]
    assert plan.pages[0].panels[0].captions == ["Cold."]
    plan = split("\n\n".join(f"Line {n}." for n in range(9)))
    assert [len(p.panels) for p in plan.pages] == [4, 4, 1]
    with pytest.raises(ComicError):
        split(" \n\n")


def test_words_that_changed_or_went_missing_are_found():
    story = "It was cold out. “Stay,” she said. The cat sat down. Nobody came back."
    assert is_theirs("Stay.", story) and is_theirs("It was cold out.", story)
    assert not is_theirs("It was cold inside.", story)
    assert not is_theirs("The cat sat downstairs.", story) and not is_theirs("at sat", story)
    plan = split("It was cold out.\n\nShe: Stay.")
    assert left_out(plan, story) == ["The cat sat down.", "Nobody came back."]


def test_speech_loses_its_marks_and_not_its_words(comic):  # noqa: F811
    said = '"Ten minutes," he said. "Then the lamp," he said, "then the log."'
    plan = tidy(split(f"Keeper: {said}\n\nKeeper: “Stay,”"), Project(comic))
    texts = [p.balloons[0].text for p in plan.pages[0].panels]
    assert texts == ["Ten minutes. Then the lamp, then the log.", "Stay."]
    assert is_theirs("Ten minutes. Then the lamp.", said)
    assert not is_theirs("Then the lamp. Ten minutes.", said)


def test_a_split_makes_a_script_that_loads(comic, tmp_path):  # noqa: F811
    for count in range(1, 12):
        plan = split("Page 1\n" + "\n\n".join(f"Yes: no {n}" for n in range(count)))
        path = tmp_path / "script.yml"
        path.write_text(to_script(tidy(plan, Project(comic))))
        panels = list(load_script(path).pages[0].panels())
        assert [p.words[0].text for p in panels] == [f"no {n}" for n in range(count)]
        assert len({p.id for p in panels}) == count


# In the app


def issue(app):  # noqa: F811
    return ok(app.get("/api/state"))["issue"]


def save_story(app, text):  # noqa: F811
    body = {"issue": "one", "text": text, "version": issue(app)["story_version"]}
    return app.post("/api/story", json=body)


def test_split_look_then_use(app):  # noqa: F811
    old = issue(app)
    ok(save_story(app, STORY))
    stale = {"issue": "one", "text": "x", "version": old["story_version"]}
    assert app.post("/api/story", json=stale).status_code == 409
    ok(app.post("/api/split", json={"issue": "one", "how": "rules"}))
    now = issue(app)
    assert now["text"] == old["text"] and len(now["plan"]["pages"]) == 2
    assert app.post("/api/split/use", json={"issue": "one", "version": "old"}).status_code == 409
    made = ok(app.post("/api/split/use", json={"issue": "one", "version": now["version"]}))
    now = issue(app)
    assert made["undo"] == old["text"] and now["plan"] is None and now["title"] == "The Lamp"
    assert now["pages"][1]["panels"][0]["cast"][0]["look"] == "coat"  # the first she has
    kept = list((app.root / "issues/one/earlier").iterdir())
    assert [p.read_text() for p in kept] == [old["text"]]


def edit(app, position, **new):  # noqa: F811
    now = issue(app)
    p = next(p for page in now["pages"] for p in page["panels"] if p["position"] == position)
    body = {"issue": "one", "version": now["version"], "position": position, "name": p["id"]}
    body |= {
        "scene": p["scene"],
        "captions": p["captions"],
        "balloons": p["balloons"],
        "effects": p["effects"],
    }
    for kind in ("character", "thing"):
        body[f"{kind}s"] = [c for c in p["cast"] if c["kind"] == kind]
    if p["id"] == p["position"]:
        body["name"] = ""
    return app.post("/api/panel", json=body | new)


def test_a_panel_is_edited_and_what_the_app_does_not_show_is_kept(app):  # noqa: F811
    path = app.root / "issues/one/script.yml"
    path.write_text(
        """# mine
pages:
  - rows:
      - height: 2  # tall
        panels:
          - name: hello
            width: 3
            scene: she waves  # at whom?
            characters: [{name: ann, look: coat, view: 3q}]
            captions: [First, {text: "Second", at: bottom, style: hand}]
            balloons: [{who: ann, text: "Hi", tail: [0.1, 0.2]}]
          - {scene: again, refs: [hello]}
"""
    )
    before = path.read_text()
    ok(edit(app, "p01-01"))
    assert path.read_text() == before  # nothing changed, so nothing is rewritten
    words = [{"text": "Last", "was": 1}, {"text": "New: one", "was": None}]
    ok(edit(app, "p01-01", name="wave", captions=words))
    text = path.read_text()
    for kept in ("# mine", "# tall", "# at whom?", "at: bottom, style: hand", "[0.1, 0.2]", "3q"):
        assert kept in text
    panels = issue(app)["pages"][0]["panels"]
    assert panels[0]["words"] == ["Last", "New: one", "Hi"]
    assert panels[1]["refs"] == ["wave"]  # it follows the name
    assert edit(app, "p01-02", name="wave").status_code == 400
    assert edit(app, "p01-02", name="a/b").status_code == 400
    assert edit(app, "p01-02", name="[").status_code == 400
    assert path.read_text() == text


def test_pictures_follow_their_panels(app, limn):  # noqa: F811
    folder = app.root / "issues/one"
    slot = {"kind": "panel", "name": "hello"}
    ok(app.post("/api/make", json={"slot": slot, "count": 1}))
    finish(app)
    ok(app.post("/api/pick", json={"slot": slot, "number": 1}))
    second = {"kind": "panel", "name": "p01-02"}
    ok(app.post("/api/make", json={"slot": second, "count": 1}))
    finish(app)
    ok(app.post("/api/pick", json={"slot": second, "number": 1}))
    picture = (folder / "panels/p01-02.png").read_bytes()

    def move(what, **more):
        body = {"issue": "one", "version": issue(app)["version"], "what": what, **more}
        return ok(app.post("/api/rearrange", json=body))

    added = move("panel-add", position="p01-01")["name"]
    panels = issue(app)["pages"][0]["panels"]
    assert [p["id"] for p in panels][:2] == ["hello", added]
    room = panels[2]["id"]
    assert room != "p01-02" and panels[2]["chosen"]
    assert (folder / f"panels/{room}.png").read_bytes() == picture

    ok(edit(app, "p01-01", name="wave"))
    record = json.loads((folder / f"panels/{room}.json").read_text())
    assert [r["path"] for r in record["refs"]] == ["issues/one/panels/wave.png"]

    move("panel-up", position="p01-03")
    assert [p["id"] for p in issue(app)["pages"][0]["panels"]][:3] == ["wave", room, added]
    gone = move("panel-remove", position="p01-01")
    assert issue(app)["pages"][0]["panels"][0]["id"] == room
    body = {"issue": "one", "version": gone["version"], "text": gone["undo"]}
    ok(app.post("/api/script", json=body))
    assert issue(app)["pages"][0]["panels"][0]["chosen"]
    taken = edit(app, "p01-03", name="wave2")
    ok(taken)
    (folder / "panels/old.png").write_bytes(png())
    before = (folder / "script.yml").read_text()
    assert edit(app, "p01-01", name="old").status_code == 400
    assert (folder / "script.yml").read_text() == before


def test_pages_are_added_moved_laid_out_and_removed(app):  # noqa: F811
    path = app.root / "issues/one/script.yml"
    path.write_text(
        """pages:
  - layout: grid-2x2
    panels: [{name: a}, {name: b}, {name: c}, {name: d}]
  - rows:
      - panels:
          - rows: [{panels: [{name: e, width: 2}, {name: f}]}]
            captions: [Across]
"""
    )

    def move(what, **more):
        body = {"issue": "one", "version": issue(app)["version"], "what": what, **more}
        return app.post("/api/rearrange", json=body)

    def pages():
        return [[p["id"] for p in page["panels"]] for page in issue(app)["pages"]]

    assert issue(app)["pages"][1]["across"] == ["Across"]
    ok(move("panel-remove", position="p01-02"))
    assert pages()[0] == ["a", "c", "d"] and issue(app)["pages"][0]["layout"] == "wide-top"
    ok(move("panel-down", position="p01-03"))  # onto the next page
    assert pages() == [["a", "c", "e"], ["d", "f"]]
    ok(move("layout", page=2, layout="strips"))
    second = issue(app)["pages"][1]
    assert second["panels"][0]["words"] == ["Across"] and not second["across"]
    assert move("layout", page=2, layout="grid-3x3").status_code == 400
    ok(move("page-add", page=1))
    ok(move("page-up", page=3))
    assert [len(p) for p in pages()] == [3, 2, 1]
    ok(move("panel-remove", position="p03-01"))  # the last panel takes its page with it
    ok(move("page-remove", page=1))
    assert pages() == [["d", "f"]]
    assert move("page-remove", page=1).status_code == 400
    assert move("page-up", page=1).status_code == 400


def test_another_comic_can_be_started(app):  # noqa: F811
    assert ok(app.post("/api/issue", json={"title": "Yes: A Trip!"})) == {"issue": "yes-a-trip"}
    state = ok(app.get("/api/state?issue=yes-a-trip"))
    assert state["issue"]["title"] == "Yes: A Trip!" and "one" in state["issues"]
    assert app.post("/api/issue", json={"title": "yes a trip"}).status_code == 400
    assert app.post("/api/issue", json={"title": "../.."}).status_code == 400


# AI help

ANSWER = {
    "title": "The Lamp",
    "pages": [
        {
            "layout": "grid-3x3",
            "panels": [
                {
                    "name": "Dusk!",
                    "scene": "a lighthouse",
                    "characters": [
                        {"name": "Ann", "look": "ballgown"},
                        {"name": "bob", "look": ""},
                    ],
                    "things": [],
                    "captions": ["Forty miles out, the keeper had two duties.", "So it began."],
                    "balloons": [{"who": "Ann", "kind": "speech", "text": "Ten minutes."}],
                }
            ],
        }
    ],
    "cast": [
        {"kind": "character", "name": "ann", "description": "somebody else"},
        {"kind": "character", "name": "bob", "description": "a short man"},
    ],
    "notes": ["Bob is not described"],
}


class Service:
    """Stands in for a server with the OpenAI chat format."""

    def __init__(self):
        self.calls, self.says, self.status = [], "ready", 200

    def __call__(self, method, url, json=None, headers=None, timeout=None):
        self.calls.append({"url": url, "body": json, "headers": headers})
        choice = {"message": {"content": self.says}, "finish_reason": "stop"}
        if self.status == 400 and json and "response_format" not in json:
            return httpx2.Response(200, json={"choices": [choice]})
        if url.endswith("/models"):
            return httpx2.Response(200, json={"data": [{"id": "b"}, {"id": "a"}]})
        return httpx2.Response(self.status, json={"choices": [choice]})


@pytest.fixture
def service(monkeypatch):
    fake = Service()
    monkeypatch.setattr(helper.httpx2, "request", fake)
    return fake


LOCAL = {"provider": "openai", "address": "http://localhost:1234/v1/", "model": "small"}


def test_nothing_is_sent_below_the_level_that_allows_it(app, service):  # noqa: F811
    ok(save_story(app, STORY))
    place = {"issue": "one", "position": "p01-01"}
    asks = {
        "tutor": ("/api/ask", {"issue": "one", "question": "Is it good?"}),
        "suggest": ("/api/suggest", place),
        "write": ("/api/split", {"issue": "one", "how": "ai"}),
    }
    ok(app.post("/api/helper", json=LOCAL))
    for level in helper.LEVELS:
        ok(app.post("/api/helper", json={"level": level}))
        for need, (path, body) in asks.items():
            if helper.LEVELS.index(need) > helper.LEVELS.index(level):
                assert app.post(path, json=body).status_code == 400
    assert service.calls == []
    ok(app.post("/api/helper", json={"level": "tutor"}))
    assert ok(app.post("/api/ask", json=asks["tutor"][1])) == {"answer": "ready"}
    assert "she waves" in service.calls[0]["body"]["messages"][1]["content"]


def test_a_split_by_a_model_is_checked(app, service):  # noqa: F811
    ok(save_story(app, STORY))
    ok(app.post("/api/helper", json={**LOCAL, "level": "write"}))
    service.says, service.status = f"Here:\n```json\n{json.dumps(ANSWER)}\n```", 400
    ok(app.post("/api/split", json={"issue": "one", "how": "ai", "pages": 2}))
    assert len(service.calls) == 2  # it did not know schemas, so it was asked without
    assert "Make it 2 pages" in service.calls[1]["body"]["messages"][1]["content"]
    plan = issue(app)["plan"]
    panel = plan["pages"][0]["panels"][0]
    assert [w["yours"] for w in panel["captions"]] == [True, False] and plan["changed"] == 1
    assert panel["characters"] == [{"name": "ann", "look": "coat"}, {"name": "bob", "look": ""}]
    assert [c["name"] for c in plan["cast"]] == ["bob"]  # ann is in the project already
    ok(app.post("/api/split/use", json={"issue": "one", "version": issue(app)["version"]}))
    assert issue(app)["pages"][0]["layout"] == "splash"
    assert "a short man" in (app.root / "characters/bob/character.yml").read_text()
    for bad in ("no", '{"pages": 3}', '{"pages": []}'):
        service.says = bad
        assert app.post("/api/split", json={"issue": "one", "how": "ai"}).status_code == 400


def test_the_key_is_kept_safe(app, service, tmp_path):  # noqa: F811
    kept = tmp_path / "help.yaml"
    https = {**LOCAL, "level": "tutor", "address": "https://a.example/v1", "key": "sk-secret"}
    ok(app.post("/api/helper", json=https))
    assert "sk-secret" not in kept.read_text()  # not until the person says to remember it
    assert "sk-secret" not in app.get("/api/state").text
    ok(app.post("/api/helper/test"))
    assert service.calls[-1]["headers"] == {"Authorization": "Bearer sk-secret"}
    ok(app.post("/api/helper", json={"remember": True}))
    assert helper.load_settings().key == "sk-secret"
    if os.name == "posix":  # Windows has no such permissions
        assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert (
        app.post("/api/helper", json={"address": "http://a.example", "key": "k"}).status_code == 400
    )
    ok(app.post("/api/helper", json={"address": "https://b.example/v1"}))
    ok(app.post("/api/helper/test"))
    assert service.calls[-1]["headers"] == {}  # a key does not follow to another service
    assert "sk-secret" not in kept.read_text()
    assert ok(app.get("/api/helper/models"))["models"] == ["a", "b"]
    for bad in ({"level": "all"}, {"address": "ftp://x"}, {"address": "https://u:p@x/v1"}):
        assert app.post("/api/helper", json=bad).status_code == 400


def test_another_service_with_anthropics_format(monkeypatch):
    """It gets its own key in both headers, none of Anthropic's extras, and never the person's
    Anthropic sign-in."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-theirs")
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "token-theirs")
    sent = []

    def refuse(request):
        sent.append(request)
        return httpx2.Response(400, json={"error": {"message": "no"}})

    real = anthropic.Anthropic

    def client(**given):
        http = httpx2.Client(transport=httpx2.MockTransport(refuse))
        return real(**given | {"http_client": http, "max_retries": 0})

    monkeypatch.setattr(helper.anthropic, "Anthropic", client)
    old = helper.Settings(level="write", key="sk-first")
    new = {"address": "https://a.example/api/v1/", "model": "m"}
    settings = helper.change(old, new)
    assert settings.key == "" and settings.address == "https://a.example/api"
    for key in ("", "mine"):
        with pytest.raises(ComicError):
            helper.ask(helper.change(settings, {"key": key}), "sys", "user", helper.PLAN)
        headers, body = sent[-1].headers, json.loads(sent[-1].content)
        assert str(sent[-1].url).startswith("https://a.example/api/v1/messages")
        assert headers["authorization"] == f"Bearer {key or 'none'}"
        assert headers["x-api-key"] == (key or "none")
        assert "theirs" not in str(headers.raw) and "anthropic-beta" not in headers
        assert not {"output_config", "fallbacks"} & set(body)
        assert "matching this schema" in body["system"]
    assert helper.change(settings, {"address": "https://api.anthropic.com/v1"}).official
    assert helper.change(settings, {"provider": "openai"}).address == ""
    with pytest.raises(ComicError, match="choose a model"):
        helper.ask(helper.change(settings, {"model": ""}), "sys", "user")


def test_anthropic_is_asked_in_its_own_way(monkeypatch):
    sent = []

    def reply(request):
        sent.append(request)
        usage = {"input_tokens": 1, "output_tokens": 1}
        message = {"id": "m", "type": "message", "role": "assistant", "model": "claude-opus-5-5"}
        start = {**message, "content": [], "stop_reason": None, "stop_sequence": None}
        events = [
            {"type": "message_start", "message": {**start, "usage": usage}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": '{"a": 1}'}},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": stop[0], "stop_sequence": None}, "usage": usage},
            {"type": "message_stop"},
        ]  # fmt: skip
        text = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx2.Response(status[0], text=text, headers={"content-type": "text/event-stream"})

    stop, status = ["end_turn"], [200]
    monkeypatch.setattr(
        helper,
        "_anthropic",
        lambda s: anthropic.Anthropic(
            api_key=s.key,
            http_client=httpx2.Client(transport=httpx2.MockTransport(reply)),
            max_retries=0,
        ),
    )
    settings = helper.Settings(level="write", key="k")
    assert helper._object(helper.ask(settings, "sys", "user", helper.PLAN)) == {"a": 1}
    body = json.loads(sent[0].content)
    assert body["model"] == "claude-opus-5-5" and body["fallbacks"] == "default"
    assert body["output_config"]["format"]["schema"] == helper.PLAN
    assert "server-side-fallback" in sent[0].headers["anthropic-beta"]
    for reason in ("refusal", "max_tokens"):
        stop[0] = reason
        with pytest.raises(ComicError):
            helper.ask(settings, "sys", "user")
    status[0] = 401
    with pytest.raises(ComicError, match="did not accept the key"):
        helper.ask(settings, "sys", "user")


def test_a_plain_split_puts_those_it_names_in_the_panel(comic):  # noqa: F811
    text = (
        "Page 1\n\n(Sam kneels.)\nSaturday.\n\n(Close view of Sam's hands.)\nOh.\n\n"
        "(The same floor, with ANN.)\n\n(Sam stands.)\nSam: Perfect."
    )
    plan = spot_cast(split(text), Project(comic))
    who = [[m.name for m in p.characters] for page in plan.pages for p in page.panels]
    assert who == [["sam"], ["sam"], ["ann"], ["sam"]]


DRAFT = "Page 1\n\n(Sam builds a shelf.)\nForty screws.\n\n(Sam looks up.)\nSam: Perfect.\n"


def test_a_story_drafted_from_an_idea(app, monkeypatch):  # noqa: F811
    folder, sent = app.root / "issues/one", []

    def answer(settings, system, user, schema=None):
        sent.append(user)
        return f"```text\n{DRAFT}```"

    monkeypatch.setattr(helper, "ask", answer)
    idea = {"issue": "one", "idea": "one screw left over", "pages": 2}
    assert app.post("/api/draft", json=idea).status_code == 400 and not sent  # AI help is off
    ok(app.post("/api/helper", json={"level": "write", "provider": "openai", "model": "tiny"}))
    assert app.post("/api/draft", json=idea | {"idea": " "}).status_code == 400 and not sent
    (folder / "story.txt").write_text("My own words.")
    ok(app.post("/api/draft", json=idea))
    assert "one screw left over" in sent[0] and "2 pages" in sent[0]
    issue = ok(app.get("/api/state"))["issue"]
    assert issue["draft"] == DRAFT and issue["story"] == "My own words."  # nothing changes yet
    use = {"issue": "one", "version": issue["story_version"]}
    assert app.post("/api/draft/use", json=use | {"version": "old"}).status_code == 409
    ok(app.post("/api/draft/use", json=use))
    issue = ok(app.get("/api/state"))["issue"]
    assert issue["story"] == DRAFT and not issue["draft"]
    assert [p.read_text() for p in (folder / "earlier").glob("story-*.txt")] == ["My own words."]
    # The comic can say so, for as long as any of it is left.
    note = ok(app.get("/api/ai-note/one"))["text"]
    assert "first draft of the story" in note and "tiny" in note
    (folder / "story.txt").write_text("My own words.")
    assert "draft" not in ok(app.get("/api/ai-note/one"))["text"]


def test_the_example_in_the_story_box_splits():
    page = (helper.Path(helper.__file__).parent / "app/index.html").read_text(encoding="utf-8")
    example = page.split("const EXAMPLE = `")[1].split("`;")[0]
    plan = split(example)
    assert [len(p.panels) for p in plan.pages] == [2, 1]
    assert all(q.scene for p in plan.pages for q in p.panels)
    assert plan.pages[1].panels[0].balloons[0].kind == "thought"


def test_a_caption_in_brackets_is_still_printed():
    panel = split("(Sam smiles.)\n(Caption: Finally.)").pages[0].panels[0]
    assert (panel.scene, panel.captions) == ("Sam smiles.", ["Finally."])


def test_a_second_picture_needs_no_empty_line():
    panels = split("(Sam smiles.)\nOne.\n(Sam frowns.)\n(He sits.)\nSam: Two.").pages[0].panels
    assert [p.scene for p in panels] == ["Sam smiles.", "Sam frowns. He sits."]
