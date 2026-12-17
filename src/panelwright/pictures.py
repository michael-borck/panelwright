"""Asking limn for pictures, keeping what it returns, and recording which one a person chose.

This is the only module that knows about limn. How a model takes a reference is limn's business.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import random
import re
import shutil
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import limn
from limn.config import ConfigurationError, load_config, resolve_settings
from limn.core import free_memory, generate
from limn.providers import PROVIDERS, ProviderError
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .characters import BASE, VIEWS, Look, load_look
from .checks import ComicError
from .layout import Rect
from .model import Panel, Script
from .project import LIMN_SETTINGS, Project, Style, builtin_font

MOST_REFS = 3
PIXELS = 1024 * 1024  # what the models limn offers are trained near
WIDEST = 2.5  # models lose the plot on longer shapes, so past this the picture is cropped
STEP = 32
OWN_REF, OWN_PANEL = 1536, 4096  # the most pixels kept of a person's own picture
TIMEOUT = 600  # seconds. The first picture after a server starts can take minutes

_loaded: tuple[str, str] | None = None  # the service and model last asked, by this program
_numbering = threading.Lock()  # the app makes a picture while a person uploads another

ROOM = {
    "top": "Seen from far enough back that every figure and object is in the lower two thirds of "
    "the image, with only open background above them",
    "bottom": "Every figure and object is in the upper two thirds of the image, with only open "
    "ground below them",
}


@dataclass
class Order:
    """What to ask for. `refs` are paths inside the project."""

    prompt: str
    size: tuple[int, int]
    refs: list[Path] = field(default_factory=list)
    model: str | None = None
    seed: int | None = None
    notes: list[str] = field(default_factory=list)  # for the person, before the wait


def picture_size(shape: float) -> tuple[int, int]:
    """Pixels, across and down, for a panel `shape` times as wide as it is tall."""
    shape = max(1 / WIDEST, min(shape, WIDEST))
    h = math.sqrt(PIXELS / shape)
    return round(h * shape / STEP) * STEP, round(h / STEP) * STEP


def _sentences(*parts: str) -> str:
    """Join parts into sentences, starting each with a capital."""
    clean = (p.strip().rstrip(".,") for p in parts)
    return " ".join(p[0].upper() + p[1:] + "." for p in clean if p)


# What to ask for


def order_view(look: Look, view: str, style: Style) -> Order:
    if view != BASE and view not in look.views:
        raise ComicError(f"unknown view '{view}' (known: {BASE}, {', '.join(look.views)})")
    person = look.kind == "character"
    plain = (
        f"One {'character' if person else 'object'} alone on a plain pale background, nothing else "
        "in the picture"
    )
    size = picture_size(2 / 3 if person and view != "face" else 1)
    if view == BASE:
        shown = VIEWS["front"] if person else "The whole object, seen a little from above"
        if look.source:
            first = look.source
            if not first.is_file():
                raise ComicError(
                    f"{look.label} is made from the first picture of '{first.parent.name}', which "
                    "has none yet. Choose that one first"
                )
            same = (
                "The same person as in the reference picture: same face and build. Now"
                if person
                else "The same object as in the reference picture: same materials, colours and "
                "wear, but in another state. Now it is"
            )
            prompt = _sentences(style.words, f"{same} {look.description}", plain)
            return Order(prompt, size, [first], look.model, look.seed)
        prompt = _sentences(style.words, look.description, shown, plain)
        return Order(prompt, size, model=look.model, seed=look.seed)
    base = look.picture(BASE)
    if not base.is_file():
        raise ComicError(f"{look.label} has no base picture yet, and the views are made from it")
    if view == "face":
        # Describing boots and pockets makes a model step back to show them. The reference has them.
        same = "The same character as in the reference picture: same face, hair and collar"
        prompt = _sentences(style.words, VIEWS[view], same, plain)
        return Order(prompt, size, [base], look.model, look.seed)
    same = (
        "The same character as in the reference picture: same face, hair, build and clothes"
        if person
        else "The same object as in the reference picture: same shape, colours, parts and wear"
    )
    prompt = _sentences(style.words, same, look.description, look.views[view], plain)
    return Order(prompt, size, [base], look.model, look.seed)


def order_change(
    change: str, source: Path, refs: list[Path], model: str | None, seed: int | None
) -> Order:
    """Alter one thing in a picture. The scene is left out, or the model draws it afresh.

    `refs` are for the change to copy from. Its words call them picture 2 and picture 3."""
    if not change.strip():
        raise ComicError("say what to change")
    if len(refs) >= MOST_REFS:
        raise ComicError(f"{MOST_REFS - 1} pictures to copy from is the most")
    for ref in refs:
        if not ref.is_file():
            raise ComicError(f"there is no picture {ref}")
    which = "picture 1" if refs else "the reference picture"
    keep = f"Keep everything else in {which} exactly as it is"
    with Image.open(source) as image:
        size = image.size
    return Order(_sentences(change, keep), size, [source, *refs], model, seed)


def order_panel(
    panel: Panel, rect: Rect, script: Script, style: Style, project: Project, issue: Path
) -> Order:
    if panel.picture:
        raise ComicError(f"{panel.id} uses the picture {panel.picture}, so none is made for it")
    if not panel.scene:
        raise ComicError(f"{panel.id} has no scene to draw")
    order = Order("", picture_size(rect.w / rect.h))
    cast, matches = [], []
    wanted = [(c, "character") for c in panel.characters] + [(t, "thing") for t in panel.things]
    for c, kind in wanted:
        look = load_look(project.root, c.name, c.look, kind)
        found = look.best(c.view)
        if found is None:
            order.notes.append(
                f"{look.label} has no reference pictures, so only words describe "
                f"{'them' if kind == 'character' else 'it'}"
            )
        elif len(order.refs) == MOST_REFS:
            order.notes.append(f"{look.label}: no room for a reference, {MOST_REFS} is the most")
            found = None
        elif found[0] == BASE and kind == "character":
            order.notes.append(
                f"{look.label} has only a base picture. Its background may show up in the panel, "
                "so make a view first"
            )
        elif c.view and found[0] != c.view:
            order.notes.append(f"{look.label} has no '{c.view}' view yet, so '{found[0]}' is used")
        if found:
            order.refs.append(found[1])
            number = len(order.refs)
            what = "character" if kind == "character" else "object"
            # By name, or the scene's stove and the reference's become two stoves.
            name = c.name.replace("-", " ")
            cast.append(
                f"{name} is the {what} in reference picture {number}, unchanged: {look.description}"
            )
        else:
            cast.append(look.description)
    for ref in panel.refs:
        path = _panel_or_file(ref, panel, script, project, issue)
        if len(order.refs) == MOST_REFS:
            order.notes.append(f"reference '{ref}' left out, {MOST_REFS} is the most")
            continue
        order.refs.append(path)
        matches.append(
            f"Match the place, the light and the view of reference picture {len(order.refs)}"
        )
    # Comic styles make a model draw a panel's frame and the paper round it. That is our job.
    whole = "The scene fills the whole image, right up to every edge"
    # Room for the title. Saying what it is for would make a model write there, and asking for a
    # plain area makes it leave one blank.
    covers = script.cover and panel in script.cover.panels()
    room = ROOM.get(script.cover.matter.at, "") if covers else ""
    order.prompt = _sentences(style.words, panel.scene, *cast, *matches, room, whole)
    return order


def _panel_or_file(ref: str, panel: Panel, script: Script, project: Project, issue: Path) -> Path:
    for other in (p for page in script.book for p in page.panels()):
        if ref in (other.id, other.position):
            if other is panel:
                raise ComicError(f"{panel.id} cannot be its own reference")
            path = (
                project.root / other.picture
                if other.picture
                else issue / "panels" / f"{other.id}.png"
            )
            if not path.is_file():
                raise ComicError(f"{panel.id} refers to panel '{ref}', which has no picture yet")
            return path
    path = project.root / ref
    if not path.is_file():
        raise ComicError(f"{panel.id}: reference '{ref}' is neither a panel nor a picture")
    return path


# Asking


def recipe(order: Order, style: Style, project: Project) -> dict:
    """Everything that decides the picture, with limn's own defaults filled in, and no secrets."""
    settings = _limn_settings(style.provider)
    values = {key: settings.get(key) for key in LIMN_SETTINGS - {"timeout"}}
    values.update({k: v for k, v in style.settings.items() if k != "timeout"})
    return {
        "prompt": order.prompt,
        "negative": style.negative or settings.get("negative"),
        "provider": settings["provider"],
        "model": order.model
        or (style.ref_model if order.refs else None)
        or style.model
        or settings.get("model"),
        "size": list(order.size),
        "seed": order.seed,
        "settings": {k: values[k] for k in sorted(values) if values[k] is not None},
        "refs": [
            {"path": _inside(path, project.root), "sha256": _hash(path.read_bytes())}
            for path in order.refs
        ],
    }


