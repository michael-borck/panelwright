"""The commands."""

from __future__ import annotations

import functools
import os
import socket
import sys
import threading
from dataclasses import replace
from pathlib import Path

import typer

from . import book as books
from . import pictures
from .advice import script_advice
from .arts import ARTS
from .characters import BASE, THING_VIEWS, VIEWS, load_look
from .checks import ComicError
from .layout import Placed, lay_out
from .matter import made_by_models
from .printing import load_printing, paper
from .project import Project, Style, create_project
from .render import ComposedPage, compose
from .script import Script, load_script
from .share import write_cbz, write_web
from .unfinished import is_unfinished

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Make short comics one panel at a time.",
    epilog="How to write a script: "
    "https://github.com/michael-borck/panelwright/blob/main/docs/writing-a-script.md",
)

ISSUE = typer.Argument(None, help="The issue's folder name. Not needed when there is only one.")
PROJECT = typer.Option(
    None, "--project", "-p", help="The comic project's folder. Found if left out."
)


def _comic(start: Path | None) -> Project:
    """The project, unless the app is partway through moving its pictures or was cut off there."""
    found = Project.find(start)
    if is_unfinished(found.root):
        raise ComicError(
            "a change to this comic has not finished. If Panelwright is open, wait a moment. If it "
            "was cut off, open the comic with `panelwright serve`, which puts it back as it was"
        )
    return found


def explained(command):
    """Show a ComicError as a message, not a traceback."""

    @functools.wraps(command)
    def run(*args, **kwargs):
        try:
            return command(*args, **kwargs)
        except ComicError as e:
            typer.secho(str(e), fg="red", err=True)
            raise typer.Exit(1) from None

    return run


@app.callback()
def main() -> None:
    pass


@app.command()
@explained
def new(
    folder: Path = typer.Argument(Path("comics"), help="Where to start the project."),
    size: str = typer.Option(
        "a5", help="a5, half-letter, pack-in, us-comic, or millimetres: 120x180."
    ),
    issue: str = typer.Option("01", help="A name for the first issue."),
    art: str = typer.Option("modern", help=f"The art style: {', '.join(ARTS)}."),
) -> None:
    """Start a comic project."""
    script = create_project(folder, size, issue, art)
    typer.echo(f"Started {folder}. Write the script in {script}, then run `panelwright page`.")


@app.command()
@explained
def serve(
    project: Path | None = PROJECT,
    port: int = typer.Option(8420, help="Where to listen. The next free one is used if taken."),
    open_page: bool = typer.Option(True, "--open/--no-open", help="Open it in the browser."),
    until_closed: bool = typer.Option(
        False, hidden=True, help="Stop when standard input closes. For the desktop app."
    ),
) -> None:
    """Open the app: the whole workflow on a web page, on this computer only.

    Without a comic here, it opens on a screen to start one or open another."""
    import uvicorn  # here, so that the other commands start quickly

    from .desk import create_desk

    try:
        found = Project.find(project)
    except ComicError:
        if project is not None:
            raise
        found = None  # so it opens on the start screen
    made = create_desk(found)
    sock = _listen(port)
    address = f"http://127.0.0.1:{sock.getsockname()[1]}/"
    typer.echo(f"Panelwright is at {address}  (Ctrl+C to stop)")
    if open_page:
        threading.Timer(0.8, typer.launch, [address]).start()
    server = uvicorn.Server(uvicorn.Config(made, log_level="warning"))
    if until_closed:
        threading.Thread(target=_stop_with, args=[sys.stdin.buffer], daemon=True).start()
    server.run(sockets=[sock])


def _stop_with(opened) -> None:
    """End this program when the one that started it closes the pipe, or is gone."""
    while opened.read(1024):
        pass
    os._exit(0)  # at once, as a picture may take minutes more


def _listen(port: int) -> socket.socket:
    for number in (*range(port, min(port + 20, 65536)), 0):
        sock = socket.socket()
        if sys.platform != "win32":  # there it would let two programs share a port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", number))
            return sock
        except OSError:
            sock.close()
    raise ComicError("no free port to listen on")


@app.command()
@explained
def styles() -> None:
    """List the ready-made art styles and the words each one uses."""
    for name, art in ARTS.items():
        typer.echo(f"{name}: {art.about}\n  words: {art.words}\n  negative: {art.negative}\n")
    typer.echo("Choose one with `art:` in style.yml. Write `words:` there to use your own.")


@app.command()
@explained
def check(issue: str | None = ISSUE, project: Path | None = PROJECT) -> None:
    """Check a script and suggest improvements. Changes nothing, and needs no image model."""
    comic = _comic(project)
    style, folder = comic.style(), comic.issue(issue)
    script = load_script(folder / "script.yml")
    found = script_advice(script, comic)
    for p in script.book:
        found += compose(p, style, comic.root, folder).warnings
    for line in found:
        typer.echo(f"- {line}")
    typer.echo(f"{len(found)} suggestion{'s' * (len(found) != 1)}" if found else "No suggestions")


