"""The app's requests for the story, its panels and the optional AI help."""

from __future__ import annotations

import hashlib
import shutil
import threading
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI
from pydantic import BaseModel, Field

from . import helper, pictures
from . import story as stories
from .characters import FOLDERS, add_cast
from .checks import ComicError
from .direct import Spot, add_words, change_words, move_edge
from .edit import (
    keep_covers,
    name_panels,
    rearrange,
    replace_file,
    set_cover,
    set_panel,
    set_values,
)
from .matter import draft_ai_note
from .model import WORD_LISTS, Panel, Script
from .presets import PRESETS, fits
from .project import Project
from .queue import Queue
from .script import load_script

START = """\
title: Untitled

pages:
  - layout: splash
    panels:
      - name: opening
"""


def start_script(path: Path, title: str) -> None:
    """One page with one panel, ready for a story."""
    path.write_text(START, encoding="utf-8")
    set_values(path, {"title": title.strip()}, load_script)


class StoryText(BaseModel):
    issue: str
    text: str = Field(max_length=stories.MOST_STORY)
    version: str


class Split(BaseModel):
    issue: str
    how: str  # "rules" or "ai"
    pages: int | None = Field(None, ge=1, le=64)


class Idea(BaseModel):
    issue: str
    idea: str = Field(max_length=20_000)
    pages: int | None = Field(None, ge=1, le=16)


class Versioned(BaseModel):
    issue: str
    version: str  # of the script it was decided from


class Member(BaseModel):
    name: str
    look: str | None = None
    view: str | None = None


class Caption(BaseModel):
    text: str
    was: int | None = None  # its place in the list before


class Balloon(Caption):
    who: str = ""
    kind: str = "speech"


class PanelEdit(Versioned):
    position: str
    name: str
    scene: str
    characters: list[Member]
    things: list[Member]
    captions: list[Caption]
    balloons: list[Balloon]
    effects: list[Caption]


class Rearrange(Versioned):
    what: str
    position: str = ""
    page: int = 0
    layout: str = ""


class Place(Versioned):
    page: int
    holder: str
    list: str
    index: int
    what: str
    to: tuple[float, float] | None = None  # shares of the page
    value: float | None = None
    text: str = Field("", max_length=2000)


class NewWords(Versioned):
    page: int
    list: str
    to: tuple[float, float]


class EdgeMove(Versioned):
    page: int
    path: list[int]
    to: float


class Cover(Versioned):
    part: str = ""  # "cover", "back", or neither for the title, tagline and author
    values: dict[str, str | list[str]] | None = None  # none removes the page


class NewIssue(BaseModel):
    title: str = Field(max_length=200)


class Ask(BaseModel):
    issue: str
    question: str = Field(max_length=4000)


class Suggest(BaseModel):
    issue: str
    position: str


class HelperSettings(BaseModel):
    level: str | None = None
    provider: str | None = None
    address: str | None = None
    model: str | None = None
    key: str | None = None
    remember: bool | None = None


class Changed(ComicError):
    """The file is not the one the person was looking at."""


