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
| run | seconds | errors left | within 1200 s |
|---|---:|---:|---|
| [GitHub runner, 16 GB, heap 12g (compare.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46780661852) | 1222.7 | 6 | no |
| [GitHub runner, 16 GB, heap 12g (bench.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46783067696) | 772.7 | 7 | yes |
| [GitHub runner, 16 GB, heap 10g (record.yml)](https://github.com/drexthealpha/gtfsrepair/actions/runs/46781088332) | 1060.6 | 6 | yes |

The Netherlands has not been measured with the box's own 3 GB heap yet.
<!-- /numbers -->

## What breaks first

1. CPU of the small slots: jobs per hour stay flat from 5 to 20 jobs at once, so the queue grows, not the error count.
2. Memory of the large slot: 3 GB of heap on the box; the Netherlands runs above had 10 to 12 GB.
3. SQLite allows one writer at a time; the load test writes far below what it can take.
4. Claude tokens per minute of the key's tier.
5. 20 runners at once.

In a browser tab every visitor brings their own CPU and memory, so visitors add no load to any of these.

## Scaling

Workers are stateless: box, runner and tab read inputs by sha256 and write checkpoints to the one owner. Adding a runner adds capacity. `.github/workflows/load.yml` runs 1, 5, 10 and 20 jobs at once.
