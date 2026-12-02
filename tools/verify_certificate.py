#!/usr/bin/env python3
"""Re-checks a gtfsrepair certificate without trusting or importing gtfsrepair.

python verify_certificate.py input.zip output.zip changes.json certificate.json [--jar JAR]

Needs only the Python standard library, Java, and gtfs-validator-9.0.0-cli.jar. It checks:
  1. the sha256 of the input zip, the output zip, the change list and the JAR
  2. every row: the output is the input plus the listed changes, and nothing else
  3. I1 no trip, stop, route or stop time is lost; I2 service seconds are equal
  4. I3 every change quotes a rule found in rules/reference.json under the file's own section
  5. the official validator reports on the output exactly the errors the certificate states
Prints PASS and exits 0, or prints the first mismatch and exits 1.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NoReturn

JAR_URL = (
    "https://github.com/MobilityData/gtfs-validator/releases/download/"
    "v9.0.0/gtfs-validator-9.0.0-cli.jar"
)
JAR_SHA256 = "80aaf4d745058c77e67307565048a40d42c521a55887f2c8f197481af3e14350"
REFERENCE = "https://gtfs.org/documentation/schedule/reference/"
ROOT = Path(__file__).resolve().parent.parent
KEYS = {"trips": ("trips.txt", "trip_id"), "stops": ("stops.txt", "stop_id")}
KEYS["routes"] = ("routes.txt", "route_id")
WHOLE_ROW = "*"
ENDINGS_CODE = "invalid_line_ending"


class MismatchError(Exception):
    """The first thing that does not match."""


def fail(text: str) -> NoReturn:
    """Stop with one mismatch."""
    raise MismatchError(text)


def sha256(path: Path) -> str:
    """Return the sha256 of a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def records(archive: zipfile.ZipFile, name: str) -> Iterator[tuple[int, str]]:
    """Yield (row number, raw record); the header is row 1."""
    with archive.open(name) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="surrogateescape", newline="")
        held, number = "", 0
        for line in text:
            whole = held + line
            if '"' in whole and whole.count('"') % 2 == 1:
                held = whole
                continue
            held, number = "", number + 1
            yield number, whole
        if held:
            yield number + 1, held


def cells(raw: str) -> list[str]:
    """Split a record into trimmed cells."""
    body = raw.rstrip("\r\n").removeprefix("﻿")
    if '"' not in body:
        return [cell.strip() for cell in body.split(",")]
    return [cell.strip() for cell in next(csv.reader(io.StringIO(body, newline="")), [])]


class ChangeList:
    """changes.json: rules, then one change per line, grouped by file."""

    def __init__(self, path: Path) -> None:
        self.rules: list[dict[str, Any]] = []
        self.by_file: dict[str, dict[int, dict[str, tuple[str, str]]]] = {}
        self.dropped: dict[str, set[int]] = {}
        self.added: dict[str, list[str]] = {}
        self.endings: set[str] = set()
        self.total = 0
        self.stop_times_dropped = 0
        self.timed = False
        with path.open(encoding="utf-8") as handle:
            handle.readline()
            for line in handle:
                if line.startswith("]"):
                    break
                if line.strip():
                    self.rules.append(json.loads(line.rstrip().rstrip(",")))
            for line in handle:
                if line.startswith("]"):
                    break
                self._add(json.loads(line.rstrip().rstrip(",")))

    def _add(self, change: dict[str, Any]) -> None:
        self.total += 1
        file, row, field = change["file"], change["row"], change["field"]
        rule = self.rules[change["rule"]]
        if rule["file"] != file or rule["field"] != field:
            fail(f"change {change['id']} cites a rule for another field")
        if rule["notice_code"] == ENDINGS_CODE:
            self.endings.add(file)
        elif field == WHOLE_ROW and not change["old"]:
            self.added.setdefault(file, []).append(change["new"])
        elif field == WHOLE_ROW:
            self.dropped.setdefault(file, set()).add(row)
            self.by_file.setdefault(file, {}).setdefault(row, {})[field] = (change["old"], "")
            self.stop_times_dropped += file == "stop_times.txt"
        else:
            values = (change["old"], change["new"])
            self.by_file.setdefault(file, {}).setdefault(row, {})[field] = values
        if field in {"arrival_time", "departure_time", "service_id"}:
            self.timed = True


