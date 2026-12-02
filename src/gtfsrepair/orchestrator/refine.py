"""One repair round: run a family, ask for its choices, apply both, keep what is listed exact."""

from __future__ import annotations

import bisect
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from gtfsrepair.protocol import AgencyDecision, Candidate, Method
from gtfsrepair.repairs.base import WHOLE_ROW, Cell, ChangeRow, ChoiceCase, Outcome
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.stream import FileEdits, read_rows

MAX_ROUNDS = 16


@dataclass(frozen=True)
class Answer:
    """The answer to one case. `choice` None means the agency decides."""

    choice: int | None
    reason: str
    confidence: str = ""
    model: str = ""
    note: str = ""


@dataclass
class Progress:
    """What the rounds have built so far. Everything here is stored between nodes."""

    files: dict[str, str]
    dropped: dict[str, list[int]] = field(default_factory=dict)
    changes: list[str] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        """Return plain data."""
        return {
            "files": self.files,
            "dropped": self.dropped,
            "changes": self.changes,
            "decisions": self.decisions,
            "answers": self.answers,
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Progress:
        """Read plain data."""
        return cls(**data)

    def copy(self) -> Progress:
        """Return a deep copy."""
        return Progress.from_json(json.loads(json.dumps(self.to_json())))


def case_to_json(case: ChoiceCase) -> dict[str, Any]:
    """Write a case with the edits of every candidate spelled out."""
    return {
        "case_id": case.case_id,
        "notice_code": case.notice_code,
        "column": case.column,
        "old_value": case.old_value,
        "question": case.question,
        "candidates": [item.model_dump() for item in case.candidates],
        "context": case.context,
        "new_column": case.new_column,
        "rows": len(case.cells),
        "first": _cell(case.cells[0]),
        "edits": [
            [[_cell(cell), old, new] for cell, old, new in case.edits_for(item)]
            for item in case.candidates
        ],
    }


def _cell(cell: Cell) -> dict[str, Any]:
    return {"file": cell.file, "row": cell.row, "key": cell.key, "field": cell.field}


def write_outcome(outcome: Outcome, blobs: BlobStore) -> str:
    """Store a family's computed edits and changes as one blob of JSON lines."""
    part = blobs.root / f"outcome.{id(outcome)}.part"
    with part.open("w", encoding="utf-8", newline="\n") as out:
        for name, edits in outcome.edits.items():
            for row, cells in edits.cells.items():
                out.write(json.dumps(["cell", name, row, cells]) + "\n")
            if edits.drops:
                out.write(json.dumps(["drops", name, sorted(edits.drops)]) + "\n")
            if edits.new_columns:
                out.write(json.dumps(["columns", name, edits.new_columns]) + "\n")
            if edits.added:
                out.write(json.dumps(["added", name, edits.added]) + "\n")
        for change in outcome.changes:
            out.write(json.dumps(["change", *change]) + "\n")
    return blobs.put(part, move=True)


def read_outcome(path: Path) -> tuple[dict[str, FileEdits], list[ChangeRow]]:
    """Read what write_outcome stored."""
    edits: dict[str, FileEdits] = {}
    changes: list[ChangeRow] = []
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            kind, name, *rest = json.loads(line)
            if kind == "change":
                file, (row, key, *others) = name, rest
                pairs = tuple((k, v) for k, v in key)
                changes.append(ChangeRow(file, row, pairs, *others))
                continue
            entry = edits.setdefault(name, FileEdits())
            if kind == "cell":
                entry.cells[int(rest[0])] = rest[1]
            elif kind == "drops":
                entry.drops |= set(rest[0])
            elif kind == "added":
                entry.added += rest[0]
            else:
                entry.new_columns += rest[0]
    return edits, changes


def add_choice(
    edits: dict[str, FileEdits], changes: list[ChangeRow], case: dict[str, Any], answer: Answer
) -> None:
    """Add the edits of a chosen candidate. Cells another edit already took stay untouched."""
    if answer.choice is None:
        return
    chosen = Candidate(**case["candidates"][answer.choice])
    if case["new_column"]:
        name, column = case["new_column"]
        entry = edits.setdefault(name, FileEdits())
        if column not in entry.new_columns:
            entry.new_columns.append(column)
            why = "the required column is missing"
            code = case["notice_code"]
            changes.append(ChangeRow(name, 1, (), column, "", column, code, evidence=why))
    offered = json.dumps([item["label"] for item in case["candidates"]])
    for cell, old, new in case["edits"][answer.choice]:
        entry = edits.setdefault(cell["file"], FileEdits())
        if cell["row"] in entry.drops:
            continue
        if cell["field"] == WHOLE_ROW:
            entry.drops.add(cell["row"])
        else:
            entry.set_cell(cell["row"], cell["field"], new)
        changes.append(
            ChangeRow(
                cell["file"],
                cell["row"],
                tuple(cell["key"].items()),
                cell["field"],
                old,
                new,
                case["notice_code"],
                Method.CLAUDE_CHOICE.value,
                f"{chosen.evidence}; {answer.reason}".strip("; "),
                answer.model,
                json.dumps([{"value": "", "label": label} for label in json.loads(offered)]),
            )
        )


def decision_for(case: dict[str, Any], answer: Answer) -> dict[str, Any]:
    """Turn an unanswered case into an agency decision."""
    first = case["first"]
    return AgencyDecision(
        notice_code=case["notice_code"],
        file=first["file"],
        csv_row_number=first["row"],
        key=first["key"],
        field=first["field"],
        value=case["old_value"],
        reason=answer.reason or case["question"],
        options=[item["label"] for item in case["candidates"]],
        count=case["rows"],
    ).model_dump()


def input_row(dropped: list[int], row: int) -> int:
    """Turn a row number of the edited file into the row number of the input file."""
    at = row
    for gone in dropped:
        if gone <= at:
            at += 1
        else:
            break
    return at


class RowMap:
    """input_row for many rows of one file, in log time each."""

    def __init__(self, dropped: list[int]) -> None:
        self.shifted = [row - index for index, row in enumerate(sorted(dropped))]

    def __call__(self, row: int) -> int:
        """Return the input row number."""
        return row + bisect.bisect_right(self.shifted, row)


def apply_family(
    progress: Progress,
    blobs: BlobStore,
    outcome_blob: str,
    cases: list[dict[str, Any]],
    answers: dict[str, Answer],
) -> Progress:
    """Apply one family's computed edits and chosen candidates; list every change by input row."""
    edits, changes = read_outcome(blobs.path(outcome_blob))
    for case in cases:
        add_choice(edits, changes, case, answers[case["case_id"]])
    feed = FeedState(blobs, progress.files).apply(edits)
    done = progress.copy()
    maps = {name: RowMap(rows) for name, rows in progress.dropped.items()}
    listed = [
        change._replace(row=maps[change.file](change.row))
        if change.file in maps and change.row > 0
        else change
        for change in changes
    ]
    for name, entry in edits.items():
        if entry.drops:
            shift = maps.get(name, RowMap([]))
            known = set(done.dropped.get(name, []))
            done.dropped[name] = sorted(known | {shift(row) for row in entry.drops})
    done.files = feed.files
    if listed:
        store = Outcome(changes=listed)
        done.changes.append(write_outcome(store, blobs))
    return done


def all_changes(progress: Progress, blobs: BlobStore, original: dict[str, str]) -> list[ChangeRow]:
    """Return the changes of every round; later edits of one cell replace earlier ones.

    A row removed after an earlier round edited it is listed with its text in the input file.
    """
    merged = _merge_rounds(progress, blobs)
    dropped = {
        (c.file, c.row) for c in merged.values() if c.field == WHOLE_ROW and c.old and not c.new
    }
    edited = {(c.file, c.row) for c in merged.values() if c.field != WHOLE_ROW} & dropped
    texts = _input_rows(blobs, original, edited)
    return _kept_changes(list(merged.values()), texts, dropped)


def _merge_rounds(
    progress: Progress, blobs: BlobStore
) -> dict[tuple[str, int, str, str], ChangeRow]:
    """Join the changes of every round by place; a later change keeps the first old value."""
    merged: dict[tuple[str, int, str, str], ChangeRow] = {}
    for blob in progress.changes:
        _, changes = read_outcome(blobs.path(blob))
        for change in changes:
            extra = change.new if change.field == WHOLE_ROW and not change.old else ""
            place = (change.file, change.row, change.field, extra)
            known = merged.get(place)
            merged[place] = change if known is None else change._replace(old=known.old)
    return merged


def _kept_changes(
    merged: list[ChangeRow], texts: dict[tuple[str, int], str], dropped: set[tuple[str, int]]
) -> list[ChangeRow]:
    """Drop changes that undo themselves or edit a removed row; removed rows get input text."""
    kept: list[ChangeRow] = []
    for change in merged:
        place_of = (change.file, change.row)
        if change.field == WHOLE_ROW and place_of in texts:
            kept.append(change._replace(old=texts[place_of]))
        elif change.old != change.new and (change.field == WHOLE_ROW or place_of not in dropped):
            kept.append(change)
    return kept


def _input_rows(
    blobs: BlobStore, original: dict[str, str], wanted: set[tuple[str, int]]
) -> dict[tuple[str, int], str]:
    """Return the raw text of some rows of the input."""
    found: dict[tuple[str, int], str] = {}
    for file in {name for name, _ in wanted}:
        for row in read_rows(blobs.path(original[file])):
            if (file, row.number) in wanted:
                found[(file, row.number)] = row.raw.rstrip("\r\n")
    return found
