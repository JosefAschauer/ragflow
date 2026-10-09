# Gate Q1 — slice Q1-d3 plan v4: amendments after review round 3 (2026-10-09)

Applies on top of `q1d3_plan.md` + `_v2` + `_v3`; review `review_q1d3_plan_v3.md` (SHIP WITH FIXES, 15 findings).
Each item replaces the v3 text it names. Written together with the implementation; where the code forced a
decision the plans did not take, the rule is stated here (marked *decided*).

## C1 (finding 1; replaces B3's guard list for agents)
One guard in `NLPRetrievalAdapter.Search` (`agent/tool/retrieval_nlp.go`), after `resolveDatasets` and the
single-tenant check, before `validateEmbeddingModels`/`resolveEmbeddingModel`, on the `db` the adapter receives
(`RuntimeAdapter` already substitutes `dao.DB`). It covers the canvas Retrieval tool, `hybrid_search`,
`vector_search`, `bm25_search`, `dataset_navigation_by_tree` and `RuntimeAdapter` in one place; no per-tool guard.
Tests: the five registry names and the adapter itself, each with a model resolver fake that fails the test when
reached. The adapter has no access check of its own (upstream resolves datasets by id); the guard sits where
upstream's own "dataset not found" answer already sits.

## C2 (finding 2; replaces B3's Ask sentence)
`AskService.run` emits the error's text when `errors.Is(err, dao.ErrForkRetrieval)`; every other retrieval error
keeps upstream's `"retrieval failed"`. `/searchbots/ask` keeps a `hadError` flag and does not write the code-0
terminal frame after an error delta (`/searches/:id/completion(s)` already does). Tests on both routes: the named
text, no success frame. Ask leaves the deferred list.

