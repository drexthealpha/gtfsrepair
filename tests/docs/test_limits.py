"""docs/LIMITS.md, bench/slo.yaml and the code state the same limits."""

import re
from pathlib import Path

from bench.load import goals
from gtfsrepair.api.app import MAX_UPLOAD
from gtfsrepair.api.limits import WINDOWS
from gtfsrepair.config import Settings
from gtfsrepair.http.client import TIMEOUT_S
from gtfsrepair.orchestrator.graph import MAX_CASES, MAX_FEED_BYTES
from gtfsrepair.orchestrator.queue import (
    BOX_BYTES,
    LARGE_SLOTS,
    MAX_RUNNERS,
    SMALL_BYTES,
    SMALL_SLOTS,
)
from gtfsrepair.orchestrator.refine import MAX_ROUNDS
from gtfsrepair.validator.runner import limits_for

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "docs" / "LIMITS.md").read_text(encoding="utf-8")


def test_every_goal_is_on_the_page() -> None:
    for name, value in goals().items():
        row = next(line for line in TEXT.splitlines() if f"`{name}`" in line)
        shown = f"{value:g}" if isinstance(value, float) else str(value)
        assert shown in re.sub(r"`[^`]*`", "", row) or f"{shown} (`{name}`" in row, (name, row)


def test_the_goals_are_the_code() -> None:
    goal = goals()
    settings = Settings.from_env()
    assert goal["small_slots"] == SMALL_SLOTS
    assert goal["large_slots"] == LARGE_SLOTS
    assert goal["small_zip_mb"] == SMALL_BYTES / 1e6
    assert goal["box_zip_mb"] == BOX_BYTES / 1e6
    assert goal["feed_zip_mb"] == MAX_FEED_BYTES / 1e6
    assert goal["upload_mb"] == MAX_UPLOAD / 1e6
    assert goal["requests_per_minute"] == WINDOWS["minute"][1]
    assert goal["requests_per_day"] == WINDOWS["day"][1]
    assert goal["time_limit_s"] == TIMEOUT_S
    assert goal["max_runners"] == MAX_RUNNERS
    assert goal["max_rounds"] == MAX_ROUNDS
    assert goal["overflow_after"] == settings.overflow
    assert goal["small_heap"] == limits_for(1).heap
    assert goal["large_heap"] == limits_for(300_000_000).heap


def test_other_limits_on_the_page() -> None:
    assert f"| Choices per job | {MAX_CASES} |" in TEXT
    tab = re.search(r"MAX_ZIP = ([\d_]+);", (ROOT / "web" / "tabjob.js").read_text("utf-8"))
    assert tab is not None
    assert f"| Feed in a browser tab | {int(tab.group(1)) // 1_000_000} MB |" in TEXT
