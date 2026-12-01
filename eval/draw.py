"""Draws eval feeds from a committed scan by rule, not by hand.

Frame: failing feeds whose every ERROR code is in scope, zip under 40 MB. A feed belongs to the
stratum of its rarest code. Strata are visited in turn, from the most to the least common code; each
visit draws one feed at random with the given seed. The first 3 draws come from the
shape_dist_traveled family. Feeds of --exclude are never drawn.

python -m eval.draw --scan scan/results/2026-12-01 --seed 20261201 --count 20 --out eval/feeds
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from gtfsrepair.repairs.scope import IN_SCOPE, SHAPE_DIST_CODES

MAX_ZIP = 40_000_000
SHAPE_MINIMUM = 3
Row = dict[str, Any]


def frame(scan: Path, exclude: set[str]) -> list[Row]:
    """Return the feeds that may be drawn, in a fixed order."""
    lines = (scan / "feeds.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    return [
        row
        for row in rows
        if row["status"] == "fail"
        and set(row["errors"]) <= IN_SCOPE
        and row["zip_bytes"] < MAX_ZIP
        and row["feed_id"] not in exclude
    ]


def draw(rows: list[Row], seed: int, count: int) -> list[Row]:
    """Return `count` feeds by the rule above."""
    common = Counter(code for row in rows for code in row["errors"])
    strata: dict[str, list[Row]] = {}
    for row in rows:
        rarest = min(row["errors"], key=lambda code: (common[code], code))
        strata.setdefault(rarest, []).append(row)
    order = sorted(strata, key=lambda code: (-common[code], code))
    chance = random.Random(seed)  # noqa: S311 - a seeded draw must be repeatable
    for items in strata.values():
        items.sort(key=lambda row: str(row["feed_id"]))
        chance.shuffle(items)
    drawn: list[Row] = []
    shape = [code for code in order if code in SHAPE_DIST_CODES]
    queue = shape[:SHAPE_MINIMUM] + [code for code in order if code not in shape[:SHAPE_MINIMUM]]
    while len(drawn) < count and any(strata.values()):
        for code in queue:
            if strata[code] and len(drawn) < count:
                drawn.append(strata[code].pop())
    return drawn


def lock(row: Row, rank: int) -> Row:
    """Return the committed pin of one feed."""
    return {
        "rank": rank,
        "feed_id": row["feed_id"],
        "provider": row["provider"],
        "dataset_id": row["dataset"]["dataset_id"],
        "url": row["dataset"]["url"],
        "sha256": row["dataset"]["sha256"],
        "zip_bytes": row["zip_bytes"],
        "trips": row["trips"],
        "errors": row["errors"],
        "expected": {"errors_after": 0, "invariants": "I1 to I8 true"},
    }


def main() -> int:
    """Write feeds.lock."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exclude", type=Path, action="append", default=[])
    args = parser.parse_args()
    known: set[str] = set()
    for path in args.exclude:
        known |= {item["feed_id"] for item in json.loads(path.read_text("utf-8"))["feeds"]}
    rows = frame(args.scan, known)
    feeds = [lock(row, at) for at, row in enumerate(draw(rows, args.seed, args.count), 1)]
    body = {"scan": args.scan.as_posix(), "seed": args.seed, "frame": len(rows), "feeds": feeds}
    args.out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(body, indent=1, ensure_ascii=False) + "\n"
    (args.out / "feeds.lock").write_text(text, encoding="utf-8", newline="\n")
    for item in feeds:
        sys.stdout.write(f"{item['rank']} {item['feed_id']} {item['errors']}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
