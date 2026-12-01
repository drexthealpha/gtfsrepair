"""Every number block of the docs and the front page is what the committed results say."""

import re
import sys
from pathlib import Path

import pytest

from tools import render_docs

ROOT = Path(__file__).resolve().parents[2]


def test_every_block_is_rendered(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["render_docs", "--check"])
    assert render_docs.main() == 0, capsys.readouterr().out


def test_the_front_page_has_no_number_of_its_own() -> None:
    text = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    body = re.sub(r"<[^>]+>", " ", text.split("<main>")[1].split("</main>")[0])
    assert not re.search(r"\d", body)


def test_public_text_has_no_long_dash() -> None:
    for path in [ROOT / "README.md", *(ROOT / "docs").glob("*.md"), *(ROOT / "web").glob("*.html")]:
        text = path.read_text(encoding="utf-8")
        assert "\N{EM DASH}" not in text, path.name
        assert "\N{EN DASH}" not in text, path.name
