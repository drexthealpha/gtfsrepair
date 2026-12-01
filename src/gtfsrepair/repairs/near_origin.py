"""point_near_origin: a stop at (0, 0) gets a place from its parent, its twin or its neighbors."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import Cell, ChoiceCase, Outcome, RepairContext
from gtfsrepair.repairs.geometry import Point, meters
from gtfsrepair.repairs.shape_dist import point_of

CODE = "point_near_origin"
SAME_M = 30.0
FAR_M = 20_000.0
MAX_PLACES = 6


@dataclass
class Stop:
    row: int
    stop_id: str
    name: str
    parent: str
    point: Point | None
    old: tuple[str, str]


@dataclass
class Neighbors:
    """The stops that come just before and just after a stop, with counts."""

    pairs: Counter[tuple[str, str]] = field(default_factory=Counter)


@dataclass
class Atlas:
    """Every stop, by id and by name, and what surrounds the lost ones."""

    stops: dict[str, Stop]
    by_name: dict[str, list[Stop]]
    around: dict[str, Neighbors]


def repair(context: RepairContext) -> Outcome:
    """Offer every place the feed supports; one place is computed, two or more are a choice."""
    outcome = Outcome()
    stops = _stops(context)
    lost = {item.stop_id for item in stops.values() if item.point is None}
    by_name: dict[str, list[Stop]] = {}
    for item in stops.values():
        if item.point is not None and item.name:
            by_name.setdefault(item.name, []).append(item)
    atlas = Atlas(stops, by_name, _neighbors(context, lost) if lost else {})
    for stop_id in sorted(lost):
        _settle(outcome, stops[stop_id], _places(atlas, stops[stop_id]))
    return outcome


def _stops(context: RepairContext) -> dict[str, Stop]:
    names = ("stop_id", "stop_name", "parent_station", "stop_lat", "stop_lon")
    found = {}
    for row, (stop_id, name, parent, lat, lon) in context.table("stops.txt", *names):
        if lat and lon:
            found[stop_id] = Stop(row, stop_id, name, parent, point_of(lat, lon), (lat, lon))
    return found


def _neighbors(context: RepairContext, lost: set[str]) -> dict[str, Neighbors]:
    """Read stop_times once and note the stops around each lost stop."""
    found: dict[str, Neighbors] = {}

    def note(before: str, stop_id: str, after: str) -> None:
        if stop_id in lost:
            found.setdefault(stop_id, Neighbors()).pairs[(before, after)] += 1

    trip, before, here = "", "", ""
    for _, (trip_id, stop_id) in context.table("stop_times.txt", "trip_id", "stop_id"):
        if trip_id != trip:
            note(before, here, "")
            trip, before, here = trip_id, "", stop_id
            continue
        note(before, here, stop_id)
        before, here = here, stop_id
    note(before, here, "")
    return found


def _middles(atlas: Atlas, stop: Stop) -> list[Point]:
    """Return the points halfway between the usual stops before and after."""
    around = atlas.around.get(stop.stop_id, Neighbors())
    found = []
    for (left, right), _ in around.pairs.most_common(3):
        a, b = atlas.stops.get(left), atlas.stops.get(right)
        if a and b and a.point and b.point and meters(a.point, b.point) < FAR_M:
            found.append(((a.point[0] + b.point[0]) / 2, (a.point[1] + b.point[1]) / 2))
    return found


def _places(atlas: Atlas, stop: Stop) -> list[tuple[Point, str]]:
    """Return the places the feed supports, with the reason for each."""
    found: list[tuple[Point, str]] = []

    def add(point: Point | None, why: str) -> None:
        if point and all(meters(point, other) > SAME_M for other, _ in found):
            found.append((point, why))

    parent = atlas.stops.get(stop.parent)
    if parent is not None:
        add(parent.point, f"the place of its parent station {stop.parent}")
    middles = _middles(atlas, stop)
    for twin in atlas.by_name.get(stop.name, []):
        where = twin.point
        if where and (not middles or any(meters(where, m) < FAR_M for m in middles)):
            add(where, f"the place of stop {twin.stop_id}, which has the same name")
    for middle in middles[:2]:
        add(middle, "halfway between the stops before and after it")
    return found[:MAX_PLACES]


def _settle(outcome: Outcome, stop: Stop, places: list[tuple[Point, str]]) -> None:
    """Compute, choose or list."""
    cells = [
        Cell("stops.txt", stop.row, {"stop_id": stop.stop_id}, name)
        for name in ("stop_lat", "stop_lon")
    ]
    if len(places) == 1 and "parent station" in places[0][1]:
        for cell, value, old in zip(cells, places[0][0], stop.old, strict=True):
            outcome.set_cell(cell, (old, f"{value:.6f}"), CODE, places[0][1])
        return
    if len(places) >= 2:
        outcome.cases.append(_case(stop, cells, places))
        return
    options = [f"{p[0]:.6f}, {p[1]:.6f}: {why}" for p, why in places]
    reason = f"Stop {stop.stop_id} ({stop.name}) is at 0, 0 and the feed gives no sure place."
    outcome.ask_agency(cells[0], stop.stop_id, CODE, reason, options)


def _case(stop: Stop, cells: list[Cell], places: list[tuple[Point, str]]) -> ChoiceCase:
    def edits(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        values = chosen.value.split(" ")
        return [(c, old, new) for c, old, new in zip(cells, stop.old, values, strict=True)]

    return ChoiceCase(
        case_id=f"{CODE}:{stop.stop_id}",
        notice_code=CODE,
        column="stop_lat",
        old_value=stop.old[0],
        question=f"Stop {stop.name!r} is at 0, 0. Which place is its own?",
        candidates=[
            Candidate(value=f"{p[0]:.6f} {p[1]:.6f}", label=f"{p[0]:.6f}, {p[1]:.6f}", evidence=why)
            for p, why in places
        ],
        cells=cells[:1],
        context={"stop_id": stop.stop_id, "stop_name": stop.name},
        per_candidate=edits,
    )
