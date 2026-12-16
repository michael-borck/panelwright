"""The commands."""

from __future__ import annotations

import functools
import sys
from dataclasses import replace
from pathlib import Path

import typer

from . import book as books
from . import pictures
from .advice import script_advice
from .arts import ARTS
from .characters import BASE, VIEWS, load_look
from .checks import ComicError
from .layout import Placed, lay_out
from .project import Project, Style, create_project
from .render import ComposedPage, compose
from .script import Script, load_script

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
def styles() -> None:
    """List the ready-made art styles and the words each one uses."""
    for name, art in ARTS.items():
        typer.echo(f"{name}: {art.about}\n  words: {art.words}\n  negative: {art.negative}\n")
    typer.echo("Choose one with `art:` in style.yml. Write `words:` there to use your own.")


@app.command()
@explained
def check(issue: str | None = ISSUE, project: Path | None = PROJECT) -> None:
    """Check a script and suggest improvements. Changes nothing, and needs no image model."""
    comic = Project.find(project)
    style, folder = comic.style(), comic.issue(issue)
    script = load_script(folder / "script.yml")
    found = script_advice(script, comic)
    for p in script.pages:
        found += compose(p, style, comic.root, folder).warnings
    for line in found:
        typer.echo(f"- {line}")
    typer.echo(f"{len(found)} suggestion{'s' * (len(found) != 1)}" if found else "No suggestions")


@app.command()
@explained
def page(
    issue: str | None = ISSUE,
    number: int | None = typer.Option(None, "--page", "-n", help="Build only this page."),
    project: Path | None = PROJECT,
) -> None:
    """Check the script and lay out its pages. Panels with no picture get a placeholder."""
    style, _, folder, pages = _compose(issue, project, number)
    out = folder / "pages"
    paths = books.write_page_pngs(out, pages, style)
    if number is None:  # pages the script no longer has
        for old in out.glob("page-*.png"):
            if old not in paths:
                old.unlink()
    typer.echo(f"{len(paths)} page{'s' * (len(paths) != 1)} in {out}")


@app.command()
@explained
def book(
    issue: str | None = ISSUE,
    sheet: str | None = typer.Option(None, help="Paper for the booklet: a4, letter or a3."),
    project: Path | None = PROJECT,
) -> None:
    """Make a PDF to read, and a booklet PDF to print, fold and staple."""
    style, script, folder, pages = _compose(issue, project)
    books.choose_sheet(style.size, sheet)  # before anything is written
    out = folder / "book"
    out.mkdir(exist_ok=True)
    reading, booklet = out / f"{folder.name}.pdf", out / f"{folder.name}-booklet.pdf"
    title = script.title or folder.name
    books.write_reading_pdf(str(reading), pages, style, title)
    made = books.write_booklet_pdf(str(booklet), pages, style, title, sheet)
    typer.echo(f"To read:  {reading}")
    typer.echo(f"To print: {booklet}")
    typer.echo(
        f"  {made.sheets} {made.sheet.upper()} sheet{'s' * (made.sheets != 1)}, landscape, at "
        "actual size, double-sided, flipped on the short edge"
    )
    if made.trim:
        typer.echo("  Fold and staple, then trim to the corner marks")
    if made.blanks:
        typer.echo(f"  {made.blanks} blank at the end, because a booklet's pages come in fours")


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
PICK = typer.Option(None, "--pick", help="Keep this candidate. Makes nothing new.")
DRY = typer.Option(False, "--dry-run", help="Show what would be asked for, and stop.")
PANEL = typer.Argument(help="The panel's name, or its position such as p01-03.")
WHICH = typer.Option(None, "--issue", "-i", help="The issue. Not needed when there is only one.")


