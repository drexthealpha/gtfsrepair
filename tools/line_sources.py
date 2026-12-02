"""For each rubric line: the world-best product, a short quote read on its page, and its features,
each beside our counterpart, file, test command and committed result.

Quotes were read on 2026-12-02 and are 14 words or fewer. {name} and [[test:path]] are filled from
committed results by tools/line_facts.py.
"""

from __future__ import annotations

from dataclasses import dataclass

READ = "2026-12-02"


@dataclass(frozen=True)
class Feature:
    """One feature of the world-best product and our counterpart."""

    theirs: str
    ours: str
    file: str
    test: str
    result: str


@dataclass(frozen=True)
class Source:
    """The world-best product of one line."""

    product: str
    url: str
    quote: str
    number: str
    features: tuple[Feature, ...]


F = Feature
INV = "just test-invariants"
CI = "just ci"
API = "pytest tests/unit/test_api.py"
ERR = "just error-cases"
LIVE = "npx playwright test"
RUNNER = "pytest tests/orchestrator/test_resume_runner.py"

SOURCES: tuple[Source, ...] = (
    Source(
        "OpenClaw Gateway architecture",
        "https://docs.openclaw.ai/concepts/architecture",
        "Exactly one Gateway controls a single Baileys session per host.",
        "invariants in words and one sequence diagram; no link from a component to its folder",
        (
            F(
                "one long-lived owner of all state",
                "one job owner: SQLite is the only owner of job state; workers and pages read it",
                "src/gtfsrepair/store/db.py",
                "pytest tests/invariants/test_single_owner.py",
                "[[test:tests/invariants/test_single_owner.py]]",
            ),
            F(
                "every inbound frame checked against JSON Schema",
                "every request and every Claude reply checked against Pydantic models exported to schemas/",
                "src/gtfsrepair/protocol.py",
                "just schemas-check",
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "handshake first; first frame must be connect",
                "a runner's first call is POST /internal/jobs/{job_id}/hello; any other call before it is 401",
                "src/gtfsrepair/api/app.py",
                RUNNER,
                "[[test:tests/orchestrator/test_resume_runner.py]]",
            ),
            F(
                "every connection signs the server's challenge nonce",
                "every runner call carries HMAC(secret, job id and nonce); the challenge ends when the job finishes, no time window",
                "src/gtfsrepair/orchestrator/remote.py",
                RUNNER,
                "[[test:tests/orchestrator/test_resume_runner.py]]",
            ),
            F(
                "idempotency keys required on side-effecting calls, dedupe cache",
                "POST /api/jobs needs an Idempotency-Key; same key and body gives the same job, another body is 400",
                "src/gtfsrepair/api/app.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "a sequence diagram of one connection",
                "a sequence diagram of one job, and every component linked to its folder",
                "docs/ARCHITECTURE.md",
                "pytest tests/docs/test_architecture_paths.py",
                "[[test:tests/docs/test_architecture_paths.py]]",
            ),
            F(
                "invariants stated in words",
                "8 invariants, each with its own tests",
                "docs/INVARIANTS.md",
                INV,
                "[[test:tests/invariants/test_no_loss.py]]",
            ),
        ),
    ),
    Source(
        "OpenAI Codex CLI, codex-rs workspace",
        "https://github.com/openai/codex/blob/main/codex-rs/Cargo.toml",
        'await_holding_lock = "deny"',
        "36 clippy lints denied, 178 crates, no coverage step in rust-ci.yml",
        (
            F(
                "lints denied at workspace level",
                "[[ruff_rules]] ruff rules as errors, [[ruff_findings]] findings; mypy strict, [[mypy_errors]] errors",
                "pyproject.toml",
                CI,
                "[CI]([[ci_run]])",
            ),
            F("formatter check in CI", "ruff format --check", "justfile", CI, "[CI]([[ci_run]])"),
            F(
                "unused dependencies fail CI (cargo shear)",
                "deptry, [[unused_dependencies]] unused dependencies",
                "justfile",
                CI,
                "[CI]([[ci_run]])",
            ),
            F(
                "clean worktree after generation",
                "git diff --exit-code after just ci; schemas and docs numbers checked",
                ".github/workflows/ci.yml",
                CI,
                "[CI]([[ci_run]])",
            ),
            F(
                "one justfile for fmt, lint and tests",
                "one justfile for every command",
                "justfile",
                "just --list",
                "[CI]([[ci_run]])",
            ),
            F(
                "no coverage number",
                "coverage report --fail-under=100, FastAPI's gate: [[coverage]]",
                "justfile",
                "just test",
                "[[tests]] tests pass, [CI]([[ci_run]])",
            ),
        ),
    ),
    Source(
        "LangGraph checkpointers",
        "https://docs.langchain.com/oss/python/langgraph/checkpointers",
        "Invoke the graph with a prior `checkpoint_id` to re-run nodes after that checkpoint.",
        "resume from the last step and replay from any earlier checkpoint id, shown in doc examples",
        (
            F(
                "a checkpoint at every step",
                "a checkpoint row after every node, files stored by sha256 first",
                "src/gtfsrepair/orchestrator/checkpoint.py",
                "pytest tests/invariants/test_checkpoint_replay.py",
                "[[test:tests/invariants/test_checkpoint_replay.py]]",
            ),
            F(
                "finished nodes are not run again on resume",
                "a killed worker resumes and skips finished nodes; on the live site, killed before and after a Claude choice: [[rerun_again]] finished steps run again",
                "web/tabjob.js",
                "npx playwright test -g resumes",
                "[[live]]",
            ),
            F(
                "replay from any earlier checkpoint_id",
                "POST /api/jobs/{job_id}/replay?checkpoint=<id> keeps every checkpoint up to that id and runs the rest",
                "src/gtfsrepair/api/app.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "state history",
                "GET /api/jobs/{job_id}/trace: every node with its checkpoint id, inputs, output, model, tokens, dollars and runs",
                "src/gtfsrepair/store/db.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "SQLite and other backends",
                "SQLite in WAL mode with full sync on a server; the same store in a browser tab",
                "src/gtfsrepair/store/db.py",
                "pytest tests/orchestrator",
                "[[test:tests/orchestrator/test_resume_box.py]]",
            ),
        ),
    ),
    Source(
        "OpenAI Python SDK",
        "https://github.com/openai/openai-python",
        "Certain errors are automatically retried 2 times by default, with a short exponential backoff.",
        "2 retries, 0.5 s to 8 s, 8 error types; the message to the user is left to the caller",
        (
            F(
                "2 retries, backoff 0.5 s to 8 s with jitter",
                "the same numbers, from its _constants.py",
                "src/gtfsrepair/http/client.py",
                "pytest tests/unit/test_http.py",
                "[[test:tests/unit/test_http.py]]",
            ),
            F(
                "retry hints honoured up to 2 minutes",
                "retry-after and retry-after-ms up to 120 s",
                "src/gtfsrepair/http/client.py",
                "pytest tests/unit/test_http.py",
                "[[test:tests/unit/test_http.py]]",
            ),
            F(
                "timeout 600 s, connect 5 s",
                "the same, for every HTTP call, Claude call and validator run",
                "src/gtfsrepair/http/client.py",
                "pytest tests/unit/test_error_cases.py",
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "one typed exception per status",
                "one typed error per failure, each with one plain sentence for the user",
                "src/gtfsrepair/errors.py",
                "pytest tests/docs/test_failures.py",
                "[[test:tests/docs/test_failures.py]]",
            ),
            F(
                "request id on every error",
                "Claude request id kept on every checkpoint and in the spend ledger",
                "src/gtfsrepair/agent/claude.py",
                "pytest tests/unit/test_agent.py",
                "[[test:tests/unit/test_agent.py]]",
            ),
            F(
                "faults forced only in tests",
                "a fault switch on the live site: ?fault=429, 529, timeout",
                "src/gtfsrepair/api/faults.py",
                "just faults",
                "[[live]]",
            ),
        ),
    ),
    Source(
        "LiteLLM Proxy production and benchmark pages",
        "https://docs.litellm.ai/docs/benchmarks",
        "Gateway request latency, p95 | 54.029 ms",
        "p95 54.029 ms at 3,000 users, 100.00% HTTP 200, against an in-process mock model",
        (
            F(
                "load results: machine, workers, users, warmup, run length, p50, p95, p99, success rate",
                "the same fields for every level, with the real validator and real Claude calls, no mock",
                "bench/load.py",
                "gh workflow run bench.yml",
                "[[load]]",
            ),
            F(
                "readiness 503 when the database is down",
                "readiness 503 when the store is down, with the failed check named",
                "src/gtfsrepair/api/health.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "separate liveness and readiness",
                "/health/liveliness, /health/readiness, /health/models",
                "src/gtfsrepair/api/app.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "JSON logs",
                "JSON lines on stdout; a value shaped like a key is removed",
                "src/gtfsrepair/jsonlog.py",
                "pytest tests/invariants/test_no_key_leak.py",
                "[[test:tests/invariants/test_no_key_leak.py]]",
            ),
            F(
                "pin a version, never latest",
                "validator JAR pinned by sha256; feeds by dated URL and sha256",
                "src/gtfsrepair/validator/runner.py",
                INV,
                "[[test:tests/invariants/test_verdict.py]]",
            ),
            F(
                "request timeout set",
                "600 s, connect 5 s",
                "src/gtfsrepair/http/client.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "one server image",
                "deploy/Dockerfile, run in 4 CPU and 8 GB, also under gVisor",
                "deploy/Dockerfile",
                "gh workflow run image.yml",
                "[[box]]",
            ),
        ),
    ),
    Source(
        "OpenRouter errors and debugging",
        "https://openrouter.ai/docs/api/reference/errors-and-debugging",
        "Occasionally, the model may not generate any content.",
        "one error shape; codes 400, 401, 402, 403, 408, 429, 502, 503; mid-stream and empty output",
        (
            F(
                "one JSON error shape with optional metadata",
                "the same shape: code, message, status, metadata",
                "src/gtfsrepair/errors.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "400, 401, 402, 403 with moderation details, 408, 429, 502, 503",
                "one test for each",
                "tests/unit/test_error_cases.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "failure after work has started",
                "a job killed in the middle keeps its finished steps",
                "src/gtfsrepair/orchestrator/queue.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "empty output documented",
                "an empty Claude answer sends the choice to the agency",
                "src/gtfsrepair/agent/claude.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "20 requests a minute, 50 a day on the free tier; X-RateLimit headers on 429; GET key shows usage",
                "the same numbers and headers; GET /api/limits shows used, limit, remaining",
                "src/gtfsrepair/api/limits.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "fallback to another provider",
                "a 429 or 5xx from Claude Sonnet falls back to Claude Haiku, said in words on the job page",
                "src/gtfsrepair/agent/claude.py",
                "npx playwright test -g fault",
                "[[live]]",
            ),
        ),
    ),
    Source(
        "OpenAI Agents SDK; the figure is from OpenAI's Structured Outputs post",
        "https://openai.com/index/introducing-structured-outputs-in-the-api/",
        "scores a perfect 100%",
        "100% on a schema-following eval (6 Aug 2024)",
        (
            F(
                "structured output from a schema",
                "Claude answers only through a strict tool whose choice is an index of a closed list; schema-valid replies: [[schema_valid]]",
                "src/gtfsrepair/agent/tools.py",
                "pytest tests/unit/test_agent.py",
                "[[test:tests/unit/test_agent.py]]",
            ),
            F(
                "file search with max_num_results=3",
                "rule lookup returns at most 3 rule sentences with anchors",
                "src/gtfsrepair/repairs/rules.py",
                "pytest tests/invariants/test_citations.py",
                "[[test:tests/invariants/test_citations.py]]",
            ),
            F(
                "tool schemas from code",
                "tool schemas from Pydantic models, exported to schemas/",
                "src/gtfsrepair/protocol.py",
                "just schemas-check",
                "[CI]([[ci_run]])",
            ),
            F(
                "guardrails on outputs",
                "a choice outside the list, or not sure, goes to the agency; no row is ever lost",
                "src/gtfsrepair/agent/claude.py",
                INV,
                "[[test:tests/invariants/test_no_loss.py]]",
            ),
            F(
                "none: citations are not part of it",
                "every change cites the GTFS rule, quote checked on the official page: [[cited]]",
                "src/gtfsrepair/repairs/rules.py",
                "just eval-citations",
                "[[scan]]",
            ),
        ),
    ),
    Source(
        "Inception Mercury 2",
        "https://www.inceptionlabs.ai/blog/introducing-mercury-2",
        "The result: >5x faster generation with a fundamentally different speed curve.",
        "more than 5 times the common method on one measure",
        (
            F(
                "a different method, measured against the common one",
                "a closed list of values computed from the feed, then one choice, then the official validator again; against the fix tools on the same feed",
                "src/gtfsrepair/orchestrator/graph.py",
                "just compare LOCK=eval/national/feeds.lock",
                "[[netherlands]]",
            ),
            F(
                "native tool calling",
                "a strict tool for each choice",
                "src/gtfsrepair/agent/tools.py",
                "pytest tests/unit/test_agent.py",
                "[[test:tests/unit/test_agent.py]]",
            ),
            F(
                "JSON output that follows a schema",
                "every result file follows schemas/",
                "schemas/",
                "just schemas-check",
                "[CI]([[ci_run]])",
            ),
            F(
                "published price",
                "dollars of every Claude call on its checkpoint and in every result",
                "src/gtfsrepair/agent/spend.py",
                "pytest tests/unit/test_agent.py",
                "[[test:tests/unit/test_agent.py]]",
            ),
        ),
    ),
    Source(
        "Cursor Composer 2 technical report",
        "https://cursor.com/blog/composer-2-technical-report",
        "On CursorBench, Composer 2 scores 61.3, a 37% improvement over Composer 1.5",
        "61.3 on its own benchmark, 37% over its last model",
        (
            F(
                "trained inside its own tools and harness",
                "the model only chooses among values computed by our tools; the validator checks every round",
                "src/gtfsrepair/orchestrator/refine.py",
                "pytest tests/invariants",
                "[[test:tests/invariants/test_verdict.py]]",
            ),
            F(
                "its own benchmark from real sessions",
                "our own sets: the catalog scan, eval feeds, real cases from the agencies' next datasets",
                "eval/",
                "just eval",
                "[[heldout]]",
            ),
            F(
                "public benchmarks too",
                "the same eval feeds against the bare model with the same files",
                "eval/bare_model.py",
                "python -m eval.bare_model --lock eval/feeds/feeds.lock --out out/bare.json",
                "[bare-2026-12-02.json](../eval/results/bare-2026-12-02.json)",
            ),
        ),
    ),
    Source(
        "Tiny Recursive Model",
        "https://github.com/SamsungSAILMontreal/TinyRecursiveModels",
        "achieves amazing scores of 45% on ARC-AGI-1 and 8% on ARC-AGI-2",
        "45% on ARC-AGI-1, 8% on ARC-AGI-2",
        (
            F(
                "the answer improved step by step, at most 16 steps",
                "repair and validate again, at most 16 rounds",
                "src/gtfsrepair/orchestrator/graph.py",
                "pytest tests/invariants",
                "[[test:tests/invariants/test_verdict.py]]",
            ),
            F(
                "halting: stop early when more steps do not help",
                "stop once the ERRORs in scope stop falling; a round that makes them worse is dropped",
                "src/gtfsrepair/orchestrator/graph.py",
                "pytest tests/invariants",
                "[[test:tests/invariants/test_verdict.py]]",
            ),
            F(
                "scored on held-out tasks",
                "scored on every failing feed of the catalog scan",
                "scan/",
                "gh workflow run repair-scan.yml",
                "[[scan]]",
            ),
        ),
    ),
    Source(
        "Anthropic multi-agent research system",
        "https://www.anthropic.com/engineering/multi-agent-research-system",
        "outperformed single-agent Claude Opus 4 by 90.2% on our internal research eval",
        "90.2% over a single agent on an internal eval",
        (
            F(
                "a lead that plans and subagents that work",
                "the orchestrator plans repair families; each open choice is one Claude call",
                "src/gtfsrepair/orchestrator/graph.py",
                "just eval",
                "[[heldout]]",
            ),
            F(
                "no more than 20 subagents",
                "no more than 20 runners at once, 20 choices per job",
                "src/gtfsrepair/orchestrator/queue.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "tool descriptions rewritten; task time down 40%",
                "tool descriptions and facts rewritten after the first eval; measured on cases drawn after the freeze",
                "prompts/choose.md",
                "just eval",
                "[[heldout]]",
            ),
            F(
                "evals with real queries",
                "real cases whose answer is in the agency's own next dataset",
                "eval/build_real_cases.py",
                "just eval",
                "[choices-2026-12-02.json](../eval/results/choices-2026-12-02.json)",
            ),
            F(
                "prompts published",
                "every prompt is a file",
                "prompts/",
                "just eval",
                "[prompts/](../prompts)",
            ),
        ),
    ),
    Source(
        "ChatGPT",
        "https://chatgpt.com",
        "Where should we begin?",
        "one answer in one step, for any task",
        (
            F(
                "one text box, answer with no setup",
                "one address box; the whole job runs in the visitor's tab, no sign-up",
                "web/index.html",
                LIVE,
                "[[live]]",
            ),
            F(
                "file upload",
                "upload a zip or paste an address",
                "web/front.js",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "feedback on an answer",
                "a Wrong fix button on every change",
                "web/job.js",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
        ),
    ),
    Source(
        "vLLM benchmark CLI",
        "https://docs.vllm.ai/en/latest/benchmarking/cli/",
        "P99 TTFT (ms):                           79.49",
        "10 successful requests, P99 TTFT 79.49 ms; dashboard computes maximum valid concurrency",
        (
            F(
                "replays real datasets",
                "replays every pinned eval feed through the app",
                "bench/bench.py",
                "gh workflow run bench.yml",
                "[[bench]]",
            ),
            F(
                "successful requests, duration, throughput, mean, median and P99 of TTFT",
                "the same fields; first output stands for TTFT, verdict for end to end",
                "bench/bench.py",
                "gh workflow run bench.yml",
                "[[bench]]",
            ),
            F(
                "maximum valid concurrency",
                "1, 2, 4 ... jobs at once until p99 passes 600 s",
                "bench/load.py",
                "gh workflow run bench.yml",
                "[[load]]",
            ),
            F(
                "benchmarks every 4 hours",
                "every 4 hours and on every merge",
                ".github/workflows/bench.yml",
                "gh workflow run bench.yml",
                "[[bench]]",
            ),
        ),
    ),
    Source(
        "Kubernetes scalability limits and SLOs",
        "https://github.com/kubernetes/community/blob/master/sig-scalability/slos/slos.md",
        "In default Kubernetes installation, 99th percentile per cluster-day <= 5s",
        "5,000 nodes, 110 pods per node; SLOs of 1 s for API calls and 5 s for pod startup",
        (
            F(
                "SLOs written as 99th percentile per day <= X",
                "the same form, X from the committed load run",
                "docs/LIMITS.md",
                "pytest tests/docs/test_limits.py",
                "[[test:tests/docs/test_limits.py]]",
            ),
            F(
                "written limits",
                "every limit with its source",
                "bench/slo.yaml",
                "pytest tests/docs/test_limits.py",
                "[[test:tests/docs/test_limits.py]]",
            ),
            F(
                "you promise, we promise",
                "a job over a limit is refused with the limit named",
                "src/gtfsrepair/errors.py",
                ERR,
                "[[test:tests/unit/test_error_cases.py]]",
            ),
            F(
                "scale out by adding nodes",
                "stateless workers: box, runner and tab; each visitor brings a worker",
                "src/gtfsrepair/orchestrator/worker.py",
                "gh workflow run bench.yml",
                "[[load]]",
            ),
        ),
    ),
    Source(
        "Claude Code; reliability figures from Intercom Fin",
        "https://fin.ai/benchmarks",
        "Averages of the top 10 performers in each industry.",
        "Fin: 85% average resolution of the top 10 in each industry; 98.2% for Software and Technology",
        (
            F(
                "loop: gather context, act, verify",
                "detect, compute or choose, apply, validate again",
                "src/gtfsrepair/orchestrator/graph.py",
                INV,
                "[[test:tests/invariants/test_verdict.py]]",
            ),
            F(
                "checkpoints and rewind",
                "checkpoints, resume and replay from a checkpoint id",
                "src/gtfsrepair/orchestrator/checkpoint.py",
                API,
                "[[test:tests/unit/test_api.py]]",
            ),
            F(
                "resolution rate",
                "share of in-scope notices resolved over the catalog: [[resolved]]",
                "scan/merge_repairs.py",
                "gh workflow run repair-scan.yml",
                "[[scan]]",
            ),
        ),
    ),
    Source(
        "n8n",
        "https://docs.n8n.io/hosting/installation/npm/",
        "This command will download everything that's needed to start n8n.",
        "1 command, 34 end-to-end test groups",
        (
            F(
                "one command starts the product",
                "open the address; or gtfsrepair repair <url>",
                "web/",
                LIVE,
                "[[live]]",
            ),
            F(
                "Playwright end-to-end groups in CI",
                "Playwright journeys against the published site after every deploy",
                "e2e/",
                LIVE,
                "[[live]]",
            ),
        ),
    ),
    Source(
        "FastAPI docs",
        "https://fastapi.tiangolo.com",
        "- run: uv run coverage report --fail-under=100",
        "79 example folders, 78 test folders, coverage gate 100",
        (
            F(
                "doc code blocks are real files",
                "docs_src/*.sh are the commands of the docs, run by a test",
                "docs_src/",
                "pytest tests/docs",
                "[[test:tests/docs/test_docs_src.py]]",
            ),
            F(
                "each example has a test",
                "every command, endpoint, setting, limit, error and number of the docs has a test",
                "tests/docs/",
                "pytest tests/docs",
                "[[test:tests/docs/test_readme_numbers.py]]",
            ),
            F(
                "coverage report --fail-under=100",
                "the same gate: [[coverage]]",
                "justfile",
                "just test",
                "[CI]([[ci_run]])",
            ),
            F(
                "docs generated from code",
                "every number of the docs is written from committed results",
                "tools/render_docs.py",
                "just numbers-check",
                "[CI]([[ci_run]])",
            ),
        ),
    ),
    Source(
        "Claude computer use launch video",
        "https://x.com/claudeai/status/2036195789601374705",
        "not fetched on 2026-12-02 (the site answered 402); figures read 1 Dec in a browser",
        "73.3 s, 3 tasks, 4 beats each; 2 numbers that do not match (150 and 133; 1200px and 1200x1200)",
        (
            F(
                "purpose in the first seconds",
                "purpose caption at 0 s",
                "video/captions_from_report.py",
                "watch video/walkthrough.mp4",
                "[[walkthrough]]",
            ),
            F(
                "3 tasks, each in 4 beats",
                "3 tasks: repair, a Claude choice, the Netherlands; each: caption, request, the app working, result",
                "video/record.mjs",
                "watch video/walkthrough.mp4",
                "[[walkthrough]]",
            ),
            F(
                "numbers on screen",
                "every number on screen found in a committed run",
                "video/captions_from_report.py",
                "watch video/walkthrough.mp4",
                "[[walkthrough]]",
            ),
        ),
    ),
    Source(
        "Excalidraw",
        "https://excalidraw.com",
        '"test:code": "eslint --max-warnings=0 --ext .js,.ts,.tsx ."',
        "live app, no sign-up, lint with 0 warnings allowed",
        (
            F(
                "live app, no account",
                "live site, no account; the whole job runs in the tab",
                "web/",
                LIVE,
                "[[live]]",
            ),
            F(
                "lint with 0 warnings",
                "eslint and prettier with 0 warnings; ruff and mypy with 0 findings",
                "eslint.config.js",
                CI,
                "[CI]([[ci_run]])",
            ),
            F(
                "typecheck, lint, tests in one script",
                "just ci",
                "justfile",
                CI,
                "[[tests]] tests pass, [CI]([[ci_run]])",
            ),
            F(
                "coverage script",
                "coverage gate 100: [[coverage]]",
                "justfile",
                "just test",
                "[CI]([[ci_run]])",
            ),
        ),
    ),
    Source(
        "Kubernetes Components page",
        "https://kubernetes.io/docs/concepts/overview/components/",
        "This page provides a high-level overview of the essential components",
        "300 words, 7 component types in its diagram (counted 2026-12-02)",
        (
            F(
                "one diagram",
                "one component diagram and one sequence diagram of a job",
                "docs/ARCHITECTURE.md",
                "pytest tests/docs/test_architecture_paths.py",
                "[[test:tests/docs/test_architecture_paths.py]]",
            ),
            F(
                "one line per component",
                "one row per component: what it does, its folder",
                "docs/ARCHITECTURE.md",
                "pytest tests/docs/test_architecture_paths.py",
                "[[test:tests/docs/test_architecture_paths.py]]",
            ),
            F(
                "optional parts marked",
                "optional parts marked (optional)",
                "docs/ARCHITECTURE.md",
                "pytest tests/docs/test_architecture_paths.py",
                "[[test:tests/docs/test_architecture_paths.py]]",
            ),
        ),
    ),
    Source(
        "xAI Voice Cloning video",
        "https://x.com/SpaceXSI/status/2050355373052223585",
        "not fetched on 2026-12-02 (the site answered 402); figures read 1 Dec in a browser",
        "31.9 s; the original next to the clone; no API call or code shown",
        (
            F(
                "one feature, one script",
                "one task: paste, repair, download, verify",
                "video/record.mjs",
                "watch video/demo.mp4",
                "[[demo]]",
            ),
            F(
                "A next to B",
                "errors before next to errors after, trips before next to after",
                "web/job.html",
                "watch video/demo.mp4",
                "[[demo]]",
            ),
            F(
                "captions",
                "captions written from the take's own step file",
                "video/captions_from_report.py",
                "watch video/demo.mp4",
                "[[demo]]",
            ),
        ),
    ),
)
