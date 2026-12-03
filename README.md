Live app, no sign-up: https://drexthealpha.github.io/gtfsrepair/

<!-- numbers:videos -->
Demo, 5.32 s, one uncut take: [video/demo.mp4](video/demo.mp4). Walkthrough, 12.72 s, 3 tasks: [video/walkthrough.mp4](video/walkthrough.mp4).
<!-- /numbers -->

[![ci](https://github.com/drexthealpha/gtfsrepair/actions/workflows/ci.yml/badge.svg)](https://github.com/drexthealpha/gtfsrepair/actions/workflows/ci.yml) [![e2e](https://github.com/drexthealpha/gtfsrepair/actions/workflows/e2e.yml/badge.svg)](https://github.com/drexthealpha/gtfsrepair/actions/workflows/e2e.yml) [![pages](https://github.com/drexthealpha/gtfsrepair/actions/workflows/pages.yml/badge.svg)](https://github.com/drexthealpha/gtfsrepair/actions/workflows/pages.yml) 

# gtfsrepair

**The bottleneck:** a transit agency's GTFS feed fails the official validator, and someone has to find and fix thousands of rows by hand without losing a trip. Paste the feed: the errors whose answer is in the feed are repaired, every trip is kept, every change is cited to the GTFS rule, the rest is listed for the agency, and a certificate lets anyone re-check it.

| Folder | What is in it |
|---|---|
| [`ui/`](ui) | the pages (React, shadcn/ui), built by `npm run build` into [`web/`](web) |
| [`web/`](web) | built pages, and the code that runs the whole job in the visitor's tab |
| [`src/gtfsrepair/api/`](src/gtfsrepair/api) | public API, health, limits, fault switch |
| [`src/gtfsrepair/orchestrator/`](src/gtfsrepair/orchestrator) | state machine, checkpoints, rounds, queue, runners, certificate |
| [`src/gtfsrepair/validator/`](src/gtfsrepair/validator) | official validator JAR v9.0.0, streaming row reader, no-loss checks |
| [`src/gtfsrepair/repairs/`](src/gtfsrepair/repairs) | one deterministic tool per notice family, rule lookup |
| [`src/gtfsrepair/agent/`](src/gtfsrepair/agent), [`prompts/`](prompts) | Claude choices and explanations, spend ledger |
| [`src/gtfsrepair/store/`](src/gtfsrepair/store) | SQLite, checkpoints, files by sha256 |
| [`tools/verify_certificate.py`](tools/verify_certificate.py) | re-checks a certificate without our code |
| [`eval/`](eval), [`scan/`](scan), [`bench/`](bench) | owned data: catalog scan, eval and held-out feeds, real choice cases, load tests, every result |

For transit agencies that publish GTFS Schedule feeds, and for the riders who read those feeds in trip planning apps. Google tells agencies: "Validation errors are critical blocking issues that you must fix before Google can correctly process your feed" ([source](https://support.google.com/transitpartners/answer/1095482)). Google runs its own checks; this project uses the MobilityData validator.

<!-- numbers:headline -->
Netherlands national feed: 0 of 1,161,859 trips lost. 42,207 of 42,207 changes cited. Certificate verifies. Errors 19,809 to 6; 6 places are left to the agency.
<!-- /numbers -->

<!-- numbers:compare_national -->
| tool | trips lost | changes cited | certificate | errors left | dollars |
|---|---:|---:|---:|---:|---:|
| gtfsrepair | 0 | 42,207 of 42,207 | verifies | 6 | 0.16 |
| other tool A, safe fixes | no output | none | none | no output | 0.00 |
| other tool A, all fixes | no output | none | none | no output | 0.00 |
| other tool A, all fixes, thorough | no output | none | none | no output | 0.00 |
| other tool B, drop errors | 0 | none | none | 19,809 | 0.00 |
<!-- /numbers -->

"No output" means the tool wrote no repaired feed. The Netherlands input, output, change list and certificate are in the release [data-2026-12-02](https://github.com/drexthealpha/gtfsrepair/releases/tag/data-2026-12-02), with a copy of every pinned feed, so anyone can run `tools/verify_certificate.py` on them. The tools and their command lines are in [`eval/compare.py`](eval/compare.py).

<!-- numbers:scan -->
551 of 2,741 public feeds fail the official validator v9.0.0 (2026-12-01). 324 of the 551 were brought to 0 errors: 324 of the 367 that fail only on codes in scope. 0 runs stopped. Trips lost: 0 of 21,465,403. Certificates that verify: 431 of 431.
<!-- /numbers -->

<!-- numbers:reliability -->
| measure | result |
|---|---:|
| in-scope notices resolved | 7,386,147 of 7,417,057 (99.58%) |
| failing feeds brought to 0 errors | 324 of 551 |
| feeds with only in-scope codes brought to 0 errors | 324 of 367 |
| feeds with only shape_dist_traveled codes brought to 0 errors | 203 of 204 |
| runs that stopped | none |
| trips lost | 0 of 21,465,403 |
| changes cited | 9,707,327 of 9,707,327 |
| certificates that verify | 431 of 431 |
| feeds marked repaired whose certificate fails | 0 |
| problems listed for the agency | 3,331 |
<!-- /numbers -->

<!-- numbers:key_note -->
Claude cost over the 20 eval feeds: $0.02. Claude cost over the catalog repair run: $1.16.
<!-- /numbers -->

Every feed of the run, with its errors before and after, is a line of [`eval/results/repair-<date>.jsonl`](eval/results). Reference for a resolution rate: 98.2% in Software and Technology (https://fin.ai/benchmarks, read 1 Dec 2026).

## Try it

Open the live app and press **Big Blue Bus, 17 errors**. The job runs in your own tab: Python runs the state machine, Java runs the unmodified official validator JAR. Nothing is uploaded. Press **Kill worker**, then **Resume**: finished steps are skipped. Press **Verify this certificate**.

Press **Dk Bus, 1 choice**: a stop is at 0, 0 and the feed holds 2 places for it. Claude's reply, recorded with the key, is replayed in your tab; add `?fault=429` to the address to see the fallback said in words.

On your machine (Python 3.12 or newer, Java 17 or newer):

```sh
pip install -q -e .
gtfsrepair repair https://files.mobilitydatabase.org/mdb-37/mdb-37-202608110149/mdb-37-202608110149.zip --sha256 715a2c0b0781569d431ef449ad88fe352e887e57271f28219b222267b5999adf --out out
python tools/verify_certificate.py out/input.zip out/output.zip out/changes.json out/certificate.json
```

The last line is `PASS`. The same code serves the app:

```sh
python -m gtfsrepair.api.app &
curl -s --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8080/health/readiness
kill %1
```

## How it works

```text
fetch > unpack_guard > profile > validate > plan
  > rounds of: repair(family) > claude_choose(case) > apply(family) > invariants > revalidate
  > certify > deliver > claude_explain
```

1. The official validator reports the errors. Our own checkers read every row, because the report exports at most 1,000 notices per code.
2. A deterministic tool computes a value from data already in the feed (geometry, schedule, identical rows).
3. When the rule allows 2 or more values, Claude picks one from a closed list of candidates. It cannot write a value. Low confidence goes to the agency.
4. The validator runs again. Up to 5 rounds; a round that makes things worse is dropped.
5. The certificate ties input, output, change list and validator together by sha256. [`docs/METHOD.md`](docs/METHOD.md) has the method, what it builds on, and what is new.

**The obvious approach and why not.** The obvious way to make an invalid feed valid is to delete or blank what is wrong, or to let a model rewrite the rows. Deleting loses trips. A model that writes values freely can write a value the feed does not hold. This project computes, or chooses from values that already fit, and checks its own output in a loop until the validator agrees.

**Why each AI feature is there.** No model call is made for geometry or identical rows. Tool calls with a strict schema: the reply is read by code. Retrieval (`lookup_rule`): at most 3 rule sentences, only for the notice in question, each with a link that opens. Explanations run after the verdict and never block it.

## The choice step, measured

Labels come from the agencies: dataset N fails, the same feed's next dataset does not, and what the agency wrote there is the answer ([`eval/choices/real`](eval/choices/real), built by [`eval/build_real_cases.py`](eval/build_real_cases.py)).

<!-- numbers:choices -->
| real (97 cases) | right | left to the agency | wrong | removals left to the agency | values not in the feed | calls | dollars |
|---|---:|---:|---:|---:|---:|---:|---:|
| product | 6 of 28 | 16 | 6 | 33 of 49 | 0 | 97 | 0.700 |
| tools_only | 0 of 28 | 28 | 0 | 49 of 49 | 0 | 0 | 0.000 |
| single_prompt | 0 of 28 | 23 | 5 | 44 of 49 | 0 | 97 | 0.417 |
| facts_prompt | 2 of 28 | 23 | 3 | 37 of 49 | 0 | 97 | 0.648 |
| free_write | 12 of 28 | 14 | 2 | 43 of 49 | 3 | 97 | 0.488 |

| mutated (30 cases) | right | left to the agency | wrong | removals left to the agency | values not in the feed | calls | dollars |
|---|---:|---:|---:|---:|---:|---:|---:|
| product | 25 of 30 | 1 | 4 | 0 of 0 | 0 | 30 | 0.169 |
| tools_only | 0 of 30 | 30 | 0 | 0 of 0 | 0 | 0 | 0.000 |
| single_prompt | 0 of 30 | 30 | 0 | 0 of 0 | 0 | 30 | 0.122 |
| facts_prompt | 16 of 30 | 8 | 6 | 0 of 0 | 0 | 30 | 0.217 |
| free_write | 1 of 30 | 28 | 1 | 0 of 0 | 1 | 30 | 0.100 |

| mutated_heldout (30 cases) | right | left to the agency | wrong | removals left to the agency | values not in the feed | calls | dollars |
|---|---:|---:|---:|---:|---:|---:|---:|
| product | 27 of 30 | 2 | 1 | 0 of 0 | 0 | 30 | 0.167 |
| tools_only | 0 of 30 | 30 | 0 | 0 of 0 | 0 | 0 | 0.000 |
| single_prompt | 0 of 30 | 30 | 0 | 0 of 0 | 0 | 30 | 0.123 |
| facts_prompt | 8 of 30 | 12 | 10 | 0 of 0 | 0 | 30 | 0.216 |
| free_write | 0 of 30 | 29 | 1 | 0 of 0 | 1 | 30 | 0.095 |
<!-- /numbers -->

```sh
python -m eval.run
```

`product` is this code. `tools_only` makes no call. `single_prompt` sees the question and the options, `facts_prompt` also every fact and rule sentence, both with the same model and strict tool but without our decision rules. `free_write` sees the facts and writes the value itself.

The first run (1 Dec, [`choices-2026-12-01.json`](eval/results/choices-2026-12-01.json)) had 16 of 34 right and 7 wrong. After reading its errors the facts, the prompt and the baselines were changed, so the real set has been seen. The `mutated_heldout` set was drawn after the code freeze and was never read before it was scored.

The command replays recorded replies offline. `python -m eval.run --live --runs 3` calls Claude with your key and prints the spread.

## The 20 eval feeds

Drawn by rule with a seed, not picked ([`eval/draw.py`](eval/draw.py)).

<!-- numbers:compare_eval -->
| tool | wrote a feed | feeds at 0 errors | trips lost | changes cited | certificates that verify | errors left |
|---|---:|---:|---:|---:|---:|---:|
| gtfsrepair | 20 of 20 | 17 of 20 | 0 | 179,129 of 179,129 | 20 | 12,909 |
| other tool A, safe fixes | 4 of 20 | 0 of 20 | 0 | none | 0 | 57,957 |
| other tool A, all fixes | 6 of 20 | 0 of 20 | 15 | none | 0 | 58,191 |
| other tool A, all fixes, thorough | 6 of 20 | 0 of 20 | 15 | none | 0 | 58,191 |
| other tool B, drop errors | 20 of 20 | 7 of 20 | 21 | none | 0 | 16,768 |
<!-- /numbers -->

## Check it yourself

```sh
pytest tests/invariants -v -rA
python -m scripts.faults
pytest tests/orchestrator -v
```

| Question | Where |
|---|---|
| What must always be true, and which test proves it | [`docs/INVARIANTS.md`](docs/INVARIANTS.md) |
| One diagram, 8 boxes | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| Every failure, what the system does, the exact message | [`docs/FAILURES.md`](docs/FAILURES.md) |
| Limits, goals, what breaks first | [`docs/LIMITS.md`](docs/LIMITS.md) |
| Running it in production | [`docs/PRODUCTION.md`](docs/PRODUCTION.md) |

## Limits stated up front

- A problem whose answer is not in the feed is listed for the agency. Nothing is guessed. A row is removed only when it is empty or another row with the same key stays; the change list holds every removed row in full.
- In the browser a feed may be up to 25 MB. Larger feeds run on a GitHub runner or a server.
- The browser has no Claude key. It replays recorded replies for the demo feeds; other choices go to the agency.
- A place computed between two stops is an estimate, and its change says so.

## Credits

All code in this repository was written from 1 Dec 2026 for this hackathon. It builds on:

| Part | Use | Licence |
|---|---|---|
| [MobilityData gtfs-validator 9.0.0](https://github.com/MobilityData/gtfs-validator) | the official verdict | Apache-2.0 |
| [GTFS Schedule Reference](https://gtfs.org/documentation/schedule/reference/) | the rule sentences quoted in citations | Apache-2.0 |
| [Mobility Database](https://mobilitydatabase.org/) | catalog, dated datasets, reports | feeds belong to their agencies |
| [Anthropic Claude](https://www.anthropic.com/) `claude-sonnet-5-5`, `claude-haiku-5-5` and the [Python SDK](https://github.com/anthropics/anthropic-sdk-python) | choices and explanations | API terms; SDK MIT |
| [FastAPI](https://github.com/fastapi/fastapi), [Starlette](https://github.com/Kludex/starlette), [Uvicorn](https://github.com/encode/uvicorn), [uvloop](https://github.com/MagicStack/uvloop), [httptools](https://github.com/MagicStack/httptools), [python-multipart](https://github.com/Kludex/python-multipart) | server | MIT, BSD-3, BSD-3, MIT and Apache-2.0, MIT, Apache-2.0 |
| [Pydantic](https://github.com/pydantic/pydantic), [HTTPX](https://github.com/encode/httpx) | schemas, HTTP | MIT, BSD-3 |
| [Pyodide](https://pyodide.org/) | Python in the browser | MPL-2.0 |
| [CheerpJ](https://cheerpj.com/) | Java in the browser. Built with CheerpJ | Community licence |
| [pytest](https://pytest.org), [coverage](https://coverage.readthedocs.io), [Ruff](https://github.com/astral-sh/ruff), [mypy](https://mypy-lang.org), [deptry](https://deptry.com), [just](https://just.systems), [Hatchling](https://hatch.pypa.io) | tests, lint, types, build | open source |
| [Playwright](https://playwright.dev), [ESLint](https://eslint.org), [TypeScript](https://www.typescriptlang.org) | browser tests, web lint and types | open source |
| [React](https://react.dev), [Vite](https://vite.dev) with [@vitejs/plugin-react](https://github.com/vitejs/vite-plugin-react) | web pages and their build | MIT, MIT, MIT |
| [Tailwind CSS](https://tailwindcss.com) with [@tailwindcss/vite](https://github.com/tailwindlabs/tailwindcss), [tw-animate-css](https://github.com/Wombosvideo/tw-animate-css) | styles, light and dark theme tokens | MIT, MIT |
| [shadcn/ui](https://ui.shadcn.com) | components of every page, copied into ui/src/components/ui | MIT |
| [Radix UI](https://www.radix-ui.com) dialog, tabs, label, slot | dialogs, sheets, tabs | MIT |
| [TanStack Table](https://tanstack.com/table) | data tables: codes, changes, decisions, jobs, checkpoints | MIT |
| [cmdk](https://github.com/pacocoursey/cmdk) | command palette | MIT |
| [Sonner](https://github.com/emilkowalski/sonner) | toasts for errors and job events | MIT |
| [Recharts](https://recharts.org) | errors before and after, per notice code | MIT |
| [React Hook Form](https://react-hook-form.com), [Hook Form resolvers](https://github.com/react-hook-form/resolvers), [Zod](https://zod.dev) | feed URL and upload form validation | MIT, MIT, MIT |
| [Lucide](https://lucide.dev) | icons | ISC |
| [class-variance-authority](https://github.com/joe-bell/cva), [clsx](https://github.com/lukeed/clsx), [tailwind-merge](https://github.com/dcastil/tailwind-merge) | component class names | Apache-2.0, MIT, MIT |
| [eslint-plugin-react-hooks](https://github.com/facebook/react), [DefinitelyTyped](https://github.com/DefinitelyTyped/DefinitelyTyped) @types/react, @types/react-dom | web lint and types | MIT, MIT |
| [gtfstidy](https://github.com/patrickbr/gtfstidy), [gtfs-guru](https://github.com/abasis-ltd/gtfs.guru) | baselines in the comparison tables, run unmodified | GPL-2.0, Apache-2.0 |
| Claude Code | used while writing this code | |

Licence: [MIT](LICENSE).
