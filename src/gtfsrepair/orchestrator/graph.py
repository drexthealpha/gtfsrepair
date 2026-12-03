"""The state machine of one job. Every step is a node with a checkpoint.

fetch, unpack_guard, profile, validate, plan, then rounds of
repair(family), claude_choose(case), apply(family), invariants, revalidate,
then certify, deliver, claude_explain.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import multiprocessing
import os
import signal
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import TimeoutError as Waiting
from dataclasses import asdict, dataclass, field
from functools import partial
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any, Protocol, cast

from gtfsrepair.errors import FeedHashMismatchError, InvariantBrokenError
from gtfsrepair.http.client import download
from gtfsrepair.orchestrator.certify import certify
from gtfsrepair.orchestrator.checkpoint import NodeOutput, NodeRunner, Usage
from gtfsrepair.orchestrator.refine import (
    MAX_ROUNDS,
    Answer,
    Progress,
    all_changes,
    apply_family,
    case_to_json,
    decision_for,
    read_outcome,
    write_outcome,
)
from gtfsrepair.protocol import JobResult, JobStatus
from gtfsrepair.repairs import duplicates, shape_dist
from gtfsrepair.repairs.base import Outcome, RepairContext
from gtfsrepair.repairs.changes import read_changes
from gtfsrepair.repairs.families import FAMILIES, detect, plan
from gtfsrepair.repairs.scope import IN_SCOPE
from gtfsrepair.store.blobs import BlobStore
from gtfsrepair.store.feed import FeedState
from gtfsrepair.validator import warm as warm_jvm
from gtfsrepair.validator.invariants import (
    FeedFacts,
    feed_counts,
    feed_facts,
    no_loss,
    same_service,
)
from gtfsrepair.validator.runner import (
    JAR_CHECKED,
    SMALL_FEED_BYTES,
    Report,
    ValidatorLimits,
    jar_path,
    limits_for,
    validate,
)

MAX_FEED_BYTES = 1_400_000_000
MAX_CASES = 20  # Anthropic research lead prompt: no more than 20 subagents
FACT_FILES = ("trips.txt", "stops.txt", "routes.txt", "stop_times.txt")
CODES = {item.name: item.codes for item in FAMILIES}
EARLY = ("duplicates", "shapes", "stop_distances", "timepoints", "currency", "blocks")
POLL_S = 0.2
START = "forkserver" if sys.platform == "linux" else "spawn"
"""How the early process starts. A fork server is one quiet process with the modules loaded that
forks each early process: a plain fork of the job's process, which has threads running, can leave
the child stuck on a lock one of those threads held."""
if START == "forkserver":  # pragma: no branch - the platform is fixed for a run
    multiprocessing.get_context(START).set_forkserver_preload([__name__])
EARLY_CODES = frozenset().union(*(CODES[name] for name in EARLY))
EARLY_WAIT_S = 120.0
"""The longest the job waits for the early process once the input's report is in."""
ONLY_WHEN_KNOWN = frozenset({shape_dist.EXCEEDS})
"""Codes the early round acts on only once the input's report holds them: finding them reads every
shape, and no feed of the 61 has them."""
WARM_ROUNDS = 6
"""Runs of the larger warm-up feed that warm the validator JVM at a start."""
WARM_COPIES = 5000
"""Copies of the bundled tiny feed's trips in the warm-up feed: 60,000 stop times."""
GUESS_BYTES = 2_000_000
"""Before the report is known, duplicates reads only files smaller than this."""
SAY_S = 0.05
"""How often the wait for the input's report looks for the early families' line."""
NEEDS = {
    "shapes": ("shapes.txt", "shape_dist_traveled"),
    "stop_distances": ("stop_times.txt", "shape_dist_traveled"),
    "timepoints": ("stop_times.txt", "timepoint"),
    "currency": ("fare_products.txt", "amount"),
    "blocks": ("trips.txt", "block_id"),
}
"""The column without which an early family has nothing to find, so it does not read the feed."""
"""Families that find their rows without the report, so they run while the validator reads the
input, and the validator then reads their output at the same time: never twice in series."""


