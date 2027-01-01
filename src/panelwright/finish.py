"""The print look: paper grain or printed dots over every picture, so that pictures made one at a
time look like one book. The words, borders and paper are left alone, and stay sharp."""

from __future__ import annotations

import functools
import random

from PIL import Image, ImageChops, ImageFilter, ImageOps

LOOKS = {
    "none": "As they are",
    "grain": "Paper grain",
    "dots": "Printed dots",
}
DOTS = 300  # an inch. The look is always made at this size, so it is the same in every panel
# Each ink's dots sit on a square grid turned its own way, as on a press. A grid whose sides are
# whole dots repeats exactly, so a small tile of it is enough: (across, down) is one of its sides.
GRIDS = ((6, 2), (2, 6), (6, 0))  # cyan, magenta, yellow
HARD = 2.2  # how sharp the edge of a dot is
STRENGTH = 0.55  # of the dots, over the picture as it was
GRAIN = {"grain": 0.3, "dots": 0.12}  # of the paper's grain, in the same way
SIDE = 512  # of the tile of grain
# Inks on old paper: a little less colour, blacks not quite black, and whites a little warm.
INKS = (
    0.88, 0.06, 0.02, 12,
    0.04, 0.88, 0.03, 10,
    0.03, 0.06, 0.82, 11,
)  # fmt: skip


def finished(image: Image.Image, look: str, size: tuple[int, int]) -> Image.Image:
    """A picture with a look, then made the size it is wanted. `image` is at DOTS an inch."""
    image = image.convert("RGB", INKS)
    if look == "dots":
        image = Image.blend(image, _dotted(image), STRENGTH)
    image = Image.blend(image, _grainy(image), GRAIN[look])
    return image if image.size == size else image.resize(size, Image.Resampling.LANCZOS)


def _dotted(image: Image.Image) -> Image.Image:
    """The colours as dots of three inks. The black is taken out first and put back whole, so that
    drawn lines stay lines."""
    inks = ImageOps.invert(image).split()
    black = functools.reduce(ImageChops.darker, inks)
    plates = []
    for ink, grid in zip(inks, GRIDS, strict=True):
        dots = ImageChops.subtract(
            ImageChops.subtract(ink, black), _tiled(_screen(*grid), ink.size), 1 / HARD, 128
        )
        plates.append(ImageOps.invert(ImageChops.add(dots, black)))
    return Image.merge("RGB", plates)


@functools.lru_cache
def _screen(a: int, b: int) -> Image.Image:
    """How much ink it takes for each spot of the grid to be printed."""
    side = a * a + b * b
    spots = []
    for y in range(side):
        for x in range(side):
            # Where this is between four dots, along the grid's own two sides.
            u, v = ((x * a + y * b) / side) % 1 - 0.5, ((y * a - x * b) / side) % 1 - 0.5
            spots.append((u * u + v * v) * 2)
    ranked = {
        v: i for i, v in enumerate(sorted(spots))
    }  # so that half the ink fills half the paper
    return Image.frombytes("L", (side, side), bytes(ranked[v] * 255 // len(spots) for v in spots))


def _grainy(image: Image.Image) -> Image.Image:
    return ImageChops.overlay(image, Image.merge("RGB", [_tiled(_grain(), image.size)] * 3))


@functools.lru_cache
def _grain() -> Image.Image:
    """Fine specks over soft blotches. Always the same, as the same comic makes the same file."""
    chance = random.Random(1)

    def noise(side: int, blur: float) -> Image.Image:
        small = Image.frombytes("L", (side, side), chance.randbytes(side * side))
        # Blurred with its neighbours round it, so that the tile's edges meet.
        wide = _tiled(small, (side * 3, side * 3)).resize((SIDE * 3, SIDE * 3), Image.BICUBIC)
        wide = wide.filter(ImageFilter.GaussianBlur(blur))
        return ImageOps.autocontrast(wide.crop((SIDE, SIDE, SIDE * 2, SIDE * 2)), cutoff=1)

    return Image.blend(noise(SIDE, 0.8), noise(SIDE // 8, 3), 0.2)


def _tiled(tile: Image.Image, size: tuple[int, int]) -> Image.Image:
    """A tile repeated to cover a size."""
    whole = Image.new("L", size)
    for y in range(0, size[1], tile.height):
        for x in range(0, size[0], tile.width):
            whole.paste(tile, (x, y))
    return whole
