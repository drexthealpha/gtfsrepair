"""Line 13: the validator alone against the product, on the 61 feeds of BEAT-rev7, same machine.

Both run in the deploy image on the same runner, one feed at a time, from the same local zip.
The validator alone is the BEAT-rev7 command: java -Xmx2g -jar <jar> -i <zip> -o <out> -t 2 -svu.
The product is the running app: the zip goes to POST /api/uploads and the clock stops when the
job is done. Prints vLLM's benchmark fields for both.

python -m bench.line13 --lock eval/bench61/feeds.lock.json --url http://127.0.0.1:8080 \
    --container app --out bench/results/line13-<date>.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import statistics
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parents[1]
JAR = "/opt/validator/cli.jar"
WAIT_S = 600.0
DOCKER = shutil.which("docker") or "docker"
RUNS = "https://github.com/drexthealpha/gtfsrepair/actions/runs/"
ARCHIVE = "-XX:SharedArchiveFile=/opt/validator/cli.jsa"
FOUR = "4 threads"
CONTROLS = {
    "alone, 768m heap": ("-Xmx768m",),
    "alone, 768m heap, C1, serial GC, class archive": (
        "-Xmx768m",
        "-XX:TieredStopAtLevel=1",
        "-XX:+UseSerialGC",
        ARCHIVE,
    ),
    "alone, 2g heap, class archive": ("-Xmx2g", ARCHIVE),
    "alone, 2g heap, class archive, 4 threads": ("-Xmx2g", ARCHIVE, FOUR),
    "alone, 2g heap set at start, class archive, parallel GC": (
        "-Xms2g",
        "-Xmx2g",
        "-XX:+UseParallelGC",
        ARCHIVE,
    ),
}
"""Controls, not results: the validator alone with the product's start options, one change each."""
Row = dict[str, Any]


def fetch(feed: Row, folder: Path) -> Path:
    """Download one pinned feed once and check its sha256."""
    path = folder / f"{feed['feed']}.zip"
    if not path.exists():
        with httpx.stream("GET", feed["url"], follow_redirects=True, timeout=600) as reply:
            reply.raise_for_status()
            with path.open("wb") as sink:
                for block in reply.iter_bytes():
                    sink.write(block)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != feed["sha256"]:
        sys.stderr.write(f"{feed['feed']}: sha256 {digest} is not the locked one\n")
        raise SystemExit(1)
    return path


def errors_of(report: Row) -> dict[str, int]:
    """Return the ERROR counts of a validator report."""
    found: dict[str, int] = {}
    for notice in report.get("notices", []):
        if notice["severity"] == "ERROR":
            found[notice["code"]] = found.get(notice["code"], 0) + int(notice["totalNotices"])
    return found


def validator_alone(container: str, name: str, options: tuple[str, ...] = ("-Xmx2g",)) -> Row:
    """Run the BEAT-rev7 command inside the container on the copied zip."""
    out = f"/feeds/alone-{name}-{len(options)}"
    threads = "4" if FOUR in options else "2"
    java = [item for item in options if item != FOUR]
    command = [DOCKER, "exec", container, "java", *java, "-jar", JAR]
    command += ["-i", f"/feeds/{name}.zip", "-o", out, "-t", threads, "-svu"]
    started = time.monotonic()
    done = subprocess.run(command, capture_output=True, check=False)  # noqa: S603
    seconds = time.monotonic() - started
    read = [DOCKER, "exec", container, "cat", f"{out}/report.json"]
    text = subprocess.run(read, capture_output=True, check=False).stdout  # noqa: S603
    errors = errors_of(json.loads(text)) if text else {}
    return {"exit": done.returncode, "seconds": round(seconds, 2), "errors": errors}


