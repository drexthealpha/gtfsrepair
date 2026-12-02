# Failures

One shape everywhere: `{"error": {"code": <the HTTP status>, "message", "metadata": {"type", "next_step", ...}}}`, as in [OpenRouter's errors page](https://openrouter.ai/docs/api/reference/errors-and-debugging) ("HTTP Response will have the same status code as error.code"), plus `metadata.next_step` on every reply and X-RateLimit-Limit, -Remaining and -Reset on every API reply; `tests/unit/test_error_cases.py` has one test for each case that page lists: 400, 401, 402, 403 with moderation details, 408, 429, 502, 503, a failure in the middle of a job, and an empty answer. The message is the sentence the user sees. Codes and sentences below are read from `src/gtfsrepair/errors.py` by a test.

| Failure | Code | What the system does | What the user sees |
|---|---|---|---|
| Feed address gives 404 or no file | `feed_not_found` | stops, nothing retried | The feed URL did not return a file. Check the address and try again. |
| Not a zip, or a broken zip | `feed_not_zip` | stops | The file is not a readable zip archive, so there is no feed to repair. |
| Zip bomb or unsafe paths | `feed_unsafe` | refused before a byte is written | The zip was refused because it expands past the size limit or holds unsafe paths. |
| Over the size limit | `feed_too_large` | refused; a feed too large for a tab is offered a runner | The feed is larger than the limit in docs/LIMITS.md. |
| No GTFS files | `feed_missing_file` | stops | The zip holds no GTFS text files, so there is no feed to repair. |
| Pinned sha256 differs | `feed_hash_mismatch` | stops | The downloaded feed does not match its pinned sha256, so it was refused. |
| Upstream 5xx or no connection | `upstream_unavailable` | 2 retries, 0.5 s then 1 s, up to 25% less by chance | An outside service did not answer after 2 retries. Try again in a few minutes. |
| Upstream timeout, 600 s | `upstream_timeout` | 408 after 2 retries | An outside service took too long to answer. Try again in a few minutes. |
| Upstream 429 | `upstream_rate_limited` | waits `retry-after` up to 120 s, 2 times | An outside service is rate limiting us and asked for a longer wait than we allow. |
| Upstream 4xx | `upstream_rejected` | never retried | An outside service refused the request. It was not retried. |
| Claude 429 | `upstream_rate_limited` | waits as asked, then asks Haiku once; same checks | job page: Claude was rate limited; waited 4 s; then used claude-haiku-5-5 for this choice |
| Claude 529, 500, 504 or timeout | `upstream_unavailable` | 2 retries, then Haiku once | job page: Claude Sonnet did not answer; waited 1 s; then used claude-haiku-5-5 for this choice |
| Claude spend cap | `spend_cap_reached` | 402; no call is made; deterministic repairs go on | This month's Claude budget for this demo is used up; deterministic repairs still run and choices are listed for the agency. |
| Claude input too large | `model_input_too_large` | that choice goes to the agency | One choice was too large to send to Claude, so it is listed for the agency. |
| Claude refusal, empty reply, unknown tool, index outside the list | `model_reply_invalid` | that choice goes to the agency | Claude's reply did not match the schema, so the choice is listed for the agency. |
| No Claude key | `model_not_configured` | choices go to the agency | No Claude key is set on this host, so choices are listed for the agency. |
| Claude not sure | none | confidence low: the choice goes to the agency | the reason and the options, in the agency table |
| Validator out of memory | `validator_out_of_memory` | the job moves to a larger worker | The official validator ran out of memory; the job moves to a larger worker. |
| Validator over 600 s | `validator_timeout` | 408; killed at the limit | The official validator passed its time limit and was stopped. |
| Validator crash | `validator_failed` | no verdict is claimed | The official validator stopped without a report, so there is no verdict. |
| No Java | `java_missing` | readiness is 503 | Java is not installed on this host, so the official validator cannot run. |
| A repair would lose a row | `invariant_broken` | rolled back | A repair would have broken a no-loss rule, so it was rolled back. |
| Worker killed | `job_killed` | finished steps kept | Worker stopped. Finished steps are kept; press Resume to continue. |
| Unknown job | `job_not_found` | 404 | No job has that id. |
| Over 20 requests a minute or 50 a day | `too_many_jobs` | 429 with X-RateLimit-Limit, -Remaining, -Reset and retry-after | You have used the 20 requests a minute or 50 a day this demo allows. X-RateLimit-Reset says when you can send again. |
| Bad request, fault on another feed | `bad_request` | 400; the message names the cause (empty body, not JSON, or the field) | The request was not understood. Give a feed URL or upload one zip file. |
| No route at the path | `route_not_found` | 404 | There is no route at this path. |
| Route does not take the method | `method_not_allowed` | 405 | This route does not take this method. |
| No Idempotency-Key on POST /api/jobs | `idempotency_key_required` | 400 | Send an Idempotency-Key header, so that a retried request makes no second job. |
| Same key, other body | `idempotency_key_reused` | 400 | This Idempotency-Key was already used with another request body. |
| Private network address | `feed_forbidden` | 403, metadata: reasons and flagged_input | The feed address points to a private network, so it was refused. |
| Runner call without the signed challenge | `unauthorized` | 401 | This route needs a signed answer to the job's challenge. |
| Replay of a running job | `job_running` | 409 | A running job cannot be replayed. Wait for it to end, or kill it first. |
| Anything else | `internal_error` | stopped, logged | Something failed inside gtfsrepair. The job was stopped and nothing was changed. |

POST /api/jobs needs an `Idempotency-Key` header, as OpenClaw requires for side-effecting calls; a request sent twice with the same key and body gets the same job.

## Fault switch

Add `?fault=` to the front page address and press **Dk Bus, 1 choice**, a feed that needs a Claude call: `?fault=429`, `?fault=529`, `?fault=timeout`. On a server, `?fault=kill_mid_job` stops the worker; in a tab, press **Kill worker**. The job page says in words what happened. `python -m scripts.faults` shows the retry layer alone.

## Odd inputs

`python -m eval.edge_cases.run --url <address>` sends 12: empty file, random bytes, zip bomb, zip that is not GTFS, a name of 50,000 characters, Latin-1, UTF-16, Japanese and Arabic, instructions inside a stop name, a valid feed, unsorted stop times, and a recorded reply that names an unknown tool. CI runs it on every push.
