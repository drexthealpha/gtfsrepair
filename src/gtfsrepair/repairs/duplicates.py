"""duplicate_key: drops exact copies, renumbers repeated sequences, asks about real conflicts."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import WHOLE_ROW, Cell, ChoiceCase, Outcome, RepairContext
from gtfsrepair.repairs.rules import primary_key
from gtfsrepair.validator.stream import Row, read_rows, select

CODE = "duplicate_key"
MAX_KIN = 8
ONE_BY_ONE = 20
SEQUENCE = {"stop_times.txt": "stop_sequence", "shapes.txt": "shape_pt_sequence"}
KEEP_ENTITY = frozenset({"stop_times.txt", "shapes.txt"})


@dataclass(frozen=True)
class Table:
    """A file's header and the columns that identify a row."""

    file: str
    header: list[str]
    columns: list[str]

    def key(self, row: Row) -> tuple[str, ...]:
        """Return the key values of a row."""
        cells = row.cells + [""] * (len(self.header) - len(row.cells))
        return tuple(cells[self.header.index(name)] for name in self.columns)


def files_named(context: RepairContext) -> list[str]:
    """Return the files the report names for duplicate keys.

    A report with the code and no samples (the early round, before any report) names every
    file that has a primary key.
    """
    samples = context.report.samples.get(CODE)
    if samples is None and CODE in context.report.errors:
        return sorted(name for name in context.feed.files if primary_key(name))
    names = [str(item.get("filename", "")) for item in samples or []]
    return sorted({name for name in names if context.feed.has(name)})


def repair(context: RepairContext) -> Outcome:
    """Repair every file the report names."""
    outcome = Outcome()
    for file in files_named(context):
        header = context.feed.header(file)
        columns = primary_key(file)
        named = [name for name in (header if columns == ["*"] else columns) if name in header]
        if named:
            _repair_file(context, outcome, Table(file, header, named))
    return outcome


def _repair_file(context: RepairContext, outcome: Outcome, table: Table) -> None:
    """Drop copies, then renumber repeated sequences or offer the rows that differ."""
    renumber: set[str] = set()
    conflicts: list[tuple[tuple[str, ...], list[Row]]] = []
    for key, group in _repeated(context, table).items():
        rest = _drop_copies(outcome, table, key, group)
        if len(rest) < 2:
            continue
        if table.file in SEQUENCE:
            renumber.add(key[0])
        else:
            conflicts.append((key, rest))
    if conflicts:
        _offer(context, outcome, table, conflicts)
    if renumber:
        _renumber(context, outcome, table, renumber)


def _repeated(context: RepairContext, table: Table) -> dict[tuple[str, ...], list[Row]]:
    """Return the rows of every repeated key: the key columns first, whole rows only on a repeat."""
    path = context.feed.path(table.file)
    seen: set[int] = set()
    repeated: set[tuple[str, ...]] = set()
    for _, values in select(path, table.columns):
        key = tuple(values)
        mark = hash(key)
        if mark in seen:
            repeated.add(key)
        seen.add(mark)
    if not repeated:
        return {}
    groups: dict[tuple[str, ...], list[Row]] = {}
    rows = read_rows(path)
    next(rows, None)
    for row in rows:
        key = table.key(row)
        if key in repeated:
            groups.setdefault(key, []).append(row)
    return groups


def _offer(
    context: RepairContext,
    outcome: Outcome,
    table: Table,
    conflicts: list[tuple[tuple[str, ...], list[Row]]],
) -> None:
    """Few conflicts: one choice each. Many: one choice of a rule."""
    facts = Facts.read(context, table, conflicts)
    if len(conflicts) > ONE_BY_ONE:
        outcome.cases.append(_rule_case(facts, conflicts))
        return
    for key, rest in conflicts:
        _conflict(outcome, facts, key, rest)


def _drop_copies(
    outcome: Outcome, table: Table, key: tuple[str, ...], group: list[Row]
) -> list[Row]:
    """Drop rows whose cells all equal an earlier row, or are a blank-filled part of one."""
    kept: list[Row] = []
    for row in sorted(group, key=lambda item: -sum(bool(cell) for cell in item.cells)):
        twin = next((other for other in kept if _covers(other, row, table)), None)
        if twin is None:
            kept.append(row)
            continue
        cell = Cell(table.file, row.number, dict(zip(table.columns, key, strict=True)), WHOLE_ROW)
        same = "an exact copy of" if twin.cells == row.cells else "already held in full by"
        raw = row.raw.rstrip("\r\n")
        outcome.drop_row(cell, raw, CODE, f"{same} row {twin.number}, which is kept")
    return kept


