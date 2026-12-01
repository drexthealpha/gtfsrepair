"""stop_time_timepoint_without_times: copies the known time, or marks the row approximate."""

from __future__ import annotations

from gtfsrepair.repairs.base import Cell, Outcome, RepairContext

CODE = "stop_time_timepoint_without_times"


def repair(context: RepairContext) -> Outcome:
    """Repair rows with timepoint=1 that lack a time."""
    outcome = Outcome()
    names = ("trip_id", "stop_sequence", "arrival_time", "departure_time", "timepoint")
    for row, (trip, sequence, arrival, departure, point) in context.table("stop_times.txt", *names):
        if point != "1" or (arrival and departure):
            continue
        key = {"trip_id": trip, "stop_sequence": sequence}
        if arrival or departure:
            name = "departure_time" if arrival else "arrival_time"
            cell = Cell("stop_times.txt", row, key, name)
            evidence = "copied from the other time of the same row"
            outcome.set_cell(cell, ("", arrival or departure), CODE, evidence)
        else:
            cell = Cell("stop_times.txt", row, key, "timepoint")
            evidence = "the row gives no time, so it cannot be exact"
            outcome.set_cell(cell, (point, "0"), CODE, evidence)
    return outcome
