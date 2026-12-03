"""Computes shape_dist_traveled from geometry where it goes back, stands still or passes the end."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

from gtfsrepair.repairs.base import Cell, Outcome, RepairContext
from gtfsrepair.repairs.geometry import (
    Point,
    along,
    best_subset,
    cumulative,
    fill_between,
    format_increasing,
    meters,
    project,
)

FIELD = "shape_dist_traveled"
SAME_PLACE_M = 1.11
END_GAP_M = 11.1
SAME_UNIT = 1.25
EQUAL = "equal_shape_distance_diff_coordinates"
DECREASE = "decreasing_shape_distance"
STOP_TIMES = "decreasing_or_equal_stop_time_distance"
ONE_PASS_BYTES = 200_000_000
"""Below this size the stop times of every trip are held at once and read in one pass."""
EXCEEDS = "trip_distance_exceeds_shape_distance"


def number(text: str) -> float | None:
    """Read a finite number, or None."""
    try:
        value = float(text)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def point_of(lat: str, lon: str) -> Point | None:
    """Read a coordinate pair; the place (0, 0) counts as unknown."""
    a, b = number(lat), number(lon)
    if a is None or b is None or (abs(a) <= 1 and abs(b) <= 1):
        return None
    return a, b


@dataclass
class ShapePoint:
    row: int
    sequence: int
    point: Point
    text: str

    @property
    def dist(self) -> float | None:
        """Return the distance as a number."""
        return number(self.text)


@dataclass
class TripStop:
    """One stop of a trip; its text is never changed, so its number is read once."""

    row: int
    sequence: int
    stop_id: str
    text: str

    @cached_property
    def dist(self) -> float | None:
        """Return the distance as a number, read once."""
        return number(self.text)


@dataclass
class Shapes:
    """Shape points by shape id, loaded only for the shapes asked for."""

    points: dict[str, list[ShapePoint]] = field(default_factory=dict)

    @classmethod
    def load(cls, context: RepairContext, wanted: set[str] | None = None) -> Shapes:
        """Read the wanted shapes, sorted by sequence."""
        found: dict[str, list[ShapePoint]] = {}
        names = ("shape_id", "shape_pt_lat", "shape_pt_lon", "shape_pt_sequence", FIELD)
        for row, (shape_id, lat, lon, sequence, dist) in context.table("shapes.txt", *names):
            if wanted is not None and shape_id not in wanted:
                continue
            order, where = number(sequence), point_of(lat, lon)
            if order is None or where is None:
                continue
            found.setdefault(shape_id, []).append(ShapePoint(row, int(order), where, dist))
        for points in found.values():
            points.sort(key=lambda item: item.sequence)
        return cls(found)

    def top(self, shape_id: str) -> tuple[float, Point] | None:
        """Return the largest distance of a shape and its place."""
        points = self.points.get(shape_id, [])
        known = [(item.dist, item.point) for item in points if item.dist is not None]
        return max(known, key=lambda pair: pair[0]) if known else None


def shape_problem(before: ShapePoint, after: ShapePoint) -> str:
    """Return the notice code two neighbors break, or an empty string."""
    if before.dist is None or after.dist is None:
        return ""
    if before.dist > after.dist:
        return DECREASE
    if before.dist == after.dist and meters(before.point, after.point) >= SAME_PLACE_M:
        return EQUAL
    return ""


def repair_shapes(context: RepairContext) -> Outcome:
    """Give every point of a broken shape a distance that increases along the line."""
    outcome = Outcome()
    broken: dict[str, str] = {}
    ordered = Shapes.load(context)
    for shape_id, points in ordered.points.items():
        for before, after in itertools.pairwise(points):
            code = shape_problem(before, after)
            if code:
                broken.setdefault(shape_id, code)
    for shape_id, code in broken.items():
        _repair_shape(outcome, shape_id, ordered.points[shape_id], code)
    return outcome


def _repair_shape(outcome: Outcome, shape_id: str, points: list[ShapePoint], code: str) -> None:
    """Repair one shape: keep the longest valid run, compute the rest from the line."""
    groups = _group_same_place(points)
    texts, how = _shape_texts(groups)
    if texts is None:
        cell = Cell("shapes.txt", points[0].row, {"shape_id": shape_id}, FIELD)
        outcome.ask_agency(cell, shape_id, code, "The shape line has no length to measure.")
        return
    _set_shape_cells(outcome, shape_id, groups, texts, (code, how))


def _shape_texts(groups: list[list[ShapePoint]]) -> tuple[list[str] | None, str]:
    """New distances of a shape: interpolated if most points are kept, else meters along it."""
    places = cumulative([group[0].point for group in groups])
    values = [group[0].dist for group in groups]
    filled = [value if value is not None else math.nan for value in values]
    usable = [i for i, value in enumerate(filled) if not math.isnan(value)]
    run = best_subset([filled[i] for i in usable], [places[i] for i in usable])
    keep = {usable[i] for i in run}
    texts = None
    if len(keep) * 2 > len(groups):
        numbers = fill_between(values, places, keep, 0.0)
        texts = format_increasing(numbers, [g[0].text for g in groups], keep) if numbers else None
    how = f"interpolated along the shape line between {len(keep)} kept points"
    if texts is None:
        texts = format_increasing(places, [""] * len(places), set())
        how = "meters along the shape line from its first point"
    return texts, how


def _set_shape_cells(
    outcome: Outcome,
    shape_id: str,
    groups: list[list[ShapePoint]],
    texts: list[str],
    why: tuple[str, str],
) -> None:
    """Record a change for every point whose distance differs from its new text."""
    code, how = why
    for group, text in zip(groups, texts, strict=True):
        for item in group:
            if item.text == text or (item.dist is not None and item.dist == number(text)):
                continue
            key = {"shape_id": shape_id, "shape_pt_sequence": str(item.sequence)}
            cell = Cell("shapes.txt", item.row, key, FIELD)
            outcome.set_cell(cell, (item.text, text), code, how)


def _group_same_place(points: list[ShapePoint]) -> list[list[ShapePoint]]:
    """Join neighbors that share one place, so they share one distance."""
    groups: list[list[ShapePoint]] = []
    for item in points:
        if groups and meters(groups[-1][-1].point, item.point) < SAME_PLACE_M:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


def trips_by_row(context: RepairContext) -> Iterator[tuple[str, list[TripStop]]]:
    """Yield every trip with its stop times in order, whatever the order of the file.

    A trip whose rows are apart in the file is yielded once all its rows are known.
    """
    names = ("trip_id", "stop_sequence", "stop_id", FIELD)
    if context.feed.path("stop_times.txt").stat().st_size < ONE_PASS_BYTES:
        yield from _trips_at_once(context, names)
        return
    counts: dict[str, int] = {}
    for _, (trip_id, *_rest) in context.table("stop_times.txt", *names):
        counts[trip_id] = counts.get(trip_id, 0) + 1
    held: dict[str, list[TripStop]] = {}
    for row, (trip_id, sequence, stop_id, dist) in context.table("stop_times.txt", *names):
        order = number(sequence)
        held.setdefault(trip_id, []).append(
            TripStop(row, int(order) if order is not None else 0, stop_id, dist)
        )
        if len(held[trip_id]) == counts[trip_id]:
            stops = held.pop(trip_id)
            stops.sort(key=lambda item: item.sequence)
            yield trip_id, stops


def _trips_at_once(
    context: RepairContext, names: tuple[str, ...]
) -> Iterator[tuple[str, list[TripStop]]]:
    """One pass: hold every trip, then yield them in the order their last rows come."""
    held: dict[str, list[TripStop]] = {}
    last: dict[str, int] = {}
    for at, (row, (trip_id, sequence, stop_id, dist)) in enumerate(
        context.table("stop_times.txt", *names)
    ):
        order = number(sequence)
        held.setdefault(trip_id, []).append(
            TripStop(row, int(order) if order is not None else 0, stop_id, dist)
        )
        last[trip_id] = at
    for trip_id in sorted(held, key=last.__getitem__):
        stops = held[trip_id]
        stops.sort(key=lambda item: item.sequence)
        yield trip_id, stops


def goes_back(stops: list[TripStop]) -> bool:
    """Return True when a distance does not increase, the way the validator compares rows."""
    before: float | None = None
    for item in stops:
        if not item.stop_id:
            continue
        dist = item.dist
        if before is not None and dist is not None and before >= dist:
            return True
        before = dist
    return False


@dataclass
class TripRepair:
    """Places, shapes and a cache shared by the trips of one round."""

    context: RepairContext
    stop_points: dict[str, Point | None] = field(default_factory=dict)
    trip_shape: dict[str, str] = field(default_factory=dict)
    shapes: Shapes = field(default_factory=Shapes)
    cache: dict[tuple[str, tuple[str, ...]], list[float]] = field(default_factory=dict)

    def places(self, shape_id: str, stops: list[TripStop], marks: str) -> list[float] | None:
        """Return how far along the line each stop is; `marks` picks shape units or meters."""
        pattern = tuple(item.stop_id for item in stops)
        key = (f"{marks}|{shape_id}", pattern)
        if key in self.cache:
            return self.cache[key]
        points = [self.stop_points.get(stop_id) for stop_id in pattern]
        known = [(i, point) for i, point in enumerate(points) if point is not None]
        if len(known) < 2:
            return None
        line = self.shapes.points.get(shape_id, [])
        if len(line) >= 2:
            at = self._on_shape([point for _, point in known], line, marks)
        else:
            at = cumulative([point for _, point in known])
        spread = _spread(len(points), [i for i, _ in known], at)
        self.cache[key] = spread
        return spread

    def _on_shape(self, stops: list[Point], line: list[ShapePoint], marks: str) -> list[float]:
        """Project the stops on the line, in shape units when the shape has them."""
        coordinates = [item.point for item in line]
        usable = [item.dist for item in line if item.dist is not None]
        in_units = marks == "units" and _measured(line)
        scale = usable if in_units else cumulative(coordinates)
        return along(project(stops, coordinates), scale)


def _spread(size: int, known: list[int], at: list[float]) -> list[float]:
    """Fill the stops with no known place evenly between their neighbors."""
    out = [math.nan] * size
    for index, value in zip(known, at, strict=True):
        out[index] = value
    for left, right in itertools.pairwise(known):
        for index in range(left + 1, right):
            out[index] = out[left] + (out[right] - out[left]) * (index - left) / (right - left)
    for index in range(known[0] - 1, -1, -1):
        out[index] = out[index + 1]
    for index in range(known[-1] + 1, size):
        out[index] = out[index - 1]
    return out


def repair_stop_times(context: RepairContext) -> Outcome:
    """Compute the distances of every trip that goes back or runs past its shape."""
    tools = TripRepair(context)
    for _, (stop_id, lat, lon) in context.table("stops.txt", "stop_id", "stop_lat", "stop_lon"):
        tools.stop_points[stop_id] = point_of(lat, lon)
    for _, (trip_id, shape_id) in context.table("trips.txt", "trip_id", "shape_id"):
        tools.trip_shape[trip_id] = shape_id
    tops = _shape_tops(context) if EXCEEDS in context.report.errors else {}
    fast = None if tops else going_back_fast(context.feed.path("stop_times.txt"))
    todo: list[tuple[str, str, list[TripStop]]] = []
    if fast is not None:
        todo = [(trip_id, STOP_TIMES, stops) for trip_id, stops in fast]
    for trip_id, stops in trips_by_row(context) if fast is None else ():
        code = _trip_problem(tools, tops, trip_id, stops)
        if code:
            todo.append((trip_id, code, stops))
    wanted = {tools.trip_shape.get(trip_id, "") for trip_id, _, _ in todo} - {""}
    tools.shapes = Shapes.load(context, wanted)
    outcome = Outcome()
    for trip_id, code, stops in todo:
        _repair_trip(outcome, tools, trip_id, code, stops)
    return outcome


def _shape_tops(context: RepairContext) -> dict[str, tuple[float, Point]]:
    """Return the largest distance of each shape and its place, the way the validator finds it."""
    tops: dict[str, tuple[float, Point]] = {}
    names = ("shape_id", "shape_pt_lat", "shape_pt_lon", FIELD)
    for _, (shape_id, lat, lon, text) in context.table("shapes.txt", *names):
        value, where = number(text) or 0.0, point_of(lat, lon)
        if where is not None and (shape_id not in tops or value > tops[shape_id][0]):
            tops[shape_id] = (value, where)
    return tops


def _trip_problem(
    tools: TripRepair, tops: dict[str, tuple[float, Point]], trip_id: str, stops: list[TripStop]
) -> str:
    """Return the notice code of a trip, or an empty string."""
    if goes_back(stops):
        return STOP_TIMES
    top = tops.get(tools.trip_shape.get(trip_id, ""))
    last = stops[-1]
    where = tools.stop_points.get(last.stop_id)
    if top is None or where is None or last.dist is None or top[0] == 0:
        return ""
    passes = last.dist > top[0] and meters(top[1], where) > END_GAP_M
    return EXCEEDS if passes else ""


def _repair_trip(
    outcome: Outcome, tools: TripRepair, trip_id: str, code: str, stops: list[TripStop]
) -> None:
    """Keep the values that are in order and compute the others; recompute all if too few are."""
    stops = [item for item in stops if item.stop_id]
    shape_id = tools.trip_shape.get(trip_id, "")
    line = tools.shapes.points.get(shape_id, [])
    if code == EXCEEDS and len(line) >= 2 and not _measured(line):
        _remeasure(outcome, shape_id, line)
    texts, how = _trip_texts(tools, shape_id, stops, code == EXCEEDS)
    cell = Cell("stop_times.txt", stops[0].row, {"trip_id": trip_id}, FIELD)
    if texts is None:
        reason = "The stops of this trip have no known places, so no distance can be computed."
        outcome.ask_agency(cell, trip_id, code, reason)
        return
    _set_trip_cells(outcome, trip_id, stops, texts, (code, how))


def _trip_texts(
    tools: TripRepair, shape_id: str, stops: list[TripStop], over: bool
) -> tuple[list[str] | None, str]:
    """New distances of a trip: interpolated, else recomputed, else small steps."""
    top = tools.shapes.top(shape_id)
    limit = top[0] if top else 0.0
    texts, how = _interpolate(tools, shape_id, stops, limit if over else 0.0)
    if texts is None:
        texts, how = _recompute(tools, shape_id, stops, limit)
    if texts is None:
        texts, how = _small_steps(stops)
    return texts, how


def _set_trip_cells(
    outcome: Outcome, trip_id: str, stops: list[TripStop], texts: list[str], why: tuple[str, str]
) -> None:
    """Record a change for every stop whose distance differs from its new text."""
    code, how = why
    for item, text in zip(stops, texts, strict=True):
        if item.text == text or not (item.text or code == EXCEEDS):
            continue
        if item.dist is not None and item.dist == number(text):
            continue
        key = {"trip_id": trip_id, "stop_sequence": str(item.sequence)}
        place = Cell("stop_times.txt", item.row, key, FIELD)
        outcome.set_cell(place, (item.text, text), code, how)


def _measured(line: list[ShapePoint]) -> bool:
    """Return True when every point has a distance and they do not go back."""
    dists = [item.dist for item in line if item.dist is not None]
    return len(dists) == len(line) and dists == sorted(dists) and dists[-1] > 0


def _remeasure(outcome: Outcome, shape_id: str, line: list[ShapePoint]) -> None:
    """Give every point of a half-measured shape its meters along the line."""
    places = cumulative([item.point for item in line])
    how = "meters along the shape line; the shape had no full set of distances"
    for item, place in zip(line, places, strict=True):
        text = f"{place:.2f}"
        if item.dist is None or item.dist != number(text):
            key = {"shape_id": shape_id, "shape_pt_sequence": str(item.sequence)}
            cell = Cell("shapes.txt", item.row, key, FIELD)
            outcome.set_cell(cell, (item.text, text), EXCEEDS, how)
            item.text = text


def _interpolate(
    tools: TripRepair, shape_id: str, stops: list[TripStop], limit: float
) -> tuple[list[str] | None, str]:
    """Keep the longest increasing run of values and interpolate the rest along the shape.

    With a limit, values past it are not kept, and a trip far past it is computed in full.
    """
    valued = [item for item in stops if item.dist is not None]
    numbers = [item.dist for item in valued]
    real = [value for value in numbers if value is not None]
    if _too_far(real, limit):
        return None, ""
    inside = _inside(real, limit)
    places = tools.places(shape_id, valued, "meters")
    if places is None:
        return None, ""
    run = best_subset([real[i] for i in inside], [places[i] for i in inside])
    keep = {inside[i] for i in run}
    if len(keep) * 2 < len(valued):
        return None, ""
    texts = _fill_kept(valued, (numbers, places), keep, limit)
    if texts is None:
        return None, ""
    by_row = {item.row: text for item, text in zip(valued, texts, strict=True)}
    how = f"interpolated along the trip between {len(keep)} kept values"
    return [by_row.get(item.row, item.text) for item in stops], how


def _fill_kept(
    valued: list[TripStop],
    known: tuple[list[float | None], list[float]],
    keep: set[int],
    limit: float,
) -> list[str] | None:
    """Interpolate the values not kept and write them all as increasing texts."""
    numbers, places = known
    filled = fill_between(numbers, places, keep, limit)
    old = [v.text for v in valued]
    return format_increasing(filled, old, keep, limit) if filled else None


def _too_far(real: list[float], limit: float) -> bool:
    """True when there is no value, or a value runs far past the limit."""
    return not real or (limit > 0 and max(real) > limit * SAME_UNIT)


def _inside(real: list[float], limit: float) -> list[int]:
    """Indexes of the values below the limit, or all of them with no limit."""
    return [i for i, value in enumerate(real) if limit <= 0 or value < limit]


def _recompute(
    tools: TripRepair, shape_id: str, stops: list[TripStop], limit: float
) -> tuple[list[str] | None, str]:
    """Compute every value: the place of each stop along the shape, in the units of the shape."""
    places = tools.places(shape_id, stops, "units")
    if places is None or places[-1] <= places[0]:
        return None, ""
    first, span = places[0], places[-1] - places[0]
    size = max(len(places) - 1, 1)
    even = [first + span * index / size for index in range(len(places))]
    spaced = [0.9999 * a + 0.0001 * b for a, b in zip(places, even, strict=True)]
    texts = format_increasing(spaced, [item.text for item in stops], set(), limit)
    return texts, "distance along the shape to the closest place of each stop"


def _small_steps(stops: list[TripStop]) -> tuple[list[str] | None, str]:
    """Stops that share one place: the smallest step of the file keeps the values in order."""
    start = min((item.dist for item in stops if item.dist is not None), default=0.0)
    values = [start + 0.001 * index for index in range(len(stops))]
    texts = format_increasing(values, [item.text for item in stops], set())
    return texts, "the stops share one place, so each value is one small step after the last"


FAST_COLUMNS = ("trip_id", "stop_sequence", "stop_id", FIELD)


def going_back_fast(path: Path) -> list[tuple[str, list[TripStop]]] | None:
    """The trips whose distances go back, in the order trips_by_row yields them, found by the C
    reader of pyarrow; None when pyarrow is not there or the file is not one it reads as select
    does: under ONE_PASS_BYTES, one record per line, no lone carriage return, no line with an odd
    number of quotes. The trips it finds are read again here the way select reads them.
    """
    data = _plain_bytes(path)
    found = None if data is None else _arrow_going_back(data)
    if found is None:
        return None
    table, back = found
    return _trips_of(table, back)


def _plain_bytes(path: Path) -> bytes | None:
    """Return the bytes of a stop_times.txt the fast path may read, else None."""
    if path.stat().st_size >= ONE_PASS_BYTES:
        return None
    data = path.read_bytes()
    if data.count(b"\r") != data.count(b"\r\n"):
        return None
    if b'"' in data and any(line.count(b'"') % 2 for line in data.split(b"\n")):
        return None
    return data


def _arrow_going_back(data: bytes) -> tuple[Any, set[str]] | None:
    """Read the four columns with pyarrow and find, by vector steps, the trips that go back."""
    try:
        import pyarrow as pa  # noqa: PLC0415 - absent in the browser tab, where select reads
        import pyarrow.compute as pc  # noqa: PLC0415
        import pyarrow.csv as pacsv  # noqa: PLC0415
    except ImportError:
        return None
    names = list(FAST_COLUMNS)
    convert = pacsv.ConvertOptions(
        include_columns=names,
        column_types=dict.fromkeys(names, pa.string()),
        strings_can_be_null=False,
        quoted_strings_can_be_null=False,
    )
    parse = pacsv.ParseOptions(newlines_in_values=False, ignore_empty_lines=False)
    try:
        table = pacsv.read_csv(pa.BufferReader(data), parse_options=parse, convert_options=convert)
    except (pa.ArrowException, ValueError):
        return None
    lines = data.count(b"\n") + (not data.endswith(b"\n"))
    if table.num_rows != lines - 1:
        return None

    def numbers(column: Any) -> Any:
        text = pc.utf8_trim_whitespace(column)
        values = pc.cast(pc.if_else(pc.equal(text, ""), None, text), pa.float64())
        return pc.if_else(pc.is_finite(values), values, None)

    try:
        dist, sequence = numbers(table[FIELD]), numbers(table["stop_sequence"])
    except (pa.ArrowException, ValueError):
        return None
    rows = pa.table(
        {
            "trip": pc.utf8_trim_whitespace(table["trip_id"]),
            "order": pc.cast(pc.trunc(pc.fill_null(sequence, 0.0)), pa.int64()),
            "dist": dist,
            "at": pa.array(range(table.num_rows), pa.int64()),
        }
    ).filter(pc.not_equal(pc.utf8_trim_whitespace(table["stop_id"]), ""))
    rows = rows.sort_by([("trip", "ascending"), ("order", "ascending"), ("at", "ascending")])
    trip, values = rows["trip"].combine_chunks(), rows["dist"].combine_chunks()
    back = pc.and_kleene(pc.equal(trip[1:], trip[:-1]), pc.greater_equal(values[:-1], values[1:]))
    return table, set(pc.filter(trip[1:], pc.fill_null(back, False)).to_pylist())


def _trips_of(table: Any, back: set[str]) -> list[tuple[str, list[TripStop]]]:
    """Read the rows of the found trips as select does; keep the ones goes_back confirms."""
    if not back:
        return []
    import pyarrow as pa  # noqa: PLC0415
    import pyarrow.compute as pc  # noqa: PLC0415

    held: dict[str, list[TripStop]] = {}
    last: dict[str, int] = {}
    chosen = pc.is_in(pc.utf8_trim_whitespace(table["trip_id"]), value_set=pa.array(sorted(back)))
    at = pa.array(range(table.num_rows), pa.int64())
    picked = table.append_column("at", at).filter(chosen).to_pylist()
    for item in picked:
        trip_id = item["trip_id"].strip()
        order = number(item["stop_sequence"].strip())
        stop = TripStop(
            item["at"] + 2,
            int(order) if order is not None else 0,
            item["stop_id"].strip(),
            item[FIELD].strip(),
        )
        held.setdefault(trip_id, []).append(stop)
        last[trip_id] = item["at"]
    found = []
    for trip_id in sorted(held, key=last.__getitem__):
        stops = held[trip_id]
        stops.sort(key=lambda stop: stop.sequence)
        if goes_back(stops):
            found.append((trip_id, stops))
    return found
