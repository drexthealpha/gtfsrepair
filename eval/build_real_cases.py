"""Finds real choice cases whose answer is in the agency's own next dataset.

Dataset N fails v9.0.0 with an in-scope code and the next dataset N+1 of the same feed has fewer of
it. A case is kept when the deterministic tools give 2 or more candidates on N. The label is what
N+1 holds for the same key: value, removed, or unknown.

python -m eval.build_real_cases --scan scan/results/2026-12-01 --out out/0.jsonl
"""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import download, get_text
from gtfsrepair.orchestrator.refine import case_to_json
from gtfsrepair.repairs.base import ChoiceCase, RepairContext
from gtfsrepair.repairs.families import FAMILIES, detect, plan
from gtfsrepair.repairs.geometry import meters
from gtfsrepair.repairs.scope import IN_SCOPE
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report, sha256_file, validate

CHOICE_FAMILIES = {
    "duplicates",
    "required",
    "foreign_keys",
    "near_origin",
    "transfer_count",
    "blocks",
}
CHOICE_CODES = frozenset().union(*(item.codes for item in FAMILIES if item.name in CHOICE_FAMILIES))
MAX_ZIP = 150_000_000
PLACE_M = 150.0
RULE_SHARE = 0.95
MIN_KEYS = 10


@dataclass(frozen=True)
class Pair:
    """Dataset N and N+1 of one feed."""

    feed_id: str
    old: dict[str, Any]
    new: dict[str, Any]


def history(scan: Path) -> Iterator[Pair]:
    """Yield consecutive datasets where the error count fell."""
    with gzip.open(scan / "history.jsonl.gz", "rt", encoding="utf-8") as lines:
        for line in lines:
            row = json.loads(line)
            for new, old in pairwise(row["history"]):
                if old["errors"] > new["errors"] and old["report_url"] and new["report_url"]:
                    yield Pair(row["feed_id"], old, new)


def codes_of(url: str) -> dict[str, int]:
    """Return the error codes of a published report."""
    raw = json.loads(get_text(url))
    return {
        item["code"]: int(item["totalNotices"])
        for item in raw.get("notices", [])
        if item["severity"] == "ERROR"
    }


def fell(pair: Pair) -> bool:
    """Return True when a choice code of N has fewer notices in N+1."""
    old, new = codes_of(pair.old["report_url"]), codes_of(pair.new["report_url"])
    return any(code in CHOICE_CODES and total > new.get(code, 0) for code, total in old.items())


def load(dataset: dict[str, Any], work: Path) -> tuple[RepairContext, Report]:
    """Download a dataset, check its sha256, validate it with v9.0.0."""
    work.mkdir(parents=True)
    path = download(dataset["url"], work / "feed.zip", MAX_ZIP)
    if sha256_file(path) != dataset["sha256"]:
        raise GtfsRepairError(dataset["url"])
    report = validate(path, work / "out")
    feed = FeedState.unpack(path, BlobStore(work / "blobs"))
    return RepairContext(feed, report), report


def rows_by_key(
    context: RepairContext, file: str, key: list[str]
) -> dict[tuple[str, ...], list[dict[str, str]]]:
    """Return the rows of a file grouped by key."""
    header = context.feed.header(file)
    found: dict[tuple[str, ...], list[dict[str, str]]] = {}
    for _, values in context.table(file, *header):
        row = dict(zip(header, values, strict=True))
        found.setdefault(tuple(row.get(name, "") for name in key), []).append(row)
    return found


def label_of(case: dict[str, Any], old: RepairContext, new: RepairContext) -> dict[str, Any]:
    """Read the agency's own answer out of N+1."""
    code = case["notice_code"]
    if code == "block_trips_with_overlapping_stop_times":
        return _block_label(case, new)
    if code == "point_near_origin":
        return _place_label(case, new)
    if code == "duplicate_key":
        return _row_label(case, old, new)
    return _cell_label(case, new)


def _unknown(why: str) -> dict[str, Any]:
    return {"kind": "unknown", "why": why}


def _block_label(case: dict[str, Any], new: RepairContext) -> dict[str, Any]:
    if case["case_id"].startswith("block_trips_with_overlapping_stop_times:all"):
        return _unknown("a rule for the whole feed")
    blocks = dict(
        (trip, block) for _, (trip, block) in new.table("trips.txt", "trip_id", "block_id")
    )
    ids = [item["value"] for item in case["candidates"]]
    present = [trip for trip in ids if trip in blocks]
    if not present:
        return _unknown("both trips have other ids in N+1")
    if len(present) == 1:
        gone = next(trip for trip in ids if trip not in blocks)
        return {"kind": "removed", "value": gone}
    moved = [trip for trip in ids if blocks[trip] != case["old_value"]]
    if len(moved) == 1:
        return {"kind": "value", "index": ids.index(moved[0]), "value": moved[0]}
    if len(moved) == 2 and blocks[ids[0]] == blocks[ids[1]]:
        return _unknown("both trips moved together")
    return _unknown("N+1 moved both trips or none")


def _place_label(case: dict[str, Any], new: RepairContext) -> dict[str, Any]:
    stop = case["first"]["key"]["stop_id"]
    for _, (stop_id, lat, lon) in new.table("stops.txt", "stop_id", "stop_lat", "stop_lon"):
        if stop_id != stop:
            continue
        place = float(lat or 0), float(lon or 0)
        gaps = []
        for item in case["candidates"]:
            a, b = item["value"].split(" ")
            gaps.append(meters(place, (float(a), float(b))))
        best = min(range(len(gaps)), key=gaps.__getitem__)
        if gaps[best] <= PLACE_M:
            return {"kind": "value", "index": best, "value": f"{lat} {lon}"}
        return _unknown(f"N+1 puts the stop {gaps[best]:.0f} m from every candidate")
    return {"kind": "removed", "value": stop}


