"""Distances, projection on a shape, and the smallest set of values that breaks an order."""

from __future__ import annotations

import bisect
import itertools
import math
from collections.abc import Callable, Sequence
from decimal import ROUND_FLOOR, ROUND_HALF_EVEN, Decimal

EARTH_M = 6_371_008.8
Point = tuple[float, float]


def meters(a: Point, b: Point) -> float:
    """Great circle distance in meters."""
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    half_lat, half_lon = (lat2 - lat1) / 2, math.radians(b[1] - a[1]) / 2
    inner = math.sin(half_lat) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(half_lon) ** 2
    return 2 * EARTH_M * math.asin(min(1.0, math.sqrt(inner)))


def cumulative(points: Sequence[Point]) -> list[float]:
    """Distance in meters from the first point to each point."""
    total, out = 0.0, [0.0] if points else []
    for before, after in itertools.pairwise(points):
        total += meters(before, after)
        out.append(total)
    return out


def segment_nearest(point: Point, start: Point, end: Point) -> tuple[float, float]:
    """Return (fraction along the segment, distance in meters) of the nearest place to `point`."""
    scale = math.cos(math.radians(start[0]))
    ax, ay = (end[1] - start[1]) * scale, end[0] - start[0]
    px, py = (point[1] - start[1]) * scale, point[0] - start[0]
    length = ax * ax + ay * ay
    part = 0.0 if length == 0 else max(0.0, min(1.0, (px * ax + py * ay) / length))
    place = (start[0] + part * (end[0] - start[0]), start[1] + part * (end[1] - start[1]))
    return part, meters(point, place)


Segment = tuple[float, float, float, float, float, float, float]
"""Start latitude and longitude, x scale, latitude delta, longitude delta, scaled x, length."""


def _segments(shape: Sequence[Point]) -> list[Segment]:
    """The parts of segment_nearest that depend on the segment only, worked out once."""
    out: list[Segment] = []
    for start, end in itertools.pairwise(shape):
        scale = math.cos(math.radians(start[0]))
        ax, ay = (end[1] - start[1]) * scale, end[0] - start[0]
        out.append((start[0], start[1], scale, ay, end[1] - start[1], ax, ax * ax + ay * ay))
    return out


def _nearest_on(point: Point) -> Callable[[Segment], tuple[float, float]]:
    """segment_nearest for one point, with the same operations in the same order."""
    lat1 = math.radians(point[0])
    cos1 = math.cos(lat1)

    def near(segment: Segment) -> tuple[float, float]:
        lat0, lon0, scale, ay, dlon, ax, length = segment
        px, py = (point[1] - lon0) * scale, point[0] - lat0
        part = 0.0 if length == 0 else max(0.0, min(1.0, (px * ax + py * ay) / length))
        lat2 = math.radians(lat0 + part * ay)
        half_lat, half_lon = (lat2 - lat1) / 2, math.radians(lon0 + part * dlon - point[1]) / 2
        inner = math.sin(half_lat) ** 2 + cos1 * math.cos(lat2) * math.sin(half_lon) ** 2
        return part, 2 * EARTH_M * math.asin(min(1.0, math.sqrt(inner)))

    return near


def project(stops: Sequence[Point], shape: Sequence[Point]) -> list[tuple[int, float]]:
    """Place each stop on the shape in travel order; return (segment index, fraction).

    Chooses the placement with the smallest total distance whose segments never go back.
    """
    if len(shape) < 2:
        return [(0, 0.0)] * len(stops)
    count = len(shape) - 1
    segments = _segments(shape)
    best = [0.0] * count
    picks: list[list[int]] = []
    fractions: list[list[float]] = []
    for stop in stops:
        row_cost, row_pick, row_part = [], [], []
        low, low_at = math.inf, 0
        near = _nearest_on(stop)
        for index in range(count):
            if best[index] < low:
                low, low_at = best[index], index
            part, gap = near(segments[index])
            row_cost.append(low + gap * gap)
            row_pick.append(low_at)
            row_part.append(part)
        best = row_cost
        picks.append(row_pick)
        fractions.append(row_part)
    at = min(range(count), key=best.__getitem__)
    placed: list[tuple[int, float]] = []
    for index in range(len(stops) - 1, -1, -1):
        placed.append((at, fractions[index][at]))
        at = picks[index][at]
    placed.reverse()
    return placed