## C3 (finding 3, 7; replaces B3's chat paragraph)
The guard is the first statement of `ChatPipelineService.AsyncChat` after the no-KB branch to `AsyncChatSolo` and
before the goroutine (so no model is *called* for a refused chat; caller-side DB-only resolutions — the OpenAI
route's explicit model, a session `llm_id`, Ask's default chat model — stay before it, so an invalid override
answers its own error first; B8's "fake fails when reached" is scoped to model calls). It returns
`dao.ErrForkChat` = `common.NewCodedError(CodeDataError, "fork-profile chats are served from Gate Q2 (lab refusal
fork_profile_chat)")`; a database error is returned as itself. Per route:

| route | mode | answer |
|---|---|---|
| `/chat/completions` (session-backed and legacy) | non-stream | HTTP 200 `{"code":102,"message":<text>}` (the handler's `CodedError` branch) |
| `/chat/completions` | stream | one frame `data:{"code": 102, "message": <text>, "data": {"answer": <text>, "reference": []}}`, then the stream ends; `fail` routes `dao.ErrForkChat` to `sendSSECodedError` (its code, no `**ERROR**`); every other error keeps upstream's 500/`**ERROR**` frame |
| `/openai/:chat_id/chat/completions` | stream and non-stream | JSON HTTP 200 code 102 + text (the existing pre-stream `writeDataError`; no SSE event, stated) |
| `/chatbots/:dialog_id/completions` | (always SSE) | JSON HTTP 200 code 102 + text before any frame (`ChatbotCompletion` maps a `*common.CodedError` from `AsyncChat` to its code, never the sanitized in-stream path) |

Stated: the session and chatbot routes persist the user's question before `AsyncChat` (upstream order), so a
refused turn leaves a stored question without an answer. One test per route × mode asserting the exact bytes.

## C4 (finding 4)
`/chat/mindmap` and `/searchbots/mindmap` are not chat routes: they answer code 103 with `ErrForkRetrieval`'s text
through `ChunkService.RetrievalTest`. Removed from the chat list.

## C5 (finding 5)
The agentic runtime is reachable only through reasoning chats; the chat guard refuses them before any model.
Dropped from the guard list and from the deferred entry. Pin: a fork-profile dialog with reasoning on never
invokes the harness retriever (a retriever fake that fails the test when reached).

## C6 (finding 6; gate amendment)
Gate text (plan v2 scope, "agent tool"): amended in the ledger — *the canvas Retrieval component answers the named
refusal in its `_ERROR` output and the run continues, as upstream continues after every tool error; the named text
is in the run's emitted events*. Deferred entry, narrowed: "a canvas run continues after the Retrieval component's
named `_ERROR` (upstream behaviour for every tool error); the fork's agents are their own gate". Tests: a compiled
canvas Begin → Retrieval run with a retrieval service answering `ErrForkRetrieval` completes and its emitted events
carry the text; an Agent's `hybrid_search` tool returns the named error.

## C7 (finding 8; replaces B2's second sentence)
One deadline. The handler computes `deadline = now + query.timeout` once, after the body read, and passes it in
`route.Request.Deadline`; `Serve` bounds its context by it and `retrieve` uses it for the delegation and the worker
call (no second clock). A zero `Deadline` (direct callers, tests) is filled at `Serve` entry with `now + Timeout`.
Write deadline after the body read = `deadline + 30 s`. Tests: a `Deadline` in the past → `worker_deadline` with no
worker call; a store that sleeps before the worker leaves the worker less budget (the delegation's deadline equals
the request's).

## C8 (finding 9)
At handler entry, before authentication: read deadline = now + 600 s (the fork's `BODY_TIMEOUT`), provisional write
deadline = now + 600 s + 30 s. After the body read the write deadline is tightened to C7's. Test on a real server
with `WriteTimeout` 200 ms: a chunked over-limit body delivered past 200 ms gets the 200/code 100
`RequestEntityTooLarge` answer.

## C9 (finding 10, 11; replaces B1's decoding sentences)
`route.loadsAccessToken` is itsdangerous 2.2.0 `URLSafeTimedSerializer.loads` without `max_age`:
- the header value as the fork sees it: latin-1 decoded (Quart), then `want_bytes` UTF-8 (`latin1()` + Go bytes);
- split at the last `.` (signature), then the last `.` of the rest (timestamp);
- `base64_decode`: `-_` → `+/`, `=` padding to `-len % 4` on the **raw** length (non-alphabet bytes included), then
  CPython 3.13 `binascii.a2b_base64(strict_mode=False)`: non-alphabet bytes dropped, a `=` at quad position ≥ 2
  with enough pads ends the decode and discards the rest, a `=` at position 0 or 1 is skipped, a final quad of
  one character or an unpadded 2–3 characters is an error (`want_bytes(…, "ascii", "ignore")` is a no-op on bytes);
- signature compared as bytes (`hmac.Equal`) with HMAC-SHA1(SHA1(`itsdangerous` + `signer` + secret), value);
- timestamp: decoded the same way, more than 8 bytes → malformed, empty → 0 (admitted), value > 253402300799
  (`datetime` range) → exception; every exception falls through to API tokens;
- payload: `.` prefix → zlib; UTF-8; `parsePyJSON` (Python `json.loads`: NaN/Infinity, exact ints, last duplicate
  key wins) rendered with `pyStr` (a JSON string → itself; `True`/`None`/`nan`/`inf`/`100000.0`/`[1, 2]`/
  `{'a': 'é'}` as Python's `str()`); the unstripped text is what the lookup compares, `strip()` serves only the
  empty and ≥ 32 checks.
- Recorded deviation (*decided*): a payload Python decodes but `parsePyJSON` refuses (nesting 257–~990, a lone
  surrogate, an integer past 4300 digits is refused by both) falls through to the API-token lookup; the fork
  finds no user for such a `str()` (or raises on the surrogate inside the JWT block and falls through too), so the
  answer is 401 either way.
Goldens (`harness/gen_auth_goldens.py`, lab runtime, fixed secret, aged/future tokens through a `TimestampSigner`
subclass with the generator asserting each decoded age): fresh; 48 h old; 1 h ahead; `sig=AAAA`; `sig==AAAA`;
`sig=`; `sig==`; `==` after 4 and after 5 signature characters; `+`/`/` alphabet; non-ASCII suffix; non-canonical
last character; a space inside the signature; trailing spaces 1–6; tampered; wrong secret; compressed payload;
empty timestamp; 9-byte timestamp; timestamps 253402300799 and 253402300800 and 2^63; junk-suffixed timestamp;
junk-suffixed payload; payloads NaN, 1e400, a 35-digit int, true, null, `[1,2]`, `{"a":"é"}`, 1E5, -0, duplicate
keys, a 32-char dict; a BOM payload; nested `Bearer`.

## C10 (finding 12; extends B4)
Deviation rows for the router, in `q1_deviations.json` under `routes` (asserted by a router test against the
recorded fork answers; the golden-backed `rows` keep the MethodNotAllowed case, whose text now names the parity
list): (1) `OPTIONS /api/v1/retrieval`: fork 200, empty body, `Allow: OPTIONS, POST` (+ CORS headers with an
`Origin`); lab: the `HandleNoRoute` 404 body. (2) CORS: the fork sends `access-control-allow-origin: *` on every
answer to a request with `Origin`, including the 401; the lab sends no CORS header on the fork route. (3)
`DELETE /api/v1/datasets/<id>/retrieval`: fork `delete_index` (401 unauthenticated; code 101 "Invalid index
type" authenticated); lab: the NoRoute 404 body. POST/GET/PUT/PATCH/HEAD on that path join `HandleNoRoute`'s
MethodNotAllowed parity list.

## C11 (finding 13)
The gateway's 5 s shutdown context is created inside the deferred closure; `defer` order: gateway shutdown
registered first, then `defer pool.Stop()`, both right after construction so every early return runs them.

## C12 (finding 14)
Guard positions: `DatasetService.SearchDatasets` after the access loop; `ChunkService.RetrievalTest` after the
ownership loop; the dify handler after `Accessible`; the adapter per C1; `nlp.RetrievalService.Search` at entry as the backstop
(`Retrieval` reaches it before any model call; the empty-question answer precedes it). One predicate `ForkProfileDAO.AnyForkProfile(ctx,
db, ids)` and the sentinel `dao.ErrForkRetrieval` ("fork datasets are retrieved through POST /api/v1/retrieval
(Gate Q1)"); a database error fails the request as itself. Each guarded type holds the predicate as a field set by
its constructor (the DAO on `dao.DB`); tests inject a fake (a nil predicate is a configuration error, never a skip).

## C13 (finding 15) — L30 text and L14 amendment
L30: route shell + worker pool + gateway + this wiring; refusals named; auth = the fork's `login_required` with
itsdangerous's `loads` (no age check, C9's decoding) and the status rules, minus the session-cookie fallback; every
upstream retrieval entry guarded before any model call (C1, C3, C12), fork-profile chats refused by name (C3), the
canvas continuation on the deferred list (C6). L14 amendment: the egress forwarder runs while the fork route is
served (query encodes outside the vision lease, operator 2026-10-09); the API container joins `model-egress`, the
admin service shares its namespace; probes from the API container.

## C14 (A10 pin, *decided*)
`worker.Pool.Call` fails `ErrNotStarted` after `StartupBudget` while no slot has ever reached ready (the route
answers `worker_start`); the existing pin `TestStartupWithinTheRequestDeadline` expected `ErrDeadline` for a
never-ready worker and now expects `ErrNotStarted` (the replacement check is unchanged).

## C15 — verification (replaces B8)
Unit: config (kept), `loadsAccessToken` goldens, `Authenticate` per branch, the handler (order, body limit, C7/C8
deadlines on a real server, verbatim answer), registration in both modes for every method plus C10's rows, each
guard site (C1, C3 per route × mode, C4, C5, C12) with model-call fakes, Ask (C2), the canvas run (C6), engine
texts, the pool's `ErrNotStarted`; each mutation-checked. Live (main session): as v2/v3.

## C16 — Corrections from the implementation (2026-10-09)
Checked against review round 3 findings 1-15 and the code; each replaces the v4 text it names.
- **C6 is wrong about canvases; the deferral narrows to "fork agents are their own gate".** Review round 3 finding 6
  assumed the canvas Retrieval component answers `_ERROR` with a nil error. It does not: `retrievalComponent.Invoke`
  (`agent/component/universe_a_wrappers.go`) returns the tool's error, so the run ends with the Runner's terminal
  `error` event carrying the text (not the internal-error placeholder; `canvasInvokeError` does not wrap it). An Agent
  component whose retrieval tool is refused fails with a ReAct `[NodeRunError]`, which `isAgentGraphRunError` does not
  turn into `_ERROR`, so its run ends the same way. Only tool-backed components (`tool_component.go`) continue after
  `_ERROR`, and none of them retrieves from datasets. No agent path continues after the refusal; the gate amendment
  recorded in the ledger states that the surfacing is the run's terminal error event. Tests: the canvas run through
  `Runner.Run` (`TestCanvasRunCarriesTheForkRefusal`) and an Agent with `hybrid_search` on a real ReAct graph with a
  scripted model (`TestAgentHybridSearchCarriesTheForkRefusal`).
- **C1 addition: `dataset_navigation_by_tree` swallowed the refusal.** Its content-recall fallback logged the
  adapter's error and answered `not_found` (or walked clusters): the name never reached the caller. It now returns
  `dao.ErrForkRetrieval` as the tool's error (other recall errors keep upstream's fallback).
- **C9 golden generator fix.** The "non-canonical last character" cases were named by the character, which depends on
  the fresh token's minting time, so `test_auth_goldens.test_regenerated_equals_committed` failed on every run after
  the commit minute. They are named by position now; goldens regenerated in the lab runtime.
- **Session cookie (v1 §3).** The handler logs a POST that carries a `session` cookie and no `Authorization` (answered
  401, deviation `session_cookie`).
- **Q1-vg integration (not in v1-v4).** VG1/VG0 answered through the worker; VG2 is a `lab_fix` deviation: the fork's
  own answer fails the shell's scope check, the lab's worker answer is `vision_sidecar/testdata/q1_lab_answers.json`
  (an independent run of the worker in the lab runtime gave the same ranks: vc4/vc5 move up one RRF rank, total 6, so
  "the golden minus the neighbour" is not the lab answer). `forkquery.Delegation.VisualGraph` (set by the route when a
  delegated vision dataset has `visual_graph_enabled` truthy) gates S24 (refused `filter`) and S25 (refused `route`);
  registering it without `Vision` is an error.
- **Existing chat-pipeline tests** that seed a KB without the `fork_dataset_profile` table now migrate it (the guard
  reads it; a missing table is a database error, which fails the chat, as C12 requires).
