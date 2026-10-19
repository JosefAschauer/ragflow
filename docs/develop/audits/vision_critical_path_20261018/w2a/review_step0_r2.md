# W2a step 0 review r2 (final round) — commit 241b143f5 (lab/w2a-step0)

Reviewer: codex gpt-6.1-sol (profile: default), every claim re-verified by the Claude reviewer. Raw Codex output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/49471b96-21d4-4166-8ecf-11cd1cdf88cf/scratchpad/codex-w2a-step0-r2.out
Codex verdict SHIP WITH FIXES; reviewer verdict after verification: SHIP WITH FIXES (one fix, not blocking the free
step-0 run, blocking the paid variant).

## Impact checked
CodeGraph initialized for /home/jo/rf/ragflow_go-w2a-step0 (Codex: impact/callers/callees on all 11 symbols; Claude:
`codegraph callers`). Serena is Go-only; Python monkey-patches traced by reading the consumers.
- Recorder.http_attempt <- send, send_async (install_recorders wrappers), tests. endpoint_of <- send, send_async.
- install_recorders <- worker_main, RecorderInstallTests.setUp. Class-level patch of httpx.Client.send /
  AsyncClient.send reaches every client at call time: openai 2.41 _base_client (plain httpx, no send override,
  follow_redirects=True at :838/:1425/:1442), qdrant_client REST, canonical_query.GatewayReads (httpx.Client, :425).
  Lab site-packages: httpx 0.28.1, openai 2.41.0 (same as host).
- image_refusal: only caller search.py:2105 (getattr on the bundle at call time, so the class patch applies).
- stopping_boundary <- post_control, worker_main; post_control <- worker_main, StopTests.
- probe <- run (twice), tests; egress_targets <- probe, tests; probe_failures <- report, tests; report <- run, tests.
- worker_main <- main. stub_control / http_json / wait_for use urllib, so the new per-request deadline does not reach them.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (regression; no step-0 exposure) | vision_sidecar/harness/w2a_step0.py:521-535 | Counting and the deadline moved from the transport to Client.send/AsyncClient.send, but httpx follows redirects inside send (_client.py:979/:1694 -> _send_single_request per hop), so redirect hops are neither counted nor deadline-checked. Codex reproduced with MockTransport: 60 POSTs with one 307 each = 120 transport requests, 60 attempts recorded; a hop after the clock passed 601 s was still sent (sync and async). Same-host redirects can multiply real requests per counted attempt by up to max_redirects+1 (21). Step 0: the stub never redirects (no 3xx in answer_stub.py) and any off-host hop meets the worker's socket allow list and the topology, so no paid call. Paid variant: the 61-attempt cap on openrouter.ai would undercount if the provider redirected. | Wrap httpx.Client._send_single_request / AsyncClient._send_single_request (one call per hop, any transport) instead of send; pin a 307 chain (attempts == transport requests, a hop past 600 s denied). | VERIFIED |

No other finding survived verification.

## Verified clean (r1 fixes)
- #1: image_refusal is no longer in CHAT_METHODS; it is wrapped as refusal_check, which counts but never caps. The pin
  bites: put the name back in the list and the 41st check raises paid_call_cap.
- #2: probe() runs in the driver (same network namespace as the worker) before the stand-in, the stub and the worker
  start, and again after worker.wait(). all_pass needs both sets with every target in its wanted state. The harness's
  blocked set equals W1 l14_probes_r1fix.txt's 337 blocked targets exactly, plus 172.31.250.10:443 and openrouter.ai:443.
  The expect and block sets do not overlap, and the 12 declared sshd targets stay out. Probes only connect and close
  (plus normal DNS for names); OSError covers refused, timeout and gaierror; the executor `with` joins its threads (Codex:
  no threads left behind). A missing set fails the run, so the run() wiring fails closed. Compose: model-egress resolves
  on the model-egress network, jina-reranker-m0 through extra_hosts 172.31.250.18, so the positive control can resolve.
- #3: check_time runs on every httpx request. SideEffectDenied is a BaseException (canonical.py:35), so the OpenAI
  retry's `except Exception` cannot swallow it. Pins: a non-chat request at 601 s is denied, and so is a GatewayReads
  get_object. Exception: redirect hops (finding 1).
- #4: post_control skips rerank_after after a boundary. Pinned at unit level. The call inside worker_main is not
  pinned, but a boundary turn already fails all_pass through evaluate_turn, so this cannot produce a false PASS.
- #5: the default port is filled in from the scheme, and requests on any transport (MockTransport, AsyncClient) are
  counted. Each pin fails if its fix is reverted. httpx does not call send recursively, so nothing is counted twice.
- #6: sha256 over ast.get_source_segment for session_completion, _get_bool_request_flag and _sanitize_json_floats.
  The test fails on any change, rename or removal.
- egress_after after a boundary: TCP connect only, no request bytes. Accepted.

## Tests touched
Claude host re-run: `python3 -B -m unittest test_w2a_step0 test_canonical_answer.RouteCopyDriftTests` 55 OK. Codex
ran 89 tests in its sandbox (74 passed, 15 skipped); the sandbox blocked tmp files and sockets for the rest. The main
agent's venv run and the implementer's lab-image run are as stated in the brief. Codex left the tree unchanged.
`.codegraph/`, `.serena/` and `IMPL_NOTES.md` were already untracked before the run.
Gaps: no redirect pin (finding 1); no pin that worker_main calls post_control (it cannot cause a false PASS).

## Remaining risk
- Redirect hops are not counted or deadline-checked (finding 1). REGRESSION from r1 #5. No step-0 exposure; fix
  before the paid variant.
- The call to post_control inside worker_main is not pinned. A test gap, not a defect.
- DNS failure reads as "blocked". PRE-EXISTING (W1 semantics). The blocked paid route is also probed by IP
  (172.31.250.10:443), and that probe does not depend on DNS.
- The W1 set is frozen as of 2026-10-18; a listener added since then goes unprobed. PRE-EXISTING, a declared choice.
- requests/aiohttp calls (JinaRerank, LiteLLM) are neither deadline-checked nor counted. PRE-EXISTING and declared; not
  on the TCM chat path, and topology still blocks the paid route.
- Backstop kill: egress_after runs before stop.set(), so the sampler stays live during the probe and can still label
  "backstop kill" in the summary if the last turn_start is near 660 s old (result unchanged; Popen.kill on a reaped
  worker is a no-op). REGRESSION (new ordering in this commit), cosmetic.

## Verdict
SHIP WITH FIXES. Nothing in step 0 can now produce a paid call or a false PASS. Finding 1 is a small, verified
regression in the counting guard. It does not block the free step-0 run, but must be fixed and pinned before steps 1-3.
