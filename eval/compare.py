"""Runs the product and the two strongest fix tools on the same pinned feeds.

Columns: trips lost, changes with a valid citation, certificate verifies, ERRORs left, dollars.
ERRORs are counted by gtfs-validator v9.0.0 on every output. A tool that writes no output says so.

python -m eval.compare --lock eval/feeds/feeds.lock --out eval/results/compare-<date>.json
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
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gtfsrepair.cli import repair
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import download
from gtfsrepair.orchestrator.certify import check_citations
from gtfsrepair.orchestrator.checkpoint import LocalLedger
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.invariants import KEYS
from gtfsrepair.validator.runner import jar_path, sha256_file, validate
from gtfsrepair.validator.stream import select

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 800_000_000
LIMIT_S = 3600
Row = dict[str, Any]


def trips_of(path: Path, work: Path) -> set[str]:
    """Return the trip ids of a feed zip."""
    feed = FeedState.unpack(path, BlobStore(work / "ids"))
    file, key = KEYS["trips"]
    return {v for _, (v,) in select(feed.path(file), (key,)) if v} if feed.has(file) else set()


def product(feed: Path, work: Path, sha256: str) -> Row:
    """Run gtfsrepair and the standalone verifier."""
    graph, result = repair(str(feed), work / "data", sha256)
    folder = work / "files"
    folder.mkdir(exist_ok=True)
    for name, digest in graph.delivered.items():
        shutil.copyfile(graph.blobs.path(digest), folder / name)
    names = ("input.zip", "output.zip", "changes.json", "certificate.json")
    command = [sys.executable, str(ROOT / "tools" / "verify_certificate.py")]
    command += [str(folder / name) for name in names]
    command += ["--jar", str(jar_path()), "--heap", os.environ.get("GTFSREPAIR_HEAP") or "3g"]
    done = subprocess.run(  # noqa: S603 - our own script
        command, capture_output=True, text=True, check=False
    )
    cited = check_citations(folder / "changes.json")
    usage = graph.nodes.ledger
    dollars = (
        sum(row["dollars"] for row in usage.db.checkpoints(graph.job.job_id))
        if isinstance(usage, LocalLedger)
        else 0.0
    )
    return {
        "output": folder / "output.zip",
        "cited": f"{cited['cited']} of {cited['changes']}",
        "certificate": "verifies" if done.returncode == 0 else "fails",
        "agency_decisions": result.agency_decisions,
        "dollars": round(dollars, 4),
    }


def tool(*command: str) -> Callable[[Path, Path, str], Row]:
    """Wrap a command line tool; {in} and {out} are replaced."""

    def run(feed: Path, work: Path, _sha256: str) -> Row:
        out = work / "fixed.zip"
        filled = [part.replace("{in}", str(feed)).replace("{out}", str(out)) for part in command]
        if shutil.which(filled[0]) is None:
            return {"output": None, "note": "not installed"}
        done = subprocess.run(  # noqa: S603 - fixed tools on a pinned feed
            filled, capture_output=True, text=True, timeout=LIMIT_S, check=False, cwd=work
        )
        note = "" if out.exists() else (done.stderr or done.stdout).strip()[-200:]
        return {
            "output": out if out.exists() else None,
            "cited": "none",
            "certificate": "none",
            "dollars": 0,
            "note": note,
        }

    return run


TOOLS: dict[str, Callable[[Path, Path, str], Row]] = {
    "gtfsrepair": product,
    "gtfs-guru --fix": tool(
        "gtfs-guru", "-i", "{in}", "-o", "report", "--fix", "--fix-output", "{out}"
    ),
    "gtfs-guru --fix-unsafe": tool(
        "gtfs-guru", "-i", "{in}", "-o", "report", "--fix-unsafe", "--fix-output", "{out}"
    ),
    "gtfs-guru --thorough --fix-unsafe": tool(
        "gtfs-guru",
        "-i",
        "{in}",
        "-o",
        "report",
        "--thorough",
        "--fix-unsafe",
        "--fix-output",
        "{out}",
    ),
    "gtfstidy -e -D": tool("gtfstidy", "-e", "-D", "-o", "{out}", "{in}"),
}


def measure(name: str, feed: Path, sha256: str) -> Row:
    """Run one tool on one feed and measure its output."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as folder:
        work = Path(folder)
        before = trips_of(feed, work / "before")
        try:
            row = TOOLS[name](feed, work, sha256)
        except (GtfsRepairError, subprocess.TimeoutExpired, OSError) as exc:
            row = {"output": None, "note": f"{type(exc).__name__}"}
        row["seconds"] = round(time.monotonic() - started, 1)
        output = row.pop("output")
        if output is None:
            return row | {"trips_lost": None, "errors_left": None}
        after = trips_of(output, work / "after")
        report = validate(output, work / "validated")
        return row | {
            "trips_before": len(before),
            "trips_lost": len(before - after),
            "errors_left": report.error_total,
            "error_codes": report.errors,
        }


def main() -> int:
    """Compare on every feed of a lock file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", default="", help="one feed id")
    args = parser.parse_args()
    feeds = json.loads(args.lock.read_text(encoding="utf-8"))["feeds"]
    results = []
    for item in feeds:
        if args.only and item["feed_id"] != args.only:
            continue
        with tempfile.TemporaryDirectory() as folder:
            path = download(item["url"], Path(folder) / "feed.zip", MAX_BYTES)
            if sha256_file(path) != item["sha256"]:
                raise GtfsRepairError(item["feed_id"])
            rows = {name: measure(name, path, item["sha256"]) for name in TOOLS}
        entry = {"feed_id": item["feed_id"], "errors_before": sum(item["errors"].values())}
        results.append(entry | {"tools": rows})
        sys.stdout.write(json.dumps(results[-1]) + "\n")
        sys.stdout.flush()
    body = {"at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"), "results": results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
