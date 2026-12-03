"""The rare paths of each repair family, on tiny feeds and hand-made values."""

import sys
from datetime import date
from pathlib import Path

import pytest

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs import (
    blocks,
    duplicates,
    foreign_keys,
    geometry,
    line_endings,
    near_origin,
    required,
    rules,
    shape_dist,
    shape_match,
    translations,
)
from gtfsrepair.repairs.base import MAX_CANDIDATES, Cell, ChangeRow, ChoiceCase, Outcome
from gtfsrepair.repairs.changes import read_changes, write_changes
from gtfsrepair.repairs.families import detect
from tests.feeds import BASE, stop_times
from tests.unit.test_repairs import Samples, context, missing

DAY = date(2026, 11, 2)


def test_a_case_without_its_own_edits_sets_every_cell() -> None:
    cell = Cell("routes.txt", 2, {"route_id": "R1"}, "route_type")
    case = ChoiceCase("c", "code", "route_type", "", "Which?", [], [cell])
    assert case.edits_for(Candidate(value="3", label="bus")) == [(cell, "", "3")]


def test_the_same_question_is_asked_once() -> None:
    outcome = Outcome()
    cell = Cell("routes.txt", 2, {}, "route_type")
    outcome.ask_agency(cell, "x", "code", "why")
    outcome.ask_agency(cell, "x", "code", "why")
    assert len(outcome.decisions) == 1
    assert outcome.decisions[0].count == 2


def test_times_and_dates_that_do_not_read() -> None:
    assert blocks.seconds("08:00") is None
    assert blocks.seconds("08:aa:00") is None
    assert blocks._day("2026xx01") is None


def test_service_days_skip_bad_dates_and_unknown_kinds(tmp_path: Path) -> None:
    calendar = BASE["calendar.txt"] + "XX,1,1,1,1,1,1,1,bad,20270131\n"
    dates = "service_id,date,exception_type\nWK,nodate,1\nWK,20261102,3\nNEW,20261102,1\n"
    c = context(tmp_path, calendar=calendar, calendar_dates=dates)
    days = blocks.service_days(c)
    assert days["XX"] == set()
    assert DAY in days["WK"]
    assert days["NEW"] == {DAY}


def test_trips_without_block_or_times_are_left_out(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace(",B2\n", ",\n")
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}).replace("T2,09:00:00,09:00:00", "T2,,")
    c = context(tmp_path, trips=trips, stop_times=text)
    assert [span.trip_id for span in blocks._spans(c)["B1"]] == ["T1"]


def span(
    trip: str, first: tuple[int, int], last: tuple[int, int], stops: tuple[str, str]
) -> blocks.Span:
    """Return one trip of a block on the service S."""
    return blocks.Span(2, trip, "S", "R", first, last, stops)


def test_overlaps_stop_at_later_trips_and_skip_touching_ends() -> None:
    days = {"S": {DAY}}
    one = span("A", (0, 0), (100, 200), ("x", "y"))
    two = span("B", (100, 200), (300, 300), ("y", "z"))
    three = span("C", (400, 400), (500, 500), ("z", "w"))
    assert blocks.overlaps([one, two, three], days) == []


def test_trips_on_other_days_share_a_lane() -> None:
    days = {"S": {DAY}, "T": set()}
    one = span("A", (0, 0), (100, 100), ("x", "y"))
    other = blocks.Span(3, "B", "T", "R", (50, 50), (150, 150))
    assert blocks.lanes([one, other], days) == [[one, other]]


def test_changes_keep_the_explanation(tmp_path: Path) -> None:
    path = tmp_path / "changes.json"
    row = ChangeRow("stop_times.txt", 2, (), "shape_dist_traveled", "1", "2", shape_dist.STOP_TIMES)
    candidates = '[{"value": "2", "label": "two"}]'
    write_changes(path, [row._replace(explanation="because", model="m", candidates=candidates)])
    _, lines = read_changes(path)
    line = next(lines)
    assert (line["explanation"], line["model"]) == ("because", "m")


def test_a_change_file_cut_short_still_reads(tmp_path: Path) -> None:
    path = tmp_path / "short.json"
    path.write_text('{"schema":"x","rules":[\n\n{"rule":0}\n', encoding="utf-8")
    rules_found, lines = read_changes(path)
    assert rules_found == [{"rule": 0}]
    assert list(lines) == []


DUP: Samples = {duplicates.CODE: [{"filename": "calendar_dates.txt"}]}