def version(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


class Story:
    """What the Story tab adds to the state of an issue. Splits wait here to be looked at."""

    def __init__(self, project: Project, queue: Queue):
        self.project, self.queue = project, queue
        self.plans: dict[str, tuple[stories.Plan, str, str]] = {}  # with the story and source
        self.drafts: dict[str, tuple[str, str]] = {}  # from an idea, with the model
        self.settings = helper.load_settings()
        self.editing = threading.Lock()  # an edit reads a file, then writes it

    def state(self, folder: Path) -> dict:
        text = stories.read_story(folder)
        plan = self.plans.get(folder.name)
        return {
            "story": text,
            "story_version": version(text),
            "draft": self.drafts.get(folder.name, ("",))[0],
            "plan": stories.shown(*plan) if plan else None,
        }

    def script(self, issue: str, seen: str) -> Path:
        path = self.project.issue(issue) / "script.yml"
        if version(path.read_text(encoding="utf-8")) != seen:
            raise Changed("The script has changed since you opened it. Look again, then retry")
        return path

    def idle(self, issue: Path, panel: str) -> None:
        for job in self.queue.list():
            if job["slot"] == f"panel/{issue.name}/{panel}" and job["state"] in (
                "waiting",
                "working",
            ):
                raise ComicError(f"pictures are being made for {panel}. Wait, or stop them first")


def panel_state(panel: Panel) -> dict:
    """What a panel holds, for editing. `was` ties all of its words to the file."""
    captions, balloons, effects = ([w for w in panel.words if w.list == k] for k in WORD_LISTS)
    return {
        "captions": [{"text": w.text, "was": i} for i, w in enumerate(captions)],
        "balloons": [
            {"text": w.text, "who": str(w.who or ""), "kind": w.kind, "was": i}
            for i, w in enumerate(balloons)
        ],
        "effects": [{"text": w.text, "was": i} for i, w in enumerate(effects)],
    }


def layouts(count: int) -> list[str]:
    return [name for name in PRESETS if fits(name, count)]


def _name(panel: dict, taken: set[str]) -> str:
    words = [*(panel.get("captions") or []), *(panel.get("balloons") or [])]
    words = [str(w.get("text", "") if isinstance(w, dict) else w) for w in words]
    plan = stories.PlanPanel(scene=str(panel.get("scene") or ""), captions=words)
    return stories.panel_name(plan, taken)


def add_story(app: FastAPI, story: Story) -> None:
    project, root = story.project, story.project.root

    @app.post("/api/story")
    def save_story(new: StoryText) -> dict:
        folder = project.issue(new.issue)
        with story.editing:
            if version(stories.read_story(folder)) != new.version:
                raise Changed(
                    "The story has changed since you opened it. Copy your words, then reload"
                )
            replace_file(folder / "story.txt", new.text, lambda path: None)
        return {}

    # From an idea

    @app.post("/api/draft")
    def draft(new: Idea) -> dict:
        folder = project.issue(new.issue)
        title = load_script(folder / "script.yml").title
        text = helper.draft_story(story.settings, title, new.idea, new.pages)
        stories.split(text)  # so that a draft which cannot be used is not offered
        story.drafts[folder.name] = (text, story.settings.writer)
        return {}

    @app.delete("/api/draft/{issue}")
    def drop_draft(issue: str) -> dict:
        story.drafts.pop(issue, None)
        return {}

    @app.post("/api/draft/use")
    def use_draft(ask: Versioned) -> dict:
        """Make the draft the story. A story it replaces is kept."""
        folder = project.issue(ask.issue)
        with story.editing:
            before = stories.read_story(folder)
            if version(before) != ask.version:
                raise Changed("The story has changed since you opened it. Look again, then retry")
            if folder.name not in story.drafts:
                raise ComicError("there is no draft to use. Make it again")
            if before.strip():
                earlier = folder / "earlier"
                earlier.mkdir(exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                (earlier / f"story-{stamp}.txt").write_text(before, encoding="utf-8")
            text, model = story.drafts[folder.name]
            stories.keep_draft(folder, text, model)  # first, so that it is never left unsaid
            replace_file(folder / "story.txt", text, lambda path: None)
            del story.drafts[folder.name]
        return {}

    @app.post("/api/issue")
    def new_issue(new: NewIssue) -> dict:
        name = stories.slug(new.title)[:60].strip("-")
        if not name:
            raise ComicError("give it a title with some letters in it")
        folder = root / "issues" / name
        if folder.exists():
            raise ComicError(f"there is already a comic called '{name}'")
        folder.mkdir(parents=True)
        start_script(folder / "script.yml", new.title)
        return {"issue": name}

    # Splitting

    @app.post("/api/split")
    def split(ask: Split) -> dict:
        folder = project.issue(ask.issue)
        text = stories.read_story(folder)
        if ask.how == "ai":
            cast = stories.cast_list(project)
            plan = helper.split_story(story.settings, text, cast, ask.pages)
        else:
            plan = stories.spot_cast(stories.split(text), project)
        story.plans[folder.name] = (stories.tidy(plan, project), text, ask.how)
        return {}

    @app.delete("/api/split/{issue}")
    def forget(issue: str) -> dict:
        story.plans.pop(issue, None)
        return {}

    @app.post("/api/split/use")
    def use(ask: Versioned) -> dict:
        """Make the split the script. The script it replaces is kept beside it."""
        with story.editing:
            path = story.script(ask.issue, ask.version)
            if ask.issue not in story.plans:
                raise ComicError("there is no split to use. Make it again")
            plan = story.plans[ask.issue][0]
            plan.title = plan.title or load_script(path).title
            for job in story.queue.list():
                if job["slot"].startswith(f"panel/{ask.issue}/") and job["state"] in (
                    "waiting",
                    "working",
                ):
                    raise ComicError("pictures are being made. Wait, or stop them first")
            before = path.read_text(encoding="utf-8")
            earlier = path.parent / "earlier"
            earlier.mkdir(exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
            shutil.copyfile(path, earlier / f"script-{stamp}.yml")
            text = keep_covers(stories.to_script(plan), before)
            replace_file(path, text, load_script)
            for c in plan.cast:
                if not (root / FOLDERS[c.kind] / c.name).exists():
                    add_cast(root, c.kind, c.name, c.description)
            del story.plans[ask.issue]
            now = version(path.read_text(encoding="utf-8"))
        return {"undo": before, "version": now, "added": [c.name for c in plan.cast]}

    # Panels and pages

    def rename(folder: Path, names: dict[str, str]) -> None:
        for old, new in names.items():
            pictures.rename_panel(root, folder, old, new)

    @app.post("/api/panel")
    def panel(new: PanelEdit) -> dict:
        with story.editing:
            path = story.script(new.issue, new.version)
            folder, before = path.parent, path.read_text(encoding="utf-8")
            old = next(
                (
                    p
                    for page in load_script(path).book
                    for p in page.panels()
                    if p.position == new.position
                ),
                None,
            )
            if old is None:
                raise ComicError(f"there is no panel {new.position} any more")
            for words in (*new.captions, *new.balloons, *new.effects):
                words.text = words.text.strip()
            values = new.model_dump(exclude={"issue", "version", "position"})
            values["name"], values["scene"] = new.name.strip(), new.scene.strip()
            for key in WORD_LISTS:
                values[key] = [w for w in values[key] if w["text"]]
            name = values["name"] or old.id
            if name != old.id:
                story.idle(folder, old.id)
            set_panel(path, new.position, values, load_script)
            if name != old.id:
                try:
                    pictures.rename_panel(root, folder, old.id, name)
                except (ComicError, OSError):
                    path.write_text(before, encoding="utf-8")
                    raise
        return {"name": name}

    @app.post("/api/rearrange")
    def move(ask: Rearrange) -> dict:
        with story.editing:
            path = story.script(ask.issue, ask.version)
            folder, first = path.parent, path.read_text(encoding="utf-8")
            # Names of old pictures are not used again, or those pictures would turn up.
            used = {
                found.stem.lower()
                for place in ("panels/*.png", "candidates/*")
                for found in folder.glob(place)
            }

            def named(panel: dict, taken: set[str]) -> str:
                taken |= used
                return _name(panel, taken)

            unnamed = [
                p.id
                for page in load_script(path).pages
                for p in page.panels()
                if p.id == p.position
            ]
            for panel in unnamed:
                story.idle(folder, panel)
            if unnamed:
                given = name_panels(path, named, load_script)
                try:
                    rename(folder, given)
                except (ComicError, OSError):
                    path.write_text(first, encoding="utf-8")
                    raise
            before = path.read_text(encoding="utf-8")
            taken = {p.id.lower() for page in load_script(path).book for p in page.panels()}
            name = stories.panel_name(stories.PlanPanel(name="new"), taken | used)
            rearrange(path, ask.what, ask.position, ask.page, ask.layout, name, load_script)
            now = version(path.read_text(encoding="utf-8"))
        return {"undo": before, "version": now, "name": name if ask.what.endswith("-add") else None}

    # The cover and the back page

    @app.post("/api/cover")
    def cover(ask: Cover) -> dict:
        with story.editing:
            path = story.script(ask.issue, ask.version)
            before = path.read_text(encoding="utf-8")
            values = ask.values
            if values is not None:
                values = {
                    k: v.strip() if isinstance(v, str) else [w.strip() for w in v if w.strip()]
                    for k, v in values.items()
                }
            elif ask.part:
                story.idle(path.parent, ask.part)
            if ask.part == "back" and values == {}:
                values = {"ai": draft_ai_note(load_script(path), path.parent)}
            set_cover(path, ask.part, values, load_script)
            return {"undo": before, "version": version(path.read_text(encoding="utf-8"))}

    @app.get("/api/ai-note/{issue}")
    def ai_note(issue: str) -> dict:
        folder = project.issue(issue)
        return {"text": draft_ai_note(load_script(folder / "script.yml"), folder)}

    # On the page itself

    @app.post("/api/place")
    def place(ask: Place) -> dict:
        with story.editing:
            path = story.script(ask.issue, ask.version)
            before = path.read_text(encoding="utf-8")
            spot = Spot(ask.holder, ask.list, ask.index)
            script, style = load_script(path), project.style()
            change_words(
                path, script, style, ask.page, spot, ask.what, ask.to, ask.value, ask.text,
                load_script,
            )  # fmt: skip
            return {"undo": before, "version": version(path.read_text(encoding="utf-8"))}

    @app.post("/api/words")
    def words(ask: NewWords) -> dict:
        with story.editing:
            path = story.script(ask.issue, ask.version)
            before = path.read_text(encoding="utf-8")
            script, style = load_script(path), project.style()
            spot = add_words(path, script, style, ask.page, ask.list, ask.to, load_script)
            now = version(path.read_text(encoding="utf-8"))
            return {"undo": before, "version": now, "spot": asdict(spot)}

    @app.post("/api/edge")
    def edge(ask: EdgeMove) -> dict:
        with story.editing:
            path = story.script(ask.issue, ask.version)
            before = path.read_text(encoding="utf-8")
            script, style = load_script(path), project.style()
            move_edge(path, script, style, ask.page, ask.path, ask.to, load_script)
            return {"undo": before, "version": version(path.read_text(encoding="utf-8"))}

    # AI help

    @app.get("/api/helper/models")
    def models() -> dict:
        return {"models": helper.list_models(story.settings)}

    @app.post("/api/helper")
    def set_helper(new: HelperSettings) -> dict:
        settings = helper.change(story.settings, new.model_dump())
        helper.save_settings(settings)
        story.settings = settings
        return {}

    @app.post("/api/helper/test")
    def test() -> dict:
        helper.allow(story.settings, "tutor")
        system = "This is a connection test. Reply with the single word: ready"
        return {"reply": helper.ask(story.settings, system, "Test")[:80]}

    def told(issue: str) -> tuple[Script, str]:
        folder = project.issue(issue)
        return load_script(folder / "script.yml"), stories.read_story(folder)

    @app.post("/api/ask")
    def ask(new: Ask) -> dict:
        script, text = told(new.issue)
        return {"answer": helper.tutor(story.settings, script, text, new.question)}

    @app.post("/api/suggest")
    def suggest(new: Suggest) -> dict:
        script, text = told(new.issue)
        panel = next(
            (p for page in script.book for p in page.panels() if p.position == new.position), None
        )
        if panel is None:
            raise ComicError(f"there is no panel {new.position} any more")
        cast = stories.cast_list(project)
        return helper.suggest_scene(story.settings, script, panel, text, cast)
