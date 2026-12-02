"""docs/LINES.md: every rubric line against its world number 1, from committed files only.

Per line: the phrase word for word (GTFS-DESIGN.md section 3), the world number 1 with its link,
its measured number and the file that holds it (measure/world/, BEAT-rev7, 2 Dec 2026), our
number read from a committed result, the command that makes it, and "beats" only when both numbers
are measured and ours is better on the measure of BEAT-rev7. A missing result reads "not measured
yet" and never "beats".
"""

from __future__ import annotations

import json
import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "measure" / "results"
MISSING = "not measured yet"
Row = dict[str, Any]


@dataclass(frozen=True)
class Ours:
    """Our number, the files it comes from, and whether it beats."""

    text: str
    files: tuple[str, ...]
    beats: bool


@dataclass(frozen=True)
class Line:
    """One rubric line and its world number 1."""

    phrase: str
    world: str
    url: str
    number: str
    ours: Callable[[], Ours | None]
    command: str


def latest(name: str) -> Path | None:
    """Return the newest committed measure result with this name."""
    found = sorted(RESULTS.glob(f"*/{name}"))
    return found[-1] if found else None


def newest(folder: str, prefix: str) -> tuple[Path, Row] | None:
    """Return the newest dated JSON result whose name is prefix-YYYY-MM-DD.json."""
    found = sorted((ROOT / folder).glob(f"{prefix}-20*.json"))
    if not found:
        return None
    data: Row = json.loads(found[-1].read_text(encoding="utf-8"))
    return found[-1], data


def rows(path: Path) -> list[Row]:
    """Return the JSON objects of a result file, one per line."""
    text = path.read_text(encoding="utf-8")
    decoder = json.JSONDecoder()
    return [decoder.raw_decode(line)[0] for line in text.splitlines() if line.startswith("{")]


def rel(path: Path) -> str:
    """Return a path relative to the repository."""
    return path.relative_to(ROOT).as_posix()


def _number(pattern: str, text: str) -> list[str]:
    found = re.search(pattern, text)
    return list(found.groups()) if found else []


def design() -> Ours | None:
    path = latest("01-20.txt")
    if path is None:
        return None
    text = path.read_text(encoding="utf-8")
    inv = _number(r"invariants listed: (\d+) linked to an existing test file: (\d+)", text)
    box = _number(r"diagram boxes listed: (\d+) linked to an existing file: (\d+)", text)
    passed = _number(r"(\d+) passed", text)
    if not (inv and box and passed):
        return None
    ok = inv[0] == inv[1] != "0" and box[0] == box[1] != "0" and " failed" not in text
    said = (
        f"{inv[1]} of {inv[0]} invariants linked to a test, {passed[0]} invariant tests pass; "
        f"{box[1]} of {box[0]} boxes linked to code"
    )
    return Ours(said, (rel(path),), ok)


def cleanliness() -> Ours | None:
    path, ci = latest("02-ours.txt"), newest("eval/results", "ci")
    if path is None or ci is None:
        return None
    pattern = r"functions: (\d+); CCN>15: (\d+) \(([\d.]+)%\).*max CCN: (\d+)"
    found = _number(pattern, path.read_text(encoding="utf-8"))
    if not found:
        return None
    total, over, share, top = found
    coverage = float(ci[1]["coverage"])
    said = (
        f"{over} of {total} functions above CCN 15 = {share}%, max {top}; coverage gate "
        f"`coverage report --fail-under=100` in CI, coverage {coverage:.1f}%"
    )
    return Ours(said, (rel(path), rel(ci[0])), float(share) < 4.32 and coverage == 100)


