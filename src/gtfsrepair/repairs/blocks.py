"""block_trips_with_overlapping_stop_times: a trip that overlaps its block moves to a new block.

The GTFS reference says a block is "many sequential trips made using the same vehicle", so two
trips that overlap on a shared service day cannot share one block. Trips are placed in the order the
validator reads them (first arrival, then last departure). Each trip joins the first lane of its
block where it overlaps no trip; lane 1 keeps the block id and lane n gets the id plus "-n". Every
trip is kept, and every pair of trips that did not overlap stays in one block where it can.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from gtfsrepair.repairs.base import Cell, Outcome, RepairContext

CODE = "block_trips_with_overlapping_stop_times"
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def seconds(text: str) -> int | None:
    """Read HH:MM:SS, past midnight allowed."""
    parts = text.split(":")
    if len(parts) != 3 or not all(part.strip().isdigit() for part in parts):
        return None
    return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])


def _day(text: str) -> date | None:
    try:
        return date(int(text[:4]), int(text[4:6]), int(text[6:8]))
    except ValueError:
        return None


def service_days(context: RepairContext) -> dict[str, set[date]]:
    """Return the dates each service runs."""
    found: dict[str, set[date]] = {}
    names = ("service_id", *DAYS, "start_date", "end_date")
    for _, (service, *rest) in context.table("calendar.txt", *names):
        day, end = _day(rest[7]), _day(rest[8])
        days = found.setdefault(service, set())
        while day and end and day <= end:
            if rest[day.weekday()] == "1":
                days.add(day)
            day += timedelta(days=1)
    for _, (service, text, kind) in context.table(
        "calendar_dates.txt", "service_id", "date", "exception_type"
    ):
        day = _day(text)
        if day is None:
            continue
        days = found.setdefault(service, set())
        if kind == "1":
            days.add(day)
        elif kind == "2":
            days.discard(day)
    return found


@dataclass(frozen=True)
class Span:
    """One trip of a block and its first and last (arrival, departure) times."""

    row: int
    trip_id: str
    service_id: str
    route_id: str
    first: tuple[int, int]
    last: tuple[int, int]
    stops: tuple[str, str] = ("", "")


def _spans(context: RepairContext) -> dict[str, list[Span]]:
    """Return the trips of each block in the validator's order."""
    names = ("trip_id", "service_id", "route_id", "block_id")
    trips: dict[str, tuple[int, str, str, str]] = {
        trip: (row, service, route, block)
        for row, (trip, service, route, block) in context.table("trips.txt", *names)
        if block
    }
    ends: dict[str, list[tuple[int, int, int, str]]] = {}
    fields = ("trip_id", "stop_sequence", "arrival_time", "departure_time", "stop_id")
    for _, (trip, sequence, arrival, departure, stop) in context.table("stop_times.txt", *fields):
        if trip not in trips:
            continue
        order = int(sequence) if sequence.isdigit() else 0
        a, d = seconds(arrival), seconds(departure)
        here = (order, -1 if a is None else a, -1 if d is None else d, stop)
        known = ends.setdefault(trip, [here, here])
        known[0], known[1] = min(known[0], here), max(known[1], here)
    blocks: dict[str, list[Span]] = {}
    for trip, (first, last) in ends.items():
        row, service, route, block = trips[trip]
        if -1 in first or -1 in last:
            continue
        stops = (first[3], last[3])
        span = Span(row, trip, service, route, first[1:3], last[1:3], stops)
        blocks.setdefault(block, []).append(span)
    for spans in blocks.values():
        spans.sort(key=lambda item: (item.first[0], item.last[1], item.row))
    return blocks


def clash(one: Span, two: Span, days: dict[str, set[date]]) -> bool:
    """Say whether the validator reports one (earlier) and two as overlapping."""
    if one.last[1] <= two.first[0] or one.last == two.first:
        return False
    return bool(days.get(one.service_id, set()) & days.get(two.service_id, set()))


def overlaps(spans: list[Span], days: dict[str, set[date]]) -> list[tuple[Span, Span]]:
    """Return the pairs the validator reports for one block."""
    found = []
    for index, one in enumerate(spans):
        for two in spans[index + 1 :]:
            if one.last[1] <= two.first[0]:
                break
            if clash(one, two, days):
                found.append((one, two))
    return found


def lanes(spans: list[Span], days: dict[str, set[date]]) -> list[list[Span]]:
    """Put each trip in the first lane where it overlaps no trip; one lane is one vehicle."""
    placed: list[list[Span]] = []
    for span in spans:
        lane = next(
            (lane for lane in placed if not any(clash(other, span, days) for other in lane)),
            None,
        )
        if lane is None:
            placed.append([span])
        else:
            lane.append(span)
    return placed


def _new_id(block: str, number: int, taken: set[str]) -> str:
    name = f"{block}-{number}"
    while name in taken:
        name += "b"
    taken.add(name)
    return name


def repair(context: RepairContext) -> Outcome:
    """Move each trip that overlaps its block to a new block named after the old one."""
    outcome = Outcome()
    days = service_days(context)
    blocks = _spans(context)
    taken = set(blocks)
    for block, spans in blocks.items():
        if not overlaps(spans, days):
            continue
        for number, lane in enumerate(lanes(spans, days)[1:], start=2):
            name = _new_id(block, number, taken)
            evidence = (
                f"trips {', '.join(span.trip_id for span in lane)} overlap trips that stay in "
                f"block {block} on a shared service day, so they run on another vehicle"
            )
            for span in lane:
                cell = Cell("trips.txt", span.row, {"trip_id": span.trip_id}, "block_id")
                outcome.set_cell(cell, (block, name), CODE, evidence[:500])
    return outcome
