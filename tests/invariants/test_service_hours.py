"""I2: service seconds before equal after."""

import json

from gtfsrepair.validator.invariants import FeedFacts, same_service
from tests.conftest import Job


def test_job_keeps_service(repaired: Job) -> None:
    certificate = json.loads((repaired.folder / "certificate.json").read_text())
    seconds = certificate["invariants"]["I2_service_seconds"]
    assert seconds["pass"]
    assert seconds["service_seconds"] == [5400, 5400]


def test_moved_seconds_are_caught() -> None:
    before = FeedFacts(1, 1, 1, 1, {"A": 10, "B": 5})
    after = FeedFacts(1, 1, 1, 1, {"A": 5, "B": 10})
    assert not same_service(before, after, moved=False)["pass"]
    assert same_service(before, after, moved=True)["pass"]
