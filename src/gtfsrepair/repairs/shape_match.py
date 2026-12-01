"""Finds the shape of a trip from data in the feed: trips with the same stops, then the geometry."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import MAX_CANDIDATES, Cell, ChoiceCase, Outcome, RepairContext
from gtfsrepair.repairs.geometry import Point, meters, project, segment_nearest
from gtfsrepair.repairs.shape_dist import Shapes, point_of

NEAR_M = 120.0
SHAPES = "shapes.txt"
SHAPE_COLUMNS = ("shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence")
Pattern = tuple[str, str, tuple[str, ...]]


def stop_lists(context: RepairContext) -> dict[str, tuple[str, ...]]:
    """Return the ordered stops of every trip."""
    held: dict[str, list[tuple[int, str]]] = {}
    names = ("trip_id", "stop_sequence", "stop_id")
    for _, (trip, sequence, stop) in context.table("stop_times.txt", *names):
        order = int(sequence) if sequence.isdigit() else 0
        held.setdefault(trip, []).append((order, stop))
    return {trip: tuple(stop for _, stop in sorted(rows)) for trip, rows in held.items()}


@dataclass
class ShapeFinder:
    """What is known about the trips and shapes of one feed."""

    context: RepairContext
    trips: dict[int, list[str]] = field(default_factory=dict)
    stops: dict[str, tuple[str, ...]] = field(default_factory=dict)
    used: dict[Pattern, Counter[str]] = field(default_factory=dict)
    shapes: Shapes = field(default_factory=Shapes)
    points: dict[str, Point | None] = field(default_factory=dict)
    cache: dict[tuple[str, ...], list[tuple[float, str]]] = field(default_factory=dict)
    drawn: set[str] = field(default_factory=set)

    @classmethod
    def build(cls, context: RepairContext) -> ShapeFinder:
        """Read the feed once."""
        found = cls(context)
        found.shapes = Shapes.load(context)
        found.stops = stop_lists(context)
        names = ("trip_id", "route_id", "direction_id", "shape_id")
        found.trips = dict(context.table("trips.txt", *names))
        for values in found.trips.values():
            if values[3] in found.shapes.points:
                pattern = found.pattern(values)
                found.used.setdefault(pattern, Counter())[values[3]] += 1
        places = context.table("stops.txt", "stop_id", "stop_lat", "stop_lon")
        for _, (stop, lat, lon) in places:
            found.points[stop] = point_of(lat, lon)
        return found

    def pattern(self, values: list[str]) -> Pattern:
        """Return route, direction and stops of a trip."""
        return values[1], values[2], self.stops.get(values[0], ())

    def options(self, row: int) -> list[tuple[str, str]]:
        """Return (shape id, evidence): from twin trips, else from geometry."""
        values = self.trips[row]
        twins = self.used.get(self.pattern(values), Counter())
        if twins:
            return [
                (shape, f"used by {count} trips with the same route, direction and stops")
                for shape, count in twins.most_common(MAX_CANDIDATES)
            ]
        stops = self.stops.get(values[0], ())
        return [
            (shape, f"its line passes every stop of the trip in order, {gap:.0f} m at most")
            for gap, shape in self.by_geometry(stops)[:MAX_CANDIDATES]
        ]

    def line_through(self, row: int) -> list[Point]:
        """Return the places of a trip's stops in order, or nothing when one is unknown."""
        places = [self.points.get(stop) for stop in self.stops.get(self.trips[row][0], ())]
        known = [place for place in places if place is not None]
        return known if len(known) == len(places) and len(known) >= 2 else []

    def by_geometry(self, stops: tuple[str, ...]) -> list[tuple[float, str]]:
        """Return shapes that run from the first stop to the last past every stop, in order."""
        if stops in self.cache:
            return self.cache[stops]
        places = [p for stop in stops if (p := self.points.get(stop)) is not None]
        found: list[tuple[float, str]] = []
        if len(places) >= 2:
            for shape_id, line in self.shapes.points.items():
                points = [item.point for item in line]
                ends = meters(points[0], places[0]), meters(points[-1], places[-1])
                if len(points) < 2 or max(ends) > NEAR_M:
                    continue
                gap = max(
                    segment_nearest(place, points[at], points[at + 1])[1]
                    for place, (at, _) in zip(places, project(places, points), strict=True)
                )
                if gap <= NEAR_M:
                    found.append((gap, shape_id))
        self.cache[stops] = sorted(found)
        return self.cache[stops]


def draw_shape(outcome: Outcome, finder: ShapeFinder, cell: Cell, code: str) -> bool:
    """Give a trip that needs a shape the straight lines between its stops.

    This is what apps draw for a trip with no shape. Trips with the same stops share one line.
    """
    line = finder.line_through(cell.row)
    header = finder.context.feed.header(SHAPES)
    if not line or not set(SHAPE_COLUMNS) <= set(header):
        return False
    pattern = "|".join(finder.stops[finder.trips[cell.row][0]])
    shape_id = f"stops-{hashlib.sha256(pattern.encode('utf-8', 'surrogatepass')).hexdigest()[:10]}"
    why = "the straight lines between the stops of the trip"
    if shape_id not in finder.drawn:
        finder.drawn.add(shape_id)
        for number, (lat, lon) in enumerate(line, 1):
            values = (shape_id, f"{lat:.6f}", f"{lon:.6f}", str(number))
            cells = dict(zip(SHAPE_COLUMNS, values, strict=True))
            outcome.add_row(SHAPES, ",".join(cells.get(name, "") for name in header), code, why)
    outcome.set_cell(cell, ("", shape_id), code, why)
    return True


def settle_shape(outcome: Outcome, finder: ShapeFinder, cell: Cell, value: str, code: str) -> bool:
    """Compute, or offer, the shape of one trip. Return False when the feed has none for it."""
    options = finder.options(cell.row)
    if not options:
        return False
    if len(options) == 1:
        outcome.set_cell(cell, (value, options[0][0]), code, options[0][1])
        return True
    outcome.cases.append(
        ChoiceCase(
            case_id=f"{code}:trips.txt:shape_id:{cell.key['trip_id']}",
            notice_code=code,
            column="shape_id",
            old_value=value,
            question="More than one shape fits this trip. Which one does it follow?",
            candidates=[
                Candidate(value=shape, label=shape, evidence=why) for shape, why in options
            ],
            cells=[cell],
            context={"trip_id": cell.key["trip_id"], "missing_shape_id": value},
        )
    )
    return True
