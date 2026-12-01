"""Merges the shards of build_real_cases into eval/choices/real/cases.jsonl.

A case appears once; at most 5 cases per feed and notice code, so no feed decides the score.
At most 20 cases have an unknown label; they are used for validity only.

python -m eval.collect_real_cases --shards downloaded/
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

PER_FEED = 5
MAX_UNKNOWN = 20


def main() -> int:
    """Merge."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("eval/choices/real"))
    args = parser.parse_args()
    cases: list[dict[str, Any]] = []
    for path in sorted(args.shards.rglob("*.jsonl")):
        lines = path.read_text(encoding="utf-8").splitlines()
        cases += [json.loads(line) for line in lines]
    cases.sort(key=lambda c: (c["source"]["feed_id"], c["source"]["dataset"], c["case"]["case_id"]))
    kept: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    counts: Counter[tuple[str, str]] = Counter()
    for item in cases:
        feed, case = item["source"]["feed_id"], item["case"]
        identity = (feed, case["case_id"])
        group = (feed, case["notice_code"])
        if identity in seen or len(case["candidates"]) < 2 or counts[group] >= PER_FEED:
            continue
        unknown = item["label"]["kind"] == "unknown"
        if unknown and (counts[("", "unknown")] >= MAX_UNKNOWN or ":all:" in case["case_id"]):
            continue
        counts[("", "unknown")] += unknown
        seen.add(identity)
        counts[group] += 1
        kept.append(item)
    args.out.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in kept)
    (args.out / "cases.jsonl").write_text(body, encoding="utf-8", newline="\n")
    kinds = Counter((c["case"]["notice_code"], c["label"]["kind"]) for c in kept)
    sys.stdout.write(f"{len(cases)} found, {len(kept)} kept\n")
    for (code, kind), total in sorted(kinds.items()):
        sys.stdout.write(f"{code} {kind} {total}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
