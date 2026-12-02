"""Exports the protocol models to schemas/*.json, one example each.

python -m tools.export_schemas [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import BaseModel

from gtfsrepair.protocol import (
    AgencyDecision,
    Certificate,
    Change,
    Checkpoint,
    ChooseCandidate,
    ExplainChange,
    JobEvent,
    JobRequest,
    JobResult,
)

FOLDER = Path(__file__).resolve().parents[1] / "schemas"
SHA = "715a2c0b0781569d431ef449ad88fe352e887e57271f28219b222267b5999adf"
RULES = "https://gtfs-validator.mobilitydata.org/rules.html#duplicate_key-rule"
PAGE = "https://gtfs.org/documentation/schedule/reference/#fare_rulestxt"
EXAMPLES: dict[str, tuple[type[BaseModel], dict[str, object]]] = {
    "job_request": (
        JobRequest,
        {"feed_url": "https://files.mobilitydatabase.org/feed.zip", "sha256": SHA, "fault": ""},
    ),
    "job_event": (
        JobEvent,
        {
            "job_id": "j_1",
            "seq": 1,
            "at": "2026-12-05T10:00:00Z",
            "node": "validate",
            "text": "17 errors, 3,277 trips",
        },
    ),
    "job_result": (
        JobResult,
        {
            "job_id": "j_1",
            "status": "done",
            "verdict": "repaired",
            "errors_before": {"duplicate_key": 17},
            "errors_after": {},
            "trips": [3277, 3277],
            "changes": 17,
            "agency_decisions": 0,
        },
    ),
    "checkpoint": (
        Checkpoint,
        {
            "job_id": "j_1",
            "round": 1,
            "node": "repair(duplicates)",
            "inputs_sha256": SHA,
            "output_sha256": SHA,
            "ms": 12,
        },
    ),
    "change": (
        Change,
        {
            "change_id": "c1",
            "file": "fare_rules.txt",
            "csv_row_number": 19,
            "key": {"fare_id": "1", "route_id": "4098"},
            "field": "*",
            "old_value": "1,4098,,,",
            "new_value": "",
            "notice_code": "duplicate_key",
            "notice_url": RULES,
            "gtfs_reference_url": PAGE,
            "rule_quote": "Primary key (*)",
            "method": "computed",
            "evidence": "an exact copy of row 2, which is kept",
        },
    ),
    "agency_decision": (
        AgencyDecision,
        {
            "notice_code": "foreign_key_violation",
            "file": "trips.txt",
            "csv_row_number": 2,
            "key": {"trip_id": "T1"},
            "field": "service_id",
            "value": "WK",
            "reason": "8 rows name a service_id that calendar.txt does not hold.",
            "options": ["add the missing row", "remove these rows"],
            "count": 8,
        },
    ),
    "certificate": (
        Certificate,
        {
            "schema": "gtfsrepair.certificate/1",
            "job_id": "j_1",
            "created_at": "2026-12-05T10:00:00Z",
            "input_zip_sha256": SHA,
            "output_zip_sha256": SHA,
            "change_list_sha256": SHA,
            "validator": {"version": "9.0.0", "jar_sha256": SHA},
            "errors_before": {"duplicate_key": 17},
            "errors_after": {},
            "invariants": {"I1_no_loss": {"pass": True, "trips": [3277, 3277]}},
            "verdict": "repaired",
            "changes": 17,
            "agency_decisions": 0,
        },
    ),
    "choose_candidate": (
        ChooseCandidate,
        {
            "choice": 0,
            "reason": "The other rows of the service use exception type 1 on holidays.",
            "rule_quote": (
                "Indicates whether service is available on the date specified in the date field."
            ),
            "confidence": 0.9,
        },
    ),
    "explain_change": (
        ExplainChange,
        {"change_id": "c1", "text": "Row 19 repeated row 2, so it was removed."},
    ),
}


def render(name: str) -> str:
    """Return one schema file with its example."""
    model, example = EXAMPLES[name]
    model.model_validate(example)
    schema = model.model_json_schema() | {"examples": [example]}
    return json.dumps(schema, indent=2) + "\n"


def main() -> int:
    """Write the files, or with --check only compare them."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    FOLDER.mkdir(exist_ok=True)
    stale = []
    for name in EXAMPLES:
        path, body = FOLDER / f"{name}.json", render(name)
        if check and (not path.exists() or path.read_text(encoding="utf-8") != body):
            stale.append(path.name)
        elif not check:
            path.write_text(body, encoding="utf-8", newline="\n")
    if stale:
        sys.stdout.write(f"stale schemas: {', '.join(stale)}; run `just schemas`\n")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
