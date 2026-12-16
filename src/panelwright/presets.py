"""Named page layouts. Each turns a plain list of panels into rows."""

from __future__ import annotations

from .model import Panel, Row


def _grid(columns: int):
    def build(panels: list[Panel]) -> list[Row]:
        return [Row(panels[i : i + columns]) for i in range(0, len(panels), columns)]

    return build


def _wide(top: bool):
    def build(panels: list[Panel]) -> list[Row]:
        if top:
            return [Row(panels[:1], 2), Row(panels[1:], 1)]
        return [Row(panels[:-1], 1), Row(panels[-1:], 2)]

    return build


def _tall(left: bool):
    def build(panels: list[Panel]) -> list[Row]:
        tall = panels[0] if left else panels[-1]
        rest = panels[1:] if left else panels[:-1]
        stack = Panel(rows=[Row([p]) for p in rest])
        return [Row([tall, stack] if left else [stack, tall])]

    return build


# name: fewest panels, most panels (0 for no limit), how to build it
PRESETS = {
    "splash": (1, 1, _grid(1)),
    "strips": (2, 0, _grid(1)),
    "grid-2x2": (4, 4, _grid(2)),
    "grid-2x3": (6, 6, _grid(2)),
    "grid-3x3": (9, 9, _grid(3)),
    "wide-top": (2, 0, _wide(top=True)),
    "wide-bottom": (2, 0, _wide(top=False)),
    "tall-left": (2, 0, _tall(left=True)),
    "tall-right": (2, 0, _tall(left=False)),
}


def apply_preset(name: str, panels: list[Panel]) -> list[Row]:
    return PRESETS[name][2](panels)


def fits(name: object, count: int) -> bool:
    if not isinstance(name, str) or name not in PRESETS:
        return False
    least, most, _ = PRESETS[name]
    return least <= count and (not most or count <= most)


def arrange(panels: list, layout: str = "") -> dict:
    """A page for these panels, as it is written in a script: a named layout where one suits."""
    count = len(panels)
    usual = {1: "splash", 2: "strips", 3: "wide-top", 4: "grid-2x2", 6: "grid-2x3"}
    name = layout if fits(layout, count) else usual.get(count)
    if name:
        return {"layout": name, "panels": panels}
    # Rows of two, with one wide panel in the middle when there is one over.
    rows, rest = [], list(panels)
    middle = count // 4 if count % 2 else -1
    while rest:
        take = 1 if len(rows) == middle else 2
        rows.append({"panels": rest[:take]})
        rest = rest[take:]
    return {"rows": rows}
