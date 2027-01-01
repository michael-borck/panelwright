"""The app: a local web page over the same code as the commands.

It listens on this computer only. Requests that come from another site are refused, as any page
open in the browser could otherwise send them."""

from __future__ import annotations

import io
import re
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from importlib import resources
from pathlib import Path
from urllib.parse import quote

import limn.core
import pypdfium2
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from limn.providers import ProviderError
from pydantic import BaseModel, Field

from . import __version__, fonts, pictures
from . import book as books
from .advice import scene_advice, script_advice
from .arts import ARTS
from .characters import BASE, FOLDERS, Look, add_cast, add_look, load_look
from .checks import ComicError, read_yaml
from .direct import handles
from .edit import replace_file, set_lettering, set_scene, set_values
from .finish import LOOKS
from .layout import Placed, lay_out
from .matter import made_by_models
from .printing import Printing, load_printing, paper, save_printing, write_test_pdf
from .project import FONTS, LETTERING, Project, load_style
from .queue import Queue
from .removed import put_back, take_out
from .render import compose
from .script import BACK, COVER, load_script
from .share import write_cbz, write_web
from .shelf import comic_id, short
from .story_api import Changed, Story, add_story, layouts, panel_state
from .story_api import version as _version
from .unfinished import put_right

NAMES = {COVER: "Cover", BACK: "Back page"}
HERE = {"127.0.0.1", "localhost"}
HEADER = "x-panelwright"  # another site cannot add this without being asked first, and is refused
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
MOST_UPLOAD = 60 * 1024 * 1024
PREVIEW_DPI = 130
POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; frame-ancestors 'none'"
)
WEB = re.compile(r"issues/[^/]+/web/(?:index\.html|pages/[a-z0-9-]+\.jpg)")  # see `write_web`


class Slot(BaseModel):
    """Which picture: a view of a character or a thing, or a panel of an issue."""

    kind: str
    name: str
    look: str | None = None
    view: str = BASE
    issue: str | None = None


class Make(BaseModel):
    slot: Slot
    count: int | None = Field(None, ge=1, le=20)
    model: str | None = None
    change: str | None = None
    start: int | None = None
    refs: list[str] = []


class Pick(BaseModel):
    slot: Slot
    number: int


class Member(BaseModel):
    kind: str
    name: str


class NewLook(Member):
    look: str
    description: str
    first: str = ""  # what to call the one there is, when it has no name yet
    alike: bool = True  # make its first picture from the one there is


class Token(BaseModel):
    token: str


class Describe(BaseModel):
    kind: str
    name: str
    look: str | None = None
    description: str


class Scene(BaseModel):
    issue: str
    position: str
    scene: str


class Script(BaseModel):
    issue: str
    text: str
    version: str  # of the text it was edited from


class Letters(BaseModel):
    """How one kind of words looks. Only what is given changes, and nothing at all resets it."""

    name: str
    reset: bool = False
    font: str | None = None
    size: float | None = Field(None, gt=0, le=300)
    fill: str | None = None
    colour: str | None = None
    caps: bool | None = None


class FontName(BaseModel):
    name: str


class Issue(BaseModel):
    issue: str


@dataclass
class Place:
    """Where a slot's pictures are, and how to ask for one."""

    key: str
    label: str
    folder: Path
    target: Path
    look: Look | None = None
    placed: Placed | None = None


def the_page() -> str:
    return (resources.files("panelwright") / "app" / "index.html").read_text(encoding="utf-8")


def sample_picture(name: str) -> Response:
    if name not in ARTS:
        raise ComicError("there is no such style")
    data = (resources.files("panelwright") / "app" / f"{name}.jpg").read_bytes()
    return Response(data, media_type="image/jpeg")


