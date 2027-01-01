"""Suggestions for a script that is correct but could work better.

These are plain rules, not a model's opinion, so they are quick, private and the same every time.
They can be wrong. Nothing here stops a page being built.
"""

from __future__ import annotations

import re

from .characters import BASE, load_look
from .checks import ComicError
from .model import Panel, Script
from .pictures import MOST_REFS
from .project import Project
from .script import BACK

SHORT = 10  # words in a scene
WORDY = 40  # words in a panel's captions and balloons together


def _found(pattern: str, text: str) -> str | None:
    match = re.search(rf"\b(?:{pattern})\b", text, re.IGNORECASE)
    return match.group(0) if match else None


def scene_advice(panel: Panel) -> list[str]:
    """What an image model would make of the scene, given that it sees nothing else."""
    if panel.picture:
        return []
    scene = panel.scene
    if not scene:
        return ["has no scene, so no picture can be asked for"]
    advice = []
    count = len(scene.split())
    if count < SHORT:
        advice.append(
            f"the scene is only {count} words. The image model sees this scene and no other, so "
            "say where it is, the light, and how near we are"
        )
    if (
        said := _found("same (?:view|place|room|scene)|as before|still there", scene)
    ) and not panel.refs:
        advice.append(f"says '{said}', but has no `refs` to show the model which")
    if (said := _found("she|he|her|his|him|they|their", scene)) and not panel.characters:
        advice.append(f"says '{said}', but lists no character")
    if said := _found(
        r"the game(?:'s)?|title screen|the reader|page \d+|panel \d+|captions?", scene
    ):
        advice.append(f"says '{said}', which the model has not seen. Describe what it looks like")
    if said := _found(r"and then|then|a moment later|afterwards", scene):
        advice.append(f"says '{said}'. One picture holds one moment, so choose which")
    if said := _found("no|not|nothing|nobody|without|never|empty of", scene):
        advice.append(
            f"says '{said}'. Models often draw a thing because it was named, so say what is there "
            "instead, or put it under `negative` in style.yml"
        )
    if said := _found("round (?:room|kitchen|cabin|chamber|hall|tower room)", scene):
        advice.append(
            f"says '{said}'. Models may put the whole picture in a round frame, so describe the "
            "wall instead: 'a curved stone wall behind'"
        )
    if said := _found("that (?:says|reads)|saying|lettered|the words?|written on it", scene):
        advice.append(f"says '{said}'. Models cannot spell, so put the words in a caption")
    return advice


def script_advice(script: Script, project: Project) -> list[str]:
    advice = []
    unnamed, looks = [], {}
    for page in script.book:
        for panel in page.panels():
            if page.number == BACK and not panel.scene:
                continue  # a back page may have words alone
            advice += [f"{panel.id}: {a}" for a in scene_advice(panel)]
            spoken = sum(len(w.text.split()) for w in panel.words if w.kind != "effect")
            if spoken > WORDY:
                advice.append(f"{panel.id}: {spoken} words to read. Could some go?")
            if panel.id == panel.position and not panel.picture and not page.matter:
                unnamed.append(panel.id)
            for kind, cast in (("character", panel.characters), ("thing", panel.things)):
                for c in cast:
                    looks.setdefault((kind, c.name, c.look), panel.id)
            wanted = len(panel.characters) + len(panel.things) + len(panel.refs)
            if wanted > MOST_REFS:
                advice.append(
                    f"{panel.id}: wants {wanted} reference pictures, and {MOST_REFS} is the most"
                )
    for (kind, name, look), first in looks.items():
        try:
            who = load_look(project.root, name, look, kind)
        except ComicError as e:
            advice.append(f"{first}: {e}")
            continue
        best = who.best(None)
        if best is None:
            advice.append(f"{who.label}: no reference pictures yet. Make them with `{kind}`")
        elif best[0] == BASE and kind == "character":
            advice.append(f"{who.label}: only a base picture. Make a view, such as --view 3q")
    if unnamed:
        advice.append(
            f"{len(unnamed)} panels have no name, so adding a panel could move their pictures: "
            + ", ".join(unnamed)
        )
    if len(script.book) % 4:
        covers = " with the cover and the back" if script.cover and script.back else ""
        advice.append(
            f"{len(script.book)} pages{covers}. A folded booklet's pages come in fours, so the rest are blank"
        )
    return advice
