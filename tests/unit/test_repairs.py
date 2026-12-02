"""Each family on a small feed: what it computes, what it asks, what it leaves to the agency."""

import itertools
from pathlib import Path
from typing import Any

import pytest

from gtfsrepair.repairs import line_endings
from gtfsrepair.repairs.base import Outcome, RepairContext
from gtfsrepair.repairs.changes import expand, read_changes, write_changes
from gtfsrepair.repairs.families import FAMILIES, detect, plan
from gtfsrepair.repairs.scope import IN_SCOPE
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator.runner import Report
from tests.feeds import BASE, OVERLAP, make_feed, stop_times

Samples = dict[str, list[dict[str, Any]]]


def context(tmp_path: Path, samples: Samples | None = None, **files: str) -> RepairContext:
    """Unpack a feed and pair it with a report."""
    feed = FeedState.unpack(make_feed(tmp_path / "feed.zip", **files), BlobStore(tmp_path / "b"))
    found = samples or {}
    return RepairContext(feed, Report(errors={code: 1 for code in found}, samples=found))


def after(context: RepairContext, outcome: Outcome, file: str) -> list[str]:
    """Return the lines of a file once the outcome is applied."""
    feed = context.feed.apply(outcome.edits)
    return feed.path(file).read_text(encoding="utf-8").splitlines()


def check_listed(tmp_path: Path, outcome: Outcome) -> None:
    """Every change has a citation and survives the change list file."""
    path = tmp_path / "changes.json"
    assert write_changes(path, outcome.changes) == len(outcome.changes)
    rules, lines = read_changes(path)
    assert len([expand(line, rules) for line in lines]) == len(outcome.changes)


def test_plan_runs_only_the_families_of_the_codes() -> None:
    assert plan({"duplicate_key": 1, "invalid_line_ending": 1}) == ["line_endings", "duplicates"]
    assert plan({"some_other_code": 1}) == []


def test_exact_copies_go_and_part_rows_go(tmp_path: Path) -> None:
    rows = "service_id,date,exception_type\nWK,20261225,2\nWK,20261225,2\n"
    rows += "WK,20261226,\nWK,20261226,1\n"
    samples: Samples = {"duplicate_key": [{"filename": "calendar_dates.txt"}]}
    c = context(tmp_path, samples, calendar_dates=rows)
    outcome, _ = detect("duplicates", c)
    assert after(c, outcome, "calendar_dates.txt")[1:] == ["WK,20261225,2", "WK,20261226,1"]
    check_listed(tmp_path, outcome)


def test_rows_that_differ_are_a_choice(tmp_path: Path) -> None:
    rows = "service_id,date,exception_type\nWK,20261225,2\nWK,20261225,1\n"
    c = context(
        tmp_path, {"duplicate_key": [{"filename": "calendar_dates.txt"}]}, calendar_dates=rows
    )
    outcome, _ = detect("duplicates", c)
    assert len(outcome.cases) == 1
    case = outcome.cases[0]
    assert [item.evidence for item in case.candidates] == [
        "exception_type=2 (in 1 rows of the file)",
        "exception_type=1 (in 1 rows of the file)",
    ]
    edits = case.edits_for(case.candidates[0])
    assert [(cell.row, old) for cell, old, _ in edits] == [(3, "WK,20261225,1")]


def test_repeated_sequences_are_renumbered(tmp_path: Path) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}).replace(
        "T1,08:10:00,08:10:00,S2,2", "T1,08:10:00,08:10:00,S2,1"
    )
    c = context(tmp_path, {"duplicate_key": [{"filename": "stop_times.txt"}]}, stop_times=text)
    outcome, _ = detect("duplicates", c)
    lines = after(c, outcome, "stop_times.txt")[1:5]
    assert [line.split(",")[4] for line in lines] == ["1", "2", "3", "4"]
    check_listed(tmp_path, outcome)


