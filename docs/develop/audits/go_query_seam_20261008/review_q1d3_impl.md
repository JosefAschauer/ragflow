# Review: Q1-d3 implementation (fork `POST /api/v1/retrieval` in the Go API, upstream guards, chat refusals, auth port) and Q1-vg (S24/S25 through the gateway)

Reviewer: codex gpt-6.1-sol (profile: default). Read-only `codex exec -s read-only`, exit 0, two findings, log
`/tmp/ragflow-go-codex-review-q1d3impl-85e652c2.out`; the tree's `git status` was identical before and after the run.
Claude checked both claims against the code, re-rated Codex #1 (High -> Medium: the named refusal still reaches the
caller, the defect is the model call before it), reproduced Codex #2's Python side with a probe, probed production
read-only for finding 3 (`TRACE`/`FOO` to `ragflow_test:9380/api/v1/retrieval`, answered before authentication), and
added findings 3 and 4.

Scope: `git diff HEAD` plus the untracked files of this slice (patch `/tmp/ragflow-go-review-q1d3impl-85e652c2.patch`,
10,149 lines), excluding `internal/forkquery/labdata/`, `internal/forksettings/`,
`vision_sidecar/{canonical_validate.py,VALIDATE.md,test_canonical_validate.py}`, `docs/develop/audits/go_fork_settings_20261008/`
and `labdata_implementation_report.md`. The worker package was reviewed as a whole. Checked against
`q1d3_implementation_report.md`, `q1d3_plan.md` + `_v2`/`_v3`/`_v4` (C1-C16), `q1vg_plan.md`, `q1vg_report.md`,
`review_q1d3_plan_v3.md`, `review_q1vg.md`, the fork's `_load_user` (`vision_sidecar/vendor/api/apps/__init__.py:150-235`,
identical to production's `api/apps/__init__.py` in that span), `rag/nlp/search.py:613-700` (`_expand_visual_neighbors`),
and go1.27.1 `net/http/server.go` and gin v1.12.0 `response_writer.go`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | `internal/agent/tool/dataset_navigation.go:198-202` (primary nav search), with `internal/service/nlp/datasetnav.go:470-485` (`NavService.Search` -> `encodeNavQuery`) and `cmd/ragflow_server.go:1165-1167` (the API's nav service embeds through `service.NewNavEmbedder`) | `dataset_navigation_by_tree` calls the tenant's embedding model before any fork guard. The primary routing step `ns.Search(..., nil /*embd*/, ...)` embeds the topic (`encodeNavQuery` -> `ModelDriver.Embed`) per dataset; the lab's Qdrant engine then refuses the KNN read (`MatchExprs`, `docengine.go:323`), the error is swallowed (`continue`), and only the content-recall fallback reaches `NLPRetrievalAdapter.Search`'s guard. The named refusal does reach the caller, but after an outbound model call (now reachable: the API joined `model-egress`), which contradicts C1 ("one guard ... covers ... `dataset_navigation_by_tree`") and L30 ("refuses fork-profile datasets by name before any model call"). On an engine that serves nav KNN reads, a fork dataset with nav rows would be routed with no refusal at all. `TestDatasetNavigationContentRecallIsRefused` installs `emptyNavService` (`retrieval_fork_test.go:96-128`), so the embedding path is never exercised and the test passes with the defect. | Guard at the top of `InvokableRun`, after `datasetIDs` is resolved and before the nav loop (`dao.NewForkGuard(dao.ErrForkRetrieval)` held as a field, or the adapter's guard exposed), returning the refusal as the tool's error. Pin with a nav service fake whose `Search` fails the test when reached, plus an embedder fake that fails when called. | VERIFIED (whole path: `NavService.Search` -> `navScan` -> `navSearch` -> `docEngine.Search` with a `MatchDenseExpr`, `datasetnav.go:141-165, 543-546`, refused by the Qdrant engine at `docengine.go:323`; the swallowed error leads to the guarded fallback). Codex: High; Claude: Medium, because on the lab's engine the refusal still reaches the caller by name. — FIXED: `DatasetNavigationByTree` holds `forkGuard` (set by its constructor); `InvokableRun` checks it right after the tenant/dataset check, before the nav loop, over the dataset ids plus the ids of entries that name a valid dataset of the tenant (the content recall's adapter accepts names); the refusal is the tool's error (`errors.Is` `dao.ErrForkRetrieval`). Pin `TestDatasetNavigationIsRefusedBeforeTheNavSearch` (by id and by name; a nav fake whose `Search`/`ListClusters`/`ListChildren` fail the test, and the real `nlp.NavService` with an embedder that fails the test; model resolver fails when reached), mutation-checked; `emptyNavService` and the old test removed. |
| 2 | Low | `internal/forkquery/route/auth.go:133-135` (`pySplit`), pinned wrong by `internal/forkquery/route/auth_test.go:163` | `pySplit` trims trailing whitespace from the last field on the `maxsplit` branch; Python's `str.split(maxsplit=1)` keeps it (`"  Bearer tok  ".split(maxsplit=1)` -> `['Bearer', 'tok  ']`, probed). HTTP servers strip only SP/HTAB at the ends of a header value, so the divergence is reachable with trailing obs-text whitespace (`0x85`, `0xA0`, latin-1 decoded to U+0085/U+00A0, both `pySpace`). Example: `Bearer <jwt> \xa0\xa0`: the fork's signature segment becomes `<27 chars> \xc2\xa0\xc2\xa0` (32 bytes, no padding added), `urlsafe_b64decode` raises `Incorrect padding` (probed), `BadSignature` falls through to the API-token lookup with the suffixed token, no row -> 401; the lab strips the suffix and authenticates the user. An API token with such a suffix likely diverges the same way (the fork looks up the suffixed token; whether `utf8mb4_unicode_ci` equates a trailing U+00A0 with nothing was not probed: SUSPECTED for that sub-case). No privilege gain (a valid credential is still required); it is a parity break in the port the plan calls exact. `TestPySplit`'s row `{"  Bearer tok  ", {"Bearer", "tok"}}` asserts the wrong result; the auth goldens start below the header split. | On the `maxsplit` branch append `rest` unchanged (only leading whitespace was trimmed by the loop). Fix the `TestPySplit` row to `"tok  "`, and add an `Authenticate` case (header with a trailing `\xa0` suffix) whose expected answer comes from the lab runtime. | VERIFIED (code + CPython 3 probe of `split` and `urlsafe_b64decode`; Codex's itsdangerous probe). Codex: Low. — FIXED: `pySplit` keeps the remainder after `maxsplit` as it stands; `TestPySplit` row corrected (+ `\u00a0\u0085` rows); `TestAuthenticate` case `Bearer <jwt> \xa0\xa0` → no user, API-token attempt; four `trailing Unicode whitespace n` goldens regenerated in the lab runtime (`\xa0\xa0` and `\x85` decode, ` \xa0\xa0` and `\x85 \xa0` raise `BadTimeSignature`) and `TestAuthenticateGoldenBearerHeaders` sends every golden as a `Bearer` header; mutation-checked. Note: a valid JWT followed by `\xa0\xa0` alone (4 UTF-8 bytes) does authenticate on the fork; the 5-byte suffix with the space does not. |
| 3 | Low | `internal/router/router.go:206-210` with `internal/router/agent_routes.go:119-129` (`registerAnyMethod`: POST, GET, PUT, PATCH, DELETE, HEAD); `internal/forkquery/route/testdata/q1_deviations.json` `routes` | Methods outside those six on `/api/v1/retrieval` (`TRACE`, `CONNECT`, extension tokens) reach gin's NoRoute and answer `HandleNoRoute`'s 404 body; the fork answers its MethodNotAllowed parity body. Production probe (read-only, unauthenticated, 2026-10-09): `TRACE` and `FOO /api/v1/retrieval` -> `HTTP 200 {"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}`. C10 lists OPTIONS, CORS and the DELETE path as the route deviations; this one is unrecorded, and the router test checks only the six registered methods and OPTIONS. | Either answer it: in `HandleNoRoute`, when the fork route is served, a request to `/api/v1/retrieval` with a method other than OPTIONS gets the MethodNotAllowed parity body (as the `datasets/<id>/retrieval` rule does); or record a `routes` row "methods other than the six and OPTIONS" with the probe above. Pin with `TRACE` and one extension method in `fork_retrieval_test.go`. | VERIFIED (code + production probe). Claude. — FIXED: the router's NoRoute (`Router.noRoute`) hands every method on `/api/v1/retrieval` but OPTIONS to the fork handler when it is served, which answers Werkzeug's MethodNotAllowed (bytes equal production's, probed again for TRACE and FOO incl. the trailing newline); pin `TestRouterAnswersUnregisteredMethodsOnTheForkRoute` (TRACE, CONNECT, FOO through the real `route.Handler`; OPTIONS and upstream-only mode 404), mutation-checked; the OPTIONS deviation row's reason updated. |
| 4 | Low | `internal/agent/tool/retrieval_nlp.go:150-161` (`NewNLPRetrievalAdapter`) | The second exported constructor builds an adapter without `forkGuard`, contrary to C12 ("each guarded type holds the predicate as a field set by its constructor"). Every `Search` through such an adapter fails with "retrieval: fork guard is not configured". No production caller today (only `NewNLPRetrievalAdapterFromDeps` is wired in `cmd/ragflow_server.go:1021`), so nothing reachable is affected; a future caller would disable every agent retrieval. | Set `forkGuard: dao.NewForkGuard(dao.ErrForkRetrieval)` there too, or remove the constructor if only tests use it (AGENTS.md: reduce exported surface). | VERIFIED (code; grep of non-test callers). Claude. — FIXED: `NewNLPRetrievalAdapter` removed (its only caller was a test, now `&NLPRetrievalAdapter{}`); `NewNLPRetrievalAdapterFromDeps` is the one constructor and sets the guard. |

## Prior review findings: addressed?

- `review_q1d3_plan_v3.md` findings 1-15 map to plan v4 C1-C15; the implementation follows them except where C16
  corrects the plan (C6's canvas premise, checked against the canvas and Agent tests' paths) and finding 1 of this
  review (C1 does not cover the navigation tool's primary step).
- `review_q1vg.md` finding 1 (VG2's lab answer) is addressed by the `lab_fix` row with recorded lab ranks; its
  "missing pins" note (S25 re-encoding keeps numbers) by the numbers case in `TestNeighbourFetchIsCheckedAfterTheRead`.
  Its findings 2-5 are documents/sidecar items outside this slice (the report says so).

## Verified clean

- **`_load_user` port** (`auth.go`), read against the fork's `_load_user` and itsdangerous 2.2.0 / CPython 3.13
  semantics: empty header -> no user (the session fallback deliberately not served, logged); `authorization[:7].lower()`
  on the latin-1 text; `len(parts) < 2` -> no user without trying JWT or API token; JWT block: `get_secret_key`
  error, any `loads` exception and a store error fall through to API tokens, a decoded value that fails the empty or
  `< 32` code-point rule or finds no user (or a user with a blank stored token) answers no user without the API-token
  attempt; API-token block: any error -> no user, tenant -> `UserByID` with `status = '1'`, blank stored token -> no
  user; no BETA block (default auth types JWT, API). `loadsAccessToken`: last-`.` signature split, padding on the raw
  length, `a2b_base64` non-strict (`=` at quad position 0/1 skipped without counting, position >= 2 counting, early
  end once padded, `pads` not reset by skipped bytes, final quad position 1/2/3 an error) matches CPython's loop;
  timestamp > 8 bytes is `struct.error` (`bytes_to_int` unpacks `>Q`), > 253402300799 raises in
  `timestamp_to_datetime` on the `return_timestamp=True` path `TimedSerializer.loads` uses, both outside
  `BadSignature` so they fall through; `.` prefix -> zlib (trailing data ignored and checksum verified on both
  sides); UTF-8 strict; `json.loads` via `parsePyJSON`. `DBStore` auth queries carry the fork's status condition and no
  ORDER BY; `entity.User` has no soft-delete column.
- **Handler order and deadlines** (`handler.go`): method before authentication (werkzeug routing precedes
  `login_required`); body read only for an authenticated POST; declared over-limit length refused unread, chunked at
  limit+1. The read deadline set at entry does not cut the computation: go1.27.1 `startBackgroundRead`
  (`server.go:731-742`) clears the read deadline when the body hits EOF, so the background read that cancels the
  request context on error runs with no deadline. `http.NewResponseController` reaches the connection through gin's
  writer (`Unwrap`, gin v1.12.0 `response_writer.go:57`), so the deadline calls are not silently `ErrNotSupported`.
  One deadline: computed after the body read, carried in `Request.Deadline`, bounding `Serve`'s context and the
  delegation (`route.go` `Serve`, `retrieve`).
- **Loopback gateway** (`cmd/fork_retrieval.go:80-98`): `127.0.0.1:0`, ReadHeader 10 s, Read/Write = query timeout,
  Idle 60 s; every request needs exactly one delegation token (`gateway.go:110-120`). The admin process shares the
  namespace (stated in L14's amendment) and holds no token.
- **Composition and shutdown** (`cmd/ragflow_server.go`): API mode only (`runAPI` -> `startServer`). `defer
  stopForkRetrieval()` is registered before the listener and heartbeat defers, so LIFO runs it after
  `shutdownHTTPServer`, also on every error return after it; `stop` = `pool.Stop()` then `stopGateway()` with its 5 s
  context created inside. A `NewPool` failure stops the gateway before returning. Config: `fork_sidecar.query` strict
  (unknown keys, wrong types, non-positive durations, workers without python/dir or without endpoints fail start-up;
  `ParseDocEngineConfig` now returns the error). Manifest `source_head` and the factory catalog are read at start.
  Note: request contexts derive from the signal context (`BaseContext`), so in-flight retrievals are cut at the signal,
  before the 30 s drain; this is upstream behaviour and matches "in-flight retrievals are cut".
- **Guard placements** (each after its access check, before any model resolution or call): `SearchDatasets` after the
  access loop (`search.go:132-137`; `/datasets/search`, `/datasets/:id/search`, MCP `mcp_retrieval.go:107`);
  `ChunkService.RetrievalTest` after the ownership loop (`chunk.go:208-213`; retrieval_test, both mindmaps, Ask);
  dify after `Accessible` and before `GetEmbeddingModel`; the adapter after `resolveDatasets`, before
  `validateEmbeddingModels`; `nlp.RetrievalService.Search` at entry (backstop; `Retrieval` does no model work before
  it); `AsyncChat` after the no-KB branch and before the goroutine. Before `AsyncChat` the chat routes make no model call: `ChatCompletions` attaches `files` to the message without parsing them (`normalizeCompletionMessages`), and its `llm_id` check (`checkTenantLLMAPIKey`) and the tenant default are model-config resolutions (DB), as C3 allows; `ChatbotCompletion` likewise. Inventory by grep and reading: the harness
  retriever and `agentic_rag` are reached only from `chat_pipeline.retrieveViaHarness` (behind the chat guard;
  `agentic_rag` is imported only by `retrievalbridge/harness.go` and `cmd`); `GetRetrievalService()` is the
  `RuntimeAdapter` over the guarded adapter; the nav tree views (`ListNavClusters`/`ListNavChildren`) make no model
  call. Finding 1 is the one entry where a model call precedes the guard.
- **Refusal surfacing**: Ask (`errors.Is` on the sentinel; other errors keep "retrieval failed"); `/searchbots/ask`
  stops after an error delta; chat stream `fail` -> `sendSSECodedError` (code 102, text as answer, no `**ERROR**`);
  OpenAI route `writeDataError` (code 102) before any SSE; chatbot keeps a `CodedError`'s code; dify 500 with the text;
  canvas/agent through the terminal error event (the report's C16 correction checked against the tests' paths).
- **Visual graph**: `Delegation.VisualGraph` is set only for a vision request when a delegated dataset's
  `visual_graph_enabled` is truthy (the fork's master gate, `search.py:640`); registration refuses it without Vision;
  S24 needs Vision and VisualGraph (`shapes.go`), S25 without the flag is `route`; `serveNeighbours` checks kb scope on
  every point (non-map items are refused by `checkPoints` before the doc filter dereferences them) and filters by
  document under a restriction, re-encoding with `UseNumber`. Any-of over the delegated datasets only over-admits
  relative to the fork's single `parser_config` (stated in the report). VG2 `lab_fix`: `runLabFix` asserts the fork's
  answer fails `worker_scope`, the lab ranks are answered verbatim with the key mapping, and `<DVB>` is only in the
  golden; the gateway-side drop is pinned in `test_canonical_query.test_vg2_…` (lab runtime).
- **Router**: fork handler on the six methods in `apiNoAuth`, upstream `POST /retrieval` registered only without it
  (no double registration); `datasets/<id>/retrieval` parity rule excludes DELETE and OPTIONS as C10 states.
- **Worker package as a whole**: `ErrNotStarted` only while no slot has ever been ready (timer re-checks `everReady`
  before failing; admission released by the deferred receive on every path). The other agent's generalisation
  (`Contract` interface, per-name stderr grammar with `QuoteMeta`, protocol from the contract, validator answers also
  `type: "result"` per `VALIDATE.md:92`) keeps the query worker's behaviour.
- **`vision_sidecar/canonical_bootstrap.py`**: the change is the other agent's (Gate F): a `validate` mode joins
  `query` as a long-lived mode (input alarm cancelled, no per-run deadline). Nothing of Q1-d3 is in it.
- **Compose / L14 / L30**: `api` joins `model-egress` (the workers are its children); the L14 amendment names the
  admin's shared namespace and the probe set; L30's pin list names tests that all exist.

## Tests touched

- Finding 1: `TestDatasetNavigationContentRecallIsRefused` bypasses the embedding step (`emptyNavService`).
- Finding 2: `TestPySplit` pins the wrong trimming.
- The MySQL tier (`store_mysql_integration_test.go`) has no case for the new auth queries (`UserByAccessToken`,
  `UserByID`, `APITokenTenant` under `utf8mb4_unicode_ci`, NULL `access_token`, `status`); parity holds by
  construction (same SQL on the same column), but the Go query text itself is pinned only on SQLite.
- `TestHandlerDeadlines` runs the handler on an `httptest` server without gin; the gin path is safe by `Unwrap` (above),
  not by a test.
- Tests were not run in this review (the implementation report records a green run and a 33-row mutation table).

## Verdict

SHIP WITH FIXES. Fix finding 1 before the live smoke: it is a model call over the egress the API just joined, on a
path the slice claims is guarded before any model call, and its pin does not reach the path. Findings 2-4 are Low and
can ride in the same commit. Codex's verdict was also SHIP WITH FIXES (its #1 rated High; Claude rates it Medium
because the refusal still reaches the caller by name on the lab's engine).
