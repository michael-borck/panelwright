"""From a story in plain words to a script: pages, panels, scenes and the words that go on them.

A split is a proposal. It can come from the plain rules here or from a language model, and either
way a person looks at it before it becomes the script.
"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from .characters import FOLDERS, load_look
from .checks import ComicError, read_yaml
from .edit import new_yaml, word
from .presets import arrange
from .project import Project

DRAFTED = "story-draft.json"  # beside the story, when a model wrote the first draft
PER_PAGE = 4  # panels, when the story does not say where its pages end
MOST_STORY = 200_000  # letters. More than this is a book, and is refused rather than cut


class Strict(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Member(Strict):
    name: str
    look: str = ""


class Balloon(Strict):
    who: str = ""
    kind: str = "speech"
    text: str


class PlanPanel(Strict):
    name: str = ""
    scene: str = ""
    characters: list[Member] = []
    things: list[Member] = []
    captions: list[str] = []
    balloons: list[Balloon] = []
    effects: list[str] = []  # sounds, drawn large


class PlanPage(Strict):
    layout: str = ""
    panels: list[PlanPanel]


class NewCast(Strict):
    kind: str
    name: str
    description: str


class Plan(Strict):
    title: str = ""
    pages: list[PlanPage]
    cast: list[NewCast] = []  # to be added to the project
    notes: list[str] = []  # what had to be decided


def slug(words: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-")


# Plain rules

NUMBER = r"(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
# "Page 3", "Page three: the stair" and "Page 3 (splash)", but not "Page two was torn out."
PAGE = re.compile(rf"^(?:#+\s*)?page\s+{NUMBER}\s*(?:$|[:.(—–-])", re.IGNORECASE)
PANEL = re.compile(rf"^(?:#+\s*)?panel\s+{NUMBER}\s*(?:$|[:.(—–-])\s*(.*)$", re.IGNORECASE)
BREAK = re.compile(r"^(?:-{3,}|\*{3,}|={3,})$")
TITLE = re.compile(r"^(?:title\s*:|#(?!#))\s*(.+)$", re.IGNORECASE)
SEEN = re.compile(r"^(?:\[(.+)\]|\((.+)\))$")
CAPTION = re.compile(r"^caption\s*:\s*(.+)$", re.IGNORECASE)
SOUND = re.compile(r"^(?:sound|sfx)\s*:\s*(.+)$", re.IGNORECASE)
# Up to three words, each with a capital, such as "Mrs Pell" or "KEEPER (thinks)"
SAID = re.compile(
    r"^((?:[A-Z][\w'’.-]*)(?: [A-Z0-9][\w'’.-]*){0,2})\s*(?:\(([^)]*)\))?\s*:\s*(.+)$"
)
KINDS = {"think": "thought", "thought": "thought", "whisper": "whisper", "shout": "shout"}


def split(story: str) -> Plan:
    """Split a story without a model.

    `Page` and `Panel` headings are followed where there are any. Otherwise each paragraph is a
    panel. Nothing is reworded, and nothing is guessed: prose becomes captions, as rules cannot
    tell what a picture should show."""
    title, pages, page, panel = "", [], None, None
    headed = False  # whether this page has Panel headings
    told = False  # whether the story says where its pages start
    for line in [*story.replace("\r\n", "\n").split("\n"), ""]:
        line = line.strip()
        if not line:
            if not headed:
                panel = None
            continue
        if not title and not pages and (found := TITLE.match(line)):
            title = found[1].strip()
            continue
        heading = PAGE.match(line)
        if heading or BREAK.match(line):
            page, panel, headed, told = PlanPage(panels=[]), None, False, True
            pages.append(page)
            continue
        if page is None:
            page = PlanPage(panels=[])
            pages.append(page)
        if found := PANEL.match(line):
            panel, headed = PlanPanel(scene=found[1].strip()), True
            page.panels.append(panel)
            continue
        seen = SEEN.match(line)
        printed = seen and (CAPTION.match(seen[1] or seen[2]) or SOUND.match(seen[1] or seen[2]))
        another = seen and not headed and not printed
        if panel and another and panel.scene and _words(panel):
            panel = None  # a second picture, though the empty line before it was left out
        if panel is None:
            panel = PlanPanel()
            page.panels.append(panel)
        _line(line, panel, headed)
    pages = [p for p in pages if p.panels]
    if not pages:
        raise ComicError("there is no story to split yet")
    if not told and not headed:
        panels = pages[0].panels
        pages = [PlanPage(panels=panels[i : i + PER_PAGE]) for i in range(0, len(panels), PER_PAGE)]
    return Plan(title=title, pages=pages)


def _line(line: str, panel: PlanPanel, headed: bool) -> None:
    if (found := SEEN.match(line)) and (said := CAPTION.match(found[1] or found[2])):
        panel.captions.append(_unquoted(said[1]))  # a common slip, and it would not be printed
    elif found and (said := SOUND.match(found[1] or found[2])):
        panel.effects.append(_unquoted(said[1]))
    elif found:
        panel.scene = f"{panel.scene} {found[1] or found[2]}".strip()
    elif found := CAPTION.match(line):
        panel.captions.append(_unquoted(found[1]))
    elif found := SOUND.match(line):
        panel.effects.append(_unquoted(found[1]))
    elif found := SAID.match(line):
        who = slug(found[1])
        how = (found[2] or "").lower()
        kind = next((v for k, v in KINDS.items() if k in how), "speech")
        panel.balloons.append(Balloon(who=who, kind=kind, text=_unquoted(found[3])))
        if who not in [c.name for c in panel.characters]:
            panel.characters.append(Member(name=who))
    elif headed:
        panel.scene = f"{panel.scene} {line}".strip()
    elif panel.captions and not panel.balloons:
        panel.captions[-1] += f" {line}"  # one paragraph, broken over two lines
    else:
        panel.captions.append(line)


def _unquoted(text: str) -> str:
    """What was said, without its quotation marks or a "she said" between two pieces of it."""
    text = text.strip()
    pieces = re.findall(r'["“]([^"“”]+)["”]', text)
    if pieces and re.match(r'["“]', text) and re.search(r'["”]$', text):
        pieces = [p.strip() for p in pieces]
        for i, after in enumerate(pieces[1:]):
            if after[0].isupper() and pieces[i].endswith(","):
                pieces[i] = pieces[i][:-1] + "."
        text = " ".join(pieces)
    return f"{text[:-1]}." if text.endswith(",") else text


# Were the person's words kept?


def _plain(text: str) -> str:
    text = text.translate(str.maketrans("“”‘’", "\"\"''"))
    return re.sub(r"\s+", " ", text).strip()


def _spot(words: str) -> re.Pattern:
    """Where these words are in the story. A full stop or comma at the end may differ, as
    speech that ended in a comma ends a balloon with a full stop."""
    return re.compile(rf"(?<!\w){re.escape(_plain(words).rstrip('.,'))}(?!\w)")


def _sentences(words: str) -> list[str]:
    return [p for p in re.split(r"(?<=[.!?])\s+", _plain(words)) if p.strip(" .,")]


def is_theirs(words: str, story: str) -> bool:
    """Whether each sentence is in the story, in this order. One that was passed over, such as a
    "she said", is for `left_out` to report."""
    story, at = _plain(story), 0
    for sentence in _sentences(words):
        found = _spot(sentence).search(story, at)
        if not found:
            return False
        at = found.end()
    return True


def keep_draft(issue: Path, text: str, model: str) -> None:
    """Remember what a model drafted, so that the comic can say so."""
    record = {"model": model, "text": text}
    (issue / DRAFTED).write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


def drafted_by(issue: Path) -> str | None:
    """The model that drafted the story, while any sentence of that draft is still in it."""
    try:
        record = json.loads((issue / DRAFTED).read_text(encoding="utf-8"))
        text, model = str(record["text"]), str(record["model"])
        now = read_story(issue)
    except (OSError, ValueError, KeyError, TypeError, ComicError):
        return None
    lines = (line.strip() for line in text.splitlines())
    said = [x for line in lines if line and not PAGE.match(line) for x in _sentences(line)]
    return model if any(_spot(s).search(_plain(now)) for s in said) else None


def left_out(plan: Plan, story: str) -> list[str]:
    """The story's sentences that no caption, balloon or sound uses. Many will have become pictures."""
    rest = "\n".join(_plain(line) for line in story.splitlines())
    rest = "\n".join(
        line
        for line in rest.split("\n")
        if not (PAGE.match(line) or PANEL.match(line) or TITLE.match(line) or SEEN.match(line))
    )
    whole = re.sub(r"\n(?!\n)", " ", rest)
    words = [w for page in plan.pages for p in page.panels for w in _words(p)]
    for said in sorted((s for w in words for s in _sentences(w)), key=len, reverse=True):
        whole = _spot(said).sub("\n", whole, count=1)
    pieces = re.split(r"\n+|(?<=[.!?])\s+|(?<=[.!?]\")\s+", whole)
    pieces = [re.sub(r"^[\s\"'.,;:!?—–-]+|[\s\"']+$", "", p) for p in pieces]
    return [p for p in pieces if len(p.split()) > 2]


