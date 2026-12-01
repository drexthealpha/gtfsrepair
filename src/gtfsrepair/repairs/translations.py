"""translations.txt in the old trans_id layout: adds the columns the current reference requires."""

from __future__ import annotations

import csv
import io

from gtfsrepair.repairs.base import WHOLE_ROW, Cell, Outcome, RepairContext
from gtfsrepair.validator.stream import read_rows

FILE = "translations.txt"
CODE = "missing_required_column"
OLD = ("trans_id", "lang", "translation")
NEW = ("table_name", "field_name", "language", "field_value")
PLACES = (
    ("stops", "stop_name"),
    ("stops", "stop_desc"),
    ("routes", "route_long_name"),
    ("routes", "route_short_name"),
    ("routes", "route_desc"),
    ("trips", "trip_headsign"),
    ("trips", "trip_short_name"),
    ("stop_times", "stop_headsign"),
    ("agency", "agency_name"),
    ("feed_info", "feed_publisher_name"),
)


def is_old_layout(context: RepairContext) -> bool:
    """Return True for the old three-column layout."""
    header = context.feed.header(FILE)
    return all(name in header for name in OLD) and not set(NEW) & set(header)


def _holders(context: RepairContext, wanted: set[str]) -> dict[str, list[tuple[str, str]]]:
    """Return the (table, field) places whose text equals each trans_id."""
    found: dict[str, list[tuple[str, str]]] = {}
    for table, field in PLACES:
        seen = {value for _, (value,) in context.table(f"{table}.txt", field)} & wanted
        for value in seen:
            found.setdefault(value, []).append((table, field))
    return found


def repair(context: RepairContext) -> Outcome:
    """Fill the four columns of each row; a text used in more places gets one row per place."""
    outcome = Outcome()
    rows = list(context.table(FILE, *OLD))
    holders = _holders(context, {values[0] for _, values in rows})
    header = context.feed.header(FILE) + list(NEW)
    for name in NEW:
        outcome.add_column(FILE, name, CODE, "the required column is missing")
    seen: set[tuple[str, str]] = set()
    copies: set[tuple[str, ...]] = set()
    raws = {row.number: row.raw.rstrip("\r\n") for row in read_rows(context.feed.path(FILE))}
    for row, values in rows:
        text, language, _ = values
        key = {"trans_id": text, "lang": language}
        if tuple(values) in copies:
            cell = Cell(FILE, row, key, WHOLE_ROW)
            outcome.drop_row(cell, raws[row], CODE, "an exact copy of a kept row")
            continue
        copies.add(tuple(values))
        places = holders.get(text, [])
        why = "the field of the feed that holds this text"
        if not places:
            places, why = [PLACES[0]], "no field holds this text; kept under the most common field"
        first = dict(zip(NEW, (*places[0], language, text), strict=True))
        for name, value in first.items():
            outcome.set_cell(Cell(FILE, row, key, name), ("", value), CODE, why)
        if (text, language) in seen:
            continue
        seen.add((text, language))
        for place in places[1:]:
            cells = dict(zip(OLD, values, strict=True))
            cells |= dict(zip(NEW, (*place, language, text), strict=True))
            outcome.add_row(FILE, _record([cells.get(name, "") for name in header]), CODE, why)
    return outcome


def _record(cells: list[str]) -> str:
    out = io.StringIO(newline="")
    csv.writer(out, lineterminator="").writerow(cells)
    return out.getvalue()
