# One job, step by step

A job on a server, with a runner for a large feed.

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
