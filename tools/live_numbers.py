"""Turns a Playwright JSON report of the live site into one result file.

python -m tools.live_numbers --report report.json --url <live> --out eval/results/live-<date>.json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

RERUN = "finished steps run again"


def specs(suites: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Yield every spec of nested suites."""
    for suite in suites:
        yield from suite.get("specs", [])
        yield from specs(suite.get("suites", []))


EXPECTED = (
    "Big Blue Bus",
    "resumes",
    "after its Claude choice",
    "replays from an earlier checkpoint",
    "a Claude choice on ./ ",
    "fault=429",
)


def collect(report: dict[str, Any]) -> tuple[list[dict[str, Any]], list[int], list[str]]:
    """Rows of run tests, rerun counts, and names of skipped tests."""
    rows: list[dict[str, Any]] = []
    again: list[int] = []
    skipped: list[str] = []
    for spec in specs(report["suites"]):
        for test in spec["tests"]:
            name = f"{spec['title']} ({test['projectName']})"
            if not test["results"] or test["results"][-1]["status"] == "skipped":
                skipped.append(name)
                continue
            last = test["results"][-1]
            rows.append(
                {
                    "name": name,
                    "passed": last["status"] == "passed",
                    "seconds": last["duration"] / 1000,
                }
            )
            notes = test.get("annotations", []) + last.get("annotations", [])
            again += [int(n["description"]) for n in notes if n["type"] == RERUN]
    return rows, again, skipped


def all_passed(rows: list[dict[str, Any]], part: str) -> bool:
    """True when some row names the part and every such row passed."""
    chosen = [row for row in rows if part in row["name"]]
    return bool(chosen) and all(row["passed"] for row in chosen)


def any_passed(rows: list[dict[str, Any]], *parts: str) -> bool:
    """True when a passed row names every part."""
    return any(row["passed"] and all(p in row["name"] for p in parts) for row in rows)


def missing(rows: list[dict[str, Any]]) -> list[str]:
    """Expected parts no row names."""
    return [part for part in EXPECTED if not any(part in row["name"] for row in rows)]


def summary(rows: list[dict[str, Any]], again: list[int], skipped: list[str]) -> dict[str, Any]:
    """The result body without run and url."""
    return {
        "tests": len(rows),
        "passed": sum(row["passed"] for row in rows),
        "resume_passed": all_passed(rows, "resumes"),
        "finished_steps_run_again": max(again) if again else None,
        "skipped": skipped,
        "missing": missing(rows),
        "phone_repair": any_passed(rows, "Big Blue Bus", "(phone)"),
        "fault_passed": all_passed(rows, "a Claude choice"),
        "replay_passed": any_passed(rows, "replays from an earlier checkpoint"),
        "resume_after_choice": any_passed(rows, "after its Claude choice"),
        "journeys": rows,
    }


def main() -> int:
    """Write the file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", default="")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    body = {"run": args.run, "url": args.url, **summary(*collect(report))}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write(json.dumps({k: v for k, v in body.items() if k != "journeys"}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
