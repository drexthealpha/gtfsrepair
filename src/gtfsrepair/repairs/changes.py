"""The change list file: citations once, then one change per line, so it streams at any size."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any

from gtfsrepair.protocol import Candidate, Change, Method
from gtfsrepair.repairs.base import ChangeRow
from gtfsrepair.repairs.rules import cite
from gtfsrepair.validator.runner import VERSION

SCHEMA = "gtfsrepair.changes/1"


def citation_key(change: ChangeRow) -> tuple[str, str, str]:
    """Return what decides the citation of a change."""
    return change.code, change.file, change.field


def write_changes(path: Path, changes: Iterable[ChangeRow]) -> int:
    """Write changes.json. Each line after the rules is one change with its rule number."""
    held = list(changes)
    keys: dict[tuple[str, str, str], int] = {}
    for item in held:
        keys.setdefault(citation_key(item), len(keys))
    with path.open("w", encoding="utf-8", errors="surrogateescape", newline="\n") as out:
        out.write(f'{{"schema":"{SCHEMA}","validator_version":"{VERSION}","rules":[\n')
        rules = [_rule(number, key) for key, number in keys.items()]
        out.write(",\n".join(json.dumps(rule) for rule in rules))
        out.write('\n],"changes":[\n')
        for index, item in enumerate(held):
            line = _line(index + 1, item, keys[citation_key(item)])
            tail = ",\n" if index + 1 < len(held) else "\n"
            out.write(json.dumps(line, separators=(",", ":")) + tail)
        out.write("]}\n")
    return len(held)


def _rule(number: int, key: tuple[str, str, str]) -> dict[str, Any]:
    rule = cite(*key)
    return {
        "rule": number,
        "file": key[1],
        "field": key[2],
        "notice_code": rule.notice_code,
        "notice_url": rule.notice_url,
        "gtfs_reference_url": rule.gtfs_reference_url,
        "rule_quote": rule.rule_quote,
    }


def _line(number: int, item: ChangeRow, rule: int) -> dict[str, Any]:
    line: dict[str, Any] = {
        "id": f"c{number}",
        "file": item.file,
        "row": item.row,
        "key": dict(item.key),
        "field": item.field,
        "old": item.old,
        "new": item.new,
        "rule": rule,
        "method": item.method,
        "evidence": item.evidence,
    }
    if item.model:
        line |= {"model": item.model, "candidates": json.loads(item.candidates or "[]")}
    if item.explanation:
        line["explanation"] = item.explanation
    return line


def read_changes(path: Path) -> tuple[list[dict[str, Any]], Iterator[dict[str, Any]]]:
    """Return (rules, an iterator over change lines)."""
    handle = path.open(encoding="utf-8")
    handle.readline()
    rules: list[dict[str, Any]] = []
    for line in handle:
        if line.startswith("]"):
            break
        if line.strip():
            rules.append(json.loads(line.rstrip().rstrip(",")))

    def lines() -> Iterator[dict[str, Any]]:
        with handle:
            for line in handle:
                if line.startswith("]"):
                    break
                yield json.loads(line.rstrip().rstrip(","))

    return rules, lines()


def expand(line: dict[str, Any], rules: list[dict[str, Any]]) -> Change:
    """Return the full typed Change of one line."""
    rule = rules[line["rule"]]
    return Change(
        change_id=line["id"],
        file=line["file"],
        csv_row_number=line["row"],
        key=line["key"],
        field=line["field"],
        old_value=line["old"],
        new_value=line["new"],
        notice_code=rule["notice_code"],
        notice_url=rule["notice_url"],
        gtfs_reference_url=rule["gtfs_reference_url"],
        rule_quote=rule["rule_quote"],
        method=Method(line["method"]),
        candidates=[Candidate(**item) for item in line.get("candidates", [])],
        evidence=line["evidence"],
        model=line.get("model", ""),
        explanation=line.get("explanation", ""),
    )