def check_rules(changes: ChangeList, reference: Path) -> None:
    """I3: each quote is in the section the link names, and the section is the file's own."""
    page = json.loads(reference.read_text(encoding="utf-8"))
    for rule in changes.rules:
        base, _, anchor = rule["gtfs_reference_url"].partition("#")
        own = rule["file"].replace(".", "")
        if rule["notice_code"] == ENDINGS_CODE:
            own = "file-requirements"
        if base != REFERENCE or anchor != own:
            fail(f"rule {rule['rule']} links to {anchor}, not to {own}")
        if rule["rule_quote"] not in page["sections"][anchor]["text"]:
            fail(f"rule {rule['rule']} quotes a sentence that is not in section {anchor}")


def check_file(before: zipfile.ZipFile, after: zipfile.ZipFile, name: str, ch: ChangeList) -> None:
    """Replay the listed changes of one file over the input and compare with the output."""
    edits = ch.by_file.get(name, {})
    dropped = ch.dropped.get(name, set())
    old_rows, new_rows = records(before, name), records(after, name)
    old_header = cells(next(old_rows, (1, ""))[1])
    new_header = cells(next(new_rows, (1, ""))[1])
    extra = check_header(name, old_header, new_header, set(edits.get(1, {})))
    seen = {row for row in edits if row > 1}
    kept: set[tuple[str, ...]] = set()
    gone: list[tuple[int, list[str]]] = []
    for number, raw in old_rows:
        seen.discard(number)
        if number in dropped:
            check_old_row(name, number, raw, edits[number])
            gone.append((number, cells(raw)))
            continue
        _, other = next(new_rows, (0, None))
        if other is None:
            fail(f"{name}: row {number} of the input is missing from the output")
        if number in edits or (extra and raw.strip()):
            check_row(name, number, (raw, other), (new_header, edits.get(number, {})))
        else:
            check_same_row(name, number, (raw, other), name in ch.endings)
        if dropped:
            kept.add(tuple(cells(raw)))
    if seen:
        fail(f"{name}: change lists row {min(seen)}, which the input does not have")
    check_added(name, new_rows, ch.added.get(name, []))
    check_copies(name, gone, kept)


def check_header(name: str, old: list[str], new: list[str], listed: set[str]) -> list[str]:
    """The output header must be the input header plus the listed columns; returns those."""
    extra = new[len(old) :]
    if new[: len(old)] != old:
        fail(f"{name}: the header changed")
    if set(extra) != listed:
        fail(f"{name}: the added columns are not the listed ones")
    return extra


def check_same_row(name: str, number: int, pair: tuple[str, str], endings: bool) -> None:
    """An unlisted row must be unchanged, apart from line endings when those were fixed."""
    raw, other = pair
    if raw != other and not (endings and cells(raw) == cells(other)):
        fail(f"{name}: row {number} changed and no change lists it")


def check_old_row(name: str, number: int, raw: str, edit: dict[str, tuple[str, str]]) -> None:
    """A removed row must be listed with its exact text."""
    if edit[WHOLE_ROW][0] != raw.rstrip("\r\n"):
        fail(f"{name}: removed row {number} is not the row the change lists")


def check_row(
    name: str,
    number: int,
    raws: tuple[str, str],
    listed: tuple[list[str], dict[str, tuple[str, str]]],
) -> None:
    """One edited row: only the listed cells differ, from the listed old to the listed new."""
    header, edits = listed
    old, new = cells(raws[0]), cells(raws[1])
    old += [""] * (len(header) - len(old))
    new += [""] * (len(header) - len(new))
    for at, column in enumerate(header):
        if column in edits:
            if [old[at], new[at]] != list(edits[column]):
                fail(f"{name}: row {number} {column} is {old[at]!r} to {new[at]!r}, not as listed")
        elif old[at] != new[at]:
            fail(f"{name}: row {number} {column} changed and no change lists it")


def check_added(name: str, rest: Iterator[tuple[int, str]], listed: list[str]) -> None:
    """Rows after the last input row must be the listed added rows, in order."""
    found = [cells(raw) for _, raw in rest if raw.strip()]
    if found != [cells(raw) for raw in listed]:
        fail(f"{name}: the output has rows that no change lists")


