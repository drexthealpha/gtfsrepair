"""One real job, run once, that many tests look at. It runs the real validator JAR."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeRunner, Usage
from gtfsrepair.orchestrator.graph import Chooser, Graph, JobInput
from gtfsrepair.orchestrator.refine import Answer
from gtfsrepair.protocol import JobResult
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from tests.feeds import BROKEN, OVERLAP, make_feed


class FirstChooser(NoKeyChooser):
    """Stands in for Claude: always picks candidate 0."""

    def choose(self, case: dict[str, Any], job_id: str) -> tuple[Answer, Usage]:
        del case, job_id
        return Answer(0, "first", "high", "test-model"), Usage("test-model", 10, 0.0, "req_1")


@dataclass
class Job:
    """A finished job and its files."""

    graph: Graph
    result: JobResult
    folder: Path
    db: Database


def run_job(root: Path, feed: Path, chooser: Chooser | None = None, job_id: str = "j_test") -> Job:
    """Run a job the way the command line does."""
    blobs = BlobStore(root / "blobs")
    db = Database(root / "test.db")
    nodes = NodeRunner(job_id, LocalLedger(db, blobs), blobs)
    db.take_lease(job_id, "test", 600)
    nodes.owns_job = lambda: db.lease_owner(job_id) == "test"
    job = JobInput(job_id, upload_sha256=blobs.put(feed))
    graph = Graph(job, nodes, blobs, chooser or NoKeyChooser())
    result = graph.run()
    folder = root / "files"
    folder.mkdir(exist_ok=True)
    for name, digest in graph.delivered.items():
        shutil.copyfile(blobs.path(digest), folder / name)
    return Job(graph, result, folder, db)


@pytest.fixture(scope="session")
def repaired(tmp_path_factory: pytest.TempPathFactory) -> Job:
    """A broken feed, repaired with no model call."""
    root = tmp_path_factory.mktemp("repaired")
    return run_job(root, make_feed(root / "feed.zip", **BROKEN))


@pytest.fixture(scope="session")
def chosen(tmp_path_factory: pytest.TempPathFactory) -> Job:
    """A feed that needs one choice, answered by a stand-in."""
    root = tmp_path_factory.mktemp("chosen")
    return run_job(root, make_feed(root / "feed.zip", **OVERLAP), FirstChooser())


@pytest.fixture(scope="session")
def asked(tmp_path_factory: pytest.TempPathFactory) -> Job:
    """The same feed with no model: the choice goes to the agency."""
    root = tmp_path_factory.mktemp("asked")
    return run_job(root, make_feed(root / "feed.zip", **OVERLAP))
