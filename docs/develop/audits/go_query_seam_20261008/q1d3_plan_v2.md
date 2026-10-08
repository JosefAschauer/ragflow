# Gate Q1 — slice Q1-d3 plan v2: amendments after review (2026-10-09)

Applies on top of `q1d3_plan.md`; review `review_q1d3_plan.md` (SHIP WITH FIXES, 14 findings). Each item replaces
the v1 text it names. The d2 code it wires is now `2a7f12873` + fixes `24f7e70af`.

## A1 (finding 1, 14) — JWT decoding with the fork's semantics
Upstream's `utility.ExtractAccessToken` is **not** the fork's `Serializer.loads`: it rejects tokens older than 24 h or
from the future (`token.go:38, 158-166`), `TrimSpace`s the token and strips a second case-sensitive `"Bearer "`
(`token.go:48, 135`). The fork calls `jwt.loads(auth_token)` with no `max_age` (`__init__.py:194`;
itsdangerous checks age only when `max_age` is given). The route uses a lab-local `route.loadsAccessToken(token,
secret)`: the same HMAC-SHA1 key derivation and payload decoding as `token.go` (verified equal by the review), no age
check, no trimming, applied to the token after the fork's own bearer split. Goldens minted by the vendored
`itsdangerous` Serializer in the lab runtime (generator `harness/gen_auth_goldens.py`, fixed secret): fresh, 48 h old,
1 h in the future, trailing whitespace, nested `Bearer ` prefix, tampered signature, wrong secret, compressed payload.
Upstream's own middleware keeps its 24 h rule for the other routes (not this gate's business).

## A2 (finding 2) — the route's own deadlines
The main API server keeps `ReadTimeout` 60 s / `WriteTimeout` 180 s. The fork handler extends its own connection's
deadlines at entry with `http.NewResponseController`: read deadline = now + the body budget (60 s, the server's), write
deadline = now + `query.timeout` + 10 s. Test on a real `httptest.Server` whose `WriteTimeout` is shortened to 200 ms,
with a fake pool answering after 500 ms: the client gets the full answer.

## A3 (finding 3) — every upstream retrieval path fails loudly, by name
Facts (verified 2026-10-09): the lab's doc engine is Qdrant, whose ranked/matched retrieval search is refused with
`ErrUnsupported` for **every** dataset (L17, `qdrant/docengine.go:315`); every lab dataset carries a fork profile
(24 of 24 active). No upstream route can read the fork's collections; the risk is a caller that swallows the engine's
refusal and answers as if nothing was found (a silent empty answer).
- The engine's refusal message names the route: `qdrant contract operation unsupported: retrieval search (fork
  datasets are retrieved through POST /api/v1/retrieval)` (one place, `ErrUnsupported` kept for `errors.Is`).
- Inventory (codegraph callers + Serena references, recorded in the slice review): every path from a route to the
  engine's `Search` with ranked/matched requests — the reviewer's list: `/datasets/search`, `/datasets/:id/search`,
  `/retrieval` (when the fork route is not served), MCP (`/api/v1/mcp` and the standalone listener), `/searchbots/ask`,
  `/searchbots/retrieval_test`, `/searches/:id/completion(s)`, `/searchbots/mindmap`, `/chat/mindmap`, chat completions
  (`/chat/completions`, `/openai/:chat_id/chat/completions`, chat sessions, `/chatbots/:dialog_id/completions`), agents
  (run, component debug, webhooks, `/agentbots/:id/completions`: the retrieval tool, the agentic harness, the runtime
  retriever), the KG pipeline, `dify` retrieval. For each: does the refusal reach the client as an error?
- Every path that swallows it gets an explicit check before retrieval at its service choke point
  (`ErrForkRetrieval`, "fork datasets are retrieved through POST /api/v1/retrieval (Gate Q1)"), raised as that path
  raises its other errors. Tests: one per exposed route above, asserting the named error and no empty success.
- Fork-profile chats (Q2) are therefore refused by the same rule until Q2 serves them; no separate predicate.
- `ChunkHandler.RetrievalTest` is registered nowhere: dropped from the list.

## A4 (finding 4) — configuration fails start-up
`parseForkSidecarConfig` returns an error; `query` values are parsed explicitly (durations with `time.ParseDuration`
on the raw string, integers checked, `endpoints` as `host:port` with a lowercase host matching the worker's host
pattern and port 1-65535). `query.workers > 0` without `python`/`dir`, or any invalid `query` value, fails start-up in
**every** mode (one config file serves all modes; a broken block is a broken config). Tests per invalid value and per
missing path.

## A5 (finding 5) — the body limit
Over `max_content_length`: the fork's answer is HTTP 200, code 100, `<RequestEntityTooLarge '413: Request Entity Too
Large'>` (`server_error_response`), the shell's `tooLarge()` through `serverErrorResponse`. `Content-Length` over the
limit is answered before reading; a chunked body is read through a limit+1 reader. Tests: at the limit, limit+1 by
`Content-Length`, limit+1 chunked (with a small test limit).

