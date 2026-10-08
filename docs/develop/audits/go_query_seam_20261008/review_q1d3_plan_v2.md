# Review — Gate Q1 slice Q1-d3 plan v2 (`q1d3_plan_v2.md`, amendments A1-A14), round 2, 2026-10-08

Reviewer: codex gpt-6.1-sol (profile: default)
Raw output: `/tmp/ragflow-go-codex-review-q1d3planv2-85e652c2.out` (read-only sandbox, exit 0, no edits; `git status`
afterwards showed only another session's uncommitted `internal/server/config/*` work, present before Codex ran; concurrent sessions later also modified `internal/forkquery/route/*` and `worker/*`, none reviewed here, HEAD line numbers cited where they could differ). Every
Codex finding below was re-checked against the code or by a probe in the lab runtime by the Claude reviewer; findings
7-11 are the Claude reviewer's own additions. Severities are the Claude reviewer's (Codex's in brackets where they
differ).

## Scope
PLAN review (no diff): `q1d3_plan_v2.md` A1-A14 on top of `q1d3_plan.md`, against round 1 (`review_q1d3_plan.md`,
findings 1-14), the gate plans (`gate_q1_plan_v2.md`, `_v2_1`, `_v2_2`), rebase invariants L14/L17
(`docs/develop/go_lab_rebase_prompt.md`), the ledger (`go_migration_execution.md`, incl. commit `8a15271b0`, operator
decisions 2026-10-09), and the code: `internal/utility/token.go`, `internal/engine/qdrant/docengine.go`,
`internal/service/nlp/retrieval.go`, `internal/service/chat_pipeline.go`, the agent/agentic retrieval paths,
`internal/forkquery/route/route.go`, `internal/forkquery/worker/pool.go`, `cmd/ragflow_server.go:1205-1360`,
`internal/router/{router,agent_routes}.go`, `internal/handler/error.go`, the vendored fork
(`vision_sidecar/vendor/api/apps/__init__.py`, `restful_apis/dataset_api.py`), and the lab runtime's itsdangerous
(`.runtime/vision/site-packages/itsdangerous`, 2.2.0, same version as production `ragflow_test`, read-only probe).

Probes (lab runtime, `docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 ... /lab-python/bin/python -I`):
- `URLSafeTimedSerializer.loads` without `max_age` accepts a token minted 48 h in the past (timestamp age 172800 s).
- It also accepts: the signature with `==` appended; the signature in the standard base64 alphabet (`+`/`/`); 2, 3 or
  4 trailing spaces (1 is rejected); a non-ASCII suffix (`é`, `éé`); 4 different last characters of the 27-character
  signature (`8 9 - _` for the probed token). `token.go` rejects all of these (literal comparison of the encoded
  signature, `token.go:142`).
- A token whose timestamp is year 10000 raises `ValueError` (the fork then falls through to API tokens); an int JSON
  payload loads and `str()` gives the digits.
- Generator pitfall: subclassing `URLSafeTimedSerializer.get_timestamp` does **not** change the minted timestamp
  (identical tokens); the timestamp comes from `TimestampSigner.get_timestamp`, so aged/future goldens need
  `signer=<TimestampSigner subclass>` (verified: age 172800 s).

Lab state (read-only SELECTs, lab MySQL `ragflow_go`): 24 knowledgebases, 24 active, 0 without a `fork_dataset_profile`
row; 0 active dialogs, 0 canvases, 0 search apps.

## Findings

| # | Severity | Amendment | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | A3 | Propagation is not specified past the service guard, so refusals are still erased by outer consumers. `runSearch` retries and then returns `nil, nil` (`rag/agentic-rag/runtime/tool_search.go:801-804`): a guard in `RuntimeRetriever` (`tool_executor.go:2028-2055`, which itself propagates) is swallowed there, and `runSearch`'s signature (chunks, aggs) cannot carry an error. The chat pipeline logs a harness failure and continues with empty knowledge (`chat_pipeline.go:858-859`), so reasoning chats answer silently. Agent canvas: the tool returns `_ERROR` JSON plus the error (`agent/tool/retrieval.go:222-226`), but `tool_component.go:87-93` turns an `_ERROR` output into a **nil-error** component result, so the run continues. Ask: replaced by a generic "retrieval failed" (`ask_service.go:192-196`) and then a terminal `{"code": 0, ..., "data": true}` frame (`handler/searchbot.go:311-313`). Secondary reads swallow too: KG types/relations (`graph/pipeline.go:243-246, 273-276`), KG community (`graph/retrieval.go:111-113`), TOC (`toc_enhancer.go:293-297`, returns 0 added), vector hydration (`chunk/vector.go:85-89`, `chat_pipeline.go:3176-3177`), agentic KG/navigation (`tool_exploration.go:729-731`, `tool_navigation.go:108-110, 243-245`). | Name, per path, the terminal change that carries `ErrForkRetrieval` to the client (runSearch, harness in chat, canvas `_ERROR`, Ask), not only the guard. Per-route tests assert the client-visible named error. | VERIFIED |
| 2 | High | A3 | The engine refusal is not the first failure an upstream retrieval of a fork dataset meets. `nlp.RetrievalService.Search` calls `GetVector` (`nlp/retrieval.go:766`) before `docEngine.Search` (`:802`); the chat pipeline and the agent adapter resolve the embedding model before that. Today the API container is on network `lab` only (`docker/compose.go-app.yml`, `api.networks`), so a fork-dataset request on `/datasets/search`, chat or agents fails on the embedding call ("GetVector failed: ...") and never shows the named refusal. After §5 puts the API on `model-egress`, every refused upstream request spends one encode on production's shared Jina runtime before being refused (the recorded 2026-10-09 approval speaks to A11's fork-route encodes; whether it extends to encodes spent by upstream routes that are then refused is not stated and should be), and with the forwarder stopped (A11/A13's live case) the client again sees the embed error, not the name. Changing the engine message "in one place" also covers only the `:320` branch; filter-only reads are refused at `:323`/`:330` with other texts. | Place the `ErrForkRetrieval` check at the choke points **before model resolution and `GetVector`** on every path (`DatasetService.SearchDatasets`, `ChunkService.RetrievalTest`, `nlp.RetrievalService.Retrieval`, the chat pipeline before `getModels`' embedding step, the agent adapter, `RuntimeRetriever`), not only where the engine error is swallowed. Keep the engine message as a backstop and apply it to every `Search` refusal, not one branch. | VERIFIED (ordering, network); the encode reaching Jina after §5 is SUSPECTED (depends on the upstream driver resolving the lab instance) |
| 3 | Medium | A3 vs gate | `gate_q1_plan_v2.md:39-40`: "Fork-profile chats get a named refusal instead of `**ERROR**` until Q2", and acceptance 5 lists a live "fork-profile chat refusal". A3 drops the chat predicate ("no separate predicate") and relies on the engine error, which the level-0 chat renders as `**ERROR**: search failed: ...` (`chat_pipeline.go:933-938`) and reasoning chats swallow (finding 1). v2 contradicts the approved gate plan without recording an amendment. | Either reinstate a chat-level predicate (`AnyForkProfile(dialog.kb_ids)`, before model resolution) with the gate's named-refusal shape, or amend the gate text explicitly. | VERIFIED |
| 4 | Medium [High] | A2 | The write deadline is anchored at handler entry (`now + query.timeout + 10 s`), but the shell's computation deadline starts later, after authentication, body read and validation (`forkquery/route/route.go:600-608` at HEAD, `deadline := now().Add(timeout)`). A body that takes 30 s (allowed by A2's 60 s read deadline) plus a computation finishing within the 600 s budget delivers the answer at ~630 s, after the 610 s write deadline: the client gets a closed connection. The planned test (fake pool answering after 500 ms) cannot see this. Mechanism itself is sound: gin v1.12 `responseWriter.Unwrap` exists (`response_writer.go:57`) and no middleware re-wraps `c.Writer` (`router.go:145-151`, `ragflow_server.go:1222`). | Set the write deadline after the body read (or from the shell's own deadline) plus margin; add a delayed-body test. | VERIFIED |
| 5 | Medium | A1 | The plan still claims the decode is "the same ... as `token.go` (verified equal)". It is not: itsdangerous decodes the signature leniently (`encoding.py:28-38`: `want_bytes(..., "ascii", errors="ignore")`, padding added, `urlsafe_b64decode` with `validate=False` drops non-alphabet bytes) and compares **decoded** bytes (`signer.py:227-231`); `token.go:142` compares the encoded string. A valid token with `==` appended to the signature, with `+`/`/` alphabet, with a non-ASCII suffix or with a non-canonical last character authenticates in the fork and gets 401 in the lab (probed). The planned "trailing whitespace" golden is ambiguous: 1 space is rejected by Python, 2-4 accepted (and HTTP servers strip header OWS before either app sees it). | Decode the signature as itsdangerous does (lenient base64, then `hmac.Equal` on bytes) or record the stricter decode as a named deviation; goldens for padded, standard-alphabet, non-ASCII-suffix and non-canonical-last-char signatures; state the trailing-whitespace expectation per count. | VERIFIED (probe) |
| 6 | Low [Medium] | A1 | Divergences reachable only by a holder of the secret: Python rejects timestamps over 8 bytes (`_int64_struct`, `encoding.py:44`) and timestamps outside `datetime`'s range (year 10000 → `ValueError`, probed), while `token.go:186-193` truncates to 8 bytes and an age-free port accepts any; the fork does `str(jwt.loads(...))` over any JSON value (`__init__.py:194`), `token.go:60-63` requires a JSON string (lab-minted tokens are always strings, `DumpAccessToken`). The goldens' aged/future tokens must be minted through a `TimestampSigner` subclass (probe: a serializer-level `get_timestamp` override changes nothing), else they are fresh tokens and pin nothing. | Pin timestamp length/range and `str()` of non-string payloads, or record them; have the generator assert each golden's decoded timestamp age. | VERIFIED (probe) |
| 7 | Low [Medium] | A2 | A2 calls 60 s "the body budget", but the fork's `BODY_TIMEOUT` is 600 s (`__init__.py:75`, `QUART_BODY_TIMEOUT` unset in production `ragflow_test`, probed). A body arriving in 60-600 s succeeds in the fork and fails in the lab. | Use 600 s or record the shorter budget as a deviation with a test. | VERIFIED |
| 8 | Low [Medium] | A6/A8 | "Every method" via `registerAnyMethod` covers POST, GET, PUT, PATCH, DELETE, HEAD only (`router/agent_routes.go:119-129`); OPTIONS falls to `HandleNoRoute` (404 JSON). The fork answers OPTIONS through Quart's automatic options plus `cors(app, allow_origin="*")` (`__init__.py:63`; Codex's probe: HTTP 200, empty body, `Allow: OPTIONS, POST`). Go has no CORS middleware on the API (only admin/user handlers emit CORS headers), so this is upstream-wide. | Record OPTIONS/CORS as a deviation row (or register OPTIONS explicitly with the fork's answer) and pin it. | VERIFIED (Go side); fork OPTIONS body SUSPECTED (Codex probe, not reproduced) |
| 9 | Low | A8 | The `/datasets/:id/retrieval` parity entry is method-dependent in the fork: `DELETE /datasets/<dataset_id>/<index_type>` exists (`dataset_api.py:1403-1409`), so `DELETE /api/v1/datasets/x/retrieval` answers login_required (401) or code 101 "Invalid index type 'retrieval'", not MethodNotAllowed. Go has no such route. A blanket parity entry plus an "every method" test would pin the wrong answer for DELETE. | Parity body for POST/GET/PUT/PATCH (HEAD), a separate deviation row for DELETE. | VERIFIED |
| 10 | Low | A9 | `shutdownHTTPServer` returns early on error (`ragflow_server.go:1348-1351`); A9 defers `pool.Stop()` but lists the gateway shutdown after it without saying it is deferred too. A deferred `pool.Stop` runs at return, i.e. after any sequential gateway shutdown (wrong order), and a sequential gateway shutdown is skipped on the error path. The 30 s `shutdownCtx` is also spent by the API's shutdown. | Register `defer gateway shutdown (own short context)` before `defer pool.Stop()` so LIFO gives API → pool → gateway on both paths. | VERIFIED |
| 11 | Low | A3 (wording) | "No upstream route can read the fork's collections" is overstated: `GET /datasets/:id/documents/:document_id/chunks/:chunk_id` reads a fork chunk through `GetChunk` (`router.go:399`, `chunk/chunk.go:580`, `docengine.go:458`), and the filter-only `Search` is served (`docengine.go:315-381`), both L17-permitted lifecycle reads. Also `nlp.Retrieval` returns empty success for an empty question before any engine call (`nlp/retrieval.go:96-98`; the fork's `Dealer.retrieval` does the same, `vision_sidecar/vendor/rag/nlp/search.py:2441`), so "no empty success" tests must exempt that case. | Say "no upstream **retrieval** path"; exempt the empty-question case from the per-route tests. | VERIFIED |

## A3 swallow inventory (for the implementation)
Upstream paths a fork-dataset retrieval can take, and what the client sees today (engine error or the guard's error):

| Path | Behaviour | Where |
|---|---|---|
| `/datasets/search`, `/datasets/:id/search`, `/retrieval` (fork route off) | error returned | `service/dataset/search.go:24`, `nlp/retrieval.go:182-185` |
| `/searchbots/retrieval_test` | error returned | `service/chunk/chunk.go:446-448` |
| `/searchbots/mindmap`, `/chat/mindmap` | error returned | `handler/mindmap.go:56-58` |
| MCP (`/api/v1/mcp`, standalone listener) | error returned | `handler/mcp_retrieval.go:107-110` |
| `dify` retrieval | HTTP 500 with the error text | `handler/dify_retrieval_handler.go:279-286` |
| Chat level 0 (`/chat/completions`, OpenAI, sessions, chatbots) | `**ERROR**: ...` answer (gate wants a named refusal) | `chat_pipeline.go:911-938` |
| Chat reasoning (harness) | **swallowed**: warn, continue with empty knowledge | `chat_pipeline.go:858-859`; `tool_search.go:801-804` |
| Agentic runtime retrieval (agents, harness) | **swallowed** after one retry | `tool_search.go:796-804` |
| Agent canvas Retrieval component | `_ERROR` output, nil error: run continues | `agent/tool/retrieval.go:222-226`, `agent/component/tool_component.go:87-93` |
| `/searchbots/ask`, `/searches/:id/completion(s)` | generic "retrieval failed", then code-0 terminal frame | `ask_service.go:192-196`, `handler/searchbot.go:311-313` |
| KG (chat `use_kg`, dify `use_kg`, agentic KG) | **swallowed** | `chat_pipeline.go:990-997`, `dify_retrieval_handler.go:305`, `graph/pipeline.go:245, 275`, `graph/retrieval.go:112`, `tool_exploration.go:729-731` |
| TOC enhance, child chunks, vector hydration | **swallowed** (secondary reads, run after the main retrieval) | `toc_enhancer.go:293`, `nlp/retrieval.go:1082-1084`, `chunk/vector.go:85`, `chat_pipeline.go:3176` |

No upstream code reads Qdrant outside `DocEngine` except the fork's own paths: `forkrun/purge.go` (`VisionStore()`),
`forkindex` (ingestion gateway) and `forkquery` (the fork route). No other store holds fork chunks.

## Round 1 findings 1-14: resolved?

| R1 # | Resolved? | Reason |
|---|---|---|
| 1 | Partially | Age check, trimming and nested `Bearer ` handled; the "same decoding as token.go" claim is still wrong (findings 5, 6) and the aged/future goldens need the signer-level timestamp. |
| 2 | Partially | `ResponseController` works on this gin; the write deadline's anchor (finding 4) and the body budget (finding 7) remain. |
| 3 | Partially | The inventory is complete in its list and the Qdrant claim holds (every ranked/matched search refused at `docengine.go:319-320`, filter-only reads at `:322-330`; 24/24 active datasets fork-profile). Not complete as an answer: propagation past the guard (finding 1), guard placement before model calls (finding 2), and the gate's chat refusal (finding 3). |
| 4 | Resolved | Explicit parsing, missing-path rejection, every mode. (Working tree holds an uncommitted implementation by another session that additionally requires non-empty `endpoints` when `workers > 0`; A4 should state that rule. Not reviewed here.) |
| 5 | Resolved | Exact 200/code 100 `RequestEntityTooLarge` answer, `Content-Length` up front, limit+1 reader, three boundary tests. `tooLarge`/`serverErrorResponse` are unexported in `route`; the shell needs to export the answer or take an over-limit flag. |
| 6 | Resolved | Method → auth → body order matches `login_required` before `get_request_json`; OPTIONS is finding 8. |
| 7 | Resolved | Matches `__init__.py:191-235`: exception in the JWT block → API tokens, decoded-but-rejected → no user, status-filtered lab-local queries. |
| 8 | Partially | Registration switch in `Setup` and the parity path decided; OPTIONS (finding 8) and DELETE (finding 9) remain. |
| 9 | Partially | Order and PID 1 stated (the API binary is the container's PID 1, verified with `docker top`); the defer mechanics (finding 10) are not. |
| 10 | Resolved | Manifest and catalog at start-up; first-ready wait bounded by `startup_budget`, named `worker_start`. Satisfies gate v2 Q1-2 ("wait within their deadline or fail named"). |
| 11 | Resolved by the operator | Commit `8a15271b0` records the 2026-10-09 approval (query encodes outside the lease; forwarder runs while the route is served). A11's "pending" wording must become the recorded decision, and the L14 amendment text in `go_lab_rebase_prompt.md` is still to be written. |
| 12 | Resolved | Closure over `storage.Get`; the four pool constants match `worker.Config.validate` (`pool.go:83-92`). |
| 13 | Partially | Adds the original cases; misses the decoder variants (5, 6), a delayed-body deadline test (4), OPTIONS/DELETE (8, 9), and client-visible assertions per route (1). |
| 14 | Partially | L30's "auth = the fork's `login_required` (JWT without age check ...)" and "refused loudly everywhere" overstate until findings 1, 2, 5 are fixed or listed as deviations. |

## Verified clean
- A3 central claim: on `doc_engine: qdrant` (`service_conf.go-lab.yaml`) every retrieval `Search` is refused:
  ranked/matched/ordered at `docengine.go:319-320`; the empty-question `nlp.Search` carries `kb_id` + `available_int`
  filters and is refused at `:329-330`. `unsupported()` wraps `ErrUnsupported` (`connector.go:734`), so `errors.Is`
  holds after a message change. The named text must not contain `not_found` (`dify_retrieval_handler.go:281`
  string-matches it).
- A2 mechanism: gin v1.12.0 `responseWriter.Unwrap` (`response_writer.go:57`); only header-setting, logger and
  `gin.Recovery` middleware on the API engine; no reverse proxy in the lab (`compose.go-app.yml`).
- A4: matches round 1's fix. A5: matches the fork's error handler. A6, A7: match `__init__.py:150-235`.
- A9: `ragflow_server` is PID 1 in `ragflow-go-app-api-1` (no init); workers die with the container's PID namespace.
- A10: consistent with gate v2 Q1-2. A12: `ObjectReader` signature (`gateway.go:67`) and `worker.Config` fields.
- No contradiction with the lab rules: no runtime import or mount of `ragflow_p1`, no new Go-owned mutation path, the
  generator lives with the existing ones (`vision_sidecar/harness/gen_*_goldens.py`).
- L17 stays satisfied: `Search` stays refused; only its message changes.

## Tests touched
None (plan review; no code changed). The reviewer wrote only this file; probes ran in throwaway `--network none`
containers and read-only SELECTs on the lab MySQL; one read-only `printenv`/version probe on production `ragflow_test`.

## Verdict
**SHIP WITH FIXES** (Codex: SHIP WITH FIXES). Blocking before implementation: findings **1-3** (A3: terminal
propagation per path, the guard before model resolution on every path, and the gate's named chat refusal or an explicit
gate amendment), **4** (write-deadline anchor) and **5** (A1 decode claim and goldens). In the same revision: 6-11,
A11's wording updated to the operator's 2026-10-09 decision, and A4's `endpoints` rule.