def _words(panel: PlanPanel) -> list[str]:
    return [*panel.captions, *(b.text for b in panel.balloons), *panel.effects]


def shown(plan: Plan, story: str, source: str) -> dict:
    """The proposal as the app shows it, with any words the person did not write marked."""
    data = plan.model_dump()
    changed = 0
    for page in data["pages"]:
        for panel in page["panels"]:
            for key in ("captions", "effects"):
                panel[key] = [{"text": t} for t in panel[key]]
            for words in (*panel["captions"], *panel["balloons"], *panel["effects"]):
                words["yours"] = is_theirs(words["text"], story)
                changed += not words["yours"]
    return {**data, "changed": changed, "left": left_out(plan, story), "source": source}


# Turning a plan into files


def panel_name(panel: PlanPanel, taken: set[str]) -> str:
    """A short name nobody else has. A panel without one loses its picture when others move."""
    name = slug(panel.name)[:40].strip("-")
    if not name or re.fullmatch(r"p\d+-\d+", name):
        source = panel.scene or " ".join(_words(panel)) or "panel"
        small = {"a", "an", "the", "of", "in", "on", "at", "and", "to", "is", "was", "had", "it"}
        useful = [w for w in slug(source).split("-") if w and w not in small]
        name = "-".join(useful[:2])[:40].strip("-") or "panel"
    number, first = 1, name
    while name in taken or re.fullmatch(r"p\d+-\d+", name):
        number += 1
        name = f"{first}-{number}"
    taken.add(name)
    return name