def guard(app: FastAPI) -> None:
    """Answer only the page that this app serves, on this computer."""

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next):
        # A site can point its own name at this computer, so the name is checked as well.
        if request.url.hostname not in HERE:
            return JSONResponse({"error": "Open this on the computer it runs on"}, 403)
        if request.method not in ("GET", "HEAD") and HEADER not in request.headers:
            return JSONResponse({"error": "That did not come from the app"}, 403)
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", POLICY)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def create_app(project: Project) -> FastAPI:
    root = project.root.resolve()
    try:
        put_right(root)
    except OSError as e:
        raise ComicError(f"a change to this comic was cut off, and undoing it failed: {e}") from e
    project = Project(root)
    queue = Queue(root)
    story = Story(project, queue)
    drawing = threading.Lock()  # pdfium draws one page at a time
    models: dict[str, list[str]] = {}
    page = the_page()
    app = FastAPI(title="Panelwright", docs_url=None, redoc_url=None, openapi_url=None)

    guard(app)
    app.state.queue, app.state.story, app.state.models = queue, story, models

    @app.exception_handler(ComicError)
    def explain(request: Request, e: ComicError) -> JSONResponse:
        return JSONResponse({"error": str(e).replace(f"{root}/", "")}, 400)

    @app.exception_handler(Changed)
    def changed(request: Request, e: Changed) -> JSONResponse:
        return JSONResponse({"error": str(e)}, 409)

    # Reading

    def url(path: Path) -> str:
        """A link to a file, which changes when the file does."""
        stamp = path.stat()
        inside = quote(path.relative_to(root).as_posix())
        return f"/file/{inside}?v={stamp.st_mtime_ns}-{stamp.st_size}"

    def find(slot: Slot) -> Place:
        if slot.kind in FOLDERS:
            if not NAME.fullmatch(slot.name):
                raise ComicError(f"there is no {slot.kind} '{slot.name}'")
            look = load_look(root, slot.name, slot.look, slot.kind)
            if slot.view != BASE and slot.view not in look.views:
                raise ComicError(f"unknown view '{slot.view}'")
            return Place(
                "/".join((slot.kind, slot.name, look.look or "", slot.view)),
                f"{look.label}, {slot.view}",
                look.candidates / slot.view,
                look.picture(slot.view),
                look=look,
            )
        if slot.kind != "panel":
            raise ComicError(f"unknown kind of picture '{slot.kind}'")
        folder = project.issue(slot.issue)
        style = project.style()
        for p in load_script(folder / "script.yml").book:
            for item in lay_out(p, style.size, style.margin, style.gutter):
                if not item.panel.rows and item.panel.id == slot.name:
                    return Place(
                        f"panel/{folder.name}/{slot.name}",
                        slot.name,
                        folder / "candidates" / slot.name,
                        folder / "panels" / f"{slot.name}.png",
                        placed=item,
                    )
        raise ComicError(f"there is no panel '{slot.name}'")

    def shown(place: Place) -> dict:
        return {
            "key": place.key,
            "chosen": url(place.target) if place.target.is_file() else None,
            "number": pictures.chosen(place.folder, place.target),
            "candidates": [
                {"number": n, "url": url(place.folder / f"{n}.png")}
                for n in pictures.numbers(place.folder)
            ],
        }

    def cast() -> list[dict]:
        found = []
        for kind, folder in FOLDERS.items():
            for path in sorted((root / folder).glob(f"[!.]*/{kind}.yml")):
                name = path.parent.name
                entry = {"kind": kind, "name": name, "looks": []}
                found.append(entry)
                try:
                    data = read_yaml(path)
                    data = data if isinstance(data, dict) else {}
                    entry["description"] = str(data.get("description") or "").strip()
                    looks = data.get("looks") or {}
                    for look in list(looks) or [None]:
                        who = load_look(root, name, look, kind)
                        own = str((looks.get(look) or {}).get("description") or "").strip()
                        views = []
                        for view in (BASE, *who.views):
                            place = find(Slot(kind=kind, name=name, look=look, view=view))
                            stale = view != BASE and pictures.is_stale(
                                who.picture(view), who.picture(BASE)
                            )
                            views.append({"view": view, "stale": stale, **shown(place)})
                        entry["looks"].append({"look": look, "description": own, "views": views})
                except ComicError as e:
                    entry["error"] = str(e)
        return found

    def letters(own: dict) -> list[dict]:
        given = own.get("lettering")
        given = given if isinstance(given, dict) else {}
        plain = {"colour": own.get("ink", "#111111"), "caps": False}
        found = []
        for name in [*LETTERING, *(n for n in given if n not in LETTERING)]:
            mine = given.get(name) if isinstance(given.get(name), dict) else {}
            usual = {**plain, **LETTERING.get(name, LETTERING["caption"])}
            shown = {**usual, **mine}
            own_style = name not in LETTERING
            found.append({**shown, "name": name, "changed": not own_style and shown != usual})
        return found

    def issue_state(name: str) -> dict:
        folder = project.issue(name)
        path = folder / "script.yml"
        text = path.read_text(encoding="utf-8")
        state = {"name": name, "text": text, "version": _version(text), "pages": []}
        state |= story.state(folder)
        try:
            script, style = load_script(path), project.style()
            state["title"] = script.title or name
            state["advice"] = script_advice(script, project)
            state |= {"title_own": script.title, "tagline": script.tagline, "author": script.author}
            state["ai_made"] = made_by_models(script, folder)[1]
            for p in script.book:
                panels, across = [], []
                placed = lay_out(p, style.size, style.margin, style.gutter)
                for item in placed:
                    panel, r = item.panel, item.rect
                    if panel.rows:
                        across += [w.text for w in panel.words]
                        continue
                    place = Place(
                        f"panel/{name}/{panel.id}",
                        panel.id,
                        folder / "candidates" / panel.id,
                        folder / "panels" / f"{panel.id}.png",
                    )
                    who = [
                        {"kind": kind, "name": c.name, "look": c.look, "view": c.view}
                        for kind, group in (
                            ("character", panel.characters),
                            ("thing", panel.things),
                        )
                        for c in group
                    ]
                    panels.append(
                        {
                            "id": panel.id,
                            "position": panel.position,
                            "scene": panel.scene,
                            "given": panel.picture,
                            "cast": who,
                            "refs": panel.refs,
                            "words": [w.text for w in panel.words],
                            **panel_state(panel),
                            "advice": scene_advice(panel),
                            "shape": r.w / r.h,
                            "rect": [
                                r.x / style.size[0],
                                r.y / style.size[1],
                                r.w / style.size[0],
                                r.h / style.size[1],
                            ],
                            **shown(place),
                        }
                    )
                state["pages"].append(
                    {
                        "number": p.number,
                        "name": NAMES.get(p.number, f"Page {p.number}"),
                        "matter": p.matter and asdict(p.matter),
                        "panels": panels,
                        "across": across,  # words over a group of panels
                        "layout": p.layout,
                        "layouts": layouts(len(panels)),
                        **handles(p, placed, style),
                    }
                )
        except ComicError as e:
            state["error"] = str(e).replace(f"{root}/", "")
        return state

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return page

    @app.get("/api/state")
    def state(issue: str | None = None) -> dict:
        names = sorted(p.parent.name for p in (root / "issues").glob("[!.]*/script.yml"))
        result = {
            "version": __version__,
            "folder": root.name,
            "comic": comic_id(root),
            "issues": names,
            "cast": cast(),
        }
        own = read_yaml(root / "style.yml")
        own = own if isinstance(own, dict) else {}
        result["look"] = {
            "art": own.get("art"),
            "words": str(own.get("words") or ""),
            "negative": str(own.get("negative") or ""),
            "model": own.get("model") or "",
            "ref_model": own.get("ref_model") or "",
            "candidates": own.get("candidates", 4),
            "trim": own.get("trim", True),
            "print_look": own.get("print_look", "none"),
            "print_looks": list(LOOKS),
            "lettering": letters(own),
            "fonts": sorted(
                p.relative_to(root).as_posix() for p in (root / fonts.FOLDER).glob("[!.]*.ttf")
            ),
            "built_in": list(FONTS),
            "arts": [
                {"name": n, "about": a.about, "words": a.words, "negative": a.negative}
                for n, a in ARTS.items()
            ],
        }
        try:
            project.style()
        except ComicError as e:
            result["look"]["error"] = str(e).replace(f"{root}/", "")
        result["helper"] = story.settings.public()
        try:
            papers = books.sheets_for(project.style().size)
        except ComicError:
            papers = []
        result["printing"] = asdict(load_printing()) | {"papers": papers}
        if names:
            result["issue"] = issue_state(issue if issue in names else names[0])
        return result

    @app.get("/api/jobs")
    def jobs() -> list[dict]:
        return queue.list()

    @app.get("/api/models")
    def list_models() -> dict:
        """Asked for once, and empty with the reason when the server cannot be reached."""
        try:
            settings = pictures._limn_settings(project.style().provider)
        except ComicError as e:
            return {"models": [], "usual": None, "error": str(e), "service": "", "refs": True}
        name = settings["provider"]
        told = {
            "usual": settings.get("model"),
            "service": name,
            "refs": pictures.takes_refs(settings),
        }
        try:
            if name not in models:
                models[name] = limn.core.list_models(settings)
            able = [m for m in models[name] if pictures.edits(m)]
            return {"models": models[name], "error": "", "edit": able, **told}
        except (ComicError, ProviderError, ValueError, OSError) as e:
            return {"models": [], "error": str(e), **told}

    @app.get("/file/{path:path}")
    def file(path: str, request: Request) -> FileResponse:
        """A picture, its record, a book or its web page. Nothing else, and nothing outside the
        project."""
        full = (root / path).resolve()
        hidden = any(part.startswith(".") for part in Path(path).parts)
        web = WEB.fullmatch(path)
        wanted = web or full.suffix in (".png", ".json", ".pdf", ".cbz")
        if hidden or not wanted or not full.is_relative_to(root) or not full.is_file():
            raise ComicError("there is no such file")
        headers = {"Cache-Control": "private, max-age=86400"}
        if web:
            # It came in a folder that somebody else may have made, so it cannot act as the app.
            # It can show its own pictures, and nothing more.
            headers["Content-Security-Policy"] = (
                f"default-src 'none'; img-src http://{request.url.netloc}; "
                "style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                "frame-ancestors 'none'; sandbox allow-scripts"
            )
        if full.suffix == ".cbz":
            kind = "application/vnd.comicbook+zip"
            return FileResponse(full, media_type=kind, filename=full.name, headers=headers)
        return FileResponse(full, headers=headers)

    @app.get("/sample/{name}.jpg")
    def sample(name: str) -> Response:
        return sample_picture(name)

    @app.get("/api/page/{issue}/{number}.png")
    def draw(issue: str, number: int) -> Response:
        folder = project.issue(issue)
        style = replace(project.style(), dpi=PREVIEW_DPI)
        script = load_script(folder / "script.yml")
        found = next((p for p in script.book if p.number == number), None)
        if found is None:
            raise ComicError(f"there is no page {number}")
        with drawing:
            pdf, out = io.BytesIO(), io.BytesIO()
            books.write_reading_pdf(pdf, [compose(found, style, root, folder)], style, "")
            with pypdfium2.PdfDocument(pdf.getvalue()) as document:
                document[0].render(scale=PREVIEW_DPI / 72).to_pil().save(out, "PNG")
        return Response(out.getvalue(), media_type="image/png")

    # Changing

    @app.post("/api/look")
    def set_look(data: dict) -> dict:
        known = {
            "art",
            "words",
            "negative",
            "model",
            "ref_model",
            "candidates",
            "trim",
            "print_look",
        }
        values = {k: v for k, v in data.items() if k in known}
        with story.editing:
            set_values(root / "style.yml", values, load_style)
        return {}

    @app.post("/api/lettering")
    def set_letters(new: Letters) -> dict:
        values = new.model_dump(exclude={"name", "reset"}, exclude_none=True)
        with story.editing:
            path = root / "style.yml"
            set_lettering(path, new.name, None if new.reset else values, load_style)
        return {}

    @app.get("/api/fonts")
    def list_fonts() -> list[dict]:
        """Those on this computer, which the person's own browser can show by name."""
        return [
            {"name": f.name, "family": f.family, "bold": f.bold, "italic": f.italic}
            for f in fonts.installed().values()
        ]

    @app.post("/api/font/installed")
    def take_font(ask: FontName) -> dict:
        return {"font": fonts.keep_font(root, ask.name, fonts.read_installed(ask.name))}

    @app.post("/api/font")
    async def add_font(request: Request, name: str) -> dict:
        data = await _body(request, fonts.MOST, "that font is too big")
        return {"font": fonts.keep_font(root, name, data)}

    @app.post("/api/cast")
    def new_cast(new: Describe) -> dict:
        add_cast(root, new.kind, new.name, new.description)
        return {}

    @app.post("/api/describe")
    def describe(new: Describe) -> dict:
        """Change a description. Without a look, the part that is true of every look."""
        if new.kind not in FOLDERS or not NAME.fullmatch(new.name):
            raise ComicError(f"there is no {new.kind} '{new.name}'")
        path = root / FOLDERS[new.kind] / new.name / f"{new.kind}.yml"
        with story.editing:
            data = read_yaml(path)
            looks = (data.get("looks") or {}) if isinstance(data, dict) else {}
            if new.look is not None and new.look not in looks:
                raise ComicError(f"{new.name} has no look '{new.look}'")
            if new.look is None and not looks and not new.description.strip():
                raise ComicError("describe it in a few words")
            under = () if new.look is None else ("looks", new.look)
            set_values(path, {"description": new.description.strip()}, read_yaml, under)
        return {}

    @app.post("/api/scene")
    def scene(new: Scene) -> dict:
        path = project.issue(new.issue) / "script.yml"
        with story.editing:
            set_scene(path, new.position, new.scene.strip(), load_script)
        return {}

    @app.post("/api/script")
    def save_script(new: Script) -> dict:
        path = project.issue(new.issue) / "script.yml"
        with story.editing:
            if _version(path.read_text(encoding="utf-8")) != new.version:
                raise Changed(
                    "The script has changed since you opened it. Copy your words, then reload"
                )
            replace_file(path, new.text, load_script)
        return {}

    @app.post("/api/make")
    def make(ask: Make) -> dict:
        place = find(ask.slot)
        style = project.style()
        refs = [_inside(root, ref) for ref in ask.refs]
        notes: list[str] = []

        def recipe() -> dict:
            here, now = find(ask.slot), project.style()
            if ask.change is not None:
                order = pictures.to_change(ask.change, here.folder, here.target, ask.start, refs)
                if here.look:
                    order = replace(order, model=here.look.model, seed=here.look.seed)
            elif here.look:
                order = pictures.order_view(here.look, ask.slot.view, now)
            else:
                folder = project.issue(ask.slot.issue)
                script = load_script(folder / "script.yml")
                order = pictures.order_panel(
                    here.placed.panel, here.placed.rect, script, now, project, folder
                )
            notes[:] = order.notes
            seed = pictures.fresh_seed(order.seed, here.folder)
            order = replace(order, seed=seed, model=ask.model or order.model)
            return pictures.recipe(order, now, project)

        label = f"{place.label}: {ask.change}" if ask.change else place.label
        count, timeout = ask.count or style.candidates, style.settings.get("timeout")
        job = queue.add(place.key, label, recipe, count, place.folder, timeout)
        job.notes[:0] = notes
        return {"job": job.id}

    @app.delete("/api/jobs/{number}")
    def stop(number: int) -> dict:
        queue.stop(number)
        return {}

    @app.post("/api/pick")
    def pick(ask: Pick) -> dict:
        place = find(ask.slot)
        pictures.choose(place.folder, ask.number, place.target)
        return {}

    def idle(inside: Callable[[str], bool]) -> None:
        if any(j["state"] in ("waiting", "working") and inside(j["slot"]) for j in queue.list()):
            raise ComicError("pictures are being made. Wait, or stop them first")

    @app.post("/api/picture/remove")
    def remove_picture(ask: Pick) -> dict:
        place = find(ask.slot)
        idle(lambda slot: slot == place.key)
        candidate = place.folder / f"{ask.number}.png"
        if not candidate.is_file():
            raise ComicError(f"there is no number {ask.number}")
        gone = [candidate, candidate.with_suffix(".json")]
        if pictures.chosen(place.folder, place.target) == ask.number:
            gone += [place.target, place.target.with_suffix(".json")]
        return {"token": take_out(root, gone)}

    @app.post("/api/cast/remove")
    def remove_cast(who: Member) -> dict:
        """Panels keep the name, so that somebody added under it again is in them still."""
        if who.kind not in FOLDERS or not NAME.fullmatch(who.name):
            raise ComicError(f"there is no {who.kind} '{who.name}'")
        folder = root / FOLDERS[who.kind] / who.name
        if not folder.is_dir():
            raise ComicError(f"there is no {who.kind} '{who.name}'")
        idle(lambda slot: slot.startswith(f"{who.kind}/{who.name}/"))
        return {"token": take_out(root, [folder])}

    @app.post("/api/look/new")
    def new_look(new: NewLook) -> dict:
        with story.editing:
            idle(lambda slot: True)  # a picture that is being made remembers where others were
            add_look(root, new.kind, new.name, new.look, new.description, new.first, new.alike)
        return {}

    @app.post("/api/restore")
    def restore(ask: Token) -> dict:
        put_back(root, ask.token)
        return {}

    @app.post("/api/upload")
    async def upload(
        request: Request,
        kind: str,
        name: str,
        look: str | None = None,
        view: str = BASE,
        issue: str | None = None,
    ) -> dict:
        place = find(Slot(kind=kind, name=name, look=look, view=view, issue=issue))
        big = "that picture is too big. Save it smaller and try again"
        data = await _body(request, MOST_UPLOAD, big)
        most = pictures.OWN_REF if place.look else pictures.OWN_PANEL
        number = pictures.add_own(place.folder, io.BytesIO(data), most)
        pictures.choose(place.folder, number, place.target)
        return {"number": number}

    @app.post("/api/printing")
    async def set_printing(request: Request) -> dict:
        data = await request.json()
        values = {k: v for k, v in data.items() if k in Printing.__annotations__}
        save_printing(replace(load_printing(), **values))
        return {}

    @app.get("/api/print-test/{way}-{part}.pdf")
    def print_test(way: str, part: str) -> Response:
        out, style = io.BytesIO(), project.style()
        with drawing:
            write_test_pdf(out, way, part, style, paper(load_printing(), style.size))
        return Response(out.getvalue(), media_type="application/pdf")

    @app.post("/api/book")
    def make_book(ask: Issue) -> dict:
        folder = project.issue(ask.issue)
        style, script = project.style(), load_script(folder / "script.yml")
        now = load_printing()
        with drawing:
            pages = [compose(p, style, root, folder) for p in script.book]
            title = script.title or folder.name
            files = books.write_book(
                folder / "book", folder.name, pages, style, title, paper(now, style.size), now.turn,
                now.reverse,
            )  # fmt: skip
        made = files.made
        return {
            **{
                k: url(getattr(files, k))
                for k in ("reading", "pages", "booklet", "fronts", "backs", "full", "full_single")
            },
            "full_sheets": files.full_sheets,
            "full_paper": "Letter" if made.sheet == "letter" else "A4",
            "length": len(pages),
            "sheets": made.sheets,
            "sheet": made.sheet.upper(),
            "trim": made.trim,
            "blanks": made.blanks,
            "warnings": [w for p in pages for w in p.warnings],
        }

    @app.post("/api/web")
    def make_web(ask: Issue) -> dict:
        folder, script, style, pages = whole(ask.issue)
        with drawing:
            made = write_web(folder / "web", script, pages, style)
        return {"url": url(made), "folder": short(made.parent)}

    @app.post("/api/cbz")
    def make_cbz(ask: Issue) -> dict:
        folder, script, style, pages = whole(ask.issue)
        with drawing:
            made = write_cbz(folder / "book" / f"{folder.name}.cbz", script, pages, style)
        return {"url": url(made), "folder": short(made.parent)}

    def whole(issue: str) -> tuple:
        folder = project.issue(issue)
        style, script = project.style(), load_script(folder / "script.yml")
        return folder, script, style, [compose(p, style, root, folder) for p in script.book]

    add_story(app, story)
    return app


async def _body(request: Request, most: int, too_big: str) -> bytes:
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > most:
            raise ComicError(too_big)
    return bytes(data)


def _inside(root: Path, path: str) -> Path:
    full = (root / path).resolve()
    if not full.is_relative_to(root) or full.suffix != ".png" or not full.is_file():
        raise ComicError(f"there is no picture {path}")
    return full
