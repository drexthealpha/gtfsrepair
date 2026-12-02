"""Merges the shards of a repair run into eval/results/repair-<date>.json and repairs.jsonl.

A feed whose run stopped counts in every total, with all its notices left. When a feed ran
twice, the run that ended counts.

python -m scan.merge_repairs --shards downloaded/ --date 2026-12-02
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from gtfsrepair.repairs.scope import IN_SCOPE, SHAPE_DIST_CODES

ROOT = Path(__file__).resolve().parents[1]
Row = dict[str, Any]


def in_scope(errors: dict[str, int]) -> int:
    """Return the in-scope notices of a report."""
    return sum(total for code, total in errors.items() if code in IN_SCOPE)


def per_code(done: list[Row]) -> dict[str, Row]:
    """Return, per in-scope code, the feeds that had it and how many lost it entirely."""
    table: dict[str, Row] = {}
    for row in done:
        for code in row["errors_before"]:
            if code not in IN_SCOPE:
                continue
            entry = table.setdefault(
                code, {"feeds": 0, "feeds_cleared": 0, "notices": 0, "left": 0}
            )
            entry["feeds"] += 1
            entry["feeds_cleared"] += code not in row["errors_after"]
            entry["notices"] += row["errors_before"][code]
            entry["left"] += row["errors_after"].get(code, 0)
    return dict(sorted(table.items(), key=lambda item: (-item[1]["feeds"], item[0])))


def summarize(rows: list[Row]) -> Row:
    """Return the numbers the site and the README show."""
    done = [row for row in rows if row["status"] == "done"]
    stopped = [row for row in rows if row["status"] != "done"]
    unread = sum(in_scope(row["errors_scanned"]) for row in stopped)
    only = [row for row in rows if row["in_scope_only"]]
    shape = [row for row in only if set(row["errors_scanned"]) <= SHAPE_DIST_CODES]
    rules = {
        (r["file"], r["field"], r["notice_code"]): r for row in done for r in row.get("rules", [])
    }
    return {
        "feeds_run": len(rows),
        "feeds_done": len(done),
        "status": dict(Counter(row["status"] for row in rows)),
        "in_scope_only_feeds": sum(row["in_scope_only"] for row in rows),
        "in_scope_only_repaired": sum(row.get("verdict") == "repaired" for row in only),
        "shape_only_feeds": len(shape),
        "shape_only_repaired": sum(row.get("verdict") == "repaired" for row in shape),
        "feeds_at_zero": sum(row["verdict"] == "repaired" for row in done),
        "stopped": [
            {
                "feed_id": row["feed_id"],
                "status": row["status"],
                "in_scope_notices": in_scope(row["errors_scanned"]),
            }
            for row in stopped
        ],
        "certificates": len(done),
        "certificates_verify": sum(row["certificate_verifies"] for row in done),
        "repaired_with_bad_certificate": sum(
            row["verdict"] == "repaired" and not row["certificate_verifies"] for row in done
        ),
        "trips": sum(row["trips"][0] for row in done),
        "trips_lost": sum(row["trips"][0] - row["trips"][1] for row in done),
        "changes": sum(row["changes"] for row in done),
        "changes_cited": sum(row.get("changes_cited", 0) for row in done),
        "in_scope_notices_before": unread + sum(in_scope(row["errors_before"]) for row in done),
        "in_scope_notices_after": unread
        + sum(min(in_scope(row["errors_after"]), in_scope(row["errors_before"])) for row in done),
        "agency_decisions": sum(row["agency_decisions"] for row in done),
        "dollars": round(sum(row.get("dollars", 0.0) for row in done), 4)
        if any("dollars" in row for row in done)
        else None,
        "codes": per_code(done),
        "rules": [
            {
                "notice_code": r["notice_code"],
                "file": r["file"],
                "field": r["field"],
                "gtfs_reference_url": r["gtfs_reference_url"],
                "rule_quote": r["rule_quote"],
            }
            for _, r in sorted(rules.items())
        ],
    }


def main() -> int:
    """Merge."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=Path, required=True)
    parser.add_argument("--date", required=True)
    parser.add_argument("--commit", default="")
    args = parser.parse_args()
    rows = [
        json.loads(line)
        for path in sorted(args.shards.rglob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    rows.sort(key=lambda row: (row["feed_id"], row["status"] == "done"))
    rows = list({row["feed_id"]: row for row in rows}.values())
    body = {"date": args.date, "commit": args.commit} | summarize(rows)
    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(body, indent=1, ensure_ascii=False) + "\n"
    (out / f"repair-{args.date}.json").write_text(text, encoding="utf-8", newline="\n")
    lines = "".join(
        json.dumps({k: v for k, v in row.items() if k != "rules"}, ensure_ascii=False) + "\n"
        for row in rows
    )
    (out / f"repair-{args.date}.jsonl").write_text(lines, encoding="utf-8", newline="\n")
    sys.stdout.write(json.dumps({k: v for k, v in body.items() if k not in {"rules", "codes"}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
