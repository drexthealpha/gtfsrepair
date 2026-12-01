"""Validates one shard of the public catalog with the official validator v9.0.0.

python -m scan.run_shard --catalog feeds_v2.csv --shard 0 --shards 60 --out out/0.jsonl
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from gtfsrepair.errors import FeedHashMismatchError, GtfsRepairError
from gtfsrepair.http.client import download
from gtfsrepair.validator.runner import ValidatorLimits, jar_path, sha256_file, validate
from scan.catalog import Dataset, Feed, dataset_dict, datasets_of, read_catalog

MAX_ZIP = 2_000_000_000
SMALL_ZIP = 30_000_000
HISTORY = 12
SAMPLES = 3


def count_rows(feed_zip: Path, name: str) -> int:
    """Return the number of data rows in one file of the feed, 0 when absent."""
    with zipfile.ZipFile(feed_zip) as archive:
        if name not in archive.namelist():
            return 0
        with archive.open(name) as handle:
            return max(0, sum(1 for line in handle if line.strip()) - 1)


def scan_dataset(dataset: Dataset, work: Path, heap: str) -> dict[str, Any]:
    """Download, check the hash, validate, and return the result row."""
    feed_zip = work / "feed.zip"
    download(dataset.url, feed_zip, MAX_ZIP)
    digest = sha256_file(feed_zip)
    if digest != dataset.sha256:
        raise FeedHashMismatchError(digest)
    started = time.monotonic()
    report = validate(feed_zip, work / "out", ValidatorLimits(heap, 2400))
    return {
        "dataset": dataset_dict(dataset),
        "zip_bytes": feed_zip.stat().st_size,
        "trips": count_rows(feed_zip, "trips.txt"),
        "validator": report.version,
        "errors": report.errors,
        "samples": {code: rows[:SAMPLES] for code, rows in report.samples.items()},
        "seconds": round(time.monotonic() - started, 2),
    }


def scan_feed(feed: Feed, heap: str) -> dict[str, Any]:
    """Scan the newest dated dataset of a feed; a failure is a row, never a crash."""
    row: dict[str, Any] = {
        "feed_id": feed.feed_id,
        "provider": feed.provider,
        "country": feed.country,
        "subdivision": feed.subdivision,
    }
    if not feed.mirrored:
        return row | {"status": "no_dated_dataset"}
    try:
        history = datasets_of(feed.feed_id)
        row["history"] = [dataset_dict(item) for item in history[:HISTORY]]
        if not history:
            return row | {"status": "no_dated_dataset"}
        with tempfile.TemporaryDirectory() as work:
            row |= scan_dataset(history[0], Path(work), heap)
    except GtfsRepairError as exc:
        return row | {"status": exc.code, "detail": exc.detail[:300]}
    except (zipfile.BadZipFile, OSError, ValueError, KeyError) as exc:
        return row | {"status": "scan_error", "detail": f"{type(exc).__name__}: {exc}"[:300]}
    return row | {"status": "fail" if row["errors"] else "pass"}


def main() -> int:
    """Run one shard and write one JSON line per feed."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--shard", type=int, required=True)
    parser.add_argument("--shards", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    feeds = read_catalog(args.catalog)[args.shard :: args.shards]
    feeds = feeds[: args.limit] if args.limit else feeds
    jar_path()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    retry: list[Feed] = []
    with args.out.open("w", encoding="utf-8") as sink:
        with ThreadPoolExecutor(3) as pool:
            rows = pool.map(lambda feed: scan_feed(feed, "3g"), feeds)
            for feed, row in zip(feeds, rows, strict=True):
                if row["status"] in {"validator_out_of_memory", "validator_failed"}:
                    retry.append(feed)
                    continue
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
        for feed in retry:
            row = scan_feed(feed, "12g")
            sink.write(json.dumps(row, ensure_ascii=False) + "\n")
    sys.stdout.write(f"{len(feeds)} feeds, {len(retry)} on the large heap\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