@app.command()
@explained
def page(
    issue: str | None = ISSUE,
    number: int | None = typer.Option(
        None, "--page", "-n", help="Build only this page. 0 is the cover."
    ),
    project: Path | None = PROJECT,
) -> None:
    """Check the script and lay out its pages. Panels with no picture get a placeholder."""
    style, _, folder, pages = _compose(issue, project, number)
    out = folder / "pages"
    paths = books.write_page_pngs(out, pages, style)
    if number is None:  # pages the script no longer has
        for old in (*out.glob("page-*.png"), out / "cover.png", out / "back.png"):
            if old not in paths and old.is_file():
                old.unlink()
    typer.echo(f"{len(paths)} page{'s' * (len(paths) != 1)} in {out}")


@app.command()
@explained
def book(
    issue: str | None = ISSUE,
    sheet: str | None = typer.Option(None, help="Paper for the booklet: a4, letter or a3."),
    project: Path | None = PROJECT,
) -> None:
    """Make a PDF to read, and booklet PDFs to print, fold and staple."""
    style, script, folder, pages = _compose(issue, project)
    printing = load_printing()
    title = script.title or folder.name
    files = books.write_book(
        folder / "book", folder.name, pages, style, title, sheet or paper(printing, style.size),
        printing.turn, printing.reverse,
    )  # fmt: skip
    made = files.made
    how = "as your printer test found" if printing.tested else "flipped on the short edge"
    typer.echo(f"To read: {files.reading}")
    typer.echo(f"To print on both sides at once: {files.booklet}")
    typer.echo(f"To print one side, then the other: {files.fronts.name}, then {files.backs.name}")
    typer.echo(f"For a booklet program, with blank pages added: {files.pages.name}")
    typer.echo(
        f"Full pages to staple on the left: {files.full.name} (both sides, flipped on the long "
        f"edge) or {files.full_single.name}"
    )
    typer.echo(
        f"  Booklet: {made.sheets} {made.sheet.upper()} sheet{'s' * (made.sheets != 1)}, landscape, at "
        f"actual size, {how}"
    )
    if made.trim:
        typer.echo("  Fold and staple, then trim to the corner marks")
    if made.blanks:
        typer.echo(f"  {made.blanks} blank, because a booklet's pages come in fours")
    _say_ai(script, folder)


def _say_ai(script: Script, folder: Path) -> None:
    if made_by_models(script, folder)[1] and not (script.back and script.back.matter.ai):
        typer.echo("The book does not say that AI made pictures in it. `ai:` under `back:` can")


@app.command()
@explained
def web(issue: str | None = ISSUE, project: Path | None = PROJECT) -> None:
    """Make a web page to flick through the comic, in a folder to put on a website."""
    style, script, folder, pages = _compose(issue, project)
    made = write_web(folder / "web", script, pages, style)
    typer.echo(f"Open {made} to read it. To put it online, copy the whole folder {made.parent}")
    _say_ai(script, folder)


@app.command()
@explained
def cbz(issue: str | None = ISSUE, project: Path | None = PROJECT) -> None:
    """Make a CBZ file, for comic reader apps."""
    style, script, folder, pages = _compose(issue, project)
    typer.echo(f"Made {write_cbz(folder / 'book' / f'{folder.name}.cbz', script, pages, style)}")
    _say_ai(script, folder)


COUNT = typer.Option(None, "--count", "-c", min=1, max=20, help="How many pictures to make.")
MODEL = typer.Option(None, "--model", "-m", help="Use this model in place of the usual one.")
SEED = typer.Option(None, "--seed", min=0, help="Start from this seed.")
CHANGE = typer.Option(
    None, help="Alter one thing in the chosen picture, such as 'make the hat red'."
)
FROM = typer.Option(
    None, "--from", help="With --change: work on this candidate, not the chosen picture."
)
REF = typer.Option(
    None, help="With --change: a picture to copy from. The words can call it picture 2."
)
LOOK = typer.Option(None, help="Which look, if there are several.")
UPLOAD = typer.Option(None, help="Use a picture of your own, in place of making one.")
PICK = typer.Option(None, "--pick", help="Keep this candidate. Makes nothing new.")
DRY = typer.Option(False, "--dry-run", help="Show what would be asked for, and stop.")
PANEL = typer.Argument(help="The panel's name, or its position such as p01-03.")
WHICH = typer.Option(None, "--issue", "-i", help="The issue. Not needed when there is only one.")


