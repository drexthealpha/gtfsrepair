# Architecture

One job owner keeps all state; every other part is a worker or a page of it. The same code runs in three hosts: the visitor's browser tab, a server (an instance on the Agent37 host, not running today), and a GitHub runner.

```mermaid
flowchart LR
  subgraph HOST["One host: a browser tab, or a server"]
    web["web"] --> api["api (optional in a tab)"]
    api --> orchestrator["orchestrator"]
    orchestrator --> validator["validator"]
    orchestrator --> repairs["repairs"]
    orchestrator -- "choices, Claude API" --> agent["agent"]
    orchestrator --> store["store"]
  end
  subgraph GHA["GitHub Actions runner (optional)"]
    workflows["workflows (optional)"]
  end
  orchestrator -- "dispatch, cancel" --> workflows
  workflows -- "checkpoints and files, one HMAC token per job" --> store
  orchestrator -- "results on GitHub Pages (optional)" --> web
```

| Box | Does | Folder |
|---|---|---|
| web | form, job page, trace page; runs the job in a tab | [`web/`](../web) |
| api | public API, health, limits, fault switch | [`src/gtfsrepair/api/`](../src/gtfsrepair/api) |
| orchestrator | owns job state: rounds, checkpoints, queue, runners, certificate | [`src/gtfsrepair/orchestrator/`](../src/gtfsrepair/orchestrator) |
| validator | official JAR v9.0.0, streaming rows, no-loss checks | [`src/gtfsrepair/validator/`](../src/gtfsrepair/validator) |
| repairs | one deterministic tool per notice family, rule lookup | [`src/gtfsrepair/repairs/`](../src/gtfsrepair/repairs) |
| agent | Claude choices and explanations, spend ledger | [`src/gtfsrepair/agent/`](../src/gtfsrepair/agent) |
| store | SQLite, checkpoints, files by sha256 | [`src/gtfsrepair/store/`](../src/gtfsrepair/store) |
| workflows (optional) | the same worker on a GitHub runner | [`.github/workflows/`](../.github/workflows) |

- **Flow:** a node runs, its files are stored by sha256, then its checkpoint row is written. A killed worker starts again and skips finished nodes.
- **Protocol:** Pydantic models exported to `schemas/`, checked on every request and every Claude reply.
- **Trust:** feed text is data. It reaches Claude only as quoted JSON, pages only as text, and files only after the unpack guard.
- **Operations:** start `python -m gtfsrepair.api.app`; restart by the host; JSON logs on stdout; rollback by template revision.
- **What must always be true:** I1 to I8, each with its test, in [INVARIANTS.md](INVARIANTS.md).