def _inside(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        raise ComicError(
            f"{path} is outside the comic's folder, so it could not be found again"
        ) from None


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _limn_settings(provider: str | None) -> dict:
    try:
        config = load_config()
    except ConfigurationError as e:
        raise ComicError(str(e)) from None
    provider = provider or config.get("provider")
    if not provider:
        raise ComicError(
            "no service to make pictures is set up yet. Add one under Settings in the app, or run "
            "`limn --init-config` and fill in ~/.limn.yaml"
        )
    return resolve_settings(config, provider)


def takes_refs(settings: dict) -> bool:
    """Whether the service limn will use can follow reference pictures. Most cannot, yet."""
    # A name of the person's own can stand for a service, with `type` saying which.
    service = PROVIDERS.get(str(settings.get("type") or settings["provider"]).lower())
    return service is None or service.supports_refs  # an unknown one gets limn's own message


def edits(model: str | None) -> bool:
    """Whether a model is of a kind that does as it is told with a picture it is given. Others can
    copy a likeness, but "make the lamp smaller" means nothing to them. Judged by its name."""
    return bool(re.search(r"klein|kontext|flux[-_.]?2|edit|omnigen", str(model or "").lower()))


def _to_stderr(said: str) -> None:
    print(said, file=sys.stderr)


def make(
    wanted: dict,
    count: int,
    root: Path,
    folder: Path,
    timeout: float | None = None,
    say: Callable[[str], None] = _to_stderr,
) -> Iterator[int]:
    """Ask for pictures one at a time, saving each as a numbered candidate as it arrives."""
    refs = []
    for ref in wanted["refs"]:
        path = root / ref["path"]
        data = path.read_bytes() if path.is_file() else b""
        if _hash(data) != ref["sha256"]:
            raise ComicError(
                f"{ref['path']} {'has changed' if data else 'is missing'}, so the same picture "
                "cannot be made. Get the old file back from git, or make new pictures instead"
            )
        refs.append(data)
    settings = _limn_settings(wanted["provider"])
    # The recipe decides these even when it has no value, or this machine's defaults would leak in.
    settings.update({key: wanted["settings"].get(key) for key in LIMN_SETTINGS})
    settings.update(
        model=wanted["model"],
        negative=wanted["negative"],
        size=wanted["size"],
        count=1,
        timeout=timeout or TIMEOUT,
    )
    first = wanted["seed"] if wanted["seed"] is not None else random.randrange(2**31 - count)
    folder.mkdir(parents=True, exist_ok=True)
    _make_room(settings)
    for seed in range(first, first + count):
        try:
            images = _ask(wanted["prompt"], {**settings, "seed": seed}, refs or None, say)
        except (ProviderError, ValueError) as e:
            raise ComicError(f"limn could not make the picture: {e}") from None
        if not images:
            raise ComicError("limn returned no picture")
        made = images[0]
        data = _as_png(made.data)
        record = {
            **wanted,
            "seed": seed if made.seed is None else made.seed,
            "limn": limn.__version__,
            "picture_sha256": _hash(data),
        }
        yield _keep(folder, data, record)


def _make_room(settings: dict) -> None:
    """Have the server unload the last model before it loads another, as two may not fit.

    Never before the first, as what is loaded then is somebody else's."""
    global _loaded
    wanted = (str(settings["provider"]), str(settings["model"]))
    if _loaded and _loaded != wanted and _loaded[0] == wanted[0]:
        _free(settings)
    _loaded = wanted


def _free(settings: dict) -> None:
    with suppress(ProviderError, ValueError):  # only SwarmUI can, and the picture may work anyway
        free_memory({k: v for k, v in settings.items() if k != "refs"})


def _ask(prompt: str, settings: dict, refs: list[bytes] | None, say: Callable[[str], None]) -> list:
    """Ask limn, and once more if the server was short of memory, which changing models can cause."""
    try:
        return generate(prompt, settings, refs=refs)
    except ProviderError as e:
        if "out of memory" not in str(e).lower():
            raise
        # Said aloud, because whoever runs the server will want to know.
        now = datetime.now().astimezone().strftime("%H:%M:%S %z")
        say(f"Note: the server ran out of memory at {now}. Asking again: {e}")
    _free(settings)
    return generate(prompt, settings, refs=refs)


def _as_png(data: bytes) -> bytes:
    if data.startswith(b"\x89PNG"):
        return data
    out = io.BytesIO()
    with Image.open(io.BytesIO(data)) as image:
        image.save(out, "PNG")
    return out.getvalue()


# Keeping and choosing


def same_picture(a: Path, b: Path) -> bool:
    """Whether the pixels match. The files may still differ, as servers write the time in them."""
    with Image.open(a) as one, Image.open(b) as two:
        return one.size == two.size and one.convert("RGB").tobytes() == two.convert("RGB").tobytes()


def numbers(folder: Path) -> list[int]:
    return sorted(int(p.stem) for p in folder.glob("*.png") if p.stem.isdigit())


def fresh_seed(seed: int | None, folder: Path) -> int | None:
    """A fixed seed moved on past the pictures already made, or "make more" would repeat them."""
    return None if seed is None else seed + max(numbers(folder), default=0)


def _keep(folder: Path, data: bytes, record: dict | None) -> int:
    with _numbering:
        number = max(numbers(folder), default=0) + 1
        (folder / f"{number}.png").write_bytes(data)
    if record is not None:
        text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
        (folder / f"{number}.json").write_text(text, encoding="utf-8")
    return number


def add_own(folder: Path, source: Path | io.BytesIO, most: int) -> int:
    """Keep a person's own picture as a candidate, `most` pixels on its longer side.

    It is drawn afresh, so anything hidden in the file, such as where a photo was taken, is lost."""
    try:
        with Image.open(source) as image:
            whole = ImageOps.exif_transpose(image).convert("RGBA")
    except FileNotFoundError:
        raise ComicError(f"there is no picture {source}") from None
    except (OSError, ValueError, Image.DecompressionBombError):
        what = source if isinstance(source, Path) else "that"
        raise ComicError(f"{what} is not a picture this can read. Try a PNG or a JPEG") from None
    whole.thumbnail((most, most))
    flat = Image.new("RGB", whole.size, "#ffffff")
    flat.paste(whole, mask=whole.getchannel("A"))
    out = io.BytesIO()
    flat.save(out, "PNG")
    folder.mkdir(parents=True, exist_ok=True)
    return _keep(folder, out.getvalue(), None)


def choose(folder: Path, number: int, target: Path) -> None:
    """Copy a candidate into place. A picture already there is kept among the candidates."""
    source = folder / f"{number}.png"
    if not source.is_file():
        have = ", ".join(map(str, numbers(folder))) or "none"
        raise ComicError(f"there is no candidate {number} (there are: {have})")
    record = target.with_suffix(".json")
    if target.is_file():
        old = target.read_bytes()
        if all((folder / f"{n}.png").read_bytes() != old for n in numbers(folder)):
            _keep(folder, old, read_record(record) if record.is_file() else None)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    record.unlink(missing_ok=True)  # it would describe the old picture
    if source.with_suffix(".json").is_file():
        shutil.copyfile(source.with_suffix(".json"), record)


def chosen(folder: Path, target: Path) -> int | None:
    """Which candidate the chosen picture is a copy of."""
    if not target.is_file():
        return None
    size = target.stat().st_size
    same = [n for n in numbers(folder) if (folder / f"{n}.png").stat().st_size == size]
    data = target.read_bytes() if same else b""
    return next((n for n in same if (folder / f"{n}.png").read_bytes() == data), None)


def as_candidate(folder: Path, target: Path) -> Path:
    """The candidate a chosen picture came from, which stays put when another is chosen."""
    number = chosen(folder, target)
    if number is None:
        folder.mkdir(parents=True, exist_ok=True)
        record = target.with_suffix(".json")
        kept = read_record(record) if record.is_file() else None
        number = _keep(folder, target.read_bytes(), kept)
    return folder / f"{number}.png"


def to_change(
    change: str, folder: Path, target: Path, start: int | None, refs: list[Path]
) -> Order:
    """Alter the chosen picture, or the candidate numbered `start`."""
    if start is not None:
        source = folder / f"{start}.png"
        if not source.is_file():
            raise ComicError(f"there is no candidate {start} in {folder}")
    elif target.is_file():
        source = as_candidate(folder, target)
    else:
        raise ComicError(f"there is no {target} to change yet. Pick one, or say --from")
    return order_change(change, source, refs, None, None)


def is_stale(view: Path, base: Path) -> bool:
    """Whether a view was made from a base picture that has since been replaced."""
    record = view.with_suffix(".json")
    if not (view.is_file() and base.is_file() and record.is_file()):
        return False
    used = {ref["path"]: ref["sha256"] for ref in read_record(record)["refs"]}
    made_from = [sha for path, sha in used.items() if Path(path).name == base.name]
    return bool(made_from) and _hash(base.read_bytes()) not in made_from


def rename_panel(project: Path, issue: Path, old: str, new: str) -> None:
    """Move a panel's pictures to its new name, and follow it in the records of those made from it."""
    moves = [(issue / "panels" / f"{old}{end}", f"{new}{end}") for end in (".png", ".json")]
    moves = [(a, a.with_name(b)) for a, b in [*moves, (issue / "candidates" / old, new)]]
    for source, target in moves:
        # A disk may see Boat and boat as one name, and then the target is the source.
        if source.exists() and target.exists() and not source.samefile(target):
            raise ComicError(
                f"there are already pictures called '{new}', from an earlier panel. Choose another"
            )
    for source, target in moves:
        if source.exists():
            source.rename(target)
    place = issue.resolve().relative_to(project.resolve()).as_posix()
    before, after = (
        (f"{place}/panels/{old}.png", f"{place}/candidates/{old}/"),
        (
            f"{place}/panels/{new}.png",
            f"{place}/candidates/{new}/",
        ),
    )
    records = [*issue.glob("panels/[!.]*.json"), *issue.glob("candidates/*/[!.]*.json")]
    repoint(records, dict(zip(before, after, strict=True)))


def repoint(records: list[Path], moves: dict[str, str]) -> None:
    """Follow pictures that have moved in the records of those made from them. A path that ends in
    a slash stands for everything under it."""
    for path in records:
        try:
            record = read_record(path)
        except ComicError:
            continue
        moved = False
        for ref in record["refs"]:
            for old, new in moves.items():
                if ref["path"] == old or (old.endswith("/") and ref["path"].startswith(old)):
                    ref["path"], moved = new + ref["path"][len(old) :], True
                    break
        if moved:
            text = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
            path.write_text(text, encoding="utf-8")


def read_record(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        for key in ("prompt", "negative", "provider", "model", "size", "seed", "settings", "refs"):
            record[key]
        return record
    except FileNotFoundError:
        raise ComicError(
            f"{path} does not exist, so how the picture was made is not known"
        ) from None
    except (ValueError, KeyError, TypeError) as e:
        raise ComicError(f"{path} is not a record Panelwright wrote ({e!r})") from None


def contact_sheet(folder: Path, shown: list[int]) -> Path:
    """The candidates side by side, numbered, to choose from."""
    cell, label, gap = 640, 44, 16
    columns = min(len(shown), 2 if len(shown) == 4 else 3)
    tiles = []
    for n in shown:
        with Image.open(folder / f"{n}.png") as image:
            tile = image.convert("RGB")
        tile.thumbnail((cell, cell))
        tiles.append(tile)
    w, h = max(t.width for t in tiles), max(t.height for t in tiles) + label
    rows = math.ceil(len(tiles) / columns)
    sheet = Image.new("RGB", (columns * (w + gap) + gap, rows * (h + gap) + gap), "#333333")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(builtin_font("comic-neue-bold")), 30)
    for i, (n, tile) in enumerate(zip(shown, tiles, strict=True)):
        x, y = gap + i % columns * (w + gap), gap + i // columns * (h + gap)
        draw.text((x, y), str(n), font=font, fill="#ffffff")
        sheet.paste(tile, (x, y + label))
    path = folder / "sheet.png"
    sheet.save(path)
    return path