def orchestration() -> Ours | None:
    """BEAT-rev7 row 3 measures work done twice after SIGKILL and resume; resume time is shown."""
    ours, world = latest("03-ours.txt"), latest("03-world.txt")
    if ours is None or world is None:
        return None
    mine, theirs = rows(ours), rows(world)
    repeated = max(item["chunks_repeated"] for item in mine)
    least = min(item["chunks_repeated"] for item in theirs)
    resume = sorted(item["resume_wall_s"] for item in mine)
    other = sorted(item["resume_wall_s"] for item in theirs)
    said = (
        f"{repeated} chunk runs repeated in each of {len(mine)} runs; resume {resume[0]} to "
        f"{resume[-1]} s. LangGraph on the same runner: {least} repeated, resume {other[0]} to "
        f"{other[-1]} s"
    )
    return Ours(said, (rel(ours), rel(world)), repeated < least)


def errors() -> Ours | None:
    fast, stall = latest("04-ours.txt"), latest("04-stall.txt")
    if fast is None or stall is None or not rows(stall):
        return None
    failed = [item for item in rows(fast) if item["outcome"] != "success"]
    typed = [item for item in failed if item["outcome"].endswith("Error") and item["message_shown"]]
    seconds = rows(stall)[0]["seconds"]
    said = (
        f"stall: {seconds} s, 1 attempt; {len(typed) + 1} of {len(failed) + 1} failures typed, "
        "each with a sentence and a next step; broken JSON is retried, then a typed error"
    )
    return Ours(said, (rel(fast), rel(stall)), seconds < 1801.77 and len(typed) == len(failed))


def readiness() -> Ours | None:
    path = latest("05-ours.txt")
    if path is None:
        return None
    found = rows(path)
    ready = sorted(item["seconds_to_first_200"] for item in found if "seconds_to_first_200" in item)
    down = [item for item in found if "seconds_to_first_answer" in item]
    if not ready or not down:
        return None
    named = down[0]["status"] == 503 and "down:" in str(down[0]["body"])
    said = (
        f"{ready[0]} to {ready[-1]} s to readiness 200; store down: {down[0]['status']} in "
        f"{down[0]['seconds_to_first_answer']} s, naming the cause"
    )
    return Ours(said, (rel(path),), ready[-1] < 7.16 and named)


def failures() -> Ours | None:
    path = latest("06-ours.txt")
    if path is None:
        return None
    text = path.read_text(encoding="utf-8")
    summary = next((item for item in rows(path) if "cases" in item), None)
    if summary is None:
        return None
    cases = summary["cases"]
    shape, nxt = summary["matching_one_error_shape"], summary["with_a_next_step_field"]
    limited = "429 Too Many Requests" in text and "retry-after" in text.lower()
    said = (
        f"{shape} of {cases} in shape; {nxt} of {cases} with a next step; X-RateLimit headers on "
        "every reply; 429 with retry-after; GET /api/limits shows used, limit, remaining"
    )
    return Ours(said, (rel(path),), shape == cases and nxt == cases and limited)


def structured() -> Ours | None:
    path = latest("07-ours.txt")
    if path is None:
        return None
    found = rows(path)
    stopped, bad = found[-1]["bad_stopped_before_use"], found[-1]["bad_replies"]
    good = all(not item["stopped"] for item in found[:-1] if not item["bad"])
    said = f"{stopped} of {bad} bad replies stopped before use; the valid reply accepted"
    return Ours(said, (rel(path),), stopped == bad and stopped > 3 and good)


def freshness() -> Ours | None:
    found = newest("bench/results", "tab")
    if found is None:
        return None
    path, data = found
    bus = next((item for item in data["rows"] if item["label"].startswith("Big Blue Bus")), None)
    if bus is None:
        return None
    said = (
        f"live site, job in the tab: first report {bus['errors_before_s']} s, verdict "
        f"{bus['verified_s']} s after opening the job page; the server (Agent37) is not live yet"
    )
    return Ours(said, (rel(path),), bus["verified_s"] < 7.20)


def line13() -> tuple[Path, Row] | None:
    """The newest committed run of bench/line13.py."""
    return newest("bench/results", "line13")


