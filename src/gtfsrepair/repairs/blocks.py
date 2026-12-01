"""block_trips_with_overlapping_stop_times: one of two trips moves to a new block, by choice."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import Cell, ChoiceCase, Outcome, RepairContext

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
    """One trip of a block and its first and last times."""

    row: int
    trip_id: str
    service_id: str
    route_id: str
    first: tuple[int, int]
    last: tuple[int, int]


def _spans(context: RepairContext) -> dict[str, list[Span]]:
    """Return the trips of each block, sorted by time."""
    names = ("trip_id", "service_id", "route_id", "block_id")
    trips: dict[str, tuple[int, str, str, str]] = {
        trip: (row, service, route, block)
        for row, (trip, service, route, block) in context.table("trips.txt", *names)
        if block
    }
    ends: dict[str, list[tuple[int, int, int]]] = {}
    names = ("trip_id", "stop_sequence", "arrival_time", "departure_time")
    for _, (trip, sequence, arrival, departure) in context.table("stop_times.txt", *names):
        if trip not in trips:
            continue
        order = int(sequence) if sequence.isdigit() else 0
        a, d = seconds(arrival), seconds(departure)
        here = (order, -1 if a is None else a, -1 if d is None else d)
        known = ends.setdefault(trip, [here, here])
        known[0], known[1] = min(known[0], here), max(known[1], here)
    blocks: dict[str, list[Span]] = {}
    for trip, (first, last) in ends.items():
        row, service, route, block = trips[trip]
        if -1 in first or -1 in last:
            continue
        span = Span(row, trip, service, route, first[1:], last[1:])
        blocks.setdefault(block, []).append(span)
    for spans in blocks.values():
        spans.sort(key=lambda item: (item.first[0], item.last[1]))
    return blocks


def overlaps(spans: list[Span], days: dict[str, set[date]]) -> list[tuple[Span, Span]]:
    """Return the pairs the validator reports for one block."""
    found = []
    for index, one in enumerate(spans):
        for two in spans[index + 1 :]:
            if one.last[1] <= two.first[0]:
                break
            if one.last == two.first:
                continue
            if days.get(one.service_id, set()) & days.get(two.service_id, set()):
                found.append((one, two))
    return found


def repair(context: RepairContext) -> Outcome:
    """Offer each trip of an overlapping pair; trips are never removed."""
    outcome = Outcome()
    days = service_days(context)
    for block, spans in _spans(context).items():
        taken: set[str] = set()
        for one, two in overlaps(spans, days):
            if taken & {one.trip_id, two.trip_id}:
                continue
            taken |= {one.trip_id, two.trip_id}
            outcome.cases.append(_case(block, one, two, spans))
    return outcome


def _clock(pair: tuple[int, int]) -> str:
    hours, rest = divmod(pair[0], 3600)
    return f"{hours:02}:{rest // 60:02}"


def _label(span: Span) -> str:
    times = f"{_clock(span.first)} to {_clock(span.last)}"
    return f"move trip {span.trip_id}, route {span.route_id}, {times}"


def _case(block: str, one: Span, two: Span, spans: list[Span]) -> ChoiceCase:
    rows = {span.trip_id: span.row for span in (one, two)}

    def edits(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        cell = Cell("trips.txt", rows[chosen.value], {"trip_id": chosen.value}, "block_id")
        return [(cell, block, f"{block}-{chosen.value}")]

    others = sorted({span.route_id for span in spans if span.trip_id not in rows})
    return ChoiceCase(
        case_id=f"{CODE}:{block}:{one.trip_id}:{two.trip_id}",
        notice_code=CODE,
        column="block_id",
        old_value=block,
        question=(
            "Two trips of one block overlap, so one vehicle cannot run both. "
            "Which trip moves to its own block?"
        ),
        candidates=[Candidate(value=s.trip_id, label=_label(s)) for s in (one, two)],
        cells=[Cell("trips.txt", one.row, {"trip_id": one.trip_id}, "block_id")],
        context={"block_id": block, "routes_of_other_trips": ", ".join(others)[:200]},
        per_candidate=edits,
    )
