# Gate Q1 slice Q1-d3 — implementation report (2026-10-09)

Branch `spike/go-qdrant-rc1`, uncommitted working tree (no commit, push or stash). Plans `q1d3_plan.md` + `_v2` + `_v3`
+ `_v4` (v4 gained section C16 with the corrections below); review `review_q1d3_plan_v3.md` findings 1-15. A previous
agent implemented most of the slice and stopped while writing tests; this report covers the finished state (its work
and mine). Production was read only (nothing touched); no container was restarted or recreated. Not done here: the
live smoke (main session), the `codex-code-reviewer` review of this diff.

## Plan items: what is implemented and where

| plan item | implementation | tests |
|---|---|---|
| v1 §1, v2 A4, v3 B6 — `fork_sidecar.query` config, start-up fails on invalid values | `internal/server/config/fork_sidecar_config.go`, `doc_engine_config.go` (main session's, kept) | `fork_sidecar_config_test.go` |
| v1 §2, v2 A9/A12, v3 B5, v4 C11 — composition in API mode only, shutdown API → workers → gateway, gateway's 5 s context created when it runs | `cmd/fork_retrieval.go` (`startForkRetrieval`), `cmd/ragflow_server.go` (`defer stopForkRetrieval()` after start; runs after the API server's sequential shutdown) | build of `./cmd` (no unit test; live smoke pending) |
| v1 §3, v2 A6, v3 B7 — handler: method → `login_required` → bounded body → shell; verbatim answer; `BodyTooLarge()` | `internal/forkquery/route/handler.go`, `decode.go` (`BodyTooLarge`) | `handler_test.go` `TestHandlerOrder`, `TestHandlerBodyLimit` |
| v2 A5 — body limit by `Content-Length` (unread) and chunked (limit+1) | `Handler.readBody` | `TestHandlerBodyLimit` |
| v4 C7 (finding 8) — one deadline, computed after the body read, in `Request.Deadline`; `Serve` bounds its context by it; zero filled with now + Timeout | `route.go` (`Request.Deadline`, `Serve`, `Shell.Deadline`, `retrieve(…, deadline, …)`), `handler.go` | `TestHandlerSingleDeadline`, `TestServeDeadline` |
| v4 C8 (finding 9) — read deadline 600 s and provisional write deadline at entry, write deadline = deadline + 30 s after the body | `handler.go` | `TestHandlerDeadlines` (real server, `WriteTimeout` 200 ms: slow answer, slow body, slow over-limit body) |
| v2 A1/A7, v3 B1, v4 C9 (findings 10, 11) — `_load_user` port; itsdangerous-exact `loads` | `internal/forkquery/route/auth.go` (`Authenticate`, `loadsAccessToken`, `pyBase64Decode`, `a2bBase64`), `store.go` (`DBStore` auth queries with `status = '1'`) | `auth_goldens_test.go` (56 lab-runtime goldens, wrong-secret, `a2b_base64` table), `auth_test.go` (every branch, DB errors per block, unstripped lookup, latin-1 header, `split`); sidecar `test_auth_goldens` |
| v1 §3 — session cookie not served, logged | `handler.go` (warning on a POST with a `session` cookie and no `Authorization`) | not pinned (log only) |
| v2 A8, v3 B4, v4 C10 (finding 12) — registration for every method outside `AuthMiddleware`, never both; `/datasets/:id/retrieval` parity list; OPTIONS / CORS / DELETE deviation rows | `internal/router/router.go` (`SetForkRetrieval`), `internal/handler/error.go` (parity regexp), `internal/forkquery/route/testdata/q1_deviations.json` (`routes`) | `internal/router/fork_retrieval_test.go` (both modes, every method, OPTIONS 404, the three route rows asserted, parity bodies decoded) |
| v2 A10, v4 C14 — never-ready worker fails `worker_start` after `StartupBudget` | `internal/forkquery/worker/pool.go` (`ErrNotStarted`, `everReady`), `route.go`, `answers.go` (`FailStart`) | `pool_test.go` `TestStartupWithinTheRequestDeadline`, `route_test.go` `TestPoolWorker` |
| v3 B3, v4 C12 (findings 7, 14) — guards after access checks, before any model call; one predicate; nil guard = configuration error | `dao/fork_profile.go` (`AnyForkProfile`, `ForkGuard`, `NewForkGuard`, `ErrForkRetrieval`, `ErrForkChat`); `service/dataset/{service,search}.go`, `service/chunk/chunk.go`, `handler/dify_retrieval_handler.go`, `service/nlp/retrieval.go` (backstop in `Search`) | `service/dataset/search_fork_test.go`, `service/chunk/retrieval_fork_test.go`, `handler/dify_retrieval_fork_test.go`, `service/nlp/retrieval_fork_test.go` (each: access first, no engine/model reached) |
| v4 C1 (finding 1) — agent choke point | `agent/tool/retrieval_nlp.go` (`NLPRetrievalAdapter.Search`: after `resolveDatasets`, before `validateEmbeddingModels`/`resolveEmbeddingModel`; nil `db` → `dao.DB`) | `agent/tool/retrieval_fork_test.go` (adapter, canvas Retrieval tool, `hybrid_search`/`vector_search`/`bm25_search`, `dataset_navigation_by_tree`; resolver fake fails when reached), `agent/retrievalbridge/runtime_adapter_fork_test.go` |
| C1 addition (mine) — `dataset_navigation_by_tree` swallowed the refusal into `not_found` | `agent/tool/dataset_navigation.go` (returns `dao.ErrForkRetrieval` as the tool error) | `TestDatasetNavigationContentRecallIsRefused` (replaced in the fix round below by `TestDatasetNavigationIsRefusedBeforeTheNavSearch`) |
| v4 C2 (finding 2) — Ask carries the text; `/searchbots/ask` sends no code-0 frame after an error | `service/ask_service.go`, `handler/searchbot.go` (`hadError`) | `service/ask_service_fork_test.go`, `handler/searchbot_fork_test.go` (`/searchbots/ask`, `/searches/:id/completion`) |
| v4 C3 (findings 3, 7) — chat refusal per route, no `**ERROR**`, no sanitized frame | `service/chat_pipeline.go` (guard in `AsyncChat` after the no-KB branch, before the goroutine), `service/chat_session.go` (`sendSSECodedError`), `service/bot_completion.go` (coded errors keep their code) | `service/chat_fork_test.go` (session stream: exact frame bytes; non-stream: code 102; chatbot: code 102 before any frame; OpenAI stream and non-stream: JSON code 102) |
| v4 C4 (finding 4) — both mindmaps code 103; `/searchbots/retrieval_test` and dataset search code 102 | existing handler error paths | `handler/searchbot_fork_test.go` `TestRetrievalRoutesAnswerTheForkRefusal` (mine) |
| v4 C5 (finding 5) — agentic runtime only via reasoning chats | chat guard | `TestReasoningChatIsRefusedBeforeTheHarness` (harness retriever fails when reached) |
| v4 C6 (finding 6) — canvas | no code change; **plan premise corrected** (C16): the run ends with a named terminal error event | `agent/canvas/fork_refusal_test.go` (rewritten: through `Runner.Run`, asserts the terminal `error` event's message carries the name and is not the internal placeholder), `agent/component/agent_fork_test.go` (mine: Agent + `hybrid_search` on a real ReAct graph with a scripted model) |
| v3 B3 — engine refusal texts name the route | `engine/qdrant/docengine.go` | `engine/qdrant/docengine_fork_test.go` |
| v1 §5, v4 C13 (finding 15) — API joins `model-egress`; L14 amendment, L30 | `docker/compose.go-app.yml`; `docs/develop/go_lab_rebase_prompt.md` (L14 "L30 amendment" paragraph, new L30) | — |
| finding 6 — gate amendment + deferred-list entry | `docs/develop/go_migration_execution.md` (checkpoint 2026-10-09 later, gate amendment, deferred entry "upstream agents over fork-profile datasets") | — |
| Q1-vg — route goldens | `route/golden_test.go`: VG1, VG0 in `throughWorker` and `visionOn` (+ VG2 in `visionOn`); `parserConfig` KBV `visual_graph` → `visual_graph_enabled` (fixture override) + `visual_graph_neighbor_k` 2; DVB seeds from the golden header; VG2 a `lab_fix` row (`runLabFix`, `labAnswer`) | `TestGoldens`, `TestGoldenClassification` |
| Q1-vg — `Delegation.VisualGraph` gates S24/S25 | `forkquery/registry.go` (field; VisualGraph without Vision refused), `shapes.go` (S24: `!e.Vision \|\| !e.VisualGraph` → `filter`), `gateway.go` (S25 without the flag → `route`), `route/route.go` (set when a delegated vision dataset has `visual_graph_enabled` truthy) | `gateway_test.go` `TestVisualGraphNeedsTheDelegationFlag` (mine), `route/visual_graph_test.go` `TestDelegationVisualGraphFollowsTheMasterGate` (mine) |
| review_q1vg "missing pins" — S25 re-encoding keeps numbers | (code unchanged) | `TestNeighbourFetchIsCheckedAfterTheRead` case "numbers survive the re-encoding" (big integer, 34-digit float) |

## Deviations from the plans, and why

1. **C6's premise was wrong** (review round 3 finding 6 assumed a nil-error `_ERROR` from the canvas Retrieval
   component). Code: `retrievalComponent.Invoke` returns the tool's error → `[NodeRunError]` → `canvasInvokeError`
   (not internal) → the Runner's terminal `error` event carries the text; agentbots forward it as code 500 with that
   message. An Agent's refused retrieval tool fails with `[NodeRunError]`, which `isAgentGraphRunError` does not map to
   `_ERROR`, so the Agent run ends too. The only `_ERROR`-continuing components are the tool-backed ones
   (`tool_component.go`: GitHub, ArXiv, …), none of which retrieves datasets. So nothing continues; the gate amendment
   in the ledger records that the surfacing is the terminal error event, and the deferred entry is "upstream agents over
   fork-profile datasets end with the named refusal; the fork's agents are their own gate".
