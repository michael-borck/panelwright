"""Fonts of the person's own: from a file, or from those installed on this computer.

A font that is used is copied into the comic, so that the comic looks the same anywhere."""

from __future__ import annotations

import io
import os
import re
import struct
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont
from reportlab.pdfbase.ttfonts import TTFError, TTFont

from .checks import ComicError

FOLDER = "fonts"  # in the project
MOST = 30 * 1024 * 1024  # bytes
PLAIN = (b"\x00\x01\x00\x00", b"true")  # how a TrueType file begins


@dataclass(frozen=True)
class Installed:
    name: str  # in full, such as Futura Bold
    family: str
    bold: bool
    italic: bool
    path: Path
    index: int  # in a file that holds several


def _places() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library/Fonts"]
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA", home)) / "Microsoft/Windows/Fonts"
        return [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts", local]
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), home / ".fonts",
            home / ".local/share/fonts"]  # fmt: skip


@lru_cache(maxsize=1)
def installed() -> dict[str, Installed]:
    """The fonts on this computer that a PDF can hold, by name."""
    found: dict[str, Installed] = {}
    for place in _places():
        for path in sorted(place.rglob("*")) if place.is_dir() else []:
            if path.suffix.lower() not in (".ttf", ".ttc"):
                continue
            try:
                with path.open("rb") as file:
                    starts = _starts(file)
                    usable = [i for i, at in enumerate(starts) if b"glyf" in _tables(file, at)]
                for i in usable:
                    face = ImageFont.truetype(str(path), 10, index=i)
                    family, style = face.getname()
                    if not family or family.startswith("."):  # the system's private ones
                        continue
                    # Without letters of its own it draws the same empty box for each.
                    if len({bytes(face.getmask(c)) for c in "AZaz"}) < 3:
                        continue
                    style = style or "Regular"
                    name = family if style == "Regular" else f"{family} {style}"
                    slanted = "Italic" in style or "Oblique" in style
                    font = Installed(name, family, "Bold" in style, slanted, path, i)
                    found.setdefault(name, font)
            except (OSError, struct.error, ValueError):
                continue  # one broken font must not hide the rest
    return dict(sorted(found.items(), key=lambda f: f[0].lower()))


def _starts(file) -> list[int]:
    """Where each font in a file begins."""
    if file.read(4) != b"ttcf":
        return [0]
    file.seek(8)
    (count,) = struct.unpack(">I", file.read(4))
    return list(struct.unpack(f">{count}I", file.read(4 * count)))


def _tables(file, start: int) -> dict[bytes, tuple[int, int, int]]:
    file.seek(start)
    if file.read(4) not in PLAIN:
        return {}
    (count,) = struct.unpack(">H", file.read(2))
    file.seek(start + 12)
    rows = [struct.unpack(">4sIII", file.read(16)) for _ in range(count)]
    return {tag: (check, at, size) for tag, check, at, size in rows}


def read_installed(name: str) -> bytes:
    """An installed font as a file of its own, taken out of any collection it is in."""
    font = installed().get(name)
    if font is None:
        raise ComicError(f"there is no font '{name}' on this computer")
    with font.path.open("rb") as file:
        starts = _starts(file)
        if len(starts) == 1 and starts[0] == 0:
            file.seek(0)
            return file.read()
        start = starts[font.index]
        tables = _tables(file, start)
        file.seek(start)
        head, body = file.read(12), b""
        rows, first = b"", 12 + 16 * len(tables)
        for tag, (check, at, size) in tables.items():
            file.seek(at)
            rows += struct.pack(">4sIII", tag, check, first + len(body), size)
            body += file.read(size) + b"\0" * (-size % 4)
    return head + rows + body


def keep_font(root: Path, name: str, data: bytes) -> str:
    """Put a font in the comic's own folder. Returns what style.yml should call it."""
    if data[:4] in (b"OTTO", b"wOFF", b"wOF2", b"ttcf"):
        raise ComicError("only TrueType fonts work, whose files end in .ttf. Look for that version")
    try:
        face = TTFont("trial", io.BytesIO(data)).face
    except TTFError as e:
        raise ComicError(f"that font cannot be used ({e})") from None
    except Exception:  # a damaged file can fail anywhere in the reader
        raise ComicError("that is not a font this can read. Try a .ttf file") from None
    if not all(ord(c) in face.charToGlyph for c in "AZaz"):
        raise ComicError("that font has no ordinary letters")
    stem = re.sub(r"[^A-Za-z0-9]+", "-", Path(name).stem).strip("-")[:60] or "font"
    folder = root / FOLDER
    folder.mkdir(exist_ok=True)
    number = 1
    while True:
        path = folder / f"{stem}{f'-{number}' if number > 1 else ''}.ttf"
        if not path.exists():
            path.write_bytes(data)
            break
        if path.read_bytes() == data:
            break
        number += 1  # never changed in place, as pages may be drawing with the old one
    return f"{FOLDER}/{path.name}"
