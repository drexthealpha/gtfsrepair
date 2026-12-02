# Limits and SLOs

Every number is a published number of another product, with its link, or a result of a committed run. `tests/docs/test_limits.py` compares this page with `bench/slo.yaml` and the code.

## Limits the code enforces

| Limit | Value | Source |
|---|---|---|
| Requests per user | 20 per minute (`requests_per_minute`), 50 per day (`requests_per_day`) | [OpenRouter free tier](https://openrouter.ai/docs/api/reference/limits) |
| On 429 | X-RateLimit-Limit, X-RateLimit-Remaining, X-RateLimit-Reset; `GET /api/limits` shows used, limit and remaining | [OpenRouter](https://openrouter.ai/docs/api/reference/limits) |
| Every HTTP call, Claude call and validator run | 600 s (`time_limit_s`), connect 5 s | [OpenAI Python SDK defaults](https://github.com/openai/openai-python/blob/main/src/openai/_constants.py) |
| Retries | 2, waits 0.5 to 8 s, Retry-After up to 120 s | same file |
| Rounds per job | 16 (`max_rounds`), fewer once the ERRORs stop falling | [Tiny Recursive Model, N_sup = 16](https://arxiv.org/abs/2510.04871) |
| Runners at once | 20 (`max_runners`) | [Anthropic research lead prompt: no more than 20 subagents](https://github.com/anthropics/claude-cookbooks/blob/main/patterns/agents/prompts/research_lead_agent.md) |
| Choices per job | 20 | same prompt |
| Rule sentences per lookup | 3 | [OpenAI Agents SDK file search example, max_num_results=3](https://github.com/openai/openai-agents-python/blob/main/examples/tools/file_search.py) |
| Waiting small jobs kept on the box | 0 (`overflow_after`): a job with no free slot goes to a runner | |
| Small slots on 4 vCPU / 8 GB | 2 (`small_slots`), validator heap 768m (`small_heap`) | memory of the measured runs below |
| Large slots on 4 vCPU / 8 GB | 1 (`large_slots`), validator heap 3g (`large_heap`) | the Netherlands in an 8 GB container, below |
| Small slot, zip up to | 40 MB (`small_zip_mb`) | |
| Box, zip up to | 320 MB (`box_zip_mb`); larger feeds go to a runner | |
| Feed address, zip | 1400 MB (`feed_zip_mb`) | |
| Upload | 200 MB (`upload_mb`) | |
| Feed in a browser tab | 25 MB | |

## SLOs

Written as [Kubernetes sig-scalability](https://github.com/kubernetes/community/blob/master/sig-scalability/slos/slos.md) writes them, beside its own: "99th percentile per cluster-day <= 5s" for pod startup, and 1 s, in the same form, for API calls. X is the p99 of the committed load run.

<!-- numbers:slos -->
| SLO | value |
|---|---|
| Job to verdict with 1 at once | 99th percentile per day <= 9.6 s (`p99_s_1`) |
| Job to verdict with 2 at once | 99th percentile per day <= 18.5 s (`p99_s_2`) |
| Job to verdict with 4 at once | 99th percentile per day <= 36.3 s (`p99_s_4`) |
| Job to verdict with 8 at once | 99th percentile per day <= 72.4 s (`p99_s_8`) |
| Job to verdict with 16 at once | 99th percentile per day <= 144.9 s (`p99_s_16`) |
| Job to verdict with 32 at once | 99th percentile per day <= 302.7 s (`p99_s_32`) |
| Kubernetes, pod startup | 99th percentile per cluster-day <= 5 s |
| Kubernetes, API call | 99th percentile per cluster-day <= 1 s |
<!-- /numbers -->

## Measured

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

<!-- numbers:bench -->
GitHub runner, 4 vCPU 16 GB, 2026-12-02.

| zip size | inputs | jobs that ended with a verdict | first output p99 s | total mean s | total p99 s | errors |
|---|---:|---:|---:|---:|---:|---:|
| under 40 MB | 20 | 20 | 11.8 | 12.3 | 34.0 | 57,957 to 12,909 |

Peak memory 793 MB, $0.0235 in all.

| feed | zip MB | total s | errors |
|---|---:|---:|---:|
| tdg-82340 | 1.8 | 10.3 | 4 to 0 |
| mdb-3377 | 3.9 | 15.8 | 12 to 0 |
| tdg-82663 | 1.2 | 11.3 | 18 to 0 |
| mdb-509 | 3.3 | 15.3 | 227 to 0 |
| jbda-minamishinshu-Minamishinshu-Nanbu-1 | 0.3 | 6.7 | 121 to 0 |
| jbda-nagahamacity-nishiazaiodekakewagon | 0.0 | 6.2 | 15 to 0 |
| ntd-50386 | 0.0 | 5.7 | 23 to 0 |
| mdb-1316 | 0.0 | 7.3 | 149 to 148 |
| jbda-sankobus-sankobus | 6.3 | 34.0 | 3 to 0 |
| tdg-80245 | 1.4 | 18.8 | 3,853 to 0 |
| mdb-895 | 15.3 | 19.4 | 3 to 0 |
| tdg-81394 | 2.6 | 15.3 | 38,508 to 0 |
| mdb-3131 | 6.7 | 17.9 | 22 to 0 |
| mdb-2149 | 0.0 | 6.2 | 48 to 0 |
| mdb-521 | 4.1 | 17.9 | 218 to 0 |
| tdg-83915 | 0.0 | 6.8 | 1,477 to 0 |
| mdb-1331 | 0.3 | 11.8 | 12,716 to 12,716 |
| jbda-nagano-kawakamivillage-kawakamibus | 0.0 | 6.8 | 51 to 0 |
| mdb-3470 | 0.0 | 5.7 | 439 to 45 |
| ntd-50209 | 0.2 | 7.3 | 50 to 0 |
<!-- /numbers -->

<!-- numbers:tab -->
GitHub runner, 4 vCPU 16 GB, Chromium, 2026-12-02.

| in a browser tab, seconds after the click | job page | errors before | errors after | verified |
|---|---:|---:|---:|---:|
| Lons, cold | 2.7 | 37.7 | 52.5 | 67.1 |
| Lons, warm | 2.1 | 34.2 | 48.7 | 63.3 |
| Big Blue Bus, warm | 2 | 51.5 | 83.5 | 116.3 |
<!-- /numbers -->

### The Netherlands, every run

The same pinned feed, run several times.

<!-- numbers:national_runs -->
| run | seconds | errors left |
|---|---:|---:|
| [GitHub runner, 16 GB, heap 12g (compare.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46780661852) | 1222.7 | 6 |
| [GitHub runner, 16 GB, heap 10g (record.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46781088332) | 1060.6 | 6 |
| [container of 4 CPU and 8 GB, the box's own heap (image.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46811769006) | 978 | 6 |
<!-- /numbers -->

## What breaks first

1. CPU of the small slots: jobs per hour stay flat from 5 to 20 jobs at once, so the queue grows, not the error count.
2. Memory of the large slot: 3 GB of heap on the box; the Netherlands ran with it in an 8 GB container.
3. SQLite allows one writer at a time; the load test writes far below what it can take.
4. Claude tokens per minute of the key's tier.
5. 20 runners at once.

In a browser tab every visitor brings their own CPU and memory, so visitors add no load to any of these.

## Scaling

Workers are stateless: box, runner and tab read inputs by sha256 and write checkpoints to the one owner. Adding a runner adds capacity. `.github/workflows/load.yml` runs 1, 5, 10 and 20 jobs at once.
