"""Per-user limits: 1 running job and a few jobs per day, and a small count of other actions."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field

from gtfsrepair.errors import TooManyJobsError
from gtfsrepair.protocol import JobStatus
from gtfsrepair.store.db import Database

DAY_S = 86_400
ACTIONS_PER_MINUTE = 30
ACTIVE = frozenset({JobStatus.QUEUED, JobStatus.RUNNING})


def check_jobs(db: Database, owner: str, per_day: int) -> None:
    """Refuse a job over the limits of one user."""
    jobs = db.jobs_by(owner, time.time() - DAY_S)
    if len(jobs) >= per_day or any(job["status"] in ACTIVE for job in jobs):
        raise TooManyJobsError(owner)


@dataclass
class ActionLimit:
    """Counts kill, resume, verify and feedback per user and minute."""

    seen: dict[str, deque[float]] = field(default_factory=dict)

    def check(self, owner: str) -> None:
        """Refuse an action over the limit."""
        now = time.monotonic()
        times = self.seen.setdefault(owner, deque())
        while times and now - times[0] > 60:
            times.popleft()
        if len(times) >= ACTIONS_PER_MINUTE:
            raise TooManyJobsError(owner)
        times.append(now)
