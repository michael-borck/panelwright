"""A comic project on disk: style.yml, characters and issues."""

from __future__ import annotations

import re
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from .arts import ARTS
from .checks import ComicError, Problems, read_yaml
from .finish import LOOKS

INCH = 25.4
# What a comic may set for limn. Server addresses and passwords are left out on purpose: they
# belong in limn's own file, and this one is kept in git.
LIMN_SETTINGS = {
    "loras", "cfg_scale", "steps", "sampler", "scheduler", "ref_mode", "ref_weight", "timeout",
}  # fmt: skip
SIZES = {
    "a5": (148.0, 210.0),
    "half-letter": (5.5 * INCH, 8.5 * INCH),
    "pack-in": (5 * INCH, 7 * INCH),
    "us-comic": (6.625 * INCH, 10.25 * INCH),
}
FONTS = {
    "comic-neue": "ComicNeue-Regular.ttf",
    "comic-neue-bold": "ComicNeue-Bold.ttf",
    "comic-neue-italic": "ComicNeue-Italic.ttf",
    "comic-neue-bold-italic": "ComicNeue-BoldItalic.ttf",
    "patrick-hand": "PatrickHand-Regular.ttf",
    "bangers": "Bangers-Regular.ttf",
}
_WHITE = {"fill": "#111111", "colour": "#ffffff"}  # letters with a dark outline, to go on a picture
# What each kind of words looks like until style.yml says otherwise. `fill` is the box behind
# them, or the outline round them on a cover and round a sound effect. Without a colour, the letters are the ink's.
LETTERING = {
    "title": {"font": "bangers", "size": 72, "caps": True, **_WHITE},
    "tagline": {"font": "comic-neue-bold", "size": 13, **_WHITE},  # and the author
    "caption": {"font": "comic-neue", "size": 8, "fill": "#fff7d6"},
    "balloon": {"font": "comic-neue", "size": 8, "fill": "#ffffff"},
    "effect": {"font": "bangers", "size": 32, "caps": True, "fill": "#111111", "colour": "#ffd21f"},
    "back": {"font": "comic-neue", "size": 11, "fill": "#ffffff"},
}


@dataclass(frozen=True)
class Lettering:
    font: Path
    size: float  # points
    fill: str
    colour: str
    caps: bool


@dataclass(frozen=True)
class Style:
    size: tuple[float, float]
    margin: float
    gutter: float
    border: float
    paper: str
    ink: str
    page_numbers: bool
    dpi: int
    min_size: float  # points: words are never made smaller than this to fit
    lettering: dict[str, Lettering]
    words: str  # starts every prompt
    negative: str
    model: str | None  # None leaves the choice to limn's own settings
    ref_model: str | None  # used in its place when there are reference pictures
    provider: str | None
    candidates: int
    settings: dict  # passed to limn as they are
    trim: bool = True  # cut off white paper a model has drawn round a picture
    print_look: str = "none"  # one of LOOKS, over every picture


def builtin_font(name: str) -> Path:
    return Path(str(resources.files("panelwright") / "fonts" / FONTS[name]))


def parse_size(value) -> tuple[float, float]:
    """A name from SIZES, '120x180' or [120, 180], in millimetres."""
    if isinstance(value, str):
        if value in SIZES:
            return SIZES[value]
        match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*x\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*", value)
        value = [float(g) for g in match.groups()] if match else None
    if (
        isinstance(value, list)
        and len(value) == 2
        and all(isinstance(v, (int, float)) and 50 <= v <= 1000 for v in value)
    ):
        return float(value[0]), float(value[1])
    raise ComicError(
        f"page size must be one of {', '.join(SIZES)}, or a width and height in millimetres "
        "such as 120x180, each from 50 to 1000"
    )