class Chooser(Protocol):
    """Answers one case from its closed list, and explains changes."""

    def choose(self, case: dict[str, Any], job_id: str) -> tuple[Answer, Usage]:
        """Return the answer and what it cost."""

    def explain(self, groups: list[dict[str, Any]], job_id: str) -> tuple[dict[str, str], Usage]:
        """Return one sentence per change group."""


Check = Callable[[FeedState, ValidatorLimits], Report]
Told = Callable[[], frozenset[str] | None]


@dataclass
class Early:
    """Round 1 worked out before the first report: each family's repair and apply outputs."""

    steps: list[tuple[str, NodeOutput, NodeOutput]]
    progress: Progress
    moved: list[str]
    after: NodeOutput = field(default_factory=lambda: NodeOutput({}))
    checked: NodeOutput = field(default_factory=lambda: NodeOutput({}))
    seconds: tuple[float, float, float] = (0.0, 0.0, 0.0)
    facts: dict[tuple[str, ...], FeedFacts] = field(default_factory=dict)
    zipped: str = ""
    """The output zip of round 1, written while the validator read it."""


def run_validator(feed: FeedState, limits: ValidatorLimits) -> Report:
    """Run the official validator on this machine."""
    with tempfile.TemporaryDirectory(dir=feed.blobs.root) as work:
        folder = feed.materialize(Path(work) / "feed")
        return validate(folder, Path(work) / "out", limits)


@dataclass
class JobInput:
    """What a job starts from: a URL or a stored upload, and limits."""

    job_id: str
    feed_url: str = ""
    upload_sha256: str = ""
    sha256: str = ""
    limits: ValidatorLimits | None = None


