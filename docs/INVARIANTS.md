# What must always be true

Run `just test-invariants`; each line prints its test name.

| | Statement | Test |
|---|---|---|
| I1 | Trips, stop times, stops and routes before equal after. No key disappears. A row may go only when it has no value, or when another row with the same key stays: an exact copy, a row whose values that row holds in full, or (other files than stop_times and shapes) one of two rows that differ after a choice between them. Each removed row is in the change list in full | `tests/invariants/test_no_loss.py` |
| I2 | Service seconds before equal after, except listed time changes | `tests/invariants/test_service_hours.py` |
| I3 | Every change has a notice code of the rules page, a rule quote found on the reference page, and the anchor of the edited file | `tests/invariants/test_citations.py` |
| I4 | "repaired" only with 0 ERROR from gtfs-validator v9.0.0 | `tests/invariants/test_verdict.py` |
| I5 | The input file is never modified | `tests/invariants/test_input_untouched.py` |
| I6 | The Anthropic key never appears in logs, traces, cassettes, artifacts, certificates or pages | `tests/invariants/test_no_key_leak.py` |
| I7 | One worker owns a job at a time: a lease with an expiry | `tests/invariants/test_single_owner.py` |
| I8 | A checkpoint posted twice is a no-op, keyed by job, round, node and output sha256 | `tests/invariants/test_checkpoint_replay.py` |

## Protocol

| Message | Schema | Where it crosses a boundary |
|---|---|---|
| JobRequest | `schemas/job_request.json` | page or program to `POST /api/jobs` |
| JobEvent | `schemas/job_event.json` | `GET /api/jobs/{job_id}/events` |
| JobResult | `schemas/job_result.json` | `GET /api/jobs/{job_id}` |
| Checkpoint | `schemas/checkpoint.json` | runner to `POST /internal/jobs/{job_id}/checkpoints` |
| Change | `schemas/change.json` | `GET /api/jobs/{job_id}/changes` |
| AgencyDecision | `schemas/agency_decision.json` | `agency_decisions.json` |
| Certificate | `schemas/certificate.json` | `certificate.json` |
| ChooseCandidate, ExplainChange | `schemas/choose_candidate.json`, `schemas/explain_change.json` | Claude to the app, strict tool use |

Unknown fields are refused. CI fails when `schemas/` is not what the code exports.

## Trust

- A runner gets no token in its inputs, which are public. Its first call is `POST /internal/jobs/{job_id}/hello`, which returns the job's challenge nonce; every later call carries HMAC-SHA256(`WORKER_SECRET`, job id | nonce). Before the handshake, and after the job finishes, every call is refused with 401. There is no time window.
- Feeds: unsafe paths, more than 2,000 entries, more than 12 GB unpacked, or a file that grows more than 200 times are refused before a byte is written.
- Addresses: only http and https to public hosts, checked again on every redirect.
- Client addresses are stored as a short hash.
- Nodes hash their inputs in a chain, so a checkpoint is used only for the same job, round, node and history.
