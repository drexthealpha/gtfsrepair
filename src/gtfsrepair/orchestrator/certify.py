"""Seals a job: the output zip, the change list, and the certificate that ties them together."""

from __future__ import annotations

import json
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from gtfsrepair.orchestrator.checkpoint import NodeOutput
from gtfsrepair.orchestrator.refine import Progress
from gtfsrepair.protocol import Certificate, ValidatorRef
from gtfsrepair.repairs.base import ChangeRow
from gtfsrepair.repairs.changes import read_changes, write_changes
from gtfsrepair.repairs.rules import REFERENCE, anchor_of, notices, sections
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import JAR_SHA256, VERSION, sha256_file

KEY_PATTERN = re.compile(rb"sk-ant-[A-Za-z0-9_-]{8,}")


def check_citations(path: Path) -> dict[str, Any]:
    """I3: every change has a known notice code, an exact rule quote and the file's own anchor."""
    rules, lines = read_changes(path)
    good = [rule_is_cited(rule) for rule in rules]
    total = cited = 0
    for line in lines:
        total += 1
        cited += good[line["rule"]]
    return {"pass": cited == total, "changes": total, "cited": cited}


def rule_is_cited(rule: dict[str, Any]) -> bool:
    """Return True when the quote is on the page under the right anchor."""
    page, _, anchor = rule["gtfs_reference_url"].partition("#")
    section = sections().get(anchor)
    allowed = {anchor_of(rule["file"])}
    if rule["notice_code"] == "invalid_line_ending":
        allowed = {"file-requirements"}
    return (
        page == REFERENCE
        and rule["notice_code"] in notices()
        and section is not None
        and anchor in allowed
        and rule["rule_quote"] in section["text"]
    )


def holds_key(paths: list[Path]) -> bool:
    """I6: return True when any file holds something shaped like an Anthropic key."""
    for path in paths:
        with path.open("rb") as handle:
            tail = b""
            while block := handle.read(1 << 20):
                if KEY_PATTERN.search(tail + block):
                    return True
                tail = block[-64:]
    return False


Verdict = Literal["repaired", "improved", "unchanged", "already_valid"]


def verdict_of(before: dict[str, int], after: dict[str, int], changes: int) -> Verdict:
    """I4: 'repaired' needs 0 errors after and at least one before."""
    if not before:
        return "already_valid"
    if not after:
        return "repaired"
    return "improved" if changes else "unchanged"


def certify(
    job_id: str,
    blobs: BlobStore,
    source: tuple[str, Progress, str],
    reports: tuple[dict[str, Any], dict[str, Any]],
    found: tuple[list[ChangeRow], dict[str, dict[str, Any]]],
) -> NodeOutput:
    """Write the three files, store them, and return their hashes.

    `source` is the input zip, the files, and their stored output zip when it was written
    already (else empty).
    """
    (input_zip, progress, ready), (changes, checks) = source, found
    before, after = reports[0]["errors"], reports[1]["errors"]
    open_codes = set(after)
    asked_for = [item for item in progress.decisions if item["notice_code"] in open_codes]
    with tempfile.TemporaryDirectory(dir=blobs.root) as work:
        folder = Path(work)
        feed = FeedState(blobs, progress.files)
        written = ready or (blobs.put(feed.write_zip(folder / "output.zip")) if changes else "")
        out_zip = written if changes else input_zip
        count = write_changes(folder / "changes.json", changes)
        citations = check_citations(folder / "changes.json")
        listed = blobs.put(folder / "changes.json")
        decisions = folder / "agency_decisions.json"
        decisions.write_text(json.dumps(asked_for, indent=1), encoding="utf-8")
        verdict = verdict_of(before, after, count)
        checks |= {
            "I3_citations": citations,
            "I4_verdict": {"pass": (verdict == "repaired") <= (not after)},
            "I5_input_untouched": {"pass": sha256_file(blobs.path(input_zip)) == input_zip},
            "I6_no_key_leak": {"pass": not holds_key([folder / "changes.json", decisions])},
        }
        certificate = Certificate(
            schema="gtfsrepair.certificate/1",
            job_id=job_id,
            created_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            input_zip_sha256=input_zip,
            output_zip_sha256=out_zip,
            change_list_sha256=listed,
            validator=ValidatorRef(version=VERSION, jar_sha256=JAR_SHA256),
            errors_before=before,
            errors_after=after,
            invariants=checks,
            verdict=verdict,
            changes=count,
            agency_decisions=len(asked_for),
        )
        body = certificate.model_dump_json(by_alias=True, indent=2) + "\n"
        sealed = blobs.put_bytes(body.encode())
        asked = blobs.put(decisions)
    files = {
        "input.zip": input_zip,
        "output.zip": out_zip,
        "changes.json": listed,
        "certificate.json": sealed,
        "agency_decisions.json": asked,
    }
    data = {
        "files": files,
        "verdict": verdict,
        "changes": count,
        "agency_decisions": len(asked_for),
        "trips": checks["I1_no_loss"]["trips"],
        "invariants": {name: item["pass"] for name, item in checks.items()},
    }
    return NodeOutput(data, sorted(set(files.values())))
