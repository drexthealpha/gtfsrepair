"""foreign_key_violation: finds the parent row a value means, from data already in the feed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import MAX_CANDIDATES, Cell, ChoiceCase, Outcome, RepairContext
from gtfsrepair.repairs.rules import ForeignKey, foreign_keys, primary_key
from gtfsrepair.repairs.shape_match import ShapeFinder, settle_shape

CODE = "foreign_key_violation"
CLOSE = 0.82
MAX_POOL = 20_000


def normal(value: str) -> str:
    """Return a value without case, spaces, punctuation and leading zeros."""
    return re.sub(r"[^0-9a-z]+", "", value.casefold()).lstrip("0")


def close_parents(value: str, pool: list[str]) -> list[tuple[float, str]]:
    """Return the parents that look most like a value, best first."""
    if len(pool) > MAX_POOL:
        return []
    wanted = normal(value)
    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(value)
    scored: dict[str, float] = {}
    for parent in pool:
        if wanted and normal(parent) == wanted:
            scored[parent] = 1.0
            continue
        matcher.set_seq1(parent)
        if matcher.real_quick_ratio() < CLOSE or matcher.quick_ratio() < CLOSE:
            continue
        ratio = matcher.ratio()
        if ratio >= CLOSE:
            scored[parent] = ratio
    best = sorted(((ratio, parent) for parent, ratio in scored.items()), reverse=True)
    return best[:MAX_CANDIDATES]


@dataclass
class Broken:
    """One missing parent value and the rows that use it."""

    rule: ForeignKey
    value: str
    cells: list[Cell] = field(default_factory=list)


def find_broken(context: RepairContext) -> list[Broken]:
    """Check every foreign key the report names, over every row."""
    named = {
        (str(item.get("childFilename", "")), str(item.get("childFieldName", "")))
        for item in context.report.samples.get(CODE, [])
    }
    found: list[Broken] = []
    for rule in foreign_keys():
        if (rule.file, rule.field) not in named:
            continue
        parents = parent_values(context, rule)
        keys = [name for name in primary_key(rule.file) if name not in {"*", rule.field}]
        by_value: dict[str, Broken] = {}
        for row, (value, *rest) in context.table(rule.file, rule.field, *keys):
            if not value or value in parents:
                continue
            key = dict(zip(keys, rest, strict=True)) | {rule.field: value}
            entry = by_value.setdefault(value, Broken(rule, value))
            entry.cells.append(Cell(rule.file, row, key, rule.field))
        found += by_value.values()
    return found


def parent_values(context: RepairContext, rule: ForeignKey) -> set[str]:
    """Return every value a foreign key may take."""
    values: set[str] = set()
    for file, column in rule.parents:
        values |= {value for _, (value,) in context.table(file, column) if value}
    return values


def repair(context: RepairContext) -> Outcome:
    """One answer: computed. Two or more: a choice. None: listed for the agency."""
    outcome = Outcome()
    for broken in find_broken(context):
        rule = broken.rule
        if (rule.file, rule.field) == ("trips.txt", "shape_id"):
            _shape_of_trip(context, outcome, broken)
            continue
        parents = sorted(parent_values(context, rule))
        exact = [p for p in parents if normal(p) and normal(p) == normal(broken.value)]
        if len(exact) == 1:
            evidence = f"the only {rule.parents[0][1]} equal after case, spaces and zeros"
            for cell in broken.cells:
                outcome.set_cell(cell, (broken.value, exact[0]), CODE, evidence)
            continue
        _offer(outcome, broken, parents)
    return outcome


def _offer(outcome: Outcome, broken: Broken, parents: list[str]) -> None:
    """Offer close parents; with fewer than two, list the problem for the agency."""
    rule = broken.rule
    close = close_parents(broken.value, parents)
    if len(close) >= 2:
        outcome.cases.append(_case(broken, close))
        return
    options = [parent for _, parent in close] + ["add the missing row", "remove these rows"]
    reason = (
        f"{len(broken.cells)} rows name a {rule.field} that {rule.parents[0][0]} does not hold."
    )
    outcome.ask_agency(broken.cells[0], broken.value, CODE, reason, options)


def _case(broken: Broken, close: list[tuple[float, str]]) -> ChoiceCase:
    rule = broken.rule
    return ChoiceCase(
        case_id=f"{CODE}:{rule.file}:{rule.field}:{broken.value}",
        notice_code=CODE,
        column=rule.field,
        old_value=broken.value,
        question=f"{rule.file} {rule.field} names a row that does not exist. Which row is meant?",
        candidates=[
            Candidate(value=parent, label=parent, evidence=f"text similarity {ratio:.2f}")
            for ratio, parent in close
        ],
        cells=broken.cells,
        context={"rows_using_it": str(len(broken.cells)), "parent_file": rule.parents[0][0]},
    )


def _shape_of_trip(context: RepairContext, outcome: Outcome, broken: Broken) -> None:
    """A trip whose shape does not exist takes the shape that fits it, else no shape."""
    finder = ShapeFinder.build(context)
    for cell in broken.cells:
        place = Cell(cell.file, cell.row, {"trip_id": finder.trips[cell.row][0]}, cell.field)
        if settle_shape(outcome, finder, place, broken.value, CODE):
            continue
        evidence = (
            "shape_id is optional here, names no shape, and no shape in the feed fits this trip; "
            "the trip and its stop times are kept"
        )
        outcome.set_cell(place, (broken.value, ""), CODE, evidence)
