"""Merges one comparison file per feed into eval/results/compare-<name>-<date>.json.

python -m eval.merge_compare --shards downloaded/ --name eval --date 2026-12-02
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    """Merge."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=Path, required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--date", required=True)
    parser.add_argument("--run", default="")
    args = parser.parse_args()
    results: list[dict[str, Any]] = []
    at = ""
    for path in sorted(args.shards.rglob("*.json")):
        body = json.loads(path.read_text(encoding="utf-8"))
        at = max(at, body["at"])
        results += body["results"]
    results.sort(key=lambda row: row["feed_id"])
    merged = {"at": at, "run": args.run, "results": results}
    out = ROOT / "eval" / "results" / f"compare-{args.name}-{args.date}.json"
    out.write_text(json.dumps(merged, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write(f"{len(results)} feeds\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
