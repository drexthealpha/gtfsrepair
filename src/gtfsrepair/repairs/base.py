"""What every repair family shares: the outcome type and how a change is recorded."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import NamedTuple

from gtfsrepair.protocol import AgencyDecision, Candidate, Method
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report
from gtfsrepair.validator.stream import FileEdits, select

WHOLE_ROW = "*"
MAX_CANDIDATES = 8


@dataclass(frozen=True)
class Cell:
    """The place of one edit."""

    file: str
    row: int
    key: dict[str, str]
    field: str


@dataclass
class ChoiceCase:
    """A problem with 2 or more valid answers. `cells` all take the same answer."""

    case_id: str
    notice_code: str
    column: str
    old_value: str
    question: str
    candidates: list[Candidate]
    cells: list[Cell]
    context: dict[str, str] = field(default_factory=dict)
    per_candidate: Callable[[Candidate], list[tuple[Cell, str, str]]] | None = None
    new_column: tuple[str, str] | None = None

    def edits_for(self, candidate: Candidate) -> list[tuple[Cell, str, str]]:
        """Return (cell, old value, new value) for the chosen candidate."""
        if self.per_candidate is not None:
            return self.per_candidate(candidate)
        return [(cell, self.old_value, candidate.value) for cell in self.cells]


class ChangeRow(NamedTuple):
    """One change, kept small because a national feed can need millions of them."""

    file: str
    row: int
    key: tuple[tuple[str, str], ...]
    field: str
    old: str
    new: str
    code: str
    method: str = Method.COMPUTED.value
    evidence: str = ""
    model: str = ""
    candidates: str = ""
    explanation: str = ""


@dataclass
class Outcome:
    """What one family found in one round."""

    edits: dict[str, FileEdits] = field(default_factory=dict)
    changes: list[ChangeRow] = field(default_factory=list)
    cases: list[ChoiceCase] = field(default_factory=list)
    decisions: list[AgencyDecision] = field(default_factory=list)

    def file(self, name: str) -> FileEdits:
        """Return the edits of one file, created on first use."""
        return self.edits.setdefault(name, FileEdits())

    def record(self, cell: Cell, values: tuple[str, str], code: str, evidence: str) -> None:
        """List the change for an edit; `values` is (old, new)."""
        key = tuple(cell.key.items())
        old, new = values
        self.changes.append(
            ChangeRow(cell.file, cell.row, key, cell.field, old, new, code, evidence=evidence)
        )

    def set_cell(self, cell: Cell, values: tuple[str, str], code: str, evidence: str) -> None:
        """Edit one cell and list it."""
        self.file(cell.file).set_cell(cell.row, cell.field, values[1])
        self.record(cell, values, code, evidence)

    def drop_row(self, cell: Cell, raw: str, code: str, evidence: str) -> None:
        """Remove one duplicate row and list it."""
        self.file(cell.file).drops.add(cell.row)
        self.record(cell, (raw, ""), code, evidence)

    def add_column(self, file: str, column: str, code: str, why: str) -> None:
        """Add a column to a file and list it as a change of the header, row 1."""
        self.file(file).new_columns.append(column)
        self.record(Cell(file, 1, {}, column), ("", column), code, why)

    def add_row(self, file: str, text: str, code: str, evidence: str) -> None:
        """Add one row at the end of a file and list it as row 0."""
        self.file(file).added.append(text)
        self.record(Cell(file, 0, {}, WHOLE_ROW), ("", text), code, evidence)

    def ask_agency(
        self, cell: Cell, value: str, code: str, reason: str, options: Iterable[str] = ()
    ) -> None:
        """List a problem for the agency; the same problem is counted once."""
        for known in self.decisions:
            if (known.notice_code, known.file, known.field, known.value) == (
                code,
                cell.file,
                cell.field,
                value,
            ):
                known.count += 1
                return
        self.decisions.append(
            AgencyDecision(
                notice_code=code,
                file=cell.file,
                csv_row_number=cell.row,
                key=cell.key,
                field=cell.field,
                value=value,
                reason=reason,
                options=list(options),
            )
        )


@dataclass(frozen=True)
class RepairContext:
    """What a family reads: the feed and the latest report."""

    feed: FeedState
    report: Report

    def table(self, file: str, *names: str) -> Iterable[tuple[int, list[str]]]:
        """Stream the named columns of a file; nothing when the file is absent."""
        return select(self.feed.path(file), names) if self.feed.has(file) else ()


Family = Callable[[RepairContext], Outcome]
