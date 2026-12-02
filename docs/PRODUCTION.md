# Production

## 1. Configuration

| Variable | Meaning |
|---|---|
| `ANTHROPIC_API_KEY` | read only by the Anthropic SDK; without it choices go to the agency |
| `CLAUDE_MONTHLY_CAP_USD` | dollars per month; calls stop at 90% of it; unset refuses all calls |
| `CLAUDE_DAILY_CAP_USD` | dollars per day; unset refuses all calls |
| `CLAUDE_CAP_SHARES` | number of parallel runners that split the two caps; default 1 |
| `GITHUB_DISPATCH_TOKEN` | fine-grained token with Actions write, to start runners |
| `WORKER_SECRET` | secret shared by the box and the runners, to sign each job's challenge |
| `AGENT37_PUBLIC_URL` | public address of the live app, given to runners |
| `GTFSREPAIR_REPO` | owner/name of the repository whose runners take large jobs |
| `GTFSREPAIR_DATA` | folder for the database and the blobs; default data |
| `GTFSREPAIR_JAR` | path of the validator JAR; default ~/.cache/gtfsrepair/validator.jar |
| `GTFSREPAIR_HEAP` | validator heap of a large worker, such as 10g on a runner |
| `GTFSREPAIR_OVERFLOW` | waiting small jobs kept on the box; default 0: a job with no free slot goes to a runner |
| `GTFSREPAIR_CASSETTES` | folder that records each Claude reply; a recorded one is replayed |
| `GTFSREPAIR_WORKERS` | small jobs that run at once on this host; default 2; 0 queues jobs without running them, as in a load test of job intake |
| `GTFSREPAIR_ALLOW_PRIVATE` | 1 allows feed addresses on private networks, for tests |
| `GTFSREPAIR_COMMIT` | commit shown in the footer |
| `GTFSREPAIR_IMAGE` | template revision and image digest shown in the footer |

- Logs are JSON lines on stdout (`src/gtfsrepair/jsonlog.py`). A value shaped like a key is removed before it is written.
- Every HTTP call, Claude call and validator run is cut at 600 s, connect 5 s: the defaults of the OpenAI Python SDK.
- The validator JAR is pinned by sha256 and refused otherwise.

## 2. Sizing

1 large slot (validator heap 3 GB) and 2 small slots (768 MB) on 4 vCPU and 8 GB. Measured numbers are in [LIMITS.md](LIMITS.md). The image of `deploy/Dockerfile`, also under gVisor:

<!-- numbers:image -->
GitHub runner, container limited to 4 CPU and 8 GB, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46731715581).

| runtime | idle app MB | Big Blue Bus to verdict s | verify s |
|---|---:|---:|---:|
| runc | 41.16 | 6.2 | 2.9 |
| gVisor (runsc 20261123.2) | 77.96 | 11.2 | 4.6 |
<!-- /numbers -->

## 3. State

SQLite in WAL mode with full sync, and files by sha256, under `GTFSREPAIR_DATA`. The schema is made on start; there is no migration step. Only the app writes job state; runners post to it.

## 4. Health

| Endpoint | Answer |
|---|---|
| `GET /health/liveliness` | 200; 503 while stopping |
| `GET /health/readiness` | 200 when the store (SQLite) is writable, the JAR matches and Java runs; else 503 with the failed check, as LiteLLM's readiness is 503 when its database is down. Claude is not part of it, so a Claude outage never marks the app down |
| `GET /health/models` | each Claude model healthy or unhealthy from its last real call, and the state of the caps; always 200 |
| `GET /api/version` | commit, image, validator version and JAR sha256 |

On GitHub Pages the host is the visitor's tab: [health.html](https://drexthealpha.github.io/gtfsrepair/health.html) runs the same checks there (site, JAR sha256, Python, Java, storage, feed host) and names the failed one. There is no server to fail: [pages.yml](../.github/workflows/pages.yml) runs the browser journeys against the published address after every deploy. For the server, [server.yml](../.github/workflows/server.yml) calls the three endpoints every 30 minutes from outside once the repository variable `AGENT37_PUBLIC_URL` is set, since a stopped app cannot report itself. `load.yml` and `bench.yml` take the same address as their `url` input.

