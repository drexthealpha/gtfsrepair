"""Merges scan shards into scan/results/<date>/: feeds.jsonl, summary.json and table.md."""

from __future__ import annotations

import argparse
import gzip
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gtfsrepair.repairs.scope import IN_SCOPE
from gtfsrepair.validator.runner import JAR_SHA256, VERSION, sha256_file


def summarize(rows: list[dict[str, Any]], catalog_sha256: str) -> dict[str, Any]:
    """Count feeds by status, and per notice code the failing feeds and their trips."""
    failing = [row for row in rows if row["status"] == "fail"]
    codes: dict[str, dict[str, int]] = {}
    for row in failing:
        for code, total in row["errors"].items():
            entry = codes.setdefault(code, {"feeds": 0, "notices": 0, "trips_in_feeds": 0})
            entry["feeds"] += 1
            entry["notices"] += total
            entry["trips_in_feeds"] += row["trips"]
    ordered = dict(sorted(codes.items(), key=lambda item: (-item[1]["feeds"], item[0])))
    scoped = [row for row in failing if set(row["errors"]) <= IN_SCOPE]
    touched = [row for row in failing if set(row["errors"]) & IN_SCOPE]
    return {
        "scanned_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "validator": {"version": VERSION, "jar_sha256": JAR_SHA256},
        "catalog_sha256": catalog_sha256,
        "feeds_in_catalog": len(rows),
        "feeds_validated": sum(row["status"] in {"fail", "pass"} for row in rows),
        "feeds_failing": len(failing),
        "trips_in_failing_feeds": sum(row["trips"] for row in failing),
        "failing_with_an_in_scope_code": len(touched),
        "failing_with_only_in_scope_codes": len(scoped),
        "status": dict(Counter(row["status"] for row in rows).most_common()),
        "codes": ordered,
    }


def table(summary: dict[str, Any]) -> str:
    """Render the per-code table."""
    lines = [
        f"{summary['feeds_failing']} of {summary['feeds_validated']} validated feeds fail "
        f"gtfs-validator v{VERSION} ({summary['scanned_at']}).",
        "",
        "| Notice code | Failing feeds | Notices | Trips in those feeds | In scope |",
        "|---|---:|---:|---:|---|",
    ]
    for code, entry in summary["codes"].items():
        scope = "yes" if code in IN_SCOPE else "no"
        lines.append(
            f"| `{code}` | {entry['feeds']:,} | {entry['notices']:,} "
            f"| {entry['trips_in_feeds']:,} | {scope} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    """Merge every shard file under --shards."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shards", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rows = [
        json.loads(line)
        for path in sorted(args.shards.rglob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    rows.sort(key=lambda row: row["feed_id"])
    args.out.mkdir(parents=True, exist_ok=True)
    history = [
        {"feed_id": row["feed_id"], "history": row.pop("history")}
        for row in rows
        if "history" in row
    ]
    with gzip.GzipFile(args.out / "history.jsonl.gz", "wb", mtime=0) as packed:
        for item in history:
            packed.write((json.dumps(item, separators=(",", ":")) + "\n").encode())
    body = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (args.out / "feeds.jsonl").write_text(body, encoding="utf-8", newline="\n")
    summary = summarize(rows, sha256_file(args.catalog))
    (args.out / "summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    (args.out / "table.md").write_text(table(summary), encoding="utf-8", newline="\n")
    sys.stdout.write(table(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
