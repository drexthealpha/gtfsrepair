"""The standalone script accepts a real job's files. It imports nothing from src/."""

import ast
from pathlib import Path

import pytest

from tests.certificate.helpers import SCRIPT, run_verify
from tests.conftest import Job


@pytest.mark.parametrize("name", ["repaired", "chosen", "asked"])
def test_real_files_pass(name: str, request: pytest.FixtureRequest) -> None:
    job: Job = request.getfixturevalue(name)
    code, text = run_verify(job.folder)
    assert code == 0, text
    assert text.splitlines()[-1] == "PASS"


def test_script_needs_only_the_standard_library() -> None:
    tree = ast.parse(Path(SCRIPT).read_text(encoding="utf-8"))
    names = {
        (node.names[0].name if isinstance(node, ast.Import) else node.module or "").split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    }
    import sys

    assert names <= set(sys.stdlib_module_names)