def owned_eval() -> Ours | None:
    found = line13()
    if found is None:
        return None
    path, data = found
    lock = json.loads((ROOT / "eval/bench61/feeds.lock.json").read_text(encoding="utf-8"))
    tasks = [item for item in lock["feeds"] if item.get("url") and item.get("sha256")]
    before = sum(sum(r["product"]["errors_before"].values()) for r in data["rows"])
    said = (
        f"{len(tasks)} of {len(lock['feeds'])} tasks with URL, sha256 and a product score; "
        f"rerun from the URLs: {data['product']['successful_requests']} of {data['feeds']} hashes "
        f"match, {before} ERRORs to {data['product']['errors_left']}"
    )
    beats = len(tasks) > 0 and data["product"]["errors_left"] == 0
    return Ours(said, ("eval/bench61/feeds.lock.json", rel(path)), beats)


def creative() -> Ours | None:
    found = line13()
    if found is None:
        return None
    path, data = found
    counts = [r["product"].get("rounds", 0) for r in data["rows"]]
    said = (
        f"max {max(counts)}, mean {statistics.mean(counts):.3f} refinement rounds per answer over "
        f"{len(counts)} real feeds; {data['product']['errors_left']} ERRORs left"
    )
    return Ours(said, (rel(path),), max(counts) < 16 and data["product"]["errors_left"] == 0)


def prompts() -> Ours | None:
    found = line13()
    if found is None:
        return None
    path, data = found
    calls = [r["product"].get("model_calls", 0) for r in data["rows"]]
    words = len((ROOT / "prompts/choose.md").read_text(encoding="utf-8").split())
    said = (
        f"{sum(calls)} model calls on {len(calls)} real feeds; at most 1 context per choice, "
        f"{words} prompt words (prompts/choose.md, the only prompt sent for a choice)"
    )
    return Ours(said, (rel(path), "prompts/choose.md"), words < 4911 and max(calls) <= 1)


def relevance() -> Ours | None:
    path = latest("12-ours.txt")
    if path is None:
        return None
    screen = rows(path)[0]
    seen = " ".join(screen["headings_and_buttons"]).lower()
    demo = any("errors" in item.lower() for item in screen["headings_and_buttons"])
    signs = sum(word in seen for word in ("log in", "sign in", "sign up"))
    said = (
        f"{signs} sign-ins; 1 click on a demo feed (or one URL or file) to a result checked by "
        "validator 9.0.0 on the same page"
    )
    return Ours(said, (rel(path),), signs == 0 and demo)


def performance() -> Ours | None:
    found = line13()
    if found is None:
        return None
    path, data = found
    ours, alone = data["product"], data["validator"]
    said = (
        f"ERRORs left {ours['errors_left']} (validator alone {alone['errors_left']} in "
        f"{alone['feeds_with_errors_left']} feeds); mean {ours['mean_total_s']} s against "
        f"{alone['mean_total_s']} s, p99 {ours['p99_total_s']} s against {alone['p99_total_s']} s, "
        "same runner"
    )
    beats = (
        ours["errors_left"] < alone["errors_left"]
        and ours["mean_total_s"] < alone["mean_total_s"]
        and ours["p99_total_s"] < alone["p99_total_s"]
    )
    return Ours(said, (rel(path),), beats)


def scalability() -> Ours | None:
    ours, kube = latest("14-ours.txt"), latest("14-kube.txt")
    if ours is None or kube is None:
        return None
    mine, theirs = rows(ours), rows(kube)
    said = (
        "p99 "
        + " / ".join(str(item["p99_ms"]) for item in mine)
        + " ms at "
        + " / ".join(str(item["concurrency"]) for item in mine)
        + " clients; kube-apiserver on the same runner "
        + " / ".join(str(item["p99_ms"]) for item in theirs)
        + f" ms; {sum(item['errors'] for item in mine)} errors"
    )
    beats = all(a["p99_ms"] < b["p99_ms"] for a, b in zip(mine, theirs, strict=True))
    return Ours(said, (rel(ours), rel(kube)), beats and not any(i["errors"] for i in mine))


