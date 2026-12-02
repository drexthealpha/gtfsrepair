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
Not set yet: the load run of the current code is not committed.
<!-- /numbers -->

## Measured

<!-- numbers:load -->
The last load run (2026-12-02) predates the current load test.
<!-- /numbers -->

<!-- numbers:bench -->
GitHub runner, 4 vCPU 16 GB, 2026-12-02.

| zip size | inputs | jobs that ended with a verdict | first output p99 s | total mean s | total p99 s | errors |
|---|---:|---:|---:|---:|---:|---:|
| under 40 MB | 20 | 20 | 7.7 | 8.6 | 22.8 | 57,957 to 12,909 |
| 40 MB and over | 4 | 4 | 104.1 | 740.4 | 1521.7 | 38,280 to 18,372 |

Peak memory 12,522 MB, $0.1827 in all.

| feed | zip MB | total s | errors |
|---|---:|---:|---:|
| tdg-82340 | 1.8 | 8.2 | 4 to 0 |
| mdb-3377 | 3.9 | 10.2 | 12 to 0 |
| tdg-82663 | 1.2 | 7.2 | 18 to 0 |
| mdb-509 | 3.3 | 11.7 | 227 to 0 |
| jbda-minamishinshu-Minamishinshu-Nanbu-1 | 0.3 | 5.2 | 121 to 0 |
| jbda-nagahamacity-nishiazaiodekakewagon | 0.0 | 4.3 | 15 to 0 |
| ntd-50386 | 0.0 | 4.1 | 23 to 0 |
| mdb-1316 | 0.0 | 5.2 | 149 to 148 |
| jbda-sankobus-sankobus | 6.3 | 22.8 | 3 to 0 |
| tdg-80245 | 1.4 | 13.7 | 3,853 to 0 |
| mdb-895 | 15.3 | 13.0 | 3 to 0 |
| tdg-81394 | 2.6 | 10.4 | 38,508 to 0 |
| mdb-3131 | 6.7 | 11.7 | 22 to 0 |
| mdb-2149 | 0.0 | 4.7 | 48 to 0 |
| mdb-521 | 4.1 | 11.8 | 218 to 0 |
| tdg-83915 | 0.0 | 4.6 | 1,477 to 0 |
| mdb-1331 | 0.3 | 10.7 | 12,716 to 12,716 |
| jbda-nagano-kawakamivillage-kawakamibus | 0.0 | 4.7 | 51 to 0 |
| mdb-3470 | 0.0 | 4.1 | 439 to 45 |
| ntd-50209 | 0.2 | 4.6 | 50 to 0 |
| mdb-1077 | 295.9 | 772.7 | 19,809 to 7 |
| mdb-1090 | 335.2 | 244.6 | 0 to 0 |
| mdb-3215 | 620.8 | 1521.7 | 18,471 to 18,365 |
| mdb-2014 | 1344.6 | 422.7 | 0 to 0 |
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
| [GitHub runner, 16 GB, heap 12g (bench.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46783067696) | 772.7 | 7 |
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
