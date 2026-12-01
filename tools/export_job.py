"""Turns a finished job into files the static pages can show.

python -m tools.export_job --job out/ --data data/ --id big-blue-bus --name "Big Blue Bus"
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from gtfsrepair.repairs.changes import expand, read_changes
from gtfsrepair.store.db import Database

ROOT = Path(__file__).resolve().parents[1]
SMALL = 8_000_000
SHOWN = 1_000
FILES = ("input.zip", "output.zip", "changes.json", "certificate.json", "agency_decisions.json")


def main() -> int:
    """Export one job."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", type=Path, required=True, help="the --out folder of the job")
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--url", default="")
    parser.add_argument("--out", type=Path, default=ROOT / "web" / "recorded")
    args = parser.parse_args()
    result = json.loads((args.job / "result.json").read_text(encoding="utf-8"))
    db = Database(args.data / "gtfsrepair.db")
    job_id = result["job_id"]
    rules, lines = read_changes(args.job / "changes.json")
    changes: list[dict[str, Any]] = []
    for line in lines:
        if len(changes) >= SHOWN:
            break
        text = result.get("explanations", {}).get(line["id"], "")
        change = expand(line, rules).model_copy(update={"explanation": text})
        changes.append(change.model_dump())
    decisions = json.loads((args.job / "agency_decisions.json").read_text(encoding="utf-8"))
    body = {
        "job": {
            "job_id": job_id,
            "status": "done",
            "place": "recorded",
            "request": {"feed_url": args.url, "name": args.name},
            "result": result,
        },
        "events": [item.model_dump() for item in db.events(job_id)],
        "trace": {
            "job_id": job_id,
            "status": "done",
            "place": "recorded",
            "nodes": db.checkpoints(job_id),
        },
        "changes": changes,
        "decisions": decisions[:500],
    }
    target = args.out / args.id
    target.mkdir(parents=True, exist_ok=True)
    (target / "job.json").write_text(
        json.dumps(body, ensure_ascii=False), encoding="utf-8", newline="\n"
    )
    for name in FILES:
        if (args.job / name).stat().st_size <= SMALL:
            shutil.copyfile(args.job / name, target / name)
    index_path = args.out / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else []
    index = [item for item in index if item["id"] != args.id]
    index.append(
        {
            "id": args.id,
            "name": args.name,
            "before": sum(result["errors_before"].values()),
            "after": sum(result["errors_after"].values()),
            "trips": result["trips"],
            "changes": result["changes"],
            "seconds": result["seconds"],
        }
    )
    index_path.write_text(
        json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
