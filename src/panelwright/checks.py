"""Reading YAML, and collecting everything wrong with it in one go."""

import math
from pathlib import Path

import yaml


class ComicError(Exception):
    """Something the person can fix. The message is shown as it is."""


class Problems:
    """Collects mistakes, so that a script is checked whole and not one error at a time."""

    def __init__(self, source: Path):
        self.source = source
        self.found: list[str] = []

    def add(self, where: str, what: str) -> None:
        self.found.append(f"{where}: {what}" if where else what)

    def stop_if_any(self) -> None:
        if self.found:
            raise ComicError(f"{self.source}\n" + "\n".join(f"  {p}" for p in self.found))

    def mapping(self, value, allowed: set[str], where: str) -> dict:
        """The value as a dict, with keys that are not known reported."""
        if not isinstance(value, dict):
            self.add(where, f"expected names and values, found {value!r}")
            return {}
        for key in value:
            if key not in allowed:
                self.add(where, f"unknown key '{key}' (known: {', '.join(sorted(allowed))})")
        return value

    def items(self, value, where: str) -> list:
        if value is None:
            return []
        if not isinstance(value, list):
            self.add(where, "expected a list")
            return []
        return value

    def number(self, value, where: str, default: float, zero_ok: bool = False) -> float:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        if not ok or not math.isfinite(value) or value < 0 or (value == 0 and not zero_ok):
            kind = "zero or more" if zero_ok else "more than zero"
            self.add(where, f"expected a number, {kind}, found {value!r}")
            return default
        return float(value)

    def point(self, value, where: str) -> tuple[float, float] | None:
        """[across, down], each from 0 to 1."""
        if (
            isinstance(value, list)
            and len(value) == 2
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value)
            and all(0 <= v <= 1 for v in value)
        ):
            return float(value[0]), float(value[1])
        self.add(where, f"expected [across, down], each from 0 to 1, found {value!r}")
        return None


def read_yaml(path: Path):
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ComicError(f"{path} does not exist") from None
    except (yaml.YAMLError, UnicodeDecodeError) as e:
        raise ComicError(f"{path} could not be read as YAML\n  {e}") from None
