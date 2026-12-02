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


def main() -> int:
    """Write the file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", default="")
    args = parser.parse_args()
    report = json.loads(args.report.read_text(encoding="utf-8"))
    rows, again, skipped = [], [], []
    for spec in specs(report["suites"]):
        for test in spec["tests"]:
            status = test["results"][-1]["status"] if test["results"] else "skipped"
            if status != "skipped":
                seconds = test["results"][-1]["duration"] / 1000
                name = f"{spec['title']} ({test['projectName']})"
                rows.append({"name": name, "passed": status == "passed", "seconds": seconds})
                notes = test.get("annotations", []) + test["results"][-1].get("annotations", [])
                again += [int(n["description"]) for n in notes if n["type"] == RERUN]
            else:
                skipped.append(f"{spec['title']} ({test['projectName']})")
    resume = [row for row in rows if "resumes" in row["name"]]
    fault = [row for row in rows if "a Claude choice" in row["name"]]
    body = {
        "run": args.run,
        "url": args.url,
        "tests": len(rows),
        "passed": sum(row["passed"] for row in rows),
        "resume_passed": bool(resume) and all(row["passed"] for row in resume),
        "finished_steps_run_again": max(again) if again else None,
        "skipped": skipped,
        "missing": [
            part
            for part in (
                "Big Blue Bus",
                "resumes",
                "after its Claude choice",
                "replays from an earlier checkpoint",
                "a Claude choice on ./ ",
                "fault=429",
            )
            if not any(part in row["name"] for row in rows)
        ],
        "phone_repair": any(
            "Big Blue Bus" in row["name"] and "(phone)" in row["name"] and row["passed"]
            for row in rows
        ),
        "fault_passed": bool(fault) and all(row["passed"] for row in fault),
        "replay_passed": any(
            "replays from an earlier checkpoint" in row["name"] and row["passed"] for row in rows
        ),
        "resume_after_choice": any(
            "after its Claude choice" in row["name"] and row["passed"] for row in rows
        ),
        "journeys": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write(json.dumps({k: v for k, v in body.items() if k != "journeys"}) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
