"""Streams GTFS text files row by row, keeping the raw bytes of every row that is not edited.

The validator report exports at most 1,000 notices per code, so repairs read every row here.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path

BOM = "\N{ZERO WIDTH NO-BREAK SPACE}"
HEADER_ROW = 1


@dataclass(frozen=True)
class Row:
    """One record: its number (the header is row 1), its raw text and its trimmed cells."""

    number: int
    raw: str
    cells: list[str]


def split_row(raw: str) -> list[str]:
    """Split one raw record into trimmed cells."""
    body = raw.rstrip("\r\n")
    if '"' not in body:
        return [cell.strip() for cell in body.split(",")]
    cells = next(csv.reader(io.StringIO(body, newline="")), [])
    return [cell.strip() for cell in cells]


def lines_of(path: Path) -> Iterator[str]:
    """Yield raw records; a quoted line break stays inside its record."""
    with path.open(encoding="utf-8", errors="surrogateescape", newline="") as handle:
        held = ""
        for line in handle:
            text = held + line if held else line
            if '"' in text and text.count('"') % 2 == 1:
                held = text
                continue
            held = ""
            yield text
        if held:
            yield held


def read_rows(path: Path) -> Iterator[Row]:
    """Yield the header as row 1, then every record. Blank lines are counted, not yielded."""
    for number, raw in enumerate(lines_of(path), HEADER_ROW):
        text = raw.removeprefix(BOM) if number == HEADER_ROW else raw
        if not text.strip():
            continue
        yield Row(number, raw, split_row(text))


def header_of(path: Path) -> list[str]:
    """Return the column names."""
    for row in read_rows(path):
        return row.cells
    return []


def select(path: Path, names: Iterable[str]) -> Iterator[tuple[int, list[str]]]:
    """Yield (row number, values) for the named columns; a missing column reads as empty.

    The same rows and values as read_rows, without trimming the cells nobody asked for.
    """
    places: list[int] | None = None
    for number, raw in enumerate(lines_of(path), HEADER_ROW):
        if places is None:
            text = raw.removeprefix(BOM) if number == HEADER_ROW else raw
            if text.strip():
                header = split_row(text)
                places = [header.index(name) if name in header else -1 for name in names]
            continue
        body = raw.rstrip("\r\n")
        if '"' in body:
            cells = next(csv.reader(io.StringIO(body, newline="")), [])
        elif body.strip():
            cells = body.split(",")
        else:
            continue
        size = len(cells)
        yield number, [cells[at].strip() if 0 <= at < size else "" for at in places]


def join_row(cells: list[str], ending: str) -> str:
    """Write cells as one CSV record with the given line ending."""
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator=ending).writerow(cells)
    return out.getvalue()


def ending_of(raw: str) -> str:
    """Return the line ending of a raw record."""
    for ending in ("\r\n", "\n", "\r"):
        if raw.endswith(ending):
            return ending
    return ""


@dataclass
class FileEdits:
    """Edits for one file: cells by row and column, rows to drop, columns and rows to add."""

    cells: dict[int, dict[str, str]] = field(default_factory=dict)
    drops: set[int] = field(default_factory=set)
    new_columns: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)

    def set_cell(self, row: int, column: str, value: str) -> None:
        """Record one cell edit."""
        self.cells.setdefault(row, {})[column] = value

    @property
    def empty(self) -> bool:
        """Return True when there is nothing to write."""
        return not (self.cells or self.drops or self.new_columns or self.added)


def edited_row(row: Row, header: list[str], values: dict[str, str]) -> str:
    """Return the record with some cells replaced; untouched cells keep their trimmed text."""
    cells = row.cells + [""] * (len(header) - len(row.cells))
    for column, value in values.items():
        cells[header.index(column)] = value
    return join_row(cells, ending_of(row.raw))


def rewrite(source: Path, target: Path, edits: FileEdits) -> None:
    """Copy a file with its edits; every unedited record keeps its exact bytes."""
    with target.open("w", encoding="utf-8", errors="surrogateescape", newline="") as out:
        header: list[str] = []
        ending, tail = "\n", ""
        for number, raw in enumerate(lines_of(source), HEADER_ROW):
            if number == HEADER_ROW:
                header, tail = _write_header(raw, edits)
                ending = ending_of(raw) or ending
                out.write(tail)
                continue
            if number in edits.drops:
                continue
            tail = raw
            changed = edits.cells.get(number)
            if changed is None and not (edits.new_columns and raw.strip()):
                out.write(raw)
                continue
            row = Row(number, raw, split_row(raw))
            out.write(edited_row(row, header, changed or {}))
        if edits.added and not ending_of(tail):
            out.write(ending)
        out.writelines(text + ending for text in edits.added)


def _write_header(raw: str, edits: FileEdits) -> tuple[list[str], str]:
    """Return the column names after the edit and the header text to write."""
    mark = BOM if raw.startswith(BOM) else ""
    header = split_row(raw.removeprefix(BOM))
    if not edits.new_columns:
        return header, raw
    header = header + edits.new_columns
    return header, mark + join_row(header, ending_of(raw) or "\n")


def count_rows(path: Path, keep: Callable[[Row], bool] | None = None) -> int:
    """Count data rows."""
    rows = read_rows(path)
    next(rows, None)
    return sum(1 for row in rows if keep is None or keep(row))