def _covers(full: Row, part: Row, table: Table) -> bool:
    """Return True when `full` holds every value of `part`."""
    if full.cells == part.cells:
        return full.number < part.number or True
    if table.file in KEEP_ENTITY:
        return False
    size = max(len(full.cells), len(part.cells))
    left = full.cells + [""] * (size - len(full.cells))
    right = part.cells + [""] * (size - len(part.cells))
    return all(b in {"", a} for a, b in zip(left, right, strict=True))


@dataclass
class Facts:
    """How often each value stands in a file, and the rows that share part of a key."""

    table: Table
    counts: dict[str, Counter[str]]
    kin: dict[str, list[Row]]
    near: dict[int, list[str]]
    equal: Counter[str]
    total: int

    @classmethod
    def read(
        cls,
        context: RepairContext,
        table: Table,
        conflicts: list[tuple[tuple[str, ...], list[Row]]],
    ) -> Facts:
        """Read the file once, keeping only what the conflicts need."""
        keys = {value for key, _ in conflicts for value in key if value}
        held = {cell for _, rows in conflicts for row in rows for cell in row.cells}
        counts: dict[str, Counter[str]] = {name: Counter() for name in table.header}
        kin: dict[str, list[Row]] = {}
        places = {row.number for _, rows in conflicts[:ONE_BY_ONE] for row in rows}
        near: dict[int, list[str]] = {number: [] for number in places}
        equal: Counter[str] = Counter()
        total = 0
        rows = read_rows(context.feed.path(table.file))
        next(rows, None)
        for row in rows:
            total += 1
            _note_near(near, row)
            _count_cells(table, row, held, (counts, equal))
            _add_kin(kin, keys.intersection(table.key(row)), row)
        return cls(table, counts, kin, near, equal, total)

    def evidence(self, row: Row, differ: list[str]) -> str:
        """Say how common each differing value is, and when it repeats the row's own key."""
        key = set(self.table.key(row)) - {""}
        parts = []
        for name in differ:
            value = _cell(row, self.table, name)
            text = f"{name}={value} (in {self.counts[name][value]} rows of the file"
            if value in key:
                text += (
                    f"; equals the key of its row, as in {self.equal[name]} of {self.total} rows"
                )
            parts.append(text + ")")
        return ", ".join(parts)[:500]

    def rarest(self, key: tuple[str, ...]) -> list[Row]:
        """Return the rows that share the rarest value of a key."""
        groups = [self.kin[value] for value in key if value and value in self.kin]
        return min(groups, key=len) if groups else []


def _plain(row: Row) -> str:
    return row.raw.strip()[:200]


def _note_near(near: dict[int, list[str]], row: Row) -> None:
    """Show the row next to each watched row it touches."""
    for number in (row.number - 1, row.number + 1):
        if number in near:
            near[number].append(f"row {row.number}: {_plain(row)}")


def _count_cells(
    table: Table,
    row: Row,
    held: set[str],
    tallies: tuple[dict[str, Counter[str]], Counter[str]],
) -> None:
    """Count the held values of the row, and the cells that repeat its own key."""
    counts, equal = tallies
    own = set(table.key(row)) - {""}
    for name, value in zip(table.header, row.cells, strict=False):
        equal[name] += value in own
        if value in held:
            counts[name][value] += 1


def _add_kin(kin: dict[str, list[Row]], shared: set[str], row: Row) -> None:
    """Keep the row among the first few rows that share each key value."""
    for value in shared:
        close = kin.setdefault(value, [])
        if len(close) < MAX_KIN:
            close.append(row)