@app.command()
@explained
def character(
    name: str = typer.Argument(help="The character's folder name."),
    look: str | None = typer.Option(None, help="Which look, if there are several."),
    view: str | None = typer.Option(None, help=f"{BASE}, {', '.join(VIEWS)}."),
    count: int | None = COUNT,
    model: str | None = MODEL,
    seed: int | None = SEED,
    change: str | None = CHANGE,
    start: int | None = FROM,
    ref: list[Path] | None = REF,
    pick: int | None = PICK,
    dry_run: bool = DRY,
    project: Path | None = PROJECT,
) -> None:
    """Make a character's base picture, then each reference view from it."""
    _only_with_change(change, start, ref)
    comic = Project.find(project)
    who = load_look(comic.root, name, look)
    if view is None:
        if who.picture(BASE).is_file():
            if pick is not None or change is not None:
                raise ComicError("there is a base picture already, so say which --view you mean")
            for v in (BASE, *VIEWS):
                state = "made" if who.picture(v).is_file() else "-"
                if v != BASE and pictures.is_stale(who.picture(v), who.picture(BASE)):
                    state = "made from an older base picture"
                typer.echo(f"{v:8} {state}")
            typer.echo("Say which to make with --view")
            return
        view = BASE
    style = comic.style()
    folder = comic.root / "characters" / name / "candidates" / (who.look or "") / view
    if change is not None and pick is None:
        order = _change(change, folder, who.picture(view), start, ref)
        order = replace(order, model=who.model, seed=who.seed)
    else:
        order = pictures.order_view(who, view, style)
    _offer(order, style, comic, folder, who.picture(view), count, model, seed, pick, dry_run)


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
    pick: int | None = PICK,
    dry_run: bool = DRY,
    project: Path | None = PROJECT,
) -> None:
    """Make candidate pictures for a panel, and keep the one you choose."""
    _only_with_change(change, start, ref)
    comic = Project.find(project)
    style, folder = comic.style(), comic.issue(issue)
    script = load_script(folder / "script.yml")
    found = _find_panel(script, name, style)
    key = found.panel.id
    candidates, target = folder / "candidates" / key, folder / "panels" / f"{key}.png"
    if pick is not None:
        _pick(candidates, pick, target)
        return
    if change is not None:
        order = _change(change, candidates, target, start, ref)
    else:
        order = pictures.order_panel(found.panel, found.rect, script, style, comic, folder)
    _offer(order, style, comic, candidates, target, count, model, seed, None, dry_run)


@app.command()
@explained
def regenerate(
    name: str = PANEL,
    issue: str | None = WHICH,
    project: Path | None = PROJECT,
) -> None:
    """Make a panel's picture again from its saved settings. The chosen picture stays."""
    comic = Project.find(project)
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
    for p in script.pages:
        for item in lay_out(p, style.size, style.margin, style.gutter):
            if not item.panel.rows and name in (item.panel.id, item.panel.position):
                return item
    ids = ", ".join(item.id for p in script.pages for item in p.panels())
    raise ComicError(f"there is no panel '{name}'. The script has: {ids}")


def _only_with_change(change: str | None, start: int | None, refs: list[Path] | None) -> None:
    if change is None and (start is not None or refs):
        raise ComicError("--from and --ref go with --change")


def _change(
    change: str, folder: Path, target: Path, start: int | None, refs: list[Path] | None
) -> pictures.Order:
    if start is not None:
        source = folder / f"{start}.png"
        if not source.is_file():
            raise ComicError(f"there is no candidate {start} in {folder}")
    elif target.is_file():
        source = pictures.as_candidate(folder, target)
    else:
        raise ComicError(f"there is no {target} to change yet. Pick one, or say --from")
    return pictures.order_change(change, source, [r.resolve() for r in refs or []], None, None)


def _offer(
    order: pictures.Order,
    style: Style,
    comic: Project,
    folder: Path,
    target: Path,
    count: int | None,
    model: str | None,
    seed: int | None,
    pick: int | None,
    dry_run: bool,
) -> None:
    """Make candidates and let the person choose. Nothing is ever chosen for them."""
    if pick is not None:
        _pick(folder, pick, target)
        return
    order = replace(order, model=model or order.model, seed=order.seed if seed is None else seed)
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
    project = Project.find(root)
    style = project.style()
    folder = project.issue(issue)
    script = load_script(folder / "script.yml")
    wanted = [p for p in script.pages if number in (None, p.number)]
    if not wanted:
        raise ComicError(f"there is no page {number}. The script has {len(script.pages)}")
    pages = [compose(p, style, project.root, folder) for p in wanted]
    for composed in pages:
        for warning in composed.warnings:
            typer.secho(f"Check {warning}", fg="yellow", err=True)
    if number is None:
        ids = {panel.id for p in script.pages for panel in p.panels()}
        for picture in sorted((folder / "panels").glob("[!.]*.png")):
            if picture.stem not in ids:
                typer.secho(f"Check {picture}: no panel uses this picture", fg="yellow", err=True)
    empty = sum(
        1 for c in pages for p in c.placed if not p.panel.rows and p.panel.id not in c.pictures
    )
    if empty:
        typer.echo(f"{empty} panel{'s' * (empty != 1)} with no picture yet")
    return style, script, folder, pages
