# Gate Q1 — slice Q1-d3 plan v3: amendments after review round 2 (2026-10-09)

Applies on top of `q1d3_plan.md` + `q1d3_plan_v2.md`; review `review_q1d3_plan_v2.md` (SHIP WITH FIXES, 11
findings). Each item replaces the v2 text it names. Operator decisions recorded 2026-10-09 (`8a15271b0`): the shared
Jina runtime is approved for query-time encodes (v2 A11 is decided, no longer pending); three production datasets
may be copied into the lab for testing (`lab_test_data_import_plan.md`).

## B1 (round 2 finding 5, 6; replaces v2 A1's decoding sentence)
`route.loadsAccessToken` reproduces itsdangerous 2.2.0's `URLSafeTimedSerializer.loads` without `max_age`, not
`token.go`: split at the last `.` (signature) and the next `.` (timestamp); the signature decoded leniently as
itsdangerous does (`want_bytes(…, "ascii", errors="ignore")`, `=` padding added, URL-safe base64 with non-alphabet
bytes dropped) and compared as bytes (`hmac.Equal`) with the HMAC-SHA1 of `itsdangerous`+`signer`+secret; the
timestamp decoded the same way and admitted only as itsdangerous admits it (at most 8 bytes, a value `datetime`
accepts); the payload (zlib when it starts with `.`) JSON-decoded and taken as Python's `str()` of the decoded value
(a JSON string → itself; other JSON values → their Python `str()`, then the fork's ≥ 32-char rule). Goldens from the
lab runtime's itsdangerous (generator `harness/gen_auth_goldens.py`, fixed secret; aged and future tokens minted
through a `TimestampSigner` subclass whose `get_timestamp` is overridden, the generator asserting each token's decoded
age): fresh; 48 h old; 1 h ahead; signature with `==` padding; signature in the `+`/`/` alphabet; non-ASCII suffix;
non-canonical last character; tampered; wrong secret; compressed payload; a 9-byte timestamp; a year-10000 timestamp;
a JSON number payload; trailing spaces 1-4 (each its own expectation: itsdangerous rejects one, accepts 2-4).

## B2 (round 2 finding 4, 7; replaces v2 A2)
Body read deadline = now + 600 s (the fork's `BODY_TIMEOUT`, `QUART_BODY_TIMEOUT` unset in production). The write
deadline is set **after** the body read, from the shell's own deadline: `Shell` gains `Deadline(now)` (the deadline it
gives the delegation) and the handler sets write deadline = that deadline + 30 s before calling `Serve`. Tests on a
real `httptest.Server` with shortened server timeouts: a fake pool answering after the server's `WriteTimeout`; a body
delivered slowly (a reader pausing past the server's `ReadTimeout`, within the route's) followed by an answer near the
shell's deadline.

## B3 (round 2 findings 1, 2, 3, 11; replaces v2 A3)
- **Guards before model resolution on every retrieval entry** (`ErrForkRetrieval`, "fork datasets are retrieved
  through POST /api/v1/retrieval (Gate Q1)"; predicate `AnyForkProfile(ctx, kbIDs)`, a DB error fails the request):
  `DatasetService.SearchDatasets` / `SearchDataset`, `ChunkService.RetrievalTest`, `nlp.RetrievalService.Retrieval`
  and `.Search` (at entry, before `GetVector`), the dify retrieval handler, the agent canvas Retrieval tool, the
  agentic runtime's `RuntimeRetriever`, the KG retrieval entry, the TOC enhancer. No refused request reaches a model.
- **Chats (gate plan v2:39-40): a named refusal**, not `**ERROR**`: the chat pipeline checks the dialog's `kb_ids`
  (`AnyForkProfile`) before resolving any model and answers `fork_profile_chat` ("fork-profile chats are served from
  Gate Q2") through the route's normal error envelope (non-streaming: code 102 + message; streaming: the first and
  only event is that error, then the stream ends). Covers `/chat/completions`, `/openai/:chat_id/chat/completions`,
  chat sessions, `/chatbots/:dialog_id/completions`, `/chat/mindmap`.
- **Loud where the route answers directly** (dataset search, `retrieval_test`, mindmap, MCP, dify): the guard's error
  is what they already return; tests assert it per route.
- **Swallowing consumers** (agent canvas `_ERROR` → nil error, the agentic `runSearch` → `nil, nil`, Ask's generic
  "retrieval failed" + code-0 frame, KG/TOC secondary reads): the guard makes the named text appear in their output
  (canvas `_ERROR` content, Ask's error text) and in the log, but the lab does not change how upstream agents and Ask
  continue after a tool error. Recorded on the deferred list: "upstream agents, the agentic runtime and search apps
  over fork datasets — continue after the refused retrieval; the fork's agents are their own gate" (production: 6
  canvases, 3 with retrieval, no search apps, measured 2026-10-09). Tests assert the named text in their outputs.
- Wording: "no upstream **retrieval** path reads the fork's collections" (lifecycle reads `GetChunk` and the
  filter-only `Search` stay, L17). The empty-question case answers empty before any guard in both systems and is
  exempt from the per-route tests.
- The engine's refusal texts (`docengine.go` ranked, multi-collection and filter refusals) all name the route, as a
  backstop.

## B4 (round 2 finding 8, 9; extends v2 A8)
OPTIONS: Go has no CORS on the API; the fork answers through Quart's automatic OPTIONS plus `quart_cors` (200,
empty body, `Allow`). Recorded as a deviation row (`OPTIONS /api/v1/retrieval`: the lab's `HandleNoRoute` 404 body) and
pinned. `/datasets/:id/retrieval`: POST, GET, PUT, PATCH, HEAD join the method-not-allowed parity list; DELETE gets
its own deviation row (the fork routes it to `delete_index`: 401 unauthenticated, code 101 "Invalid index type"
authenticated; the lab answers its NoRoute body). Both rows enter `q1_deviations.json`.

## B5 (round 2 finding 10; replaces v2 A9)
`defer gateway.Shutdown(own 5 s context)` is registered before `defer pool.Stop()`, so LIFO runs API → pool → gateway
on both the normal and the error path.

## B6 (round 2 finding 4 of round 1, carried)
A4 also states the rule the implementation already has: `query.workers > 0` needs at least one `endpoints` entry.

## B7 (round 2, A5 note)
The shell exports the over-limit answer (`route.BodyTooLarge()`), so the handler answers the fork's 200/code 100
`RequestEntityTooLarge` without a second copy of the envelope.

## B8 — verification additions
B1's goldens; B2's two server tests; per-route guard tests (each asserting no model call: the model resolver fake
fails the test when reached) and the chat refusal in both stream modes; the swallowing consumers' outputs carrying the
named text; OPTIONS and DELETE rows. Each mutation-checked. Live: as v2 (the lab has no dialogs, canvases or search apps
until test data exists; the chat refusal is tested live on a lab dialog created for the copied datasets).

## B9 — L30 text (replaces v2 A14)
Route shell + worker pool + gateway + this wiring; refusals named; auth = the fork's `login_required` with
itsdangerous's `loads` (no age check) and the status rules, minus the session-cookie fallback; every upstream retrieval
entry guarded before model resolution, fork-profile chats refused by name, upstream agents/search apps over fork
datasets on the deferred list.