def test_a_named_file_without_its_key_columns_is_left(tmp_path: Path) -> None:
    c = context(tmp_path, DUP, calendar_dates="other\n1\n1\n")
    outcome, _ = detect("duplicates", c)
    assert outcome == Outcome()


def test_a_value_equal_to_its_key_is_said(tmp_path: Path) -> None:
    rows = "service_id,date,exception_type\nWK,20261225,2\nWK,20261225,WK\nWK,20261226,1\n"
    outcome, _ = detect("duplicates", context(tmp_path, DUP, calendar_dates=rows))
    evidence = outcome.cases[0].candidates[1].evidence
    assert "equals the key of its row" in evidence


def test_the_common_rule_keeps_the_common_rows(tmp_path: Path) -> None:
    rows = "service_id,date,exception_type\n"
    rows += "".join(f"WK,202612{day:02},{kind}\n" for day in range(1, 23) for kind in (2, 1))
    rows += "WK,20261230,1\n"
    outcome, _ = detect("duplicates", context(tmp_path, DUP, calendar_dates=rows))
    case = outcome.cases[0]
    dropped = [old for _, old, _ in case.edits_for(case.candidates[2])]
    assert all(old.endswith(",2") for old in dropped)


def test_close_parents_in_every_way() -> None:
    assert foreign_keys.close_parents("a", ["x"] * (foreign_keys.MAX_POOL + 1)) == []
    assert foreign_keys.close_parents("wk", ["WK"]) == [(1.0, "WK")]
    assert foreign_keys.close_parents("abcdefghij", ["jihgfedcba"]) == []


def test_geometry_edges() -> None:
    assert geometry.project([(1.0, 1.0)], [(0.0, 0.0)]) == [(0, 0.0)]
    assert geometry.fill_between([1.0, 2.0], [0.0, 1.0], {0}, 0.0) is None
    assert geometry.fill_between([5.0, 3.0], [0.0, 10.0], {0, 1}, 0.0) is None
    assert geometry.fill_between([None, 10.0, 20.0], [0.0, 10.0, 20.0], {1, 2}, 0.0) == [
        0.0,
        10.0,
        20.0,
    ]
    assert geometry.fill_between([None, 0.0, 10.0], [0.0, 10.0, 20.0], {1, 2}, 0.0) is None
    assert geometry.fill_between([0.0, 10.0, None], [0.0, 10.0, 20.0], {0, 1}, 5.0) is None
    assert geometry.fill_between([0.0, 10.0, None], [0.0, 10.0, 20.0], {0, 1}, 0.0) == [
        0.0,
        10.0,
        20.0,
    ]
    assert geometry.format_increasing([1.0, 1.0], ["", ""], set()) is None


def test_good_line_endings_are_left(tmp_path: Path) -> None:
    c = context(tmp_path, {line_endings.CODE: [{"filename": "routes.txt"}]})
    outcome, replaced = detect("line_endings", c)
    assert (outcome.changes, replaced) == ([], {})


def test_neighbors_without_a_side_or_a_time_span() -> None:
    around = near_origin.Neighbors()
    around.note(None, ("L", 5), [])
    around.note(("A", 10), ("L", 10), [("B", 10)])
    assert around.share == {}
    assert sum(around.pairs.values()) == 2


def test_stops_without_coordinates_are_not_lost(tmp_path: Path) -> None:
    stops = BASE["stops.txt"] + "S9,Lost,,,1\n"
    outcome, _ = detect("near_origin", context(tmp_path, {near_origin.CODE: [{}]}, stops=stops))
    assert outcome == Outcome()


def place(stop_id: str, point: tuple[float, float] | None, parent: str = "") -> near_origin.Stop:
    """Return one stop of an atlas named Name."""
    return near_origin.Stop(2, stop_id, "Name", parent, point, ("0", "0"))


def test_a_parent_and_platforms_come_before_the_neighbors() -> None:
    lost = place("L", None, "P")
    stops = {
        "L": lost,
        "P": place("P", (34.0, -118.0)),
        "C": place("C", (34.001, -118.0), "L"),
        "A": place("A", (34.0, -118.0)),
        "B": place("B", (34.002, -118.0)),
    }
    twin = place("T", (40.0, -100.0))
    around = near_origin.Neighbors()
    around.pairs.update({("X", "B"): 2, ("A", "B"): 1})
    atlas = near_origin.Atlas(stops, {"Name": [twin]}, {"L": around}, {"L": [stops["C"]]})
    found = near_origin._places(atlas, lost)
    assert [why for _, why in found] == [
        "the place of its parent station P",
        "the middle of its 1 platforms",
    ]


