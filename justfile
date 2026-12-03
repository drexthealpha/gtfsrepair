# Every command of the project. `just` lists them.
set shell := ["bash", "-euo", "pipefail", "-c"]

default:
    @just --list

# format, lint, types, unused dependencies
lint:
    ruff format --check .
    ruff check .
    mypy
    deptry src
    lizard -l python -C 15 -w src/gtfsrepair tools

# fix formatting and simple lint
fmt:
    ruff check --fix .
    ruff format .

# all Python tests with coverage; the gate is FastAPI's: coverage report --fail-under=100
test:
    pytest --cov --cov-report=xml --junitxml=junit.xml -o faulthandler_timeout=120
    coverage report --fail-under=100 --show-missing --skip-covered

# the invariant tests, one PASS line per test
test-invariants:
    pytest tests/invariants -v -rA

# what CI runs
ci: lint schemas-check numbers-check test check-no-hardcode

# export the protocol models to schemas/*.json
schemas:
    python -m tools.export_schemas

# fail when schemas/ is not what the code exports
schemas-check:
    python -m tools.export_schemas --check

# fail when a feed id is written in the source
check-no-hardcode:
    ! grep -rnE '(mdb|tld|tdg|jbda|ntd|odpt)-[0-9a-z]+' src/

# kill a job halfway and resume it
kill-resume:
    pytest tests/orchestrator -v -rA

# write every number of the docs and the front page from committed results
numbers:
    python -m tools.render_docs

# fail when a number is not what the results say
numbers-check:
    python -m tools.render_docs --check

# force each upstream fault: FAULT=503x2, 400, 529 or timeout, or all
faults:
    python -m scripts.faults

# one test per error case of OpenRouter's errors page
error-cases:
    pytest tests/unit/test_error_cases.py -v -rA

# the choice step on recorded replies; LIVE=1 RUNS=3 calls Claude with your key
eval LIVE="" RUNS="1":
    python -m eval.run {{ if LIVE == "" { "" } else { "--live --runs " + trim_start_match(RUNS, "RUNS=") } }}

# citation-correct, choice accuracy, notice-resolved and schema-valid rates
eval-citations:
    python -m eval.citations --live

# the product against the fix tools on the eval feeds
compare LOCK="eval/feeds/feeds.lock":
    python -m eval.compare --lock {{ trim_start_match(LOCK, "LOCK=") }} --out out/compare.json

# bare chat against the product
chat-vs-product:
    python -m eval.chat_vs_product

# the bench over the eval feeds against a running app
bench URL:
    python -m bench.bench --url {{ trim_start_match(URL, "URL=") }} --out out/bench.json

# everything a release needs
test-all: ci
    npm run lint
    npm run typecheck
