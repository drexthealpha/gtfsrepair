"""I8: a checkpoint posted twice is a no-op."""

from pathlib import Path

from gtfsrepair.protocol import Checkpoint
from gtfsrepair.store.db import Database
from tests.conftest import Job


def test_posting_twice_changes_nothing(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    point = Checkpoint(
        job_id="j", round=1, node="repair", inputs_sha256="a", output_sha256="b", ms=1
    )
    assert db.add_checkpoint(point)
    assert not db.add_checkpoint(point)
    assert len(db.checkpoints("j")) == 1


def test_the_round_is_part_of_the_key(tmp_path: Path) -> None:
    db = Database(tmp_path / "a.db")
    for number in (1, 2):
        point = Checkpoint(
            job_id="j", round=number, node="repair", inputs_sha256="a", output_sha256="b", ms=1
        )
        assert db.add_checkpoint(point)
    assert len(db.checkpoints("j")) == 2


def test_a_job_stores_each_node_once(repaired: Job) -> None:
    rows = repaired.db.checkpoints("j_test")
    assert len(rows) == len({(row["round"], row["node"]) for row in rows})