def test_columns_unknown_to_the_reference_are_skipped(tmp_path: Path) -> None:
    samples = missing("routes.txt", "bogus_column", "missing_required_column")
    outcome, _ = detect("required", context(tmp_path, samples))
    assert outcome == Outcome()


def test_web_addresses_stop_at_the_candidate_limit(tmp_path: Path) -> None:
    routes = "route_id,agency_id,route_short_name,route_type,route_url\n"
    routes += "".join(f"R{i},A,{i},3,https://host{i}.example.com/x\n" for i in range(10))
    found = required._urls(context(tmp_path, routes=routes))
    assert len(found) == MAX_CANDIDATES


def test_stop_names_come_from_the_parent_station(tmp_path: Path) -> None:
    stops = (
        "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n"
        "P,Station,34.0,-118.0,1,\n"
        "S1,,34.0,-118.0,0,P\n"
        "S2,,34.0,-118.0,0,\n"
        "N1,,,,3,P\n"
    )
    outcome, _ = detect(
        "required", context(tmp_path, missing("stops.txt", "stop_name"), stops=stops)
    )
    assert [change.new for change in outcome.changes] == ["Station"]
    assert [item.key for item in outcome.decisions] == [{"stop_id": "S2"}]


def test_many_services_narrow_to_the_route(tmp_path: Path) -> None:
    line = BASE["calendar.txt"].splitlines()[1]
    calendar = BASE["calendar.txt"]
    calendar += "".join(line.replace("WK", f"S{i}") + "\n" for i in range(9))
    calendar += line.replace("WK", "") + "\n"
    trips = BASE["trips.txt"].replace("R1,WK,T1", "R1,,T1").replace("R2,WK,T3", "R2,S3,T3")
    c = context(tmp_path, missing("trips.txt", "service_id"), trips=trips, calendar=calendar)
    outcome, _ = detect("required", c)
    assert [(change.old, change.new) for change in outcome.changes] == [("", "WK")]


