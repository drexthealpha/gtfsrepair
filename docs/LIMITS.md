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

The overflow goal needs a running server that sends jobs to runners. No server is running today, so it has not been measured; every other goal is measured below.

You promise to stay inside the limits; we promise that jobs inside them complete. A job over a limit is refused with the limit named. `python -m bench.load` fails when a goal is missed.

## Measured

<!-- numbers:load -->
GitHub runner, 4 vCPU 16 GB, 2026-12-02, feeds: big-blue-bus, dk-bus-dunkerque.

| jobs at once | errors | p50 s | p99 s | jobs per hour | checkpoints per s | peak MB | Claude calls | dollars per feed |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0 | 10.3 | 10.3 | 351 | 1.2 | 526 | 1 | 0.0001 |
| 5 | 0 | 30.5 | 50.3 | 358 | 1.2 | 971 | 7 | 0.0022 |
| 10 | 0 | 47.5 | 98.7 | 365 | 1.3 | 1,032 | 15 | 0.0027 |
| 20 | 0 | 88.6 | 209.3 | 344 | 1.2 | 1,041 | 30 | 0.0027 |
<!-- /numbers -->

<!-- numbers:bench -->
GitHub runner, 4 vCPU 16 GB, 2026-12-01.

| zip size | inputs | jobs that ended with a verdict | first output p99 s | total mean s | total p99 s | errors |
|---|---:|---:|---:|---:|---:|---:|
| under 40 MB | 20 | 20 | 8.3 | 8.1 | 20.9 | 57,957 to 12,961 |
| 40 MB and over | 4 | 4 | 110.7 | 767.3 | 1213.2 | 38,280 to 18,494 |

Peak memory 11,292 MB, $0.0000 in all.

| feed | zip MB | total s | errors |
|---|---:|---:|---:|
| tdg-82340 | 1.8 | 7.3 | 4 to 0 |
| mdb-3377 | 3.9 | 11.3 | 12 to 0 |
| tdg-82663 | 1.2 | 7.8 | 18 to 0 |
| mdb-509 | 3.3 | 8.8 | 227 to 25 |
| jbda-minamishinshu-Minamishinshu-Nanbu-1 | 0.3 | 4.7 | 121 to 0 |
| jbda-nagahamacity-nishiazaiodekakewagon | 0.0 | 4.3 | 15 to 0 |
| ntd-50386 | 0.0 | 3.6 | 23 to 0 |
| mdb-1316 | 0.0 | 4.6 | 149 to 148 |
| jbda-sankobus-sankobus | 6.3 | 20.9 | 3 to 1 |
| tdg-80245 | 1.4 | 11.2 | 3,853 to 26 |
| mdb-895 | 15.3 | 13.3 | 3 to 0 |
| tdg-81394 | 2.6 | 10.3 | 38,508 to 0 |
| mdb-3131 | 6.7 | 14.7 | 22 to 0 |
| mdb-2149 | 0.0 | 4.2 | 48 to 0 |
| mdb-521 | 4.1 | 11.8 | 218 to 0 |
| tdg-83915 | 0.0 | 4.7 | 1,477 to 0 |
| mdb-1331 | 0.3 | 6.2 | 12,716 to 12,716 |
| jbda-nagano-kawakamivillage-kawakamibus | 0.0 | 4.1 | 51 to 0 |
| mdb-3470 | 0.0 | 3.7 | 439 to 45 |
| ntd-50209 | 0.2 | 4.1 | 50 to 0 |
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
