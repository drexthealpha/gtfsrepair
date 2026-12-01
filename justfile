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

# fix formatting and simple lint
fmt:
    ruff check --fix .
    ruff format .

# all Python tests with coverage
test:
    pytest --cov --cov-report=term --cov-report=xml --cov-fail-under=85

# the invariant tests, one PASS line per test
test-invariants:
    pytest tests/invariants -v -rA

# what CI runs
ci: lint schemas-check test check-no-hardcode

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
