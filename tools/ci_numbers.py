"""Turns a CI run into one result file: coverage, invariant tests, docs tests, rule groups.

python -m tools.ci_numbers --coverage coverage.xml --junit junit.xml --out ci.json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COVERED = re.compile(r'<coverage[^>]* line-rate="([\d.]+)"')
CASE = re.compile(r'<testcase classname="([^"]+)"[^>]*?(?:/>|>(.*?)</testcase>)', re.S)


def gates(select: list[str]) -> dict[str, int]:
    """Run each gate and count what it found."""

    def run(*command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(  # noqa: S603 - fixed tools of this repository
            [sys.executable, "-m", *command], capture_output=True, text=True, check=False, cwd=ROOT
        )

    every = json.loads(run("ruff", "rule", "--all", "--output-format", "json").stdout)
    rules = [r for r in every if r["code"] and "Stable" in r["status"] and not r["preview"]]
    on = [
        rule
        for rule in rules
        if any(re.match(rf"{group}(\d|$)", rule["code"]) for group in select if group != "PL")
        or ("PL" in select and rule["code"].startswith("PL"))
    ]
    found = json.loads(run("ruff", "check", "--output-format", "json", "--exit-zero", ".").stdout)
    types = re.search(r"Found (\d+) error", run("mypy").stdout)
    unused = run("deptry", "src")
    return {
        "ruff_rules": len(on),
        "ruff_findings": len(found),
        "mypy_errors": int(types.group(1)) if types else 0,
        "unused_dependencies": len(re.findall(r"DEP\d{3}", unused.stdout + unused.stderr)),
    }


def per_file(cases: list[tuple[str, str]], bad: re.Pattern[str]) -> dict[str, list[int]]:
    """Return [tests, passed] for each test file."""
    out: dict[str, list[int]] = {}
    for name, body in cases:
        path = name.rsplit(".", 1)[0] if name.split(".")[-1][:1].isupper() else name
        entry = out.setdefault(path.replace(".", "/") + ".py", [0, 0])
        entry[0] += 1
        entry[1] += not bad.search(body or "")
    return dict(sorted(out.items()))


def main() -> int:
    """Write the file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--coverage", type=Path, required=True)
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", default="")
    parser.add_argument(
        "--docs-files-run", type=int, default=-1, help="docs_src files the docs job ran to the end"
    )
    args = parser.parse_args()
    found = COVERED.search(args.coverage.read_text(encoding="utf-8"))
    cases = CASE.findall(args.junit.read_text(encoding="utf-8"))
    bad = re.compile(r"<(failure|error)")

    def counts(part: str) -> tuple[int, int]:
        mine = [body for name, body in cases if f"tests.{part}." in f"{name}."]
        return len(mine), sum(not bad.search(body or "") for body in mine)

    lint = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    invariants, docs, everything = counts("invariants"), counts("docs"), len(cases)
    body = {
        "run": args.run,
        "coverage": round(100 * float(found.group(1)), 1) if found else 0.0,
        "tests": everything,
        "tests_passed": sum(not bad.search(body or "") for _, body in cases),
        "invariant_tests": invariants[0],
        "invariant_tests_passed": invariants[1],
        "docs_tests": docs[0],
        "docs_tests_passed": docs[1],
        **gates(lint["tool"]["ruff"]["lint"]["select"]),
        "files": per_file(cases, bad),
    }
    if args.docs_files_run >= 0:
        body["docs_files"] = len(list((ROOT / "docs_src").glob("*.sh")))
        body["docs_files_run"] = args.docs_files_run
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write(json.dumps(body) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