## A6 (finding 6) — order: method, authentication, body
1. Not POST → `Serve` (the fork's 405 body; no auth, body unread). 2. `Authenticate`. 3. No user → the fork's 401,
body unread. 4. Read the bounded body (A5). 5. `Serve`. Tests: unauthenticated + oversized → 401 with the body unread
(a reader that fails the test when read); GET → 405 shape.

## A7 (finding 7) — authentication error paths, as `_load_user`
- Bearer: `authorization[:7].lower() == "bearer "` → Python `split(maxsplit=1)`; fewer than two parts → no user.
- JWT block: any error (secret unavailable, bad signature, payload, a DB error) falls through to API tokens; a
  **decoded** token whose access token is empty or shorter than 32 after strip, or matches no `status='1'` user, or
  whose user has an empty stored access token → no user, **no** API-token attempt.
- API token block: `api_token.token = <token>` → the user `id = tenant_id AND status = '1'` with a non-empty stored
  access token; any error → no user.
- Lab-local queries with the status condition (upstream's DAOs do not filter status).
- No user → the fork's 401. Tests per branch, including a DB error in each block.

## A8 (finding 8) — registration
`Router` gets an optional `ForkRetrieval gin.HandlerFunc`. `Setup` registers `/api/v1/retrieval` either upstream's way
(nil) or the fork handler for **every** method outside `AuthMiddleware` (as `registerAnyMethod` does), never both.
`/api/v1/datasets/:id/retrieval` (d1 deviation row 1): added to `HandleNoRoute`'s method-not-allowed parity list, so
it answers the fork's HTTP 200 code 100 `<MethodNotAllowed …>` body; the deviation row is updated. Tests: both modes,
every method, the parity path.

## A9 (finding 9) — shutdown
Order: API server `Shutdown` → `pool.Stop()` (deferred, runs on the error path too) → gateway server `Shutdown`.
Retrievals still running past the API's 30 s shutdown budget are cut; orphan cleanup relies on the API being the
container's PID 1 (recorded).

## A10 (finding 10) — a worker that never starts
The manifest and the factory catalog load at API start (start-up fails on error, as `newForkRunner`). Until a slot has
reached ready once, a request waits at most `startup_budget` for a worker and then fails `worker_start`
("the query worker has not started"); afterwards the request deadline applies as before. Test with a never-ready
fake.

## A11 (finding 11) — the shared Jina runtime (operator decision recorded as pending)
Query-time encodes (one query vector per request; vision: one visual query encode) reach production's shared
`jina-hf-runtime` through `model-egress:18080` outside `VisionRuntimeLease`, concurrently with lab ingestion. Proposal
for the operator: exempt query encodes from the lease (one short encode per request), and run the forwarder while the
fork route is served; L14 amended accordingly. With the forwarder stopped the API answers a named failure (the
worker's model error → the fork's code 100 answer, or `worker_*`), checked live. Until the operator answers, the live
smoke runs only while no lab ingestion is RUNNING.

## A12 (finding 12) — composition details
Object reader: `func(ctx, bucket, key) { return storage.Get(ctx, bucket, key) }`. Pool constants: `RSSInterval` 1 s,
`StopGrace` 10 s, `RestartBackoff` 1 s, `MaxRestartBackoff` 60 s (code constants, not configuration).

## A13 (finding 13) — verification additions
As listed under A1, A2, A5, A6, A7, A8, A10 and A3's per-route tests; each mutation-checked. Live: also one retrieval
with the forwarder stopped (named failure).

## A14 — invariant text
L30: route shell + worker pool + gateway + this wiring; refusals named; auth = the fork's `login_required` (JWT without
age check, API tokens, status checks) minus the session-cookie fallback; upstream retrieval on Qdrant refused loudly
everywhere.