def load_style(path: Path) -> Style:
    problems = Problems(path)
    known = {
        "size", "margin", "gutter", "border", "paper", "ink", "page_numbers", "dpi", "min_size",
        "lettering", "art", "words", "negative", "model", "ref_model", "provider", "candidates", "settings",
        "trim", "print_look",
    }  # fmt: skip
    data = problems.mapping(read_yaml(path) or {}, known, "")

    size = SIZES["a5"]
    try:
        size = parse_size(data.get("size", "a5"))
    except ComicError as e:
        problems.add("size", str(e))

    def number(key: str, default: float, zero_ok: bool = False) -> float:
        return problems.number(data.get(key, default), key, default, zero_ok)

    def colour(source: dict, key: str, default: str, where: str) -> str:
        value = source.get(key, default)
        if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            problems.add(where, f'expected a colour such as "#fff7d6", in quotes, found {value!r}')
            return default
        return value

    def yes_no(source: dict, key: str, default: bool, where: str) -> bool:
        value = source.get(key, default)
        if not isinstance(value, bool):
            problems.add(where, f"expected true or false, found {value!r}")
            return default
        return value

    ink = colour(data, "ink", "#111111", "ink")
    given = data.get("lettering") or {}
    given = problems.mapping(given, set(given), "lettering")  # any name may be added here
    lettering = {}
    for name in [*LETTERING, *(n for n in given if n not in LETTERING)]:
        where = f"lettering, {name}"
        raw = problems.mapping(
            given.get(name) or {}, {"font", "size", "fill", "colour", "caps"}, where
        )
        raw = {**LETTERING.get(name, LETTERING["caption"]), **raw}
        lettering[name] = Lettering(
            font=_font(raw["font"], path.parent, where, problems),
            size=problems.number(raw["size"], f"{where}, size", 8),
            fill=colour(raw, "fill", "#ffffff", f"{where}, fill"),
            colour=colour(raw, "colour", ink, f"{where}, colour"),
            caps=yes_no(raw, "caps", False, f"{where}, caps"),
        )
    art = data.get("art")
    if art is not None and art not in ARTS:
        problems.add("art", f"no art style {art!r} (known: {', '.join(ARTS)})")
        art = None
    ready = ARTS.get(art)
    print_look = data.get("print_look", "none")
    if print_look not in LOOKS:
        problems.add("print_look", f"no print look {print_look!r} (known: {', '.join(LOOKS)})")

    def own_or(key: str) -> str:
        """The comic's own words. Without any, those of the art style it starts from."""
        own = str(data.get(key) or "").strip()
        return own or (getattr(ready, key) if ready else "")

    style = Style(
        size=size,
        margin=number("margin", 8, zero_ok=True),
        gutter=number("gutter", 3, zero_ok=True),
        border=number("border", 0.5, zero_ok=True),
        paper=colour(data, "paper", "#ffffff", "paper"),
        ink=ink,
        page_numbers=yes_no(data, "page_numbers", True, "page_numbers"),
        dpi=round(number("dpi", 300)),
        min_size=number("min_size", 6),
        lettering=lettering,
        words=own_or("words"),
        negative=own_or("negative"),
        model=data.get("model"),
        ref_model=data.get("ref_model"),
        provider=data.get("provider"),
        candidates=round(number("candidates", 4)),
        settings=problems.mapping(data.get("settings") or {}, LIMN_SETTINGS, "settings"),
        trim=yes_no(data, "trim", True, "trim"),
        print_look=print_look,
    )
    if not 1 <= style.candidates <= 20:
        problems.add("candidates", "must be from 1 to 20")
    if 2 * style.margin > min(size) - 20:
        problems.add("margin", "leaves less than 20 mm of the page for panels")
    if not 36 <= style.dpi <= 1200:
        problems.add("dpi", "must be from 36 to 1200")
    problems.stop_if_any()
    return style


def _font(value, root: Path, where: str, problems: Problems) -> Path:
    if isinstance(value, str) and value in FONTS:
        return builtin_font(value)
    path = root / str(value)
    if not path.is_file():
        problems.add(
            where, f"no font {value!r} (known: {', '.join(FONTS)}, or a .ttf in the project)"
        )
        return builtin_font("comic-neue")
    return path


@dataclass(frozen=True)
class Project:
    root: Path

    @classmethod
    def find(cls, start: Path | None) -> Project:
        """The project at `start`. Without one, look in this folder, ./comics, then upwards."""
        if start is not None:
            if not (start / "style.yml").is_file():
                raise ComicError(f"{start} is not a comic project: it has no style.yml")
            return cls(start)
        here = Path.cwd()
        for folder in (here, here / "comics", *here.parents):
            if (folder / "style.yml").is_file():
                return cls(folder)
        raise ComicError(
            "no comic project here. Run this inside one, give --project, or start one with `new`"
        )

    def style(self) -> Style:
        return load_style(self.root / "style.yml")

    def issue(self, name: str | None) -> Path:
        """The folder of an issue. The name may be left out when there is only one."""
        folder = self.root / "issues"
        names = sorted(p.parent.name for p in folder.glob("*/script.yml"))
        if name is None and len(names) == 1:
            name = names[0]
        if name in names:
            return folder / name
        have = f"This project has: {', '.join(names)}" if names else f"{folder} has no scripts"
        raise ComicError(
            f"say which issue. {have}" if name is None else f"no issue '{name}'. {have}"
        )


def create_project(root: Path, size: str, issue: str, art: str = "modern") -> Path:
    """Start a project and its first issue. Returns the new script's path."""
    parse_size(size)
    if art not in ARTS:
        raise ComicError(f"no art style '{art}' (known: {', '.join(ARTS)})")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", issue):
        raise ComicError(
            "an issue's name may have only letters, digits, dots, dashes and underscores"
        )
    script = root / "issues" / issue / "script.yml"
    ignore = root / ".gitignore"
    for path in (root / "style.yml", script):
        if path.exists():
            raise ComicError(f"{path} already exists, so nothing was changed")
    templates = resources.files("panelwright") / "templates"
    style = (templates / "style.yml").read_text(encoding="utf-8")
    style = style.replace("SIZE", size, 1).replace("ART", art, 1)
    script.parent.mkdir(parents=True, exist_ok=True)
    (root / "characters").mkdir(exist_ok=True)
    (root / "style.yml").write_text(style, encoding="utf-8")
    script.write_text((templates / "script.yml").read_text(encoding="utf-8"), encoding="utf-8")
    if not ignore.exists():
        ignore.write_text("candidates/\nearlier/\n", encoding="utf-8")
    return script
