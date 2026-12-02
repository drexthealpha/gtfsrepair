"""missing_required_field and missing_required_column: fills a value the feed already states."""

from __future__ import annotations

from urllib.parse import urlsplit

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs import translations
from gtfsrepair.repairs.base import (
    MAX_CANDIDATES,
    WHOLE_ROW,
    Cell,
    ChoiceCase,
    Outcome,
    RepairContext,
)
from gtfsrepair.repairs.rules import fields_of, primary_key
from gtfsrepair.repairs.shape_match import ShapeFinder, draw_shape, settle_shape
from gtfsrepair.validator.stream import read_rows

FIELD_CODE = "missing_required_field"
COLUMN_CODE = "missing_required_column"
RIDERS = "rider_categories.txt"
DEFAULT = "is_default_fare_category"
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
Option = tuple[str, str]
Values = dict[str, str]

URL_SOURCES = (
    ("feed_info.txt", "feed_publisher_url"),
    ("agency.txt", "agency_url"),
    ("agency.txt", "agency_fare_url"),
    ("routes.txt", "route_url"),
    ("stops.txt", "stop_url"),
)
SAME_VALUE: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("agency.txt", "agency_timezone"): (("agency.txt", "agency_timezone"),),
    ("agency.txt", "agency_name"): (
        ("feed_info.txt", "feed_publisher_name"),
        ("attributions.txt", "organization_name"),
    ),
    ("routes.txt", "agency_id"): (("agency.txt", "agency_id"),),
    ("fare_attributes.txt", "agency_id"): (("agency.txt", "agency_id"),),
    ("feed_info.txt", "feed_publisher_name"): (("agency.txt", "agency_name"),),
    ("feed_info.txt", "feed_lang"): (("agency.txt", "agency_lang"),),
    ("trips.txt", "service_id"): (
        ("calendar.txt", "service_id"),
        ("calendar_dates.txt", "service_id"),
    ),
    ("trips.txt", "route_id"): (("routes.txt", "route_id"),),
}
OTHER_LANGUAGES = ("en", "ja", "fr", "de", "es")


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
    columns = _named(context, COLUMN_CODE)
    if any(file == translations.FILE for file, _ in columns) and translations.is_old_layout(
        context
    ):
        outcome = translations.repair(context)
        columns = [pair for pair in columns if pair[0] != translations.FILE]
    for file, field in columns:
        if (file, field) == (RIDERS, DEFAULT):
            _default_category(context, outcome)
        elif field in fields_of(file):
            _fill_column(context, outcome, file, field)
    fields = [pair for pair in _named(context, FIELD_CODE) if pair[1] in fields_of(pair[0])]
    for file in sorted({file for file, _ in fields}):
        _drop_empty_rows(context, outcome, file)
    for file, field in fields:
        _fill_cells(context, outcome, file, field)
    return outcome


def _rows(context: RepairContext, file: str) -> list[tuple[int, Values]]:
    header = context.feed.header(file)
    rows = context.table(file, *header)
    return [(row, dict(zip(header, values, strict=True))) for row, values in rows]


def _key(file: str, row: Values) -> Values:
    return {name: row[name] for name in primary_key(file) if name in row}


def _drop_empty_rows(context: RepairContext, outcome: Outcome, file: str) -> None:
    """A row of commas with no value in it describes nothing, so it is dropped."""
    rows = read_rows(context.feed.path(file))
    next(rows, None)
    for row in rows:
        if not any(row.cells):
            cell = Cell(file, row.number, {}, WHOLE_ROW)
            outcome.drop_row(cell, row.raw.rstrip("\r\n"), FIELD_CODE, "the row holds no value")


def _urls(context: RepairContext) -> list[Option]:
    """Return the web addresses of the feed, best source first."""
    found: dict[str, str] = {}
    for file, column in URL_SOURCES:
        for _, (value,) in context.table(file, column):
            parts = urlsplit(value)
            if parts.scheme not in {"http", "https"} or not parts.netloc:
                continue
            whole = file in {"feed_info.txt", "agency.txt"}
            url = value if whole else f"{parts.scheme}://{parts.netloc}"
            found.setdefault(url, f"the {column} in {file}")
            if len(found) >= MAX_CANDIDATES:
                return list(found.items())
    return list(found.items())


def _parent_value(context: RepairContext, row: Values, column: str) -> list[Option]:
    parent = row.get("parent_station", "")
    for _, (stop_id, value) in context.table("stops.txt", "stop_id", column):
        if parent and stop_id == parent and value:
            return [(value, f"the {column} of the parent station {parent}")]
    return []


def _languages(context: RepairContext) -> list[Option]:
    """Return the languages a translation row may be in."""
    found: dict[str, str] = {}
    for file, column in (
        (translations.FILE, "language"),
        ("feed_info.txt", "feed_lang"),
        ("agency.txt", "agency_lang"),
    ):
        for _, (value,) in context.table(file, column):
            if value:
                found.setdefault(value, f"a language of {file}")
    for value in OTHER_LANGUAGES:
        found.setdefault(value, "a common language")
    return list(found.items())[:MAX_CANDIDATES]


def _options(context: RepairContext, file: str, field: str, row: Values) -> list[Option]:
    """Return every value the feed supports for a missing cell, with the reason."""
    fixed = _fixed_options(context, file, field, row)
    if fixed is not None:
        return fixed
    return _shared_options(context, file, field, row)


