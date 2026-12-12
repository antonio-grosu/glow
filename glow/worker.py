"""The editing worker (glow/api.py): one clip at a time, in a thread of its own, from two lanes (BE-09's priority lane).

A queued clip is in the priority lane when its fan's lane is open (users.priority_until is ahead) at the moment the
worker picks its next clip: a fan who unlocks the lane while their clip waits jumps ahead, and one whose lane closed
does not. perks.next_job() picks: priority first, but never two priority clips in a row while a normal one waits, so
at least every second clip started is a normal one and nobody waits forever. In each lane, first come, first served.
"""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence

from glow import perks

logger = logging.getLogger("uvicorn.error").getChild("glow.worker")   # shown in the server's output


class Worker:
    """Runs `run(job)` for one job at a time, in submit order within each lane. `with_priority(jobs)` says which of
    the waiting jobs are in the priority lane now; if it fails, every job counts as normal."""

    def __init__(self, run: Callable[[str], None], with_priority: Callable[[Sequence[str]], set[str]]):
        self._run = run
        self._with_priority = with_priority
        self._waiting: list[str] = []
        self._running: str | None = None
        self._last_lane: str | None = None
        self._changed = threading.Condition()
        self._thread: threading.Thread | None = None
        self._stopping = False

    def submit(self, job: str) -> None:
        """Queue a job; the worker thread starts on the first one."""
        with self._changed:
            self._waiting.append(job)
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, name="glow-worker", daemon=True)
                self._thread.start()
            self._changed.notify_all()

    def waiting(self) -> list[str]:
        """The jobs not started yet, in the order they arrived."""
        with self._changed:
            return list(self._waiting)

    def wait_idle(self, timeout_s: float) -> bool:
        """Wait until nothing is waiting or running; False if that took longer than `timeout_s`."""
        with self._changed:
            return self._changed.wait_for(lambda: not self._waiting and self._running is None, timeout_s)

    def stop(self, timeout_s: float = 10) -> None:
        """End the worker thread once the job it is running is done; jobs still waiting are not started (the tests)."""
        with self._changed:
            self._stopping = True
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join(timeout_s)

    def _priority(self, jobs: list[str]) -> set[str]:
        try:
            return self._with_priority(jobs)
        except Exception:
            logger.exception("could not read the priority lane: every queued clip counts as normal")
            return set()

    def _next(self) -> str | None:
        """Wait for a job, then take the one perks.next_job() picks from the two lanes; None once stopped."""
        with self._changed:
            self._changed.wait_for(lambda: self._waiting or self._stopping)
            if self._stopping:
                return None
            jobs = list(self._waiting)
        fast = self._priority(jobs)          # the database is read outside the lock: submit() never waits for it
        with self._changed:
            priority = [job for job in jobs if job in fast]
            normal = [job for job in jobs if job not in fast]
            job, lane = perks.next_job(priority, normal, self._last_lane)
            self._waiting.remove(job)        # jobs that arrived meanwhile wait for the next pick
            self._running, self._last_lane = job, lane
        if lane == perks.PRIORITY:
            logger.info("%s starts in the priority lane (%d normal waiting)", job, len(normal))
        return job

    def _loop(self) -> None:
        while (job := self._next()) is not None:
            try:
                self._run(job)
            except Exception:
                logger.exception("the worker crashed on %s", job)
            finally:
                with self._changed:
                    self._running = None
                    self._changed.notify_all()
