"""One worker process for one job: python -m gtfsrepair.orchestrator.worker <job_id>.

On the box it reads and writes SQLite. On a runner it talks to the box over HTTP. Either way it
starts from the last good checkpoint.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import time
import uuid
from pathlib import Path

from gtfsrepair.agent.factory import make_chooser
from gtfsrepair.config import Settings
from gtfsrepair.errors import GtfsRepairError, JobKilledError, ValidatorOutOfMemoryError
from gtfsrepair.jsonlog import setup_logging
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeRunner
from gtfsrepair.orchestrator.graph import Graph, JobInput
from gtfsrepair.orchestrator.queue import Queue
from gtfsrepair.orchestrator.remote import HttpLedger
from gtfsrepair.protocol import JobStatus
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database

log = logging.getLogger(__name__)
LEASE_S = 60.0
KILLED_EXIT = 137


def keep_lease(db: Database, job_id: str, owner: str, stop: threading.Event) -> None:
    """Renew the lease until the worker ends."""
    while not stop.wait(LEASE_S / 3):
        db.take_lease(job_id, owner, LEASE_S)
    db.close()


def kill_after(nodes: NodeRunner) -> None:
    """Fault switch kill_mid_job: stop this process after the first repair node of round 1,
    found early or in the rounds."""

    def after(number: int, node: str) -> None:
        if number == 1 and node.startswith(("repair(", "early repair(")):
            changes = "finished steps are kept; press Resume"
            nodes.say(node, f"Worker stopped at round {number}, node {node}; {changes}")
            os._exit(KILLED_EXIT)

    nodes.after_node = after


def run_box_job(job_id: str, settings: Settings) -> int:
    """Run a job from the local database."""
    db = Database(settings.data / "gtfsrepair.db")
    blobs = BlobStore(settings.data / "blobs")
    job = db.job(job_id)
    owner = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    if not db.take_lease(job_id, owner, LEASE_S):
        return 1
    stop = threading.Event()
    renew = threading.Thread(target=keep_lease, args=(db, job_id, owner, stop), daemon=True)
    renew.start()
    db.set_job(job_id, status=JobStatus.RUNNING, pid=os.getpid())
    nodes = NodeRunner(job_id, LocalLedger(db, blobs), blobs)
    nodes.owns_job = lambda: db.lease_owner(job_id) == owner
    request = job["request"]
    resumed = bool(db.checkpoints(job_id))
    if request.get("fault") == "kill_mid_job" and not resumed:
        kill_after(nodes)
    start = JobInput(
        job_id,
        feed_url=request.get("feed_url", ""),
        upload_sha256=request.get("upload", ""),
        sha256=request.get("sha256", ""),
    )
    graph = Graph(start, nodes, blobs, make_chooser(db, request.get("fault", "")))
    try:
        result = graph.run()
        done = result.model_dump() | {"files": graph.delivered}
        db.set_job(job_id, status=JobStatus.DONE, result=json.dumps(done))
        texts = graph.explain()
        db.set_job(job_id, result=json.dumps(done | {"explanations": texts}))
    except GtfsRepairError as exc:
        log.warning("job failed", extra={"job_id": job_id, "code": exc.code})
        db.add_event(job_id, "error", exc.user_message)
        db.set_job(job_id, status=JobStatus.FAILED, result=json.dumps(exc.as_dict()))
        if isinstance(exc, ValidatorOutOfMemoryError) and settings.can_dispatch:
            Queue(settings, db).send_to_runner(job_id)
    finally:
        stop.set()
        db.drop_lease(job_id, owner)
    return 0


def run_remote_job(job_id: str, settings: Settings) -> int:
    """Run a job on a runner; the box owns its state."""
    blobs = BlobStore(settings.data / "blobs")
    ledger = HttpLedger(settings.public_url, settings.worker_secret, job_id, blobs)
    db = Database(settings.data / "runner.db")
    job = ledger.claim()
    nodes = NodeRunner(job_id, ledger, blobs)
    request = job["request"]
    start = JobInput(
        job_id,
        feed_url=request.get("feed_url", ""),
        upload_sha256=request.get("upload", ""),
        sha256=request.get("sha256", ""),
    )
    if start.upload_sha256:
        ledger.fetch_blob(start.upload_sha256)
    graph = Graph(start, nodes, blobs, make_chooser(db, request.get("fault", "")))
    try:
        result = graph.run()
        done = result.model_dump() | {"files": graph.delivered}
        for digest in graph.delivered.values():
            ledger.send_blob(digest)
        ledger.finish(JobStatus.DONE, done)
        ledger.finish(JobStatus.DONE, done | {"explanations": graph.explain()})
    except GtfsRepairError as exc:
        ledger.event(job_id, "error", exc.user_message)
        ledger.finish(JobStatus.FAILED, exc.as_dict())
    return 0


def main() -> int:
    """Run the job named on the command line."""
    setup_logging()
    settings = Settings.from_env()
    job_id = sys.argv[1]
    started = time.monotonic()
    try:
        if "--remote" in sys.argv:
            return run_remote_job(job_id, settings)
        return run_box_job(job_id, settings)
    except JobKilledError:
        return KILLED_EXIT
    finally:
        log.info("worker ended", extra={"job_id": job_id, "s": round(time.monotonic() - started)})


def data_folder() -> Path:
    """Return the data folder of this host."""
    return Settings.from_env().data


if __name__ == "__main__":
    sys.exit(main())
