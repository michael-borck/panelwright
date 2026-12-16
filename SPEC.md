# Panelwright: specification

A first draft, 2026-12-16. Anything here can change.

## Aim

Make short comics in which a character stays the same from panel to panel and from issue to issue, and make them repeatable: every page can be rebuilt from files kept in git.

## Rules

1. **limn is the only image engine**, called through its Python API. Panelwright passes on a model name, settings and reference images. It knows nothing about SwarmUI, IP-Adapter or how a given model takes a reference.
2. **The image model never draws text**, balloons or panel borders. Panelwright draws those itself.
3. **A person picks every picture.** The tool offers candidates and records the choice.
4. **Everything needed to regenerate a panel is saved** beside it. The same settings may still give a slightly different picture on another server or model version, so the chosen picture is kept too.
5. **The tool and the comics live apart.** This repo holds the tool and a small example. A game's script, characters and art live in that game's repo.

## Files in a comic project

    comics/
      style.yml                  style words, model, page size, fonts, defaults
      characters/<name>/
        character.yml            description, seed, model, notes, looks
        <look>/                  one for each look; without looks, the pictures sit beside character.yml
          base.png               the first picture, which the views are made from
          ref_front.png  ref_3q.png  ref_profile.png  ref_back.png  ref_face.png
        candidates/              pictures not chosen; not kept in git
      issues/<issue>/
        script.yml               pages, rows, panels, words
        candidates/              pictures not chosen; not kept in git
        panels/p01-03.png        the chosen picture
        panels/p01-03.json       the exact settings that made it
        panels/letter.png        a panel with a name uses it in place of its position
        pages/page-01.png        built; can be remade at any time
        book/<issue>.pdf         built, with <issue>-booklet.pdf beside it

A character may have more than one look (Calder in diving kit, Calder bare-faced, Calder at 55). Each look has its own description and reference views.

## Page layout

A page is a list of rows. Each row has a height and each panel in it has a width, both as shares of the space.

- **Regular grid:** every row and panel has the same share.
- **Dynamic layout:** shares differ, so a big moment gets a big panel.
- **Splash:** one row, one panel.
- **Tall panel beside a stack:** a panel may itself hold rows.

Named presets cover the common cases: `splash`, `strips`, `grid-2x2`, `grid-2x3`, `grid-3x3`, `wide-top`, `wide-bottom`, `tall-left` and `tall-right`. A page that uses one gives `layout` and a plain list of `panels` in place of `rows`. The layout fixes each panel's shape, and that shape sets the size asked of limn, so little is lost to cropping. Each panel can set a focus point for the crop.

Example:

```yaml
pages:
  - rows:
      - height: 2
        panels:
          - scene: one small boat at anchor on a flat bright sea at dawn
            captions: ["The Coral Sea. My first job that anyone paid for."]
      - height: 1
        panels:
          - width: 1
            characters: [{name: calder, look: boat, view: 3q}]
            scene: on deck, checking the valve of a single tank
          - width: 1
            scene: close on a folded letter held under a thumb
```

A panel can also use a picture that already exists, such as a screenshot or a map drawn by a script, in place of a prompt: `picture: maps/hold.png`, a path from the project folder.

## Words

Captions and balloons belong to a panel. A panel that holds rows can have them too, and then they go across the whole group.

```yaml
captions:
  - "Words alone go in a box at the top left."
  - {text: "Lamp lit.", style: hand, at: bottom-right}
balloons:
  - {who: calder, text: "Ten minutes.", tail: [0.4, 0.6]}
  - {who: calder, text: "Or less.", kind: thought, at: [0.7, 0.3]}
```

| Key | What it means |
| --- | --- |
| `at` | `top`, `middle` or `bottom`, alone or with `-left` or `-right`; or `[across, down]` for the middle of the box, each from 0 to 1. Boxes at the same place stack in the order written |
| `style` | A name under `lettering` in `style.yml`, which sets the font, size and colours |
| `width` | The most of the panel's width it may take, from 0 to 1 |
| `kind` | Balloons only: `speech`, `thought` or `whisper` |
| `tail` | Balloons only: where the speaker's mouth is, as `[across, down]`. The tail points there and may stop short. Without it there is no tail |
| `who` | Balloons only: a note of who speaks. It is not printed |

Words that do not fit are made smaller, down to `min_size`, and the tool says so. Words that still do not fit are left out, with a warning.

## Panel names

`name: letter` gives a panel a name of its own, and its picture is then `panels/letter.png`. A panel without one uses its page and number, such as `p01-03`, so adding a panel in front of it would give its picture to the wrong panel. Name panels before making their pictures. `page` reports any picture that no panel uses.

