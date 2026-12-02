"""A cancelled runner resumes: the new runner downloads the last good blobs from the box."""

import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.api.app import Service, make_app
from gtfsrepair.config import Settings
from gtfsrepair.orchestrator.checkpoint import NodeRunner
from gtfsrepair.orchestrator.graph import Graph, JobInput
from gtfsrepair.orchestrator.remote import SIGNATURE_HEADER, HttpLedger, sign
from gtfsrepair.protocol import Checkpoint, JobStatus
from gtfsrepair.store.blobs import BlobStore
from tests.feeds import BROKEN, make_feed

SECRET = "test-secret"  # noqa: S105 - a test value
JOB = "j_runner"


def settings(root: Path) -> Settings:
    return Settings(root / "box", "", SECRET, "http://testserver", "o/r", 4, "dev", "local")


class Box:
    """The box, served in this process."""

    def __init__(self, root: Path) -> None:
        self.app = make_app(settings(root))
        self.service: Service = self.app.state.service
        self.client = TestClient(self.app)
        self.service.db.add_job(JOB, "owner", {}, place="runner")
        self.service.db.set_job(JOB, dispatched_at=time.time(), status=JobStatus.RUNNING)

    def ledger(self, blobs: BlobStore, secret: str = SECRET) -> HttpLedger:
        client: Any = self.client
        return HttpLedger("http://testserver", secret, JOB, blobs, client)


class CancelledError(Exception):
    """Stands in for a cancelled run."""


def runner(box: Box, disk: Path, feed: Path, stop_after: str = "") -> Graph:
    """Build a runner with its own empty disk."""
    blobs = BlobStore(disk / "blobs")
    nodes = NodeRunner(JOB, box.ledger(blobs), blobs)

    def after(number: int, node: str) -> None:
        if node == stop_after:
            raise CancelledError(number, node)

    nodes.after_node = after
    return Graph(JobInput(JOB, upload_sha256=blobs.put(feed)), nodes, blobs, NoKeyChooser())


def test_a_new_runner_skips_finished_nodes(tmp_path: Path) -> None:
    box = Box(tmp_path)
    feed = make_feed(tmp_path / "feed.zip", **BROKEN)
    first = runner(box, tmp_path / "disk1", feed, "early repair(duplicates)")
    with pytest.raises(CancelledError):
        first.run()
    second = runner(box, tmp_path / "disk2", feed)
    result = second.run()
    assert second.nodes.skipped == first.nodes.ran
    assert "revalidate" in second.nodes.ran
    assert result.verdict == "repaired"
    trace = box.client.get(f"/api/jobs/{JOB}/trace").json()
    assert [row["node"] for row in trace["nodes"]].count("early repair(duplicates)") == 1


def signed(box: Box, job_id: str, secret: str = SECRET) -> dict[str, str]:
    """Shake hands for one job and return the signed header."""
    nonce = box.client.post(f"/internal/jobs/{job_id}/hello").json()["nonce"]
    return {SIGNATURE_HEADER: sign(secret, job_id, nonce)}


def test_a_call_before_the_handshake_is_refused(tmp_path: Path) -> None:
    box = Box(tmp_path)
    guess = {SIGNATURE_HEADER: sign(SECRET, JOB, "")}
    assert box.client.post(f"/internal/jobs/{JOB}/claim", headers=guess).status_code == 401
    assert box.client.post(f"/internal/jobs/{JOB}/claim").status_code == 401


def test_the_signature_opens_one_job_only(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.service.db.add_job("j_other", "owner", {}, place="runner")
    good = signed(box, JOB)
    signed(box, "j_other")
    assert box.client.post(f"/internal/jobs/{JOB}/claim", headers=good).status_code == 200
    assert box.client.post("/internal/jobs/j_other/claim", headers=good).status_code == 401
    wrong = signed(box, JOB, "other-secret")
    assert box.client.post(f"/internal/jobs/{JOB}/claim", headers=wrong).status_code == 401


def test_the_challenge_ends_with_the_job(tmp_path: Path) -> None:
    box = Box(tmp_path)
    good = signed(box, JOB)
    box.ledger(BlobStore(tmp_path / "disk")).finish(JobStatus.DONE, {"verdict": "repaired"})
    assert box.client.post(f"/internal/jobs/{JOB}/claim", headers=good).status_code == 401
    assert box.client.post(f"/internal/jobs/{JOB}/hello").status_code == 401


def test_a_blob_must_match_its_hash(tmp_path: Path) -> None:
    box = Box(tmp_path)
    good = signed(box, JOB)
    url = f"/internal/jobs/{JOB}/blobs/{'0' * 64}"
    assert box.client.put(url, content=b"other", headers=good).status_code == 400


def test_a_posted_checkpoint_replays_as_a_no_op(tmp_path: Path) -> None:
    box = Box(tmp_path)
    ledger = box.ledger(BlobStore(tmp_path / "disk"))
    point = Checkpoint(
        job_id=JOB, round=0, node="fetch", inputs_sha256="a", output_sha256="b", ms=1
    )
    assert ledger.save(point)
    assert not ledger.save(point)


def test_finish_stores_the_result(tmp_path: Path) -> None:
    box = Box(tmp_path)
    box.ledger(BlobStore(tmp_path / "disk")).finish(JobStatus.DONE, {"verdict": "repaired"})
    job = box.service.db.job(JOB)
    assert (job["status"], job["result"]["verdict"]) == ("done", "repaired")
