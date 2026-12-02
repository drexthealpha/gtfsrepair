"""Every setting of a host, read once from the environment."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ENV: dict[str, str] = {
    "ANTHROPIC_API_KEY": "read only by the Anthropic SDK; without it choices go to the agency",
    "CLAUDE_MONTHLY_CAP_USD": "dollars per month; calls stop at 90% of it; unset refuses all calls",
    "CLAUDE_DAILY_CAP_USD": "dollars per day; unset refuses all calls",
    "CLAUDE_CAP_SHARES": "number of parallel runners that split the two caps; default 1",
    "GITHUB_DISPATCH_TOKEN": "fine-grained token with Actions write, to start runners",
    "WORKER_SECRET": "secret shared by the box and the runners, to sign each job's challenge",
    "AGENT37_PUBLIC_URL": "public address of the live app, given to runners",
    "GTFSREPAIR_REPO": "owner/name of the repository whose runners take large jobs",
    "GTFSREPAIR_DATA": "folder for the database and the blobs; default data",
    "GTFSREPAIR_JAR": "path of the validator JAR; default ~/.cache/gtfsrepair/validator.jar",
    "GTFSREPAIR_HEAP": "validator heap of a large worker, such as 10g on a runner",
    "GTFSREPAIR_OVERFLOW": "waiting small jobs kept on the box; default 0: a job with no free slot "
    "goes to a runner",
    "GTFSREPAIR_CASSETTES": "folder that records each Claude reply; a recorded one is replayed",
    "GTFSREPAIR_WORKERS": "small jobs that run at once on this host; default 2; 0 queues jobs "
    "without running them, as in a load test of job intake",
    "GTFSREPAIR_ALLOW_PRIVATE": "1 allows feed addresses on private networks, for tests",
    "GTFSREPAIR_COMMIT": "commit shown in the footer",
    "GTFSREPAIR_IMAGE": "template revision and image digest shown in the footer",
}


@dataclass(frozen=True)
class Settings:
    """The settings the app itself uses."""

    data: Path
    dispatch_token: str
    worker_secret: str
    public_url: str
    repo: str
    overflow: int
    commit: str
    image: str

    @classmethod
    def from_env(cls) -> Settings:
        """Read the environment."""
        get = os.environ.get
        return cls(
            data=Path(get("GTFSREPAIR_DATA") or "data"),
            dispatch_token=get("GITHUB_DISPATCH_TOKEN") or "",
            worker_secret=get("WORKER_SECRET") or "",
            public_url=(get("AGENT37_PUBLIC_URL") or "").rstrip("/"),
            repo=get("GTFSREPAIR_REPO") or "drexthealpha/gtfsrepair",
            overflow=int(get("GTFSREPAIR_OVERFLOW") or 0),
            commit=get("GTFSREPAIR_COMMIT") or "dev",
            image=get("GTFSREPAIR_IMAGE") or "local",
        )

    @property
    def can_dispatch(self) -> bool:
        """Return True when this host may start runners."""
        return bool(self.dispatch_token and self.worker_secret and self.public_url)