def _conflict(outcome: Outcome, facts: Facts, key: tuple[str, ...], rows: list[Row]) -> None:
    """Rows share a key but differ: offer each row as a candidate."""
    table = facts.table
    values = dict(zip(table.columns, key, strict=True))
    differ = [
        name
        for at, name in enumerate(table.header)
        if len({row.cells[at] if at < len(row.cells) else "" for row in rows}) > 1
    ]
    candidates = [
        Candidate(
            value=str(row.number),
            label=f"keep row {row.number}",
            evidence=facts.evidence(row, differ),
        )
        for row in rows
    ]
    by_row = {str(row.number): row for row in rows}
    by_row_numbers = {row.number for row in rows}

    def edits(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        return [
            (Cell(table.file, row.number, values, WHOLE_ROW), row.raw.rstrip("\r\n"), "")
            for number, row in by_row.items()
            if number != chosen.value
        ]

    outcome.cases.append(
        ChoiceCase(
            case_id=f"{CODE}:{table.file}:{'|'.join(key)}",
            notice_code=CODE,
            column=WHOLE_ROW,
            old_value="",
            question=f"Rows of {table.file} share one primary key but differ. Which row is right?",
            candidates=candidates,
            cells=[Cell(table.file, rows[0].number, values, WHOLE_ROW)],
            context={
                "key": str(values),
                "columns_that_differ": ", ".join(differ),
                "header": ",".join(table.header)[:300],
                "rows": " | ".join(f"row {row.number}: {_plain(row)}" for row in rows[:4]),
                "rows_next_to_them": " | ".join(
                    text for row in rows[:4] for text in facts.near.get(row.number, [])
                )[:900],
                "related_rows": " | ".join(
                    f"row {row.number}: {_plain(row)}"
                    for row in facts.rarest(key)
                    if row.number not in by_row_numbers
                )[:900],
            },
            per_candidate=edits,
        )
    )


def _rule_case(facts: Facts, conflicts: list[tuple[tuple[str, ...], list[Row]]]) -> ChoiceCase:
    """Many conflicts of one file: each candidate is a rule, worked out to its edits."""
    table = facts.table

    def common(row: Row) -> int:
        pairs = zip(table.header, row.cells, strict=False)
        return sum(facts.counts[name][value] for name, value in pairs)

    rules: dict[str, tuple[str, Callable[[list[Row]], Row]]] = {
        "first": ("keep the first row of each key", lambda rows: rows[0]),
        "last": ("keep the last row of each key", lambda rows: rows[-1]),
        "common": (
            "keep the row whose values are more common in the file",
            lambda rows: max(rows, key=lambda row: (common(row), -row.number)),
        ),
    }

    def edits(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        out = []
        for key, rows in conflicts:
            ordered = sorted(rows, key=lambda row: row.number)
            kept = rules[chosen.value][1](ordered)
            values = dict(zip(table.columns, key, strict=True))
            out += [
                (Cell(table.file, row.number, values, WHOLE_ROW), row.raw.rstrip("\r\n"), "")
                for row in ordered
                if row.number != kept.number
            ]
        return out

    samples = [" / ".join(_plain(row) for row in rows) for _, rows in conflicts[:6]]
    first = conflicts[0]
    values = dict(zip(table.columns, first[0], strict=True))
    return ChoiceCase(
        case_id=f"{CODE}:{table.file}:all:{len(conflicts)}",
        notice_code=CODE,
        column=WHOLE_ROW,
        old_value="",
        question=(
            f"{len(conflicts)} keys of {table.file} have rows that differ. Each keeps one. "
            "Which rule keeps the right rows?"
        ),
        candidates=[Candidate(value=name, label=text) for name, (text, _) in rules.items()],
        cells=[Cell(table.file, first[1][0].number, values, WHOLE_ROW)],
        context={"header": ",".join(table.header)[:300], "samples": " | ".join(samples)[:2000]},
        per_candidate=edits,
    )


def _cell(row: Row, table: Table, name: str) -> str:
    at = table.header.index(name)
    return row.cells[at] if at < len(row.cells) else ""


def _renumber(context: RepairContext, outcome: Outcome, table: Table, owners: set[str]) -> None:
    """Give each row of a trip or shape with repeated sequences its own number, in file order."""
    column = SEQUENCE[table.file]
    at = table.header.index(column)
    owner_at = table.header.index(table.columns[0])
    time_at = [table.header.index(n) for n in ("departure_time",) if n in table.header]
    groups: dict[str, list[Row]] = {}
    rows = read_rows(context.feed.path(table.file))
    next(rows, None)
    for row in rows:
        if row.cells[owner_at] in owners and row.number not in outcome.file(table.file).drops:
            groups.setdefault(row.cells[owner_at], []).append(row)
    for owner, group in groups.items():
        ordered = sorted(group, key=lambda row: (int(row.cells[at] or 0), row.number))
        times = [row.cells[time_at[0]].rjust(8, "0") for row in ordered] if time_at else []
        filled = [value for value in times if value.strip("0")]
        cell = Cell(table.file, ordered[0].number, {table.columns[0]: owner}, column)
        if filled != sorted(filled):
            reason = "Rows share a sequence number and their times do not give one order."
            outcome.ask_agency(cell, owner, CODE, reason)
            continue
        for number, row in enumerate(ordered, 1):
            old = row.cells[at]
            if old == str(number):
                continue
            place = Cell(table.file, row.number, {table.columns[0]: owner, column: old}, column)
            evidence = "renumbered in the order of the file, which agrees with the times"
            outcome.set_cell(place, (old, str(number)), CODE, evidence)