def test_repeated_sequences_out_of_time_go_to_the_agency(tmp_path: Path) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}).replace(
        "T1,08:10:00,08:10:00,S2,2", "T1,07:10:00,07:10:00,S2,1"
    )
    c = context(tmp_path, {"duplicate_key": [{"filename": "stop_times.txt"}]}, stop_times=text)
    outcome, _ = detect("duplicates", c)
    assert outcome.decisions[0].field == "stop_sequence"


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (("0", "0", "2224", "3336"), ["0", "1112", "2224", "3336"]),
        (("0", "1112", "900", "3336"), ["0", "1112", "2224", "3336"]),
    ],
)
def test_stop_distances_are_interpolated(
    tmp_path: Path, values: tuple[str, ...], expected: list[str]
) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}, values)
    c = context(tmp_path, {"decreasing_or_equal_stop_time_distance": [{}]}, stop_times=text)
    outcome, _ = detect("stop_distances", c)
    found = [float(line.split(",")[5]) for line in after(c, outcome, "stop_times.txt")[1:5]]
    assert found == pytest.approx([float(v) for v in expected], rel=0.01)
    assert all(a < b for a, b in itertools.pairwise(found))
    check_listed(tmp_path, outcome)


def test_all_zero_distances_are_measured(tmp_path: Path) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}, ("0", "0", "0", "0"))
    c = context(tmp_path, {"decreasing_or_equal_stop_time_distance": [{}]}, stop_times=text)
    outcome, _ = detect("stop_distances", c)
    found = [float(line.split(",")[5]) for line in after(c, outcome, "stop_times.txt")[1:5]]
    assert found == pytest.approx([0, 1112, 2224, 3336], abs=2)


def test_stops_at_one_place_get_small_steps(tmp_path: Path) -> None:
    stops = BASE["stops.txt"]
    for at in ("34.0100", "34.0200", "34.0300"):
        stops = stops.replace(at, "34.0000")
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}, ("5", "5", "5", "5"))
    trips = BASE["trips.txt"].replace(",SH,", ",,")
    c = context(
        tmp_path,
        {"decreasing_or_equal_stop_time_distance": [{}]},
        stop_times=text,
        stops=stops,
        trips=trips,
    )
    outcome, _ = detect("stop_distances", c)
    found = [line.split(",")[5] for line in after(c, outcome, "stop_times.txt")[1:5]]
    assert found == ["5", "5.001", "5.002", "5.003"]


def test_a_trip_past_its_shape_ends_at_the_shape(tmp_path: Path) -> None:
    stops = BASE["stops.txt"].replace("34.0300", "34.0310")
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}, ("0", "1112", "2224", "3400"))
    c = context(
        tmp_path, {"trip_distance_exceeds_shape_distance": [{}]}, stop_times=text, stops=stops
    )
    outcome, _ = detect("stop_distances", c)
    assert len(outcome.changes) == 3
    assert {change.new for change in outcome.changes} == {"3336.00"}


def test_a_half_measured_shape_is_measured(tmp_path: Path) -> None:
    shapes = BASE["shapes.txt"].replace("2,1112", "2,").replace("4,3336", "4,")
    stops = BASE["stops.txt"].replace("34.0300", "34.0310")
    c = context(
        tmp_path, {"trip_distance_exceeds_shape_distance": [{}]}, shapes=shapes, stops=stops
    )
    outcome, _ = detect("stop_distances", c)
    assert any(change.file == "shapes.txt" for change in outcome.changes)
    check_listed(tmp_path, outcome)


@pytest.mark.parametrize("bad", ["2,0", "2,9999"])
def test_shape_distances_are_interpolated(tmp_path: Path, bad: str) -> None:
    shapes = BASE["shapes.txt"].replace("2,1112", bad)
    c = context(tmp_path, {"equal_shape_distance_diff_coordinates": [{}]}, shapes=shapes)
    outcome, _ = detect("shapes", c)
    found = [float(line.split(",")[4]) for line in after(c, outcome, "shapes.txt")[1:]]
    assert found == pytest.approx([0, 1112, 2224, 3336], abs=2)
    check_listed(tmp_path, outcome)