def check_copies(name: str, gone: list[tuple[int, list[str]]], kept: set[tuple[str, ...]]) -> None:
    """A removed stop time must be an exact copy of a kept row."""
    if name != "stop_times.txt":
        return
    for number, row in gone:
        if any(row) and tuple(row) not in kept:
            fail(f"{name}: removed row {number} is not an exact copy of a kept row")


def check_rows(before: zipfile.ZipFile, after: zipfile.ZipFile, changes: ChangeList) -> None:
    """Compare every file of both zips."""
    old = {e.filename for e in before.infolist() if not e.is_dir()}
    new = {e.filename for e in after.infolist() if not e.is_dir()}
    if old != new:
        fail(f"the file lists differ: {sorted(old ^ new)}")
    touched = {*changes.by_file, *changes.endings, *changes.added}
    if touched - old:
        fail(f"changes list files the feed does not have: {sorted(touched - old)}")
    for name in sorted(old):
        if name in touched:
            if name in changes.endings:
                check_endings(before, after, name)
            else:
                check_file(before, after, name, changes)
        elif hash_entry(before, name) != hash_entry(after, name):
            fail(f"{name} differs and no change lists it")


def check_endings(before: zipfile.ZipFile, after: zipfile.ZipFile, name: str) -> None:
    """A file with rewritten line endings must be equal once all carriage returns are gone."""
    old, new = before.read(name), after.read(name)
    if old.replace(b"\r\n", b"\n").replace(b"\r", b"\n").replace(b"\n", b"") != new.replace(
        b"\r\n", b"\n"
    ).replace(b"\n", b""):
        fail(f"{name}: more than the line endings changed")


def hash_entry(archive: zipfile.ZipFile, name: str) -> str:
    """Return the sha256 of one zip entry."""
    digest = hashlib.sha256()
    with archive.open(name) as handle:
        while block := handle.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def column(archive: zipfile.ZipFile, name: str, *names: str) -> Iterator[list[str]]:
    """Yield the named columns of a file."""
    if name not in archive.namelist():
        return
    rows = records(archive, name)
    header = cells(next(rows, (1, ""))[1])
    places = [header.index(item) if item in header else -1 for item in names]
    for _, raw in rows:
        if raw.strip():
            row = cells(raw)
            yield [row[at] if 0 <= at < len(row) else "" for at in places]


def seconds(text: str) -> int | None:
    """Read HH:MM:SS."""
    parts = text.split(":")
    try:
        return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
    except (ValueError, IndexError):
        return None


def facts(archive: zipfile.ZipFile) -> dict[str, Any]:
    """Count trips, stops, routes and stop times, and add up the service seconds."""
    found: dict[str, Any] = {}
    for name, (file, key) in KEYS.items():
        found[name] = len({v[0] for v in column(archive, file, key) if v[0]})
    services = dict(column(archive, "trips.txt", "trip_id", "service_id"))
    spans: dict[str, tuple[int, int]] = {}
    rows = 0
    names = ("trip_id", "arrival_time", "departure_time")
    for trip, arrival, departure in column(archive, "stop_times.txt", *names):
        rows += 1
        for text in (arrival, departure):
            at = seconds(text)
            if at is not None:
                low, high = spans.get(trip, (at, at))
                spans[trip] = (min(low, at), max(high, at))
    totals: dict[str, int] = {}
    for trip, (first, last) in spans.items():
        service = services.get(trip, "")
        totals[service] = totals.get(service, 0) + last - first
    return found | {"stop_times": rows, "service": totals}


def check_facts(
    before: zipfile.ZipFile, after: zipfile.ZipFile, changes: ChangeList, stated: dict[str, Any]
) -> str:
    """I1 and I2, recomputed from the two zips and compared with the certificate."""
    old, new = facts(before), facts(after)
    for name in ("trips", "stops", "routes"):
        if old[name] != new[name]:
            fail(f"{name}: {old[name]} before, {new[name]} after")
        if stated["I1_no_loss"][name] != [old[name], new[name]]:
            fail(f"the certificate states other {name} counts")
    if old["stop_times"] - changes.stop_times_dropped != new["stop_times"]:
        fail(f"stop times: {old['stop_times']} before, {new['stop_times']} after")
    same = old["service"] == new["service"]
    if changes.timed:
        same = sum(old["service"].values()) == sum(new["service"].values())
    if same != stated["I2_service_seconds"]["pass"]:
        fail("service seconds do not match the certificate")
    return f"trips {old['trips']:,} to {new['trips']:,}"


