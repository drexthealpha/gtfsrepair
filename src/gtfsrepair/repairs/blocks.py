"""block_trips_with_overlapping_stop_times: one of two trips moves to a new block, by choice."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import Cell, ChoiceCase, Outcome, RepairContext

PAIRS_ONE_BY_ONE = 8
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
    stops: tuple[str, str] = ("", "")


def _spans(context: RepairContext) -> dict[str, list[Span]]:
    """Return the trips of each block, sorted by time."""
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
    """Few pairs: offer each trip. Many: offer rules that each settle the whole feed."""
    outcome = Outcome()
    days = service_days(context)
    blocks = {
        block: (spans, pairs)
        for block, spans in _spans(context).items()
        if (pairs := overlaps(spans, days))
    }
    if sum(len(pairs) for _, pairs in blocks.values()) > PAIRS_ONE_BY_ONE:
        outcome.cases.append(_rule_case(blocks, days))
        return outcome
    for block, (spans, pairs) in blocks.items():
        taken: set[str] = set()
        for one, two in pairs:
            if taken & {one.trip_id, two.trip_id}:
                continue
            taken |= {one.trip_id, two.trip_id}
            linked = {span.trip_id: _links(span, spans, days) for span in (one, two)}
            outcome.cases.append(_case(block, (one, two), spans, pairs, linked))
    return outcome


def _links(span: Span, spans: list[Span], days: dict[str, set[date]]) -> str:
    """Say whether the vehicle is already where a trip starts, and stays where the next starts."""
    mine = days.get(span.service_id, set())
    others = [s for s in spans if s is not span and days.get(s.service_id, set()) & mine]
    before = max(
        (s for s in others if s.last[1] <= span.first[0]), key=lambda s: s.last, default=None
    )
    after = min(
        (s for s in others if s.first[0] >= span.last[1]), key=lambda s: s.first, default=None
    )
    parts = []
    if before is not None:
        same = "does" if before.stops[1] == span.stops[0] else "does not"
        parts.append(f"it {same} start where the trip before it ends")
    if after is not None:
        same = "does" if after.stops[0] == span.stops[1] else "does not"
        parts.append(f"it {same} end where the trip after it starts")
    return "; ".join(parts)


def _clock(pair: tuple[int, int]) -> str:
    hours, rest = divmod(pair[0], 3600)
    return f"{hours:02}:{rest // 60:02}"


def _case(
    block: str,
    pair: tuple[Span, Span],
    spans: list[Span],
    pairs: list[tuple[Span, Span]],
    linked: dict[str, str],
) -> ChoiceCase:
    rows = {span.trip_id: span.row for span in pair}

    def edits(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        cell = Cell("trips.txt", rows[chosen.value], {"trip_id": chosen.value}, "block_id")
        return [(cell, block, f"{block}-{chosen.value}")]

    def offer(span: Span) -> Candidate:
        times = f"{_clock(span.first)} to {_clock(span.last)}"
        hits = sum(span in other for other in pairs)
        same = sum(s.route_id == span.route_id for s in spans) - 1
        return Candidate(
            value=span.trip_id,
            label=f"move trip {span.trip_id}, route {span.route_id}, {times}",
            evidence=(
                f"overlaps {hits} trips of the block; {same} other trips share its route; "
                f"{linked[span.trip_id]}"
            ),
        )

    return ChoiceCase(
        case_id=f"{CODE}:{block}:{pair[0].trip_id}:{pair[1].trip_id}",
        notice_code=CODE,
        column="block_id",
        old_value=block,
        question=(
            "Two trips of one block overlap, so one vehicle cannot run both. "
            "Which trip moves to its own block?"
        ),
        candidates=[offer(span) for span in pair],
        cells=[Cell("trips.txt", pair[0].row, {"trip_id": pair[0].trip_id}, "block_id")],
        context={
            "block_id": block,
            "trips_in_block": str(len(spans)),
            "block_by_start_time": "; ".join(
                f"{span.trip_id} route {span.route_id} service {span.service_id} "
                f"{_clock(span.first)} to {_clock(span.last)}"
                for span in _near(spans, pair)
            )[:1500],
        },
        per_candidate=edits,
    )


def _near(spans: list[Span], pair: tuple[Span, Span]) -> list[Span]:
    """Return the trips of the block around a pair, in order of start time."""
    at = [spans.index(span) for span in pair]
    return spans[max(0, min(at) - 5) : max(at) + 6]


def _moves(
    spans: list[Span], days: dict[str, set[date]], rule: Callable[[Span, list[Span]], float]
) -> list[Span]:
    """Return the trips that leave a block: in each overlap the one the rule ranks higher."""
    stay = list(spans)
    gone: list[Span] = []
    while pairs := overlaps(stay, days):
        out: set[str] = set()
        for one, two in pairs:
            if one.trip_id in out or two.trip_id in out:
                continue
            leaver = max((one, two), key=lambda s: (rule(s, spans), s.first, s.trip_id))
            out.add(leaver.trip_id)
        gone += [span for span in stay if span.trip_id in out]
        stay = [span for span in stay if span.trip_id not in out]
    return gone


def _by_start(span: Span, _spans: list[Span]) -> float:
    return span.first[0]


def _by_route(span: Span, spans: list[Span]) -> float:
    return -sum(other.route_id == span.route_id for other in spans)


def _by_length(span: Span, _spans: list[Span]) -> float:
    return span.first[0] - span.last[1]


RULES: dict[str, tuple[str, Callable[[Span, list[Span]], float]]] = {
    "later": ("in each overlap the trip that starts later moves", _by_start),
    "route": ("in each overlap the trip on the rarer route of the block moves", _by_route),
    "shorter": ("in each overlap the shorter trip moves", _by_length),
}


def _rule_case(
    blocks: dict[str, tuple[list[Span], list[tuple[Span, Span]]]], days: dict[str, set[date]]
) -> ChoiceCase:
    """One case for the whole feed: each candidate is a rule, worked out to its edits."""
    worked = {
        name: [
            (block, span)
            for block, (spans, _) in blocks.items()
            for span in _moves(spans, days, rule)
        ]
        for name, (_, rule) in RULES.items()
    }

    def edits(chosen: Candidate) -> list[tuple[Cell, str, str]]:
        return [
            (
                Cell("trips.txt", span.row, {"trip_id": span.trip_id}, "block_id"),
                block,
                f"{block}-{span.trip_id}",
            )
            for block, span in worked[chosen.value]
        ]

    total = sum(len(pairs) for _, pairs in blocks.values())
    sample = [
        f"block {block}: {a.trip_id} route {a.route_id} {_clock(a.first)} to {_clock(a.last)} and "
        f"{b.trip_id} route {b.route_id} {_clock(b.first)} to {_clock(b.last)}"
        for block, (_, pairs) in list(blocks.items())[:4]
        for a, b in pairs[:1]
    ]
    first = next(iter(blocks.values()))[0][0]
    return ChoiceCase(
        case_id=f"{CODE}:all:{total}",
        notice_code=CODE,
        column="block_id",
        old_value="",
        question=(
            f"{total} pairs of trips in {len(blocks)} blocks overlap, so one vehicle cannot run "
            "both. Trips that move get their own block. Which rule keeps the blocks most useful?"
        ),
        candidates=[
            Candidate(value=name, label=text, evidence=f"{len(worked[name])} trips move")
            for name, (text, _) in RULES.items()
        ],
        cells=[Cell("trips.txt", first.row, {"trip_id": first.trip_id}, "block_id")],
        context={"samples": "; ".join(sample)},
        per_candidate=edits,
    )