## 5. Release and rollback

The Pages deploy job needs the CI job of the same commit ([pages.yml](../.github/workflows/pages.yml)), so a commit with a failing test is not published. The footer shows commit, CI run, validator version and JAR sha256. Pages: `git revert <commit>` and push, or re-run the Pages workflow of an earlier commit. Agent37 (the planned server host, not running today): instances pin a template revision; rollback is one call to update the instance to the earlier revision.

## 6. Spend

Three caps: a spend limit on the Anthropic workspace, the monthly and daily caps of the app ledger, and per-user limits. A call is refused before it is made when its worst case passes a cap. `tests/unit/test_agent.py` proves a $0 cap makes no call.

## 7. Load, measured

<!-- numbers:load -->
GitHub runner, 4 vCPU 16 GB, 4 CPU, Linux x86_64, workers: box: 2 small and 1 large slot; runners: up to 20, 2026-12-02, feeds: big-blue-bus, dk-bus-dunkerque, [run](https://github.com/drexthealpha/gtfsrepair/actions/runs/46818706484). Maximum concurrency with p99 inside 600 s: 32 jobs at once.

| users | warmup s | run length s | p50 s | p95 s | p99 s | success rate | jobs per hour | peak MB | Claude calls | dollars per feed |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 9.6 | 9.6 | 9.6 | 9.6 | 9.6 | 100.0% | 374 | 518 | 1 | 0.00014 |
| 2 | 9.6 | 18.5 | 14.4 | 18.5 | 18.5 | 100.0% | 390 | 922 | 3 | 0.00265 |
| 4 | 9.6 | 36.3 | 15.9 | 36.3 | 36.3 | 100.0% | 397 | 981 | 6 | 0.00265 |
| 8 | 9.6 | 72.4 | 31.6 | 72.4 | 72.4 | 100.0% | 398 | 973 | 12 | 0.00265 |
| 16 | 9.6 | 144.9 | 64.7 | 144.9 | 144.9 | 100.0% | 397 | 996 | 24 | 0.00265 |
| 32 | 9.6 | 302.7 | 135.6 | 298.9 | 302.7 | 100.0% | 381 | 1,063 | 48 | 0.00265 |
| 64 | 9.6 | 626.1 | 286.0 | 602.4 | 626.1 | 100.0% | 368 | 1,104 | 96 | 0.00265 |
<!-- /numbers -->

These runs call no mock: the official validator, the real repair tools and the real store run for every job. Dollars are what the ledger recorded.

## 8. Every endpoint

`/`, `/index.html`, `/jobs/{job_id}`, `/jobs/{job_id}/trace`, `/api/jobs`, `/api/uploads`, `/api/jobs/{job_id}`, `/api/jobs/{job_id}/events`, `/api/jobs/{job_id}/trace`, `/api/jobs/{job_id}/changes`, `/api/jobs/{job_id}/files/{name}`, `/api/jobs/{job_id}/kill`, `/api/jobs/{job_id}/resume`, `/api/jobs/{job_id}/replay`, `/api/limits`, `/api/jobs/{job_id}/verify`, `/api/jobs/{job_id}/feedback/{change_id}`, `/api/version`, `/health/liveliness`, `/health/readiness`, `/health/models`, `/internal/jobs/{job_id}/hello`, `/internal/jobs/{job_id}/claim`, `/internal/jobs/{job_id}/checkpoints`, `/internal/jobs/{job_id}/events`, `/internal/jobs/{job_id}/blobs/{digest}`, `/internal/jobs/{job_id}/finish`. `POST /api/jobs?fault=` forces a fault on a demo feed. `POST /api/jobs/{job_id}/replay?checkpoint=<id>` starts a new job that keeps every checkpoint up to that id and runs the rest again, as LangGraph replays from a `checkpoint_id`.

## 9. Check before release

Run `just ci`, `python -m scripts.faults`, `python -m eval.edge_cases.run --url <address>` and `npx playwright test`. Confirm `CLAUDE_DAILY_CAP_USD` is set and `/health/readiness` is 200.