def test_a_trip_with_an_unknown_stop_gets_no_drawn_shape(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace(",SH,", ",,")
    stops = BASE["stops.txt"].replace("34.0100,-118.0000", ",")
    shapes = BASE["shapes.txt"].replace("34.0", "35.0")
    c = context(tmp_path, missing("trips.txt", "shape_id"), trips=trips, stops=stops, shapes=shapes)
    outcome, _ = detect("required", c)
    assert outcome.changes == []
    assert outcome.decisions[0].field == "shape_id"


def test_trips_with_one_pattern_share_one_drawn_shape(tmp_path: Path) -> None:
    trips = BASE["trips.txt"].replace(",SH,", ",,")
    shapes = BASE["shapes.txt"].replace("34.0", "35.0")
    rows = [{"filename": "trips.txt", "fieldName": "shape_id", "csvRowNumber": n} for n in (2, 3)]
    c = context(tmp_path, {required.FIELD_CODE: rows}, trips=trips, shapes=shapes)
    outcome, _ = detect("required", c)
    assert len([change for change in outcome.changes if change.row == 0]) == 4
    assert len({change.new for change in outcome.changes if change.field == "shape_id"}) == 1


def test_categories_without_a_product_category_are_not_shared(tmp_path: Path) -> None:
    samples = missing("rider_categories.txt", "is_default_fare_category", "missing_required_column")
    riders = "rider_category_id,rider_category_name\nadult,Adult\n"
    products = "fare_product_id,rider_category_id,amount,currency\nride,,2.00,USD\n"
    c = context(tmp_path, samples, rider_categories=riders, fare_products=products)
    outcome, _ = detect("required", c)
    assert outcome.changes[-1].new == "0"


def test_rules_that_are_not_there() -> None:
    with pytest.raises(FileNotFoundError):
        rules._load("no_such_rules.json")
    assert rules.type_sentence("stops.txt", "bogus") == ""
    with pytest.raises(KeyError):
        rules.cite("duplicate_key", "stops.txt", "bogus")
    assert rules.lookup_rule("no_such_code", "stops.txt", "stop_name")
    assert rules.lookup_rule("duplicate_key", "nothing.txt", "x")
    assert rules.lookup_rule("duplicate_key", "stops.txt", "bogus")


def test_shape_points_that_do_not_read_are_skipped(tmp_path: Path) -> None:
    shapes = BASE["shapes.txt"] + "SH,34.04,-118.0,abc,4000\n"
    found = shape_dist.Shapes.load(context(tmp_path, shapes=shapes))
    assert len(found.points["SH"]) == 4


def test_points_without_distance_break_nothing() -> None:
    a = shape_dist.ShapePoint(2, 1, (34.0, -118.0), "")
    b = shape_dist.ShapePoint(3, 2, (34.1, -118.0), "5")
    assert shape_dist.shape_problem(a, b) == ""


def shape_file(lats: list[str], dists: list[str]) -> str:
    """Return shapes.txt of one shape SH along a meridian."""
    rows = "".join(
        f"SH,{lat},-118.0000,{n},{dist}\n"
        for n, (lat, dist) in enumerate(zip(lats, dists, strict=True), 1)
    )
    return BASE["shapes.txt"].splitlines()[0] + "\n" + rows


def test_a_shape_with_few_good_values_is_measured_in_meters(tmp_path: Path) -> None:
    lats = [f"34.0{i}00" for i in range(6)]
    shapes = shape_file(lats, ["0", "5000", "4000", "3000", "2000", "1000"])
    c = context(tmp_path, {shape_dist.DECREASE: [{}]}, shapes=shapes)
    outcome, _ = detect("shapes", c)
    assert {change.evidence for change in outcome.changes} == {
        "meters along the shape line from its first point"
    }


def test_a_shape_that_comes_back_to_its_start_goes_to_the_agency(tmp_path: Path) -> None:
    lats = ["34.000000", "34.000009", "34.000018", "34.000000"]
    shapes = shape_file(lats, ["3", "2", "1", "0"])
    c = context(tmp_path, {shape_dist.DECREASE: [{}]}, shapes=shapes)
    outcome, _ = detect("shapes", c)
    assert outcome.decisions[0].value == "SH"


def stop(row: int, stop_id: str, text: str) -> shape_dist.TripStop:
    """Return one stop time of a trip."""
    return shape_dist.TripStop(row, row, stop_id, text)


def test_stop_times_without_stop_are_not_compared() -> None:
    assert not shape_dist.goes_back([stop(2, "S1", "5"), stop(3, "", "1"), stop(4, "S2", "6")])


def test_spread_fills_inside_and_both_ends() -> None:
    assert shape_dist._spread(5, [1, 3], [10.0, 30.0]) == [10.0, 10.0, 20.0, 30.0, 30.0]


def test_trip_tools_need_two_known_places(tmp_path: Path) -> None:
    tools = shape_dist.TripRepair(context(tmp_path))
    assert tools.places("SH", [stop(2, "S1", "0")], "meters") is None
    empty = [stop(2, "S1", ""), stop(3, "S2", "")]
    assert shape_dist._interpolate(tools, "SH", empty, 0.0) == (None, "")


def test_a_run_that_cannot_start_from_zero_is_not_interpolated(tmp_path: Path) -> None:
    tools = shape_dist.TripRepair(context(tmp_path))
    tools.stop_points = {"S1": (34.0, -118.0), "S2": (34.01, -118.0), "S3": (34.02, -118.0)}
    stops = [stop(2, "S1", "5"), stop(3, "S2", "0"), stop(4, "S3", "10")]
    assert shape_dist._interpolate(tools, "", stops, 0.0) == (None, "")


def test_good_trips_and_trips_without_shape_are_left(tmp_path: Path) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8}).replace(
        "T1,08:10:00,08:10:00,S2,2,1112", "T1,08:10:00,08:10:00,S2,2,0"
    )
    trips = BASE["trips.txt"].replace("R2,WK,T3,0,SH", "R2,WK,T3,0,")
    samples: Samples = {shape_dist.STOP_TIMES: [{}], shape_dist.EXCEEDS: [{}]}
    c = context(tmp_path, samples, stop_times=text, trips=trips)
    outcome, _ = detect("stop_distances", c)
    assert {change.key[0] for change in outcome.changes} == {("trip_id", "T1")}


def test_a_trip_with_no_places_and_huge_values_goes_to_the_agency(tmp_path: Path) -> None:
    text = (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence,shape_dist_traveled\n"
        "T9,08:00:00,08:00:00,Q1,1,1e15\nT9,08:10:00,08:10:00,Q2,2,1e15\n"
    )
    c = context(tmp_path, {shape_dist.STOP_TIMES: [{}]}, stop_times=text)
    outcome, _ = detect("stop_distances", c)
    assert outcome.decisions[0].value == "T9"


def test_geometry_needs_two_places_and_a_close_line(tmp_path: Path) -> None:
    shapes = BASE["shapes.txt"] + "FAR,34.0000,-118.0000,1,\nFAR,34.0150,-117.9900,2,\n"
    shapes += "FAR,34.0300,-118.0000,3,\n"
    finder = shape_match.ShapeFinder.build(context(tmp_path, shapes=shapes))
    assert finder.by_geometry(("S1",)) == []
    assert [shape for _, shape in finder.by_geometry(("S1", "S2", "S3", "S4"))] == ["SH"]


