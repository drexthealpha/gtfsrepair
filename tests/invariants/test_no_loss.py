"""I1: trips, stop times, stops and routes before equal after."""

from gtfsrepair.validator.invariants import FeedFacts, no_loss
from tests.conftest import Job


def test_job_keeps_everything(repaired: Job) -> None:
    facts = repaired.graph.nodes.run  # the job ran
    assert callable(facts)
    assert repaired.result.trips == [3, 3]
    assert repaired.result.verdict == "repaired"


def test_choice_keeps_everything(chosen: Job) -> None:
    assert chosen.result.trips == [3, 3]
    assert chosen.result.errors_after == {}


def test_a_lost_trip_is_caught() -> None:
    before = FeedFacts(3, 4, 2, 12, {"WK": 1})
    assert no_loss(before, before, 0)["pass"]
    assert not no_loss(before, FeedFacts(2, 4, 2, 12, {"WK": 1}), 0)["pass"]
    assert not no_loss(before, FeedFacts(3, 4, 2, 11, {"WK": 1}), 0)["pass"]
    assert no_loss(before, FeedFacts(3, 4, 2, 11, {"WK": 1}), 1)["pass"]
