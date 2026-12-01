"""point_near_origin: a stop at (0, 0) gets a place from its parent, its twin or its neighbors."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import Cell, ChoiceCase, Outcome, RepairContext
from gtfsrepair.repairs.geometry import Point, meters
from gtfsrepair.repairs.shape_dist import point_of
from gtfsrepair.validator.invariants import clock

CODE = "point_near_origin"
SAME_M = 30.0
FAR_M = 20_000.0
MAX_PLACES = 6


Timed = tuple[str, int | None]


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
    """The stops just before and after a stop, with counts and the scheduled share between."""

    pairs: Counter[tuple[str, str]] = field(default_factory=Counter)
    share: dict[tuple[str, str], float] = field(default_factory=dict)

    def note(self, left: Timed | None, here: Timed, rest: list[Timed]) -> None:
        """Count one visit."""
        right = rest[0] if rest else None
        pair = (left[0] if left else "", right[0] if right else "")
        self.pairs[pair] += 1
        if left and right and None not in (left[1], here[1], right[1]):
            start, now, end = left[1] or 0, here[1] or 0, right[1] or 0
            if end > start:
                self.share.setdefault(pair, min(max((now - start) / (end - start), 0.0), 1.0))


@dataclass
class Atlas:
    """Every stop, by id and by name, and what surrounds the lost ones."""

    stops: dict[str, Stop]
    by_name: dict[str, list[Stop]]
    around: dict[str, Neighbors]
    children: dict[str, list[Stop]]


def repair(context: RepairContext) -> Outcome:
    """Offer every place the feed supports; one place is computed, two or more are a choice."""
    outcome = Outcome()
    stops = _stops(context)
    lost = {item.stop_id for item in stops.values() if item.point is None}
    by_name: dict[str, list[Stop]] = {}
    for item in stops.values():
        if item.point is not None and item.name:
            by_name.setdefault(item.name, []).append(item)
    children: dict[str, list[Stop]] = {}
    for item in stops.values():
        children.setdefault(item.parent, []).append(item)
    atlas = Atlas(stops, by_name, _neighbors(context, lost) if lost else {}, children)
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
    """Read stop_times once and note the stops around each lost stop, with the scheduled share."""
    found: dict[str, Neighbors] = {}
    trip = ""
    run: list[tuple[str, int | None]] = []

    def flush() -> None:
        for at, (stop_id, _) in enumerate(run):
            if stop_id in lost:
                around = found.setdefault(stop_id, Neighbors())
                around.note(run[at - 1] if at else None, run[at], run[at + 1 : at + 2])

    names = ("trip_id", "stop_id", "arrival_time")
    for _, (trip_id, stop_id, time) in context.table("stop_times.txt", *names):
        if trip_id != trip:
            flush()
            trip, run = trip_id, []
        run.append((stop_id, clock(time)))
    flush()
    return found


def _between(atlas: Atlas, stop: Stop) -> Point | None:
    """Return the place between the stops before and after it, by scheduled time.

    A stop at the end of its trips has one neighbor, which gives no place.
    """
    around = atlas.around.get(stop.stop_id, Neighbors())
    for (left, right), _ in around.pairs.most_common(5):
        a, b = atlas.stops.get(left), atlas.stops.get(right)
        if a and b and a.point and b.point and meters(a.point, b.point) < FAR_M:
            part = around.share.get((left, right), 0.5)
            lat = a.point[0] + part * (b.point[0] - a.point[0])
            return lat, a.point[1] + part * (b.point[1] - a.point[1])
    return None


def _places(atlas: Atlas, stop: Stop) -> list[tuple[Point, str]]:
    """Return the places the feed supports, with the reason for each."""
    found: list[tuple[Point, str]] = []

    def add(point: Point | None, why: str) -> None:
        if point and all(meters(point, other) > SAME_M for other, _ in found):
            found.append((point, why))

    parent = atlas.stops.get(stop.parent)
    if parent is not None:
        add(parent.point, f"the place of its parent station {stop.parent}")
    children = [c.point for c in atlas.children.get(stop.stop_id, []) if c.point]
    if children:
        middle = tuple(sum(p[i] for p in children) / len(children) for i in (0, 1))
        add((middle[0], middle[1]), f"the middle of its {len(children)} platforms")
    between = _between(atlas, stop)
    for twin in atlas.by_name.get(stop.name, []):
        where = twin.point
        if where and (between is None or meters(where, between) < FAR_M):
            add(where, f"the place of stop {twin.stop_id}, which has the same name")
    if not any("platform" in why or "parent" in why for _, why in found):
        add(between, "between the stops before and after it, by scheduled time")
    return found[:MAX_PLACES]


def _settle(outcome: Outcome, stop: Stop, places: list[tuple[Point, str]]) -> None:
    """Compute, choose or list."""
    cells = [
        Cell("stops.txt", stop.row, {"stop_id": stop.stop_id}, name)
        for name in ("stop_lat", "stop_lon")
    ]
    if len(places) == 1:
        for cell, value, old in zip(cells, places[0][0], stop.old, strict=True):
            outcome.set_cell(cell, (old, f"{value:.6f}"), CODE, places[0][1])
        return
    if len(places) >= 2:
        outcome.cases.append(_case(stop, cells, places))
        return
    reason = f"Stop {stop.stop_id} ({stop.name}) is at 0, 0 and the feed gives no place."
    outcome.ask_agency(cells[0], stop.stop_id, CODE, reason)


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
