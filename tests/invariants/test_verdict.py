"""I4: 'repaired' only with 0 ERROR from gtfs-validator v9.0.0."""

import json

import pytest

from gtfsrepair.orchestrator.certify import verdict_of
from gtfsrepair.validator.runner import JAR_SHA256, VERSION
from tests.conftest import Job


@pytest.mark.parametrize(
    ("before", "after", "changes", "expected"),
    [
        ({}, {}, 0, "already_valid"),
        ({"duplicate_key": 1}, {}, 1, "repaired"),
        ({"duplicate_key": 2}, {"duplicate_key": 1}, 1, "improved"),
        ({"duplicate_key": 2}, {"duplicate_key": 2}, 0, "unchanged"),
    ],
)
def test_verdict(
    before: dict[str, int], after: dict[str, int], changes: int, expected: str
) -> None:
    assert verdict_of(before, after, changes) == expected


def test_certificate_names_the_validator(repaired: Job) -> None:
    certificate = json.loads((repaired.folder / "certificate.json").read_text())
    assert certificate["validator"] == {"version": VERSION, "jar_sha256": JAR_SHA256}
    assert certificate["verdict"] == "repaired"
    assert certificate["errors_after"] == {}
    assert certificate["errors_before"] == {
        "duplicate_key": 1,
        "decreasing_or_equal_stop_time_distance": 3,
    }


def test_an_open_choice_is_not_repaired(asked: Job) -> None:
    assert asked.result.verdict == "unchanged"
    assert asked.result.errors_after == {"block_trips_with_overlapping_stop_times": 1}
    assert asked.result.agency_decisions == 1
