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
    if page.matter:
        margin = 0  # its picture goes to the edges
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


LEAST = 12.0  # mm, the smallest a panel is dragged to


@dataclass
class Edge:
    """The gutter between two panels side by side, or between two rows."""

    path: tuple[int, ...]  # row, panel, row... The last number is the one before the gutter
    across: bool  # whether it moves left and right
    at: float  # the middle of the gutter, the way it moves
    start: float  # its two ends, the other way
    end: float
    first: float  # where the panel or row before it begins, and the one after it ends
    last: float
    total: float  # of the two shares
    gutter: float

    @property
    def low(self) -> float:
        return min(self.at, self.first + LEAST + self.gutter / 2)

    @property
    def high(self) -> float:
        return max(self.at, self.last - LEAST - self.gutter / 2)

    def shares(self, at: float) -> tuple[float, float]:
        """What each side's share becomes with the gutter there. The rest of the page stays."""
        before, after = at - self.gutter / 2 - self.first, self.last - at - self.gutter / 2
        one = round(self.total * before / (before + after), 3)
        return one, round(self.total - one, 3)


def edges(page: Page, size: tuple[float, float], margin: float, gutter: float) -> list[Edge]:
    found: list[Edge] = []

    def rows(group: list[Row], area: Rect, path: tuple[int, ...]) -> None:
        heights = _share([r.height for r in group], area.h, gutter)
        y = area.y
        for r, (row, h) in enumerate(zip(group, heights, strict=True)):
            if r + 1 < len(group):
                last = y + h + gutter + heights[r + 1]
                total = row.height + group[r + 1].height
                at = y + h + gutter / 2
                found.append(
                    Edge((*path, r), False, at, area.x, area.right, y, last, total, gutter)
                )
            widths, x = _share([p.width for p in row.panels], area.w, gutter), area.x
            for i, (panel, w) in enumerate(zip(row.panels, widths, strict=True)):
                here = (*path, r, i)
                if i + 1 < len(widths):
                    last = x + w + gutter + widths[i + 1]
                    total = panel.width + row.panels[i + 1].width
                    at = x + w + gutter / 2
                    found.append(Edge(here, True, at, y, y + h, x, last, total, gutter))
                if panel.rows:
                    rows(panel.rows, Rect(x, y, w, h), here)
                x += w + gutter
            y += h + gutter

    rows(page.rows, Rect(0, 0, *size).inset(margin), ())
    return found
