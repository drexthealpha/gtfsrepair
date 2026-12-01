"""Transfer rules inside one leg group need a transfer_count: -1 or a number; a choice."""

from __future__ import annotations

from gtfsrepair.protocol import Candidate
from gtfsrepair.repairs.base import Cell, ChoiceCase, Outcome, RepairContext

FILE = "fare_transfer_rules.txt"
FIELD = "transfer_count"
CODES = ("fare_transfer_rule_without_transfer_count", "fare_transfer_rule_missing_transfer_count")


def repair(context: RepairContext) -> Outcome:
    """Offer no limit or the counts other rules of the feed use."""
    outcome = Outcome()
    code = next((code for code in CODES if code in context.report.errors), CODES[0])
    has_column = FIELD in context.feed.header(FILE)
    names = ("from_leg_group_id", "to_leg_group_id", FIELD, "duration_limit", "fare_product_id")
    rows = list(context.table(FILE, *names))
    used = sorted({values[2] for _, values in rows if values[2]})
    options = {"-1": "no limit", "1": "one transfer"}
    options |= {value: "used by another rule of this feed" for value in used}
    for row, (start, end, count, limit, product) in rows:
        if count or not start or start != end:
            continue
        key = {"from_leg_group_id": start, "to_leg_group_id": end, "fare_product_id": product}
        outcome.cases.append(
            ChoiceCase(
                case_id=f"{code}:{start}:{limit}:{product}:{row}",
                notice_code=code,
                column=FIELD,
                old_value="",
                question="How many transfers in a row may this fare rule cover?",
                candidates=[Candidate(value=v, label=text) for v, text in options.items()],
                cells=[Cell(FILE, row, key, FIELD)],
                context={
                    "duration_limit_seconds": limit or "none",
                    "fare_product_id": product or "none",
                    "rows_of_the_file_with_a_count": str(sum(bool(v[2]) for _, v in rows)),
                },
                new_column=None if has_column else (FILE, FIELD),
            )
        )
    return outcome
