"""The app round a comic: the start screen, the settings, and which comic is open.

One comic is open at a time. Each gets an app of its own from `serve`, and this passes it whatever
is not answered here."""

from __future__ import annotations

import io
import threading
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from starlette.requests import Request

from . import __version__, service, shelf
from .arts import ARTS
from .checks import ComicError, read_yaml
from .project import SIZES, Project
from .serve import HEADER, create_app, guard, sample_picture, the_page
from .story_api import start_script


class Open(BaseModel):
    path: str | None = None
    id: str | None = None


class NewComic(BaseModel):
    title: str = Field(max_length=200)
    size: str = "a5"
    art: str = "modern"


class Example(BaseModel):
    fresh: bool = False


class Folder(BaseModel):
    path: str


class Service(BaseModel):
    name: str = ""
    kind: str
    address: str = Field("", max_length=2000)
    model: str = Field("", max_length=500)
    sign_in: str = "none"
    username: str = Field("", max_length=500)
    secret: str = Field("", max_length=8000)


class Name(BaseModel):
    name: str


def create_desk(project: Project | None = None) -> FastAPI:
    page = the_page()
    app = FastAPI(title="Panelwright", docs_url=None, redoc_url=None, openapi_url=None)
    guard(app)
    changing = threading.Lock()
    now: dict = {"app": None, "id": None, "helper": None}

    def idle() -> None:
        if now["app"] and any(j["state"] in LIVE for j in now["app"].state.queue.list()):
            raise ComicError(
                "pictures are still being made for the comic that is open. "
                "Wait for them, or stop them, then try again"
            )

    def open_(found: Project) -> None:
        root = found.root.resolve()
        read_yaml(root / "style.yml")  # or the page would open on nothing it can show
        name = shelf.comic_id(root)
        with changing:
            if now["id"] != name:
                if now["app"]:
                    idle()
                    # A key that is not written down lasts as long as Panelwright runs.
                    now["helper"] = now["app"].state.story.settings
                made = create_app(Project(root))
                if now["helper"]:
                    made.state.story.settings = now["helper"]
                now.update(app=made, id=name)
        shelf.remember(root)

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return page

    @app.get("/sample/{name}.jpg")
    def sample(name: str) -> Response:
        return sample_picture(name)

    # The start screen

    @app.get("/api/home")
    def home() -> dict:
        kept = shelf.load_shelf()
        try:
            found = service.services()
        except ComicError as e:
            found = {"error": str(e), "used": "", "services": [], "kinds": []}
        return {
            "version": __version__,
            "open": now["id"],
            "comics": [shelf.about(p) for p in kept.recent],
            "folder": shelf.short(kept.folder),
            "example": {"here": shelf.example() is not None, "copy": bool(shelf.example_copy())},
            "sizes": list(SIZES),
            "arts": [{"name": n, "about": a.about} for n, a in ARTS.items()],
            "service": found,
        }

    @app.get("/api/cover/{name}.jpg")
    def cover(name: str) -> Response:
        return small(shelf.cover(shelf.find(name)))

    @app.get("/api/example.jpg")
    def example_cover() -> Response:
        found = shelf.example()
        return small(found and shelf.cover(found))

    def small(path: Path | None) -> Response:
        if path is None:
            raise ComicError("it has no pictures yet")
        out = io.BytesIO()
        with Image.open(path) as image:
            ImageOps.fit(image.convert("RGB"), (320, 400)).save(out, "JPEG", quality=82)
        return Response(out.getvalue(), media_type="image/jpeg")

    @app.post("/api/open")
    def open_comic(ask: Open) -> dict:
        root = shelf.find(ask.id) if ask.id else shelf.whole(ask.path)
        open_(Project.find(root))
        return {"comic": now["id"]}

    @app.post("/api/comic")
    def new(ask: NewComic) -> dict:
        root, script = shelf.new_comic(ask.title, ask.size, ask.art)
        start_script(script, ask.title)
        try:
            open_(Project(root))
        except ComicError:
            shelf.remember(root)  # made, though not opened, so it has to be findable
            raise
        return {"comic": now["id"]}

    @app.post("/api/example")
    def example(ask: Example) -> dict:
        """The copy there is, or a new one."""
        root = None if ask.fresh else shelf.example_copy()
        if root is None:
            idle()  # or a copy would be made that could not be opened
            root = shelf.copy_example()
        open_(Project(root))
        return {"comic": now["id"]}

    @app.post("/api/forget")
    def forget(ask: Open) -> dict:
        shelf.forget(ask.id or "")
        return {}

    @app.get("/api/folders")
    def folders(path: str | None = None) -> dict:
        return shelf.look_in(path)

    @app.post("/api/folder")
    def folder(ask: Folder) -> dict:
        shelf.set_folder(ask.path)
        return {}

    # The service that makes pictures

    def changed() -> None:
        if now["app"]:
            now["app"].state.models.clear()

    @app.post("/api/service")
    def save_service(ask: Service) -> dict:
        name = service.save(**ask.model_dump())
        changed()
        return {"name": name}

    @app.post("/api/service/use")
    def use_service(ask: Name) -> dict:
        service.use(ask.name)
        changed()
        return {}

    @app.post("/api/service/test")
    def test_service(ask: Name) -> dict:
        return {"models": service.models(ask.name)}

    # Everything else is for the comic that is open

    async def comic(scope, receive, send) -> None:
        made, name = now["app"], now["id"]
        if scope["type"] == "http":
            request = Request(scope)
            refused = None
            if made is None:
                path = request.url.path
                refused = JSONResponse({"error": "No comic is open"}, 409)
                if request.method == "GET" and path == "/api/state":
                    refused = JSONResponse({"home": True, "version": __version__})
                elif request.method == "GET" and path == "/api/jobs":
                    refused = JSONResponse([])
            elif request.method not in ("GET", "HEAD") and request.headers.get(HEADER) != name:
                # From a tab that still shows the comic that was open before.
                refused = JSONResponse(
                    {"error": "Another comic has been opened since. Reload this page"}, 409
                )
            if refused:
                return await refused(scope, receive, send)
        await made(scope, receive, send)

    app.mount("/", comic)

    @app.exception_handler(ComicError)
    def explain(request: Request, e: ComicError) -> JSONResponse:
        return JSONResponse({"error": str(e)}, 400)

    if project:
        open_(project)
    return app


LIVE = ("waiting", "working")
