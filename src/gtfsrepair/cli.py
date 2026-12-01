"""gtfsrepair repair <zip or url> --out <folder>: the same job the live app runs."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import uuid
from pathlib import Path

from gtfsrepair.agent.factory import make_chooser
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.orchestrator.checkpoint import LocalLedger, NodeRunner
from gtfsrepair.orchestrator.graph import Graph, JobInput
from gtfsrepair.protocol import JobResult
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database


def repair(
    source: str, data: Path, sha256: str = "", job_id: str = "", fault: str = ""
) -> tuple[Graph, JobResult]:
    """Run one job in a data folder; run again with the same id to resume it."""
    blobs = BlobStore(data / "blobs")
    db = Database(data / "gtfsrepair.db")
    name = job_id or f"j_{uuid.uuid4().hex[:12]}"
    if not db.rows("SELECT 1 FROM jobs WHERE job_id = ?", name):
        db.add_job(name, "cli", {"feed_url": source})
    owner = f"cli-{uuid.uuid4().hex}"
    job = JobInput(name, sha256=sha256)
    if source.startswith(("http://", "https://")):
        job.feed_url = source
    else:
        job.upload_sha256 = blobs.put(Path(source))
    nodes = NodeRunner(name, LocalLedger(db, blobs), blobs)
    db.drop_lease(name)
    db.take_lease(name, owner, 6 * 3600)
    nodes.owns_job = lambda: db.lease_owner(name) == owner
    graph = Graph(job, nodes, blobs, make_chooser(db, fault))
    result = graph.run()
    return graph, result


def main() -> int:
    """Run the command line."""
    parser = argparse.ArgumentParser(prog="gtfsrepair", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("repair", help="repair one feed")
    run.add_argument("source", help="a zip file or a feed URL")
    run.add_argument("--sha256", default="", help="refuse any other file")
    run.add_argument("--out", type=Path, default=Path("out"))
    run.add_argument("--data", type=Path, default=Path("data"))
    run.add_argument("--job", default="", help="job id, to resume a stopped job")
    run.add_argument("--fault", default="", choices=["", "429", "529", "timeout"])
    args = parser.parse_args()
    started = time.monotonic()
    try:
        graph, result = repair(args.source, args.data, args.sha256, args.job, args.fault)
    except GtfsRepairError as exc:
        sys.stdout.write(json.dumps(exc.as_dict()) + "\n")
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    for name, digest in graph.delivered.items():
        shutil.copyfile(graph.blobs.path(digest), args.out / name)
    summary = result.model_dump() | {
        "seconds": round(time.monotonic() - started, 1),
        "explanations": graph.explain(),
        "nodes_run": len(graph.nodes.ran),
        "nodes_skipped": len(graph.nodes.skipped),
    }
    (args.out / "result.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    sys.stdout.write(json.dumps(summary, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
