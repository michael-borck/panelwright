"""Cutting off the white paper, and the drawn frame, that models put round a comic picture."""

from __future__ import annotations

from PIL import Image, ImageChops

WHITE = 222  # the darkest channel of a pixel that still passes for paper
PALE = 175  # and of one that is nearly paper, as in a sky that fades
BLANK = 0.96  # how much of a row is paper, for the row to be margin
BUSY = 0.45  # a margin ends at a picture: soon after it, at most this much of a row is pale
LEAST = 0.004  # of the picture's side: less than this is not worth cutting
FRAME = 0.009  # cut as well, for the line that models draw round the picture
KEEP = 0.2  # of the picture's area: if less than this were left, it is not a margin


def trimmed(image: Image.Image) -> Image.Image:
    """The picture without its margin, or just as it was when it has none.

    Only a margin with a hard edge counts, so a pale sky or a plain background is left alone."""
    small = image.copy()
    small.thumbnail((800, 800), Image.Resampling.BOX)
    red, green, blue = small.convert("RGB").split()
    darkest = ImageChops.darker(ImageChops.darker(red, green), blue)
    paper = darkest.point(lambda v: 255 if v >= WHITE else 0)
    pale = darkest.point(lambda v: 255 if v >= PALE else 0)
    # The sides first, then the top and bottom of what is between them, then the sides again,
    # as a wide margin above hides nothing but a short one beside it does.
    box = (0, 0, *paper.size)
    for across in (True, False, True, False):
        box = _cut(paper, pale, box, across)
    if box == (0, 0, *paper.size):
        return image
    left, top, right, bottom = box
    w, h = paper.size
    if (right - left) * (bottom - top) < KEEP * w * h:
        return image
    line = FRAME * max(w, h)
    left, top = left and left + line, top and top + line
    right, bottom = right if right == w else right - line, bottom if bottom == h else bottom - line
    x, y = image.width / w, image.height / h
    return image.crop((round(left * x), round(top * y), round(right * x), round(bottom * y)))


def _cut(paper: Image.Image, pale: Image.Image, box: tuple[int, int, int, int], across: bool):
    """The box with blank rows taken off two of its sides."""
    left, top, right, bottom = box
    size = (right - left, 1) if across else (1, bottom - top)

    def rows(mask: Image.Image) -> list[float]:
        return [v / 255 for v in mask.crop(box).resize(size, Image.Resampling.BOX).tobytes()]

    blank, light = rows(paper), rows(pale)
    first, last = _margin(blank, light), _margin(blank[::-1], light[::-1])
    if first + last >= len(blank):
        return box
    if across:
        return left + first, top, right - last, bottom
    return left, top + first, right, bottom - last


def _margin(blank: list[float], light: list[float]) -> int:
    end = next((i for i, share in enumerate(blank) if share < BLANK), len(blank))
    after = light[end : end + max(4, len(blank) // 25)]
    if end < max(2, LEAST * len(blank)) or not after or min(after) > BUSY:
        return 0
    return end