@dataclass
class Graph:
    """Runs a job to its certificate. A killed job starts again here and skips finished nodes."""

    job: JobInput
    nodes: NodeRunner
    blobs: BlobStore
    chooser: Chooser
    check: Check = run_validator
    delivered: dict[str, str] = field(default_factory=dict)
    original: dict[str, str] = field(default_factory=dict)
    known_facts: dict[tuple[str, ...], FeedFacts] = field(default_factory=dict)
    zipped: dict[tuple[tuple[str, str], ...], str] = field(default_factory=dict)

    def run(self) -> JobResult:
        """Run every node and return the result."""
        job = self.nodes
        fetched = job.run(0, "fetch", self._fetch)
        size, fresh = fetched["bytes"], not job.done(0, "unpack_guard")
        first = self._zip_first(fetched["zip"], size) if fresh else None
        unpacked = job.run(0, "unpack_guard", lambda: self._unpack(fetched["zip"]))
        self.original = unpacked["files"]
        progress = Progress(files=unpacked["files"])
        early_too = THREADS and fresh and size < SMALL_FEED_BYTES
        ahead = self._ahead(progress, size) if early_too else None
        profile = job.run(0, "profile", lambda: self._profile(progress.files))
        if fresh and first is None:
            first = _background(partial(self._validate, progress.files, size))
        work = first.result if first else partial(self._validate, progress.files, size)
        if first is not None and ahead is not None:
            work = partial(self._wait_saying, first, ahead)
        before = job.run(0, "validate", work)
        job.say("validate", f"{_total(before):,} errors, {profile['facts']['trips']:,} trips")
        early = None
        if ahead is not None:
            needed = set(before["errors"]) & EARLY_CODES
            if needed:
                ahead.tell(frozenset(needed))
                counting = _background(partial(self._facts_quietly, progress.files))
                early = ahead.result(partial(job.say, "found"))
                counting.result()
            else:
                ahead.stop()
        planned = job.run(0, "plan", lambda: NodeOutput({"families": plan(before["errors"])}))
        report, kept = before, progress
        if planned["families"]:
            kept, report = self._rounds(progress, before, profile, fetched["bytes"], early)
        sealed = job.run(
            0, "certify", lambda: self._certify(fetched["zip"], kept, (before, report), profile)
        )
        delivered = job.run(0, "deliver", lambda: NodeOutput({"files": sealed["files"]}))
        text = f"{_total(before):,} errors to {_total(report):,}, trips {sealed['trips'][1]:,} kept"
        job.say("deliver", text)
        result = JobResult(
            job_id=self.job.job_id,
            status=JobStatus.DONE,
            verdict=sealed["verdict"],
            errors_before=before["errors"],
            errors_after=report["errors"],
            trips=sealed["trips"],
            changes=sealed["changes"],
            agency_decisions=sealed["agency_decisions"],
        )
        self.delivered = delivered["files"]
        return result

    def explain(self) -> dict[str, str]:
        """Write one sentence per change group. Runs after the verdict and never blocks it."""
        done = self.nodes.run(0, "claude_explain", self._explain)
        texts: dict[str, str] = done["texts"]
        return texts

    def _fetch(self) -> NodeOutput:
        if self.job.upload_sha256:
            digest = self.job.upload_sha256
        elif self.job.sha256 and self.blobs.has(self.job.sha256):
            digest = self.job.sha256
        else:
            with tempfile.TemporaryDirectory(dir=self.blobs.root) as work:
                part = download(self.job.feed_url, Path(work) / "feed.zip", MAX_FEED_BYTES)
                digest = self.blobs.put(part)
        if self.job.sha256 and digest != self.job.sha256:
            raise FeedHashMismatchError(digest)
        size = self.blobs.path(digest).stat().st_size
        return NodeOutput({"zip": digest, "bytes": size}, [digest])

    def _unpack(self, digest: str) -> NodeOutput:
        feed = FeedState.unpack(self.blobs.path(digest), self.blobs)
        return NodeOutput({"files": feed.files}, sorted(set(feed.files.values())))

    def _profile(self, files: dict[str, str]) -> NodeOutput:
        """Count the input. Service seconds wait until a change needs them (see _before)."""
        feed = FeedState(self.blobs, files)
        found = feed_counts(lambda name: feed.path(name) if feed.has(name) else None)
        return NodeOutput({"facts": asdict(found)})

    def _before(self, profile: dict[str, Any], files: dict[str, str]) -> FeedFacts:
        """The facts of the input: the counts of the profile while nothing changed, else all."""
        if files == self.original:
            return FeedFacts(**profile["facts"])
        return self._facts(self.original)

    def _zip_of(self, files: dict[str, str]) -> str:
        """Write and store the zip of a feed version; equal files give equal bytes."""
        with tempfile.TemporaryDirectory(dir=self.blobs.root) as work:
            written = FeedState(self.blobs, files).write_zip(Path(work) / "output.zip")
            return self.blobs.put(written)

    def _facts_quietly(self, files: dict[str, str]) -> FeedFacts:
        """Count a feed version on a thread at the lowest priority, as the early process runs:
        the validator of the early output, under that process, keeps the CPU."""
        _lowest_priority(threading.get_native_id())
        return self._facts(files)

    def _facts(self, files: dict[str, str]) -> FeedFacts:
        """Count a feed version once; the same four files give the same facts."""
        key = tuple(files.get(name, "") for name in FACT_FILES)
        if key not in self.known_facts:
            feed = FeedState(self.blobs, files)
            found = feed_facts(lambda name: feed.path(name) if feed.has(name) else None)
            self.known_facts[key] = found
        return self.known_facts[key]

    def _zip_first(self, digest: str, size: int) -> Future[NodeOutput] | None:
        """Start the validator on the fetched zip at once, as the validator alone reads it.

        Only the zip's directory is checked first; unpack and profile run while Java reads it.
        """
        if self.check is not run_validator:
            return None
        feed_zip = self.blobs.path(digest)
        FeedState.guard(feed_zip)
        limits = self.job.limits or limits_for(size)

        def work() -> NodeOutput:
            with tempfile.TemporaryDirectory(dir=self.blobs.root) as folder:
                return NodeOutput(asdict(validate(feed_zip, Path(folder) / "out", limits)))

        return _background(work)

    def _wait_saying(self, first: Future[NodeOutput], ahead: Ahead) -> NodeOutput:
        """Wait for the input's report; meanwhile show what the early families found."""
        while True:
            try:
                return first.result(timeout=SAY_S)
            except Waiting:
                ahead.heard(partial(self.nodes.say, "found"))

    def _first_found(self, early: Early) -> str:
        """Say how many cited changes the early families found, and where the first is."""
        rows = [
            row
            for name, found, _ in early.steps
            if name in early.moved
            for row in read_outcome(self.blobs.path(found.data["outcome"]))[1]
        ]
        if not rows:
            return ""
        first = rows[0]
        return f"{len(rows):,} cited changes, first {first.file} row {first.row} ({first.code})"

    def _early_repair(self, name: str, files: dict[str, str], *, sure: bool = True) -> NodeOutput:
        """Run one early family as if every code it answers were in the report; no choices.

        Before the report is known, duplicates reads only the small files, and the codes of
        ONLY_WHEN_KNOWN are not assumed: what they would find waits for the rounds, which act on
        every code the report names.
        """
        codes = sorted(
            set().union(*(CODES[item] for item in EARLY)) - (set() if sure else ONLY_WHEN_KNOWN)
        )
        samples: dict[str, list[dict[str, Any]]] = {}
        if name == "duplicates" and not sure:
            feed = FeedState(self.blobs, files)
            small = [n for n in sorted(files) if feed.path(n).stat().st_size < GUESS_BYTES]
            samples = {duplicates.CODE: [{"filename": n} for n in small]}
        report = Report(errors=dict.fromkeys(codes, 1), samples=samples)
        found = self._repair(name, files, asdict(report), quiet=True)
        found.data |= {"cases": [], "decisions": []}
        return found

    def _early(self, progress: Progress, told: Told = lambda: None) -> Early:
        """Run the early families on the input, each on the last one's output.

        A family runs when its column is there. Once the input's report is known, it runs only
        when the report holds one of its codes; before that it runs only while no family has
        changed the feed, so a found change is validated at once rather than after more guesses.
        """
        steps: list[tuple[str, NodeOutput, NodeOutput]] = []
        current, moved = progress, list[str]()
        for name in EARLY:
            file, column = NEEDS.get(name, ("", ""))
            feed = FeedState(self.blobs, current.files)
            known = told()
            wanted = not moved if known is None else bool(CODES[name] & known)
            if wanted and (not file or column in feed.header(file)):
                found = self._early_repair(name, current.files, sure=known is not None)
            else:
                blob = write_outcome(Outcome(), self.blobs)
                data = {"outcome": blob, "replaced": {}, "cases": [], "decisions": []}
                found = NodeOutput(data, [blob])
            applied = self._apply(current, found.data, {})
            done = Progress.from_json(applied.data["progress"])
            if done.files != current.files:
                moved.append(name)
            current = done
            steps.append((name, found, applied))
        return Early(steps, current, moved)

    def _ahead(self, progress: Progress, size: int) -> Ahead:
        """Start the early families: in a low-priority process with the real validator."""
        if self.check is run_validator:
            return EarlyProcess(self.blobs.root, progress, size)
        lines: list[str] = []
        work = partial(self._early_checked, progress, size, lambda: None, lines.append)
        return EarlyThread(_background(work), lines)

    def _early_checked(
        self,
        progress: Progress,
        size: int,
        told: Told = lambda: None,
        found: Callable[[str], None] = lambda _text: None,
    ) -> Early | None:
        """Run the early families, then validate their output at once: None when nothing moved."""
        started = time.monotonic()
        early = self._early(progress, told)
        if early.moved:
            found(self._first_found(early))
        if not early.moved:
            return None
        repaired = time.monotonic() - started
        checking = _background(partial(self._validate, early.progress.files, size))
        self._facts(early.progress.files)
        early.zipped = self._zip_of(early.progress.files)
        early.facts = dict(self.known_facts)
        counted = time.monotonic() - started
        early.after = checking.result()
        done = time.monotonic() - started
        early.seconds = (round(repaired, 2), round(counted, 2), round(done, 2))
        return early

    def _early_fits(self, early: Early, report: dict[str, Any], profile: dict[str, Any]) -> bool:
        """Keep round 1 from the early families only when it lowered the ERRORs the input had.

        Every family that changed a row must answer a code of the input's report.
        """
        after = early.after.data
        self.known_facts.update(early.facts)
        self.zipped[tuple(sorted(early.progress.files.items()))] = early.zipped
        if not all(CODES[name] & set(report["errors"]) for name in early.moved):
            return False
        if _worse(report, after) or _in_scope(after, report) >= _in_scope(report, report):
            return False
        try:
            early.checked = self._check(early.progress.files, _gone(early.progress), profile)
        except InvariantBrokenError:
            return False
        return True

    def _early_round(
        self,
        progress: Progress,
        report: dict[str, Any],
        profile: dict[str, Any],
        size: int,
        early: Early | None,
    ) -> tuple[Progress, dict[str, Any]] | None:
        """Store round 1 from the early families, or load it again when a resumed job had it."""
        if early is not None and not self._early_fits(early, report, profile):
            return None
        if early is None and not (EARLY and self.nodes.done(1, f"early repair({EARLY[0]})")):
            return None
        made = {name: (found, applied) for name, found, applied in early.steps} if early else {}
        current = progress
        for name in EARLY:
            have = made.get(name)
            work = (
                partial(_same, have[0])
                if have
                else partial(self._early_repair, name, current.files)
            )
            found = self.nodes.run(1, f"early repair({name})", work)
            redo = partial(self._apply, current, found, {})
            applied = self.nodes.run(
                1, f"early apply({name})", partial(_same, have[1]) if have else redo
            )
            current = Progress.from_json(applied["progress"])
        check = partial(self._check, current.files, _gone(current), profile)
        self.nodes.run(1, "invariants", partial(_same, early.checked) if early else check)
        again = partial(self._validate, current.files, size)
        after = self.nodes.run(1, "revalidate", partial(_same, early.after) if early else again)
        self.nodes.say("revalidate", f"round 1: {_total(after):,} errors")
        if early is not None:
            repaired, counted, checked = early.seconds
            text = f"families {repaired} s, facts {counted} s, output validated {checked} s"
            self.nodes.say("early", text)
        return current, after

    def _validate(self, files: dict[str, str], size: int) -> NodeOutput:
        limits = self.job.limits or limits_for(size)
        return NodeOutput(asdict(self.check(FeedState(self.blobs, files), limits)))

    def _rounds(
        self,
        progress: Progress,
        before: dict[str, Any],
        profile: dict[str, Any],
        size: int,
        early: Early | None = None,
    ) -> tuple[Progress, dict[str, Any]]:
        """Repair and validate, at most 16 rounds, until the ERRORs in scope stop falling.

        16 is the most supervision steps of the Tiny Recursive Model (arXiv 2510.04871), which
        also stops early once more steps no longer help.
        """
        kept, report = progress, before
        start = 1
        taken = self._early_round(progress, report, profile, size, early)
        if taken is not None:
            if _in_scope(taken[1], report) == 0 or not plan(taken[1]["errors"]):
                return taken
            kept, report, start = taken[0], taken[1], 2
        for number in range(start, MAX_ROUNDS + 1):
            families = plan(report["errors"])
            if not families:
                break
            tried = kept.copy()
            for name in families:
                tried = self._family(number, name, tried, report)
            if tried.files == kept.files:
                kept.decisions, kept.answers = tried.decisions, tried.answers
                break
            check = partial(self._check, tried.files, _gone(tried), profile)
            try:
                self.nodes.run(number, "invariants", check)
            except InvariantBrokenError as exc:
                self.nodes.say("invariants", exc.user_message)
                break
            again = partial(self._validate, tried.files, size)
            after = self.nodes.run(number, "revalidate", again)
            self.nodes.say("revalidate", f"round {number}: {_total(after):,} errors")
            if _worse(report, after):
                kept.decisions = tried.decisions
                break
            falling = _in_scope(after, report) < _in_scope(report, report)
            kept, report = tried, after
            if not falling:
                break
        return kept, report

    def _family(
        self, number: int, name: str, progress: Progress, report: dict[str, Any]
    ) -> Progress:
        """Run one family: computed edits, choices, then both applied to the same rows."""
        found = self.nodes.run(
            number, f"repair({name})", lambda: self._repair(name, progress.files, report)
        )
        progress = progress.copy()
        answers: dict[str, Answer] = {}
        for case in found["cases"]:
            known = progress.answers.get(case["case_id"])
            if known is None:
                known = self._answer(number, case)
                progress.answers[case["case_id"]] = known
            answers[case["case_id"]] = Answer(**known)
        here = {item["notice_code"] for item in [*found["decisions"], *found["cases"]]}
        progress.decisions = [d for d in progress.decisions if d["notice_code"] not in here]
        progress.decisions += found["decisions"]
        for case in found["cases"]:
            answer = answers[case["case_id"]]
            if answer.choice is None:
                progress.decisions.append(decision_for(case, answer))
        done = self.nodes.run(
            number,
            f"apply({name})",
            lambda: self._apply(progress, found, answers),
        )
        return Progress.from_json(done["progress"])

    def _answer(self, number: int, case: dict[str, Any]) -> dict[str, Any]:
        """Ask Claude for one case. Each call is its own node."""

        def work() -> NodeOutput:
            answer, usage = self.chooser.choose(case, self.job.job_id)
            return NodeOutput(asdict(answer), usage=usage)

        done = self.nodes.run(number, f"claude_choose({_short(case['case_id'])})", work)
        if done["note"]:
            self.nodes.say("claude_choose", done["note"])
        return done

    def _repair(
        self, name: str, files: dict[str, str], report: dict[str, Any], *, quiet: bool = False
    ) -> NodeOutput:
        feed = FeedState(self.blobs, files)
        outcome, replaced = detect(name, RepairContext(feed, Report(**report)))
        blob = write_outcome(outcome, self.blobs)
        cases = [case_to_json(case) for case in outcome.cases[:MAX_CASES]]
        late = [case_to_json(case) for case in outcome.cases[MAX_CASES:]]
        limit = Answer(None, "More choices than one job may ask; listed for the agency.")
        decisions = [item.model_dump() for item in outcome.decisions]
        decisions += [decision_for(case, limit) for case in late]
        if not quiet:
            text = f"{len(outcome.changes):,} computed changes, {len(cases)} choices"
            self.nodes.say(f"repair({name})", text)
        data = {
            "outcome": blob,
            "replaced": replaced,
            "cases": cases,
            "decisions": decisions,
        }
        return NodeOutput(data, [blob, *replaced.values()])

    def _apply(
        self, progress: Progress, found: dict[str, Any], answers: dict[str, Answer]
    ) -> NodeOutput:
        base = progress.copy()
        base.files |= found["replaced"]
        done = apply_family(base, self.blobs, found["outcome"], found["cases"], answers)
        blobs = sorted({*done.files.values(), *done.changes})
        return NodeOutput({"progress": done.to_json()}, blobs)

    def _check(self, files: dict[str, str], gone: int, profile: dict[str, Any]) -> NodeOutput:
        facts = self._facts(files)
        before = self._before(profile, files)
        loss = no_loss(before, facts, gone)
        if not loss["pass"]:
            raise InvariantBrokenError(json.dumps(loss))
        return NodeOutput({"I1": loss, "I2": same_service(before, facts, moved=True)})

    def _certify(
        self,
        feed_zip: str,
        progress: Progress,
        reports: tuple[dict[str, Any], dict[str, Any]],
        profile: dict[str, Any],
    ) -> NodeOutput:
        changes = all_changes(progress, self.blobs, self.original)
        before = self._before(profile, progress.files)
        after = before if progress.files == self.original else self._facts(progress.files)
        moved = any(c.field == "service_id" or c.file.startswith("calendar") for c in changes)
        timed = any(c.field in {"arrival_time", "departure_time"} for c in changes)
        checks = {
            "I1_no_loss": no_loss(before, after, _gone(progress)),
            "I2_service_seconds": same_service(before, after, moved=moved or timed),
            **self.nodes.runtime_checks(),
        }
        return certify(
            self.job.job_id,
            self.blobs,
            (feed_zip, progress, self.zipped.get(tuple(sorted(progress.files.items())), "")),
            reports,
            (changes, checks),
        )

    def _explain(self) -> NodeOutput:
        changes_blob = self.delivered["changes.json"]
        groups = change_groups(self.blobs.path(changes_blob))
        if not groups:
            return NodeOutput({"texts": {}})
        texts, usage = self.chooser.explain(groups, self.job.job_id)
        return NodeOutput({"texts": texts}, usage=usage)


