# How AI was used to make Panelwright

## What generative AI models did

- Drafted the specification, the README and this page.
- Wrote the code, its tests and the example's story and script, and designed the app's page.
- Wrote and designed the website, [panelwright.borck.dev](https://panelwright.borck.dev/). Its pictures are the example's, the style samples and a picture of the app.
- Made the example's pictures and the five sample pictures of the art styles. The words behind each are in the records beside the example's pictures.

## What I did

I had the idea, chose the name, and decided what the tool is for: building comics panel by panel from reference images, in the style of painted Atari 2600 box art. I direct the work.

## What AI did not make

The comics that came with Atari's own cartridges are the model for this project. They were written and drawn by people.

The lettering fonts are Bangers, by the Bangers Project Authors, Comic Neue, by the Comic Neue Project Authors, and Patrick Hand, by Patrick Wagesreiter.

## How the work is checked

Automated tests cover the script checks, the layout, the lettering, the PDFs, the web page, the CBZ file, the record kept for each picture, the app's server, and the main steps on the app's page, in a real browser. They use stand-ins for the image model and the language model. The story split has been tried once with a real language model, on a small one running locally. No booklet has been printed on paper yet. Mistakes may remain. If you find one, please [open an issue](https://github.com/michael-borck/panelwright/issues) or send a pull request.

## Comics made with Panelwright

Panelwright's pictures come from a generative image model. A comic made with it should say so in its own project.

## The project history

Commits made with a model's help carry a `Co-Authored-By` line.
