"""A killed box worker resumes: finished nodes are skipped, the stopped node runs again."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gtfsrepair.agent.nokey import NoKeyChooser
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeOutput, NodeRunner
from gtfsrepair.orchestrator.graph import Graph, JobInput
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from tests.feeds import BROKEN, make_feed


class KilledError(Exception):
    """Stands in for SIGKILL inside one process."""


def start(root: Path, feed: Path, stop_after: str = "") -> Graph:
    blobs = BlobStore(root / "blobs")
    nodes = NodeRunner("j_kill", LocalLedger(Database(root / "a.db"), blobs), blobs)

    def after(number: int, node: str) -> None:
        if node == stop_after:
            raise KilledError(number, node)

    nodes.after_node = after
    job = JobInput("j_kill", upload_sha256=blobs.put(feed))
    return Graph(job, nodes, blobs, NoKeyChooser())


def test_resume_skips_finished_nodes(tmp_path: Path) -> None:
    feed = make_feed(tmp_path / "feed.zip", **BROKEN)
    first = start(tmp_path, feed, "early repair(duplicates)")
    with pytest.raises(KilledError):
        first.run()
    done = list(first.nodes.ran)
    assert done[-1] == "early repair(duplicates)"
    second = start(tmp_path, feed)
    result = second.run()
    assert second.nodes.skipped == done
    assert result.verdict == "repaired"
    third = start(tmp_path, feed)
    third.run()
    assert third.nodes.ran == []
    rows = Database(tmp_path / "a.db").checkpoints("j_kill")
    assert [row["runs"] for row in rows] == [1] * len(rows)


def test_a_node_stores_its_files_before_it_is_marked_done(tmp_path: Path) -> None:
    blobs = BlobStore(tmp_path / "blobs")
    ledger = LocalLedger(Database(tmp_path / "a.db"), blobs)
    seen: list[bool] = []

    class Watching(LocalLedger):
        def send_blob(self, digest: str) -> None:
            seen.append(blobs.has(digest) and not ledger.db.checkpoints("j"))

    nodes = NodeRunner("j", Watching(ledger.db, blobs), blobs)
    digest = blobs.put_bytes(b"data")
    nodes.run(0, "n", lambda: NodeOutput({"a": 1}, [digest]))
    assert seen == [True, True]


@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL")
def test_a_real_sigkill_resumes(tmp_path: Path) -> None:
    feed = make_feed(tmp_path / "feed.zip", **BROKEN)
    data = tmp_path / "data"
    command = [sys.executable, "-m", "gtfsrepair.cli", "repair", str(feed)]
    command += ["--data", str(data), "--out", str(tmp_path / "out"), "--job", "j_sig"]
    worker = subprocess.Popen(command, start_new_session=True)  # noqa: S603 - our own CLI
    db = Database(data / "gtfsrepair.db")
    limit = time.monotonic() + 60
    while time.monotonic() < limit:
        if any(row["node"] == "unpack_guard" for row in db.checkpoints("j_sig")):
            break
        time.sleep(0.02)
    os.killpg(worker.pid, signal.SIGKILL)
    worker.wait()
    finished = [row["node"] for row in db.checkpoints("j_sig")]
    assert "deliver" not in finished
    again = subprocess.run(  # noqa: S603 - our own CLI
        command, check=True, capture_output=True, text=True
    )
    assert f'"nodes_skipped": {len(finished)}' in again.stdout
    assert '"verdict": "repaired"' in again.stdout
