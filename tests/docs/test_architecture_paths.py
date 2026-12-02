"""Every box of the diagram is a folder that holds code, and the counts on the page are true."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
CODE = {".py", ".js", ".yml"}
ROW = r"^\| (\w+)(?: \(optional\))? \| .+? \| \[`([^`]+)`\]\(\.\./[^)]+\) \|$"
ROWS = re.findall(ROW, TEXT, re.M)


def test_boxes_are_folders_with_code() -> None:
    for name, folder in ROWS:
        path = ROOT / folder
        assert path.is_dir()
        assert path.name == name
        lines = [
            line
            for file in path.iterdir()
            if file.suffix in CODE
            for line in file.read_text(encoding="utf-8").splitlines()
        ]
        assert len(lines) > 50, folder


def test_the_diagram_has_the_same_boxes() -> None:
    diagram = TEXT.split("```mermaid")[1].split("```")[0]
    boxes = {name.split(" ")[0] for name in re.findall(r'\w+\["([^"]+)"\]', diagram)}
    boxes -= {"One", "GitHub"}
    rows = {name for name, _ in re.findall(ROW, TEXT, re.M)}
    assert boxes == rows


def counts() -> tuple[int, int]:
    """Return the words outside code blocks and the component types of the diagram."""
    prose = re.sub(r"```.*?```", "", TEXT.split("<!-- numbers:architecture -->")[0], flags=re.S)
    return len(re.findall(r"[A-Za-z0-9']+", prose)), len(ROWS)


def test_the_counts_on_the_page_are_true() -> None:
    words, types = counts()
    assert f"| this page | {words} | {types} |" in TEXT
