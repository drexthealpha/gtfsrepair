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
  workflows -- "checkpoints and files, signed challenge per job" --> store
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

One job on a server, with a runner for a large feed:

```mermaid
sequenceDiagram
  participant U as user
  participant A as api
  participant O as orchestrator
  participant R as runner
  participant C as Claude
  U->>A: POST /api/jobs, Idempotency-Key
  A->>O: queue the job, or the same job for a known key
  O->>R: dispatch (large feed)
  R->>A: POST hello
  A-->>R: challenge nonce
  R->>A: claim, signed with the nonce
  loop each node: fetch, validate, repair, choose, revalidate
    R->>C: one closed-list choice
    C-->>R: index of a candidate
    R->>A: checkpoint and files by sha256, signed
  end
  R->>A: finish, signed; the challenge ends
  U->>A: GET /api/jobs/{job_id}, then files and certificate
```

<!-- numbers:architecture -->
| page | words outside diagrams | component types in the diagram |
|---|---:|---:|
| this page | 269 | 8 |
| [Kubernetes Components](https://kubernetes.io/docs/concepts/overview/components/), read 2026-12-02 | 300 | 7 |

Words are counted as runs of letters and digits; the Kubernetes count includes its headings, figure caption and notice.
<!-- /numbers -->
