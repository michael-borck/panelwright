# Panelwright

An app for making short comics one panel at a time, on your own computer. The same work can be done with commands. Each comic is a plain text script plus a folder of pictures. Panelwright asks [limn](https://github.com/michael-borck/limn) for each picture, using reference images to keep a character looking the same, then lays the panels out as pages and adds the captions, balloons and sound effects.

See it at [panelwright.borck.dev](https://panelwright.borck.dev/).

It is being made for short pack-in comics to go with new Atari 2600 games, like the ones Atari put in its boxes in the early 1980s.

**Status:** early. The app covers the whole way from a story to a booklet, and there is a [desktop version to download](https://github.com/michael-borck/panelwright/releases/latest). A panel without a picture gets a grey placeholder that says what belongs there. One comic has been finished with it, the four-page [example](example/issues/kettle/script.yml). The plan is in [`SPEC.md`](SPEC.md).

## Get the app

[Download it](https://github.com/michael-borck/panelwright/releases/latest) for macOS, Windows or Linux. The Mac version is signed and notarized. The Windows and Linux ones are not signed, so Windows may warn you before it opens. The first time it opens, it downloads a Python of its own and the libraries it needs, which can take a few minutes.

## Run it from this folder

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
panelwright serve
```

This opens a web page, which only your own computer can reach. **Comics** lists the ones you opened lately, starts a new one, or finds one in a folder. It also has a finished comic to explore, *The Kettle*. You get a copy of your own, so change anything you like. **Settings** has the service that makes pictures, which is kept in limn's `~/.limn.yaml`, and the folder for new comics. Run inside a comic's folder, or with `--project ~/my-comic`, it opens that comic straight away.

The desktop app is the same page in a window of its own. [desktop/README.md](desktop/README.md) says how it works and how to build it.

Once a comic is open, the whole workflow is on the page. The comic's pages stay in view on the right, and clicking a panel opens it.

| Tab | What you do there |
| --- | --- |
| Story | Type, paste or open a story, split it into panels, then edit the panels and each page's layout. "How to write it" shows the few marks it understands, and plain paragraphs work too. With AI help at Write, it can draft a story from an idea. The script can also be edited as a file |
| Look | Choose an art style or write your own words, set the lettering, choose a print look, and choose the models |
| Cast | Describe characters and things, then make, upload, choose, change and remove their pictures. A thing can have several states, such as in pieces and finished, and a character several looks. Each panel says which it shows |
| Pictures | The same for each panel |
| Book | Make the PDFs, a web page or a CBZ file |
| AI help | Choose how much help you want with the story, if any, and from which model |

Pictures are made in a queue, so you can carry on while they arrive. The app and the commands below work on the same files, and you can mix them.

### Arranging the page

Drag a caption, balloon or sound effect to move it, and drag the gap between two panels to resize them. Click words to change what they say, the size of the letters or the shape of the balloon (speech, thought, whisper or shout), to remove them, or to aim, add or remove a tail. Drag the handle on their right side to make them wider or narrower. "+ Caption", "+ Balloon" and "+ Sound effect" add new ones where you click. All of it is written to the script. Arrow keys work too. Captions and balloons stay inside their own panel. "Place it for me" goes back to automatic placing, and "Undo the last change" steps back through your changes.

### Sound effects

A sound effect is a word such as CLANG in big outlined letters, on a tilt. Drag the handle on its right side to make it bigger or smaller, and press "Tilt left" or "Tilt right" to turn it. It can cross the edge of its panel, and it goes behind captions and balloons, so it never hides them.

### From a story to panels

The Story tab splits a story in one of two ways. You see the result before it becomes your script, and the script it replaces is kept.

- **One panel for each paragraph** uses plain rules on your own computer. `Page 2` on a line starts a page, `(round brackets)` say what a picture shows, `Keeper: Still whistling.` is a balloon, and `Sound: Clang!` is a sound effect. It leaves the scenes for you to write.
- **Split it with AI** also plans the pages, writes the scenes and describes new characters. It is told to copy your words, and Panelwright checks: any caption, balloon or sound effect with words that are not in your story is marked, and sentences left out are listed.

### The cover and the back page

Under "Cover and back" on the Story tab, give the comic a title, a tagline and an author, and add a cover, a back page or both. A cover is one picture that fills the page, with those words over it. The back page has room for a few words about the story, credits and thanks, and how AI was used, on a see-through box. A button drafts the AI note from the records kept beside the pictures. It knows which models made them and nothing about how the story was written, so add that yourself.

### Lettering

On the Look tab, each kind of words has its own font, size, colours and capitals: the title, the tagline and author, captions, balloons, sound effects and the back page. The fonts that come with Panelwright are Bangers, for titles, Comic Neue and Patrick Hand. "More fonts" opens a font file or lists the fonts on your computer. Only TrueType fonts work. The one you choose is copied into the comic's `fonts` folder, so check that its licence allows that before you share the folder.

### Print look

Pictures made one at a time can look as if they came from different books. On the Look tab, "Paper grain" and "Printed dots" put the same finish over all of them, with slightly softer colours. Words and borders stay sharp, and the picture files are not changed. "As they are" turns it off.

### AI help

Off by default, and nothing is sent while it is off. There are three levels: `tutor` answers questions about your comic, `suggest` also proposes a scene for a panel, and `write` also splits a story.

Bring your own model. There are two kinds, each with an address, a model and an optional key, which is sent as a bearer token:

- **OpenAI compatible:** OpenAI, OpenRouter, Ollama, LM Studio and many others.
- **Anthropic compatible:** Anthropic itself, or any service with the same format. For Anthropic itself, run `ant auth login` or add an API key.

An address with a key must start with `https://`, unless it is on this computer. The app says where your words will go beside each button that sends them. A key is forgotten when Panelwright stops unless you ask it to remember. Then it is kept in `~/.panelwright.yaml`, and never in a comic. On macOS and Linux only you can read that file. On Windows it has the same permissions as the rest of your home folder. If Claude declines a request, Anthropic may answer it with another Claude model.

A small model can split a short story, but its scenes need more editing.

## Make the pictures

Set up [limn](https://github.com/michael-borck/limn) first: `~/.limn.yaml` says which server to use. Use SwarmUI if you can: it is the only service limn can send reference pictures to, and without them a character looks different in each panel. The app warns you if you are using another. Describe a character in `characters/<name>/character.yml`, as [the example](example/characters/keeper/character.yml) does. Then, inside the project:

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

"Make the book" on the Book tab, or `panelwright book`, makes these PDFs in the issue's `book` folder:

| File | For |
| --- | --- |
| `<issue>.pdf` | Reading on a screen |
| `<issue>-booklet.pdf` | A printer that prints both sides of the paper |
| `<issue>-fronts.pdf`, then `<issue>-backs.pdf` | A printer that prints one side: print the fronts, put the paper back in, print the backs |
| `<issue>-pages.pdf` | A booklet program, such as Create Booklet, that arranges single pages itself |
| `<issue>-full.pdf` or `<issue>-full-one-sided.pdf` | Full A4 pages, stapled down the left edge. No folding, and no printer test |

Two A5 pages fit an A4 sheet. Print at actual size, then fold and staple. A booklet's pages come in fours, and any blank ones go just inside the cover and the back.

Printers differ in how they turn the paper over. "Test my printer" on the Book tab prints a small comic with empty panels on one sheet, in black lines only: title page, page 1, page 2 and back page. You press the picture that matches how you put the paper back in, then the one that matches what came out. From then on the files suit your printer, and the app reminds you which way the paper goes. If you print one side at a time, a second check with two numbered sheets finds whether a stack goes through in reverse. Only comics of more than four pages need it. The answers are kept in `.panelwright-printer.yaml` in your home folder, and the command uses them too.

## Share it on a screen

Both are on the Book tab, and both can be made again at any time.

| Command | What it makes |
| --- | --- |
| `panelwright web` | A web page to flick through, in the issue's `web` folder. Copy the whole folder to any website. It needs nothing from anywhere else, and it opens from your own disk too. People turn pages with the arrow keys, a click or a swipe, and a screen reader reads the words on each page |
| `panelwright cbz` | `book/<issue>.cbz`, for comic reader apps |

The web page is written afresh each time, so keep changes of your own in a page round it. Panelwright will not replace an `index.html` that it did not make.

## Who made this, and how

The specification here was drafted by generative AI models under my direction, and so was the code. [`AI-USE.md`](AI-USE.md) says which parts the models made and how the work is checked.

The games the comics are for are at [2600.retroverse.studio](https://2600.retroverse.studio/), and I wrote about the method in [*Design the Game, Direct the AI*](https://michael-borck.github.io/design-the-game-direct-ai/).

## Licence

MIT. See [`LICENSE`](LICENSE). The fonts in `src/panelwright/fonts/` are Bangers, Comic Neue and Patrick Hand, each under the SIL Open Font License kept beside them.
