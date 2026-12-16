"""Where each panel sits on a page. All measurements are millimetres from the top left."""

from __future__ import annotations

from dataclasses import dataclass

from .checks import ComicError
from .model import Page, Panel, Row


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h

    def inset(self, by: float) -> Rect:
        return Rect(self.x + by, self.y + by, self.w - 2 * by, self.h - 2 * by)

    def at(self, across: float, down: float) -> tuple[float, float]:
        return self.x + across * self.w, self.y + down * self.h

    def overlaps(self, other: Rect, slack: float = 0.01) -> bool:
        return (
            self.x < other.right - slack
            and other.x < self.right - slack
            and self.y < other.bottom - slack
            and other.y < self.bottom - slack
        )


@dataclass
class Placed:
    panel: Panel
    rect: Rect


def lay_out(page: Page, size: tuple[float, float], margin: float, gutter: float) -> list[Placed]:
    """Every panel with its place, in reading order. Panels that hold rows come after their own
    panels, so words that belong to the whole group are set last."""
    placed: list[Placed] = []
    _rows(page.rows, Rect(0, 0, *size).inset(margin), gutter, placed)
    for p in placed:
        if p.rect.w < 5 or p.rect.h < 5:
            raise ComicError(
                f"page {page.number}: {p.panel.id or 'a group of panels'} comes out smaller than "
                "5 mm. Give it a bigger share, or use fewer panels"
            )
    return placed


def _rows(rows: list[Row], area: Rect, gutter: float, placed: list[Placed]) -> None:
    y = area.y
    for row, h in zip(rows, _share([r.height for r in rows], area.h, gutter), strict=True):
        x = area.x
        widths = _share([p.width for p in row.panels], area.w, gutter)
        for panel, w in zip(row.panels, widths, strict=True):
            rect = Rect(x, y, w, h)
            if panel.rows:
                _rows(panel.rows, rect, gutter, placed)
            placed.append(Placed(panel, rect))
            x += w + gutter
        y += h + gutter


def _share(shares: list[float], length: float, gutter: float) -> list[float]:
    room = length - gutter * (len(shares) - 1)
    return [room * s / sum(shares) for s in shares]
