"""The order of the repair families and the codes each one answers."""

from __future__ import annotations

from dataclasses import dataclass

from gtfsrepair.repairs import (
    blocks,
    currency,
    duplicates,
    foreign_keys,
    line_endings,
    near_origin,
    required,
    shape_dist,
    timepoints,
    transfer_count,
)
from gtfsrepair.repairs.base import Family, Outcome, RepairContext

LINE_ENDINGS = "line_endings"


@dataclass(frozen=True)
class FamilyEntry:
    """A named family, the codes that start it, and its tool."""

    name: str
    codes: frozenset[str]
    tool: Family


FAMILIES: tuple[FamilyEntry, ...] = (
    FamilyEntry("duplicates", frozenset({duplicates.CODE}), duplicates.repair),
    FamilyEntry(
        "required", frozenset({required.FIELD_CODE, required.COLUMN_CODE}), required.repair
    ),
    FamilyEntry("foreign_keys", frozenset({foreign_keys.CODE}), foreign_keys.repair),
    FamilyEntry("near_origin", frozenset({near_origin.CODE}), near_origin.repair),
    FamilyEntry(
        "shapes", frozenset({shape_dist.EQUAL, shape_dist.DECREASE}), shape_dist.repair_shapes
    ),
    FamilyEntry(
        "stop_distances",
        frozenset({shape_dist.STOP_TIMES, shape_dist.EXCEEDS}),
        shape_dist.repair_stop_times,
    ),
    FamilyEntry("timepoints", frozenset({timepoints.CODE}), timepoints.repair),
    FamilyEntry("currency", frozenset({currency.CODE}), currency.repair),
    FamilyEntry("transfer_count", frozenset(transfer_count.CODES), transfer_count.repair),
    FamilyEntry("blocks", frozenset({blocks.CODE}), blocks.repair),
)


def detect(name: str, context: RepairContext) -> tuple[Outcome, dict[str, str]]:
    """Run one family; return what it found and any whole file it rewrote (name to sha256)."""
    if name == LINE_ENDINGS:
        return line_endings.repair(context)
    entry = next(item for item in FAMILIES if item.name == name)
    return entry.tool(context), {}


def plan(errors: dict[str, int]) -> list[str]:
    """Return the families to run for the error codes of a report, in order."""
    names = [LINE_ENDINGS] if line_endings.CODE in errors else []
    return names + [item.name for item in FAMILIES if item.codes & set(errors)]