def change_groups(path: Path) -> list[dict[str, Any]]:
    """Return one sample per (rule, method, evidence) of a change list, with its count."""
    rules, lines = read_changes(path)
    groups: dict[tuple[int, str], dict[str, Any]] = {}
    for line in lines:
        place = (line["rule"], line["method"])
        if place not in groups:
            rule = rules[line["rule"]]
            groups[place] = {
                "change_id": line["id"],
                "file": line["file"],
                "field": line["field"],
                "old": line["old"][:120],
                "new": line["new"][:120],
                "notice_code": rule["notice_code"],
                "rule_quote": rule["rule_quote"],
                "evidence": line["evidence"],
                "count": 0,
            }
        groups[place]["count"] += 1
    return list(groups.values())[:20]


def _short(case_id: str) -> str:
    return hashlib.sha256(case_id.encode()).hexdigest()[:12]


def _total(report: dict[str, Any]) -> int:
    return sum(report["errors"].values())


def _gone(progress: Progress) -> int:
    return len(progress.dropped.get("stop_times.txt", []))


def _in_scope(report: dict[str, Any], base: dict[str, Any]) -> int:
    """Return the ERRORs of a report among the in-scope codes of the base report."""
    codes = set(base["errors"]) & IN_SCOPE
    return sum(report["errors"].get(code, 0) for code in codes)


