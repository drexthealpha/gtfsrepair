"""Runs the product on one shard of the failing in-scope feeds of a scan and verifies each.

python -m scan.repair_shard --scan scan/results/2026-12-01 --shard 0 --shards 40 --out out/0.jsonl
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from gtfsrepair.cli import repair
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.orchestrator.checkpoint import LocalLedger
from gtfsrepair.repairs.changes import read_changes
from gtfsrepair.repairs.scope import IN_SCOPE
from gtfsrepair.validator.runner import jar_path

VERIFY = Path(__file__).resolve().parents[1] / "tools" / "verify_certificate.py"


def targets(scan: Path) -> list[dict[str, Any]]:
    """Return the failing feeds with an in-scope code, smallest first."""
    lines = (scan / "feeds.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    found = [row for row in rows if row["status"] == "fail" and set(row["errors"]) & IN_SCOPE]
    return sorted(found, key=lambda row: (row["zip_bytes"], row["feed_id"]))


def verify(folder: Path) -> tuple[bool, str]:
    """Run the standalone verifier in its own process."""
    names = ("input.zip", "output.zip", "changes.json", "certificate.json")
    command = [sys.executable, str(VERIFY), *(str(folder / name) for name in names)]
    command += ["--jar", str(jar_path()), "--heap", os.environ.get("GTFSREPAIR_HEAP") or "10g"]
    done = subprocess.run(  # noqa: S603 - our own script on our own files
        command, capture_output=True, text=True, check=False
    )
    return done.returncode == 0, done.stdout.strip().splitlines()[-1] if done.stdout else ""


def repair_one(row: dict[str, Any], keep: Path) -> dict[str, Any]:
    """Repair one feed from its pinned URL; keep the small result files."""
    dataset = row["dataset"]
    base = {
        "feed_id": row["feed_id"],
        "dataset_id": dataset["dataset_id"],
        "in_scope_only": set(row["errors"]) <= IN_SCOPE,
        "errors_scanned": row["errors"],
        "zip_bytes": row["zip_bytes"],
    }
    started = time.monotonic()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        try:
            graph, result = repair(dataset["url"], Path(work), dataset["sha256"], row["feed_id"])
        except GtfsRepairError as exc:
            return base | {"status": exc.code, "detail": exc.detail[:400]}
        except Exception as exc:  # noqa: BLE001 - a crash is a result row, with its type
            return base | {"status": "crash", "detail": f"{type(exc).__name__}: {exc}"[:400]}
        seconds = round(time.monotonic() - started, 1)
        folder = Path(work) / "files"
        folder.mkdir()
        for name, digest in graph.delivered.items():
            shutil.copyfile(graph.blobs.path(digest), folder / name)
        passed, line = verify(folder)
        rules, _ = read_changes(folder / "changes.json")
        certificate = json.loads((folder / "certificate.json").read_text(encoding="utf-8"))
        target = keep / row["feed_id"]
        target.mkdir(parents=True, exist_ok=True)
        for name in ("certificate.json", "agency_decisions.json"):
            shutil.copyfile(folder / name, target / name)
    return base | {
        "status": "done",
        "verdict": result.verdict,
        "errors_before": result.errors_before,
        "errors_after": result.errors_after,
        "trips": result.trips,
        "changes": result.changes,
        "agency_decisions": result.agency_decisions,
        "changes_cited": certificate["invariants"]["I3_citations"]["cited"],
        "rules": rules,
        "certificate_verifies": passed,
        "dollars": round(
            sum(node["dollars"] for node in graph.nodes.ledger.db.checkpoints(graph.job.job_id)), 4
        )
        if isinstance(graph.nodes.ledger, LocalLedger)
        else 0.0,
        "verify_line": line,
        "seconds": seconds,
    }


def main() -> int:
    """Run one shard."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", type=Path, required=True)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="", help="feed ids, comma separated, instead of all")
    args = parser.parse_args()
    rows = targets(args.scan)
    if args.only:
        rows = [row for row in rows if row["feed_id"] in set(args.only.split(","))]
    rows = rows[args.shard :: args.shards]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as sink:
        for row in rows:
            done = repair_one(row, args.out.parent / "certificates")
            sink.write(json.dumps(done, ensure_ascii=False) + "\n")
            sink.flush()
            head = {k: done.get(k) for k in ("feed_id", "status", "verdict", "errors_after")}
            sys.stdout.write(json.dumps(head) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
