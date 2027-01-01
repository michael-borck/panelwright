# Panelwright: specification

A first draft, 2026-12-16. Anything here can change.

## Aim

Make short comics in which a character stays the same from panel to panel and from issue to issue, and make them repeatable: every page can be rebuilt from files kept in git.

## The app

A desktop app, in the spirit of Cartwright, in which a person makes a whole comic without a chat assistant or a command line. Decided by Michael on 2026-12-16. The commands came first, and the app uses the same code.

The app, in the order a person meets it:

1. **Story.** Type a story, paste one or open a file. A language model proposes pages, panels, scenes and words. The person edits them. The words they wrote are kept exactly, and the app shows any that changed.
2. **Cast.** Describe the characters, and the things that must look the same each time. See candidates, pick one, then make the views from it.
3. **Pages.** Choose a layout, drag the gutters, move, reshape, rewrite, add and remove captions, balloons and sound effects, and aim tails, on the real page.
4. **Pictures.** Make candidates for a panel, pick one, or ask for one change to it. Pictures are made in a queue, so the person can carry on.
5. **Book.** Read it, then save the PDFs, a web page or a CBZ file.

How it is built: `panelwright serve` is a local web page over the same code as the commands, laid out like Cartwright with tabs on the left and the result always in view on the right. It covers all five steps, with AI help on a tab of its own. Captions, balloons, tails and gutters are dragged on the page itself, and each move is written to the script. Dragging a gutter writes a named layout out as `rows`. A start screen lists the comics opened lately, starts new ones and opens others, and a Settings page sets up limn's service in limn's own file. One comic is open at a time, and a change sent from a tab that still shows another is refused.

The desktop app is a Tauri window round the same page, as limn's is. It carries Panelwright and uv, and sets up a private Python the first time it opens: see [`desktop/README.md`](desktop/README.md). The first release was 0.1.0, on 2027-01-01. `panelwright serve` in a browser stays.

The story step can use a language model of the person's choice, with their own key, and works without one. AI help has levels, as Cartwright's has: off, a tutor that only explains, suggestions to accept or not, and writing. A split is a proposal, whoever made it. Every caption and balloon is compared with the story by plain code, not by the model, and any that differ are marked.

## Others like it

Looked up on 2026-12-17, from their own pages. None of them was run.

