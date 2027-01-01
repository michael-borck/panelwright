"""A comic to read on a screen: a web page to flick through, and a CBZ file for reader apps."""

from __future__ import annotations

import hashlib
import io
import zipfile
from html import escape
from importlib import resources
from pathlib import Path

from .book import page_images
from .checks import ComicError
from .model import Script, Words
from .project import INCH, Style
from .render import ComposedPage

HIGH = 2000  # dots, the height of a page: sharp on a tablet, and under a megabyte
MARK = '<meta name="generator" content="Panelwright">'  # on a page that may be replaced
WHEN = (1980, 1, 1, 0, 0, 0)  # on everything in a CBZ, so the same comic makes the same file


def _pictures(pages: list[ComposedPage], style: Style) -> list[tuple[str, bytes, tuple[int, int]]]:
    """Each page's name, its JPEG, and its size in dots."""
    made = []
    images = page_images(pages, style, HIGH / (style.size[1] / INCH))
    for page, image in zip(pages, images, strict=True):
        data = io.BytesIO()
        image.save(data, "JPEG", quality=88, optimize=True)
        made.append((page.name, data.getvalue(), image.size))
    return made


def page_words(page: ComposedPage) -> str:
    """What is printed on a page, for somebody who cannot see it."""
    said = []
    if m := page.matter:
        said = [m.title, m.tagline, m.author, m.text, *m.credits, m.ai]
    said += [_spoken(w) for item in page.placed for w in item.panel.words]
    name = {"cover": "Cover", "back": "Back page"}.get(page.name, f"Page {page.number}")
    return " ".join(f"{s}." if s[-1].isalnum() else s for s in (name, *said) if s)


def _spoken(words: Words) -> str:
    who = str(words.who or "").replace("-", " ").strip()
    text = " ".join(words.text.split())
    return f"{who[0].upper()}{who[1:]}: {text}" if who else text


def write_web(folder: Path, script: Script, pages: list[ComposedPage], style: Style) -> Path:
    """A folder to put on a website as it is, with nothing in it from anywhere else."""
    target = folder / "index.html"
    if target.exists() and MARK not in target.read_text(encoding="utf-8", errors="replace"):
        raise ComicError(f"{target} was not made by Panelwright, so nothing was changed. Move it")
    title = script.title or folder.parent.name
    inside = folder / "pages"
    inside.mkdir(parents=True, exist_ok=True)
    figures, kept = [], set()
    for (name, data, (w, h)), page in zip(_pictures(pages, style), pages, strict=True):
        kept.add(f"{name}.jpg")
        (inside / f"{name}.jpg").write_bytes(data)
        # The link changes when the picture does, or a browser would go on showing the old one.
        stamp = hashlib.sha256(data).hexdigest()[:10]
        figures.append(
            f'<figure><img src="pages/{name}.jpg?v={stamp}" width="{w}" height="{h}" '
            f'loading="lazy" alt="{escape(page_words(page))}"></figure>'
        )
    for old in (*inside.glob("page-*.jpg"), inside / "cover.jpg", inside / "back.jpg"):
        if old.name not in kept:  # a page the script no longer has
            old.unlink(missing_ok=True)
    about = script.tagline or (script.back.matter.text if script.back else "")
    page = ""
    rest = (resources.files("panelwright") / "templates" / "web.html").read_text(encoding="utf-8")
    for key, value in (
        ("MARK", MARK),
        ("ABOUT", f'<meta name="description" content="{escape(about)}">' if about else ""),
        ("TITLE", escape(title)),
        ("PAGES", "\n".join(figures)),
    ):
        # In the order they come, so that nothing is looked for in the person's own words.
        before, rest = rest.split(f"{{{{{key}}}}}", 1)
        page += before + value
    target.write_text(page + rest, encoding="utf-8")
    return target


def write_cbz(target: Path, script: Script, pages: list[ComposedPage], style: Style) -> Path:
    """Pictures of the pages in a zip, in order, with the little that reader apps ask about it."""
    back = script.back.matter if script.back else None
    about = {
        "Title": script.title or target.stem,
        "Summary": (back.text if back else "") or script.tagline,
        "Notes": back.ai if back else "",
        "Writer": script.author,
        "PageCount": str(len(pages)),
    }
    facts = "".join(f"  <{k}>{escape(v)}</{k}>\n" for k, v in about.items() if v)
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w") as out:
        for n, (name, data, _) in enumerate(_pictures(pages, style), start=1):
            out.writestr(zipfile.ZipInfo(f"{n:03d}-{name}.jpg", WHEN), data)
        xml = f'<?xml version="1.0" encoding="utf-8"?>\n<ComicInfo>\n{facts}</ComicInfo>\n'
        out.writestr(zipfile.ZipInfo("ComicInfo.xml", WHEN), xml)
    return target