## Asking for a picture

A prompt is the style's `words`, then the panel's `scene`, then the description of each character in it.

References go in this order, three at most: one view of each character, then the panel's own `refs`. A ref is the name of another panel, or a picture's path from the project folder. Use it to keep a place the same between panels:

```yaml
- {name: jelly-1, scene: the jellyfish in the way}
- {name: jelly-2, scene: the jellyfish half drifted aside, refs: [jelly-1]}
```

The record beside a chosen picture holds the prompt, model, size, seed, settings, and the path and hash of each reference. It never holds the server's address or password, which stay in limn's own `~/.limn.yaml`. `regenerate` refuses to run if a reference has changed since.

## Page size

Chosen for each comic when `new` starts it, and kept in `style.yml`. A name or an exact width and height in millimetres both work.

| Name | Size | Prints as |
| --- | --- | --- |
| `a5` (default) | 148 x 210 mm | A4, folded once, no trimming |
| `half-letter` | 5.5 x 8.5 in | US Letter, folded once, no trimming |
| `pack-in` | 5 x 7 in | The size of Atari's 1982 pack-in comics. Needs trimming |
| `us-comic` | 6.625 x 10.25 in | A standard American comic. Needs A3 or a print shop |

Choose the size before making pictures. Layouts are shares of the page, so changing it later still works, but panels change shape and some pictures will be cropped more.

## Commands

| Command | What it does |
| --- | --- |
| `new` | Starts a comic project, with `--size` for the page size |
| `character` | Makes a base picture, then each reference view from that picture. Any view can be picked or made again |
| `panel` | Builds the prompt from style, character and scene, passes at most three references, makes several candidates, records the pick |
| `check` | Suggests improvements to a script, such as scenes too short to draw. Plain rules, no model, changes nothing |
| `page` | Lays out pages with borders, gutters, captions and balloons. Panels with no picture get a labelled placeholder |
| `book` | Makes a reading PDF, and a booklet PDF to print double-sided, fold and staple |
| `regenerate` | Makes a panel again from its saved settings |

## Style

- **First choice:** 1981 painted video game box art, as used for the Wake Diver and County Seat paintings.
- **Fallback:** traditional comic art, with black outlines and a limited palette.

The style lives in `style.yml`, so trying the other one means changing one file. An optional print pass (paper grain, halftone dots, shared palette) may help separate pictures look like one book.

## Order of work

1. **Pages from placeholders.** Done: `new`, `page` and `book`. Read and check the script, lay out pages, set captions and balloons, make the PDFs. Needs no image model.
2. **Pictures.** Built: `character`, `panel` and `regenerate`, tried on one character and one panel. Connect limn's reference images, then build `character`, `panel` and `regenerate`.
3. **Test on two pages.** Pages 1 and 3 of Wake Diver's *The Kittiwake*: a bare face, a full diving kit, and three near-identical panels in a row. Compare the models limn offers, and both styles.
4. **Finish that comic**, then use the tool on a second game to find what was too particular to the first.

## Starting points

These are in the RetroVerse projects folder.

- `wake-diver/docs/comics/`: the Kittiwake script and Ruth Calder's character sheet, both drafts.
- `county-seat/tools/make_extras.py`: the code that made an eight-page comic PDF of painted panels with captions.
- `last-spur/COMICS.md` and `many-worlds/docs/comics.md`: plans for later comics.

limn 0.5.0 or later is needed for reference images: `generate(prompt, settings, refs=[bytes, ...])`.

One trial on 2026-12-16 gave Qwen-Image-Edit the Wake Diver box painting and asked for the same diver standing on a boat. It took about a minute. The hair, black suit, harness and yellow hose carried over. The painted style did not: the result was flat colour with black outlines, although the prompt asked for airbrushed box art. Keeping the painted look is the thing to solve in step 3.

A second trial the same day used the example's lighthouse keeper, with one picture from each model. The base came from juggernautXL_v9.

- All three kept him recognisable from one reference.
- Qwen-Image-Edit and FLUX.2 Klein turned him to a three-quarter view on a plain background, and both stayed painted. juggernautXL_v9 kept him facing front and kept the scenery.
- The base picture's seaside turned up in panels made from it by Qwen and juggernautXL_v9. Panels now use the views first.
- Klein drew the panel as a printed card with a border and a small logo, perhaps because the style says "box art".
- Klein's `regenerate` gave exactly the same pixels.

## Open questions

- Which model keeps a character best: Qwen-Image-Edit, FLUX.2 Klein, or SDXL with a reference.
- Whether Comic Neue is the right lettering font. It ships with the tool for now, with Patrick Hand for handwriting. Both are under the SIL Open Font License.
