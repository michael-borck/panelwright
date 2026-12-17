"""So that `python -m panelwright` works, which is how the desktop app starts it."""

from .cli import app

app(prog_name="panelwright")