def _fixed_options(
    context: RepairContext, file: str, field: str, row: Values
) -> list[Option] | None:
    """Options of the fields with their own source, or None for the other fields."""
    place = (file, field)
    if field in {"agency_url", "feed_publisher_url"}:
        return _urls(context)
    if file == "stops.txt" and field in {"stop_name", "stop_lat", "stop_lon"}:
        return _parent_value(context, row, field)
    if place == (RIDERS, "rider_category_name"):
        return [(row["rider_category_id"], "the rider_category_id of the same row")]
    if place == (translations.FILE, "language"):
        return _languages(context)
    if file == "calendar.txt" and field in DAYS:
        return [("1", "the service runs on this day"), ("0", "the service does not run")]
    return None


def _shared_options(context: RepairContext, file: str, field: str, row: Values) -> list[Option]:
    """Values found in the columns that share this field, narrowed to the route for trips."""
    place = (file, field)
    found: dict[str, str] = {}
    for source, column in SAME_VALUE.get(place, ()):
        for _, (value,) in context.table(source, column):
            if value:
                found.setdefault(value, f"a {column} of {source}")
    if len(found) > MAX_CANDIDATES and file == "trips.txt":
        near = context.table(file, "route_id", field)
        used = {value for _, (route, value) in near if value and route == row.get("route_id")}
        found = {value: "used by other trips of the route" for value in found if value in used}
    return list(found.items()) if len(found) <= MAX_CANDIDATES else []


def _fill_column(context: RepairContext, outcome: Outcome, file: str, field: str) -> None:
    """Add the column only when every row has one value for it."""
    rows = _rows(context, file)
    filled = [(number, row, _options(context, file, field, row)) for number, row in rows]
    if not filled or not all(len(options) == 1 for _, _, options in filled):
        reason = f"{file} has no {field} column and the feed states no one value for it."
        outcome.ask_agency(Cell(file, 1, {}, field), "", COLUMN_CODE, reason)
        return
    outcome.add_column(file, field, COLUMN_CODE, "the required column is missing")
    for number, row, options in filled:
        cell = Cell(file, number, _key(file, row), field)
        outcome.set_cell(cell, ("", options[0][0]), COLUMN_CODE, options[0][1])


def _fill_cells(context: RepairContext, outcome: Outcome, file: str, field: str) -> None:
    """One source: computed. Two or more: one choice for equal rows. None: the agency."""
    finder = ShapeFinder.build(context) if (file, field) == ("trips.txt", "shape_id") else None
    groups: dict[tuple[Option, ...], list[Cell]] = {}
    for number, row in _rows(context, file):
        if row.get(field) or not any(row.values()) or not _is_required(file, field, row):
            continue
        cell = Cell(file, number, _key(file, row), field)
        if finder is not None:
            if _needs_shape(context, finder, number):
                _give_shape(outcome, finder, cell)
            continue
        options = _options(context, file, field, row)
        if len(options) == 1:
            outcome.set_cell(cell, ("", options[0][0]), FIELD_CODE, options[0][1])
        elif options:
            groups.setdefault(tuple(options), []).append(cell)
        else:
            _ask(outcome, cell, field)
    for options_of, cells in groups.items():
        outcome.cases.append(_case(context, list(options_of), cells))


def _give_shape(outcome: Outcome, finder: ShapeFinder, cell: Cell) -> None:
    """A shape that fits, else the lines between the stops, else the agency."""
    if settle_shape(outcome, finder, cell, "", FIELD_CODE):
        return
    if not draw_shape(outcome, finder, cell, FIELD_CODE):
        _ask(outcome, cell, cell.field)


def _needs_shape(context: RepairContext, finder: ShapeFinder, row: int) -> bool:
    """Only trips with continuous pickup or drop off need a shape."""
    named = {int(i.get("csvRowNumber", 0)) for i in context.report.samples.get(FIELD_CODE, [])}
    return row in named or len(named) >= 1000 or not finder.trips


def _ask(outcome: Outcome, cell: Cell, field: str) -> None:
    reason = f"{field} is required and nothing else in the feed states it."
    outcome.ask_agency(cell, str(cell.key), FIELD_CODE, reason)


def _case(context: RepairContext, options: list[Option], cells: list[Cell]) -> ChoiceCase:
    first = cells[0]
    rows = dict(_rows(context, first.file))
    sample = {name: value[:60] for name, value in rows[first.row].items() if value}
    return ChoiceCase(
        case_id=f"{FIELD_CODE}:{first.file}:{first.field}:{first.key}",
        notice_code=FIELD_CODE,
        column=first.field,
        old_value="",
        question=f"{first.file} row {first.row} has no {first.field}. Which value is right?",
        candidates=[Candidate(value=v, label=v, evidence=why) for v, why in options],
        cells=cells,
        context={"row": str(sample)[:600]},
    )


def _is_required(file: str, field: str, row: Values) -> bool:
    """Coordinates and names are only required for some location types."""
    if file == "stops.txt" and field in {"stop_name", "stop_lat", "stop_lon"}:
        return row.get("location_type", "") in {"", "0", "1", "2"}
    return True


def _default_category(context: RepairContext, outcome: Outcome) -> None:
    """No product shared by two categories: none is default. Otherwise ask which one is."""
    shared = _categories_that_share_a_product(context)
    rows = _rows(context, RIDERS)
    if not shared:
        outcome.add_column(RIDERS, DEFAULT, COLUMN_CODE, "the required column is missing")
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