FK: Samples = {
    "foreign_key_violation": [{"childFilename": "trips.txt", "childFieldName": "service_id"}]
}


def test_one_parent_after_case_and_zeros_is_computed(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace("R1,WK,T1", "R1,wk ,T1")
    c = context(tmp_path, FK, trips=trips)
    outcome, _ = detect("foreign_keys", c)
    assert [(change.old, change.new) for change in outcome.changes] == [("wk", "WK")]
    check_listed(tmp_path, outcome)


def test_close_parents_are_a_choice(tmp_path: Path) -> None:
    calendar = (
        BASE["calendar.txt"]
        + BASE["calendar.txt"].splitlines()[1].replace("WK", "SERVICE-2026-A")
        + "\n"
    )
    calendar += BASE["calendar.txt"].splitlines()[1].replace("WK", "SERVICE-2026-B") + "\n"
    trips = BASE["trips.txt"].replace("R1,WK,T1", "R1,SERVICE-2026-C,T1")
    c = context(tmp_path, FK, trips=trips, calendar=calendar)
    outcome, _ = detect("foreign_keys", c)
    assert len(outcome.cases[0].candidates) == 2


def test_no_parent_goes_to_the_agency_with_removal_as_an_option(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace("R1,WK,T1", "R1,ZZZZZZ,T1")
    outcome, _ = detect("foreign_keys", context(tmp_path, FK, trips=trips))
    assert outcome.changes == []
    assert "remove these rows" in outcome.decisions[0].options


SHAPE_FK: Samples = {
    "foreign_key_violation": [{"childFilename": "trips.txt", "childFieldName": "shape_id"}]
}


def test_a_lost_shape_comes_from_the_twin_trip(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace("R1,WK,T1,0,SH", "R1,WK,T1,0,GONE")
    c = context(tmp_path, SHAPE_FK, trips=trips)
    outcome, _ = detect("foreign_keys", c)
    assert [(change.old, change.new) for change in outcome.changes] == [("GONE", "SH")]


def test_a_lost_shape_comes_from_geometry(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace("R2,WK,T3,0,SH", "R2,WK,T3,0,GONE")
    c = context(tmp_path, SHAPE_FK, trips=trips)
    outcome, _ = detect("foreign_keys", c)
    assert outcome.changes[0].new == "SH"
    assert "passes every stop" in outcome.changes[0].evidence


def test_a_lost_shape_with_no_match_is_cleared(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace(",SH,", ",GONE,")
    shapes = BASE["shapes.txt"].replace("34.0", "35.0")
    c = context(tmp_path, SHAPE_FK, trips=trips, shapes=shapes)
    outcome, _ = detect("foreign_keys", c)
    assert {change.new for change in outcome.changes} == {""}
    check_listed(tmp_path, outcome)


def missing(file: str, field: str, code: str = "missing_required_field") -> Samples:
    """Return the samples of one missing value."""
    return {code: [{"filename": file, "fieldName": field, "csvRowNumber": 2}]}


def test_agency_url_comes_from_the_publisher(tmp_path: Path) -> None:
    agency = BASE["agency.txt"].replace("https://example.com", "")
    c = context(tmp_path, missing("agency.txt", "agency_url"), agency=agency)
    outcome, _ = detect("required", c)
    assert outcome.changes[0].new == "https://example.com"
    check_listed(tmp_path, outcome)


def test_a_missing_day_is_a_choice(tmp_path: Path) -> None:
    calendar = BASE["calendar.txt"].replace("1,1,1,1,1,0,0", "1,1,1,1,1,0,")
    c = context(tmp_path, missing("calendar.txt", "sunday"), calendar=calendar)
    outcome, _ = detect("required", c)
    assert [item.value for item in outcome.cases[0].candidates] == ["1", "0"]


def test_a_missing_language_is_a_choice(tmp_path: Path) -> None:
    rows = "table_name,field_name,language,translation,field_value\nstops,stop_name,,Uno,First\n"
    c = context(tmp_path, missing("translations.txt", "language"), translations=rows)
    outcome, _ = detect("required", c)
    assert "en" in [item.value for item in outcome.cases[0].candidates]


def test_nothing_in_the_feed_goes_to_the_agency(tmp_path: Path) -> None:
    c = context(
        tmp_path,
        missing("routes.txt", "route_type"),
        routes=BASE["routes.txt"].replace("Main Street,3", "Main Street,"),
    )
    outcome, _ = detect("required", c)
    assert outcome.decisions[0].field == "route_type"


def test_empty_rows_are_dropped(tmp_path: Path) -> None:
    c = context(
        tmp_path,
        missing("routes.txt", "route_id"),
        routes=BASE["routes.txt"] + ",,,,\n",
    )
    outcome, _ = detect("required", c)
    assert [change.evidence for change in outcome.changes] == ["the row holds no value"]
    check_listed(tmp_path, outcome)


def test_a_required_shape_is_found_or_drawn(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace(",SH,", ",,")
    c = context(tmp_path, missing("trips.txt", "shape_id"), trips=trips)
    outcome, _ = detect("required", c)
    assert outcome.changes[0].new == "SH"
    far = BASE["shapes.txt"].replace("34.0", "35.0")
    other = tmp_path / "other"
    other.mkdir()
    c = context(other, missing("trips.txt", "shape_id"), trips=trips, shapes=far)
    outcome, _ = detect("required", c)
    added = [change for change in outcome.changes if change.row == 0]
    assert len(added) == 4
    assert "straight lines" in added[0].evidence
    check_listed(other, outcome)


RIDERS = "rider_category_id,rider_category_name\nadult,Adult\nchild,Child\n"
PRODUCTS = "fare_product_id,rider_category_id,amount,currency\n"


def test_default_category_is_a_choice_when_products_are_shared(tmp_path: Path) -> None:
    samples = missing("rider_categories.txt", "is_default_fare_category", "missing_required_column")
    products = PRODUCTS + "ride,adult,2.00,USD\nride,child,1.00,USD\n"
    c = context(tmp_path, samples, rider_categories=RIDERS, fare_products=products)
    outcome, _ = detect("required", c)
    case = outcome.cases[0]
    assert [new for _, _, new in case.edits_for(case.candidates[0])] == ["1", "0"]


def test_default_category_is_computed_when_none_is_shared(tmp_path: Path) -> None:
    samples = missing("rider_categories.txt", "is_default_fare_category", "missing_required_column")
    products = PRODUCTS + "ride,adult,2.00,USD\n"
    c = context(tmp_path, samples, rider_categories=RIDERS, fare_products=products)
    outcome, _ = detect("required", c)
    assert after(c, outcome, "rider_categories.txt")[0].endswith(",is_default_fare_category")
    check_listed(tmp_path, outcome)


def test_a_missing_name_column_takes_the_id(tmp_path: Path) -> None:
    samples = missing("rider_categories.txt", "rider_category_name", "missing_required_column")
    c = context(tmp_path, samples, rider_categories="rider_category_id\nadult\n")
    outcome, _ = detect("required", c)
    assert after(c, outcome, "rider_categories.txt") == [
        "rider_category_id,rider_category_name",
        "adult,adult",
    ]


def test_a_missing_column_with_no_source_goes_to_the_agency(tmp_path: Path) -> None:
    samples = missing("routes.txt", "route_type", "missing_required_column")
    c = context(tmp_path, samples, routes="route_id,agency_id\nR1,A\nR2,A\n")
    outcome, _ = detect("required", c)
    assert outcome.decisions[0].field == "route_type"


def test_old_translations_are_converted(tmp_path: Path) -> None:
    samples = missing("translations.txt", "field_name", "missing_required_column")
    trips = (
        BASE["trips.txt"]
        .replace("block_id", "block_id,trip_headsign")
        .replace(",B1\n", ",B1,First\n")
        .replace(",B2\n", ",B2,\n")
    )
    rows = "trans_id,lang,translation\nFirst,en,Uno\nNowhere,en,None\n"
    c = context(tmp_path, samples, translations=rows, trips=trips)
    outcome, _ = detect("required", c)
    lines = after(c, outcome, "translations.txt")
    assert lines[0] == "trans_id,lang,translation,table_name,field_name,language,field_value"
    assert lines[1] == "First,en,Uno,stops,stop_name,en,First"
    assert lines[2] == "Nowhere,en,None,stops,stop_name,en,Nowhere"
    assert lines[3] == "First,en,Uno,trips,trip_headsign,en,First"
    check_listed(tmp_path, outcome)


def test_near_origin_uses_the_schedule(tmp_path: Path) -> None:
    stops = BASE["stops.txt"].replace("34.0100,-118.0000", "0,0")
    c = context(tmp_path, {"point_near_origin": [{}]}, stops=stops)
    outcome, _ = detect("near_origin", c)
    assert [change.new for change in outcome.changes] == ["34.010000", "-118.000000"]
    check_listed(tmp_path, outcome)


def test_near_origin_with_two_places_is_a_choice(tmp_path: Path) -> None:
    stops = BASE["stops.txt"].replace("S2,Second,34.0100,-118.0000", "S2,Fourth,0,0")
    c = context(tmp_path, {"point_near_origin": [{}]}, stops=stops)
    outcome, _ = detect("near_origin", c)
    case = outcome.cases[0]
    assert len(case.candidates) == 2
    assert [new for _, _, new in case.edits_for(case.candidates[0])] == ["34.030000", "-118.000000"]


def test_near_origin_with_no_place_goes_to_the_agency(tmp_path: Path) -> None:
    stops = BASE["stops.txt"] + "S9,Lost,0.0,0.0,1\n"
    c = context(tmp_path, {"point_near_origin": [{}]}, stops=stops)
    outcome, _ = detect("near_origin", c)
    assert outcome.decisions[0].value == "S9"


def test_timepoints(tmp_path: Path) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8})
    text = text.replace("T1,08:10:00,08:10:00", "T1,08:10:00,").replace(
        "T2,09:10:00,09:10:00", "T2,,"
    )
    c = context(tmp_path, {"stop_time_timepoint_without_times": [{}]}, stop_times=text)
    outcome, _ = detect("timepoints", c)
    assert [(change.field, change.new) for change in outcome.changes] == [
        ("departure_time", "08:10:00"),
        ("timepoint", "0"),
    ]
    check_listed(tmp_path, outcome)


def test_currency(tmp_path: Path) -> None:
    rows = PRODUCTS + "a,,2,USD\nb,,200.0,JPY\nc,,2.005,USD\nd,,2.00,USD\ne,,x,USD\n"
    c = context(tmp_path, {"invalid_currency_amount": [{}]}, fare_products=rows)
    outcome, _ = detect("currency", c)
    assert [change.new for change in outcome.changes] == ["2.00", "200"]
    assert len(outcome.decisions) == 2
    check_listed(tmp_path, outcome)


def test_transfer_count_is_a_choice(tmp_path: Path) -> None:
    rows = "from_leg_group_id,to_leg_group_id,fare_transfer_type\nG,G,0\nG,H,0\n"
    code = "fare_transfer_rule_without_transfer_count"
    c = context(tmp_path, {code: [{}]}, fare_transfer_rules=rows)
    outcome, _ = detect("transfer_count", c)
    assert [item.value for item in outcome.cases[0].candidates] == ["-1", "1"]
    assert outcome.cases[0].new_column == ("fare_transfer_rules.txt", "transfer_count")


def test_the_later_overlapping_trip_moves_to_a_new_block(tmp_path: Path) -> None:
    c = context(tmp_path, {"block_trips_with_overlapping_stop_times": [{}]}, **OVERLAP)
    outcome, _ = detect("blocks", c)
    assert outcome.cases == []
    assert [(change.old, change.new) for change in outcome.changes] == [("B1", "B1-2")]
    assert after(c, outcome, "trips.txt")[1:] == [
        "R1,WK,T1,0,SH,B1",
        "R1,WK,T2,0,SH,B1-2",
        "R2,WK,T3,0,SH,B2",
    ]
    check_listed(tmp_path, outcome)


def test_sequential_trips_stay_together(tmp_path: Path) -> None:
    trips = "route_id,service_id,trip_id,direction_id,shape_id,block_id\n"
    names = [f"X{i}" for i in range(6)]
    trips += "".join(f"R1,WK,{name},0,SH,B1\n" for name in names)
    hours = {"X0": 8, "X1": 8, "X2": 9, "X3": 9, "X4": 10, "X5": 10}
    c = context(
        tmp_path,
        {"block_trips_with_overlapping_stop_times": [{}]},
        trips=trips,
        stop_times=stop_times(hours),
    )
    outcome, _ = detect("blocks", c)
    assert {change.key[0][1]: change.new for change in outcome.changes} == {
        "X1": "B1-2",
        "X3": "B1-2",
        "X5": "B1-2",
    }


def test_a_new_block_id_never_takes_an_existing_one(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace("R2,WK,T3,0,SH,B2", "R2,WK,T3,0,SH,B1-2")
    c = context(tmp_path, {"block_trips_with_overlapping_stop_times": [{}]}, trips=trips, **OVERLAP)
    outcome, _ = detect("blocks", c)
    assert [change.new for change in outcome.changes] == ["B1-2b"]


def test_removed_service_days_do_not_overlap(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace("R1,WK,T2", "R1,SU,T2")
    calendar = BASE["calendar.txt"] + "SU,0,0,0,0,0,0,1,20261101,20270131\n"
    dates = "service_id,date,exception_type\nSU,20261122,2\nSU,20261121,1\n"
    c = context(
        tmp_path,
        {"block_trips_with_overlapping_stop_times": [{}]},
        trips=trips,
        calendar=calendar,
        calendar_dates=dates,
        **OVERLAP,
    )
    outcome, _ = detect("blocks", c)
    assert outcome.changes == []


def test_line_endings(tmp_path: Path) -> None:
    routes = BASE["routes.txt"].replace("\n", "\r", 1)
    c = context(tmp_path, {"invalid_line_ending": [{"filename": "routes.txt"}]}, routes=routes)
    outcome, replaced = line_endings.repair(c)
    assert c.feed.blobs.path(replaced["routes.txt"]).read_bytes() == BASE["routes.txt"].encode()
    check_listed(tmp_path, outcome)


def test_every_family_code_is_in_scope() -> None:
    assert frozenset().union(*(item.codes for item in FAMILIES)) <= IN_SCOPE


def test_many_conflicts_are_one_rule_choice(tmp_path: Path) -> None:
    rows = "service_id,date,exception_type\n"
    rows += "".join(f"WK,202612{day:02},{kind}\n" for day in range(1, 23) for kind in (2, 1))
    samples: Samples = {"duplicate_key": [{"filename": "calendar_dates.txt"}]}
    c = context(tmp_path, samples, calendar_dates=rows)
    outcome, _ = detect("duplicates", c)
    case = outcome.cases[0]
    assert [item.value for item in case.candidates] == ["first", "last", "common"]
    dropped = [old for _, old, _ in case.edits_for(case.candidates[1])]
    assert len(dropped) == 22
    assert all(old.endswith(",2") for old in dropped)


def test_without_samples_every_keyed_file_is_read(tmp_path: Path) -> None:
    rows = "service_id,date,exception_type\nWK,20261225,2\nWK,20261225,2\n"
    c = context(tmp_path, {"duplicate_key": []}, calendar_dates=rows)
    c = RepairContext(c.feed, Report(errors={"duplicate_key": 1}))
    outcome, _ = detect("duplicates", c)
    assert after(c, outcome, "calendar_dates.txt")[1:] == ["WK,20261225,2"]