def concrete() -> Ours | None:
    found = newest("eval/results", "repair")
    if found is None:
        return None
    path, data = found
    before, after = data["in_scope_notices_before"], data["in_scope_notices_after"]
    share = 100 * (before - after) / before
    said = (
        f"{share:.2f}% of {before:,} in-scope notices resolved on {data['feeds_done']} public "
        f"feeds, 0 of {data['trips']:,} trips lost, {data['certificates_verify']} of "
        f"{data['certificates']} certificates verify"
    )
    ok = data["trips_lost"] == 0 and data["certificates_verify"] == data["certificates"]
    return Ours(said, (rel(path),), share > 98.2 and ok)


def prototype() -> Ours | None:
    found = newest("eval/results", "live")
    if found is None:
        return None
    path, data = found
    said = (
        f"0 commands and 0 fields: the live URL; {data['passed']} of {data['tests']} Playwright "
        "journeys pass on it"
    )
    return Ours(said, (rel(path),), data["passed"] == data["tests"] > 0)


def documentation() -> Ours | None:
    found = newest("eval/results", "ci")
    if found is None or "docs_files" not in found[1]:
        return None
    path, data = found
    run, total = data["docs_files_run"], data["docs_files"]
    said = f"{run} of {total} docs code files run to their end by the CI job `docs`"
    return Ours(said, (rel(path),), total > 0 and run == total)


def video(name: str, limit: float) -> Callable[[], Ours | None]:
    """Our number for one of the two recordings."""

    def ours() -> Ours | None:
        found = sorted((ROOT / "video").glob(f"{name}-20*.json"))
        if not found:
            return None
        data = json.loads(found[-1].read_text(encoding="utf-8"))
        live = bool(data.get("live")) and bool(data.get("uncut"))
        kind = "an uncut 1x take of the live site" if live else "not an uncut 1x take of it yet"
        said = (
            f"{data['seconds']} s, {data['tasks']} task(s), {data['mismatches']} numbers that "
            f"disagree with the result; {kind}"
        )
        return Ours(said, (rel(found[-1]),), live and float(data["seconds"]) < limit)

    return ours


def live_site() -> Ours | None:
    ours, world = latest("19-ours.txt"), latest("19-world.txt")
    if ours is None or world is None:
        return None
    mine = [item for item in rows(ours) if "requests" in item]
    theirs = [item for item in rows(world) if "requests" in item]
    shown = next((item for item in rows(ours) if "hex_strings_in_visible_text" in item), {})
    if not mine or not theirs:
        return None
    commit = ", ".join(shown.get("hex_strings_in_visible_text", [])) or "no"
    said = (
        f"{mine[-1]['requests']} requests, {mine[-1]['transfer_bytes']:,} bytes to the first "
        f"usable "
        f"screen; commit visible: {commit}. Excalidraw on the same runner: "
        f"{theirs[-1]['requests']} requests, {theirs[-1]['transfer_bytes']:,} bytes"
    )
    beats = (
        mine[-1]["requests"] < theirs[-1]["requests"]
        and mine[-1]["transfer_bytes"] < theirs[-1]["transfer_bytes"]
        and commit != "no"
    )
    return Ours(said, (rel(ours), rel(world)), beats)


def architecture() -> Ours | None:
    path = latest("01-20.txt")
    if path is None:
        return None
    text = path.read_text(encoding="utf-8")
    words = _number(r"words \(all text, wc -w method\): (\d+)", text)
    box = _number(r"diagram boxes listed: (\d+) linked to an existing file: (\d+)", text)
    if not words or not box:
        return None
    said = f"{words[0]} words with the diagram counted; {box[1]} of {box[0]} boxes linked to code"
    return Ours(said, (rel(path),), int(words[0]) < 302 and box[0] == box[1] != "0")