def check_validator(output: Path, jar: Path, heap: str, stated: dict[str, int]) -> None:
    """Run the official validator on the output and compare its errors."""
    java = shutil.which("java")
    if java is None:
        fail("java is not installed")
    with tempfile.TemporaryDirectory() as work:
        command = [java, f"-Xmx{heap}", "-XX:-UseBASE64Intrinsics", "-jar", str(jar)]
        command += ["-i", str(output), "-o", work, "-svu"]
        subprocess.run(  # noqa: S603 - the fixed JAR on the given file
            command, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        report = Path(work) / "report.json"
        if not report.exists():
            fail("the validator wrote no report; give it more memory with --heap")
        notices = json.loads(report.read_text(encoding="utf-8"))["notices"]
    found = {n["code"]: n["totalNotices"] for n in notices if n["severity"] == "ERROR"}
    if found != stated:
        fail(f"the validator reports {found}, the certificate states {stated}")


def get_jar(given: Path | None) -> Path:
    """Return the pinned JAR, downloading it when no path is given."""
    jar = given or Path(tempfile.gettempdir()) / "gtfs-validator-9.0.0-cli.jar"
    if not jar.exists() and given is None:
        urllib.request.urlretrieve(JAR_URL, jar)
    if not jar.exists() or sha256(jar) != JAR_SHA256:
        fail("the validator JAR is not gtfs-validator 9.0.0")
    return jar


def verify(args: argparse.Namespace) -> list[str]:
    """Run every check and return the lines to print."""
    certificate = json.loads(args.certificate.read_text(encoding="utf-8"))
    for path, name in (
        (args.input, "input_zip_sha256"),
        (args.output, "output_zip_sha256"),
        (args.changes, "change_list_sha256"),
    ):
        if sha256(path) != certificate[name]:
            fail(f"{path.name}: sha256 differs from the certificate's {name}")
    if certificate["validator"] != {"version": "9.0.0", "jar_sha256": JAR_SHA256}:
        fail("the certificate names another validator")
    changes = ChangeList(args.changes)
    if changes.total != certificate["changes"]:
        fail(f"{changes.total} changes listed, the certificate states {certificate['changes']}")
    check_rules(changes, args.rules)
    with zipfile.ZipFile(args.input) as before, zipfile.ZipFile(args.output) as after:
        if changes.total or certificate["input_zip_sha256"] != certificate["output_zip_sha256"]:
            check_rows(before, after, changes)
        kept = check_facts(before, after, changes, certificate["invariants"])
    failed = [n for n, item in certificate["invariants"].items() if not item["pass"]]
    if failed:
        fail(f"the certificate itself states failed invariants: {failed}")
    repaired = certificate["verdict"] == "repaired"
    if repaired and certificate["errors_after"]:
        fail("the certificate says repaired but lists errors")
    lines = ["hashes match", f"{changes.total:,} changes replayed, each cited", kept]
    if not args.skip_validator:
        check_validator(args.output, get_jar(args.jar), args.heap, certificate["errors_after"])
        lines.append(f"validator 9.0.0: {sum(certificate['errors_after'].values())} errors")
    return lines


def main() -> int:
    """Run from the command line."""
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("input", "output", "changes", "certificate"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--jar", type=Path, help="gtfs-validator-9.0.0-cli.jar")
    parser.add_argument("--rules", type=Path, default=ROOT / "rules" / "reference.json")
    parser.add_argument("--heap", default="3g")
    parser.add_argument("--skip-validator", action="store_true", help="check everything else")
    try:
        lines = verify(parser.parse_args())
    except (MismatchError, OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        sys.stdout.write(f"MISMATCH: {exc}\n")
        return 1
    sys.stdout.write("\n".join(lines) + "\nPASS\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