def _worse(before: dict[str, Any], after: dict[str, Any]) -> bool:
    """Return True when the in-scope codes that were there before grew in total."""
    return _in_scope(after, before) > _in_scope(before, before)


def _same(output: NodeOutput) -> NodeOutput:
    """Return a node output worked out earlier, so a node stores it as its own."""
    return output


THREADS = sys.platform != "emscripten"
"""False in the browser, where no thread can start: work runs where it is asked for."""


def _background(work: Callable[[], Any]) -> Future[Any]:
    """Run work on a daemon thread and hand its result, or its error, to whoever waits."""
    future: Future[Any] = Future()

    def body() -> None:
        try:
            future.set_result(work())
        except BaseException as exc:  # noqa: BLE001 - passed to the thread that waits
            future.set_exception(exc)

    if THREADS:
        threading.Thread(target=body, daemon=True).start()
    else:
        body()
    return future


class Ahead(Protocol):
    """The early families, started before the first report."""

    def tell(self, codes: frozenset[str]) -> None:
        """Pass the early codes of the input's report."""

    def heard(self, say: Callable[[str], None]) -> None:
        """Pass on the line they sent once their changes were found, if it came."""

    def result(self, say: Callable[[str], None]) -> Early | None:
        """Wait for them and return what they found; pass on their line on the way."""

    def stop(self) -> None:
        """Stop them: the report does not need them."""