def tidy(plan: Plan, project: Project) -> Plan:
    """A plan whose names and looks this project can use, whatever a model sent."""
    taken: set[str] = set()
    for page in plan.pages:
        for panel in page.panels:
            panel.captions = [t.strip() for t in panel.captions if t.strip()]
            panel.effects = [t.strip() for t in panel.effects if t.strip()]
            panel.balloons = [b for b in panel.balloons if b.text.strip()]
            for b in panel.balloons:
                b.text, b.who = _unquoted(b.text), slug(b.who)
                b.kind = b.kind if b.kind in ("speech", "thought", "whisper", "shout") else "speech"
            panel.characters = _members(panel.characters, "character", project)
            panel.things = _members(panel.things, "thing", project)
            panel.scene = panel.scene.strip()
            panel.name = panel_name(panel, taken)
    plan.pages = [p for p in plan.pages if p.panels]
    if not plan.pages:
        raise ComicError("the split has no panels in it. Try again")
    new, seen = [], set()
    for c in plan.cast:
        c.name = slug(c.name)
        known = c.kind in FOLDERS and (project.root / FOLDERS[c.kind] / c.name).exists()
        if c.kind in FOLDERS and c.name and c.description.strip() and not known:
            if (c.kind, c.name) not in seen:
                seen.add((c.kind, c.name))
                new.append(c)
    plan.cast = new
    return plan


