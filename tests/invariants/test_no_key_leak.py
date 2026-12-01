"""I6: the Anthropic key never appears in logs, traces, cassettes, artifacts or pages."""

import json
from pathlib import Path

import pytest

from gtfsrepair.agent.caller import CassetteCaller
from gtfsrepair.orchestrator.certify import holds_key
from tests.conftest import Job

ROOT = Path(__file__).resolve().parents[2]
FAKE = "sk-ant-" + "api03-" + "x" * 40


def test_repository_holds_no_key() -> None:
    skip = {
        ".git",
        "node_modules",
        "__pycache__",
        ".venv",
        "data",
        "out",
        ".mypy_cache",
        ".ruff_cache",
    }
    files = [
        path
        for path in ROOT.rglob("*")
        if path.is_file() and not skip & set(path.relative_to(ROOT).parts)
    ]
    assert len(files) > 50
    assert not holds_key(files)


def test_a_key_would_be_found(tmp_path: Path) -> None:
    path = tmp_path / "leak.txt"
    path.write_text(f"oops {FAKE}")
    assert holds_key([path])


def test_job_files_and_database_hold_no_key(chosen: Job, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE)
    files = [path for path in chosen.folder.parent.rglob("*") if path.is_file()]
    assert not holds_key(files)


def test_cassettes_hold_only_request_and_reply(tmp_path: Path) -> None:
    class Live:
        def send(self, request: dict[str, object]) -> dict[str, object]:
            return {"content": [], "usage": [1, 1], "model": "m", "request_id": "r"}

    CassetteCaller(tmp_path, Live()).send({"model": "m"})
    stored = json.loads(next(tmp_path.iterdir()).read_text())
    assert set(stored) == {"request", "reply"}


def test_source_never_reads_the_key_value() -> None:
    for path in (ROOT / "src").rglob("*.py"):
        for line in path.read_text(encoding="utf-8").splitlines():
            if "ANTHROPIC_API_KEY" in line:
                only_asks_if_set = 'os.environ.get("ANTHROPIC_API_KEY")' in line and " if " in line
                only_names_it = line.strip().startswith('"ANTHROPIC_API_KEY": "read only by')
                assert only_asks_if_set or only_names_it, (path, line)