def along(placed: Sequence[tuple[int, float]], marks: Sequence[float]) -> list[float]:
    """Turn placements into distances using the distance mark of each shape point."""
    out: list[float] = []
    for segment, part in placed:
        value = marks[segment] + part * (marks[segment + 1] - marks[segment])
        out.append(max(value, out[-1]) if out else value)
    return out


def increasing_subset(values: Sequence[float]) -> set[int]:
    """Return the indexes of a longest strictly increasing run through `values`."""
    tails: list[float] = []
    ends: list[int] = []
    before = [-1] * len(values)
    for index, value in enumerate(values):
        place = bisect.bisect_left(tails, value)
        if place == len(tails):
            tails.append(value)
            ends.append(index)
        else:
            tails[place] = value
            ends[place] = index
        before[index] = ends[place - 1] if place else -1
    keep: set[int] = set()
    at = ends[-1] if ends else -1
    while at >= 0:
        keep.add(at)
        at = before[at]
    return keep


def best_subset(values: Sequence[float], places: Sequence[float]) -> set[int]:
    """Return a longest increasing run; of the two found, the one that fits the places better."""
    low = increasing_subset(values)
    size = len(values)
    flipped = increasing_subset([-value for value in reversed(values)])
    high = {size - 1 - index for index in flipped}
    if low == high:
        return low
    return min((low, high), key=lambda keep: _misfit(values, places, sorted(keep)))


def _misfit(values: Sequence[float], places: Sequence[float], keep: Sequence[int]) -> float:
    """Return how far kept values are from a straight relation to the places."""
    first, last = keep[0], keep[-1]
    span = places[last] - places[first]
    if span <= 0:
        return math.inf
    unit = (values[last] - values[first]) / span
    return sum(abs(values[i] - values[first] - unit * (places[i] - places[first])) for i in keep)


def fill_between(
    values: Sequence[float | None], places: Sequence[float], keep: set[int], top: float
) -> list[float] | None:
    """Replace every value not in `keep`, by interpolation along `places`.

    Before the first kept value the result runs from 0; after the last it follows the unit of
    the kept values and stays at or under `top`. Returns None when there is no room.
    """
    anchors = sorted(keep)
    if len(anchors) < 2:
        return None
    first, last = anchors[0], anchors[-1]
    known = [float(value) if value is not None else 0.0 for value in values]
    span = places[last] - places[first]
    unit = (known[last] - known[first]) / span if span > 0 else 0.0
    if unit <= 0:
        return None
    out = list(known)
    for left, right in itertools.pairwise(anchors):
        _even_fill(out, places, left, right)
    if first > 0:
        base = max(0.0, known[first] - unit * (places[first] - places[0]))
        if base >= known[first]:
            return None
        out[0] = base
        _even_fill(out, places, 0, first)
    if last < len(out) - 1:
        end = known[last] + unit * (places[-1] - places[last])
        out[-1] = _end_value(end, known[-1], top)
        if out[-1] <= known[last]:
            return None
        _even_fill(out, places, last, len(out) - 1)
    return out


def _end_value(end: float, old: float, top: float) -> float:
    """Return the last value: the top when the old value passed it, else the extrapolated end."""
    if top <= 0:
        return end
    return top if old >= top else min(end, top)


def _even_fill(out: list[float], places: Sequence[float], left: int, right: int) -> None:
    """Interpolate strictly between two fixed values; equal places share the gap evenly."""
    span = places[right] - places[left]
    size = right - left
    for index in range(left + 1, right):
        share = (places[index] - places[left]) / span if span > 0 else 0.0
        even = (index - left) / size
        part = 0.999 * min(max(share, 0.0), 1.0) + 0.001 * even
        out[index] = out[left] + (out[right] - out[left]) * part


def format_increasing(
    values: Sequence[float], old: Sequence[str], keep: set[int], top: float = 0.0
) -> list[str] | None:
    """Write values with the decimals the file uses, adding decimals until the order is strict.

    With a `top`, values are rounded down so that none passes it.
    """
    used = max((len(text.partition(".")[2]) for text in old), default=0)
    rounding = ROUND_FLOOR if top > 0 else ROUND_HALF_EVEN
    for places in range(min(max(used, 2), 9), 12):
        step = Decimal(1).scaleb(-places)
        texts = [
            old[i] if i in keep else f"{Decimal(value).quantize(step, rounding):f}"
            for i, value in enumerate(values)
        ]
        numbers = [float(text) for text in texts]
        if all(a < b for a, b in itertools.pairwise(numbers)):
            return texts
    return None
