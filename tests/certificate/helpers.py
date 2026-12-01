"""Runs tools/verify_certificate.py in its own process, as a third party would."""

import subprocess
import sys
from pathlib import Path

from gtfsrepair.validator.runner import jar_path

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "verify_certificate.py"
NAMES = ("input.zip", "output.zip", "changes.json", "certificate.json")


def run_verify(folder: Path, *extra: str, jar: Path | None = None) -> tuple[int, str]:
    """Return (exit code, output)."""
    command = [sys.executable, str(SCRIPT), *(str(folder / name) for name in NAMES)]
    command += ["--jar", str(jar or jar_path()), "--heap", "512m", *extra]
    done = subprocess.run(  # noqa: S603 - our own script
        command, capture_output=True, text=True, check=False
    )
    return done.returncode, done.stdout