@dataclass
class EarlyThread:
    """The early families on a thread, for a check that is not the real validator."""

    future: Future[Early | None]
    lines: list[str]

    def tell(self, codes: frozenset[str]) -> None:
        """The thread runs every family it can."""

    def heard(self, say: Callable[[str], None]) -> None:
        """Pass on the thread's line once."""
        while self.lines:
            text = self.lines.pop(0)
            if text:
                say(text)

    def result(self, say: Callable[[str], None]) -> Early | None:
        """Wait for the thread."""
        found: Early | None = self.future.result()
        self.heard(say)
        return found

    def stop(self) -> None:
        """Leave the thread; it ends by itself."""


class EarlyProcess:
    """The early families in their own process at the lowest priority, so the validator of the
    input keeps the CPU; that process also validates their output. A report without their codes
    stops the process and its validator at once."""

    def __init__(self, root: Path, progress: Progress, size: int) -> None:
        context: Any = multiprocessing.get_context(START)
        self.final: tuple[Early | None] | None = None
        self.pipe, child = context.Pipe(duplex=False)
        inbox, self.outbox = context.Pipe(duplex=False)
        start = {"root": str(root), "files": progress.to_json(), "size": size}
        args = (child, inbox, start | {"checked": set(JAR_CHECKED)})
        self.process = context.Process(target=_early_child, args=args, daemon=True)
        self.process.start()
        child.close()
        inbox.close()

    def tell(self, codes: frozenset[str]) -> None:
        """Send the codes; a process that already ended does not need them."""
        with contextlib.suppress(OSError):
            self.outbox.send(codes)

    def heard(self, say: Callable[[str], None]) -> None:
        """Pass on the process's line if it is waiting; keep its result for result()."""
        while self.final is None and self.pipe.poll():
            self._read(say)

    def _read(self, say: Callable[[str], None]) -> None:
        try:
            kind, value = self.pipe.recv()
        except EOFError:
            self.final = (None,)
            return
        if kind == "found":
            if value:
                say(value)
            return
        self.final = (cast(Early | None, value),)

    def result(self, say: Callable[[str], None]) -> Early | None:
        """Wait for the process. One that died, or is still at work after EARLY_WAIT_S, found
        nothing: the rounds then run the same families on the report, and any error they raise
        is the job's."""
        deadline = time.monotonic() + EARLY_WAIT_S
        while self.final is None:
            if time.monotonic() > deadline:
                self.stop()
                self.final = (None,)
            elif self.pipe.poll(POLL_S):
                self._read(say)
            elif not self.process.is_alive() and not self.pipe.poll():
                self.final = (None,)
        self.process.join()
        return self.final[0]

    def stop(self) -> None:
        """Stop the process and the validator it may have started."""
        with contextlib.suppress(ProcessLookupError, PermissionError):
            getattr(os, "killpg", _nothing)(self.process.pid or 0, getattr(signal, "SIGKILL", 9))
        self.process.kill()
        self.process.join()


