"""Adding a second look moves pictures and changes several files. It is cut off here at every step
in turn, and the comic has to come out as it was before, or finished."""

import json
import os
from pathlib import Path

import pytest
from test_pictures import comic, png, run  # noqa: F401  (comic is a fixture)

from panelwright import unfinished
from panelwright.characters import add_look
from panelwright.checks import ComicError
from panelwright.project import Project
from panelwright.serve import create_app

SHELF = "things/shelf"
RECORD = {
    "prompt": "", "negative": "", "provider": "", "model": "", "size": [], "seed": 1,
    "settings": {}, "refs": [{"path": f"{SHELF}/base.png", "sha256": ""}],
}  # fmt: skip


class Cut(BaseException):
    """The power going, or the drive coming loose."""


@pytest.fixture
def shelf(comic):  # noqa: F811
    folder = comic / SHELF
    for made in ("candidates/base", "candidates/side"):
        (folder / made).mkdir(parents=True)
    (folder / "thing.yml").write_text("# mine\ndescription: a pine bookshelf\nseed: 3\n")
    for name in ("base", "ref_side", "candidates/base/1", "candidates/side/1"):
        (folder / f"{name}.png").write_bytes(png())
        (folder / f"{name}.json").write_text(json.dumps(RECORD))
    script = "pages:\n  - layout: splash\n    panels:\n      - {scene: a room, things: [shelf]}\n"
    for issue in ("one", "two"):
        (comic / "issues" / issue / "panels").mkdir(parents=True, exist_ok=True)
        (comic / "issues" / issue / "script.yml").write_text(script)
        (comic / "issues" / issue / "panels/p01-01.json").write_text(json.dumps(RECORD))
    return comic


def tree(root):
    """Everything there is. Folders too, as an empty one left behind would stop another try."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
        for p in root.rglob("*")
        if not p.name.startswith("._")
    }


def add(root):
    add_look(root, "thing", "shelf", "in-pieces", "a heap of planks", first="finished")


def break_at(monkeypatch, step, error):
    """Have the change to the disk numbered `step` fail, and a file being written be left short."""
    count = [0]

    def due():
        count[0] += 1
        return count[0] == step

    def breaking(real):
        def broken(*args, **kwargs):
            if due():
                raise error
            return real(*args, **kwargs)

        return broken

    write = Path.write_text

    def broken_write(self, text, *args, **kwargs):
        if due():
            write(self, text[: len(text) // 2], *args, **kwargs)
            raise error
        return write(self, text, *args, **kwargs)

    for name in ("rename", "replace", "mkdir", "unlink"):
        monkeypatch.setattr(Path, name, breaking(getattr(Path, name)))
    monkeypatch.setattr(os, "replace", breaking(os.replace))
    monkeypatch.setattr(Path, "write_text", broken_write)


def nothing_left_running(patch):
    """So that nothing undoes the change at once, as after a crash."""
    real = unfinished.put_right
    patch.setattr(unfinished, "put_right", lambda root, keep=True: keep and real(root, keep))


def every_step(shelf, monkeypatch, error, after):
    before = tree(shelf)
    for step in range(1, 200):
        with monkeypatch.context() as patch:
            break_at(patch, step, error)
            if isinstance(error, Cut):
                nothing_left_running(patch)
            try:
                add(shelf)
            except (ComicError, Cut):
                pass
            else:
                return step
        after()
        now = tree(shelf)
        if now != before:  # cut off after the last of it, so it is finished
            assert (shelf / SHELF / "finished/base.png").is_file()
            assert unfinished.FOLDER not in now
            return step
    raise AssertionError("it never finished")


def test_a_look_that_cannot_be_added_changes_nothing(shelf, monkeypatch):
    assert every_step(shelf, monkeypatch, OSError("no room"), lambda: None) > 20


def test_a_look_cut_off_is_undone_when_the_comic_is_opened(shelf, monkeypatch):
    def reopen():
        create_app(Project(shelf))
        for kept in (shelf / "earlier").rglob("*.yml"):
            kept.unlink()
        for folder in sorted((shelf / "earlier").rglob("*"), reverse=True):
            folder.rmdir()
        if (shelf / "earlier").is_dir():
            (shelf / "earlier").rmdir()

    assert every_step(shelf, monkeypatch, Cut(), reopen) > 20


def cut_off(shelf, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr("panelwright.characters.name_look", lambda *a: (_ for _ in ()).throw(Cut()))
        nothing_left_running(patch)
        with pytest.raises(Cut):
            add(shelf)
    assert unfinished.is_unfinished(shelf)


def test_the_commands_wait_for_it_to_be_undone(shelf, monkeypatch):
    cut_off(shelf, monkeypatch)
    said = run(shelf, "check", "one")
    assert said.exit_code == 1 and "has not finished" in said.output
    create_app(Project(shelf))
    assert run(shelf, "check", "one").exit_code == 0


def test_words_typed_since_it_was_cut_off_are_kept(shelf, monkeypatch):
    before = tree(shelf)
    cut_off(shelf, monkeypatch)
    script = shelf / "issues/one/script.yml"
    typed = script.read_text().replace("a room", "a room of my own")
    script.write_text(typed)
    unfinished.put_right(shelf)
    after = tree(shelf)
    kept = {k: v for k, v in after.items() if k.startswith("earlier/") and v is not None}
    assert script.name in {Path(k).name for k in kept}
    assert typed in [v.decode().replace("\r\n", "\n") for v in kept.values()]
    assert {k: v for k, v in after.items() if not k.startswith("earlier")} == before


def test_a_picture_in_the_way_is_not_written_over(shelf):
    (shelf / SHELF / "finished").mkdir()
    (shelf / SHELF / "finished/base.png").write_bytes(b"mine")
    before = tree(shelf)
    with pytest.raises(ComicError, match="already something"):
        add(shelf)
    assert tree(shelf) == before


@pytest.mark.parametrize("key", ["moves", "changed", "made"])
def test_a_plan_cannot_reach_outside_the_comic(shelf, key):
    outside = shelf.parent / "secret.txt"
    outside.write_text("mine")
    name = "../secret.txt"
    plan = {"moves": [], "changed": [], "made": []}
    plan[key] = [["issues/taken.txt", name]] if key == "moves" else [name]
    (shelf / unfinished.FOLDER).mkdir()
    (shelf / unfinished.FOLDER / "0.was").write_text("theirs")
    (shelf / unfinished.FOLDER / unfinished.PLAN).write_text(json.dumps(plan))
    with pytest.raises(ComicError, match="cannot be read"):
        create_app(Project(shelf))
    assert outside.read_text() == "mine" and not (shelf / "issues/taken.txt").exists()
