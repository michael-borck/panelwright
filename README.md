# Panelwright

A command-line tool for making comics one panel at a time. Each comic is a plain text script plus a folder of pictures. Panelwright asks [limn](https://github.com/michael-borck/limn) for each picture, using reference images to keep a character looking the same, then lays the panels out as pages and adds the captions and balloons.

It is being made for short pack-in comics to go with new Atari 2600 games, like the ones Atari put in its boxes in the early 1980s.

**Status:** the first step works. Panelwright reads a script, lays out its pages with captions and balloons, and makes the PDFs. It cannot ask for pictures yet, so a panel without one gets a grey placeholder that says what belongs there. The plan is in [`SPEC.md`](SPEC.md).

## Try it

You need [uv](https://docs.astral.sh/uv/). From this folder:

```sh
uv sync
uv run panelwright page --project example    # a PNG of each page
uv run panelwright book --project example    # a PDF to read and a booklet to print
```

To start a comic of your own:

```sh
uv run panelwright new ~/my-comic --size a5 --issue 01
```

Then write `issues/01/script.yml`. [`SPEC.md`](SPEC.md) describes what goes in it. To fill a panel by hand, save a picture as `issues/01/panels/p01-03.png` (page 1, panel 3).

Print the booklet at actual size, double-sided, flipped on the short edge.

To run the tests: `uv run pytest`.

## Who made this, and how

The specification here was drafted by generative AI models under my direction, and so was the code. [`AI-USE.md`](AI-USE.md) says which parts the models made and how the work is checked.

The games the comics are for are at [2600.retroverse.studio](https://2600.retroverse.studio/), and I wrote about the method in [*Design the Game, Direct the AI*](https://michael-borck.github.io/design-the-game-direct-ai/).

## Licence

MIT. See [`LICENSE`](LICENSE). The fonts in `src/panelwright/fonts/` are Comic Neue and Patrick Hand, each under the SIL Open Font License kept beside them.