2. **`dataset_navigation_by_tree`** (not in the plans): its content recall logged the refusal and answered `not_found`
   or walked clusters — the name was hidden. It now returns the refusal as its error.
3. **VG2 is a `lab_fix` deviation with the lab worker's recorded ranks**, not "golden minus the neighbour": dropping
   `vcb1` moves `vc4`/`vc5` up one RRF rank (similarity 0.013816… → 0.013968…, 0.013607… → 0.013754…), total 6,
   doc_aggs DV only. I measured this independently by running `canonical_query.py` in the lab runtime against
   `harness/q1_fake_gateway.py` (scratchpad `vg2/lab_vg2.py`, below); the result equals the coordinator's
   `vision_sidecar/testdata/q1_lab_answers.json`, which the test loads. The row also asserts that the fork's own answer
   fails the shell's scope check (`worker_scope`) and that `<DVB>` is in the golden and not in the lab answer.
4. **S25 without `VisualGraph` is refused as `route`** (a by-id vision fetch is not a request such a delegation makes);
   S24 keeps `filter` as before. The route sets the flag when **any** delegated vision dataset has the gate on (the fork
   reads one dataset's config; any-of is the narrowest flag the route can set without reproducing the fork's choice).
5. **Auth golden generator**: the three "non-canonical last character" cases were named by the character, which
   depends on the minting minute, so `test_regenerated_equals_committed` failed whenever the committed file was older
   than a minute. Named by position now; goldens regenerated in the lab runtime (56 cases, CPython 3.13.11,
   itsdangerous 2.2.0).
6. **Two existing chat-pipeline tests** (`TestAsyncChatHarnessQuote`, `TestAsyncChatEmptyResponseQuoteDisabled`) seed a
   KB without the `fork_dataset_profile` table; the guard's read failed. They now migrate the table (the guard's DB
   error failing the chat is the intended C12 behaviour).
