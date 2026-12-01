"""The env table in docs/PRODUCTION.md is the settings of the code, word for word."""

import re
from pathlib import Path

from gtfsrepair.config import ENV

ROOT = Path(__file__).resolve().parents[2]


def test_the_table_is_the_settings() -> None:
    text = (ROOT / "docs" / "PRODUCTION.md").read_text(encoding="utf-8")
    rows = dict(re.findall(r"^\| `([A-Z0-9_]+)` \| (.+?) \|$", text, re.M))
    assert rows == ENV


def test_every_variable_the_code_reads_is_listed() -> None:
    found: set[str] = set()
    for path in (ROOT / "src").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        found |= set(re.findall(r'(?:environ\.get|get)\(\s*"([A-Z][A-Z0-9_]{5,})"', text))
    assert found <= set(ENV) | {"PORT"}, found - set(ENV)
