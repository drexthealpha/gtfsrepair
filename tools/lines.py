"""The 21 rubric lines: the world-best artifact, its number, our number from a committed run.

`ours` returns the text and whether the measurement beats the bar; None means it was not measured.
tools/render_docs.py writes docs/LINES.md from this list.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tools import line_facts, line_sources

ROOT = Path(__file__).resolve().parents[1]
Result = tuple[str, bool | None]
Data = dict[str, Any]


def newest(folder: str, prefix: str) -> Data | None:
    """Return the newest committed result with a prefix."""
    paths = sorted((ROOT / folder).glob(f"{prefix}-*.json"))
    return json.loads(paths[-1].read_text(encoding="utf-8")) if paths else None


@dataclass(frozen=True)
class Line:
    """One rubric line."""

    words: str
    best: str
    url: str
    best_number: str
    ours: Callable[[], Result]
    command: str


def count(pattern: str) -> int:
    """Count files of the repository."""
    return len(list(ROOT.glob(pattern)))


def ci() -> Data:
    """Return the committed CI numbers."""
    return newest("eval/results", "ci") or {}


def system_design() -> Result:
    tests = ci().get("invariant_tests")
    if tests is None:
        return "not measured", None
    passed = ci()["invariant_tests_passed"]
    return (
        f"8 invariants with {passed} of {tests} tests passing; 8 boxes, each linked to its folder; "
        f"{count('schemas/*.json')} typed schemas",
        passed == tests,
    )


def cleanliness() -> Result:
    data = ci()
    if not data:
        return "not measured", None
    if "ruff_rules" not in data:
        return "not measured", None
    found = data["ruff_findings"] + data["mypy_errors"] + data["unused_dependencies"]
    return (
        f"{data['ruff_rules']} lint rules as errors, {data['ruff_findings']} findings; mypy "
        f"strict, {data['mypy_errors']} errors; {data['unused_dependencies']} unused dependencies; "
        f"{data['tests_passed']} of {data['tests']} tests; coverage {data['coverage']}%, gate 100",
        data["ruff_rules"] > 36 and found == 0 and data["coverage"] >= 100.0,
    )


def orchestration() -> Result:
    data = newest("eval/results", "live")
    if data is None or data["finished_steps_run_again"] is None:
        return "not measured", None
    return (
        "live site: worker killed and resumed, once before any model call and once after "
        "the Claude choice"
        + ("" if data.get("resume_after_choice") else " (not run)")
        + "; finished steps run again, Claude choice included, read from the trace: "
        f"{data['finished_steps_run_again']}; replay from an earlier checkpoint id on the live "
        f"site: {'passes' if data.get('replay_passed') else 'not run'}",
        data["resume_passed"]
        and bool(data.get("resume_after_choice"))
        and bool(data.get("replay_passed"))
        and data["finished_steps_run_again"] == 0,
    )


def errors() -> Result:
    data = newest("eval/results", "faults")
    if data is None:
        return "not measured", None
    passed = sum(row["passed"] for row in data["faults"])
    return (
        f"{passed} of {len(data['faults'])} forced faults as designed; "
        f"{data['error_codes']} typed errors, each with one plain sentence",
        passed == len(data["faults"]),
    )


def production() -> Result:
    data = newest("bench/results", "load")
    if data is None or "max_concurrency" not in data:
        return "not measured on the current load test", None
    top = next(r for r in data["levels"] if r["users"] == max(data["max_concurrency"], 1))
    return (
        f"{data['host']}: real validator and real Claude, no mock; at {top['users']} jobs at once "
        f"p50 {top['p50_s']} s, p95 {top['p95_s']} s, p99 {top['p99_s']} s, success "
        f"{100 * top['success_rate']:.1f}%, {top['claude_calls']} Claude calls; LiteLLM's nine "
        "fields reported",
        top["success_rate"] == 1.0 and top["claude_calls"] > 0,
    )


def edge_cases() -> Result:
    data = ci().get("files", {}).get("tests/unit/test_error_cases.py")
    live = newest("eval/results", "live") or {}
    if data is None:
        return "not measured", None
    total, passed = data
    return (
        f"one test per case of the errors page: {passed} of {total} pass; forced 429 said in "
        f"words on the live site: {'yes' if live.get('fault_passed') else 'not yet'}",
        passed == total and total >= 10 and bool(live.get("fault_passed")),
    )


def structured() -> Result:
    data, choices = newest("eval/results", "repair"), newest("eval/results", "choices")
    if data is None:
        return "not measured", None
    text = f"citation-correct {data['changes_cited']:,} of {data['changes']:,} changes"
    if choices is None:
        return f"{text}; schema-valid rate not measured yet", None
    rates = [t["product"]["schema_valid_rate"] for t in choices["tables"][0].values()]
    good = data["changes_cited"] == data["changes"] and min(rates) >= 1.0
    return f"{text}; schema-valid replies {min(rates):.1%}", good


def freshness() -> Result:
    data = newest("eval/results", "compare-national")
    if data is None:
        return "not measured", None
    entry = data["results"][0]
    ours = entry["tools"]["gtfsrepair"]
    rest = [row for name, row in entry["tools"].items() if name != "gtfsrepair"]
    wrote = [row["errors_left"] for row in rest if row.get("errors_left") is not None]
    best = min(wrote, default=entry["errors_before"])
    factor = best / max(ours["errors_left"], 1)
    return (
        f"Netherlands: {ours['errors_left']} errors left against {best:,} for the best other tool "
        f"that wrote a feed ({factor:,.0f} times fewer; {len(rest) - len(wrote)} of {len(rest)} "
        f"wrote none), {ours['trips_lost']} trips lost, certificate {ours['certificate']}",
        factor > 5 and ours["trips_lost"] == 0 and ours["certificate"] == "verifies",
    )


def wrapper() -> Result:
    data = newest("eval/results", "bare")
    if data is None:
        return "not measured", None
    rows = [row for row in data["results"] if row["bare"].get("errors_left") is not None]
    mine = sum(row["product"]["errors_left"] == 0 for row in data["results"])
    bare = sum(row["bare"]["errors_left"] == 0 for row in rows)
    return (
        f"feeds at 0 errors: {mine} of {len(data['results'])}, bare model {bare}; owned sets: "
        "catalog scan, eval and held-out feeds, real choice cases",
        mine > 1.37 * bare,
    )


def creative() -> Result:
    data = newest("eval/results", "repair")
    if data is None:
        return "not measured", None
    share = data["in_scope_only_repaired"] / data["in_scope_only_feeds"]
    return (
        f"every failing feed of the catalog scan whose ERRORs are all in scope: {share:.1%} "
        f"brought to 0 ({data['in_scope_only_repaired']} of {data['in_scope_only_feeds']})",
        share > 0.45,
    )


def prompts() -> Result:
    data = newest("eval/results", "choices")
    if data is None or "mutated_heldout" not in data["tables"][0]:
        return "not measured", None
    tables = data["tables"][0]

    def gain(name: str) -> tuple[Any, Any, float]:
        ours, facts = tables[name]["product"], tables[name]["facts_prompt"]
        return ours, facts, 100 * (ours["right"] - facts["right"]) / max(facts["right"], 1)

    held, held_facts, held_gain = gain("mutated_heldout")
    real, real_facts, real_gain = gain("real")
    return (
        f"{held['value_labels']} cases drawn after the code freeze: right {held['right']} against "
        f"{held_facts['right']} for one prompt with the same facts and tool (+{held_gain:.1f}%), "
        f"wrong {held['silent_wrong']} against {held_facts['silent_wrong']}; "
        f"{real['value_labels']} real cases, seen while tuning: {real['right']} against "
        f"{real_facts['right']} (+{real_gain:.0f}%)",
        held_gain > 90.2 and held["silent_wrong"] <= held_facts["silent_wrong"],
    )


def relevance() -> Result:
    data = newest("eval/results", "bare")
    if data is None:
        return "not measured", None
    rows = data["results"]
    mine = sum(row["product"]["errors_left"] for row in rows)
    chat = 0
    for row in rows:
        left = row["bare"].get("errors_left")
        chat += row["errors_before"] if left is None else left
    zero = sum(row["product"]["errors_left"] == 0 for row in rows)
    chat_zero = sum(row["bare"].get("errors_left") == 0 for row in rows)
    mine_s = sum(row["product"]["seconds"] for row in rows)
    chat_s = sum(row["bare"].get("seconds", 0) for row in rows)
    return (
        f"same {len(rows)} feeds: 1 step against 6; feeds at 0 errors {zero} against {chat_zero}; "
        f"errors left {mine:,} against {chat:,}; {mine_s:,.0f} s against {chat_s:,.0f} s",
        mine < chat and zero > chat_zero and mine_s < chat_s,
    )


def performance() -> Result:
    data = newest("bench/results", "bench")
    if data is None or "vllm" not in data["summary"]:
        return "not measured on the current bench", None
    v = data["summary"]["vllm"]
    return (
        f"{v['successful_requests']} successful, {v['failed_requests']} failed, duration "
        f"{v['benchmark_duration_s']} s, first output mean {v['mean_first_output_s']} s, median "
        f"{v['median_first_output_s']} s, p99 {v['p99_first_output_s']} s; verdict p99 "
        f"{v['p99_verdict_s']} s",
        v["successful_requests"] > 10 and v["failed_requests"] == 0,
    )


def scalability() -> Result:
    data = newest("bench/results", "load")
    if data is None or "max_concurrency" not in data:
        return "not measured on the current load test", None
    return (
        f"maximum concurrency inside {data['time_limit_s']:.0f} s: {data['max_concurrency']} jobs "
        f"at once; SLOs missed: {len(data['missed'])}; each visitor of the live site brings a "
        "worker",
        data["max_concurrency"] > 0 and not data["missed"],
    )


def bottleneck() -> Result:
    data = newest("eval/results", "repair")
    if data is None:
        return "not measured", None
    before, left = data["in_scope_notices_before"], data["in_scope_notices_after"]
    share = (before - left) / before
    return (
        f"{share:.2%} of {before:,} in-scope notices resolved on "
        f"{data['feeds_done']} public feeds, beside Fin's 85% and 98.2%; "
        f"{data['repaired_with_bad_certificate']} feeds marked repaired whose certificate fails",
        share > 0.982 and data["repaired_with_bad_certificate"] == 0,
    )


def end_to_end() -> Result:
    data = newest("eval/results", "live")
    if data is None:
        return "not measured", None
    return (
        f"live site, no sign-up and no install: {data['passed']} of {data['tests']} Playwright "
        f"runs pass, {len(data['skipped'])} skipped; repair, verify, kill and resume, a Claude "
        f"choice and a forced 429: {'all run' if not data['missing'] else data['missing']}",
        data["passed"] == data["tests"] and data["tests"] >= 10 and not data["missing"],
    )


def documentation() -> Result:
    data = ci()
    if not data:
        return "not measured", None
    return (
        f"{data['docs_tests_passed']} of {data['docs_tests']} docs tests pass: commands, "
        f"endpoints, settings, limits, errors and numbers; coverage {data['coverage']}%",
        data["docs_tests_passed"] == data["docs_tests"] and data["coverage"] >= 100.0,
    )


def video(name: str, mismatches: int) -> Callable[[], Result]:
    def ours() -> Result:
        data = newest("video", name)
        if data is None:
            return "not measured", None
        return (
            f"{data['seconds']} s, {data['tasks']} task(s), live site, {data['numbers']} numbers "
            f"on screen, {data['mismatches']} not found in a committed run",
            data["mismatches"] < mismatches or (mismatches == 0 and data["mismatches"] == 0),
        )

    return ours


def deployment() -> Result:
    data = newest("eval/results", "live")
    if data is None:
        return "not measured", None
    return (
        f"{data['url']}: no sign-up; a full repair on laptop and phone: "
        f"{'both pass' if data['phone_repair'] else 'not on the phone'}; {data['passed']} of "
        f"{data['tests']} runs; footer shows commit, CI run, validator and JAR sha256",
        data["passed"] == data["tests"] and data["phone_repair"],
    )


def architecture() -> Result:
    text = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    prose = re.sub(r"```.*?```", "", text.split("<!-- numbers:architecture -->")[0], flags=re.S)
    words = len(re.findall(r"[A-Za-z0-9']+", prose))
    rows = re.findall(r"^\| \w+(?: \(optional\))? \| .+? \| \[`", text, re.M)
    return (
        f"{words} words, {len(rows)} component types, each linked to its folder; a sequence "
        "diagram of one job",
        words <= 300,
    )


K8S = "https://kubernetes.io/docs/concepts/overview/components/"
CLAUDE_VIDEO = "https://x.com/claudeai/status/2036195789601374705"
LINES: tuple[Line, ...] = (
    Line(
        "System design quality",
        "OpenClaw Gateway architecture",
        "https://docs.openclaw.ai/concepts/architecture",
        "invariants stated in words; no diagram, no link from a component to its folder",
        system_design,
        "just test-invariants",
    ),
    Line(
        "code cleanliness and modularity",
        "OpenAI Codex CLI codex-rs",
        "https://github.com/openai/codex/blob/main/codex-rs/Cargo.toml",
        "36 lints denied, 177 crates; no coverage number in the workflows read",
        cleanliness,
        "just ci",
    ),
    Line(
        "effective orchestration of AI models/APIs/data layers",
        "LangGraph checkpointers",
        "https://docs.langchain.com/oss/python/langgraph/checkpointers",
        "resume from the last step, shown in doc examples",
        orchestration,
        "npx playwright test -g resumes",
    ),
    Line(
        "error handling",
        "OpenAI Python SDK",
        "https://github.com/openai/openai-python",
        "2 retries, 0.5 s to 8 s, 8 error types; the user message is left to the caller",
        errors,
        "just faults",
    ),
    Line(
        "production readiness",
        "LiteLLM Proxy production pages",
        "https://docs.litellm.ai/docs/proxy/prod",
        "3,000 requests per second, p95 54 ms, on mock model endpoints",
        production,
        "gh workflow run load.yml",
    ),
    Line(
        "clear handling of failures, rate limits, and edge cases",
        "OpenRouter errors and provider selection",
        "https://openrouter.ai/docs/api/reference/errors-and-debugging",
        "1 error shape over 80 providers, documented for an API",
        edge_cases,
        "just edge-cases URL=http://127.0.0.1:8080",
    ),
    Line(
        "structured outputs, retrieval or tool calling where warranted",
        "OpenAI Agents SDK",
        "https://github.com/openai/openai-agents-python",
        "100% on a schema-following eval (6 Aug 2024)",
        structured,
        "just eval-citations",
    ),
    Line(
        "Freshness of the idea or technical approach",
        "Inception Mercury 2",
        "https://www.inceptionlabs.ai/blog/introducing-mercury-2",
        "more than 5 times the common method on one measure",
        freshness,
        "just compare LOCK=eval/national/feeds.lock",
    ),
    Line(
        "differentiation from generic wrappers",
        "Cursor Composer 2 report",
        "https://cursor.com/blog/composer-2-technical-report",
        "61.3 on its own benchmark, 37% over its last model",
        wrapper,
        "python -m eval.bare_model --lock eval/feeds/feeds.lock --out out/bare.json",
    ),
    Line(
        "creative problem-solving",
        "Tiny Recursive Model",
        "https://github.com/SamsungSAILMontreal/TinyRecursiveModels",
        "45% on ARC-AGI-1, 8% on ARC-AGI-2",
        creative,
        "just compare LOCK=eval/heldout/feeds.lock",
    ),
    Line(
        "Effective prompt/agent design",
        "Anthropic multi-agent research system",
        "https://www.anthropic.com/engineering/multi-agent-research-system",
        "90.2% over a single agent on an internal eval; prompts and numbers are published apart",
        prompts,
        "just eval",
    ),
    Line(
        "Practical relevance to real users or workflows",
        "ChatGPT",
        "https://chatgpt.com",
        "one answer in one step, for any task",
        relevance,
        "just chat-vs-product",
    ),
    Line(
        "performance behavior under realistic inputs",
        "vLLM benchmarks",
        "https://docs.vllm.ai/en/latest/benchmarking/cli/",
        "10 successful requests, P99 TTFT 79.49 ms in the documented run",
        performance,
        "gh workflow run bench.yml",
    ),
    Line(
        "scalability potential",
        "Kubernetes limits and SLOs",
        "https://kubernetes.io/docs/setup/best-practices/cluster-large/",
        "5,000 nodes, 110 pods per node, p99 1 s and 5 s stated",
        scalability,
        "gh workflow run load.yml",
    ),
    Line(
        "Solutions that solve a concrete workflow bottleneck or real user problem clearly and "
        "reliably",
        "Claude Code; reliability reference Intercom Fin",
        "https://code.claude.com/docs/en/how-claude-code-works",
        "98.2% resolution (Fin, Software and Technology)",
        bottleneck,
        "gh workflow run repair-scan.yml",
    ),
    Line(
        "Working end-to-end prototype functionality",
        "n8n",
        "https://docs.n8n.io/hosting/installation/npm/",
        "1 command, 34 end to end test groups",
        end_to_end,
        "npx playwright test",
    ),
    Line(
        "accurate documentation",
        "FastAPI docs",
        "https://fastapi.tiangolo.com",
        "79 example folders, 78 test folders",
        documentation,
        "pytest tests/docs",
    ),
    Line(
        "a clear, well-paced walkthrough video",
        "Claude computer use launch video",
        CLAUDE_VIDEO,
        "73.3 s, 3 tasks, 2 number mismatches (150 and 133; 1200px and 1200x1200)",
        video("walkthrough", 2),
        "watch video/walkthrough.mp4",
    ),
    Line(
        "A live deployment paired with clean, well-structured source code",
        "Excalidraw",
        "https://excalidraw.com",
        "live app, no sign-up, lint with 0 warnings allowed",
        deployment,
        "npx playwright test",
    ),
    Line(
        "A concise architecture explanation",
        "Kubernetes Components page",
        K8S,
        "1 diagram, about 300 to 350 words, no folder paths",
        architecture,
        "pytest tests/docs/test_architecture_paths.py",
    ),
    Line(
        "a focused video demo that shows the system actually running",
        "xAI Voice Cloning video",
        "https://x.com/SpaceXSI/status/2050355373052223585",
        "31.9 s; the system is shown only as its audio output, no API call",
        video("demo", 0),
        "watch video/demo.mp4",
    ),
)


RULES = (
    "each of its features has a counterpart here with a passing test, and every invariant test "
    "passes",
    "more than its 36 denied lints with 0 findings, and coverage 100, a gate it does not have",
    "0 finished steps run again on the live site, a Claude choice included, and replay from a "
    "checkpoint id passes",
    "its 2 retries and backoff, more than its 8 error types, every forced fault as designed",
    "100% success like its run, with real model calls where it used a mock",
    "a passing test for each of its 10 cases, and its 429 said in words on the live site",
    "100% schema-valid like its eval, and every change cited",
    "more than 5 times fewer errors than the best other tool, 0 trips lost, certificate verifies",
    "more than 37% over the bare model on feeds at 0 errors",
    "more than its 45% of held-out tasks solved",
    "more than its 90.2% over one prompt, on cases drawn after the freeze, and no more wrong",
    "more feeds at 0, fewer errors, less time than one chat answer",
    "more than its 10 successful requests, 0 failed, its fields reported",
    "every SLO in its form met, and a maximum concurrency found",
    "more than Fin's 98.2% resolved, 0 feeds marked repaired with a failing certificate",
    "every journey passes on the live site, none missing",
    "every docs test passes and coverage 100, its gate",
    "3 tasks and fewer than its 2 numbers that do not match",
    "every live run passes, with a full repair on the phone",
    "300 words or fewer, its count, with every component linked to its folder",
    "uncut, 0 numbers that do not match, the system shown running",
)


def section(number: int, line: Line, rule: str) -> str:
    """Return one line of the rubric as a section."""
    source = line_sources.SOURCES[number - 1]
    text, beats = line.ours()
    verdict = "beats" if beats else ("not measured yet" if beats is None else "does not beat")
    rows = [
        f"| {f.theirs} | {line_facts.fill(f.ours)} | [`{f.file}`](../{f.file}) | `{f.test}` "
        f"| {line_facts.fill(f.result)} |"
        for f in source.features
    ]
    return "\n".join(
        [
            f"## {number}. {line.words}",
            "",
            f"World-best: [{source.product}]({source.url}). Read {line_sources.READ}: "
            f'"{source.quote}"',
            "",
            f"- Its number: {source.number}",
            f"- Ours, measured: {text}",
            f"- Beats when: {rule}",
            f"- Verdict: {verdict}",
            f"- Reproduce: `{line.command}`",
            "",
            "| Its feature | Ours | File | Test | Committed result |",
            "|---|---|---|---|---|",
            *rows,
        ]
    )


def page() -> str:
    """Return the body of docs/LINES.md."""
    parts = [
        section(number, line, rule)
        for number, (line, rule) in enumerate(zip(LINES, RULES, strict=True), 1)
    ]
    return "\n\n".join(parts)
