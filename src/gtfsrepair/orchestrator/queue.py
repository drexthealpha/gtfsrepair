"""The box queue: 2 small slots, 1 large slot, overflow to runners, kill and resume."""

from __future__ import annotations

import logging
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field

from gtfsrepair.config import Settings
from gtfsrepair.errors import BadRequestError, GtfsRepairError
from gtfsrepair.orchestrator.dispatch import Dispatcher
from gtfsrepair.protocol import JobStatus
from gtfsrepair.store.db import Database

log = logging.getLogger(__name__)
SMALL_SLOTS = int(os.environ.get("GTFSREPAIR_WORKERS", "2"))
LARGE_SLOTS = 1
SMALL_BYTES = 40_000_000
BOX_BYTES = 320_000_000
TICK_S = 0.25
IDLE_S = 5.0
FOLD_S = 1.0
"""The write-ahead log is folded into the database at most once a second: a fold on every new
job made the store wait while jobs came in fast."""
# Anthropic's research lead prompt: never more than 20 subagents. Here: runners at once.
MAX_RUNNERS = 20
GONE = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})


def size_class(size: int) -> str:
    """Return small, large (the box's one large slot) or runner."""
    if size <= SMALL_BYTES:
        return "small"
    return "large" if size <= BOX_BYTES else "runner"


@dataclass
class Queue:
    """Starts workers for queued jobs. The database is the only owner of job state."""

    settings: Settings
    db: Database
    dispatcher: Dispatcher | None = None
    workers: dict[str, subprocess.Popen[bytes]] = field(default_factory=dict)
    stopping: threading.Event = field(default_factory=threading.Event)
    wake: threading.Event = field(default_factory=threading.Event)
    folded: float = float("-inf")

    def start(self) -> None:
        """Run the scheduler in the background; jobs left running by a restart start again."""
        if not self.db.broken:
            for job in self.db.jobs_with(JobStatus.RUNNING):
                if job["place"] == "box":
                    self.db.drop_lease(job["job_id"])
                    self.db.set_job(job["job_id"], status=JobStatus.QUEUED)
        threading.Thread(target=self._loop, daemon=True).start()

    def stop(self) -> None:
        """Stop the scheduler; running workers are left to finish or resume."""
        self.stopping.set()
        self.wake.set()

    def _loop(self) -> None:
        """Tick while workers run; when idle, wait for a new job or the idle limit."""
        while True:
            self.wake.wait(TICK_S if self.workers else IDLE_S)
            self.wake.clear()
            if self.stopping.is_set():
                return
            try:
                now = time.monotonic()
                if now - self.folded >= FOLD_S:
                    self.db.fold_log()
                    self.folded = now
                self.tick()
            except (GtfsRepairError, OSError, sqlite3.Error) as exc:
                log.warning("scheduler", extra={"error": str(exc)})

    def tick(self) -> None:
        """Reap finished workers and fill free slots."""
        for job_id, worker in list(self.workers.items()):
            if worker.poll() is None:
                continue
            del self.workers[job_id]
            if self.db.job(job_id)["status"] == JobStatus.RUNNING:
                self.db.drop_lease(job_id)
                self.db.set_job(job_id, status=JobStatus.KILLED)
                self.db.add_event(job_id, "worker", "Worker stopped. Finished steps are kept.")
        running = [self.db.job(job_id)["request"].get("size", "small") for job_id in self.workers]
        free = {
            "small": SMALL_SLOTS - running.count("small"),
            "large": min(LARGE_SLOTS, SMALL_SLOTS) - running.count("large"),
        }
        if max(free.values()) <= 0:
            self._overflow()
            return
        waiting = [job for job in self.db.jobs_with(JobStatus.QUEUED) if job["place"] == "box"]
        for job in waiting:
            size = job["request"].get("size", "small")
            size = size if size in free else "large"
            if free[size] > 0:
                free[size] -= 1
                self._spawn(job["job_id"])
        self._overflow()

    def _overflow(self) -> None:
        """Send waiting small jobs above the limit to runners."""
        if not self.settings.can_dispatch:
            return
        waiting = [
            job
            for job in self.db.jobs_with(JobStatus.QUEUED)
            if job["place"] == "box" and job["request"].get("size", "small") == "small"
        ]
        for job in waiting[self.settings.overflow :]:
            self.send_to_runner(job["job_id"])
        for job in self.db.jobs_with(JobStatus.QUEUED):
            if job["place"] == "runner" and self._busy_runners() < MAX_RUNNERS:
                self.send_to_runner(job["job_id"])

    def _busy_runners(self) -> int:
        return sum(job["place"] == "runner" for job in self.db.jobs_with(JobStatus.RUNNING))

    def _spawn(self, job_id: str) -> None:
        command = [sys.executable, "-m", "gtfsrepair.orchestrator.worker", job_id]
        self.workers[job_id] = subprocess.Popen(  # noqa: S603 - our own module
            command, start_new_session=True
        )
        self.db.set_job(job_id, status=JobStatus.RUNNING, pid=self.workers[job_id].pid)

    def send_to_runner(self, job_id: str) -> None:
        """Dispatch a job to a runner."""
        dispatcher = self._dispatcher()
        if self._busy_runners() >= MAX_RUNNERS:
            self.db.set_job(job_id, place="runner", status=JobStatus.QUEUED)
            self.db.add_event(job_id, "queue", "All 20 runners are busy; waiting for one.")
            return
        self.db.set_job(
            job_id, place="runner", status=JobStatus.RUNNING, dispatched_at=time.time(), run_id=""
        )
        self.db.add_event(job_id, "queue", "Sent to a GitHub runner; it starts in about a minute.")
        dispatcher.start(job_id)

    def _dispatcher(self) -> Dispatcher:
        if self.dispatcher is None:
            if not self.settings.can_dispatch:
                detail = "this host cannot start runners"
                raise BadRequestError(detail)
            self.dispatcher = Dispatcher(self.settings.repo, self.settings.dispatch_token)
        return self.dispatcher

    def kill(self, job_id: str) -> None:
        """Kill a worker: SIGKILL on the box, cancel on a runner. Checkpoints stay."""
        job = self.db.job(job_id)
        if job["status"] not in GONE:
            detail = "the job is not running"
            raise BadRequestError(detail)
        if job["place"] == "runner":
            run = job["run_id"] or self._dispatcher().find_run(job_id)
            if run:
                self._dispatcher().cancel(run)
        else:
            self._kill_process(job_id, int(job["pid"]))
        self.db.drop_lease(job_id)
        self.db.set_job(job_id, status=JobStatus.KILLED)
        done = len(self.db.checkpoints(job_id))
        self.db.add_event(job_id, "worker", f"Worker killed. {done} finished steps are kept.")

    def _kill_process(self, job_id: str, pid: int) -> None:
        worker = self.workers.pop(job_id, None)
        if worker is None or worker.poll() is not None:
            return
        if sys.platform == "win32":
            worker.kill()
        else:
            os.killpg(pid, signal.SIGKILL)
        worker.wait(timeout=10)

    def resume(self, job_id: str) -> None:
        """Start a new worker from the last good checkpoint."""
        job = self.db.job(job_id)
        if job["status"] not in {JobStatus.KILLED, JobStatus.FAILED}:
            detail = "the job is not stopped"
            raise BadRequestError(detail)
        self.db.add_event(job_id, "worker", "Resumed from the last finished step.")
        if job["place"] == "runner":
            self.send_to_runner(job_id)
        else:
            self.db.set_job(job_id, status=JobStatus.QUEUED)
