"""Replays every eval feed, the Netherlands and Germany, and prints vLLM's benchmark fields.

Small feeds and the Netherlands go to a running app; Germany runs as a worker on this machine, which
is where the app sends feeds of that size.

python -m bench.bench --url http://127.0.0.1:8080 --out bench/results/bench-<date>.json
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from bench.load import Memory, percentile
from gtfsrepair.cli import repair
from gtfsrepair.errors import GtfsRepairError

ROOT = Path(__file__).resolve().parents[1]
WAIT_S = 2400.0
SMALL_MB = 40
Row = dict[str, Any]


def locked(path: str) -> list[Row]:
    """Return the feeds of a lock file."""
    data: dict[str, Any] = json.loads((ROOT / path).read_text(encoding="utf-8"))
    feeds: list[Row] = data["feeds"]
    return feeds


def through_app(client: httpx.Client, feed: Row, owner: int) -> Row:
    """Send one URL to the app; time the first verdict and the end."""
    started = time.monotonic()
    body = {"feed_url": feed["url"], "sha256": feed["sha256"]}
    headers = {"x-forwarded-for": f"198.51.100.{owner}", "idempotency-key": uuid.uuid4().hex}
    made = client.post("/api/jobs", json=body, headers=headers)
    if made.status_code != httpx.codes.ACCEPTED:
        return {"ok": False, "why": made.text[:200], "total_s": 0.0}
    job, first = made.json()["job_id"], 0.0
    while time.monotonic() - started < WAIT_S:
        if not first:
            events = client.get(f"/api/jobs/{job}/events").json()
            if any(item["node"] == "validate" for item in events):
                first = time.monotonic() - started
        found = client.get(f"/api/jobs/{job}").json()
        if found["status"] in {"done", "failed", "killed"}:
            result = found["result"]
            ok = found["status"] == "done"
            trace = client.get(f"/api/jobs/{job}/trace").json()
            return {
                "ok": ok,
                "first_output_s": round(first, 1),
                "total_s": round(time.monotonic() - started, 1),
                "errors": _errors(result) if ok else [],
                "dollars": round(sum(node["dollars"] for node in trace["nodes"]), 5),
                "why": "" if ok else str(result)[:200],
            }
        time.sleep(0.5)
    return {"ok": False, "why": "no verdict", "total_s": WAIT_S}


def _errors(result: Row) -> list[int]:
    return [sum(result[name].values()) for name in ("errors_before", "errors_after")]


def as_worker(feed: Row) -> Row:
    """Run one feed as a worker process would on a runner."""
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as work:
        try:
            _, result = repair(feed["url"], Path(work), feed["sha256"])
        except GtfsRepairError as exc:
            return {"ok": False, "why": exc.code, "total_s": round(time.monotonic() - started, 1)}
    return {
        "ok": True,
        "total_s": round(time.monotonic() - started, 1),
        "errors": [sum(result.errors_before.values()), sum(result.errors_after.values())],
        "trips": result.trips,
    }


def classes(rows: list[Row]) -> list[Row]:
    """Return one line per size class; a job that did not end counts in inputs only."""
    out = []
    groups = {
        f"under {SMALL_MB} MB": [r for r in rows if r["zip_mb"] < SMALL_MB],
        f"{SMALL_MB} MB and over": [r for r in rows if r["zip_mb"] >= SMALL_MB],
    }
    for name, group in groups.items():
        ended = [r for r in group if r["ok"]]
        if not ended:
            continue
        first = [r["first_output_s"] for r in ended if "first_output_s" in r]
        total = [r["total_s"] for r in ended]
        out.append(
            {
                "class": name,
                "inputs": len(group),
                "jobs_ended": len(ended),
                "first_output_p99_s": percentile(first, 0.99) if first else None,
                "total_mean_s": round(sum(total) / len(total), 1),
                "total_p99_s": percentile(total, 0.99),
                "errors_before": sum(r["errors"][0] for r in ended),
                "errors_after": sum(r["errors"][1] for r in ended),
            }
        )
    return out


def main() -> int:
    """Run the bench."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--large", action="store_true", help="also run the national feeds")
    args = parser.parse_args()
    rows: list[Row] = []
    started = time.monotonic()
    memory = Memory()
    memory.start()
    feeds = locked("eval/feeds/feeds.lock")
    feeds += locked("eval/national/feeds.lock") if args.large else []
    with httpx.Client(base_url=args.url, timeout=120) as client:
        for at, feed in enumerate(feeds, 1):
            row = {"feed_id": feed["feed_id"], "zip_mb": round(feed["zip_bytes"] / 1e6, 1)}
            rows.append(row | through_app(client, feed, at))
            sys.stdout.write(json.dumps(rows[-1]) + "\n")
            sys.stdout.flush()
    if args.large:
        os.environ["GTFSREPAIR_HEAP"] = os.environ.get("BENCH_HEAP") or "5g"
        for feed in locked("eval/national/germany.lock"):
            row = {"feed_id": feed["feed_id"], "zip_mb": round(feed["zip_bytes"] / 1e6, 1)}
            rows.append(row | as_worker(feed) | {"place": "worker"})
            sys.stdout.write(json.dumps(rows[-1]) + "\n")
    memory.done.set()
    ended = [r for r in rows if r["ok"]]
    first = [r["first_output_s"] for r in ended if "first_output_s" in r]
    total = [r["total_s"] for r in ended]
    duration = time.monotonic() - started
    vllm = {
        "successful_requests": len(ended),
        "failed_requests": len(rows) - len(ended),
        "benchmark_duration_s": round(duration, 1),
        "request_throughput_per_s": round(len(ended) / duration, 4),
        "mean_first_output_s": round(statistics.fmean(first), 1) if first else None,
        "median_first_output_s": round(statistics.median(first), 1) if first else None,
        "p99_first_output_s": percentile(first, 0.99) if first else None,
        "mean_verdict_s": round(statistics.fmean(total), 1) if total else None,
        "median_verdict_s": round(statistics.median(total), 1) if total else None,
        "p99_verdict_s": percentile(total, 0.99) if total else None,
    }
    summary = {
        "vllm": vllm,
        "inputs": len(rows),
        "jobs_ended": sum(r["ok"] for r in rows),
        "failures": sum(not r["ok"] for r in rows),
        "classes": classes(rows),
        "peak_memory_mb": memory.peak,
        "dollars": round(sum(r.get("dollars", 0.0) for r in rows), 4),
    }
    body = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "host": os.environ.get("BENCH_HOST") or "local",
        "summary": summary,
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write(json.dumps(summary, indent=1) + "\n")
    return 0 if summary["failures"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