def test_two_shapes_that_fit_are_a_choice(tmp_path: Path) -> None:
    lines = BASE["shapes.txt"].splitlines()
    shapes = BASE["shapes.txt"] + "".join(line.replace("SH,", "SH2,") + "\n" for line in lines[1:])
    trips = BASE["trips.txt"].replace("R2,WK,T3,0,SH", "R2,WK,T3,0,GONE")
    samples: Samples = {
        "foreign_key_violation": [{"childFilename": "trips.txt", "childFieldName": "shape_id"}]
    }
    outcome, _ = detect("foreign_keys", context(tmp_path, samples, trips=trips, shapes=shapes))
    assert [item.value for item in outcome.cases[0].candidates] == ["SH", "SH2"]


def test_old_translations_drop_copies_and_add_places_once(tmp_path: Path) -> None:
    rows = "trans_id,lang,translation\nFirst,en,Uno\nFirst,en,Uno\nFirst,en,Una\n"
    routes = BASE["routes.txt"].replace("Main Street", "First")
    c = context(tmp_path, translations=rows, routes=routes)
    outcome = translations.repair(c)
    assert len(outcome.file("translations.txt").drops) == 1
    assert len(outcome.file("translations.txt").added) == 1


def test_both_ways_of_grouping_stop_times_agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    text = stop_times({"T1": 8, "T2": 9, "T3": 8})
    c = context(tmp_path, stop_times=text)
    once = list(shape_dist.trips_by_row(c))
    monkeypatch.setattr(shape_dist, "ONE_PASS_BYTES", 0)
    assert list(shape_dist.trips_by_row(c)) == once


BACK = stop_times({"T1": 8, "T2": 9, "T3": 8}, ("0", "2224", "1112", "3336"))
"""Stop times of three trips whose distances go back."""


def test_the_fast_path_finds_the_trips_the_rows_give(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = context(tmp_path, {shape_dist.STOP_TIMES: [{}]}, stop_times=BACK)
    fast = shape_dist.going_back_fast(c.feed.path("stop_times.txt"))
    assert fast is not None
    assert [trip for trip, _ in fast] == ["T1", "T2", "T3"]
    quick = shape_dist.repair_stop_times(c)
    monkeypatch.setattr(shape_dist, "going_back_fast", lambda _path: None)
    slow = shape_dist.repair_stop_times(c)
    assert (quick.edits, quick.changes) == (slow.edits, slow.changes)


FALLS_BACK = {
    "a lone carriage return": BACK.replace("\n", "\r", 2),
    "an odd quote on a line": BACK.replace("T1,", '"T1,', 1),
    "a blank line": BACK + "\nT9,08:00:00,08:00:00,S1,1,0\n",
    "a bad number": BACK.replace(",2224", ",x2224", 1),
    "a short row": BACK + "T9,08:00:00\n",
}


@pytest.mark.parametrize("name", sorted(FALLS_BACK))
def test_the_fast_path_steps_aside(tmp_path: Path, name: str) -> None:
    path = tmp_path / "stop_times.txt"
    path.write_bytes(FALLS_BACK[name].encode())
    assert shape_dist.going_back_fast(path) is None


def test_the_fast_path_steps_aside_for_a_big_file_or_no_pyarrow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "stop_times.txt"
    path.write_text("trip_id,stop_sequence,stop_id,shape_dist_traveled\nT1,1,S1,0\n")
    assert shape_dist.going_back_fast(path) == []
    monkeypatch.setitem(sys.modules, "pyarrow", None)
    assert shape_dist.going_back_fast(path) is None
    monkeypatch.setattr(shape_dist, "ONE_PASS_BYTES", 1)
    assert shape_dist.going_back_fast(path) is None


def test_the_fast_path_steps_aside_when_rows_and_lines_differ(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pacsv = pytest.importorskip("pyarrow.csv")
    path = tmp_path / "stop_times.txt"
    path.write_bytes(BACK.encode())
    real = pacsv.read_csv
    monkeypatch.setattr(pacsv, "read_csv", lambda *args, **kw: real(*args, **kw).slice(1))
    assert shape_dist.going_back_fast(path) is None


def test_a_trip_the_rows_do_not_confirm_is_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "stop_times.txt"
    path.write_bytes(BACK.encode())
    monkeypatch.setattr(shape_dist, "goes_back", lambda _stops: False)
    assert shape_dist.going_back_fast(path) == []
