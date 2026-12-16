import pytest
from typer.testing import CliRunner

from panelwright.advice import scene_advice
from panelwright.cli import app
from panelwright.model import Character, Panel
from panelwright.project import create_project

PLACE = "a narrow ship's corridor deep underwater, rusted walls, shafts of pale blue light, "


@pytest.mark.parametrize(
    ("scene", "said"),
    [
        ("the jellyfish in the way", "only 5 words"),
        (PLACE + "the same view as a moment ago", "refs"),
        (PLACE + "her hand on the rail", "no character"),
        (PLACE + "as on the game's title screen", "has not seen"),
        (PLACE + "a diver raises a lamp, then lowers it", "one moment"),
        (PLACE + "a hole with nothing in it", "named"),
        (PLACE + "a door with a sign that says KEEP OUT", "spell"),
        (PLACE + "a small round room with a lamp", "curved"),
        ("", "no scene"),
    ],
)
def test_weak_scenes_get_a_suggestion(scene, said):
    advice = scene_advice(Panel(scene=scene))
    assert len(advice) == 1 and said in advice[0].replace("One moment", "one moment")


def test_good_scenes_get_none():
    assert scene_advice(Panel(scene=PLACE + "a pale jellyfish hanging in the middle")) == []
    diver = [Character("ann")]
    assert scene_advice(Panel(scene=PLACE + "she lifts a lamp", characters=diver)) == []
    assert scene_advice(Panel(picture="map.png")) == []


def test_check_changes_nothing_and_succeeds(tmp_path):
    root = tmp_path / "comics"
    create_project(root, "a5", "one")
    before = sorted(p for p in root.rglob("*"))
    result = CliRunner().invoke(app, ["check", "--project", str(root)])
    assert result.exit_code == 0 and "no name" in result.output and "in fours" in result.output
    assert sorted(p for p in root.rglob("*")) == before