def product(client: httpx.Client, path: Path, owner: int) -> Row:
    """Send one zip to the app and wait for the verdict."""
    headers = {"x-forwarded-for": f"198.51.100.{owner}", "idempotency-key": uuid.uuid4().hex}
    started = time.monotonic()
    with path.open("rb") as handle:
        made = client.post("/api/uploads", files={"feed": (path.name, handle)}, headers=headers)
    if made.status_code != httpx.codes.ACCEPTED:
        return {"ok": False, "why": made.text[:300], "seconds": 0.0}
    job, first = made.json()["job_id"], 0.0
    while time.monotonic() - started < WAIT_S:
        if not first:
            events = client.get(f"/api/jobs/{job}/events").json()
            if any(item["node"] == "validate" for item in events):
                first = time.monotonic() - started
        found = client.get(f"/api/jobs/{job}").json()
        if found["status"] in {"done", "failed", "killed"}:
            seconds = time.monotonic() - started
            result = found.get("result") or {}
            trace = client.get(f"/api/jobs/{job}/trace").json()["nodes"]
            nodes = [item["node"] for item in trace]
            return {
                "node_ms": [[item["node"], item["ms"]] for item in trace],
                "early": [
                    item["text"]
                    for item in client.get(f"/api/jobs/{job}/events").json()
                    if item["node"] == "early"
                ],
                "rounds": nodes.count("revalidate"),
                "model_calls": sum(node.startswith("claude_choose") for node in nodes),
                "ok": found["status"] == "done",
                "seconds": round(seconds, 2),
                "first_output_s": round(first or seconds, 2),
                "errors_before": result.get("errors_before", {}),
                "errors_left": result.get("errors_after", {}),
                "trips": result.get("trips"),
                "changes": result.get("changes", 0),
                "verdict": result.get("verdict"),
                "job_id": job,
            }
        time.sleep(0.05)
    return {"ok": False, "why": "no verdict inside 600 s", "seconds": WAIT_S}


def p99(values: list[float]) -> float:
    """The BEAT-rev7 summary's p99: the value at index round(0.99 * (n - 1)) of the sorted list."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.99 * (len(ordered) - 1)))]


def fields(rows: list[Row], seconds: str, first: str, left: str, ok: str) -> Row:
    """vLLM's benchmark fields over one side."""
    total = [float(row[seconds]) for row in rows]
    early = [float(row.get(first) or row[seconds]) for row in rows]
    return {
        "successful_requests": sum(1 for row in rows if row[ok]),
        "failed_requests": sum(1 for row in rows if not row[ok]),
        "benchmark_duration_s": round(sum(total), 1),
        "mean_first_output_s": round(statistics.mean(early), 2),
        "p99_first_output_s": p99(early),
        "mean_total_s": round(statistics.mean(total), 2),
        "p99_total_s": p99(total),
        "max_total_s": max(total),
        "errors_left": sum(sum(row[left].values()) for row in rows),
        "feeds_with_errors_left": sum(1 for row in rows if row[left]),
    }


def main() -> int:
    """Run every feed on both sides and write the result."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--container", required=True)
    parser.add_argument("--feeds", type=Path, default=Path("feeds"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    feeds: list[Row] = json.loads(args.lock.read_text(encoding="utf-8"))["feeds"]
    args.feeds.mkdir(parents=True, exist_ok=True)
    for feed in feeds:
        fetch(feed, args.feeds)
    subprocess.run(  # noqa: S603
        [DOCKER, "cp", f"{args.feeds}/.", f"{args.container}:/feeds"], check=True
    )
    rows = []
    with httpx.Client(base_url=args.url, timeout=600) as client:
        for owner, feed in enumerate(feeds, start=1):
            alone = validator_alone(args.container, feed["feed"])
            controls = {
                label: validator_alone(args.container, feed["feed"], options)["seconds"]
                for label, options in CONTROLS.items()
            }
            ours = product(client, args.feeds / f"{feed['feed']}.zip", owner)
            row = {
                "controls_s": controls,
                "feed": feed["feed"],
                "bytes": feed["bytes"],
                "validator": alone,
                "product": ours,
            }
            rows.append(row)
            sys.stdout.write(json.dumps(row) + "\n")
            sys.stdout.flush()
    alone_rows = [row["validator"] | {"left": row["validator"]["errors"]} for row in rows]
    for row in alone_rows:
        row["ok"] = row["exit"] == 0
    ours_rows = [row["product"] | {"left": row["product"].get("errors_left", {})} for row in rows]
    body = {
        "date": datetime.now(UTC).date().isoformat(),
        "commit": os.environ.get("GITHUB_SHA", ""),
        "run": RUNS + os.environ.get("GITHUB_RUN_ID", ""),
        "machine": "GitHub Actions ubuntu-latest; both sides in the deploy image; one at a time",
        "method": __doc__.strip().splitlines()[0],
        "feeds": len(rows),
        "validator": fields(alone_rows, "seconds", "seconds", "left", "ok"),
        "product": fields(ours_rows, "seconds", "first_output_s", "left", "ok"),
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")
    sys.stdout.write(json.dumps({k: body[k] for k in ("validator", "product")}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
