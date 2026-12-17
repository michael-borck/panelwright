import io
import json

import pytest
from PIL import Image
from typer.testing import CliRunner

from panelwright import pictures
from panelwright.checks import ComicError
from panelwright.cli import app
from panelwright.project import create_project, load_style
from panelwright.script import load_script

SECRET = "hunter2"
SCRIPT = """
pages:
  - rows:
      - panels:
          - {name: hello, scene: she waves, characters: [{name: ann, look: coat, view: 3q}]}
          - {scene: the same room, refs: [hello]}
          - {name: map, picture: map.png}
"""


def png(colour="#336699", size=(64, 64)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


class FakeLimn:
    """Stands in for limn.generate. The picture depends on the seed, as a real one would."""

    def __init__(self):
        self.calls = []
        self.fail_after = None

    def __call__(self, prompt, settings, refs=None):
        if self.fail_after is not None and len(self.calls) >= self.fail_after:
            raise pictures.ProviderError("the server went away")
        self.calls.append({"prompt": prompt, "settings": settings, "refs": refs})
        seed = settings["seed"]
        data = png(f"#{seed % 0xFFFFFF:06x}", (settings["size"][0] // 8, settings["size"][1] // 8))
        return [pictures.limn.core.GeneratedImage(data, seed)]


@pytest.fixture
def limn(monkeypatch):
    fake = FakeLimn()
    config = {
        "provider": "box",
        "steps": 30,
        "providers": {
            "box": {
                "type": "swarmui",
                "model": "usual",
                "base_url": "https://private.example",
                "password": SECRET,
            }
        },
    }
    monkeypatch.setattr(pictures, "generate", fake)
    monkeypatch.setattr(pictures, "load_config", lambda: config)
    fake.config = config
    return fake


@pytest.fixture
def comic(tmp_path):
    root = tmp_path / "comics"
    create_project(root, "a5", "one")
    (root / "issues/one/script.yml").write_text(SCRIPT)
    ann = root / "characters/ann"
    ann.mkdir()
    (ann / "character.yml").write_text(
        "description: a tall woman\nseed: 7\nlooks:\n  coat: {description: a red coat}\n  hat: {description: a hat}\n"
    )
    return root


def run(comic, *args):
    return CliRunner().invoke(app, [*map(str, args), "--project", str(comic)])


def good(result):
    assert result.exit_code == 0, result.output
    return result.output


# Names


def test_a_name_survives_a_new_panel_in_front(comic):
    path = comic / "issues/one/script.yml"
    ids = [p.id for p in load_script(path).pages[0].panels()]
    assert ids == ["hello", "p01-02", "map"]
    path.write_text(SCRIPT.replace("- {name: hello", "- {scene: new}\n          - {name: hello"))
    panels = list(load_script(path).pages[0].panels())
    assert [p.id for p in panels] == ["p01-01", "hello", "p01-03", "map"]
    assert panels[1].position == "p01-02"


@pytest.mark.parametrize(
    ("names", "said"),
    [
        ("a, b/c", "letters"),
        ("a, p01-09", "position"),
        ("boat, Boat", "already used"),
        ("a, 3", "letters"),
    ],
)
def test_bad_names(comic, names, said):
    path = comic / "issues/one/script.yml"
    panels = ", ".join(f"{{name: {n.strip()}}}" for n in names.split(","))
    path.write_text(f"pages: [{{layout: strips, panels: [{panels}]}}]")
    with pytest.raises(ComicError, match=said):
        load_script(path)


def test_pictures_no_panel_uses_are_reported(comic):
    folder = comic / "issues/one/panels"
    folder.mkdir()
    (folder / "old.png").write_bytes(png())
    (comic / "map.png").write_bytes(png())
    assert "no panel uses" in good(run(comic, "page"))


# Sizes


@pytest.mark.parametrize("shape", [0.1, 0.33, 1, 1.5, 3.8, 20])
def test_sizes_suit_models(shape):
    w, h = pictures.picture_size(shape)
    assert w % 32 == 0 and h % 32 == 0
    assert 0.9 < w * h / pictures.PIXELS < 1.1
    assert w / h == pytest.approx(max(0.4, min(shape, 2.5)), rel=0.06)


# Characters


def test_base_then_view_from_it(comic, limn):
    assert run(comic, "character", "ann").exit_code == 1  # two looks, so it must be said
    assert run(comic, "character", "ann", "--look", "coat", "--view", "3q").exit_code == 1
    good(run(comic, "character", "ann", "--look", "coat", "--count", 2))
    assert [c["settings"]["seed"] for c in limn.calls] == [7, 8]
    base = comic / "characters/ann/coat/base.png"
    assert not base.exists()  # nothing is kept until a person says so
    good(run(comic, "character", "ann", "--look", "coat", "--pick", 2))
    good(run(comic, "character", "ann", "--look", "coat", "--view", "3q", "--count", 1))
    assert limn.calls[-1]["refs"] == [base.read_bytes()]
    assert "A tall woman, a red coat" in limn.calls[-1]["prompt"]
    assert "made" in good(run(comic, "character", "ann", "--look", "coat"))
    assert "which --view" in run(comic, "character", "ann", "--look", "coat", "--pick", 1).output


def test_a_face_is_asked_for_without_the_clothes(comic, limn):
    folder = comic / "characters/ann/coat"
    folder.mkdir()
    (folder / "base.png").write_bytes(png())
    good(run(comic, "character", "ann", "--look", "coat", "--view", "face", "--count", 1))
    prompt = limn.calls[0]["prompt"]
    assert "close portrait" in prompt and "red coat" not in prompt


def test_character_mistakes(comic):
    for args, said in (
        (["bob"], "no character 'bob'"),
        (["ann", "--look", "scarf"], "coat, hat"),
        (["ann", "--look", "coat", "--view", "above"], "unknown view"),
    ):
        result = run(comic, "character", *args)
        assert result.exit_code == 1 and said in result.output


# Panels


def test_panel_candidates_pick_and_record(comic, limn):
    folder = comic / "characters/ann/coat"
    folder.mkdir()
    (folder / "ref_front.png").write_bytes(png("#111111"))
    out = good(run(comic, "panel", "hello", "--seed", 50))
    assert "no '3q' view yet, so 'front'" in out
    candidates, target = (
        comic / "issues/one/candidates/hello",
        comic / "issues/one/panels/hello.png",
    )
    assert len(limn.calls) == 4 and (candidates / "sheet.png").is_file() and not target.exists()
    good(run(comic, "panel", "p01-01", "--pick", 3))  # found by position, kept by name
    assert target.read_bytes() == (candidates / "3.png").read_bytes()

    text = target.with_suffix(".json").read_text()
    record = json.loads(text)
    assert record["seed"] == 52 and record["model"] == "usual"
    assert record["settings"] == {"steps": 30}
    assert record["refs"][0]["path"] == "characters/ann/coat/ref_front.png"
    assert SECRET not in text and "private.example" not in text
    assert str(comic) not in text


def test_views_are_used_before_the_base(comic, limn):
    folder = comic / "characters/ann/coat"
    folder.mkdir()
    (folder / "base.png").write_bytes(png("#111111"))
    assert "only a base picture" in good(run(comic, "panel", "hello", "--count", 1))
    (folder / "ref_back.png").write_bytes(png("#222222"))
    good(run(comic, "panel", "hello", "--count", 1))
    assert [c["refs"] for c in limn.calls] == [[png("#111111")], [png("#222222")]]


def test_picking_again_never_loses_the_old_picture(comic, limn):
    target = comic / "issues/one/panels/hello.png"
    target.parent.mkdir()
    target.write_bytes(png("#abcdef"))  # put there by hand
    good(run(comic, "panel", "hello", "--count", 1))
    good(run(comic, "panel", "hello", "--pick", 1))
    assert (comic / "issues/one/candidates/hello/2.png").read_bytes() == png("#abcdef")
    good(run(comic, "panel", "hello", "--pick", 2))
    assert target.read_bytes() == png("#abcdef")
    assert not target.with_suffix(".json").exists()  # nothing is known about it
    assert run(comic, "panel", "hello", "--pick", 9).exit_code == 1


def test_a_panel_can_refer_to_another(comic, limn):
    assert "no picture yet" in run(comic, "panel", "p01-02").output
    good(run(comic, "panel", "hello", "--count", 1))
    good(run(comic, "panel", "hello", "--pick", 1))
    good(run(comic, "panel", "p01-02", "--count", 1))
    assert limn.calls[-1]["refs"] == [(comic / "issues/one/panels/hello.png").read_bytes()]


def test_three_references_at_most(comic, limn):
    for n in range(5):
        (comic / f"{n}.png").write_bytes(png(f"#00000{n}"))
    (comic / "issues/one/script.yml").write_text(
        "pages: [{layout: splash, panels: [{name: a, scene: x, refs: [0.png, 1.png, 2.png, 3.png]}]}]"
    )
    assert "3.png" in good(run(comic, "panel", "a", "--count", 1))
    assert len(limn.calls[0]["refs"]) == 3


def test_panels_that_cannot_be_made(comic, limn):
    assert "uses the picture" in run(comic, "panel", "map").output
    assert "no panel 'nope'" in run(comic, "panel", "nope").output
    assert not limn.calls


def test_dry_run_asks_for_nothing(comic, limn):
    assert "She waves." in good(run(comic, "panel", "hello", "--dry-run"))
    assert not limn.calls and not (comic / "issues/one/candidates").exists()


def test_pictures_that_arrived_before_a_failure_are_kept(comic, limn):
    limn.fail_after = 2
    result = run(comic, "panel", "hello")
    assert result.exit_code == 1 and "went away" in result.output
    assert pictures.numbers(comic / "issues/one/candidates/hello") == [1, 2]
    assert (comic / "issues/one/candidates/hello/sheet.png").is_file()


# Regenerating


def test_regenerate_uses_the_record_and_not_todays_settings(comic, limn):
    folder = comic / "characters/ann/coat"
    folder.mkdir()
    (folder / "ref_3q.png").write_bytes(png("#111111"))
    good(run(comic, "panel", "hello", "--count", 1, "--model", "other"))
    good(run(comic, "panel", "hello", "--pick", 1))
    first = limn.calls[0]
    limn.config["steps"], limn.config["cfg_scale"] = 99, 12
    path = comic / "issues/one/script.yml"
    path.write_text(SCRIPT.replace("she waves", "she bows"))
    assert "The same picture" in good(run(comic, "regenerate", "hello"))
    assert limn.calls[1] == first
    assert pictures.numbers(comic / "issues/one/candidates/hello") == [1, 2]

    (folder / "ref_3q.png").write_bytes(png("#222222"))
    result = run(comic, "regenerate", "hello")
    assert result.exit_code == 1 and "has changed" in result.output


def test_secrets_cannot_go_in_the_style_file(comic):
    path = comic / "style.yml"
    path.write_text("settings: {password: x}")
    with pytest.raises(ComicError, match="unknown key 'password'"):
        load_style(path)


# Changing one thing


def test_change_alters_the_chosen_picture_and_marks_old_views(comic, limn):
    coat = ("character", "ann", "--look", "coat")
    assert "to change yet" in run(comic, *coat, "--view", "base", "--change", "a red hat").output
    good(run(comic, *coat, "--count", 1))
    good(run(comic, *coat, "--view", "base", "--pick", 1))
    good(run(comic, *coat, "--view", "front", "--count", 1))
    good(run(comic, *coat, "--view", "front", "--pick", 1))
    assert "older base" not in good(run(comic, *coat))

    good(run(comic, *coat, "--view", "base", "--change", "a red hat", "--seed", 50, "--count", 1))
    call, folder = limn.calls[-1], comic / "characters/ann/candidates/coat/base"
    assert call["prompt"].startswith("A red hat. Keep everything else")
    assert "red coat" not in call["prompt"]
    assert call["refs"] == [(folder / "1.png").read_bytes()]
    good(run(comic, *coat, "--view", "base", "--pick", 2))

    # The record points at the candidate, so it still holds now the base is a new picture.
    ref = json.loads((comic / "characters/ann/coat/base.json").read_text())["refs"][0]["path"]
    assert ref == "characters/ann/candidates/coat/base/1.png"
    assert "front    made from an older base" in good(run(comic, *coat))


def test_change_works_on_a_panel(comic, limn):
    assert "to change yet" in run(comic, "panel", "hello", "--change", "at night").output
    good(run(comic, "panel", "hello", "--count", 1))
    good(run(comic, "panel", "hello", "--pick", 1))
    good(run(comic, "panel", "hello", "--change", "at night", "--count", 1))
    assert limn.calls[-1]["prompt"].startswith("At night.")


def test_change_can_start_from_a_candidate_and_copy_from_a_picture(comic, limn):
    coat = ("character", "ann", "--look", "coat", "--view", "base")
    good(run(comic, "character", "ann", "--look", "coat", "--count", 2))
    folder, face = comic / "characters/ann/candidates/coat/base", comic / "face.png"
    face.write_bytes(png("#ff0000"))
    good(
        run(comic, *coat, "--from", 2, "--ref", face, "--change", "face of picture 2", "--count", 1)
    )
    assert limn.calls[-1]["refs"] == [(folder / "2.png").read_bytes(), face.read_bytes()]
    assert "Keep everything else in picture 1" in limn.calls[-1]["prompt"]
    assert not (comic / "characters/ann/coat/base.png").exists()
    assert "go with --change" in run(comic, *coat, "--from", 2).output
    assert "no candidate 9" in run(comic, *coat, "--from", 9, "--change", "x").output


def test_a_server_short_of_memory_is_asked_once_more(comic, limn, monkeypatch):
    said = ["You ran out of memory on your GPU"]

    def ask(*args, **kwargs):
        if said:
            raise pictures.ProviderError(said.pop())
        return limn(*args, **kwargs)

    monkeypatch.setattr(pictures, "generate", ask)
    out = good(run(comic, "character", "ann", "--look", "coat", "--count", 1))
    assert "ran out of memory at" in out
    said += ["out of memory", "out of memory"]
    assert "out of memory" in run(comic, "panel", "hello", "--count", 1).output


# Things, and a person's own pictures


@pytest.fixture
def kettle(comic):
    folder = comic / "things/kettle"
    folder.mkdir(parents=True)
    (folder / "thing.yml").write_text("description: a dented tin kettle\nseed: 3\n")
    script = comic / "issues/one/script.yml"
    script.write_text(SCRIPT.replace("view: 3q}]", "view: 3q}], things: [kettle]"))
    return folder


def test_a_thing_is_drawn_once_then_shown_to_the_model_after_the_people(comic, limn, kettle):
    assert "no reference pictures" in run(comic, "panel", "hello", "--dry-run").output
    good(run(comic, "thing", "kettle", "--count", 1))
    call = limn.calls[-1]
    assert "One object alone" in call["prompt"] and "figure" not in call["prompt"]
    assert call["settings"]["size"] == [1024, 1024]
    good(run(comic, "thing", "kettle", "--pick", 1))

    good(run(comic, "character", "ann", "--look", "coat", "--count", 1))
    good(run(comic, "character", "ann", "--look", "coat", "--pick", 1))
    out = good(run(comic, "panel", "hello", "--count", 1))
    assert "kettle has only" not in out  # a thing needs no views
    call = limn.calls[-1]
    assert call["refs"][1] == (kettle / "base.png").read_bytes()
    assert (
        "ettle is the object in reference picture 2, unchanged: a dented tin kettle"
        in call["prompt"]
    )

    good(run(comic, "thing", "kettle", "--view", "top", "--count", 1))
    assert "straight above" in limn.calls[-1]["prompt"]
    assert "unknown view 'face'" in run(comic, "thing", "kettle", "--view", "face").output


def test_your_own_picture_is_used_without_its_hidden_details(comic, limn, kettle, tmp_path):
    photo = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # turned on its side
    exif[0x010F] = "A Camera"
    Image.new("RGB", (3000, 1500), "#aa3300").save(photo, exif=exif)
    good(run(comic, "thing", "kettle", "--upload", photo))
    assert limn.calls == []
    with Image.open(kettle / "base.png") as image:
        assert image.size == (768, 1536)
        assert not image.getexif()
    assert b"A Camera" not in (kettle / "base.png").read_bytes()
    assert not (kettle / "base.json").exists()

    # It can be changed like any other, and the views are made from it.
    good(run(comic, "thing", "kettle", "--view", "base", "--change", "cleaner", "--count", 1))
    good(run(comic, "thing", "kettle", "--view", "side", "--count", 1))
    good(run(comic, "panel", "hello", "--upload", photo))
    assert (comic / "issues/one/panels/hello.png").is_file()


def test_uploads_that_cannot_work_are_refused(comic, limn, kettle, tmp_path):
    words = tmp_path / "words.png"
    words.write_text("not a picture")
    assert "PNG or a JPEG" in run(comic, "thing", "kettle", "--upload", words).output
    assert "no picture" in run(comic, "thing", "kettle", "--upload", tmp_path / "x.png").output
    both = run(comic, "thing", "kettle", "--upload", words, "--pick", 1)
    assert "one of" in both.output
    assert not (kettle / "candidates").exists()


# Room on the server


def test_the_last_model_is_unloaded_before_another_and_never_before_the_first(
    comic, limn, monkeypatch
):
    freed = []
    monkeypatch.setattr(pictures, "_loaded", None)
    monkeypatch.setattr(pictures, "free_memory", lambda settings: freed.append(settings["model"]))
    for model, count in (("a", 0), ("a", 0), ("b", 1), ("a", 2)):
        good(run(comic, "character", "ann", "--look", "coat", "--model", model, "-c", 1))
        assert len(freed) == count


def test_memory_is_freed_before_asking_again(monkeypatch):
    asked, freed, said = [], [], []

    def generate(prompt, settings, refs=None):
        asked.append(prompt)
        if len(asked) == 1:
            raise pictures.ProviderError("ComfyUI ran Out of Memory")
        return ["picture"]

    def free(settings):
        freed.append(settings)
        raise pictures.ProviderError("no memory to free")

    monkeypatch.setattr(pictures, "generate", generate)
    monkeypatch.setattr(pictures, "free_memory", free)
    assert pictures._ask("x", {"provider": "gemini"}, None, said.append) == ["picture"]
    assert len(asked) == 2 and len(freed) == 1 and "out of memory" in said[0]