def _row_label(case: dict[str, Any], old: RepairContext, new: RepairContext) -> dict[str, Any]:
    first = case["first"]
    names = list(first["key"])
    key = tuple(first["key"].values())
    then = rows_by_key(new, first["file"], names).get(key, [])
    if not then:
        return {"kind": "removed", "value": str(first["key"])}
    if len(then) > 1:
        return _unknown("N+1 repeats the key too")
    header = old.feed.header(first["file"])
    rows = dict(old.table(first["file"], *header))
    for index, item in enumerate(case["candidates"]):
        row = dict(zip(header, rows[int(item["value"])], strict=True))
        if all(then[0].get(name, "") == value for name, value in row.items()):
            return {"kind": "value", "index": index, "value": item["value"]}
    return _unknown("N+1 holds another row for the key")


def _rule_label(case: ChoiceCase, old: RepairContext, new: RepairContext) -> dict[str, Any]:
    """The rule whose kept rows are the rows of N+1 for nearly every key, when only one is."""
    file = case.cells[0].file
    names = list(case.cells[0].key)
    then = rows_by_key(new, file, names)
    header = old.feed.header(file)
    at = [header.index(name) for name in names]
    rows: dict[tuple[str, ...], dict[int, dict[str, str]]] = {}
    for number, values in old.table(file, *header):
        key = tuple(values[index] for index in at)
        rows.setdefault(key, {})[number] = dict(zip(header, values, strict=True))
    shares = []
    for option in case.candidates:
        dropped: dict[tuple[str, ...], set[int]] = {}
        for cell, _, _ in case.edits_for(option):
            dropped.setdefault(tuple(cell.key.values()), set()).add(cell.row)
        scored = [key for key in dropped if len(then.get(key, [])) == 1]
        hits = sum(
            any(
                all(then[key][0].get(name, "") == value for name, value in row.items())
                for number, row in rows[key].items()
                if number not in dropped[key]
            )
            for key in scored
        )
        shares.append((hits / len(scored) if len(scored) >= MIN_KEYS else 0.0, len(scored)))
    good = [index for index, (share, _) in enumerate(shares) if share >= RULE_SHARE]
    if len(good) != 1:
        return _unknown(f"rules agree with N+1 for {[round(share, 2) for share, _ in shares]}")
    index = good[0]
    return {"kind": "value", "index": index, "value": case.candidates[index].value}


def _cell_label(case: dict[str, Any], new: RepairContext) -> dict[str, Any]:
    first = case["first"]
    names = [name for name in first["key"] if name != case["column"]]
    if not names:
        return _unknown("the row has no key of its own")
    key = tuple(first["key"][name] for name in names)
    then = rows_by_key(new, first["file"], names).get(key, [])
    if not then:
        return {"kind": "removed", "value": str(first["key"])}
    values = {row.get(case["column"], "") for row in then}
    for index, item in enumerate(case["candidates"]):
        if values == {item["value"]}:
            return {"kind": "value", "index": index, "value": item["value"]}
    return _unknown(f"N+1 holds {sorted(values)[:3]}")


def cases_of(pair: Pair, work: Path) -> list[dict[str, Any]]:
    """Return the labelled cases of one pair."""
    old, report = load(pair.old, work / "old")
    new, later = load(pair.new, work / "new")
    better = {c for c in report.errors if report.errors[c] > later.errors.get(c, 0)} & IN_SCOPE
    found = []
    for name in plan({code: report.errors[code] for code in better}):
        if name not in CHOICE_FAMILIES:
            continue
        outcome, _ = detect(name, old)
        for case in outcome.cases:
            if case.notice_code not in better:
                continue
            plain = case_to_json(case)
            plain.pop("edits")
            whole = ":all:" in plain["case_id"] and case.notice_code == "duplicate_key"
            label = _rule_label(case, old, new) if whole else label_of(plain, old, new)
            found.append(
                {
                    "case": plain,
                    "label": label,
                    "source": {
                        "feed_id": pair.feed_id,
                        "dataset": pair.old["dataset_id"],
                        "dataset_sha256": pair.old["sha256"],
                        "next_dataset": pair.new["dataset_id"],
                        "next_dataset_sha256": pair.new["sha256"],
                        "errors": report.errors,
                        "next_errors": later.errors,
                    },
                }
            )
    return found


def main() -> int:
    """Run one shard."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", type=Path, required=True)
    parser.add_argument("--shard", type=int, default=0)
    parser.add_argument("--shards", type=int, default=1)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    pairs = list(history(args.scan))[args.shard :: args.shards]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as sink:
        for pair in pairs:
            note: dict[str, Any] = {"pair": [pair.old["dataset_id"], pair.new["dataset_id"]]}
            try:
                if not fell(pair):
                    continue
                with tempfile.TemporaryDirectory() as work:
                    found = cases_of(pair, Path(work))
                note["cases"] = len(found)
                for item in found:
                    sink.write(json.dumps(item, ensure_ascii=False) + "\n")
                sink.flush()
            except (GtfsRepairError, OSError, ValueError, KeyError) as exc:
                note["error"] = f"{type(exc).__name__}: {exc}"[:200]
            sys.stdout.write(json.dumps(note) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