@app.command()
@explained
def character(
    name: str = typer.Argument(help="The character's folder name."),
    look: str | None = LOOK,
    view: str | None = typer.Option(None, help=f"{BASE}, {', '.join(VIEWS)}."),
    count: int | None = COUNT,
    model: str | None = MODEL,
    seed: int | None = SEED,
    change: str | None = CHANGE,
    start: int | None = FROM,
    ref: list[Path] | None = REF,
    upload: Path | None = UPLOAD,
    pick: int | None = PICK,
    dry_run: bool = DRY,
    project: Path | None = PROJECT,
) -> None:
    """Make a character's base picture, then each reference view from it."""
    _cast(
        "character",
        name,
        look,
        view,
        count,
        model,
        seed,
        change,
        start,
        ref,
        upload,
        pick,
        dry_run,
        project,
    )


@app.command()
@explained
def thing(
    name: str = typer.Argument(help="The thing's folder name."),
    look: str | None = LOOK,
    view: str | None = typer.Option(None, help=f"{BASE}, {', '.join(THING_VIEWS)}."),
    count: int | None = COUNT,
    model: str | None = MODEL,
    seed: int | None = SEED,
    change: str | None = CHANGE,
    start: int | None = FROM,
    ref: list[Path] | None = REF,
    upload: Path | None = UPLOAD,
    pick: int | None = PICK,
    dry_run: bool = DRY,
    project: Path | None = PROJECT,
) -> None:
    """Make a picture of a thing that must look the same each time, such as a tool or a boat."""
    _cast(
        "thing",
        name,
        look,
        view,
        count,
        model,
        seed,
        change,
        start,
        ref,
        upload,
        pick,
        dry_run,
        project,
    )


def _cast(
    kind: str,
    name: str,
    look: str | None,
    view: str | None,
    count: int | None,
    model: str | None,
    seed: int | None,
    change: str | None,
    start: int | None,
    ref: list[Path] | None,
    upload: Path | None,
    pick: int | None,
    dry_run: bool,
    project: Path | None,
) -> None:
    _one_job(change, start, ref, upload, pick)
    comic = _comic(project)
    who = load_look(comic.root, name, look, kind)
    if view is None:
        if who.picture(BASE).is_file():
            if (pick, change, upload) != (None, None, None):
                raise ComicError("there is a base picture already, so say which --view you mean")
            for v in (BASE, *who.views):
                state = "made" if who.picture(v).is_file() else "-"
                if v != BASE and pictures.is_stale(who.picture(v), who.picture(BASE)):
                    state = "made from an older base picture"
                typer.echo(f"{v:8} {state}")
            typer.echo("Say which to make with --view")
            return
        view = BASE
    if view != BASE and view not in who.views:
        raise ComicError(f"unknown view '{view}' (known: {BASE}, {', '.join(who.views)})")
    folder, target = who.candidates / view, who.picture(view)
    if upload is not None:
        _pick(folder, pictures.add_own(folder, upload, pictures.OWN_REF), target)
        return
    if pick is not None:
        _pick(folder, pick, target)
        return
    style = comic.style()
    if change is not None:
        order = pictures.to_change(change, folder, target, start, _whole(ref))
        order = replace(order, model=who.model, seed=who.seed)
    else:
        order = pictures.order_view(who, view, style)
    _offer(order, style, comic, folder, target, count, model, seed, dry_run)


@app.command()
@explained
def panel(
    name: str = PANEL,
    issue: str | None = WHICH,
    count: int | None = COUNT,
    model: str | None = MODEL,
    seed: int | None = SEED,
    change: str | None = CHANGE,
    start: int | None = FROM,
    ref: list[Path] | None = REF,
    upload: Path | None = UPLOAD,
    pick: int | None = PICK,
    dry_run: bool = DRY,
    project: Path | None = PROJECT,
) -> None:
    """Make candidate pictures for a panel, and keep the one you choose."""
    _one_job(change, start, ref, upload, pick)
    comic = _comic(project)
    style, folder = comic.style(), comic.issue(issue)
    script = load_script(folder / "script.yml")
    found = _find_panel(script, name, style)
    key = found.panel.id
    candidates, target = folder / "candidates" / key, folder / "panels" / f"{key}.png"
    if upload is not None:
        pick = pictures.add_own(candidates, upload, pictures.OWN_PANEL)
    if pick is not None:
        _pick(candidates, pick, target)
        return
    if change is not None:
        order = pictures.to_change(change, candidates, target, start, _whole(ref))
    else:
        order = pictures.order_panel(found.panel, found.rect, script, style, comic, folder)
    _offer(order, style, comic, candidates, target, count, model, seed, dry_run)