7. **Router test logger**: `HandleNoRoute` logs through `common.Logger`, nil in the router test binary (the previous
   agent's panic). The test installs a no-op logger; `HandleNoRoute` unchanged. The parity test decodes the JSON (gin
   escapes `<`/`>` as `<`/`>`; JSON-equal to the fork's body, as for the existing parity paths).
8. A body read that fails mid-way (client gone, malformed chunking) answers the fork's 200/code 100 `BadRequest` form;
   Quart's own answer to that was not recorded (noted in `handler.go`).

## Retrieval call-site inventory (v2 A3)

Entries that retrieve dataset chunks for a request, each guarded or behind a guard: `DatasetService.SearchDatasets`
(`/datasets/search`, `/datasets/:id/search` via `SearchDataset`, upstream `/retrieval` when the fork route is off, MCP
`handler/mcp_retrieval.go`), `ChunkService.RetrievalTest` (`/searchbots/retrieval_test`, `/searchbots/mindmap`,
`/chat/mindmap`, Ask: `/searchbots/ask`, `/searches/:id/completion(s)`), the dify handler, `NLPRetrievalAdapter.Search`
(canvas Retrieval tool and component, `hybrid_search`/`vector_search`/`bm25_search`, `dataset_navigation_by_tree`,
`retrievalbridge.RuntimeAdapter`), `ChatPipelineService.AsyncChat` (every chat completion route; the harness/agentic
runtime, KG `kgPipeline.Retrieval` in `chat_pipeline.go`/`deep_researcher.go` and the TOC enhancer are reached only
behind it), `nlp.RetrievalService.Search` (backstop for every `Retrieval` caller: `dataset/search.go:325`,
`chunk/chunk.go:457`, `chat_pipeline.go:934`). The remaining `docEngine.Search` callers found by grep are lifecycle or
filter-only reads (document parse/artifacts/status, embeddings, file commit, structure graph) or other indexes
(memory, skills, wiki search, knowledge compile, graph search); on the lab's Qdrant engine their ranked or
multi-collection requests are refused by the engine with the route named (L17 backstop). This grep inventory was not
re-done with Serena reference search.

## Tests added or changed

New (mine): `route/visual_graph_test.go`, `agent/component/agent_fork_test.go`, `TestVisualGraphNeedsTheDelegationFlag`
and the numbers case in `forkquery/gateway_test.go`, `TestRetrievalRoutesAnswerTheForkRefusal` in
`handler/searchbot_fork_test.go`, `runLabFix`/`labAnswer` and the VG entries in `route/golden_test.go`, two
`TestA2bBase64` rows (`Q===`, `QUJDQ===`: the mutation table's m12 survived without them). Rewritten:
`agent/canvas/fork_refusal_test.go` (asserts one outcome, through the Runner), `TestDatasetNavigationContentRecallIsRefused`
(named error; replaced in the fix round), router tests (logger, decoded parity bodies). Data: `q1_deviations.json` (`routes`, VG2 row, row 1's
reason), `vision_sidecar/testdata/q1_auth_goldens.json` (regenerated), `vision_sidecar/harness/gen_auth_goldens.py`.
The previous agent's test files were all kept; each compiles and passes.

## Final test results

Pinned builder, `builder-test.sh ./internal/forkquery/... ./internal/server/... ./internal/handler/... ./internal/router/... ./internal/service/... ./internal/agent/... ./internal/engine/qdrant/... ./internal/dao/... ./cmd/... -count=1`, after `gofmt` (clean except `internal/forkquery/labdata/{export,points}.go`, another agent's files, not touched):

```
ok  	ragflow/internal/forkquery	2.799s
ok  	ragflow/internal/forkquery/labdata	191.888s
ok  	ragflow/internal/forkquery/route	10.389s
ok  	ragflow/internal/forkquery/worker	8.268s
ok  	ragflow/internal/server	0.547s
ok  	ragflow/internal/server/config	0.338s
ok  	ragflow/internal/handler	3.083s
ok  	ragflow/internal/handler/components_testpkg	1.222s
ok  	ragflow/internal/router	0.324s
ok  	ragflow/internal/service	5.218s
ok  	ragflow/internal/service/chunk	0.574s
ok  	ragflow/internal/service/dataset	2.419s
ok  	ragflow/internal/service/document	2.901s
ok  	ragflow/internal/service/file	0.182s
ok  	ragflow/internal/service/graph	0.060s
ok  	ragflow/internal/service/nav	0.003s
ok  	ragflow/internal/service/nlp	0.074s
ok  	ragflow/internal/service/wikisearch	0.015s
ok  	ragflow/internal/agent/audio	0.011s
ok  	ragflow/internal/agent/canvas	1.968s
ok  	ragflow/internal/agent/chat	0.106s
ok  	ragflow/internal/agent/component	0.711s
ok  	ragflow/internal/agent/component/io	0.025s
ok  	ragflow/internal/agent/dsl	0.007s
ok  	ragflow/internal/agent/retrievalbridge	0.086s
ok  	ragflow/internal/agent/runtime	0.072s
ok  	ragflow/internal/agent/sandbox	0.800s
ok  	ragflow/internal/agent/tool	1.006s
ok  	ragflow/internal/agent/workflowx	0.036s
ok  	ragflow/internal/engine/qdrant	0.020s
ok  	ragflow/internal/dao	61.179s
ok  	ragflow/cmd	0.045s
ok  	ragflow/internal/deepdoc/native	0.003s
ok  	ragflow/internal/deepdoc/native/croptest	0.002s
exit 0
```

MySQL tier (`builder-test-mysql.sh ./internal/forkquery/route/ -count=1 -run MySQL`, MySQL 8.4.5, utf8mb4_unicode_ci):

```
ok  	ragflow/internal/forkquery/route	48.952s
```

Sidecar auth goldens in the lab runtime (`docker run … ragflow-go-lab-app:local -B -m unittest -v test_auth_goldens`):

```
test_committed_shape … ok
test_regenerated_equals_committed … ok
Ran 2 tests in 0.202s
OK
```
(Before the generator fix the second test failed: "First differing element 20: non-canonical last character Z / J".)

## Mutation table

Each mutation was applied by `scratchpad/mut/run.py` (source restored and its sha256 checked after every run), the
targeted tests run through `builder-test.sh <pkg> -count=1 -run <regex>`. A mutant that does not compile is not
counted as a result (none occurred).

| # | mutation | run | observed |
|---|---|---|---|
| m01 | `route.go`: `visualGraph` never set | `TestDelegationVisualGraph…` | FAIL (VG1) |
| m02 | `route.go`: flag set for every vision request (gate ignored) | `TestDelegationVisualGraph…` | FAIL (V1, VG0) |
| m03 | `shapes.go`: S24 admitted without `VisualGraph` | `TestVisualGraphNeedsTheDelegationFlag` | FAIL |
| m04 | `gateway.go`: S25 admitted without `VisualGraph` | `TestVisualGraphNeedsTheDelegationFlag` | FAIL |
| m05 | `registry.go`: `VisualGraph` without `Vision` registered | `TestVisualGraphNeedsTheDelegationFlag` | FAIL |
| m06 | `gateway.go` `serveNeighbours`: `d.UseNumber()` removed | `TestNeighbourFetchIsCheckedAfterTheRead` | FAIL (numbers case) |
| m07 | `route.go` `checkScope`: document restriction ignored | `TestGoldens/VG2…` | FAIL (lab_fix: the fork's answer no longer fails the scope check) |
| m08 | `handler.go`: provisional write deadline at entry removed | `TestHandlerDeadlines` | FAIL |
| m09 | `handler.go`: request deadline shifted by 1 s from the shell's | `TestHandlerSingleDeadline` | FAIL |
| m10 | `route.go`: worker call bounded by its own `now + Timeout` | `TestHandlerSingleDeadline\|TestServeDeadline` | PASS — equivalent mutant: `Serve` already bounds the context by the one deadline, so the call context's deadline is the minimum; see m10c |
| m10c | m10 plus `Serve`'s context bound removed (two clocks) | `TestHandlerSingleDeadline\|TestServeDeadline` | FAIL |
| m11 | `handler.go`: declared over-limit `Content-Length` read anyway | `TestHandlerBodyLimit` | FAIL |
| m12 | `auth.go` `a2bBase64`: `=` counted from quad position 1 | `TestAuthGoldens\|TestA2bBase64` | PASS — survived; added rows `Q===`, `QUJDQ===` (CPython: error) |
| m12b | m12 again after the new rows | `TestAuthGoldens\|TestA2bBase64` | FAIL (`TestA2bBase64`) |
| m13 | `auth.go`: timestamps of 9 bytes admitted | `TestAuthGoldens` | FAIL |
| m14 | `auth.go`: timestamp 253402300800 admitted | `TestAuthGoldens` | FAIL |
| m15 | `auth.go`: decoded short token falls through to API tokens | `TestAuthenticate` | FAIL (short, blank) |
| m16 | `pool.go`: no start-up budget while never ready | `TestStartupWithinTheRequestDeadline` | FAIL |
| m17 | `retrieval_nlp.go`: adapter guard skipped | `Fork\|ForkRefusal\|DatasetNavigation` (agent/tool) | FAIL (adapter, tools, navigation) |
| m18 | `chat_pipeline.go`: chat guard skipped | chat refusal tests (service) | FAIL (AsyncChat, reasoning, chatbot, OpenAI) |
| m19 | `chat_session.go`: refusal sent as upstream's `**ERROR**` frame | `TestChatCompletionsStreamRefusesForkChatByName` | FAIL |
| m20 | `bot_completion.go`: coded error answered as 500 | `TestChatbotCompletionRefusesForkChatByName` | FAIL |
| m21 | `ask_service.go`: generic "retrieval failed" | `TestAskServiceNamesTheForkRefusal` | FAIL |
| m22 | `searchbot.go`: code-0 frame after an error | `TestSearchBotAskNamesTheForkRefusal` | FAIL |
| m23 | `dataset/search.go`: guard skipped | `TestSearchDatasetsRefusesForkProfileDatasets` | FAIL |
| m24 | `chunk/chunk.go`: guard skipped | `TestRetrievalTestRefusesForkProfileDatasets` | FAIL |
| m25 | `nlp/retrieval.go`: backstop skipped | `TestRetrievalSearchBackstopRefusesForkProfileDatasets` | FAIL |
| m26 | dify handler guard skipped | `TestDifyRetrievalRefusesForkProfileDatasets` | FAIL |
| m27 | `docengine.go`: route not named | `TestSearchRefusalsNameTheForkRoute` | FAIL |
| m28 | `router.go`: fork handler on POST only | `TestRouter` | FAIL |
| m29 | `router.go`: upstream `/retrieval` registered too | `TestRouter` | FAIL |
| m30 | `error.go`: DELETE on the parity list | `TestRouter` | FAIL (parity, deviation rows) |
| m31 | `dataset_navigation.go`: refusal swallowed again | `TestDatasetNavigationContentRecallIsRefused` | FAIL (fix round: the up-front guard now answers first; the content-recall mapping stays as a backstop that no test reaches) |
| m32 | `universe_a_wrappers.go`: Retrieval component answers `_ERROR`, nil error (the plan's assumed behaviour) | `TestCanvasRunCarriesTheForkRefusal` | FAIL |
| m33 | `agent.go`: every agent error as `_ERROR` | — | DID NOT COMPILE (unused variable); not a result, see m33b |
| m33b | `agent.go`: every non-empty agent error as `_ERROR` | `TestAgentHybridSearchCarriesTheForkRefusal` | FAIL |

Already mutation-checked by their authors and relied on unchanged here: the config parsing (main session) and the Q1-vg gateway pins (`q1vg_report.md` m1-m8).

## Tree state at the final run, and who changed what

The final green run compiled the working tree as a whole, which also held other sessions' concurrent, uncommitted
work I did not make or review: `internal/forkquery/worker/{frame,process}.go`, `internal/forksettings/`,
`internal/forkquery/labdata/`, `vision_sidecar/{canonical_bootstrap.py,canonical_validate.py,VALIDATE.md}`,
`vision_sidecar/harness/q1_fake_gateway.py`, `vision_sidecar/test_canonical_query.py`,
`vision_sidecar/test_retrieval_goldens.py`, `vision_sidecar/testdata/q1_lab_answers.json`,
`docs/develop/audits/go_query_seam_20261008/review_q1vg.md` and `docs/develop/audits/fork_defects_for_production.md`
(on my do-not-edit list; not touched). The Q1-vg gateway/sidecar side (`shapes.go`, `gateway.go` S24/S25,
`recorded_requests.json`, `gen_retrieval_goldens.py`, `q1_retrieval_goldens.json`, `q1a/inventory.md`) is the Q1-vg
agent's and the main session's; I changed only the `VisualGraph` gates in `shapes.go`/`gateway.go`.

- **Previous agent** (kept, verified, fixed where listed): `cmd/{ragflow_server,fork_retrieval}.go`,
  `docker/compose.go-app.yml`, `internal/dao/fork_profile.go`, `internal/engine/qdrant/docengine.go`,
  `internal/forkquery/route/{answers,decode,route,store,auth,handler}.go`, `internal/forkquery/worker/pool.go`,
  `internal/handler/{dify_retrieval_handler,error,searchbot}.go`, `internal/router/router.go`,
  `internal/agent/tool/retrieval_nlp.go`, `internal/service/{ask_service,bot_completion,chat_pipeline,chat_session}.go`,
  `internal/service/{chunk/chunk,dataset/search,dataset/service,nlp/retrieval}.go`, all `*_fork_test.go` /
  `auth*_test.go` / `handler_test.go` files, `vision_sidecar/{harness/gen_auth_goldens.py,test_auth_goldens.py,
  testdata/q1_auth_goldens.json}`, `q1d3_plan_v4.md`. Main session: `internal/server/config/*`.
- **Mine**: `internal/forkquery/{registry,shapes,gateway}.go` (VisualGraph), `internal/forkquery/gateway_test.go`
  (new test + numbers case), `internal/forkquery/route/route.go` (VisualGraph), `route/handler.go` (session-cookie
  log), `route/golden_test.go` (VG entries, `lab_fix`), `route/visual_graph_test.go`, `route/auth_goldens_test.go`
  (two rows), `route/testdata/q1_deviations.json`, `internal/agent/tool/dataset_navigation.go` + its test,
  `internal/agent/canvas/fork_refusal_test.go` (rewritten), `internal/agent/component/agent_fork_test.go`,
  `internal/handler/searchbot_fork_test.go` (route test), `internal/router/fork_retrieval_test.go` (logger, decoded
  bodies), `internal/service/chat_pipeline_test.go` (two migrations), `vision_sidecar/harness/gen_auth_goldens.py`
  (case names) + regenerated `q1_auth_goldens.json`, the L14 amendment and L30 in `go_lab_rebase_prompt.md`, the
  ledger entries in `go_migration_execution.md`, C16 in `q1d3_plan_v4.md`, this report.

`review_q1vg.md`: of its findings only 1 (VG2's lab answer) and the "missing pins" note (S25 numbers) concern the
route goldens and the gateway tests; both are addressed above. Findings 2-5 (stale "refuse" wording in the Q1-vg
report/plan/inventory, F-Q-16's production-fix wording, the fake gateway's dead constant, the 11,178 edge count)
are documents and sidecar files outside this slice; not addressed here.

## Open issues

- Not reviewed: this diff needs the `codex-code-reviewer` (gpt-6.1-sol) review before commit.
- Live smoke (v2/v3 §6: build with LLD 20, `--help`, redeploy api/admin, worker ready line, L14 probes from the API
  container, one text and one vision retrieval, the forwarder-stopped failure) is the main session's; not run here.
- The lab's `service_conf.yaml` `fork_sidecar.query` block (outside the repository) must be set for the route to be
  served.
- `cmd/fork_retrieval.go` composition has no unit test (covered only by the live smoke).
- The session-cookie log line and the write-deadline tightening after the body read (deadline + 30 s, below the
  provisional 630 s) are not pinned by a test; the provisional deadline is (m08).
- The retrieval call-site inventory is grep-based (above); a Serena `find_referencing_symbols` pass over
  `DocEngine.Search` was not run.
- Upstream agents over fork datasets fail by name (deferred list); production has 3 canvases with retrieval.

## Probe script (VG2 lab answer)

```python
# scratchpad vg2/lab_vg2.py, run: docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 \
#   --user 0:1000 --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar -v <dir>:/vg2:ro \
#   --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B /vg2/lab_vg2.py
import json, sys
sys.path.insert(0, "/sidecar")
import test_canonical_query as tq
from harness import q1_fake_gateway as fg
goldens, id_map = tq.golden_cases()
gateway = fg.FakeGateway(); worker = tq.WorkerProcess(gateway); worker.start()
cfg = {"vision": True, "visual_graph": True, "scope_documents": [fg.DV]}
frame = tq.retrieve(gateway.port, "lab-VG2", [fg.KBV], token=tq.TOKEN_A, cfg=cfg, vision=True, documents=[fg.DV])
answer = worker.ask(frame, token=tq.TOKEN_A, injections=(), **cfg)
print(json.dumps(tq.named(tq.route_body(answer["ranks"]), id_map)))
```
Result: chunks vc1, vc3, vc4 (0.013968253968253968), vc5 (0.01375473484848485), vc2, vc2; total 6; doc_aggs
`[{"count": 6, "doc_id": "<DV>", …}]`; VG1 through the same harness equals its golden.

## Fix round (review_q1d3_impl.md)

All four findings fixed in the working tree (no commit, push or stash; no container restarted). Production was only
probed read-only (`docker exec ragflow_test curl`).

| finding | change | pin (mutation) |
|---|---|---|
| 1 (Medium) — nav tool embedded the topic before any guard | `internal/agent/tool/dataset_navigation.go`: `DatasetNavigationByTree.forkGuard` set by `NewDatasetNavigationByTreeWithDefaults` (`dao.NewForkGuard(dao.ErrForkRetrieval)`); `InvokableRun` checks it right after the tenant/dataset check, before the nav loop (`NavService.Search` → `encodeNavQuery`) and the content recall; nil guard is a configuration error. The guard sees the dataset ids plus, per entry, the id of a valid dataset of the tenant with that name (`datasetIDsAndNamedIDs`), because the content recall's adapter resolves names: without it a name still embedded first. The content-recall `errors.Is` branch stays (backstop). | `retrieval_fork_test.go` `TestDatasetNavigationIsRefusedBeforeTheNavSearch`: by id and by name (`FORK`), once with a nav fake whose `Search`/`ListClusters`/`ListChildren` fail the test and once with the real `nlp.NavService` over an embedder that fails the test; `forkWorld`'s model resolver fails when reached; the tool's error is the refusal and its output empty. Replaces `TestDatasetNavigationContentRecallIsRefused` and `emptyNavService`. The five existing nav tests now install an empty dataset/fork-profile DB (`datasetDB`). Mutations: guard over no ids → fails ("searched the nav tree"); same with only the real NavService → fails ("embedded the topic"); name resolution off → fails on the name case. |
| 2 (Low) — `pySplit` stripped the remainder | `internal/forkquery/route/auth.go`: on the `maxsplit` branch the remainder is appended as it stands (Python keeps its trailing whitespace). | `auth_test.go`: `TestPySplit` row `"  Bearer tok  "` → `"tok  "` plus ` \u0085` rows; `TestAuthenticate` case `"Bearer " + jwt + " \xa0\xa0"` (wire bytes) → no user after the API-token attempt; new `TestAuthenticateGoldenBearerHeaders` sends every golden token as a latin-1 `Bearer` header and expects the user exactly when itsdangerous decodes it to the access token (otherwise no user, API-token attempt for an undecodable token). Goldens: `gen_auth_goldens.py` gained `trailing Unicode whitespace 1-4` (`\xa0\xa0`, ` \xa0\xa0`, `\x85`, `\x85 \xa0`), regenerated in the lab runtime (CPython 3.13.11, itsdangerous 2.2.0; 60 cases, the 56 earlier outcomes unchanged): 1 and 3 decode, 2 and 4 raise `BadTimeSignature`; sidecar `test_auth_goldens` 2/2 OK in the lab runtime. Mutation (trailing trim restored): `TestAuthenticate`, `TestAuthenticateGoldenBearerHeaders` (trailing spaces 1/5, Unicode 2/4) and `TestPySplit` fail. |
| 3 (Low) — TRACE/CONNECT/extension methods got NoRoute's 404 | `internal/router/router.go`: `engine.NoRoute(r.noRoute)`; with the fork handler set, a request to `/api/v1/retrieval` with any method but OPTIONS goes to the fork handler, whose method check answers Werkzeug's MethodNotAllowed (`data: null`, jsonify's trailing newline). `q1_deviations.json`: the OPTIONS row's reason names the NoRoute dispatch (no row added: the other methods are now parity). | `fork_retrieval_test.go` `TestRouterAnswersUnregisteredMethodsOnTheForkRoute`: TRACE, CONNECT and FOO through the real `route.Handler` (via `gin.WrapH`, as `cmd/fork_retrieval.go` composes it) answer exactly `{"code":100,"data":null,"message":"<MethodNotAllowed '405: Method Not Allowed'>"}\n`, which equals production's bytes (re-probed for TRACE and FOO, HTTP 200); OPTIONS and `TRACE /api/v1/retrieval/x` stay 404; without the fork handler TRACE and FOO are 404. Mutations: dispatch off → TRACE/CONNECT/FOO 404, test fails; OPTIONS no longer excluded → this test, `TestRouterServesForkRetrievalForEveryMethodOutsideAuth` and `TestRouterDeviationRows` fail. |
| 4 (Low) — unguarded `NewNLPRetrievalAdapter` | Removed from `internal/agent/tool/retrieval_nlp.go` (only a test called it). | `retrieval_nlp_test.go` `TestNLPRetrievalAdapter_NilService` builds `&NLPRetrievalAdapter{}` (nil service still answers `ErrRetrievalServiceMissing`). |

Notes on finding 1: the guard sits after the existing `ns == nil` early return, so a process without a nav service
answers its "not initialized" JSON rather than the refusal (no model call on that path either). Name resolution costs
one `GetByName` query per dataset entry per call. The content recall's `errors.Is` mapping (m31) is now a backstop
the up-front guard pre-empts; no test reaches it. `docs/develop/go_lab_rebase_prompt.md` L30: pin name updated, and
the NoRoute dispatch of finding 3 added to the recorded-deviations bullet.

Verification (offline builder, `bash build.sh --test … -count=1`): `./internal/forkquery/... ./internal/router/...
./internal/handler/... ./internal/agent/... ./internal/service/... ./cmd/...` all `ok` (forkquery, labdata, route,
worker, router, handler, components_testpkg, agent audio/canvas/chat/component/component io/dsl/retrievalbridge/
runtime/sandbox/tool/workflowx, service, service chunk/dataset/document/file/graph/nav/nlp/wikisearch, cmd);
`go vet` of `agent/tool`, `router`, `forkquery/route` clean; gofmt clean.

Found while fixing, not changed (outside these four findings): production answers `GET` and `TRACE
/api/v1/datasets/<id>/retrieval` with `{"code":100,"data":null,…}` (probed read-only 2026-10-09), while
`HandleNoRoute`'s parity rule answers `"data":false` through `common.ResponseWithCodeData` (and no trailing newline);
`TestRouterDatasetRetrievalParity` checks only code and message. The same `false` is used by the older
`/auth/login/`, `/chats//sessions` and `/sessions/` parity rows, whose production bodies were not re-probed here.

## Fix round 2 (review_q1d3_fix.md)

All five findings fixed in the working tree (no commit, push or stash; no container restarted). Production was only
probed read-only (`docker exec ragflow_test curl` to `127.0.0.1:9380`, GET/HEAD/TRACE/OPTIONS, 2026-10-09; no POST,
PUT, PATCH or DELETE sent) and its Werkzeug matcher read (`werkzeug/routing/matcher.py`, Werkzeug 3.1.8, the serving process's `/ragflow-src/.venv`).

| finding | change | pin |
|---|---|---|
| 1 + 2 — guard resolved entries untrimmed and by name unconditionally | `internal/agent/tool/retrieval_nlp.go`: new `resolveDatasetEntries` (trim, `GetByIDs` among valid datasets, `GetByName` in the tenant only for an unresolved entry; per-entry result), used by `NLPRetrievalAdapter.resolveDatasets` (its errors and messages unchanged) and by the navigation guard. `dataset_navigation.go`: `datasetIDs := compactStrings(canvasDatasetIDs(...))` once, so guard, nav loop and content recall see the same entries; the guard checks the trimmed entries plus the resolved ids (`datasetEntriesAndResolvedIDs`; the raw entries keep a fork id whose dataset is not `status = '1'` refused); `datasetIDsAndNamedIDs` removed. | `retrieval_fork_test.go`: `TestDatasetNavigationIsRefusedBeforeTheNavSearch` gains `" kb-fork"`, `"kb-fork "`, `" FORK"` (nav fake and real `nlp.NavService`/failing embedder, both fatal on reach); new `TestDatasetNavigationResolvesIDsBeforeNames`: plain dataset with id `fork` (= the fork dataset's name), nav fake returning `d1`, answer contains `d1`, no error. |
| 3 — slash variants and the trailing-slash redirect | `internal/handler/error.go`: `forkRulePath` (repeated slashes merged, trailing slashes dropped, as the fork's map with `merge_slashes` and `strict_slashes = False`, `api/apps/__init__.py:68`) and `IsForkRetrievalPath`; the dataset-retrieval rule matches `forkRulePath(URL.Path)`; `Router.noRoute` uses `handler.IsForkRetrievalPath`. The suspected case was real: gin answered `GET /api/v1/retrieval/` 301 and POST/PUT/PATCH/DELETE/HEAD 307 (mutation M4 output) before NoRoute runs; `router.go` also registers the fork handler on `/retrieval/` (production: POST there is the rule, the other methods its MethodNotAllowed). New `routes` row "POST on a merged-slash retrieval path" (`lab: fork_handler`): the fork 308-redirects `//api/v1//retrieval` and `/api/v1/retrieval//` (inferred from the matcher plus the OPTIONS probes, which answer exactly that 308; POST not sent), the lab's `RemoveExtraSlash` serves them directly. The OPTIONS row's fork text now names the slash variants (probed). `forkRouter` sets `RemoveExtraSlash` as `cmd/ragflow_server.go` does. | `fork_retrieval_test.go`: `TestRouterAnswersUnregisteredMethodsOnTheForkRoute` (TRACE `//api/v1//retrieval`, FOO `/api/v1//retrieval`, TRACE `/api/v1/retrieval/` and `//`, GET `/api/v1/retrieval/`, `//`, `//api/v1//retrieval`: exact bytes + `application/json`; OPTIONS on both paths and TRACE `/api/v1/retrieval/x`, `/retrievalx`, `/retrievalx/` 404); `TestRouterServesForkRetrievalForEveryMethodOutsideAuth` (every registered method on `/api/v1/retrieval/` reaches the fork handler); `TestRouterDatasetRetrievalParity` over `…/abc//retrieval`, `…/abc/retrieval/`, `//api/v1/datasets/abc/retrieval//`; `TestRouterDeviationRows` knows `fork_handler`. |
| 4 — parity bytes | `internal/forkquery/route/handler.go`: `methodNotAllowed()` (the one constructor, also used by `Shell.Serve`'s non-POST branch) and exported `WriteMethodNotAllowed(w)` via the route's `write` (Content-Type `application/json`, status 200). `HandleNoRoute` writes it for all four parity rows (no import cycle: `route` depends on none of handler/service/router). The Content-Type gap is closed too: the parity rows now send `application/json`, as production and the `/api/v1/retrieval` route do (re-probed: `GET /api/v1/auth/login/` and `TRACE /api/v1/retrieval` answer `content-type: application/json`, 82 bytes). | `internal/handler/error_test.go` `TestHandleNoRouteMatchesPythonMethodNotAllowed`: table over `GET /api/v1/auth/login/`, `POST /api/v1/chats//sessions`, `PATCH /api/v1/chats/chat-1/sessions/` and four dataset-retrieval variants; exact bytes, status 200, `application/json` (replaces the two code/message-only tests). `TestRouterDatasetRetrievalParity`: exact bytes and Content-Type. |
| 5 — L30 holder list | `docs/develop/go_lab_rebase_prompt.md` L30: `DatasetNavigationByTree.InvokableRun` named as a guard holder (before its nav search, over trimmed entries plus `resolveDatasetEntries` ids); the rebase rule names the tool's position and `NewDatasetNavigationByTreeWithDefaults`; the recorded-deviations bullet names the merged-slash POST row, `IsForkRetrievalPath`/`forkRulePath`, the `/retrieval/` registration and the one writer with exact bytes and Content-Type; pins list gains `TestDatasetNavigationResolvesIDsBeforeNames` and `TestHandleNoRouteMatchesPythonMethodNotAllowed`. | doc |

### Mutation table (fix round 2)

Each mutation applied to the working tree, the package tests run through the offline builder, the file restored
(logs `scratchpad/d3fix2-mut-*.log`).

| # | mutation | result |
|---|---|---|
| M1 | `resolveDatasetEntries` without its trim (the `InvokableRun` trim kept) | passes: the caller's trim alone covers the guard (expected; the helper's trim serves direct callers) |
| M1b | both trims removed (guard sees `" kb-fork"`) | `TestDatasetNavigationIsRefusedBeforeTheNavSearch` FAIL "a refused navigation searched the nav tree" |
| M2 | name lookup for every entry (old behaviour) | `TestDatasetNavigationResolvesIDsBeforeNames` FAIL with the fork refusal |
| M3 | `noRoute` compares the exact path | `TestRouterAnswersUnregisteredMethodsOnTheForkRoute` FAIL (TRACE `//api/v1//retrieval`, FOO `/api/v1//retrieval`, TRACE `/retrieval/`, `/retrieval//`: 404) |
| M4 | no `/retrieval/` registration | `TestRouterServesForkRetrievalForEveryMethodOutsideAuth` FAIL (POST/PUT/PATCH/DELETE/HEAD 307, GET 301), `TestRouterAnswersUnregisteredMethodsOnTheForkRoute` FAIL (GET `/retrieval/`, `/retrieval//` 301) |
| M5 | `forkRulePath` without slash merge | router (both retrieval tests) and `TestHandleNoRouteMatchesPythonMethodNotAllowed` FAIL |
| M6 | `forkRulePath` without trailing-slash trim | router (both retrieval tests) and `TestHandleNoRouteMatchesPythonMethodNotAllowed` FAIL |
| M7 | `HandleNoRoute` back on `common.ResponseWithCodeData(…, false, …)` | `TestRouterDatasetRetrievalParity` and `TestHandleNoRouteMatchesPythonMethodNotAllowed` FAIL (`data:false`, no newline, `charset=utf-8`) |
| M8 | `WriteMethodNotAllowed` with gin's `application/json; charset=utf-8` | `TestRouterDatasetRetrievalParity` and `TestHandleNoRouteMatchesPythonMethodNotAllowed` FAIL |

### Verification

Offline builder (`build.sh --test … -count=1`, log `scratchpad/d3fix2-final.log`): `./internal/agent/...
./internal/router/ ./internal/handler/... ./internal/forkquery/route/ ./internal/service/... ./cmd/` all `ok` (agent
audio/canvas/chat/component/component io/dsl/retrievalbridge/runtime/sandbox/tool/workflowx, router, handler,
handler components_testpkg, forkquery/route, service, service chunk/dataset/document/file/graph/nav/nlp/wikisearch,
cmd). gofmt clean on the touched packages.

Not verified: no lab-side live check (the running API container predates these changes); POST on the slash variants
was not sent to production (the 308 is inferred from the matcher and the OPTIONS probes). Out of scope and unchanged:
DELETE on `/api/v1/datasets/<id>/retrieval/` (production routes it to `delete_index` with `strict_slashes = False`,
per the matcher; the lab's answer was not checked); not probed (state-changing).

## Fix round 3 (review_round2_fixes.md)

Findings A1-A5 fixed in the working tree (no commit, push or stash; no container restarted). Production probed
read-only on 2026-10-09 (`docker exec ragflow_test curl --path-as-is`, OPTIONS and TRACE only): OPTIONS on
`/api/v1/datasets/abc/retrieval` and `…/retrieval/` 200, empty body, `allow: OPTIONS, DELETE`; on `…/abc//retrieval`
308 to `…/abc/retrieval`, on `…/retrieval//` and `//api/v1/datasets/abc/retrieval//` 308 to `…/retrieval/`; TRACE
`/api/v1/./retrieval` and `/api/v1/x/../retrieval` 404; the serving process's `VIRTUAL_ENV` is `/ragflow-src/.venv`
with `werkzeug-3.1.8.dist-info`. No DELETE was sent.

| finding | change | pin |
|---|---|---|
| A1 — error order of the shared resolver | `resolveDatasetEntries` takes `requireAll`: the adapter passes `true`, and the first entry that resolves neither by id nor by name ends the resolution with `dataset %q was not found` before any later name lookup (the adapter wraps it to the old `retrieval: dataset "X" was not found`); the adapter's per-entry nil checks are gone (one loop collects ids and tenants); L30's pins list names the new pin. The navigation guard passes `false` (`dataset_navigation.go`, the one-argument caller update) and still resolves every entry. | `retrieval_nlp_test.go` `TestNLPRetrievalAdapter_ResolveDatasetsStopsAtTheFirstMissingDataset` (`kb-1`, `missing`, `later`; the fake's `GetByName` fails for `later`): exact `retrieval: dataset "missing" was not found`. |
| A2 — DELETE/OPTIONS slash variants on the dataset path | `q1_deviations.json`: route rows carry `variants` (further paths with the same answers); the DELETE row's fork text covers `…/retrieval/` (`delete_index`, 401 / code 101) and the merged-slash 308s, inferred from the rule's `Allow: OPTIONS, DELETE` and the matcher (no DELETE sent); new row "OPTIONS /api/v1/datasets/<id>/retrieval" (fork 200 / 308 as probed, lab `no_route`); the `/api/v1/retrieval` OPTIONS row gains its probed variants. `error.go` unchanged (its DELETE/OPTIONS exclusion is what the rows record). | `fork_retrieval_test.go`: `TestRouterDeviationRows` serves the path and every variant of each row and requires the new row; `TestRouterDatasetRetrievalParity` adds `…/abc/retrieval//` and checks DELETE and OPTIONS 404 on all five dataset-path variants. |
| A3 — Werkzeug version | 3.1.8 cited in the merged-slash row and in the fix round 2 preamble above. | doc |
| A4 — dot segments | The merged-slash POST row's reason records that gin's `cleanPath` also resolves `.` and `..`, so `/api/v1/./retrieval` and `/api/v1/x/../retrieval` reach the fork handler for a registered method while production answers 404 (raw clients only). | the row's `variants` (`fork_handler`) in `TestRouterDeviationRows`. |
| A5 — L30 subject | `go_lab_rebase_prompt.md` L30 names `/api/v1/datasets/<id>/retrieval` and its slash variants, "every method but DELETE and OPTIONS", and lists both OPTIONS rows. | doc |

### Mutation (fix round 3)

| # | mutation | result |
|---|---|---|
| R3-M1 | A1 pin run before the fix (the shared resolver without the early return) | `TestNLPRetrievalAdapter_ResolveDatasetsStopsAtTheFirstMissingDataset` FAIL: `resolveDatasets error = retrieval: resolve dataset "later" by name: connection refused, want the first missing dataset` (log `scratchpad/round3-a1-prefix.log`) |
| R3-M2 | navigation guard passes `requireAll = true` | five `TestDatasetNavigation_*` FAIL with `dataset "kb1" was not found` (log `scratchpad/round3-mut-a1-nav.log`); restored |

### Verification (fix round 3)

Offline builder (`builder-test.sh ./internal/agent/tool/ ./internal/router/ ./internal/handler/
./internal/forkquery/route/ -count=1`, exit 0, log `scratchpad/round3-final3.log`): agent/tool, router, handler,
forkquery/route `ok`. gofmt clean on those packages. Not verified: no lab-side live check (the running API container
predates these changes); DELETE on the dataset path's slash variants is still inferred, not sent to production.
