"""Runs the standalone verify script in a separate process and returns its output."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from gtfsrepair.errors import ValidatorTimeoutError
from gtfsrepair.validator.runner import jar_path, limits_for

NAMES = ("input.zip", "output.zip", "changes.json", "certificate.json")


def script_path() -> Path:
    """Return tools/verify_certificate.py, beside the code in the image and in the repository."""
    here = Path(__file__).resolve()
    for root in (here.parents[1], here.parents[3]):
        path = root / "tools" / "verify_certificate.py"
        if path.exists():
            return path
    raise FileNotFoundError("verify_certificate.py")


def run_verify(paths: dict[str, Path]) -> dict[str, Any]:
    """Return {passed, output, seconds}."""
    limits = limits_for(paths["input.zip"].stat().st_size)
    rules = script_path().parents[1] / "rules" / "reference.json"
    command = [sys.executable, "-I", str(script_path()), *(str(paths[name]) for name in NAMES)]
    command += ["--jar", str(jar_path()), "--heap", limits.heap, "--rules", str(rules)]
    started = time.monotonic()
    try:
        done = subprocess.run(  # noqa: S603 - our own script on stored files
            command, capture_output=True, text=True, timeout=limits.seconds * 2, check=False
        )
    except subprocess.TimeoutExpired as exc:
        raise ValidatorTimeoutError from exc
    return {
        "passed": done.returncode == 0,
        "output": done.stdout,
        "seconds": round(time.monotonic() - started, 1),
    }
