"""Every box of the diagram is a folder that holds code, and every invariant links to its test."""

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


def test_every_invariant_links_to_its_test() -> None:
    rows = re.findall(r"^\| (I\d) \| .+? \| \[[^]]+\]\(\.\./([^)]+)\) \|$", TEXT, re.M)
    assert [name for name, _ in rows] == [f"I{number}" for number in range(1, 9)]
    for _, path in rows:
        assert (ROOT / path).is_file()


def test_the_page_is_shorter_than_kubernetes_components() -> None:
    """BEAT-rev7 row 20: every word counted (wc -w), against 302 on the Kubernetes page."""
    assert len(TEXT.split()) < 302
