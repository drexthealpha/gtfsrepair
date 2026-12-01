"""Load test: 1, 5, 10 and 20 small jobs at once against a running app.

python -m bench.load --url http://127.0.0.1:8080 --out bench/results/load-<date>.json

Each level prints jobs per hour, errors, p50 and p99 to verdict, peak memory of this machine's Java
and Python processes, and dollars per feed. The run fails when a goal in bench/slo.yaml is missed.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
LEVELS = (1, 5, 10, 20)
WAIT_S = 600.0
EXPLAIN_S = 60.0
Row = dict[str, Any]


def goals() -> dict[str, float | str]:
    """Read bench/slo.yaml, which is flat."""
    found: dict[str, float | str] = {}
    for line in (ROOT / "bench" / "slo.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or ":" not in line:
            continue
        name, _, value = line.partition(":")
        text = value.strip()
        found[name.strip()] = float(text) if text.replace(".", "", 1).isdigit() else text
    return found


def percentile(values: list[float], share: float) -> float:
    """Return a percentile by nearest rank."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)] if ordered else math.nan


def memory_mb() -> int:
    """Return the resident memory of every Java and app process on this machine, in MB."""
    total = 0
    for entry in Path("/proc").glob("[0-9]*/status"):
        try:
            text = entry.read_text()
        except OSError:
            continue
        name = text.split("\n", 1)[0].split("\t")[-1]
        if name in {"java", "python", "python3"} and "VmRSS:" in text:
            total += int(text.split("VmRSS:")[1].split()[0])
    return total // 1024


class Memory(threading.Thread):
    """Samples memory every half second."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.peak = 0
        self.done = threading.Event()

    def run(self) -> None:
        """Sample until done."""
        while not self.done.wait(0.5):
            self.peak = max(self.peak, memory_mb())


def one_job(url: str, feed: Path, owner: int) -> Row:
    """Upload a feed and time it to its verdict."""
    headers = {"x-forwarded-for": f"203.0.113.{owner}"}
    started = time.monotonic()
    with httpx.Client(base_url=url, timeout=120, headers=headers) as client:
        with feed.open("rb") as body:
            made = client.post("/api/uploads", files={"feed": ("feed.zip", body)})
        if made.status_code != httpx.codes.ACCEPTED:
            return {"ok": False, "seconds": time.monotonic() - started, "why": made.text[:200]}
        job = made.json()["job_id"]
        while time.monotonic() - started < WAIT_S:
            found = client.get(f"/api/jobs/{job}").json()
            if found["status"] in {"done", "failed", "killed"}:
                seconds = time.monotonic() - started
                until = time.monotonic() + EXPLAIN_S
                while time.monotonic() < until and "explanations" not in found["result"]:
                    time.sleep(0.5)
                    found = client.get(f"/api/jobs/{job}").json()
                trace = client.get(f"/api/jobs/{job}/trace").json()
                return {
                    "ok": found["status"] == "done" and not found["result"]["errors_after"],
                    "seconds": seconds,
                    "dollars": sum(node["dollars"] for node in trace["nodes"]),
                    "claude_calls": sum(bool(node["request_id"]) for node in trace["nodes"]),
                    "checkpoints": len(trace["nodes"]),
                }
            time.sleep(0.2)
    return {"ok": False, "seconds": WAIT_S, "why": "no verdict"}


def level(url: str, feeds: list[Path], count: int, offset: int) -> Row:
    """Run `count` jobs at once."""
    memory = Memory()
    memory.start()
    with ThreadPoolExecutor(count) as pool:
        rows = list(
            pool.map(lambda at: one_job(url, feeds[at % len(feeds)], offset + at), range(count))
        )
    wall = max(row["seconds"] for row in rows)
    memory.done.set()
    times = [row["seconds"] for row in rows]
    errors = sum(not row["ok"] for row in rows)
    return {
        "jobs_at_once": count,
        "errors": errors,
        "p50_s": round(percentile(times, 0.5), 1),
        "p99_s": round(percentile(times, 0.99), 1),
        "jobs_per_hour": round(count * 3600 / wall),
        "checkpoints_per_second": round(sum(r.get("checkpoints", 0) for r in rows) / wall, 1),
        "peak_memory_mb": memory.peak,
        "claude_calls": sum(r.get("claude_calls", 0) for r in rows),
        "dollars_per_feed": round(sum(r.get("dollars", 0.0) for r in rows) / count, 5),
        "why": sorted({row["why"] for row in rows if "why" in row}),
    }


def missed(rows: list[Row]) -> list[str]:
    """Return the goals that were missed."""
    goal = goals()
    out = []
    for row in rows:
        if row["errors"]:
            out.append(f"{row['jobs_at_once']} at once: {row['errors']} errors")
        if row["p99_s"] > float(goal[f"small_verdict_p99_s_{row['jobs_at_once']}"]):
            out.append(f"{row['jobs_at_once']} at once: p99 {row['p99_s']} s")
        if row["dollars_per_feed"] > float(goal["dollars_per_small_feed"]):
            out.append(f"{row['jobs_at_once']} at once: ${row['dollars_per_feed']} per feed")
    return out


def main() -> int:
    """Run every level and print the table."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--feed", type=Path, required=True, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--overflow", default="off")
    args = parser.parse_args()
    rows, offset = [], 1
    for count in LEVELS:
        rows.append(level(args.url, args.feed, count, offset))
        offset += count
        sys.stdout.write(json.dumps(rows[-1]) + "\n")
        sys.stdout.flush()
    failed = missed(rows)
    body = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "machine": f"{os.cpu_count()} CPU, {platform.system()} {platform.machine()}",
        "host": os.environ.get("BENCH_HOST") or "local",
        "feed": ", ".join(path.stem for path in args.feed),
        "overflow": args.overflow,
        "levels": rows,
        "missed": failed,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write("\n".join(failed) + "\n" if failed else "every goal met\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
