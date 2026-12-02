"""The no-loss checks: what must be equal before and after a repair."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gtfsrepair.validator.stream import select

KEYS: dict[str, tuple[str, ...]] = {
    "trips": ("trips.txt", "trip_id"),
    "stops": ("stops.txt", "stop_id"),
    "routes": ("routes.txt", "route_id"),
}
PathOf = Callable[[str], Path | None]


@dataclass(frozen=True)
class FeedFacts:
    """Counts and service seconds of one feed version."""

    trips: int
    stops: int
    routes: int
    stop_times: int
    service_seconds: dict[str, int]

    def counts(self) -> dict[str, int]:
        """Return the four counts."""
        return {
            "trips": self.trips,
            "stops": self.stops,
            "routes": self.routes,
            "stop_times": self.stop_times,
        }


def clock(text: str) -> int | None:
    """Read HH:MM:SS as seconds."""
    parts = text.split(":")
    if len(parts) != 3:
        return None
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except ValueError:
        return None


STARTS = (b"\n", b"\r", b" ", b"\t")
"""Bytes a blank line can start with."""


def _blank_line(data: bytes) -> bool:
    """Say whether a line has nothing in it: it starts with a blank byte after a line end."""
    return data[:1] in STARTS or any(b"\n" + start in data for start in STARTS)


def _records(data: bytes) -> int:
    """Count records as lines_of joins them: a line with an open quote joins the next one."""
    header, found = False, 0
    held: bytes | None = None
    for line in data.split(b"\n"):
        text = line if held is None else held + b"\n" + line
        if text.count(b'"') % 2:
            held = text
            continue
        held = None
        if text.strip():
            found += header
            header = True
    if held is not None and held.strip():
        found += header
    return found


def count_records(path: Path) -> int:
    """Count the records after the header as select reads them, without reading their cells.

    A file with no quote and no blank line is counted by its line ends alone. A lone carriage
    return also ends a line when read as text, so such a file is read the slow way.
    """
    data = path.read_bytes()
    if not data:
        return 0
    if data.count(b"\r") != data.count(b"\r\n"):
        return sum(1 for _ in select(path, ()))
    if b'"' not in data and not _blank_line(data):
        return max(data.count(b"\n") + (not data.endswith(b"\n")) - 1, 0)
    return _records(data)


def feed_counts(path_of: PathOf) -> FeedFacts:
    """The counts only, for a feed version that no change touches; no service seconds."""
    sizes = _sizes(path_of)
    times = path_of("stop_times.txt")
    rows = count_records(times) if times else 0
    return FeedFacts(sizes["trips"], sizes["stops"], sizes["routes"], rows, {})


def _sizes(path_of: PathOf) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for name, (file, key) in KEYS.items():
        path = path_of(file)
        sizes[name] = len({v for _, (v,) in select(path, (key,)) if v}) if path else 0
    return sizes


def feed_facts(path_of: PathOf) -> FeedFacts:
    """Read the facts of a feed. Duplicate rows of one id count once."""
    sizes = _sizes(path_of)
    services: dict[str, str] = {}
    trips = path_of("trips.txt")
    if trips:
        services = {t: s for _, (t, s) in select(trips, ("trip_id", "service_id"))}
    rows, spans = _spans(path_of("stop_times.txt"))
    seconds: dict[str, int] = {}
    for trip, (first, last) in spans.items():
        service = services.get(trip, "")
        seconds[service] = seconds.get(service, 0) + last - first
    return FeedFacts(sizes["trips"], sizes["stops"], sizes["routes"], rows, seconds)


def _spans(path: Path | None) -> tuple[int, dict[str, tuple[int, int]]]:
    """Return the number of stop times and the first and last time of each trip."""
    spans: dict[str, tuple[int, int]] = {}
    if path is None:
        return 0, spans
    rows = 0
    cache: dict[str, int | None] = {}
    for _, (trip, arrival, departure) in select(
        path, ("trip_id", "arrival_time", "departure_time")
    ):
        rows += 1
        for text in (arrival, departure):
            if text not in cache:
                cache[text] = clock(text)
            at = cache[text]
            if at is None:
                continue
            known = spans.get(trip)
            if known is None:
                spans[trip] = (at, at)
            elif at < known[0]:
                spans[trip] = (at, known[1])
            elif at > known[1]:
                spans[trip] = (known[0], at)
    return rows, spans


def no_loss(before: FeedFacts, after: FeedFacts, dropped_stop_times: int) -> dict[str, Any]:
    """I1: trips, stops and routes are equal by key; only listed copies of stop times are gone."""
    pairs = {name: [value, after.counts()[name]] for name, value in before.counts().items()}
    expected = before.stop_times - dropped_stop_times
    passed = all(a == b for name, (a, b) in pairs.items() if name != "stop_times")
    passed = passed and after.stop_times == expected
    result: dict[str, Any] = {"pass": passed, **pairs}
    if dropped_stop_times:
        result["exact_copies_of_stop_times_dropped"] = dropped_stop_times
    return result


def same_service(before: FeedFacts, after: FeedFacts, moved: bool) -> dict[str, Any]:
    """I2: the service seconds of every service are equal.

    Every service day sums its services, so equal services and an unedited calendar give equal
    service days. When trips changed service by a listed change, the total is compared.
    """
    total = [sum(before.service_seconds.values()), sum(after.service_seconds.values())]
    equal = total[0] == total[1] if moved else before.service_seconds == after.service_seconds
    return {"pass": equal, "service_seconds": total, "services": len(after.service_seconds)}
