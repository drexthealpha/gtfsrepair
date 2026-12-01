"""I3: every change names a notice, quotes a rule that is on the page, under its own section."""

import json

import pytest

from gtfsrepair.orchestrator.certify import rule_is_cited
from gtfsrepair.repairs.changes import expand, read_changes
from gtfsrepair.repairs.rules import QUOTES, anchor_of, cite, sections
from tests.conftest import Job


def test_every_change_is_cited(repaired: Job) -> None:
    rules, lines = read_changes(repaired.folder / "changes.json")
    changes = [expand(line, rules) for line in lines]
    assert len(changes) == repaired.result.changes == 4
    for change in changes:
        anchor = change.gtfs_reference_url.partition("#")[2]
        assert anchor == anchor_of(change.file)
        assert change.rule_quote in sections()[anchor]["text"]
        assert change.notice_url.endswith(f"#{change.notice_code}-rule")


@pytest.mark.parametrize("place", sorted(QUOTES))
def test_fixed_quotes_are_on_the_page(place: tuple[str, str]) -> None:
    file, _ = place
    assert QUOTES[place] in sections()[anchor_of(file)]["text"]


@pytest.mark.parametrize(
    ("code", "file", "field"),
    [
        ("foreign_key_violation", "trips.txt", "service_id"),
        ("foreign_key_violation", "trips.txt", "shape_id"),
        ("missing_required_field", "agency.txt", "agency_url"),
        ("missing_required_column", "rider_categories.txt", "rider_category_name"),
        ("invalid_currency_amount", "fare_products.txt", "amount"),
        ("duplicate_key", "calendar_dates.txt", "*"),
        ("point_near_origin", "stops.txt", "stop_lat"),
        ("invalid_line_ending", "stops.txt", "*"),
    ],
)
def test_cite_finds_a_rule(code: str, file: str, field: str) -> None:
    rule = cite(code, file, field)
    assert rule.rule_quote


def test_wrong_anchor_and_wrong_quote_fail() -> None:
    rule = json.loads(json.dumps(cite("duplicate_key", "fare_rules.txt", "*").__dict__))
    good = {"rule": 0, "file": "fare_rules.txt", "field": "*", **rule}
    assert rule_is_cited(good)
    assert not rule_is_cited(good | {"rule_quote": "Trips may be deleted."})
    assert not rule_is_cited(good | {"file": "stops.txt"})
    assert not rule_is_cited(good | {"notice_code": "made_up"})
