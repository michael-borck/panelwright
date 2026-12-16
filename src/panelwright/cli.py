"""The commands."""

from __future__ import annotations

import functools
from pathlib import Path

import typer

from . import book as books
from .checks import ComicError
from .project import Project, Style, create_project
from .render import ComposedPage, compose
from .script import Script, load_script

app = typer.Typer(
    no_args_is_help=True, add_completion=False, help="Make short comics one panel at a time."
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
) -> None:
    """Start a comic project."""
    script = create_project(folder, size, issue)
    typer.echo(f"Started {folder}. Write the script in {script}, then run `panelwright page`.")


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
    empty = sum(
        1 for c in pages for p in c.placed if not p.panel.rows and p.panel.id not in c.pictures
    )
    if empty:
        typer.echo(f"{empty} panel{'s' * (empty != 1)} with no picture yet")
    return style, script, folder, pages
