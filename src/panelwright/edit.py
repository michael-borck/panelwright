"""Changing a project's YAML files for the app, keeping the person's comments and layout.

A file is only replaced by one that loads, so the app cannot leave a comic it cannot open."""

from __future__ import annotations

import io
import os
from collections.abc import Callable, Iterator
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from .checks import ComicError


def _yaml() -> YAML:
    yaml = YAML()
    yaml.preserve_quotes = True
    yaml.width = 10_000  # leave long lines as they are
    yaml.indent(mapping=2, sequence=4, offset=2)
    return yaml


def replace_file(path: Path, text: str, check: Callable[[Path], object]) -> None:
    """Put `text` in place of a file once `check` has loaded it without complaint."""
    draft = path.with_name(f".{path.name}.new")
    try:
        draft.write_text(text, encoding="utf-8")
        check(draft)
        os.replace(draft, path)
    except ComicError as e:
        raise ComicError(str(e).replace(str(draft), path.name)) from None
    finally:
        draft.unlink(missing_ok=True)


def _edit(path: Path, change: Callable[[dict], None], check: Callable[[Path], object]) -> None:
    yaml = _yaml()
    try:
        data = yaml.load(path.read_text(encoding="utf-8"))
    except (OSError, YAMLError) as e:
        raise ComicError(f"{path.name} could not be read\n  {e}") from None
    data = {} if data is None else data
    change(data)
    out = io.StringIO()
    yaml.dump(data, out)
    replace_file(path, out.getvalue(), check)


def set_values(
    path: Path, values: dict, check: Callable[[Path], object], under: tuple[str, ...] = ()
) -> None:
    """Set keys in a mapping, or remove those given as None or as no words at all."""

    def change(data: dict) -> None:
        for key in under:
            data = data[key]
        for key, value in values.items():
            if value is None or value == "":
                data.pop(key, None)
            else:
                # Always quoted, so that words such as `yes` and `Quiet: eyes` stay words.
                data[key] = DoubleQuotedScalarString(value) if isinstance(value, str) else value

    _edit(path, change, check)


def set_scene(path: Path, position: str, scene: str, check: Callable[[Path], object]) -> None:
    """Change the scene of the panel at a position such as p01-03."""

    def change(data: dict) -> None:
        for number, page in enumerate(data["pages"], start=1):
            for n, panel in enumerate(_leaves(page), start=1):
                if f"p{number:02d}-{n:02d}" == position:
                    panel["scene"] = DoubleQuotedScalarString(scene)
                    return
        raise ComicError(f"there is no panel {position} any more")

    _edit(path, change, check)


def _leaves(page: dict) -> Iterator[dict]:
    """The panels that hold a picture, in the same order as `model.Page.panels`."""
    rows = [{"panels": page["panels"]}] if "layout" in page else page["rows"]
    for row in rows:
        for panel in row["panels"]:
            if "rows" in panel:
                yield from _leaves(panel)
            else:
                yield panel
