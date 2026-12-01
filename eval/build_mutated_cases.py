"""Makes choice cases by breaking valid feeds in a known way. The label is the value before.

Two mutations, both with 2 or more candidates and an answer the feed still supports:
  typo    an id that other rows use is changed by one character (foreign_key_violation)
  origin  a stop between two located stops is moved to 0, 0 and has a same-name twin
Feeds: valid feeds of a committed scan, drawn with a seed.

python -m eval.build_mutated_cases --scan scan/results/2026-12-01 --seed 7 --count 30
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import tempfile
from pathlib import Path
from typing import Any

from gtfsrepair.errors import GtfsRepairError
from gtfsrepair.http.client import download
from gtfsrepair.orchestrator.refine import case_to_json
from gtfsrepair.repairs.base import RepairContext
from gtfsrepair.repairs.families import detect
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report, sha256_file
from gtfsrepair.validator.stream import FileEdits

MAX_ZIP = 5_000_000
PER_FEED = 2
FK = "foreign_key_violation"
ORIGIN = "point_near_origin"
Case = dict[str, Any]


def mutate_id(feed: FeedState, chance: random.Random) -> tuple[FeedState, str, str] | None:
    """Change one character of the route_id of one trip."""
    context = RepairContext(feed, Report())
    rows = [(row, v[0]) for row, v in context.table("trips.txt", "route_id") if len(v[0]) > 3]
    if not rows:
        return None
    row, value = chance.choice(rows)
    at = chance.randrange(len(value))
    wrong = value[:at] + chance.choice("0123456789ABCDEF") + value[at + 1 :]
    if wrong in {v for _, (v,) in context.table("routes.txt", "route_id")}:
        return None
    edits = FileEdits()
    edits.set_cell(row, "route_id", wrong)
    return feed.apply({"trips.txt": edits}), wrong, value


def mutate_place(feed: FeedState, chance: random.Random) -> tuple[FeedState, str, str] | None:
    """Move one stop that has a same-name twin to 0, 0."""
    context = RepairContext(feed, Report())
    names = ("stop_id", "stop_name", "stop_lat", "stop_lon")
    stops = [(row, v) for row, v in context.table("stops.txt", *names) if v[2] and v[3]]
    seen: dict[str, int] = {}
    for _, values in stops:
        seen[values[1]] = seen.get(values[1], 0) + 1
    pool = [(row, v) for row, v in stops if seen[v[1]] >= 2]
    if not pool:
        return None
    row, values = chance.choice(pool)
    edits = FileEdits()
    edits.set_cell(row, "stop_lat", "0")
    edits.set_cell(row, "stop_lon", "0")
    truth = f"{float(values[2]):.6f} {float(values[3]):.6f}"
    return feed.apply({"stops.txt": edits}), values[0], truth


def case_of(feed: FeedState, code: str, wrong: str) -> Case | None:
    """Return the case the product makes of a mutation, when it has 2 or more candidates."""
    named = [{"childFilename": "trips.txt", "childFieldName": "route_id"}]
    report = Report(errors={code: 1}, samples={code: named if code == FK else [{}]})
    family = "foreign_keys" if code == FK else "near_origin"
    outcome, _ = detect(family, RepairContext(feed, report))
    for case in outcome.cases:
        plain = case_to_json(case)
        plain.pop("edits")
        if code == FK and plain["old_value"] == wrong:
            return plain
        if code == ORIGIN and plain["first"]["key"]["stop_id"] == wrong:
            return plain
    return None


def label_of(case: Case, code: str, truth: str) -> dict[str, Any]:
    """Return the label: the candidate equal to the value before the mutation."""
    from gtfsrepair.repairs.geometry import meters  # noqa: PLC0415

    for index, item in enumerate(case["candidates"]):
        if code == FK and item["value"] == truth:
            return {"kind": "value", "index": index, "value": truth}
    if code == ORIGIN:
        place = tuple(float(v) for v in truth.split(" "))
        gaps = [
            meters((place[0], place[1]), (float(a), float(b)))
            for a, b in (item["value"].split(" ") for item in case["candidates"])
        ]
        best = min(range(len(gaps)), key=gaps.__getitem__)
        if gaps[best] <= 60:
            return {"kind": "value", "index": best, "value": truth}
    return {"kind": "unknown", "why": "the true value is not among the candidates"}


def main() -> int:
    """Build the set."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", type=Path, required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--out", type=Path, default=Path("eval/choices/mutated"))
    args = parser.parse_args()
    chance = random.Random(args.seed)  # noqa: S311 - a seeded draw must be repeatable
    lines = (args.scan / "feeds.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [json.loads(line) for line in lines]
    valid = [r for r in rows if r["status"] == "pass" and r["zip_bytes"] < MAX_ZIP]
    chance.shuffle(valid)
    found: list[Case] = []
    for row in valid:
        if len(found) >= args.count:
            break
        with tempfile.TemporaryDirectory() as work:
            try:
                path = download(row["dataset"]["url"], Path(work) / "f.zip", MAX_ZIP)
                if sha256_file(path) != row["dataset"]["sha256"]:
                    continue
                feed = FeedState.unpack(path, BlobStore(Path(work) / "b"))
            except GtfsRepairError:
                continue
            for code, mutate in ((FK, mutate_id), (ORIGIN, mutate_place)):
                made = mutate(feed, chance)
                case = case_of(made[0], code, made[1]) if made else None
                if made is None or case is None or len(found) >= args.count:
                    continue
                source = {"feed_id": row["feed_id"], "dataset": row["dataset"]["dataset_id"]}
                label = label_of(case, code, made[2])
                if label["kind"] == "value":
                    found.append({"case": case, "label": label, "source": source})
        sys.stdout.write(f"{len(found)}\n")
    args.out.mkdir(parents=True, exist_ok=True)
    body = "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in found)
    (args.out / "cases.jsonl").write_text(body, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
