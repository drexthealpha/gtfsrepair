# Architecture

One job owner keeps all state; every other part is a worker. The same code runs in a browser tab, on a server and on a GitHub runner. One job step by step: [SEQUENCE.md](SEQUENCE.md).

```mermaid
flowchart LR
  web["web"] --> api["api"] --> orchestrator["orchestrator"]
  orchestrator --> validator["validator"]
  orchestrator --> repairs["repairs"]
  orchestrator --> agent["agent"]
  orchestrator --> store["store"]
  orchestrator --> workflows["workflows"] --> store
```

| Box | Does | Code |
|---|---|---|
| web | form and job page; runs a job in the tab | [`web/`](../web) |
| api | public API, health, limits | [`src/gtfsrepair/api/`](../src/gtfsrepair/api) |
| orchestrator | job state, rounds, checkpoints, queue, certificate | [`src/gtfsrepair/orchestrator/`](../src/gtfsrepair/orchestrator) |
| validator | the official JAR v9.0.0 | [`src/gtfsrepair/validator/`](../src/gtfsrepair/validator) |
| repairs | one tool per notice family | [`src/gtfsrepair/repairs/`](../src/gtfsrepair/repairs) |
| agent | Claude choices, spend caps | [`src/gtfsrepair/agent/`](../src/gtfsrepair/agent) |
| store | SQLite, files by sha256 | [`src/gtfsrepair/store/`](../src/gtfsrepair/store) |
| workflows | the same worker on a runner | [`.github/workflows/`](../.github/workflows) |

| Invariant | Always true | Test |
|---|---|---|
| I1 | no trip, stop time, stop or route is lost | [test_no_loss](../tests/invariants/test_no_loss.py) |
| I2 | service seconds stay, except listed time changes | [test_service_hours](../tests/invariants/test_service_hours.py) |
| I3 | every change cites its rule | [test_citations](../tests/invariants/test_citations.py) |
| I4 | repaired only with 0 ERROR from validator 9.0.0 | [test_verdict](../tests/invariants/test_verdict.py) |
| I5 | the input file is never modified | [test_input_untouched](../tests/invariants/test_input_untouched.py) |
| I6 | the Claude key appears in no output | [test_no_key_leak](../tests/invariants/test_no_key_leak.py) |
| I7 | one worker owns a job at a time | [test_single_owner](../tests/invariants/test_single_owner.py) |
| I8 | a checkpoint stored twice changes nothing | [test_checkpoint_replay](../tests/invariants/test_checkpoint_replay.py) |