def _lowest_priority(thread: int) -> None:
    """Run one thread at nice 19 where threads have their own priority (Linux)."""
    with contextlib.suppress(OSError):
        getattr(os, "setpriority", _nothing)(getattr(os, "PRIO_PROCESS", 0), thread, 19)


def _nothing(*_args: object) -> None:
    """Stands for a call this platform does not have."""


def _early_child(pipe: Connection, inbox: Connection, start: dict[str, Any]) -> None:
    """In the early process: its own process group, lowest priority, then the early families.

    `start` holds the blob folder, the input's files, the zip's size and the JAR files already
    checked by the job's process.
    """
    getattr(os, "setpgrp", _nothing)()
    JAR_CHECKED.update(start.get("checked", ()))
    getattr(os, "nice", _nothing)(19)
    blobs = BlobStore(Path(start["root"]))
    graph = Graph(JobInput("early"), cast(NodeRunner, None), blobs, cast(Chooser, None))
    heard: list[frozenset[str]] = []

    def told() -> frozenset[str] | None:
        if not heard and inbox.poll():
            heard.append(inbox.recv())
        return heard[0] if heard else None

    def found(text: str) -> None:
        pipe.send(("found", text))

    early = graph._early_checked(Progress.from_json(start["files"]), start["size"], told, found)
    pipe.send(("done", early))