@app.command()
@explained
def regenerate(
    name: str = PANEL,
    issue: str | None = WHICH,
    project: Path | None = PROJECT,
) -> None:
    """Make a panel's picture again from its saved settings. The chosen picture stays."""
    comic = _comic(project)
    style, folder = comic.style(), comic.issue(issue)
    key = _find_panel(load_script(folder / "script.yml"), name, style).panel.id
    target = folder / "panels" / f"{key}.png"
    record = pictures.read_record(target.with_suffix(".json"))
    candidates = folder / "candidates" / key
    timeout = style.settings.get("timeout")
    for number in pictures.make(record, 1, comic.root, candidates, timeout):
        new = candidates / f"{number}.png"
        same = target.is_file() and pictures.same_picture(new, target)
        typer.echo(f"{new}\n{'The same picture as' if same else 'Not quite the same as'} {target}")
        typer.echo(f"To use it: --pick {number}")


def _find_panel(script: Script, name: str, style: Style) -> Placed:
    for p in script.book:
        for item in lay_out(p, style.size, style.margin, style.gutter):
            if not item.panel.rows and name in (item.panel.id, item.panel.position):
                return item
    ids = ", ".join(item.id for p in script.book for item in p.panels())
    raise ComicError(f"there is no panel '{name}'. The script has: {ids}")


def _one_job(
    change: str | None,
    start: int | None,
    refs: list[Path] | None,
    upload: Path | None,
    pick: int | None,
) -> None:
    if sum(job is not None for job in (change, upload, pick)) > 1:
        raise ComicError("use one of --change, --upload and --pick at a time")
    if change is None and (start is not None or refs):
        raise ComicError("--from and --ref go with --change")


def _whole(refs: list[Path] | None) -> list[Path]:
    return [r.resolve() for r in refs or []]


def _offer(
    order: pictures.Order,
    style: Style,
    comic: Project,
    folder: Path,
    target: Path,
    count: int | None,
    model: str | None,
    seed: int | None,
    dry_run: bool,
) -> None:
    """Make candidates and let the person choose. Nothing is ever chosen for them."""
    seed = pictures.fresh_seed(order.seed, folder) if seed is None else seed
    order = replace(order, model=model or order.model, seed=seed)
    for note in order.notes:
        typer.secho(f"Note: {note}", fg="yellow", err=True)
    wanted = pictures.recipe(order, style, comic)
    typer.echo(f"Model: {wanted['model']}, {order.size[0]} x {order.size[1]}")
    for n, ref in enumerate(wanted["refs"], start=1):
        typer.echo(f"Reference {n}: {ref['path']}")
    typer.echo(f"Prompt: {order.prompt}")
    if dry_run:
        return
    made: list[int] = []
    try:
        count = count or style.candidates
        for number in pictures.make(
            wanted, count, comic.root, folder, style.settings.get("timeout")
        ):
            made.append(number)
            typer.echo(f"Made {folder / f'{number}.png'}")
    finally:  # a later failure should not hide the pictures that did arrive
        if made:
            sheet = pictures.contact_sheet(folder, made)
            typer.echo(f"Side by side: {sheet}")
    if not sys.stdin.isatty():
        typer.echo("To keep one, run this again with --pick and its number")
        return
    typer.launch(str(sheet))
    answer = typer.prompt("Keep which number? Enter for none", default="", show_default=False)
    if answer.strip():
        if not answer.strip().isdigit():
            raise ComicError(f"'{answer}' is not a number. Nothing was kept")
        _pick(folder, int(answer), target)


def _pick(folder: Path, number: int, target: Path) -> None:
    pictures.choose(folder, number, target)
    typer.echo(f"Kept {number} as {target}")


def _compose(
    issue: str | None, root: Path | None, number: int | None = None
) -> tuple[Style, Script, Path, list[ComposedPage]]:
    project = _comic(root)
    style = project.style()
    folder = project.issue(issue)
    script = load_script(folder / "script.yml")
    wanted = [p for p in script.book if number in (None, p.number)]
    if not wanted:
        raise ComicError(f"there is no page {number}. The script has {len(script.pages)}")
    pages = [compose(p, style, project.root, folder) for p in wanted]
    for composed in pages:
        for warning in composed.warnings:
            typer.secho(f"Check {warning}", fg="yellow", err=True)
    if number is None:
        ids = {panel.id for p in script.book for panel in p.panels()}
        for picture in sorted((folder / "panels").glob("[!.]*.png")):
            if picture.stem not in ids:
                typer.secho(f"Check {picture}: no panel uses this picture", fg="yellow", err=True)
    empty = sum(
        1 for c in pages for p in c.placed if not p.panel.rows and p.panel.id not in c.pictures
    )
    if empty:
        typer.echo(f"{empty} panel{'s' * (empty != 1)} with no picture yet")
    return style, script, folder, pages
