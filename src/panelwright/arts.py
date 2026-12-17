"""Ready-made art styles. A comic starts from one, and may replace its words with its own."""

from __future__ import annotations

from dataclasses import dataclass

# Lettering is Panelwright's job. The rest are things models add to anything that looks printed.
NEVER = "text, letters, numbers, words, speech balloon, logo, watermark, signature, frame, border"


@dataclass(frozen=True)
class Art:
    about: str  # for the person choosing
    words: str  # starts every prompt
    negative: str


# Described by what is on the paper. "Vintage", "box art" and "pulp" bring in other things as well:
# worn cards, logos and pin-ups. "Newsprint" in the words gave stained, torn paper, and "white paper" a small drawing on
# a blank sheet.
ARTS = {
    "newsprint": Art(
        "an old newsstand comic: bold ink, a few flat colours",
        "1980s American adventure comic book art, realistic proportions, bold black "
        "brush and pen inks, heavy solid black shadows, flat unshaded colours from a small bright "
        "palette, simple uncluttered detail, no text",
        f"{NEVER}, photo, 3d render, painting, smooth gradients, glossy, anime, "
        "caricature, stained paper, torn paper",
    ),
    "modern": Art(
        "a present-day comic: clean line, full detail, smooth colour",
        "modern comic book art, clean confident ink line work, detailed drawing, rich digital "
        "colouring with soft shading, no text",
        f"{NEVER}, photo, 3d render, anime, blurry",
    ),
    "painted": Art(
        "an airbrushed painting, as on an early video game box",
        "airbrushed gouache painting from 1981, rich saturated colours, visible brush texture, "
        "dramatic light, no ink outlines, no text",
        f"{NEVER}, photo, 3d render, cartoon, ink outlines, anime",
    ),
    "pixel": Art(
        "pixel art, as in an 8-bit video game",
        "8-bit video game pixel art, large square pixels, simple blocky shapes, a palette of "
        "sixteen flat colours, hard edges, no smoothing, no text",
        f"{NEVER}, photo, 3d render, painting, smooth gradients, blurry, fine detail, game menu, "
        "score, health bar",
    ),
    "photo": Art(
        "a photograph, as in a photo story",
        "realistic photograph, 35mm film still, natural light and skin, real materials, shallow "
        "depth of field, no text",
        f"{NEVER}, drawing, painting, illustration, cartoon, ink outlines, 3d render, plastic skin",
    ),
}
