"""Every shell block of the README is a file that CI runs."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_readme_commands_are_files() -> None:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = {block.strip() for block in re.findall(r"```sh\n(.*?)```", text, re.S)}
    files = {
        path.read_text(encoding="utf-8").strip()
        for path in (ROOT / "docs_src").glob("*.sh")
        if path.name != "deploy.sh"
    }
    assert blocks == files


def test_ci_runs_every_file() -> None:
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "docs_src/*.sh" in ci


def test_paths_in_the_docs_exist() -> None:
    for page in [ROOT / "README.md", *(ROOT / "docs").glob("*.md")]:
        text = page.read_text(encoding="utf-8")
        for path in re.findall(r"\]\((?!http)([^)#]+)\)", text):
            assert (page.parent / path).resolve().exists(), (page.name, path)
        for path in re.findall(r"`((?:src|tests|tools|eval|scan|bench|docs|web)/[\w./-]+)`", text):
            assert (ROOT / path).exists(), (page.name, path)
