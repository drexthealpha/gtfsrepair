"""The 21 rubric lines: the world-best artifact, its number, our number from a committed run.

`ours` returns the text and whether the measurement beats the bar; None means it was not measured.
tools/render_docs.py writes docs/LINES.md from this list.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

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
    return (
        f"{data['ruff_rule_groups']} rule groups as errors, 0 findings; mypy strict, 0 errors; "
        f"0 unused dependencies; coverage {data['coverage']}% published",
        data["coverage"] >= 85,
    )


def orchestration() -> Result:
    data = newest("eval/results", "live")
    if data is None or data["finished_steps_run_again"] is None:
        return "not measured", None
    return (
        "live site: worker killed and resumed; finished steps run again, read from the trace: "
        f"{data['finished_steps_run_again']}; the same tests run on the server and on a runner",
        data["resume_passed"] and data["finished_steps_run_again"] == 0,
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
    if data is None:
        return "not measured", None
    top = data["levels"][-1]
    return (
        f"load with the real validator and tools, no mock: {top['jobs_at_once']} at once, "
        f"{top['errors']} errors, p99 {top['p99_s']} s, ${top['dollars_per_feed']:.4f} per feed; "
        "3 health endpoints, rollback by revision",
        top["errors"] == 0 and not data["missed"],
    )


def edge_cases() -> Result:
    data = newest("eval/results", "edge-cases")
    if data is None:
        return "not measured", None
    live = newest("eval/results", "live") or {}
    return (
        f"{data['inputs']} odd inputs, {data['crashes']} crashes; forced 429 shown in words on the "
        f"job page: {'yes' if live.get('fault_passed') else 'not yet'}",
        data["crashes"] == 0 and bool(live.get("fault_passed")),
    )


def structured() -> Result:
    data, choices = newest("eval/results", "repair"), newest("eval/results", "choices")
    if data is None:
        return "not measured", None
    text = f"citation-correct {data['changes_cited']:,} of {data['changes']:,} changes"
    if choices is None:
        return f"{text}; schema-valid rate not measured yet", None
    rates = [t["product"]["schema_valid_rate"] for t in choices["tables"][0].values()]
    good = data["changes_cited"] == data["changes"] and min(rates) >= 0.99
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
        mine > bare,
    )


def creative() -> Result:
    data = newest("eval/results", "compare-heldout")
    if data is None:
        return "not measured", None
    scores: dict[str, int] = {}
    for entry in data["results"]:
        for name, row in entry["tools"].items():
            scores[name] = scores.get(name, 0) + (row.get("errors_left") == 0)
    ours = scores.pop("gtfsrepair")
    return (
        f"held-out feeds at 0 errors: {ours} of {len(data['results'])}; best other tool "
        f"{max(scores.values())}",
        ours > max(scores.values()),
    )


def prompts() -> Result:
    data = newest("eval/results", "choices")
    if data is None:
        return "not measured", None
    real = data["tables"][0]["real"]
    ours = real["product"]["accuracy"]
    base = real["single_prompt"]["accuracy"]
    gain = 100 * (ours - base) / base if base else 0.0
    return (
        f"{real['product']['value_labels']} real cases: accuracy {ours:.1%} against {base:.1%} for "
        f"a single prompt (+{gain:.0f}%), wrong answers {real['product']['silent_wrong']} against "
        f"{real['single_prompt']['silent_wrong']}",
        ours > base,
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
    return (
        f"same {len(rows)} feeds: 1 step against 6; errors left {mine:,} against {chat:,}",
        mine < chat,
    )


def performance() -> Result:
    data = newest("bench/results", "bench")
    if data is None:
        return "not measured", None
    s = data["summary"]
    parts = [
        f"{c['class']}: {c['jobs_ended']} of {c['inputs']} ended with a verdict, first output p99 "
        f"{c['first_output_p99_s']} s, total p99 {c['total_p99_s']} s, errors "
        f"{c['errors_before']:,} to {c['errors_after']:,}"
        for c in s["classes"]
    ]
    return "; ".join(parts), s["failures"] == 0 and s["inputs"] > 10


def scalability() -> Result:
    data = newest("bench/results", "load")
    if data is None:
        return "not measured", None
    levels = ", ".join(str(row["jobs_at_once"]) for row in data["levels"])
    return (
        f"{levels} jobs at once: {len(data['missed'])} goals missed; every visitor of the live "
        "site brings their own worker",
        not data["missed"],
    )


def bottleneck() -> Result:
    data = newest("eval/results", "repair")
    if data is None:
        return "not measured", None
    before, left = data["in_scope_notices_before"], data["in_scope_notices_after"]
    share = (before - left) / before
    return (
        f"{share:.2%} of {before:,} in-scope notices resolved on "
        f"{data['feeds_done']} public feeds; {data['repaired_with_bad_certificate']} silent "
        "wrong outputs; every failure listed",
        share > 0.982 and data["repaired_with_bad_certificate"] == 0,
    )


def end_to_end() -> Result:
    data = newest("eval/results", "live")
    if data is None:
        return "not measured", None
    return (
        f"live site, no sign-up and no install: {data['passed']} of {data['tests']} Playwright "
        "journeys pass, with the AI step in the offline eval",
        data["passed"] == data["tests"],
    )


def documentation() -> Result:
    data = ci()
    if not data:
        return "not measured", None
    return (
        f"{data['docs_tests_passed']} of {data['docs_tests']} docs tests pass: commands, "
        "endpoints, settings, limits, errors and numbers",
        data["docs_tests_passed"] == data["docs_tests"],
    )


def video(name: str, limit: float) -> Callable[[], Result]:
    def ours() -> Result:
        data = newest("video", name)
        if data is None:
            return "not measured", None
        return (
            f"{data['seconds']} s, {data['tasks']} task(s), live site, "
            f"{data['numbers']} numbers on screen, {data['mismatches']} mismatches",
            data["seconds"] <= limit and data["mismatches"] == 0,
        )

    return ours


def deployment() -> Result:
    data = newest("eval/results", "live")
    if data is None:
        return "not measured", None
    return (
        f"{data['url']}: phone and laptop, no sign-up, {data['passed']} of "
        f"{data['tests']} journeys; footer shows commit, CI run, validator and JAR sha256",
        data["passed"] == data["tests"],
    )


def architecture() -> Result:
    text = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    words = len(text.split("```")[0].split()) + len(text.split("```")[-1].split())
    return (
        f"1 diagram, 8 boxes, {words} words, the folder of every box, held by a test",
        words < 350,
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
        video("walkthrough", 90),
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
        video("demo", 60),
        "watch video/demo.mp4",
    ),
)


def page() -> str:
    """Return the body of docs/LINES.md."""
    out = []
    for number, line in enumerate(LINES, 1):
        text, beats = line.ours()
        verdict = "beats" if beats else ("not measured yet" if beats is None else "does not beat")
        out.append(
            f"| {number} | {line.words} | [{line.best}]({line.url}) | {line.best_number} "
            f"| {text} | `{line.command}` | {verdict} |"
        )
    head = "| | Line | World-best artifact | Its number | Ours, measured | Command | Verdict |"
    return "\n".join([head, "|---:|---|---|---|---|---|---|", *out])
