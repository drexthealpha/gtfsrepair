# Every rubric line, measured

One section per rule line, word for word. Each gives the world number 1 with its link, its number as measured on 2 Dec 2026 (the file under `measure/world/` says how), our number read from a committed result file, the command that makes it, and "beats" only where both are measured and ours is better on the measure of BEAT-rev7.

<!-- numbers:lines -->
15 of 21 lines beat on the measure of BEAT-rev7.

## 1. System design quality

- World number 1: [OpenClaw Gateway architecture](https://docs.openclaw.ai/concepts/architecture)
- Its number: 0 of 3 invariants linked to a test; 0 links to code ([`measure/world/01-world.txt`](../measure/world/01-world.txt))
- Ours: 8 of 8 invariants linked to a test, 47 invariant tests pass; 8 of 8 boxes linked to code ([`measure/results/2026-12-02/01-20.txt`](../measure/results/2026-12-02/01-20.txt))
- Command: `python measure/doc_links.py docs/ARCHITECTURE.md; pytest -v tests/invariants`
- Verdict: beats

## 2. code cleanliness and modularity

- World number 1: [OpenAI Codex codex-rs](https://github.com/openai/codex)
- Its number: 2,939 of 67,980 functions above CCN 15 = 4.32%, max 993; no coverage gate ([`measure/world/02-world.txt`](../measure/world/02-world.txt))
- Ours: 8 of 614 functions above CCN 15 = 1.30%, max 29; coverage gate `coverage report --fail-under=100` in CI, coverage 100.0% ([`measure/results/2026-12-02/02-ours.txt`](../measure/results/2026-12-02/02-ours.txt), [`eval/results/ci-2026-12-02.json`](../eval/results/ci-2026-12-02.json))
- Command: `lizard -l python --csv src/gtfsrepair tools; just test`
- Verdict: beats

## 3. effective orchestration of AI models/APIs/data layers

- World number 1: [LangGraph checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)
- Its number: 5 chunk runs repeated = 1.0 s, 3 of 3 runs; resume 8.94 to 9.29 s ([`measure/world/03-world.txt`](../measure/world/03-world.txt))
- Ours: 0 chunk runs repeated in each of 3 runs; resume 7.74 to 9.03 s. LangGraph on the same runner: 5 repeated, resume 8.73 to 8.97 s ([`measure/results/2026-12-02/03-ours.txt`](../measure/results/2026-12-02/03-ours.txt), [`measure/results/2026-12-02/03-world.txt`](../measure/results/2026-12-02/03-world.txt))
- Command: `python measure/kill_resume.py ours 15 python`
- Verdict: beats

## 4. error handling

- World number 1: [OpenAI Python SDK](https://github.com/openai/openai-python)
- Its number: stall: 1,801.77 s, 3 attempts; broken JSON escapes the typed errors; 0 of 7 failures carry a next step ([`measure/world/04-world.txt`](../measure/world/04-world.txt))
- Ours: stall: 600.11 s, 1 attempt; 6 of 6 failures typed, each with a sentence and a next step; broken JSON is retried, then a typed error ([`measure/results/2026-12-02/04-ours.txt`](../measure/results/2026-12-02/04-ours.txt), [`measure/results/2026-12-02/04-stall.txt`](../measure/results/2026-12-02/04-stall.txt))
- Command: `python measure/row04_ours.py 8199 c503x2,c400,c429ra2,c429ra300,c500always,cbadjson,crefused`
- Verdict: beats

## 5. production readiness

- World number 1: [LiteLLM Proxy](https://docs.litellm.ai/docs/proxy/health)
- Its number: 7.16 to 7.54 s to readiness; with the database unreachable the process exits, so readiness gives no answer ([`measure/world/05-world.txt`](../measure/world/05-world.txt))
- Ours: 0.43 to 1.34 s to readiness 200; store down: 503 in 0.43 s, naming the cause ([`measure/results/2026-12-02/05-ours.txt`](../measure/results/2026-12-02/05-ours.txt))
- Command: `python measure/start_to_ready.py http://127.0.0.1:8091/health/readiness python -m gtfsrepair.api.app`
- Verdict: beats

## 6. clear handling of failures, rate limits, and edge cases

- World number 1: [OpenRouter API](https://openrouter.ai/docs/api/reference/errors-and-debugging)
- Its number: 8 of 8 in shape; 0 of 8 with a next step; 3 name a different cause than the one sent; no X-RateLimit headers on these replies ([`measure/world/06-world.txt`](../measure/world/06-world.txt))
- Ours: 8 of 8 in shape; 8 of 8 with a next step; X-RateLimit headers on every reply; 429 with retry-after; GET /api/limits shows used, limit, remaining ([`measure/results/2026-12-02/06-ours.txt`](../measure/results/2026-12-02/06-ours.txt))
- Command: `python measure/error_shape_probe.py http://127.0.0.1:8080 ours`
- Verdict: beats

## 7. structured outputs, retrieval or tool calling where warranted

- World number 1: [OpenAI Agents SDK (output_type)](https://github.com/openai/openai-agents-python)
- Its number: 3 of 7 bad replies stopped ([`measure/world/07-world.txt`](../measure/world/07-world.txt))
- Ours: 7 of 7 bad replies stopped before use; the valid reply accepted ([`measure/results/2026-12-02/07-ours.txt`](../measure/results/2026-12-02/07-ours.txt))
- Command: `python measure/row07_ours.py measure/replies.json`
- Verdict: beats

## 8. Freshness of the idea or technical approach

- World number 1: [Inception Mercury, live chat](https://chat.inceptionlabs.ai)
- Its number: first answer text 4.15 s; complete answer 7.20 s after opening the page ([`measure/world/08-world.txt`](../measure/world/08-world.txt))
- Ours: live site, job in the tab: first report 51.5 s, verdict 116.3 s after opening the job page; the server (Agent37) is not live yet ([`bench/results/tab-2026-12-02.json`](../bench/results/tab-2026-12-02.json))
- Command: `node bench/tab.mjs https://drexthealpha.github.io/gtfsrepair/ out/tab.json`
- Verdict: does not beat yet

## 9. differentiation from generic wrappers

- World number 1: [Cursor Composer 2 report](https://cursor.com/blog/composer-2-technical-report)
- Its number: 0 eval tasks a reader can download (no dataset, repo or data file linked) ([`measure/world/09-world.txt`](../measure/world/09-world.txt))
- Ours: 61 of 61 tasks with URL, sha256 and a product score; rerun from the URLs: 61 of 61 hashes match, 213 ERRORs to 0 ([`eval/bench61/feeds.lock.json`](../eval/bench61/feeds.lock.json), [`bench/results/line13-2026-12-02.json`](../bench/results/line13-2026-12-02.json))
- Command: `gh workflow run line13.yml`
- Verdict: beats

## 10. creative problem-solving

- World number 1: [Tiny Recursive Model](https://github.com/SamsungSAILMontreal/TinyRecursiveModels)
- Its number: 16 refinement steps per answer, always ([`measure/world/10-world.txt`](../measure/world/10-world.txt))
- Ours: max 1, mean 0.082 refinement rounds per answer over 61 real feeds; 0 ERRORs left ([`bench/results/line13-2026-12-02.json`](../bench/results/line13-2026-12-02.json))
- Command: `gh workflow run line13.yml`
- Verdict: beats

## 11. Effective prompt/agent design

- World number 1: [Anthropic research prompts](https://github.com/anthropics/claude-cookbooks/tree/main/patterns/agents/prompts)
- Its number: at least 2 model contexts; 4,911 prompt words before work starts ([`measure/world/11-world.txt`](../measure/world/11-world.txt))
- Ours: 0 model calls on 61 real feeds; at most 1 context per choice, 359 prompt words (prompts/choose.md, the only prompt sent for a choice) ([`bench/results/line13-2026-12-02.json`](../bench/results/line13-2026-12-02.json), [`prompts/choose.md`](../prompts/choose.md))
- Command: `gh workflow run line13.yml; wc -w prompts/choose.md`
- Verdict: beats

## 12. Practical relevance to real users or workflows

- World number 1: [ChatGPT](https://chatgpt.com)
- Its number: 1 sign-in needed before a file can be added; the reply is not checked by a validator ([`measure/world/12-world.txt`](../measure/world/12-world.txt))
- Ours: 0 sign-ins; 1 click on a demo feed (or one URL or file) to a result checked by validator 9.0.0 on the same page ([`measure/results/2026-12-02/12-ours.txt`](../measure/results/2026-12-02/12-ours.txt))
- Command: `python measure/first_screen.py https://drexthealpha.github.io/gtfsrepair/`
- Verdict: beats

## 13. performance behavior under realistic inputs

- World number 1: [MobilityData validator 9.0.0, in vLLM's benchmark fields](https://docs.vllm.ai/en/latest/benchmarking/cli/)
- Its number: 213 ERRORs left in 5 feeds; mean 4.13 s, p99 13.12 s; on our runner, in our result file ([`measure/world/13-world.txt`](../measure/world/13-world.txt))
- Ours: ERRORs left 0 (validator alone 213 in 5 feeds); mean 2.05 s against 2.06 s, p99 9.22 s against 5.99 s, same runner ([`bench/results/line13-2026-12-02.json`](../bench/results/line13-2026-12-02.json))
- Command: `python -m bench.line13 --lock eval/bench61/feeds.lock.json --url http://127.0.0.1:8080 --container app --out out/line13.json`
- Verdict: does not beat yet

## 14. scalability potential

- World number 1: [Kubernetes v1.37.3 kube-apiserver with etcd 3.6.8](https://github.com/kubernetes/community/blob/master/sig-scalability/slos/slos.md)
- Its number: p99 11.57 / 21.79 / 53.83 and 33.40 ms; 20 x 5,000 calls: p99 44.97 ms; on our runner, in our result file ([`measure/world/14-world.txt`](../measure/world/14-world.txt))
- Ours: p99 7.78 / 171.59 / 239.98 / 310.72 / 444.27 ms at 1 / 5 / 20 / 20 / 20 clients; kube-apiserver on the same runner 33.08 / 286.7 / 182.59 / 75.53 / 256.9 ms; 0 errors ([`measure/results/2026-12-02/14-ours.txt`](../measure/results/2026-12-02/14-ours.txt), [`measure/results/2026-12-02/14-kube.txt`](../measure/results/2026-12-02/14-kube.txt))
- Command: `python measure/intake.py ours 20 2000`
- Verdict: does not beat yet

## 15. Solutions that solve a concrete workflow bottleneck or real user problem clearly and reliably

- World number 1: [Claude Code, pass rate beside Intercom Fin](https://fin.ai/benchmarks)
- Its number: Fin: 98.2% (Software and Technology top 10), 85% top-10 average; Claude Code publishes no rate ([`measure/world/15-world.txt`](../measure/world/15-world.txt))
- Ours: 99.58% of 7,417,057 in-scope notices resolved on 431 public feeds, 0 of 21,465,403 trips lost, 431 of 431 certificates verify ([`eval/results/repair-2026-12-02.json`](../eval/results/repair-2026-12-02.json))
- Command: `gh workflow run repair-scan.yml; python -m scan.merge_repairs`
- Verdict: beats

## 16. Working end-to-end prototype functionality

- World number 1: [n8n 2.49.9, npx n8n](https://docs.n8n.io/hosting/installation/npm/)
- Its number: 3 commands, 7.4 GB downloaded, first command failed after 383 s, then 4 required fields ([`measure/world/16-world.txt`](../measure/world/16-world.txt))
- Ours: 0 commands and 0 fields: the live URL; 10 of 10 Playwright journeys pass on it ([`eval/results/live-2026-12-02.json`](../eval/results/live-2026-12-02.json))
- Command: `npx playwright test (e2e on the live site)`
- Verdict: beats

## 17. accurate documentation

- World number 1: [FastAPI](https://github.com/fastapi/fastapi)
- Its number: 385 of 389 docs code files run fully = 98.97% ([`measure/world/17-world.txt`](../measure/world/17-world.txt))
- Ours: not measured yet
- Command: `for f in docs_src/*.sh; do bash -e $f; done`
- Verdict: not measured yet

## 18. a clear, well-paced walkthrough video

- World number 1: [Claude computer use launch film](https://www.youtube.com/watch?v=NAauIR6JFps)
- Its number: 73.361 s for its 3 tasks ([`measure/world/18-world.txt`](../measure/world/18-world.txt))
- Ours: 77.7 s, 3 task(s), 0 numbers that disagree with the result; not an uncut 1x take of it yet ([`video/walkthrough-2026-12-02.json`](../video/walkthrough-2026-12-02.json))
- Command: `gh workflow run video.yml`
- Verdict: does not beat yet

## 19. A live deployment paired with clean, well-structured source code

- World number 1: [Excalidraw](https://excalidraw.com)
- Its number: 17 requests, 691,267 bytes to the first usable screen; commit only in a meta tag ([`measure/world/19-world.txt`](../measure/world/19-world.txt))
- Ours: 8 requests, 10,776 bytes to the first usable screen; commit visible: bba5d3f76589. Excalidraw on the same runner: 16 requests, 689,247 bytes ([`measure/results/2026-12-02/19-ours.txt`](../measure/results/2026-12-02/19-ours.txt), [`measure/results/2026-12-02/19-world.txt`](../measure/results/2026-12-02/19-world.txt))
- Command: `python measure/page_load.py https://drexthealpha.github.io/gtfsrepair/ '#go' 3`
- Verdict: beats

## 20. A concise architecture explanation

- World number 1: [Kubernetes Components page](https://kubernetes.io/docs/concepts/overview/components/)
- Its number: 302 body words (diagram not counted); 0 of 7 component types linked to code ([`measure/world/20-world.txt`](../measure/world/20-world.txt))
- Ours: 274 words with the diagram counted; 8 of 8 boxes linked to code ([`measure/results/2026-12-02/01-20.txt`](../measure/results/2026-12-02/01-20.txt))
- Command: `python measure/doc_links.py docs/ARCHITECTURE.md`
- Verdict: beats

## 21. a focused video demo that shows the system actually running

- World number 1: [xAI Voice Cloning launch](https://x.ai/news/grok-custom-voices)
- Its number: launch page demo clip 122.688 s; the X video read at 31.9 s on 1 Dec ([`measure/world/21-world.txt`](../measure/world/21-world.txt))
- Ours: 79.0 s, 1 task(s), 0 numbers that disagree with the result; not an uncut 1x take of it yet ([`video/demo-2026-12-02.json`](../video/demo-2026-12-02.json))
- Command: `gh workflow run video.yml`
- Verdict: does not beat yet

<!-- /numbers -->