| Tool | What it is | What is worth borrowing |
| --- | --- | --- |
| [Prompt2Panel](https://github.com/Fablestarexpanse/Prompt2Panel-Studio) | The nearest: a Windows app for ComfyUI, MIT. Style, cast, pages, lettering, EPUB, CBZ and PDF | Scripts in plain text with `Page` and `Panel` headings (the Story tab now reads these). Redrawing only part of a picture. CBZ and EPUB |
| [Panelsmith](https://github.com/RamyAkin/panelsmith) | A topic in, a finished comic out. Apache-2.0 | Spotting a character drawn twice in one panel |
| [ComicCraft AI](https://github.com/Seigi-91/comiccraft-ai) | Adapts novels, with a step to approve at each stage. MIT | A slider to compare a picture before and after a change. Showing which panels were made from one that is about to change |
| [Kumanga](https://github.com/BotTony329/mangaharness) | Cut-out characters placed in panels, for manga. MIT | One undo for everything the AI did |
| [BDnF](https://bdnf.bnf.fr/en) | The French national library's free app for schools. Ready-made art, no image model found | Being usable by a twelve-year-old |
| [Comic Life](https://plasq.com/apps/comiclife/macwin/) | Commercial. Photos dropped into page templates | Page templates and lettering by direct dragging |

What none of their pages describes together: the person's words checked against their story, every picture remade from a file in git, pictures chosen by a person and not a pipeline, and a booklet to fold and staple.

## What making the first comic has taught

Each of these was done by a person or a chat assistant, and the app has to do it or help with it.

| Lesson | What the app needs |
| --- | --- |
| A draft's scenes make no sense alone, so the first pictures would have been wrong | Rewrite scenes when the story is split into panels, then run `check` |
| A style line that suits a wreck turned a woman diver into a pin-up | Try the style on the cast before any panel, with tested styles to choose from. Reject and say why |
| Describing a look too strongly ("sunburnt", "weathered") made her look hurt | Change a few words and compare with the last try, side by side |
| The harpoon gun was different in every panel | Things need reference pictures, as characters do |
| A thing described as "dented" was drawn with a hole, then went rusty in a panel although its picture was clean | When a picture is picked, show the description beside it to be corrected |
| "A small round kitchen" put pictures in a round frame | Warn about words that models take as the shape of the picture |
| The base picture's background turned up in the panels | Make the views before the panels, and say so |
| Asking for a face while describing boots got a whole figure | Describe only what the view shows |
| Her lamp, rag, slate and watch came out on the opposite sides to her sheet, and nobody noticed until the back view | Show the description as a checklist beside each candidate |
| Near-identical panels work when the later ones are made from the first | An "ask for one change" button on a picture |
| Swapping her mask in one go gave gas masks and brass helmets. Taking it off, putting her own face in, then adding a new mask worked | Let a change start from any candidate, copy from another picture, and be undone (`--change`, `--from`, `--ref`) |
| The server ran out of memory when the prompt changed, then managed the same request | Have the server unload its models, ask once more, and say so. Unload them too before changing to another model |
| Some pictures came on a sheet of white paper, at times with a frame drawn round them | `trim` cuts the paper and frame off on the page and leaves the picture file alone. Only a margin with a hard edge counts, so a pale sky stays. `trim: false` turns it off |
| One model was better at paint and another at following instructions | Remember a model for each comic, and allow another for one panel |
| Changing models on the server cost up to two minutes each time | Queue the work one model at a time |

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
      things/<name>/             as a character, with thing.yml. Its base picture is usually enough
      earlier/                 what was removed or replaced, to be put back; not kept in git
      issues/<issue>/
        script.yml               pages, rows, panels, words
        candidates/              pictures not chosen; not kept in git
        panels/p01-03.png        the chosen picture
        panels/p01-03.json       the exact settings that made it
        panels/letter.png        a panel with a name uses it in place of its position
        pages/page-01.png        built; can be remade at any time
        book/<issue>.pdf         built, with -booklet, -fronts, -backs and -pages beside it
        book/<issue>.cbz         built, for comic reader apps
        web/index.html           built, with pictures of the pages in web/pages/

Adding a second look moves pictures and changes several files. What is about to change is noted in `.unfinished` first, with copies. If the change fails it is undone at once, and if it is cut off it is undone when the app next opens the comic. The commands refuse to work on the comic until then.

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

Captions, balloons and sound effects belong to a panel. A panel that holds rows can have them too, and then they go across the whole group.

```yaml
captions:
  - "Words alone go in a box at the top left."
  - {text: "Lamp lit.", style: hand, at: bottom-right}
balloons:
  - {who: calder, text: "Ten minutes.", tail: [0.4, 0.6]}
  - {who: calder, text: "Or less.", kind: thought, at: [0.7, 0.3]}
effects:
  - Clang!
  - {text: "tap tap", at: [0.2, 0.7], size: 14, tilt: -12}
```

| Key | What it means |
| --- | --- |
| `at` | `top`, `middle` or `bottom`, alone or with `-left` or `-right`; or `[across, down]` for the middle of the box, each from 0 to 1. Boxes at the same place stack in the order written |
| `style` | A name under `lettering` in `style.yml`, which sets the font, size and colours |
| `width` | How much of the panel's width to take, from 0 to 1. Narrower is taller. Without it, the best-looking shape is found |
| `size` | The size of the letters in points, in place of the style's |
| `kind` | Balloons only: `speech`, `thought`, `whisper` or `shout` |
| `tail` | Balloons only: where the speaker's mouth is, as `[across, down]`. The tail points there and may stop short. Without it there is no tail |
| `who` | Balloons only: a note of who speaks. It is not printed |
| `tilt` | Sound effects only: how many degrees the letters climb, from -90 to 90. 8 if left out |

Sound effects have no box and no `width`. Their look is `effect` under `lettering`, where `fill` is the outline. They are drawn behind captions and balloons and never move them. One placed with `[across, down]` may cross the edge of its panel, but not the edge of the page.

Words that do not fit are made smaller, down to `min_size`, and the tool says so. Words that still do not fit are left out, with a warning.

## Cover and back page

```yaml
title: The Kettle
tagline: "Keep the light. Mind the tea."
author: "A name"
cover:
  at: top                # where the title goes: top, middle or bottom
  scene: "..."           # and characters, things, refs, picture or focus, as a panel has
pages: [...]
back:
  at: bottom             # where the see-through box goes
  text: "What the story is about."
  credits: ["Story: A name", "Thanks to a friend"]
  ai: "How AI was used."
  scene: "..."           # may be left out, for words on plain paper
```

Both are optional and stand outside the story, whose pages are still numbered from 1. Their one picture fills the page and is called `cover` or `back`, so `panel cover` makes it. Their letters come from `title`, `tagline` (also the author) and `back` under `lettering` in `style.yml`. For the first two, `fill` is the outline. A title shrinks to fit. Titles are printed by Panelwright, and the request for a cover's picture asks only for open background where the title goes.

A folded booklet's blank pages go inside the cover and the back, as in a shop's comics. `book` says so when AI made pictures and the back page does not mention it. A new split of the story keeps both pages.

## Panel names

`name: letter` gives a panel a name of its own, and its picture is then `panels/letter.png`. A panel without one uses its page and number, such as `p01-03`, so adding a panel in front of it would give its picture to the wrong panel. Name panels before making their pictures. `page` reports any picture that no panel uses.

## Asking for a picture

A prompt is the style's `words`, then the panel's `scene`, then the description of each character and thing in it.

References go in this order, three at most: one view of each character, then each of the panel's `things`, then its own `refs`. A ref is the name of another panel, or a picture's path from the project folder. Use it to keep a place the same between panels:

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
| `thing` | The same for a thing, such as a kettle or a boat. Its views are side, back and top |
| `panel` | Builds the prompt from style, character and scene, passes at most three references, makes several candidates, records the pick |
| `check` | Suggests improvements to a script, such as scenes too short to draw. Plain rules, no model, changes nothing |
| `page` | Lays out pages with borders, gutters, captions, balloons and sound effects. Panels with no picture get a labelled placeholder |
| `book` | Makes a reading PDF, and PDFs to print a booklet: both sides of each sheet, the fronts and the backs apart, and single pages with blanks for a booklet program, and full A4 pages to staple on the left. The backs follow the printer test made in the app |
| `web` | Makes a web page to flick through, in a folder that can go on any website |
| `cbz` | Makes a CBZ file, for comic reader apps |
| `regenerate` | Makes a panel again from its saved settings |
| `serve` | Opens the app on this computer |
| `styles` | Lists the ready-made art styles and their words |

`character`, `thing` and `panel` also take `--change` to alter one thing in a picture, and `--upload` to use a person's own.

## Style

A comic starts from a ready-made art style, set by `art:` in `style.yml`: `newsprint`, `modern`, `painted`, `pixel` or `photo`. `panelwright styles` lists them with their words. `words:` and `negative:` in the same file replace the ready-made ones, which is how a person makes a style of their own. The app does the same with a box to edit: pick a style, see its words, change them.

Wake Diver's comics use comic art, chosen by Michael on 2026-12-16 over the painted look of the box. `print_look:` in `style.yml` helps separate pictures look like one book. `grain` is paper grain, `dots` is printed dots of three inks, and both soften the colours the same way. It goes over the pictures as the page is drawn, always at 300 dots an inch, so the dots are one size in every panel. `none`, the usual, leaves the pictures alone.

## Order of work

1. **Pages from placeholders.** Done: `new`, `page` and `book`. Read and check the script, lay out pages, set captions and balloons, make the PDFs. Needs no image model.
2. **Pictures.** Done: `character`, `thing`, `panel` and `regenerate`, with limn's reference images. The example, *The Kettle*, was finished with them.
3. **The app.** Built: the web page and the desktop window, released as 0.1.0.
4. **Test on two pages.** Next. Pages 1 and 3 of Wake Diver's *The Kittiwake*: a bare face, a full diving kit, and three near-identical panels in a row. Compare the models limn offers, and both styles.
5. **Finish that comic**, then use the tool on a second game to find what was too particular to the first.

## Starting points

These are in the RetroVerse projects folder.

- `wake-diver/docs/comics/`: the Kittiwake script and Ruth Calder's character sheet, both drafts.
- `county-seat/tools/make_extras.py`: the code that made an eight-page comic PDF of painted panels with captions.
- `last-spur/COMICS.md` and `many-worlds/docs/comics.md`: plans for later comics.

limn 0.6.0 or later is needed, for reference images, `generate(prompt, settings, refs=[bytes, ...])`, and for `free_memory(settings)`, which unloads the models on a SwarmUI server.

One trial on 2026-12-16 gave Qwen-Image-Edit the Wake Diver box painting and asked for the same diver standing on a boat. It took about a minute. The hair, black suit, harness and yellow hose carried over. The painted style did not: the result was flat colour with black outlines, although the prompt asked for airbrushed box art. Keeping the painted look is the thing to solve in step 4.

A second trial the same day used the example's lighthouse keeper, with one picture from each model. The base came from juggernautXL_v9.

- All three kept him recognisable from one reference.
- Qwen-Image-Edit and FLUX.2 Klein turned him to a three-quarter view on a plain background, and both stayed painted. juggernautXL_v9 kept him facing front and kept the scenery.
- The base picture's seaside turned up in panels made from it by Qwen and juggernautXL_v9. Panels now use the views first.
- Klein drew the panel as a printed card with a border and a small logo, perhaps because the style says "box art".
- Klein's `regenerate` gave exactly the same pixels.

## Open questions

- Which model keeps a character best: Qwen-Image-Edit, FLUX.2 Klein, or SDXL with a reference.
- Whether Comic Neue is the right lettering font. It ships with the tool for now, with Patrick Hand for handwriting. Both are under the SIL Open Font License.
