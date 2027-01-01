# Writing a script

Panelwright reads one kind of file, `script.yml`. Write your first draft in whatever you like: a document, notes, a conversation. Then split it into panels on the app's Story tab (`panelwright serve`), with or without AI help, and edit the result there. This page explains what to aim for. You can also write `script.yml` by hand.

Start with `panelwright new`, which makes a short script to copy from. [`SPEC.md`](../SPEC.md) lists every key.

## What a draft needs

For each page, in order:

- how many panels, and which one is biggest;
- for each panel, one thing that can be seen;
- the words: captions, who says each balloon, and any sound effects.

Also write down what each character looks like, once, in one place. That becomes `characters/<name>/character.yml`.

Small pages hold little. Five panels on a page and 25 words in a panel is already full at A5. End a right-hand page on a question and answer it overleaf.

## Scenes are for the image model

The captions are for the reader. The scene is for the image model, which sees that scene, the style words and the character descriptions, and nothing else. It has not read the other panels.

| Instead of | Write | Why |
| --- | --- | --- |
| the jellyfish in the way | a narrow ship's corridor deep underwater, rusted steel walls, pale blue light from above. One large pale jellyfish hangs in the centre and blocks the passage | It does not know where we are |
| she raises the gun, then lowers it | she stands with the gun lowered, the other hand held up | A picture holds one moment |
| a hole with nothing in it | a round hole, solid black inside | Naming a thing often draws it |
| as on the title screen | a small black steamer with a red stripe, upright on white sand | It has not seen your title screen |
| a letter that says "a simple recovery" | a sheet of blank cream paper, with the words in a caption | It cannot spell |
| a bell with CLANG over it | a bell swinging, with `effects: [Clang!]` | The same. Panelwright draws the letters |
| the same view as before | the same view of the blue corridor, with `refs: [jelly-1]` | The reference shows it which view |

Leave out what a character always looks like. That comes from their file. Do say what is different in this panel, such as a fresh cut.

## Check it

```sh
panelwright check     # suggestions, such as scenes too short to draw
panelwright page      # the pages, with a placeholder for each picture
```

`check` uses plain rules, not a model, so it runs on your own machine and costs nothing. It can be wrong, and it cannot tell you whether the story is any good. For that, build the pages, print the booklet and read it before making any pictures.

## Using an AI assistant outside the app

The app's AI help does this for you. To use another assistant instead:

Give the assistant your draft, this page, [`SPEC.md`](../SPEC.md) and the [example script](../example/issues/kettle/script.yml), and ask for something like this:

> Turn my draft into a Panelwright `script.yml`. Keep my captions and dialogue word for word. Give every panel a short name. Rewrite each scene so that it makes sense alone, following "Scenes are for the image model". Keep characters' looks out of the scenes and write a `character.yml` for each. List anything you had to decide or that contradicts itself. Do not change the story.

Then run `panelwright check`, and compare the captions with your draft yourself.
