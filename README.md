# Panelwright

A command-line tool for making comics one panel at a time. Each comic is a plain text script plus a folder of pictures. Panelwright asks [limn](https://github.com/michael-borck/limn) for each picture, using reference images to keep a character looking the same, then lays the panels out as pages and adds the captions and balloons.

It is being made for short pack-in comics to go with new Atari 2600 games, like the ones Atari put in its boxes in the early 1980s.

**Status:** specification only. There is no code yet. The plan is in [`SPEC.md`](SPEC.md).

## Who made this, and how

The specification here was drafted by generative AI models under my direction, and the code will be made the same way. [`AI-USE.md`](AI-USE.md) says which parts the models made and how the work is checked.

The games the comics are for are at [2600.retroverse.studio](https://2600.retroverse.studio/), and I wrote about the method in [*Design the Game, Direct the AI*](https://michael-borck.github.io/design-the-game-direct-ai/).

## Licence

MIT. See [`LICENSE`](LICENSE).
