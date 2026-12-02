"""Load test against a running app, reported with the fields of LiteLLM's load tests.

python -m bench.load --url http://127.0.0.1:8080 --feed a.zip b.zip --out out/load.json

After one warmup job it runs 1, 2, 4, 8 ... jobs at once, each job from its own user, and stops at
the first level whose p99 to verdict passes the time limit (600 s, the OpenAI SDK default timeout)
or that has a failure. The highest level inside the limit is the maximum concurrency, found the way
vLLM's benchmark dashboard finds it. Each level reports machine, workers, users, warmup, run length,
p50, p95, p99 and success rate. The run fails when a level misses an SLO in bench/slo.yaml.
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
RUN = (
    f"https://github.com/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    if os.environ.get("GITHUB_RUN_ID")
    else ""
)
WORKERS = "box: 2 small and 1 large slot; runners: up to 20"
LIMIT_S = 600.0
MAX_LEVEL = 256
WAIT_S = 2 * LIMIT_S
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
    headers = {"x-forwarded-for": f"10.{owner // 65536 % 256}.{owner // 256 % 256}.{owner % 256}"}
    started = time.monotonic()
    with httpx.Client(base_url=url, timeout=120, headers=headers) as client:
        with feed.open("rb") as body:
            made = client.post(
                "/api/uploads",
                files={"feed": ("feed.zip", body)},
                headers={"idempotency-key": f"load-{owner}"},
            )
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


def level(url: str, feeds: list[Path], count: int, offset: int, warmup_s: float) -> Row:
    """Run `count` jobs at once, each from its own user."""
    memory = Memory()
    memory.start()
    with ThreadPoolExecutor(count) as pool:
        rows = list(
            pool.map(lambda at: one_job(url, feeds[at % len(feeds)], offset + at), range(count))
        )
    wall = max(row["seconds"] for row in rows)
    memory.done.set()
    times = [row["seconds"] for row in rows]
    good = sum(row["ok"] for row in rows)
    return {
        "users": count,
        "workers": WORKERS,
        "warmup_s": round(warmup_s, 1),
        "run_length_s": round(wall, 1),
        "p50_s": round(percentile(times, 0.5), 1),
        "p95_s": round(percentile(times, 0.95), 1),
        "p99_s": round(percentile(times, 0.99), 1),
        "success_rate": round(good / count, 4),
        "errors": count - good,
        "jobs_per_hour": round(count * 3600 / wall),
        "checkpoints_per_second": round(sum(r.get("checkpoints", 0) for r in rows) / wall, 1),
        "peak_memory_mb": memory.peak,
        "claude_calls": sum(r.get("claude_calls", 0) for r in rows),
        "dollars_per_feed": round(sum(r.get("dollars", 0.0) for r in rows) / count, 5),
        "why": sorted({row["why"] for row in rows if "why" in row}),
    }


def missed(rows: list[Row]) -> list[str]:
    """Return the SLOs of bench/slo.yaml that a level inside the time limit missed."""
    goal = goals()
    out = []
    for row in rows:
        name = f"p99_s_{row['users']}"
        if name in goal and row["p99_s"] > float(goal[name]):
            out.append(f"{row['users']} at once: p99 {row['p99_s']} s against {goal[name]} s")
    return out


def main() -> int:
    """Run every level and print the table."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--feed", type=Path, required=True, nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--overflow", default="off")
    args = parser.parse_args()
    warmup = one_job(args.url, args.feed[0], 0)
    rows, offset, count = [], 1, 1
    while count <= MAX_LEVEL:
        rows.append(level(args.url, args.feed, count, offset, warmup["seconds"]))
        offset += count
        sys.stdout.write(json.dumps(rows[-1]) + "\n")
        sys.stdout.flush()
        if rows[-1]["errors"] or rows[-1]["p99_s"] > LIMIT_S:
            break
        count *= 2
    inside = [r["users"] for r in rows if not r["errors"] and r["p99_s"] <= LIMIT_S]
    failed = missed(rows)
    body = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "machine": f"{os.cpu_count()} CPU, {platform.system()} {platform.machine()}",
        "host": os.environ.get("BENCH_HOST") or "local",
        "feed": ", ".join(path.stem for path in args.feed),
        "overflow": args.overflow,
        "run": RUN,
        "time_limit_s": LIMIT_S,
        "max_concurrency": max(inside, default=0),
        "levels": rows,
        "missed": failed,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write("\n".join(failed) + "\n" if failed else "every SLO met\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