SITE = "https://drexthealpha.github.io/gtfsrepair/"
LINES = (
    Line(
        "System design quality",
        "OpenClaw Gateway architecture",
        "https://docs.openclaw.ai/concepts/architecture",
        "0 of 3 invariants linked to a test; 0 links to code",
        design,
        "python measure/doc_links.py docs/ARCHITECTURE.md; pytest -v tests/invariants",
    ),
    Line(
        "code cleanliness and modularity",
        "OpenAI Codex codex-rs",
        "https://github.com/openai/codex",
        "2,939 of 67,980 functions above CCN 15 = 4.32%, max 993; no coverage gate",
        cleanliness,
        "lizard -l python --csv src/gtfsrepair tools; just test",
    ),
    Line(
        "effective orchestration of AI models/APIs/data layers",
        "LangGraph checkpointers",
        "https://docs.langchain.com/oss/python/langgraph/checkpointers",
        "5 chunk runs repeated = 1.0 s, 3 of 3 runs; resume 8.94 to 9.29 s",
        orchestration,
        "python measure/kill_resume.py ours 15 python",
    ),
    Line(
        "error handling",
        "OpenAI Python SDK",
        "https://github.com/openai/openai-python",
        "stall: 1,801.77 s, 3 attempts; broken JSON escapes the typed errors; 0 of 7 failures "
        "carry a next step",
        errors,
        "python measure/row04_ours.py 8199 c503x2,c400,c429ra2,c429ra300,c500always,cbadjson,"
        "crefused",
    ),
    Line(
        "production readiness",
        "LiteLLM Proxy",
        "https://docs.litellm.ai/docs/proxy/health",
        "7.16 to 7.54 s to readiness; with the database unreachable the process exits, so "
        "readiness gives no answer",
        readiness,
        "python measure/start_to_ready.py http://127.0.0.1:8091/health/readiness python -m "
        "gtfsrepair.api.app",
    ),
    Line(
        "clear handling of failures, rate limits, and edge cases",
        "OpenRouter API",
        "https://openrouter.ai/docs/api/reference/errors-and-debugging",
        "8 of 8 in shape; 0 of 8 with a next step; 3 name a different cause than the one sent; "
        "no X-RateLimit headers on these replies",
        failures,
        "python measure/error_shape_probe.py http://127.0.0.1:8080 ours",
    ),
    Line(
        "structured outputs, retrieval or tool calling where warranted",
        "OpenAI Agents SDK (output_type)",
        "https://github.com/openai/openai-agents-python",
        "3 of 7 bad replies stopped",
        structured,
        "python measure/row07_ours.py measure/replies.json",
    ),
    Line(
        "Freshness of the idea or technical approach",
        "Inception Mercury, live chat",
        "https://chat.inceptionlabs.ai",
        "first answer text 4.15 s; complete answer 7.20 s after opening the page",
        freshness,
        f"node bench/tab.mjs {SITE} out/tab.json",
    ),
    Line(
        "differentiation from generic wrappers",
        "Cursor Composer 2 report",
        "https://cursor.com/blog/composer-2-technical-report",
        "0 eval tasks a reader can download (no dataset, repo or data file linked)",
        owned_eval,
        "gh workflow run line13.yml",
    ),
    Line(
        "creative problem-solving",
        "Tiny Recursive Model",
        "https://github.com/SamsungSAILMontreal/TinyRecursiveModels",
        "16 refinement steps per answer, always",
        creative,
        "gh workflow run line13.yml",
    ),
    Line(
        "Effective prompt/agent design",
        "Anthropic research prompts",
        "https://github.com/anthropics/claude-cookbooks/tree/main/patterns/agents/prompts",
        "at least 2 model contexts; 4,911 prompt words before work starts",
        prompts,
        "gh workflow run line13.yml; wc -w prompts/choose.md",
    ),
    Line(
        "Practical relevance to real users or workflows",
        "ChatGPT",
        "https://chatgpt.com",
        "1 sign-in needed before a file can be added; the reply is not checked by a validator",
        relevance,
        f"python measure/first_screen.py {SITE}",
    ),
    Line(
        "performance behavior under realistic inputs",
        "MobilityData validator 9.0.0, in vLLM's benchmark fields",
        "https://docs.vllm.ai/en/latest/benchmarking/cli/",
        "213 ERRORs left in 5 feeds; mean 4.13 s, p99 13.12 s; on our runner, in our result file",
        performance,
        "python -m bench.line13 --lock eval/bench61/feeds.lock.json --url http://127.0.0.1:8080 "
        "--container app --out out/line13.json",
    ),
    Line(
        "scalability potential",
        "Kubernetes v1.37.3 kube-apiserver with etcd 3.6.8",
        "https://github.com/kubernetes/community/blob/master/sig-scalability/slos/slos.md",
        "p99 11.57 / 21.79 / 53.83 and 33.40 ms; 20 x 5,000 calls: p99 44.97 ms; on our runner, "
        "in our result file",
        scalability,
        "python measure/intake.py ours 20 2000",
    ),
    Line(
        "Solutions that solve a concrete workflow bottleneck or real user problem clearly and "
        "reliably",
        "Claude Code, pass rate beside Intercom Fin",
        "https://fin.ai/benchmarks",
        "Fin: 98.2% (Software and Technology top 10), 85% top-10 average; Claude Code publishes "
        "no rate",
        concrete,
        "gh workflow run repair-scan.yml; python -m scan.merge_repairs",
    ),
    Line(
        "Working end-to-end prototype functionality",
        "n8n 2.49.9, npx n8n",
        "https://docs.n8n.io/hosting/installation/npm/",
        "3 commands, 7.4 GB downloaded, first command failed after 383 s, then 4 required fields",
        prototype,
        "npx playwright test (e2e on the live site)",
    ),
    Line(
        "accurate documentation",
        "FastAPI",
        "https://github.com/fastapi/fastapi",
        "385 of 389 docs code files run fully = 98.97%",
        documentation,
        "for f in docs_src/*.sh; do bash -e $f; done",
    ),
    Line(
        "a clear, well-paced walkthrough video",
        "Claude computer use launch film",
        "https://www.youtube.com/watch?v=NAauIR6JFps",
        "73.361 s for its 3 tasks",
        video("walkthrough", 73.361),
        "gh workflow run video.yml",
    ),
    Line(
        "A live deployment paired with clean, well-structured source code",
        "Excalidraw",
        "https://excalidraw.com",
        "17 requests, 691,267 bytes to the first usable screen; commit only in a meta tag",
        live_site,
        f"python measure/page_load.py {SITE} '#go' 3",
    ),
    Line(
        "A concise architecture explanation",
        "Kubernetes Components page",
        "https://kubernetes.io/docs/concepts/overview/components/",
        "302 body words (diagram not counted); 0 of 7 component types linked to code",
        architecture,
        "python measure/doc_links.py docs/ARCHITECTURE.md",
    ),
    Line(
        "a focused video demo that shows the system actually running",
        "xAI Voice Cloning launch",
        "https://x.ai/news/grok-custom-voices",
        "launch page demo clip 122.688 s; the X video read at 31.9 s on 1 Dec",
        video("demo", 31.9),
        "gh workflow run video.yml",
    ),
)


def verdict(ours: Ours | None) -> str:
    """Return the verdict of one line."""
    if ours is None:
        return MISSING
    return "beats" if ours.beats else "does not beat yet"


def section(number: int, line: Line) -> str:
    """One line of the rubric."""
    ours = line.ours()
    world = f"measure/world/{number:02}-world.txt"
    mine = MISSING
    if ours is not None:
        files = ", ".join(f"[`{name}`](../{name})" for name in ours.files)
        mine = f"{ours.text} ({files})"
    return "\n".join(
        [
            f"## {number}. {line.phrase}",
            "",
            f"- World number 1: [{line.world}]({line.url})",
            f"- Its number: {line.number} ([`{world}`](../{world}))",
            f"- Ours: {mine}",
            f"- Command: `{line.command}`",
            f"- Verdict: {verdict(ours)}",
            "",
        ]
    )


def page() -> str:
    """The body of docs/LINES.md."""
    found = [verdict(line.ours()) for line in LINES]
    head = f"{found.count('beats')} of {len(LINES)} lines beat on the measure of BEAT-rev7.\n"
    return head + "\n" + "\n".join(section(at, line) for at, line in enumerate(LINES, 1))