def spot_cast(plan: Plan, project: Project) -> Plan:
    """Put those a scene names in its panel: anybody who speaks, and the cast there is already."""
    panels = [p for page in plan.pages for p in page.panels]
    groups = {
        "characters": {slug(b.who) for p in panels for b in p.balloons if b.who},
        "things": set(),
    }
    for kind, names in (("character", groups["characters"]), ("thing", groups["things"])):
        names |= {p.parent.name for p in (project.root / FOLDERS[kind]).glob(f"[!.]*/{kind}.yml")}
    for panel in panels:
        said = f"-{slug(panel.scene)}-"
        for group, names in groups.items():
            there = getattr(panel, group)
            have = {slug(m.name) for m in there}
            there += [
                Member(name=n, look="") for n in sorted(names - have) if n and f"-{n}-" in said
            ]
    return plan


def _members(found: list[Member], kind: str, project: Project) -> list[Member]:
    members = {}
    for m in found:
        name = slug(m.name)
        if name:
            members.setdefault(name, Member(name=name, look=a_look(project, kind, name, m.look)))
    return list(members.values())


def a_look(project: Project, kind: str, name: str, look: str) -> str:
    """The look asked for if there is one, otherwise the first they have, or none."""
    path = project.root / FOLDERS[kind] / name / f"{kind}.yml"
    if not path.is_file():
        return ""
    try:
        data = read_yaml(path)
    except ComicError:
        return ""
    looks = data.get("looks") if isinstance(data, dict) else None
    looks = [str(n) for n in looks] if isinstance(looks, dict) else []
    return look if look in looks else (looks[0] if looks else "")


def cast_list(project: Project) -> list[dict]:
    """Everyone and everything in the project, for a model to choose from."""
    found = []
    for kind, folder in FOLDERS.items():
        for path in sorted((project.root / folder).glob(f"[!.]*/{kind}.yml")):
            name = path.parent.name
            try:
                data = read_yaml(path)
                looks = list((data.get("looks") or {}) if isinstance(data, dict) else {})
                for look in looks or [None]:
                    words = load_look(project.root, name, look, kind).description
                    entry = {"kind": kind, "name": name, "look": look or "", "description": words}
                    found.append(entry)
            except ComicError:
                continue  # the Cast tab says what is wrong with it
    return found


def to_script(plan: Plan) -> str:
    """The plan as the text of a script.yml."""
    quoted = DoubleQuotedScalarString
    pages = []
    for page in plan.pages:
        panels = []
        for p in page.panels:
            panel: dict = {"name": word(p.name)}
            for key, cast in (("characters", p.characters), ("things", p.things)):
                if cast:
                    panel[key] = [
                        {"name": word(c.name), "look": word(c.look)} if c.look else word(c.name)
                        for c in cast
                    ]
            if p.scene:
                panel["scene"] = quoted(p.scene)
            if p.captions:
                panel["captions"] = [quoted(t) for t in p.captions]
            if p.balloons:
                panel["balloons"] = [
                    {
                        **({"who": word(b.who)} if b.who else {}),
                        **({"kind": b.kind} if b.kind != "speech" else {}),
                        "text": quoted(b.text),
                    }
                    for b in p.balloons
                ]
            if p.effects:
                panel["effects"] = [quoted(t) for t in p.effects]
            panels.append(panel)
        pages.append(arrange(panels, page.layout))
    out = io.StringIO()
    out.write("# Split from story.txt. Edit it in the app or here.\n")
    new_yaml().dump({"title": quoted(plan.title or "Untitled"), "pages": pages}, out)
    return out.getvalue()


def read_story(issue: Path) -> str:
    path = issue / "story.txt"
    return path.read_text(encoding="utf-8") if path.is_file() else ""
