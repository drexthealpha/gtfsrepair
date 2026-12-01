"""missing_required_field and missing_required_column: fills a value the feed already states."""

from __future__ import annotations

from collections.abc import Callable

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import Cell, ChoiceCase, Outcome, RepairContext
from gtfsrepair.repairs.rules import fields_of, primary_key

FIELD_CODE = "missing_required_field"
COLUMN_CODE = "missing_required_column"
RIDERS = "rider_categories.txt"
DEFAULT = "is_default_fare_category"
Filler = Callable[[RepairContext, dict[str, str]], tuple[str, str]]


def _only_value(context: RepairContext, file: str, column: str) -> str:
    """Return the single distinct value of a column, or an empty string."""
    values = {value for _, (value,) in context.table(file, column) if value}
    return next(iter(values)) if len(values) == 1 else ""


def _from_agency(column: str) -> Filler:
    def fill(context: RepairContext, _row: dict[str, str]) -> tuple[str, str]:
        return _only_value(context, "agency.txt", column), f"the only {column} in agency.txt"

    return fill


def _from_row(column: str) -> Filler:
    def fill(_context: RepairContext, row: dict[str, str]) -> tuple[str, str]:
        return row.get(column, ""), f"the {column} of the same row"

    return fill


def _from_parent(column: str) -> Filler:
    def fill(context: RepairContext, row: dict[str, str]) -> tuple[str, str]:
        parent = row.get("parent_station", "")
        for _, (stop_id, value) in context.table("stops.txt", "stop_id", column):
            if parent and stop_id == parent:
                return value, f"the {column} of the parent station {parent}"
        return "", ""

    return fill


FILLERS: dict[tuple[str, str], Filler] = {
    ("agency.txt", "agency_timezone"): _from_agency("agency_timezone"),
    ("routes.txt", "agency_id"): _from_agency("agency_id"),
    ("fare_attributes.txt", "agency_id"): _from_agency("agency_id"),
    ("feed_info.txt", "feed_publisher_name"): _from_agency("agency_name"),
    ("feed_info.txt", "feed_publisher_url"): _from_agency("agency_url"),
    ("feed_info.txt", "feed_lang"): _from_agency("agency_lang"),
    ("stops.txt", "stop_name"): _from_parent("stop_name"),
    ("stops.txt", "stop_lat"): _from_parent("stop_lat"),
    ("stops.txt", "stop_lon"): _from_parent("stop_lon"),
    (RIDERS, "rider_category_name"): _from_row("rider_category_id"),
}


def _named(context: RepairContext, code: str) -> list[tuple[str, str]]:
    """Return the (file, field) pairs the report names for a code."""
    pairs = {
        (str(item.get("filename", "")), str(item.get("fieldName", "")))
        for item in context.report.samples.get(code, [])
    }
    return sorted(pair for pair in pairs if context.feed.has(pair[0]))


def repair(context: RepairContext) -> Outcome:
    """Repair missing columns, then missing values."""
    outcome = Outcome()
    for file, field in _named(context, COLUMN_CODE):
        if (file, field) == (RIDERS, DEFAULT):
            _default_category(context, outcome)
        elif field in fields_of(file):
            _fill_column(context, outcome, file, field)
    for file, field in _named(context, FIELD_CODE):
        if field in fields_of(file):
            _fill_cells(context, outcome, file, field)
    return outcome


def _rows(context: RepairContext, file: str) -> list[tuple[int, dict[str, str]]]:
    header = context.feed.header(file)
    rows = context.table(file, *header)
    return [(row, dict(zip(header, values, strict=True))) for row, values in rows]


def _key(file: str, row: dict[str, str]) -> dict[str, str]:
    return {name: row[name] for name in primary_key(file) if name in row}


def _fill_column(context: RepairContext, outcome: Outcome, file: str, field: str) -> None:
    """Add the column only when every row has a value for it."""
    filler = FILLERS.get((file, field))
    rows = _rows(context, file)
    filled = [(number, row, *filler(context, row)) for number, row in rows] if filler else []
    if not filled or not all(value for _, _, value, _ in filled):
        reason = f"{file} has no {field} column and the feed states no value for it."
        outcome.ask_agency(Cell(file, 1, {}, field), "", COLUMN_CODE, reason)
        return
    outcome.file(file).new_columns.append(field)
    for number, row, value, evidence in filled:
        cell = Cell(file, number, _key(file, row), field)
        outcome.set_cell(cell, ("", value), COLUMN_CODE, evidence)


def _fill_cells(context: RepairContext, outcome: Outcome, file: str, field: str) -> None:
    """Fill empty cells that have one source; list the others."""
    filler = FILLERS.get((file, field))
    for number, row in _rows(context, file):
        if row.get(field) or not _is_required(file, field, row):
            continue
        value, evidence = filler(context, row) if filler else ("", "")
        cell = Cell(file, number, _key(file, row), field)
        if value:
            outcome.set_cell(cell, ("", value), FIELD_CODE, evidence)
        else:
            reason = f"{field} is required and nothing else in the feed states it."
            outcome.ask_agency(cell, str(_key(file, row)), FIELD_CODE, reason)


def _is_required(file: str, field: str, row: dict[str, str]) -> bool:
    """Coordinates and names are only required for some location types."""
    if file == "stops.txt" and field in {"stop_name", "stop_lat", "stop_lon"}:
        return row.get("location_type", "") in {"", "0", "1", "2"}
    return True


def _default_category(context: RepairContext, outcome: Outcome) -> None:
    """No product shared by two categories: none is default. Otherwise ask which one is."""
    shared = _categories_that_share_a_product(context)
    rows = _rows(context, RIDERS)
    if not shared:
        outcome.file(RIDERS).new_columns.append(DEFAULT)
        for number, row in rows:
            cell = Cell(RIDERS, number, _key(RIDERS, row), DEFAULT)
            evidence = "no fare product lists two rider categories, so none must be the default"
            outcome.set_cell(cell, ("", "0"), COLUMN_CODE, evidence)
        return

    def edits_of(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        return [
            (
                Cell(RIDERS, number, _key(RIDERS, row), DEFAULT),
                "",
                "1" if row["rider_category_id"] == chosen.value else "0",
            )
            for number, row in rows
        ]

    outcome.cases.append(
        ChoiceCase(
            case_id=f"{COLUMN_CODE}:{RIDERS}:{DEFAULT}",
            notice_code=COLUMN_CODE,
            column=DEFAULT,
            old_value="",
            question="Which rider category is the default one shown to riders?",
            candidates=[
                Candidate(
                    value=row["rider_category_id"],
                    label=row.get("rider_category_name") or row["rider_category_id"],
                )
                for _, row in rows
                if row["rider_category_id"] in shared
            ],
            cells=[Cell(RIDERS, rows[0][0], {}, DEFAULT)],
            per_candidate=edits_of,
            new_column=(RIDERS, DEFAULT),
        )
    )


def _categories_that_share_a_product(context: RepairContext) -> set[str]:
    """Return rider categories listed together under one fare product."""
    by_product: dict[str, set[str]] = {}
    names = ("fare_product_id", "rider_category_id")
    for _, (product, category) in context.table("fare_products.txt", *names):
        if category:
            by_product.setdefault(product, set()).add(category)
    return {item for group in by_product.values() if len(group) > 1 for item in group}
