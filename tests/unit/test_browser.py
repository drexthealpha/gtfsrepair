"""The browser job: the same state machine, resumed after each validator report."""

import json
import shutil
from pathlib import Path

from gtfsrepair.browser import BrowserJob
from gtfsrepair.validator.runner import ValidatorLimits, validate
from tests.feeds import BROKEN, CHOICE, make_feed


def play(job: BrowserJob, work: Path) -> dict[str, object]:
    """Do what the page does: validate what is asked for, hand the report back."""
    for turn in range(20):
        page = json.loads(job.step())
        if page["want"] != "validate":
            return dict(page)
        out = work / f"out{turn}"
        validate(Path(page["zip"]), out, ValidatorLimits("512m", 120))
        job.put_report(page["key"], (out / "report.json").read_text(encoding="utf-8"))
    raise AssertionError(page)


def test_a_tab_repairs_a_feed(tmp_path: Path) -> None:
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    job.create(str(make_feed(tmp_path / "feed.zip", **BROKEN)), "feed.zip")
    page = play(job, tmp_path)
    assert page["want"] == "done"
    result = page["job"]["result"]  # type: ignore[index]
    assert result["verdict"] == "repaired"
    assert len(page["changes"]) == result["changes"]  # type: ignore[arg-type]
    assert Path(job.file("output.zip")).read_bytes()[:2] == b"PK"


def test_a_closed_tab_resumes(tmp_path: Path) -> None:
    root = tmp_path / "root"
    job = BrowserJob(str(root), "j_tab")
    job.create(str(make_feed(tmp_path / "feed.zip", **BROKEN)), "feed.zip")
    first = json.loads(job.step())
    assert first["want"] == "validate"
    job.db.close()
    copy = tmp_path / "copy"
    shutil.copytree(root, copy, ignore=shutil.ignore_patterns("*.part", "tmp*"))
    again = BrowserJob(str(copy), "j_tab")
    assert len(json.loads(again.state())["trace"]["nodes"]) == len(first["trace"]["nodes"])
    page = play(again, tmp_path)
    nodes = [row["node"] for row in page["trace"]["nodes"]]  # type: ignore[index]
    assert nodes.count("unpack_guard") == 1
    assert json.loads(again.step())["want"] == "done"


def test_a_choice_never_recorded_goes_to_the_agency(tmp_path: Path) -> None:
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    job.create(str(make_feed(tmp_path / "feed.zip", **CHOICE)), "feed.zip", "429")
    page = play(job, tmp_path)
    assert len(page["decisions"]) == 1  # type: ignore[arg-type]


def test_a_bad_file_fails_with_one_sentence(tmp_path: Path) -> None:
    path = tmp_path / "feed.zip"
    path.write_bytes(b"not a zip")
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    job.create(str(path), "feed.zip")
    page = json.loads(job.step())
    assert page["job"]["result"]["error"]["metadata"]["type"] == "feed_not_zip"


def test_a_tab_job_replays_from_a_checkpoint_id(tmp_path: Path) -> None:
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    job.create(str(make_feed(tmp_path / "feed.zip", **BROKEN)), "feed.zip")
    nodes = play(job, tmp_path)["trace"]["nodes"]  # type: ignore[index]
    validate_row = next(row for row in nodes if row["node"] == "validate")
    job.replay(str(tmp_path / "again"), "j_again", validate_row["checkpoint_id"])
    again = BrowserJob(str(tmp_path / "again"), "j_again")
    page = play(again, tmp_path)
    assert page["job"]["result"]["verdict"] == "repaired"  # type: ignore[index]
    rows = page["trace"]["nodes"]  # type: ignore[index]
    assert all(row["runs"] == 1 for row in rows)
    assert {row["node"] for row in rows} >= {"fetch", "validate", "deliver"}


def test_the_kill_fault_stops_a_tab_job_once_and_it_resumes(tmp_path: Path) -> None:
    job = BrowserJob(str(tmp_path / "root"), "j_tab")
    job.create(str(make_feed(tmp_path / "feed.zip", **BROKEN)), "feed.zip", "kill_mid_job")
    stopped = play(job, tmp_path)
    assert stopped["want"] == "killed"
    assert stopped["job"]["status"] == "killed"  # type: ignore[index]
    done = play(job, tmp_path)
    assert done["want"] == "done"
    assert done["job"]["result"]["verdict"] == "repaired"  # type: ignore[index]
