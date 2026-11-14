# Seam audit enumeration, unit E2 (2026-11-14)

Scope: six conflict files. Method: `git diff -U0/-U3 db1cd5929 HEAD -- <file>` for the lab hunks, `git diff db1cd5929 origin/main -- <file>`
for upstream's change, and a read-only three-way `git merge-file` of the three blobs in the scratchpad (nothing written to the
repository) to see exactly which lab hunks conflict. "Lines" = added + removed lines of the row (git -U0). Record format per
design.md. HEAD line numbers.

## 1. internal/service/dataset/crud.go (lab +224/-69; upstream +32/-24; 2 conflict regions)

Upstream changed: doc comments, `%w` error wrapping, `Select("id","name","location")` in `deleteDataset`, `createdKB` nil split,
`extractUniqueFileIDs` -> `common.Deduplicate`. Both conflict regions are where the lab moved the task deletes in the delete
transaction against upstream's `%w` wrapping of those exact lines.

| # | HEAD lines | Class | What it does | Owner | Conflict (upstream change) | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 13, 15 | D | imports `engine/qdrant` (used by row 10 only) and `ingestion/forkrun` | L24, L39 | n | qdrant import leaves with row 10 |
| 2 | 64-68 | D | `CreateDataset` refuses on `ForkSettingsMode` (the fork route creates the dataset) | L18, L31 | n | - |
| 3 | 191 (-49), 238-241, 252, 284-340 | C | the DSL / parent_child parser_config block extracted unchanged into exported `UpstreamParserConfig`, so upstream create, `CreateForkDataset` (fork_routes.go:275) and the lab-data importer (forkquery/labdata/columns.go:451) share one builder. 62 added, 51 removed | L36 ("the one builder"), L18 | n today; a future upstream edit of the removed inline block will conflict | body is upstream logic; relocating the function to a fork-owned file in the package would leave a 4-line call site as the only overlap |
| 4 | 398-408 | D | `GetDataset` adds fork profile config via `ProfileConfig` + `forkDatasetKeys` (11 lines, one extra DB read for every dataset) | L18 (Gate F F3/F15, G-N2) | n (adjacent to upstream's `%w` change, merged clean) | optional: one `d.addForkKeys(ctx, data, kb)` call |
| 5 | 521-546 | A | `deleteDataset` inline fork orchestration: `forkrun.GuardForkDocuments`, defer Release, Purge, `ForkProfileDAO.Get`, `BumpPurgeTokenUnderFence` | L24, L39 | n (next to upstream's `Select` change, merged clean) | `forkrun.BeginDatasetDelete(ctx, kb, docIDs) (release func(), isFork bool, err)`; call site 3 lines |
| 6 | 576, 578-580 | B | `deleteDatasetEngineData` result is checked and stops the delete; `docIDs` hoisted | L23 (engine delete errors returned, retryable) | n | upstream swallows chunk-delete errors (orphans indexed data): PR candidate; no register entry found by grep |
| 7 | 582-592 | A | after the engine delete: `forkrun.DropDatasetVision` and VG wipe through the `visualGraphWiper` assertion, gated on `forkProfile != nil` | L27, L39 | y (conflict 1: replaces the base tx-head lines upstream rewrapped) | one `forkrun.RetireDatasetFork(ctx, d.docEngine, kb, forkProfile)` in a fork-owned `dataset/fork_delete.go`; call site 1 line |
| 8 | 594, 596 (+2), base lines 533-542 removed (-10), 631-650 (+20) | C | lock-order reshape: index-task and per-document task deletes move after the document, knowledgebase and fork rows | L18 (lock order), L39 | y (conflicts 1 and 2: upstream `%w` on the moved lines) | resolve by taking `%w` onto the moved lines; the lines are lab-only, no clean split exists, keep |
| 9 | 625-627 | D | `ForkProfileDAO.DeleteByDataset(ctx, tx, kb.ID)` in the tx | L18 | n | - |
| 10 | 655-657, 662-707 | A | post-commit call plus `wipeVisualGraphAfterDelete` (46 lines: fence lock, bounded wipe), `visualGraphWiper` interface, `var _ visualGraphWiper = (*qdrant.DocEngine)(nil)` | L39 (review r1 A-F4) | n | move function, interface and assertion to `dataset/fork_delete.go` (same package); the call at 656 stays as one line. Codegraph: sole caller `deleteDataset:656`; the interface exists in three copies (forkrun/visualgraph.go:146, ingestion/service/fork_visual_graph.go:35, here) |
| 11 | 726 | C | `"Should not provide both 'id':%s and 'ids'%s"` fork-exact text | L34, commit 22dd8faf9 | n | - |
| 12 | 861-877, 889-891 | A | `ListDatasets` batch-reads fork profiles (`ProfileConfigs`) and calls `forkDatasetKeys` per item | L18 (Gate F amendment), L31 | n | `d.forkListConfigs(ctx, kbs)` in `dataset/fork_routes.go`; call sites 1 + 2 lines |
| 13 | 991-994, 996, 1001, 1003-1004, 1006 | B | `deleteDatasetEngineData` returns errors; metadata deleted by `{"id": docIDs}` instead of `{"kb_id"}` (Qdrant adapter admits only id/kb_id); the old doc comment is left duplicated above the new one (stale, fix in place) | L23 | n | PR candidate together with row 6 (same upstream defect) |

Callers (codegraph): `forkDatasetKeys` (fork_routes.go:186) is called from GetDataset:406, ListDatasets:890, forkDatasetResponse:376;
`deleteDatasetEngineData` from deleteDataset:578 and `TestDeleteDatasetEngineDataDeletesMetadataByDataset`.

Totals crud.go (293 changed lines): A 4 rows 106 (26+11+49+20); B 2 rows 19 (5+14); C 3 rows 147 (113+32+2); D 4 rows 21 (2+5+11+3).

## 2. internal/handler/dataset.go (lab +68/-1; upstream +44/-92; 1 conflict)

Upstream replaced the hand-built operation log with `common.StartOperationLog/FinishOperationLog` and dropped the `time` import.

| # | HEAD lines | Class | What it does | Owner | Conflict | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 48 | D | struct field `forkDatasetRoutes` on `DatasetsHandler` | L31 | n | - |
| 2 | 49-62 | A | the `forkDatasetRoutes` interface (5 methods, uses `time.Duration` and `dataset.ForkCheckAnswer`) declared in the upstream file (14 lines) | L31 | n textually; **silent compile break**: upstream removed the `"time"` import and the lab interface still uses `time.Duration` (merge-file result has no `time` import) | move the interface to `internal/handler/fork_settings.go` (fork-owned) |
| 3 | 82 | D | `h.forkDatasetRoutes = datasetsService` in the constructor | L31 | n | - |
| 4 | 251-266 | A | `CreateDataset` inline fork branch (read body, `CreateForkDataset`, error mapping, success), 16 lines | L31 | y (upstream deleted the `operationLog.UserID = user.ID` line this block follows) | `if h.serveForkCreate(c, user.ID) { return }`, body in fork_settings.go |
| 5 | 498-525 | A | `UpdateDataset` inline fork branch (lifts deadlines for the embedding check, `UpdateForkDataset`), 28 lines | L31 | n | `if h.serveForkUpdate(c, userID) { return }` in fork_settings.go |
| 6 | 1026 | D | `_` -> `user` in `CheckEmbedding` (1 removed, 1 added) | L31 | n | - |
| 7 | 1038-1044 | D | `CheckEmbedding` dispatches to `h.checkForkEmbedding` (fork_embedding_check.go:87, sole caller) | L31 | n | - |

Callers (codegraph): `readForkSettingsBody` 4 (incl. document.go:1706), `writeForkRouteError` 5, `checkForkEmbedding` 1.

Totals dataset.go (69): A 3 rows 58 (14+16+28); D 4 rows 11 (1+1+2+7).

## 3. internal/handler/chat_session.go (lab +28/-1; upstream +40/-0; 1 conflict)

Upstream added operation-log start/finish and resource tagging at the top of `ChatCompletions` and in the other handlers.

| # | HEAD lines | Class | What it does | Owner | Conflict | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 20, 34 | D | imports `bytes`, `forkanswer` | L37 | n | - |
| 2 | 167-176, 178 | C | body read once with `GetRawData`; map decoded with one `json.Decoder` (gin semantics) | L37 (Raw body) | y (upstream inserts `StartOperationLog` / `defer FinishOperationLog` at the same function head) | resolve: upstream's two lines first, then the lab read |
| 3 | 278, 310 | D | passes `json.RawMessage(body)` as the service's `forkBody` (stream and non-stream calls); service side is service/chat_session.go:1151, channel callers pass nil | L37 | n | - |
| 4 | 313-325 | A | non-stream error branch writes `forkanswer.RouteSuccess` / `RouteError` bytes verbatim with `c.Data` (13 lines) | L37 | n | `if writeForkRouteResult(c, err) { return }` helper in a fork-owned handler file |

Totals chat_session.go (29): A 1 row 13; C 1 row 12 (10+2); D 2 rows 4.

## 4. internal/service/chat_channel_test.go (lab +59/-2; upstream +5/-1; 2 conflicts)

Test-only. Upstream added a `Tenant` AutoMigrate and a tenant row in `createServiceTestMembership`; the lab did the same plus a role and tenant-status parameter.

| # | HEAD lines | Class | What it does | Owner | Conflict | Notes |
|---|---|---|---|---|---|---|
| 1 | 28 | B | AutoMigrate adds `entity.Tenant` (2 lines) | L29 | y (upstream adds the same, different position) | drop the lab edit, take upstream's |
| 2 | 74-84, 90 | B | `createServiceTestMembership` delegates to `createServiceTestMembershipWith(role, tenantStatus)` which creates the tenant (12 lines) | L29 | y (upstream inlines a tenant `FirstOrCreate` in the same function) | keep the lab helper, drop upstream's inline block |
| 3 | 161-172 | B | pin: an invitation (role `invite`) grants no channel access | L29 | n | - |
| 4 | 359-393 | B | pin: connector access follows the join rule (owner and member allowed; invite and stranger denied) | L29 | n | - |

Totals (61): B 4 rows 61.

## 5. internal/ingestion/service/ingestion_service.go (lab +99/-9; upstream +42/-11; 5 conflicts)

Upstream added `observability` worker identity (`handleAndExecute(w, handle)`, `runCtx` with `WithWorkerName`, a worker-name block on `taskCtx`),
`startEvaluationTaskReconciler`, a `handleEvaluationTask` dispatch and the `observability` import.

| # | HEAD lines | Class | What it does | Owner | Conflict | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 33, 37 | D | imports `forkrun`, `server` | L19, L24, L40 | y (import block: upstream adds `observability`) | - |
| 2 | 83-102, 139, 165-170, 221-222, 238-240 | A | fork state on `Ingestor`: pendingEnrichment(+Mu), enrichmentPublisher, sweep and marker cursors, visualGraphSweep flag, vgSweep, forkSweepWg, forkOnce/fork/forkErr; initialised in `NewIngestor` (including a `server.GetConfig()` read) | L19 (S6 enrichment), L24, L40 | n | one embedded `forkIngestorState` struct plus `newForkIngestorState(cfg)` in a fork-owned `service/fork_state.go`; leaves 1 field and 1 ctor line |
| 3 | 292-294 | D | `startForkPurgeSweep`, `startForkEnrichmentMarkers`, `startForkVisualGraphSweep` in `start()` | L24 (sweep start/join), L19, L40 | y (adjacent to upstream's `startEvaluationTaskReconciler`) | optional: collapse to `e.startForkSweeps()` |
| 4 | 553-559 | D | dispatch `TaskTypeForkEnrichment` to `handleForkEnrichment` | L19 (enrichment ledger row, S6) | y (adjacent to upstream's `handleEvaluationTask` dispatch) | - |
| 5 | 567-595 | A | per-delivery fork lease admission: `GetTask` read (runs for every task, fork or not), not-found ack, nack, `leaseForkRun` / `renewDuplicateHandle`, `defer releaseRun()` (29 lines) | L24 (anchor: the task read and the lease before `TransitionTaskToRunning`) | n | `runCtx, release, handled := e.admitForkDelivery(hb, handle, taskMessage.TaskID)` in service/fork_document.go; call site about 4 lines |
| 6 | 637-640, 646-660 (base 569-578 removed) | A | restructure: the lease `runCtx` becomes the task context, `executeTaskWithHeartbeat` moves into the `case`, the tail after the switch and one `return` are removed (16 lines) | L24 | y (conflicts 4 and 5: upstream's own `runCtx := e.ctx` + `WithWorkerName`, and its tail `taskCtx.Ctx` worker-name block). **Semantic collision**: both sides declare `runCtx` | keep upstream's tail: declare `baseCtx := e.ctx` before the switch, let `admitForkDelivery` replace it, pass it to `NewTaskContextForScheduling`; the diff shrinks to about 2 lines |
| 7 | 913 | D | `forkrun.LeaseLost(ctx, nil)` in the shutdown-abort condition | L24 | n | - |
| 8 | 943-947 | D | `clearPendingEnrichment` and lease-lost return in the failure path of `runTask` | L24, L19 | n | - |
| 9 | 980, 985 | D | `clearPendingEnrichment` on completion failure; `publishPendingEnrichment` after completion | L19 | n | - |
| 10 | 1288-1295 | D | `defaultRunDocumentTask` selector: `forkProfileOf`, then `runForkDocument` (sole caller) | L19 (anchor) | n | optional one-liner |
| 11 | 1446 | D | `forkSweepWg.Wait()` in `Stop` | L24 | n | - |

Codegraph: `handleAndExecute` has 43 affected symbols (worker loop, about 20 tests); upstream's `w *worker` parameter touches every
test call that passes one argument (handle_and_execute_test.go and fork tests).

Totals (108): A 3 rows 77 (32+29+16); D 8 rows 31 (2+3+8+2+5+2+8+1).

## 6. web/src/interfaces/database/dataset.ts (lab +90/-0; upstream +0/-22; 2 conflicts)

Upstream removed `graphrag`, `html4excel`, `raptor`, `task_page_size` and the `Raptor` / `Graphrag` interfaces (component-scoped config).
The lab additions are consumed only under `web/src/pages/dataset/setting/fork-profile/` (fork-owned).

| # | HEAD lines | Class | What it does | Owner | Conflict | Untangle sketch (A) |
|---|---|---|---|---|---|---|
| 1 | 59-87 | A | `IDataset` gains `fork_profile`, `fork_parser_config`, `graphrag_effective_limits`; new exported `GraphRagEffectiveLimits`, `GraphRagLimit` (consumers: fork-profile `graph-rag-form-fields.tsx`, `index.tsx`) | ledger D24 slice A (go_migration_execution.md:220-228, commit cf43e46ec); no L text for the web types | n | `web/src/pages/dataset/setting/fork-profile/types.ts` exports `ForkDatasetFields` and the limit types; `IDataset extends ForkDatasetFields` is one line (or fork-profile uses `IDataset & ForkDatasetFields` and the upstream file stays untouched) |
| 2 | 119-159 | A | `Parserconfig` gains `ocr`, `enable_vision_rag`, artifact-enrichment and heading-prefix gates and 25 `vision_*` keys | D24 slice A | n textually; **semantic risk**: the lab's `fork_parser_config?: Parserconfig` loses the `graphrag` / `raptor` fields upstream removed | define `ForkParserConfig` (full own shape) in the fork-profile types file |
| 3 | 171 | A | `Raptor.ext` | D24 slice A | y (upstream deleted `interface Raptor`) | into `ForkParserConfig`'s own raptor type |
| 4 | 184-202 | A | 19 `Graphrag` fields (`entity_extract_*`, provider outage and probe timeouts) | D24 slice A | y (upstream deleted `interface Graphrag`) | same file |

Open note: GET `graphrag_effective_limits` is "not served" by the Go fork routes per the rebase prompt (line 2196); grep finds the key in Go only
under `internal/forksettings`. Whether the backend sends it is outside this classification.

Totals (90): A 4 rows 90 (29+41+1+19).

## Summary

| Class | crud.go | handler/dataset.go | chat_session.go | chat_channel_test.go | ingestion_service.go | dataset.ts | Rows | Changed lines |
|---|---|---|---|---|---|---|---|---|
| A | 4 / 106 | 3 / 58 | 1 / 13 | 0 | 3 / 77 | 4 / 90 | 15 | 344 |
| B | 2 / 19 | 0 | 0 | 4 / 61 | 0 | 0 | 6 | 80 |
| C | 3 / 147 | 0 | 1 / 12 | 0 | 0 | 0 | 4 | 159 |
| D | 4 / 21 | 4 / 11 | 2 / 4 | 0 | 8 / 31 | 0 | 18 | 67 |
| E | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| File total | 293 | 69 | 29 | 61 | 108 | 90 | 43 | 650 |

(Rows are grouped hunks; git -U0 hunk count per file: crud 28, dataset.go 6, chat_session 7, chat_channel_test 6, ingestion_service 20, dataset.ts 4.)

NONE-invariant hunks: 0. Every row maps to an L-invariant or a ledger ruling. Weakest ties (indirect cite, worth an explicit invariant line):
dataset.ts rows 1-4 (ledger D24 slice A only); crud.go row 13 (the metadata-filter switch and stale duplicate comment are described in L23 only in
prose, no pin named); crud.go row 11 (L34 names the sites in prose, cite is via commit 22dd8faf9).

UNRESOLVED: none.

Merge-risk items not visible as conflict markers (found by the three-way merge-file on the blobs):
1. handler/dataset.go compiles broken after a merge: upstream removed the `time` import, the lab interface uses `time.Duration`.
2. ingestion_service.go: both sides declare `runCtx` in `handleAndExecute`; upstream's worker name must be carried onto the fork's lease context.
3. `handleAndExecute` signature change upstream (`w *worker`) touches every lab test calling it with one argument.
4. dataset.ts: the lab's `fork_parser_config?: Parserconfig` loses `graphrag` / `raptor` after the merge.
5. crud.go row 4 and ingestion row 5 add DB reads (`ProfileConfig`, `GetTask`) on the upstream path for non-fork datasets.

## Impact checked

Commands run (codegraph CLI; `git merge-file` on scratch blobs for conflict placement):
- `codegraph callers wipeVisualGraphAfterDelete` (1 caller: deleteDataset:656)
- `codegraph callers visualGraphWiper` (3 definitions: forkrun/visualgraph.go:146, ingestion/service/fork_visual_graph.go:35, dataset/crud.go:702; no callers)
- `codegraph callers forkDatasetKeys` (GetDataset, ListDatasets, forkDatasetResponse)
- `codegraph callers deleteDatasetEngineData` (deleteDataset, one test)
- `codegraph callers ForkSettingsMode` (handler CreateDataset, UpdateDataset, CheckEmbedding; service CreateDataset)
- `codegraph callers UpstreamParserConfig` (CreateDataset, CreateForkDataset, labKnowledgebaseParserConfig)
- `codegraph callers forkDatasetRoutes`, `readForkSettingsBody`, `writeForkRouteError`, `checkForkEmbedding`
- `codegraph callers ChatCompletions` (3 definitions: CLI, router route, service)
- `codegraph callers handleAndExecute`, `codegraph impact handleAndExecute` (43 affected symbols)
- `codegraph callers leaseForkRun`, `codegraph callers runForkDocument`
Not run: Serena `find_referencing_symbols` (no callback or method-value sites among these hunks; the one interface-satisfaction edge is
`*qdrant.DocEngine` -> `visualGraphWiper`, an explicit assertion at crud.go:707).
