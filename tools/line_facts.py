"""Numbers for docs/LINES.md, each read from a committed result file.

A cell of tools/line_sources.py names a fact as [[name]], and a test file as [[test:path]]. A fact
whose result is not committed yet reads "not measured yet".
"""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MISSING = "not measured yet"
Data = dict[str, Any]


def newest(folder: str, prefix: str) -> Data | None:
    """Return the newest dated result whose name is prefix-YYYY-MM-DD.json."""
    found = sorted((ROOT / folder).glob(f"{prefix}-20*.json"))
    return json.loads(found[-1].read_text(encoding="utf-8")) if found else None


def _ci(out: dict[str, str]) -> None:
    data = newest("eval/results", "ci")
    if data is None:
        return
    out |= {
        "ci_run": data["run"],
        "coverage": f"{data['coverage']}%",
        "tests": f"{data['tests_passed']} of {data['tests']}",
        "ruff_rules": str(data["ruff_rules"]),
        "ruff_findings": str(data["ruff_findings"]),
        "mypy_errors": str(data["mypy_errors"]),
        "unused_dependencies": str(data["unused_dependencies"]),
    }
    for path, (total, passed) in data.get("files", {}).items():
        out[f"test:{path}"] = f"{passed} of {total} pass, [CI]({data['run']})"


def _live(out: dict[str, str]) -> None:
    data = newest("eval/results", "live")
    if data is None:
        return
    out |= {
        "live_run": data["run"],
        "live": f"{data['passed']} of {data['tests']} journeys pass, [run]({data['run']})",
        "rerun_again": str(data["finished_steps_run_again"]),
        "resume_choice": "passes" if data.get("resume_after_choice") else MISSING,
    }


def _load(out: dict[str, str]) -> None:
    data = newest("bench/results", "load")
    if data is None or "max_concurrency" not in data:
        return
    top = max(
        (row for row in data["levels"] if row["users"] == data["max_concurrency"]),
        key=lambda row: row["users"],
        default=data["levels"][0],
    )
    out |= {
        "load": (
            f"max concurrency {data['max_concurrency']} jobs inside {data['time_limit_s']:.0f} s; "
            f"there p50 {top['p50_s']} s, p95 {top['p95_s']} s, p99 {top['p99_s']} s, success "
            f"{100 * top['success_rate']:.1f}%, {top['claude_calls']} Claude calls, "
            f"[run]({data['run']})"
        ),
        "load_host": data["host"],
    }


def _bench(out: dict[str, str]) -> None:
    data = newest("bench/results", "bench")
    if data is None or "vllm" not in data["summary"]:
        return
    v = data["summary"]["vllm"]
    out["bench"] = (
        f"successful {v['successful_requests']}, failed {v['failed_requests']}, duration "
        f"{v['benchmark_duration_s']} s, first output p99 {v['p99_first_output_s']} s, verdict "
        f"p99 {v['p99_verdict_s']} s, [run]({data['run']})"
    )


def _national(out: dict[str, str]) -> None:
    data = newest("eval/results", "compare-national")
    if data is not None:
        entry = data["results"][0]
        ours = entry["tools"]["gtfsrepair"]
        out["netherlands"] = (
            f"{entry['errors_before']:,} errors to {ours['errors_left']:,}, "
            f"{ours['trips_lost']} of {ours['trips_before']:,} trips lost, {ours['cited']} "
            f"changes cited, certificate {ours['certificate']}, [run]({data['run']})"
        )
    box = newest("bench/results", "boxnational")
    if box is not None:
        out["box"] = (
            f"the Netherlands in 4 CPU and 8 GB with the box's 3 GB heap: {box['seconds']} s, "
            f"errors {box['errors'][0]:,} to {box['errors'][1]:,}, "
            f"peak {box['peak_container_mb']:,} MB, [run]({box['run']})"
        )


def _scan(out: dict[str, str]) -> None:
    data = newest("eval/results", "repair")
    if data is None:
        return
    before, after = data["in_scope_notices_before"], data["in_scope_notices_after"]
    out |= {
        "resolved": f"{100 * (before - after) / before:.2f}%",
        "scan": (
            f"{data['feeds_done']} of {data['feeds_run']} feeds ran, "
            f"{100 * (before - after) / before:.2f}% of {before:,} in-scope notices resolved, "
            f"{data['trips_lost']} of {data['trips']:,} trips lost, "
            f"{data['certificates_verify']} of {data['certificates']} certificates verify"
        ),
        "cited": f"{data['changes_cited']:,} of {data['changes']:,}",
    }


def _choices(out: dict[str, str]) -> None:
    data = newest("eval/results", "choices")
    if data is None or "mutated_heldout" not in data["tables"][0]:
        return
    held = data["tables"][0]["mutated_heldout"]
    ours, facts = held["product"], held["facts_prompt"]
    gain = 100 * (ours["right"] - facts["right"]) / max(facts["right"], 1)
    out["heldout"] = (
        f"{ours['right']} of {ours['value_labels']} right against {facts['right']} "
        f"(+{gain:.1f}%), wrong {ours['silent_wrong']} against {facts['silent_wrong']}"
    )
    out["schema_valid"] = f"{100 * ours['schema_valid_rate']:.0f}%"


def _videos(out: dict[str, str]) -> None:
    for name in ("walkthrough", "demo"):
        found = sorted((ROOT / "video").glob(f"{name}-20*.json"))
        if found:
            data = json.loads(found[-1].read_text(encoding="utf-8"))
            out[name] = (
                f"{data['seconds']} s, {data['tasks']} task(s), {data['numbers']} numbers on "
                f"screen, {data['mismatches']} not found in a committed run"
            )


@cache
def facts() -> dict[str, str]:
    """Return every fact by name."""
    out: dict[str, str] = {}
    for part in (_ci, _live, _load, _bench, _national, _scan, _choices, _videos):
        part(out)
    return out


def fill(text: str) -> str:
    """Replace [[name]] and [[test:path]] with their facts."""
    known = facts()
    return re.sub(r"\[\[([a-z_]+|test:[^\]]+)\]\]", lambda m: known.get(m.group(1), MISSING), text)