def _repeated(source: Path, target: Path, copies: int) -> Path:
    """Write a feed whose trips and stop times are those of `source` repeated `copies` times
    under new trip and block ids: a feed of a real size, only to warm the validator JVM."""
    with zipfile.ZipFile(source) as given, zipfile.ZipFile(target, "w") as made:
        for name in given.namelist():
            lines = given.read(name).decode("utf-8").splitlines()
            if name in {"trips.txt", "stop_times.txt"}:
                header, rows = lines[0], lines[1:]
                lines = [header] + [_renamed(row, n) for n in range(copies) for row in rows]
            made.writestr(name, "\n".join(lines) + "\n")
    return target


def _renamed(row: str, number: int) -> str:
    """Give the trip and block ids of a trips.txt or stop_times.txt row a copy number."""
    return ",".join(
        f"{cell}-{number}" if cell[:1] in {"T", "B"} and cell[1:].isdigit() else cell
        for cell in row.split(",")
    )


def warm(feed_zip: Path) -> None:
    """Start the warm validator JVM and validate a tiny feed in it WARM_ROUNDS times, then run
    the early families once, so the first job after a start does not pay for cold files, a cold
    JVM and first imports. The JVM starts first: the early process inherits its port."""
    warm_jvm.start(jar_path())
    with tempfile.TemporaryDirectory() as work:
        blobs = BlobStore(Path(work))
        feed = FeedState.unpack(feed_zip, blobs)
        larger = _repeated(feed_zip, Path(work) / "larger.zip", WARM_COPIES)
        for _ in range(WARM_ROUNDS):
            run_validator(FeedState.unpack(larger, blobs), limits_for(larger.stat().st_size))
        graph = Graph(JobInput("warm"), cast(NodeRunner, None), blobs, cast(Chooser, None))
        graph._early(Progress(files=feed.files))
        context: Any = multiprocessing.get_context(START)
        started = context.Process(target=_nothing)
        started.start()
        started.join()
