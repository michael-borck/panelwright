"""Making pictures one job at a time, so that a person can carry on while the server works."""

from __future__ import annotations

import itertools
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import pictures
from .checks import ComicError

KEPT = 30  # finished jobs to remember


@dataclass
class Job:
    id: int
    slot: str  # which picture it is for
    label: str
    model: str
    count: int
    state: str = "waiting"  # working, done, failed or stopped
    made: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    error: str = ""


class Queue:
    def __init__(self, root: Path):
        self.root = root
        self._jobs: list[Job] = []
        self._work: dict[int, tuple[Callable[[], dict], Path, float | None]] = {}
        self._ids = itertools.count(1)
        self._changed = threading.Condition()
        self._model: str | None = None
        self._worker: threading.Thread | None = None

    def add(
        self,
        slot: str,
        label: str,
        recipe: Callable[[], dict],
        count: int,
        folder: Path,
        timeout: float | None = None,
    ) -> Job:
        """`recipe` is called now, to report a mistake at once, and again when its turn comes,
        as a reference may have been replaced while it waited."""
        wanted = recipe()
        with self._changed:
            job = Job(next(self._ids), slot, label, str(wanted["model"]), count)
            self._jobs.append(job)
            self._work[job.id] = (recipe, folder, timeout)
            if self._worker is None:
                self._worker = threading.Thread(target=self._run, daemon=True)
                self._worker.start()
            self._changed.notify_all()
        return job

    def list(self) -> list[dict]:
        with self._changed:
            return [asdict(job) for job in self._jobs]

    def stop(self, number: int) -> None:
        """A picture the server has begun is still kept when it arrives."""
        with self._changed:
            for job in self._jobs:
                if job.id == number and job.state in ("waiting", "working"):
                    job.state = "stopped"

    def _next(self) -> Job:
        """The oldest job for the model already loaded, as changing models takes minutes."""
        with self._changed:
            while True:
                waiting = [j for j in self._jobs if j.state == "waiting"]
                if waiting:
                    job = next((j for j in waiting if j.model == self._model), waiting[0])
                    job.state, self._model = "working", job.model
                    return job
                self._changed.wait()

    def _run(self) -> None:
        while True:
            job = self._next()
            recipe, folder, timeout = self._work.pop(job.id)
            try:
                made = pictures.make(
                    recipe(), job.count, self.root, folder, timeout, job.notes.append
                )
                for number in made:
                    job.made.append(number)
                    if job.state == "stopped":
                        break
            except ComicError as e:
                job.error = str(e)
            except Exception as e:  # one bad job must not end the queue
                job.error = f"something went wrong: {e!r}"
            with self._changed:
                if job.error:
                    job.state = "failed"
                elif job.state == "working":
                    job.state = "done"
                over = [j for j in self._jobs if j.state not in ("waiting", "working")]
                for old in over[:-KEPT]:
                    self._jobs.remove(old)
                    self._work.pop(old.id, None)
