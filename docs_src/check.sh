pytest tests/invariants -v -rA
python -m scripts.faults
pytest tests/orchestrator -v
