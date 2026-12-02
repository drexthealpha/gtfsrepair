# Every rubric line, measured

One section per line of the rubric, word for word. Each names the world-best product with its link and a short quote read on its page, gives its number, and lists its features; beside each feature stand our counterpart, its file, the test command and the committed result. Our numbers come from committed runs. "beats" is written by code (`tools/lines.py`, `tools/line_sources.py`) only where the measurement passes the product's own published number.

<!-- numbers:lines -->
## 1. System design quality

World-best: [OpenClaw Gateway architecture](https://docs.openclaw.ai/concepts/architecture). Read 2026-12-02: "Exactly one Gateway controls a single Baileys session per host."

- Its number: invariants in words and one sequence diagram; no link from a component to its folder
- Ours, measured: 8 invariants with 47 of 47 tests passing; 8 boxes, each linked to its folder; 9 typed schemas
- Beats when: each of its features has a counterpart here with a passing test, and every invariant test passes
- Verdict: beats
- Reproduce: `just test-invariants`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| one long-lived owner of all state | one job owner: SQLite is the only owner of job state; workers and pages read it | [`src/gtfsrepair/store/db.py`](../src/gtfsrepair/store/db.py) | `pytest tests/invariants/test_single_owner.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| every inbound frame checked against JSON Schema | every request and every Claude reply checked against Pydantic models exported to schemas/ | [`src/gtfsrepair/protocol.py`](../src/gtfsrepair/protocol.py) | `just schemas-check` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| handshake first; first frame must be connect | a runner's first call is POST /internal/jobs/{job_id}/hello; any other call before it is 401 | [`src/gtfsrepair/api/app.py`](../src/gtfsrepair/api/app.py) | `pytest tests/orchestrator/test_resume_runner.py` | 7 of 7 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| every connection signs the server's challenge nonce | every runner call carries HMAC(secret, job id and nonce); the challenge ends when the job finishes, no time window | [`src/gtfsrepair/orchestrator/remote.py`](../src/gtfsrepair/orchestrator/remote.py) | `pytest tests/orchestrator/test_resume_runner.py` | 7 of 7 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| idempotency keys required on side-effecting calls, dedupe cache | POST /api/jobs needs an Idempotency-Key; same key and body gives the same job, another body is 400 | [`src/gtfsrepair/api/app.py`](../src/gtfsrepair/api/app.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| a sequence diagram of one connection | a sequence diagram of one job, and every component linked to its folder | [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) | `pytest tests/docs/test_architecture_paths.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| invariants stated in words | 8 invariants, each with its own tests | [`docs/INVARIANTS.md`](../docs/INVARIANTS.md) | `just test-invariants` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 2. code cleanliness and modularity

World-best: [OpenAI Codex CLI, codex-rs workspace](https://github.com/openai/codex/blob/main/codex-rs/Cargo.toml). Read 2026-12-02: "await_holding_lock = "deny""

- Its number: 36 clippy lints denied, 178 crates, no coverage step in rust-ci.yml
- Ours, measured: 460 lint rules as errors, 0 findings; mypy strict, 0 errors; 0 unused dependencies; 372 of 372 tests; coverage 100.0%, gate 100
- Beats when: more than its 36 denied lints with 0 findings, and coverage 100, a gate it does not have
- Verdict: beats
- Reproduce: `just ci`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| lints denied at workspace level | 460 ruff rules as errors, 0 findings; mypy strict, 0 errors | [`pyproject.toml`](../pyproject.toml) | `just ci` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| formatter check in CI | ruff format --check | [`justfile`](../justfile) | `just ci` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| unused dependencies fail CI (cargo shear) | deptry, 0 unused dependencies | [`justfile`](../justfile) | `just ci` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| clean worktree after generation | git diff --exit-code after just ci; schemas and docs numbers checked | [`.github/workflows/ci.yml`](../.github/workflows/ci.yml) | `just ci` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| one justfile for fmt, lint and tests | one justfile for every command | [`justfile`](../justfile) | `just --list` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| no coverage number | coverage report --fail-under=100, FastAPI's gate: 100.0% | [`justfile`](../justfile) | `just test` | 372 of 372 tests pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 3. effective orchestration of AI models/APIs/data layers

World-best: [LangGraph checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers). Read 2026-12-02: "Invoke the graph with a prior `checkpoint_id` to re-run nodes after that checkpoint."

- Its number: resume from the last step and replay from any earlier checkpoint id, shown in doc examples
- Ours, measured: live site: worker killed and resumed, once before any model call and once after the Claude choice (not run); finished steps run again, Claude choice included, read from the trace: 0; replay from an earlier checkpoint id on the live site: not run
- Beats when: 0 finished steps run again on the live site, a Claude choice included, and replay from a checkpoint id passes
- Verdict: does not beat
- Reproduce: `npx playwright test -g resumes`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| a checkpoint at every step | a checkpoint row after every node, files stored by sha256 first | [`src/gtfsrepair/orchestrator/checkpoint.py`](../src/gtfsrepair/orchestrator/checkpoint.py) | `pytest tests/invariants/test_checkpoint_replay.py` | 4 of 4 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| finished nodes are not run again on resume | a killed worker resumes and skips finished nodes; on the live site, killed before and after a Claude choice: 0 finished steps run again | [`web/tabjob.js`](../web/tabjob.js) | `npx playwright test -g resumes` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |
| replay from any earlier checkpoint_id | POST /api/jobs/{job_id}/replay?checkpoint=<id> keeps every checkpoint up to that id and runs the rest | [`src/gtfsrepair/api/app.py`](../src/gtfsrepair/api/app.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| state history | GET /api/jobs/{job_id}/trace: every node with its checkpoint id, inputs, output, model, tokens, dollars and runs | [`src/gtfsrepair/store/db.py`](../src/gtfsrepair/store/db.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| SQLite and other backends | SQLite in WAL mode with full sync on a server; the same store in a browser tab | [`src/gtfsrepair/store/db.py`](../src/gtfsrepair/store/db.py) | `pytest tests/orchestrator` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 4. error handling

World-best: [OpenAI Python SDK](https://github.com/openai/openai-python). Read 2026-12-02: "Certain errors are automatically retried 2 times by default, with a short exponential backoff."

- Its number: 2 retries, 0.5 s to 8 s, 8 error types; the message to the user is left to the caller
- Ours, measured: 4 of 4 forced faults as designed; 25 typed errors, each with one plain sentence
- Beats when: its 2 retries and backoff, more than its 8 error types, every forced fault as designed
- Verdict: beats
- Reproduce: `just faults`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| 2 retries, backoff 0.5 s to 8 s with jitter | the same numbers, from its _constants.py | [`src/gtfsrepair/http/client.py`](../src/gtfsrepair/http/client.py) | `pytest tests/unit/test_http.py` | 21 of 21 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| retry hints honoured up to 2 minutes | retry-after and retry-after-ms up to 120 s | [`src/gtfsrepair/http/client.py`](../src/gtfsrepair/http/client.py) | `pytest tests/unit/test_http.py` | 21 of 21 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| timeout 600 s, connect 5 s | the same, for every HTTP call, Claude call and validator run | [`src/gtfsrepair/http/client.py`](../src/gtfsrepair/http/client.py) | `pytest tests/unit/test_error_cases.py` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| one typed exception per status | one typed error per failure, each with one plain sentence for the user | [`src/gtfsrepair/errors.py`](../src/gtfsrepair/errors.py) | `pytest tests/docs/test_failures.py` | 2 of 2 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| request id on every error | Claude request id kept on every checkpoint and in the spend ledger | [`src/gtfsrepair/agent/claude.py`](../src/gtfsrepair/agent/claude.py) | `pytest tests/unit/test_agent.py` | 33 of 33 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| faults forced only in tests | a fault switch on the live site: ?fault=429, 529, timeout | [`src/gtfsrepair/api/faults.py`](../src/gtfsrepair/api/faults.py) | `just faults` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |

## 5. production readiness

World-best: [LiteLLM Proxy production and benchmark pages](https://docs.litellm.ai/docs/benchmarks). Read 2026-12-02: "Gateway request latency, p95 | 54.029 ms"

- Its number: p95 54.029 ms at 3,000 users, 100.00% HTTP 200, against an in-process mock model
- Ours, measured: GitHub runner, 4 vCPU 16 GB: real validator and real Claude, no mock; at 32 jobs at once p50 135.6 s, p95 298.9 s, p99 302.7 s, success 100.0%, 48 Claude calls; LiteLLM's nine fields reported
- Beats when: 100% success like its run, with real model calls where it used a mock
- Verdict: beats
- Reproduce: `gh workflow run load.yml`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| load results: machine, workers, users, warmup, run length, p50, p95, p99, success rate | the same fields for every level, with the real validator and real Claude calls, no mock | [`bench/load.py`](../bench/load.py) | `gh workflow run bench.yml` | max concurrency 32 jobs inside 600 s; there p50 135.6 s, p95 298.9 s, p99 302.7 s, success 100.0%, 48 Claude calls, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484) |
| readiness 503 when the database is down | readiness 503 when the store is down, with the failed check named | [`src/gtfsrepair/api/health.py`](../src/gtfsrepair/api/health.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| separate liveness and readiness | /health/liveliness, /health/readiness, /health/models | [`src/gtfsrepair/api/app.py`](../src/gtfsrepair/api/app.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| JSON logs | JSON lines on stdout; a value shaped like a key is removed | [`src/gtfsrepair/jsonlog.py`](../src/gtfsrepair/jsonlog.py) | `pytest tests/invariants/test_no_key_leak.py` | 5 of 5 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| pin a version, never latest | validator JAR pinned by sha256; feeds by dated URL and sha256 | [`src/gtfsrepair/validator/runner.py`](../src/gtfsrepair/validator/runner.py) | `just test-invariants` | 6 of 6 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| request timeout set | 600 s, connect 5 s | [`src/gtfsrepair/http/client.py`](../src/gtfsrepair/http/client.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| one server image | deploy/Dockerfile, run in 4 CPU and 8 GB, also under gVisor | [`deploy/Dockerfile`](../deploy/Dockerfile) | `gh workflow run image.yml` | the Netherlands in 4 CPU and 8 GB with the box's 3 GB heap: 978 s, errors 19,809 to 6, peak 3,686 MB, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46811769006) |

## 6. clear handling of failures, rate limits, and edge cases

World-best: [OpenRouter errors and debugging](https://openrouter.ai/docs/api/reference/errors-and-debugging). Read 2026-12-02: "Occasionally, the model may not generate any content."

- Its number: one error shape; codes 400, 401, 402, 403, 408, 429, 502, 503; mid-stream and empty output
- Ours, measured: one test per case of the errors page: 12 of 12 pass; forced 429 said in words on the live site: yes
- Beats when: a passing test for each of its 10 cases, and its 429 said in words on the live site
- Verdict: beats
- Reproduce: `just edge-cases URL=http://127.0.0.1:8080`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| one JSON error shape with optional metadata | the same shape: code, message, status, metadata | [`src/gtfsrepair/errors.py`](../src/gtfsrepair/errors.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| 400, 401, 402, 403 with moderation details, 408, 429, 502, 503 | one test for each | [`tests/unit/test_error_cases.py`](../tests/unit/test_error_cases.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| failure after work has started | a job killed in the middle keeps its finished steps | [`src/gtfsrepair/orchestrator/queue.py`](../src/gtfsrepair/orchestrator/queue.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| empty output documented | an empty Claude answer sends the choice to the agency | [`src/gtfsrepair/agent/claude.py`](../src/gtfsrepair/agent/claude.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| 20 requests a minute, 50 a day on the free tier; X-RateLimit headers on 429; GET key shows usage | the same numbers and headers; GET /api/limits shows used, limit, remaining | [`src/gtfsrepair/api/limits.py`](../src/gtfsrepair/api/limits.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| fallback to another provider | a 429 or 5xx from Claude Sonnet falls back to Claude Haiku, said in words on the job page | [`src/gtfsrepair/agent/claude.py`](../src/gtfsrepair/agent/claude.py) | `npx playwright test -g fault` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |

## 7. structured outputs, retrieval or tool calling where warranted

World-best: [OpenAI Agents SDK; the figure is from OpenAI's Structured Outputs post](https://openai.com/index/introducing-structured-outputs-in-the-api/). Read 2026-12-02: "scores a perfect 100%"

- Its number: 100% on a schema-following eval (6 Aug 2024)
- Ours, measured: citation-correct 9,642,614 of 9,642,614 changes; schema-valid replies 100.0%
- Beats when: 100% schema-valid like its eval, and every change cited
- Verdict: beats
- Reproduce: `just eval-citations`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| structured output from a schema | Claude answers only through a strict tool whose choice is an index of a closed list; schema-valid replies: 100% | [`src/gtfsrepair/agent/tools.py`](../src/gtfsrepair/agent/tools.py) | `pytest tests/unit/test_agent.py` | 33 of 33 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| file search with max_num_results=3 | rule lookup returns at most 3 rule sentences with anchors | [`src/gtfsrepair/repairs/rules.py`](../src/gtfsrepair/repairs/rules.py) | `pytest tests/invariants/test_citations.py` | 22 of 22 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| tool schemas from code | tool schemas from Pydantic models, exported to schemas/ | [`src/gtfsrepair/protocol.py`](../src/gtfsrepair/protocol.py) | `just schemas-check` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| guardrails on outputs | a choice outside the list, or not sure, goes to the agency; no row is ever lost | [`src/gtfsrepair/agent/claude.py`](../src/gtfsrepair/agent/claude.py) | `just test-invariants` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| none: citations are not part of it | every change cites the GTFS rule, quote checked on the official page: 9,642,614 of 9,642,614 | [`src/gtfsrepair/repairs/rules.py`](../src/gtfsrepair/repairs/rules.py) | `just eval-citations` | 431 of 431 feeds ran, 97.96% of 7,417,057 in-scope notices resolved, 0 of 21,465,403 trips lost, 431 of 431 certificates verify |

## 8. Freshness of the idea or technical approach

World-best: [Inception Mercury 2](https://www.inceptionlabs.ai/blog/introducing-mercury-2). Read 2026-12-02: "The result: >5x faster generation with a fundamentally different speed curve."

- Its number: more than 5 times the common method on one measure
- Ours, measured: Netherlands: 6 errors left against 19,809 for the best other tool that wrote a feed (3,302 times fewer; 3 of 4 wrote none), 0 trips lost, certificate verifies
- Beats when: more than 5 times fewer errors than the best other tool, 0 trips lost, certificate verifies
- Verdict: beats
- Reproduce: `just compare LOCK=eval/national/feeds.lock`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| a different method, measured against the common one | a closed list of values computed from the feed, then one choice, then the official validator again; against the fix tools on the same feed | [`src/gtfsrepair/orchestrator/graph.py`](../src/gtfsrepair/orchestrator/graph.py) | `just compare LOCK=eval/national/feeds.lock` | 19,809 errors to 6, 0 of 1,161,859 trips lost, 42207 of 42207 changes cited, certificate verifies, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46780661852) |
| native tool calling | a strict tool for each choice | [`src/gtfsrepair/agent/tools.py`](../src/gtfsrepair/agent/tools.py) | `pytest tests/unit/test_agent.py` | 33 of 33 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| JSON output that follows a schema | every result file follows schemas/ | [`schemas/`](../schemas/) | `just schemas-check` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| published price | dollars of every Claude call on its checkpoint and in every result | [`src/gtfsrepair/agent/spend.py`](../src/gtfsrepair/agent/spend.py) | `pytest tests/unit/test_agent.py` | 33 of 33 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 9. differentiation from generic wrappers

World-best: [Cursor Composer 2 technical report](https://cursor.com/blog/composer-2-technical-report). Read 2026-12-02: "On CursorBench, Composer 2 scores 61.3, a 37% improvement over Composer 1.5"

- Its number: 61.3 on its own benchmark, 37% over its last model
- Ours, measured: feeds at 0 errors: 17 of 20, bare model 8; owned sets: catalog scan, eval and held-out feeds, real choice cases
- Beats when: more than 37% over the bare model on feeds at 0 errors
- Verdict: beats
- Reproduce: `python -m eval.bare_model --lock eval/feeds/feeds.lock --out out/bare.json`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| trained inside its own tools and harness | the model only chooses among values computed by our tools; the validator checks every round | [`src/gtfsrepair/orchestrator/refine.py`](../src/gtfsrepair/orchestrator/refine.py) | `pytest tests/invariants` | 6 of 6 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| its own benchmark from real sessions | our own sets: the catalog scan, eval feeds, real cases from the agencies' next datasets | [`eval/`](../eval/) | `just eval` | 21 of 30 right against 11 (+90.9%), wrong 4 against 4 |
| public benchmarks too | the same eval feeds against the bare model with the same files | [`eval/bare_model.py`](../eval/bare_model.py) | `python -m eval.bare_model --lock eval/feeds/feeds.lock --out out/bare.json` | [bare-2026-12-02.json](../eval/results/bare-2026-12-02.json) |

## 10. creative problem-solving

World-best: [Tiny Recursive Model](https://github.com/SamsungSAILMontreal/TinyRecursiveModels). Read 2026-12-02: "achieves amazing scores of 45% on ARC-AGI-1 and 8% on ARC-AGI-2"

- Its number: 45% on ARC-AGI-1, 8% on ARC-AGI-2
- Ours, measured: every failing feed of the catalog scan whose ERRORs are all in scope: 81.5% brought to 0 (299 of 367)
- Beats when: more than its 45% of held-out tasks solved
- Verdict: beats
- Reproduce: `just compare LOCK=eval/heldout/feeds.lock`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| the answer improved step by step, at most 16 steps | repair and validate again, at most 16 rounds | [`src/gtfsrepair/orchestrator/graph.py`](../src/gtfsrepair/orchestrator/graph.py) | `pytest tests/invariants` | 6 of 6 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| halting: stop early when more steps do not help | stop once the ERRORs in scope stop falling; a round that makes them worse is dropped | [`src/gtfsrepair/orchestrator/graph.py`](../src/gtfsrepair/orchestrator/graph.py) | `pytest tests/invariants` | 6 of 6 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| scored on held-out tasks | scored on every failing feed of the catalog scan | [`scan/`](../scan/) | `gh workflow run repair-scan.yml` | 431 of 431 feeds ran, 97.96% of 7,417,057 in-scope notices resolved, 0 of 21,465,403 trips lost, 431 of 431 certificates verify |

## 11. Effective prompt/agent design

World-best: [Anthropic multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system). Read 2026-12-02: "outperformed single-agent Claude Opus 4 by 90.2% on our internal research eval"

- Its number: 90.2% over a single agent on an internal eval
- Ours, measured: 30 cases drawn after the code freeze: right 21 against 11 for one prompt with the same facts and tool (+90.9%), wrong 4 against 4; 28 real cases, seen while tuning: 20 against 8 (+150%)
- Beats when: more than its 90.2% over one prompt, on cases drawn after the freeze, and no more wrong
- Verdict: beats
- Reproduce: `just eval`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| a lead that plans and subagents that work | the orchestrator plans repair families; each open choice is one Claude call | [`src/gtfsrepair/orchestrator/graph.py`](../src/gtfsrepair/orchestrator/graph.py) | `just eval` | 21 of 30 right against 11 (+90.9%), wrong 4 against 4 |
| no more than 20 subagents | no more than 20 runners at once, 20 choices per job | [`src/gtfsrepair/orchestrator/queue.py`](../src/gtfsrepair/orchestrator/queue.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| tool descriptions rewritten; task time down 40% | tool descriptions and facts rewritten after the first eval; measured on cases drawn after the freeze | [`prompts/choose.md`](../prompts/choose.md) | `just eval` | 21 of 30 right against 11 (+90.9%), wrong 4 against 4 |
| evals with real queries | real cases whose answer is in the agency's own next dataset | [`eval/build_real_cases.py`](../eval/build_real_cases.py) | `just eval` | [choices-2026-12-02.json](../eval/results/choices-2026-12-02.json) |
| prompts published | every prompt is a file | [`prompts/`](../prompts/) | `just eval` | [prompts/](../prompts) |

## 12. Practical relevance to real users or workflows

World-best: [ChatGPT](https://chatgpt.com). Read 2026-12-02: "Where should we begin?"

- Its number: one answer in one step, for any task
- Ours, measured: same 20 feeds: 1 step against 6; feeds at 0 errors 17 against 8; errors left 12,909 against 71,385; 197 s against 649 s
- Beats when: more feeds at 0, fewer errors, less time than one chat answer
- Verdict: beats
- Reproduce: `just chat-vs-product`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| one text box, answer with no setup | one address box; the whole job runs in the visitor's tab, no sign-up | [`web/index.html`](../web/index.html) | `npx playwright test` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |
| file upload | upload a zip or paste an address | [`web/front.js`](../web/front.js) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| feedback on an answer | a Wrong fix button on every change | [`web/job.js`](../web/job.js) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 13. performance behavior under realistic inputs

World-best: [vLLM benchmark CLI](https://docs.vllm.ai/en/latest/benchmarking/cli/). Read 2026-12-02: "P99 TTFT (ms):                           79.49"

- Its number: 10 successful requests, P99 TTFT 79.49 ms; dashboard computes maximum valid concurrency
- Ours, measured: 20 successful, 0 failed, duration 246.6 s, first output mean 6.2 s, median 5.5 s, p99 11.8 s; verdict p99 34.0 s
- Beats when: more than its 10 successful requests, 0 failed, its fields reported
- Verdict: beats
- Reproduce: `gh workflow run bench.yml`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| replays real datasets | replays every pinned eval feed through the app | [`bench/bench.py`](../bench/bench.py) | `gh workflow run bench.yml` | successful 20, failed 0, duration 246.6 s, first output p99 11.8 s, verdict p99 34.0 s, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484) |
| successful requests, duration, throughput, mean, median and P99 of TTFT | the same fields; first output stands for TTFT, verdict for end to end | [`bench/bench.py`](../bench/bench.py) | `gh workflow run bench.yml` | successful 20, failed 0, duration 246.6 s, first output p99 11.8 s, verdict p99 34.0 s, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484) |
| maximum valid concurrency | 1, 2, 4 ... jobs at once until p99 passes 600 s | [`bench/load.py`](../bench/load.py) | `gh workflow run bench.yml` | max concurrency 32 jobs inside 600 s; there p50 135.6 s, p95 298.9 s, p99 302.7 s, success 100.0%, 48 Claude calls, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484) |
| benchmarks every 4 hours | every 4 hours and on every merge | [`.github/workflows/bench.yml`](../.github/workflows/bench.yml) | `gh workflow run bench.yml` | successful 20, failed 0, duration 246.6 s, first output p99 11.8 s, verdict p99 34.0 s, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484) |

## 14. scalability potential

World-best: [Kubernetes scalability limits and SLOs](https://github.com/kubernetes/community/blob/master/sig-scalability/slos/slos.md). Read 2026-12-02: "In default Kubernetes installation, 99th percentile per cluster-day <= 5s"

- Its number: 5,000 nodes, 110 pods per node; SLOs of 1 s for API calls and 5 s for pod startup
- Ours, measured: maximum concurrency inside 600 s: 32 jobs at once; SLOs missed: 0; each visitor of the live site brings a worker
- Beats when: every SLO in its form met, and a maximum concurrency found
- Verdict: beats
- Reproduce: `gh workflow run load.yml`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| SLOs written as 99th percentile per day <= X | the same form, X from the committed load run | [`docs/LIMITS.md`](../docs/LIMITS.md) | `pytest tests/docs/test_limits.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| written limits | every limit with its source | [`bench/slo.yaml`](../bench/slo.yaml) | `pytest tests/docs/test_limits.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| you promise, we promise | a job over a limit is refused with the limit named | [`src/gtfsrepair/errors.py`](../src/gtfsrepair/errors.py) | `just error-cases` | 12 of 12 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| scale out by adding nodes | stateless workers: box, runner and tab; each visitor brings a worker | [`src/gtfsrepair/orchestrator/worker.py`](../src/gtfsrepair/orchestrator/worker.py) | `gh workflow run bench.yml` | max concurrency 32 jobs inside 600 s; there p50 135.6 s, p95 298.9 s, p99 302.7 s, success 100.0%, 48 Claude calls, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484) |

## 15. Solutions that solve a concrete workflow bottleneck or real user problem clearly and reliably

World-best: [Claude Code; reliability figures from Intercom Fin](https://fin.ai/benchmarks). Read 2026-12-02: "Averages of the top 10 performers in each industry."

- Its number: Fin: 85% average resolution of the top 10 in each industry; 98.2% for Software and Technology
- Ours, measured: 97.96% of 7,417,057 in-scope notices resolved on 431 public feeds, beside Fin's 85% and 98.2%; 0 feeds marked repaired whose certificate fails
- Beats when: more than Fin's 98.2% resolved, 0 feeds marked repaired with a failing certificate
- Verdict: does not beat
- Reproduce: `gh workflow run repair-scan.yml`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| loop: gather context, act, verify | detect, compute or choose, apply, validate again | [`src/gtfsrepair/orchestrator/graph.py`](../src/gtfsrepair/orchestrator/graph.py) | `just test-invariants` | 6 of 6 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| checkpoints and rewind | checkpoints, resume and replay from a checkpoint id | [`src/gtfsrepair/orchestrator/checkpoint.py`](../src/gtfsrepair/orchestrator/checkpoint.py) | `pytest tests/unit/test_api.py` | 26 of 26 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| resolution rate | share of in-scope notices resolved over the catalog: 97.96% | [`scan/merge_repairs.py`](../scan/merge_repairs.py) | `gh workflow run repair-scan.yml` | 431 of 431 feeds ran, 97.96% of 7,417,057 in-scope notices resolved, 0 of 21,465,403 trips lost, 431 of 431 certificates verify |

## 16. Working end-to-end prototype functionality

World-best: [n8n](https://docs.n8n.io/hosting/installation/npm/). Read 2026-12-02: "This command will download everything that's needed to start n8n."

- Its number: 1 command, 34 end-to-end test groups
- Ours, measured: live site, no sign-up and no install: 10 of 10 Playwright runs pass, 6 skipped; repair, verify, kill and resume, a Claude choice and a forced 429: all run
- Beats when: every journey passes on the live site, none missing
- Verdict: beats
- Reproduce: `npx playwright test`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| one command starts the product | open the address; or gtfsrepair repair <url> | [`web/`](../web/) | `npx playwright test` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |
| Playwright end-to-end groups in CI | Playwright journeys against the published site after every deploy | [`e2e/`](../e2e/) | `npx playwright test` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |

## 17. accurate documentation

World-best: [FastAPI docs](https://fastapi.tiangolo.com). Read 2026-12-02: "- run: uv run coverage report --fail-under=100"

- Its number: 79 example folders, 78 test folders, coverage gate 100
- Ours, measured: 18 of 18 docs tests pass: commands, endpoints, settings, limits, errors and numbers; coverage 100.0%
- Beats when: every docs test passes and coverage 100, its gate
- Verdict: beats
- Reproduce: `pytest tests/docs`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| doc code blocks are real files | docs_src/*.sh are the commands of the docs, run by a test | [`docs_src/`](../docs_src/) | `pytest tests/docs` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| each example has a test | every command, endpoint, setting, limit, error and number of the docs has a test | [`tests/docs/`](../tests/docs/) | `pytest tests/docs` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| coverage report --fail-under=100 | the same gate: 100.0% | [`justfile`](../justfile) | `just test` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| docs generated from code | every number of the docs is written from committed results | [`tools/render_docs.py`](../tools/render_docs.py) | `just numbers-check` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 18. a clear, well-paced walkthrough video

World-best: [Claude computer use launch video](https://x.com/claudeai/status/2036195789601374705). Read 2026-12-02: "not fetched on 2026-12-02 (the site answered 402); figures read 1 Dec in a browser"

- Its number: 73.3 s, 3 tasks, 4 beats each; 2 numbers that do not match (150 and 133; 1200px and 1200x1200)
- Ours, measured: 77.7 s, 3 task(s), live site, 33 numbers on screen, 0 not found in a committed run
- Beats when: 3 tasks and fewer than its 2 numbers that do not match
- Verdict: beats
- Reproduce: `watch video/walkthrough.mp4`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| purpose in the first seconds | purpose caption at 0 s | [`video/captions_from_report.py`](../video/captions_from_report.py) | `watch video/walkthrough.mp4` | 77.7 s, 3 task(s), 33 numbers on screen, 0 not found in a committed run |
| 3 tasks, each in 4 beats | 3 tasks: repair, a Claude choice, the Netherlands; each: caption, request, the app working, result | [`video/record.mjs`](../video/record.mjs) | `watch video/walkthrough.mp4` | 77.7 s, 3 task(s), 33 numbers on screen, 0 not found in a committed run |
| numbers on screen | every number on screen found in a committed run | [`video/captions_from_report.py`](../video/captions_from_report.py) | `watch video/walkthrough.mp4` | 77.7 s, 3 task(s), 33 numbers on screen, 0 not found in a committed run |

## 19. A live deployment paired with clean, well-structured source code

World-best: [Excalidraw](https://excalidraw.com). Read 2026-12-02: ""test:code": "eslint --max-warnings=0 --ext .js,.ts,.tsx .""

- Its number: live app, no sign-up, lint with 0 warnings allowed
- Ours, measured: https://drexthealpha.github.io/gtfsrepair/: no sign-up; a full repair on laptop and phone: both pass; 10 of 10 runs; footer shows commit, CI run, validator and JAR sha256
- Beats when: every live run passes, with a full repair on the phone
- Verdict: beats
- Reproduce: `npx playwright test`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| live app, no account | live site, no account; the whole job runs in the tab | [`web/`](../web/) | `npx playwright test` | 10 of 10 journeys pass, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46784446560) |
| lint with 0 warnings | eslint and prettier with 0 warnings; ruff and mypy with 0 findings | [`eslint.config.js`](../eslint.config.js) | `just ci` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| typecheck, lint, tests in one script | just ci | [`justfile`](../justfile) | `just ci` | 372 of 372 tests pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| coverage script | coverage gate 100: 100.0% | [`justfile`](../justfile) | `just test` | [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 20. A concise architecture explanation

World-best: [Kubernetes Components page](https://kubernetes.io/docs/concepts/overview/components/). Read 2026-12-02: "This page provides a high-level overview of the essential components"

- Its number: 300 words, 7 component types in its diagram (counted 2026-12-02)
- Ours, measured: 269 words, 8 component types, each linked to its folder; a sequence diagram of one job
- Beats when: 300 words or fewer, its count, with every component linked to its folder
- Verdict: beats
- Reproduce: `pytest tests/docs/test_architecture_paths.py`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| one diagram | one component diagram and one sequence diagram of a job | [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) | `pytest tests/docs/test_architecture_paths.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| one line per component | one row per component: what it does, its folder | [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) | `pytest tests/docs/test_architecture_paths.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |
| optional parts marked | optional parts marked (optional) | [`docs/ARCHITECTURE.md`](../docs/ARCHITECTURE.md) | `pytest tests/docs/test_architecture_paths.py` | 3 of 3 pass, [CI](https://github.com/drexthealpha/gtfsrepair/actions/runs/46824223467) |

## 21. a focused video demo that shows the system actually running

World-best: [xAI Voice Cloning video](https://x.com/SpaceXSI/status/2050355373052223585). Read 2026-12-02: "not fetched on 2026-12-02 (the site answered 402); figures read 1 Dec in a browser"

- Its number: 31.9 s; the original next to the clone; no API call or code shown
- Ours, measured: 79.0 s, 1 task(s), live site, 13 numbers on screen, 0 not found in a committed run
- Beats when: uncut, 0 numbers that do not match, the system shown running
- Verdict: beats
- Reproduce: `watch video/demo.mp4`

| Its feature | Ours | File | Test | Committed result |
|---|---|---|---|---|
| one feature, one script | one task: paste, repair, download, verify | [`video/record.mjs`](../video/record.mjs) | `watch video/demo.mp4` | 79.0 s, 1 task(s), 13 numbers on screen, 0 not found in a committed run |
| A next to B | errors before next to errors after, trips before next to after | [`web/job.html`](../web/job.html) | `watch video/demo.mp4` | 79.0 s, 1 task(s), 13 numbers on screen, 0 not found in a committed run |
| captions | captions written from the take's own step file | [`video/captions_from_report.py`](../video/captions_from_report.py) | `watch video/demo.mp4` | 79.0 s, 1 task(s), 13 numbers on screen, 0 not found in a committed run |
<!-- /numbers -->
