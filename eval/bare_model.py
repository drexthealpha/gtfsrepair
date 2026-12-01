"""Bare Claude on the same feeds: one prompt with the failing rows and the report, reply applied.

The same model as the product, no tools, no checks. Also the chat-versus-product comparison: it
times both and prints ERRORs left, trips lost, steps and seconds. Needs a key and the spend caps.

python -m eval.bare_model --lock eval/feeds/feeds.lock --out eval/results/bare-<date>.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.choices import Asker
from eval.compare import trips_of
from gtfsrepair.agent.claude import SONNET
from gtfsrepair.agent.live import LiveCaller
from gtfsrepair.agent.spend import Caps, SpendLedger
from gtfsrepair.cli import repair
from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import download
from gtfsrepair.orchestrator.checkpoint import LocalLedger
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.db import Database
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report, sha256_file, validate

MAX_BYTES = 60_000_000
MAX_ROWS = 400
MAX_TOKENS = 16_000
BARE_TIMEOUT_S = 590.0
PROMPT = """This GTFS feed fails the official validator. Fix it.

Validator errors:
{errors}

Sample notices:
{samples}

Failing files (first rows and the rows named in the notices):
{files}

Reply with the corrected rows only, as JSON: a list of objects with "file", "row" (the row number
shown) and "text" (the whole corrected row; an empty text removes the row)."""
Row = dict[str, Any]


def files_named(feed: FeedState, report: Report) -> list[str]:
    """Return the files the notices point at."""
    names: set[str] = set()
    for code, samples in report.samples.items():
        for item in samples:
            names |= {str(v) for k, v in item.items() if k.lower().endswith("filename")}
        if "stop_time" in code:
            names.add("stop_times.txt")
        if "shape" in code:
            names |= {"shapes.txt", "stop_times.txt"}
        if "block" in code:
            names.add("trips.txt")
    return sorted(name for name in names if feed.has(name))


def rows_for(feed: FeedState, name: str, report: Report) -> str:
    """Return the head of a file and the rows the notices name, with row numbers."""
    wanted = {
        int(value)
        for samples in report.samples.values()
        for item in samples
        for key, value in item.items()
        if key.lower().endswith("rownumber")
    }
    out = []
    text = feed.path(name).read_text(encoding="utf-8", errors="replace").splitlines()
    for number, line in enumerate(text, 1):
        if number <= 5 or number in wanted:
            out.append(f"{name} row {number}: {line}")
        if len(out) >= MAX_ROWS:
            break
    return "\n".join(out)


def rows_of(reply: str) -> list[Any]:
    """Return the longest JSON list in a reply; the rows before a cut are used."""
    best: list[Any] = []
    decoder = json.JSONDecoder()
    for start in (found.start() for found in re.finditer(r"\[\s*\{", reply)):
        items: list[Any] = []
        at = start + 1
        while (head := re.compile(r"[\s,]*(?=\{)").match(reply, at)) is not None:
            try:
                item, at = decoder.raw_decode(reply, head.end())
            except json.JSONDecodeError:
                break
            items.append(item)
        if len(items) > len(best):
            best = items
    return best


def apply_reply(feed: FeedState, reply: str) -> tuple[FeedState, int]:
    """Apply the rows of a reply; return the feed and the number of rows used."""
    items = rows_of(reply)
    used = 0
    by_file: dict[str, dict[int, str]] = {}
    for item in items:
        if isinstance(item, dict) and feed.has(str(item.get("file", ""))):
            by_file.setdefault(item["file"], {})[int(item.get("row") or 0)] = str(
                item.get("text", "")
            )
    files = dict(feed.files)
    for name, rows in by_file.items():
        lines = feed.path(name).read_text(encoding="utf-8", errors="replace").splitlines()
        kept = []
        for number, line in enumerate(lines, 1):
            if number in rows:
                used += 1
                if rows[number]:
                    kept.append(rows[number])
            else:
                kept.append(line)
        files[name] = feed.blobs.put_bytes(("\n".join(kept) + "\n").encode())
    return FeedState(feed.blobs, files), used


def bare(path: Path, work: Path, report: Report, ask: Asker) -> Row:
    """One prompt, reply applied, validated."""
    feed = FeedState.unpack(path, BlobStore(work / "bare"))
    names = files_named(feed, report)
    content = PROMPT.format(
        errors=json.dumps(report.errors),
        samples=json.dumps({c: s[:50] for c, s in report.samples.items()})[:20_000],
        files="\n\n".join(rows_for(feed, name, report) for name in names)[:120_000],
    )
    started = time.monotonic()
    reply = ask.send(
        {
            "model": SONNET,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "user", "content": content}],
        }
    )
    text = " ".join(b.get("text", "") for b in reply["content"] if b["type"] == "text")
    fixed, used = apply_reply(feed, text)
    out = fixed.write_zip(work / "bare.zip")
    after = validate(out, work / "bare-report")
    before, kept = trips_of(path, work / "t1"), trips_of(out, work / "t2")
    return {
        "errors_left": after.error_total,
        "trips_lost": len(before - kept),
        "rows_used": used,
        "stop_reason": reply["stop_reason"],
        "reply_start": text[:600],
        "steps": "export rows, paste, copy reply, apply rows, zip, validate",
        "seconds": round(time.monotonic() - started, 1),
        "dollars": round(ask.dollars, 4),
    }


def product_row(path: Path, work: Path, sha256: str) -> Row:
    """The product on the same feed."""
    started = time.monotonic()
    graph, result = repair(str(path), work / "product", sha256)
    ledger = graph.nodes.ledger
    rows = ledger.db.checkpoints(graph.job.job_id) if isinstance(ledger, LocalLedger) else []
    return {
        "dollars": round(sum(row["dollars"] for row in rows), 4),
        "errors_left": sum(result.errors_after.values()),
        "trips_lost": result.trips[0] - result.trips[1],
        "steps": "paste the URL",
        "seconds": round(time.monotonic() - started, 1),
    }


def main() -> int:
    """Run both on every feed of a lock."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    feeds = json.loads(args.lock.read_text(encoding="utf-8"))["feeds"]
    ledger = SpendLedger(Database(Path(tempfile.mkdtemp()) / "bare.db"), Caps.from_env())
    results = []
    for item in feeds:
        if item["zip_bytes"] > MAX_BYTES:
            continue
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            path = download(item["url"], work / "feed.zip", MAX_BYTES)
            if sha256_file(path) != item["sha256"]:
                raise GtfsRepairError(item["feed_id"])
            report = validate(path, work / "before")
            row: Row = {"feed_id": item["feed_id"], "errors_before": report.error_total}
            try:
                row["bare"] = bare(
                    path, work, report, Asker(LiveCaller(BARE_TIMEOUT_S), ledger, "bare")
                )
            except GtfsRepairError as exc:
                row["bare"] = {"errors_left": None, "note": exc.code}
            row["product"] = product_row(path, work, item["sha256"])
        results.append(row)
        sys.stdout.write(json.dumps(row) + "\n")
        sys.stdout.flush()
    body = {
        "at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "model": SONNET,
        "results": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
