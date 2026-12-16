# Panelwright

A command-line tool for making comics one panel at a time. Each comic is a plain text script plus a folder of pictures. Panelwright asks [limn](https://github.com/michael-borck/limn) for each picture, using reference images to keep a character looking the same, then lays the panels out as pages and adds the captions and balloons.

It is being made for short pack-in comics to go with new Atari 2600 games, like the ones Atari put in its boxes in the early 1980s.

**Status:** early. Panelwright reads a script, lays out its pages with captions and balloons, makes the PDFs, and asks limn for pictures. A panel without a picture gets a grey placeholder that says what belongs there. No comic has been finished with it yet. The plan is in [`SPEC.md`](SPEC.md).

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

`--art` sets the art style: `newsprint`, `modern`, `painted`, `pixel` or `photo`. `panelwright styles` shows the words behind each one, and `words:` in `style.yml` replaces them with your own.

Then write `issues/01/script.yml`. The script has to be YAML, but your first draft does not: [Writing a script](docs/writing-a-script.md) explains how to get from one to the other, and how to write scenes an image model can draw. [`SPEC.md`](SPEC.md) lists every key. `panelwright check` suggests improvements.

## The app

```sh
panelwright serve --project ~/my-comic
```

This opens the whole workflow on a web page, which only your own computer can reach. The comic's pages stay in view on the right, and clicking a panel opens it.

| Tab | What you do there |
| --- | --- |
| Story | Edit the script and see suggestions |
| Look | Choose an art style or write your own words, and choose the models |
| Cast | Describe characters and things, then make, upload, choose and change their pictures |
| Pictures | The same for each panel |
| Book | Make the PDFs |

Pictures are made in a queue, so you can carry on while they arrive. The app and the commands below work on the same files, and you can mix them.

## Make the pictures

Set up [limn](https://github.com/michael-borck/limn) first: `~/.limn.yaml` says which server to use. Describe a character in `characters/<name>/character.yml`, as [the example](example/characters/keeper/character.yml) does. Then, inside the project:

```sh
panelwright character keeper --look oilskins             # a base picture
panelwright character keeper --look oilskins --view 3q   # a view, made from the base
panelwright thing kettle                                 # a thing that must look the same each time
panelwright panel p04-01                                 # a panel, made from the view
panelwright regenerate p04-01                            # again, from its saved settings
```

Each command makes several candidates and asks which to keep. `--pick 2` chooses later, `--model` tries another model, and `--dry-run` shows the prompt without asking for anything.

To alter one thing in a picture you have chosen, use `--change`, on a character or a panel:

```sh
panelwright character keeper --look oilskins --view base --change "Make his hat red"
panelwright panel p04-01 --from 3 --ref hat.png --change "Give him the hat in picture 2"
```

`--from` works on a candidate in place of the chosen picture, so a change can be made in steps. `--ref` adds a picture to copy from. The picture being changed is picture 1.

To use a picture of your own for a character, a thing or a panel, give it with `--upload`. The copy that is kept leaves out anything hidden in the file, such as where a photo was taken.

```sh
panelwright thing kettle --upload ~/Pictures/kettle.jpg
```

A thing is described in `things/<name>/thing.yml`, and a panel lists it under `things`. After picking a picture, make the description match it: if the words say "dented" and the picture is not, the panels will wander between the two.

To fill a panel by hand, save a picture as `issues/01/panels/p01-03.png` (page 1, panel 3), or by the panel's name if it has one.

## Print

Print the booklet at actual size, double-sided, flipped on the short edge.

To run the tests: `uv run pytest`.

## Who made this, and how

The specification here was drafted by generative AI models under my direction, and so was the code. [`AI-USE.md`](AI-USE.md) says which parts the models made and how the work is checked.

The games the comics are for are at [2600.retroverse.studio](https://2600.retroverse.studio/), and I wrote about the method in [*Design the Game, Direct the AI*](https://michael-borck.github.io/design-the-game-direct-ai/).

## Licence

MIT. See [`LICENSE`](LICENSE). The fonts in `src/panelwright/fonts/` are Comic Neue and Patrick Hand, each under the SIL Open Font License kept beside them.
