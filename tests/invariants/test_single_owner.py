"""I7: one worker owns a job id at a time."""

from pathlib import Path

from gtfsrepair.store.db import Database


def test_only_one_owner(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    assert db.take_lease("j", "one", 60)
    assert not db.take_lease("j", "two", 60)
    assert db.take_lease("j", "one", 60)
    assert db.lease_owner("j") == "one"


def test_an_expired_lease_can_be_taken(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    assert db.take_lease("j", "one", -1)
    assert db.lease_owner("j") == ""
    assert db.take_lease("j", "two", 60)
    assert db.lease_owner("j") == "two"


def test_a_dropped_lease_can_be_taken(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    db.take_lease("j", "one", 60)
    db.drop_lease("j", "two")
    assert db.lease_owner("j") == "one"
    db.drop_lease("j")
    assert db.take_lease("j", "two", 60)
