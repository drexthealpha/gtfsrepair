# Limits and goals

Every number is measured by a committed run or is a limit the code enforces. `tests/docs/test_limits.py` compares this page with `bench/slo.yaml` and the code.

## Limits the code enforces

| Limit | Value |
|---|---|
| Feed address, zip | 1400 MB (`feed_zip_mb`) |
| Upload | 200 MB (`upload_mb`) |
| Feed in a browser tab | 25 MB |
| Small slot, zip up to | 40 MB (`small_zip_mb`) |
| Box, zip up to | 320 MB (`box_zip_mb`); larger feeds go to a runner |
| Small slots on 4 vCPU / 8 GB | 2 (`small_slots`), validator heap 768m (`small_heap`) |
| Large slots on 4 vCPU / 8 GB | 1 (`large_slots`), validator heap 3g (`large_heap`) |
| Waiting small jobs before overflow to runners | 4 (`overflow_after`) |
| Jobs per user | 1 running, 5 per day (`jobs_per_day`) |
| Choices per job | 60 |
| Rounds per job | 5 |
| Runners | 20 at once, 6 hours per job ([GitHub](https://docs.github.com/en/actions/reference/limits)) |

## Goals

| Goal | Value |
|---|---|
| Small feed to verdict, p99, 1 job | 15 s (`small_verdict_p99_s_1`) |
| 5 jobs at once | 60 s (`small_verdict_p99_s_5`) |
| 10 jobs at once | 120 s (`small_verdict_p99_s_10`) |
| 20 jobs at once, no overflow | 240 s (`small_verdict_p99_s_20`) |
| Overflow job to verdict, p99 | 180 s (`overflow_verdict_p99_s`) |
| Netherlands, all rounds | 1200 s (`netherlands_total_s`) |
| Small jobs at once | 20 (`small_jobs_at_once`) |
| Errors at that level | 0 (`error_rate`) |
| Dollars per small feed | 0.05 (`dollars_per_small_feed`) |

You promise to stay inside the limits; we promise that jobs inside them complete. A job over a limit is refused with the limit named. `python -m bench.load` fails when a goal is missed.

## Measured

<!-- numbers:load -->
GitHub runner, 4 vCPU 16 GB, 2026-12-01, Big Blue Bus.

| jobs at once | errors | p50 s | p99 s | jobs per hour | checkpoints per s | peak MB | dollars per feed |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 7.0 | 7.0 | 517 | 1.7 | 523 | 0.0000 |
| 5 | 0 | 19.4 | 25.3 | 711 | 2.4 | 1,033 | 0.0000 |
| 10 | 0 | 28.4 | 47.4 | 759 | 2.5 | 965 | 0.0000 |
| 20 | 0 | 50.0 | 98.1 | 734 | 2.4 | 989 | 0.0000 |
<!-- /numbers -->

<!-- numbers:bench -->
GitHub runner, 4 vCPU 16 GB, 2026-12-01.

| measure | result |
|---|---:|
| inputs | 24 |
| successes | 24 |
| failures | 0 |
| first output mean s | 4.2 |
| first output p99 s | 8.3 |
| total mean s | 8.1 |
| total p99 s | 20.9 |
| peak memory mb | 11,292 |
| dollars | 0.0 |

| large feed | zip MB | total s | errors |
|---|---:|---:|---:|
| mdb-1077 | 295.9 | 788.9 | 19,809 to 23 |
| mdb-1090 | 335.2 | 361.3 | 0 to 0 |
| mdb-3215 | 620.8 | 1213.2 | 18,471 to 18,471 |
| mdb-2014 | 1344.6 | 705.7 | 0 to 0 |
<!-- /numbers -->

<!-- numbers:tab -->
GitHub runner, 4 vCPU 16 GB, Chromium, 2026-12-01.

| in a browser tab, seconds after the click | job page | errors before | errors after | verified |
|---|---:|---:|---:|---:|
| Lons, cold | 2.6 | 43.1 | 43.1 | 57.7 |
| Lons, warm | 1.9 | 36.3 | 36.3 | 50.8 |
| Big Blue Bus, warm | 2.1 | 38.6 | 71.5 | 104.7 |
<!-- /numbers -->

## What breaks first

1. CPU of the small slots: jobs per hour stay flat from 5 to 20 jobs at once, so the queue grows, not the error count.
2. Memory of the large slot: the validator needs a 3 GB heap for the Netherlands (2 GB runs out of memory).
3. SQLite allows one writer at a time; the load test writes far below what it can take.
4. Claude tokens per minute of the key's tier.
5. 20 runners at once.

In a browser tab every visitor brings their own CPU and memory, so visitors add no load to any of these.

## Scaling

Workers are stateless: box, runner and tab read inputs by sha256 and write checkpoints to the one owner. Adding a runner adds capacity. `.github/workflows/load.yml` runs 1, 5, 10 and 20 jobs at once.
