# U3 layer 5, round 1 (enumerate only; fresh implementer, saved by the lead)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/brief_l5_r1.md`. Logs, probe overlay, package lists and the
implementer's notes: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/`. The subagent could not write report files;
the lead saved its reply text here **condensed throughout** (facts and citations kept; wording shortened). The
disposition table is the most condensed section; its per-row citations for the closed rows are re-listed and checked
in "Lead check".

**Outcome.** The layer-5 package set was compiled, tests included, under no tag, `integration`, `manual` and `e2e`
(`-run '^$' -gcflags=-e`), plus a `desktop` compile, and every package that compiles without the overlay ran its unit
tests. No worktree change: `git write-tree` = `d31e6c512`, `git diff --quiet` rc 0, only `?? .codegraph/` unstaged.
- **Without the overlay, 10 packages fail to build:** `admin`; `agent/{canvas,retrievalbridge,tool}`; `agentic_rag`;
  `handler` (production code); `handler/components_testpkg` and `router` (only through `handler`'s production code);
  `ingestion/knowledge_compile`; `ingestion/service`. Under `manual`, `ingestion/forkrun` also fails (C6). Every other
  error is in a test file.
- **Unit run of the 129 packages that compile raw:** 127 `ok`, 2 `FAIL` (one test each; neither is a compile item).
- **Four findings not on the carried list:** D1-KC (`knowledge_compile` lost HEAD's `recordWikiPageCommits`), D3b-Go
  (`deprecatedHTML4Excel` and its pin gone), BG-PY (the tag's `buildguard` Python-reference guard fails on 14 lab
  comments), C24-tail (`admin/forkmode_off_test.go` never moved to `service`).

## Runs (`wp17run.sh test …`; tags via `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=<tag>"`)
Probe overlay: one file, `probe/internal__handler__dataset.go` over `internal/handler/dataset.go` (`probe_mounts.txt`):
the `"time"` import, `datasetAppQuotaRefused(c, tenantID)` without the `operationLog` lines, line 544 removed.
Placeholders, not fixes.

| Run | Log | rc | Per-package result |
|---|---|---|---|
| no tag, raw | `c1_notag.log` | 1 | 131 ok, 10 FAIL |
| no tag + probe | `c2_notag_probe.log` | 1 | 133 ok, 8 FAIL; `router`, `components_testpkg` pass; 4 new `handler` test errors |
| `integration` + probe | `c3_integration_probe.log` | 1 | as c2 + `fork_enrichment_nats_integration_test.go:124`. `test/api` compiles, then fails at 300 s: `TestMain` login `127.0.0.1:9380 connection refused` (environment) |
| `manual` + probe | `c3_manual_probe.log` | 1 | as c2 + `ingestion/forkrun` (C6) |
| `e2e` + probe | `c3_e2e_probe.log` | 1 | as c2; `test/e2e/opengauss` ok |
| `desktop` (`internal/desktop/...`, `internal/webui/...`) | `c4_desktop.log` | 1 | environment only: `webui` `assets_desktop.go:30` no built dist; `desktop` type-checks, link fails on 4 `inf_embedded_*` symbols |
| unit `-v`, 129 packages (`test_pkgs.txt`) | `t1_unit.log` | 1 | 127 ok, 2 FAIL (`ingestion/task`, `tools/buildguard`); 16590 PASS, 2 FAIL, 51 SKIP |

- In tagged runs `./internal/desktop/...` matched no packages (needs the `desktop` tag), hence c4.
- `build.sh` never reached `run_native_tests` (the `go test` step failed); `deepdoc/native` ran inside the package set
  and passed.
- **Not reached:** `docs/develop/audits/vision_critical_path_20261018/s3b` (`package forkquery`, `//go:build
  s3b_classify`, compiles only overlaid into `internal/forkquery`; no `build.sh` tier sets the tag): unreachable,
  unchecked. Tags `cgo_thincner` (`ingestion/compilation/extractor`) and `migration_examples` (layer 2) not compiled.
- Skips (51): Pregel harness 27; missing font/PDF/SPM assets 14; env-var captures/oracles 4; other 6. None from a merge
  item.
- Vet cannot run on the 10 blocked packages until they compile.

## Error → item map
| Error | Item |
|---|---|
| `handler/dataset.go:65:30` undefined `time` | **L-TIME** (merge break: the `dataset_kind` interface uses `time.Duration`; import dropped) |
| `handler/dataset.go:298:32`, `:349:31` `datasetAppQuotaRefused` arity; `:544:3` undefined `operationLog` | **C16** (helper `:369-391` still takes `*common.OperationLog`) |
| `router`, `handler/components_testpkg` FAIL (c1 only) | `handler` production (L-TIME, C16) |
| `handler/dify_retrieval_feature_gate_test.go:31`, `dify_retrieval_fork_test.go:72,137`, `handler/forkmode_off_test.go:36` `setupDifyTest` | **L-DIFY**: tag's `setupDifyTest(t, userID)` (`dify_retrieval_handler_test.go:161`) |
| `admin/bootstrap_test.go:1078:93` `CreateUser` arity | **L-CU**: tag added `nickname` (`admin/service.go:154`) |
| `admin/forkmode_off_test.go:24,37,52,53` | **C24-tail**: lab file not moved; fixtures now in `service/user_delete_{vg,vision,fork,}_test.go` |
| `agent/tool/retrieval_fork_served_test.go:86`, `retrieval_fork_test.go:59`, `agent/canvas/fork_refusal_test.go:127`, `agent/retrievalbridge/runtime_adapter_fork_test.go:50` | **L-EMB**: tag's `RetrievalModelConstructors.Embedding` is `func(ctx, *entity.Knowledgebase)` (`agent/tool/retrieval_nlp.go:114`) |
| `agent/tool/retrieval_fork_served_test.go:89` `spyEnhancer.FilterDocuments` | **L-EMB**: tag added `tenantID string` (`retrieval_nlp.go:132-140`) |
| `agentic_rag/deep_read_paging_test.go:59,106,130` `GrepRequest.TenantID`; `:140` `structureNodeLoader` arity | **C40**: tenant from `IndexNamesFor` → `DatasetTenants` / `WithDatasetTenants(ctx, …)` (`tenant_index.go:39,86`) |
| `ingestion/knowledge_compile/vectorless_store_test.go:84` `commitService`, `recordingPageCommitter` | **D1-KC** |
| `ingestion/service/nil_database_guard_test.go:62` | **C41** |
| `ingestion/service/*_test.go` `newUnitIngestor` 3 args (25 sites; `integration`: `fork_enrichment_nats_integration_test.go:124`) | **L-ING-a**: tag helper (`test_helpers_test.go:43`) dropped the supported-types argument |
| `ingestion/service/*_test.go` `handleAndExecute` (17 sites) | **L-ING-b**: tag `handleAndExecute(w *worker, handle)` (`ingestion_service.go:590`); tag tests pass `nil` |
| `complete_task_not_found_test.go:51`, `fork_done_gate_test.go:437` | **L-ING-c**: `completeTask` returns `(entity.TaskStatus, error)` since U2 5a |
| `manual`: `forkrun/vision_replay_manual_test.go:315` `dao.InitDB(ctx, false)` | **C6**: `InitDB()` (`dao/database.go:641`) |

## Test FAIL → root cause (t1)
1. **`ingestion/task` `TestDirtyWikiProductsVectorlessRefusalReachesTheTask`** (lab U5a pin): at
   `wiki_products_vectorless_test.go:82` gets `Wiki dirty compile: complete active plans are required`, wants
   `ErrStoreMissing`. The tag added a precondition before the store write: with `fullReplace=false`,
   `replaceLockedDirtyWikiProducts` → `dirtyWikiPlannedSlugs` refuses on empty `activeStates`
   (`knowledge_compiler_wiring.go:651-652`); the pin passes `nil, false`. Proposed: one valid `kc.WikiMapActiveState`
   in the fixture (scope `t1/kb1/d1`, payload `{"plan":[{"slug":"alpha","page_type":"entity"}]}`); mutant: drop the
   `ErrStoreMissing` refusal in the Qdrant insert.
2. **`tools/buildguard` `TestNoStalePythonTreeReferencesInGoComments`** (tag test, not at HEAD), **BG-PY**: 14 lab
   comments match (`peewee`, `api/apps`, `api/db`, `rag/svr`): `engine/qdrant/docengine.go:24`;
   `entity/document.go:52`; `entity/file_commit.go:42,60`; `forkquery/route/{auth.go:22,auth_test.go:64,route.go:3,
   store.go:248,store_mysql_integration_test.go:87}`; `forksettings/forksettings.go:55`; `handler/error.go:65`;
   `ingestion/forkindex/enrichment.go:18`; `service/chat_duplicate_ids_test.go:128`; `service/citation_text.go:27`.
   Several cite `vision_sidecar/vendor/...`, which exists in the lab.

**Expected in round 2, not yet seen:** the D4/D8 identity/fixture failures layer 4 met. The packages that could show
them (`handler`, `admin`, `router`, `ingestion/service`) are compile-blocked.

## Work list
| ITEM | SOURCE | FILES | FIX (proposed) | PIN / MUTANT (proposed) | RULING |
|---|---|---|---|---|---|
| L-TIME | compile | `handler/dataset.go:19-38` | add `"time"` | compile | — |
| C16 | u2_done; 5b | `handler/dataset.go:369-391`, `:544` | 2-arg helper, drop `operationLog` lines; delete `:544` (`Start/FinishOperationLog` are CE no-ops, `common/stub.go:84-90`) | none (tag does the check inline; no behaviour change) | — |
| L-DIFY | compile | 4 handler test sites | `setupDifyTest(t, "user1")` | existing | — |
| L-CU | compile | `admin/bootstrap_test.go:1078` | `nickname` `""` | existing | — |
| C24-tail | C24 | `admin/forkmode_off_test.go` → `service/forkmode_off_test.go` | move `TestDeleteUserOffForkModeTouchesNoForkTable` to package `service` (`newUserDelete()`), `git rm` the admin file | mutant: a fork read off fork mode in the user-delete pre-stage | — |
| admin run | handover | `admin/user_delete_test.go` | first run in round 2 | — | — |
| L-EMB | compile | `agent/tool/retrieval_fork_served_test.go:56,86`, `retrieval_fork_test.go:59`, `agent/canvas/fork_refusal_test.go:127`, `agent/retrievalbridge/runtime_adapter_fork_test.go:50` | tag signatures | existing fork-served pins | — |
| C40 | C40 | `agentic_rag/deep_read_paging_test.go:59,106,130,140` | drop `TenantID`/`"t"`; `WithDatasetTenants(ctx, {"kb1":"t"})` | existing | — |
| C41 + L-ING-a/b/c | C41, compile | `ingestion/service` tests (~45 sites) | `newUnitIngestor(name, n)`; `handleAndExecute(nil, h)`; `_, err := completeTask(...)` | existing | — |
| C6 | C6 | `forkrun/vision_replay_manual_test.go:315` | `dao.InitDB()` | `manual` compile | — |
| C1 | P-M1 | `handler/dataset_artifact.go:796-826` | `h.datasetOwner(c, datasetID)` first (as HEAD `:503`), its tenant; then `checkDocumentGraphWrite`; drop duplicate `GetUser`/KB lookup | P-M1 `TestDeleteDocumentGraphRefusesACallerWithoutReadAccess` (`fork_graph_delete_permission_test.go:51`, 3 cells), expected red until C1; mutant: drop the `datasetOwner` call | — |
| C17 | C17 | `ingestion/service/fork_document.go:298` | handle `apply`'s error (unreachable in CE) | source-shape or a new seam | Q-C17 |
| DR | §1 DR, 5a | `doc_state.go:134-160` (code done) | none | run `TestRemoveDroppedChunksKeepsForkProfileRows`; new "profile unreadable" cell; mutants: drop `profile != nil`; profile-read error as nil | — |
| DZ (a)/(b), DL, C20 | 5a, §2 | `ingestion_service.go` (`finalizeStoppingTask :1788`, `recoverStoppingTasks :1764`), `fork_document.go` (`sweepForkStoppingTasks :393`, `leaseForkRun :330`) | code done | DZ-a start pass leaves a leased STOPPING fork task; DZ-b sweep finalises once the lease is free; DL lost lease cancels the attempt ctx, non-fork run keeps `taskRootCtx` values; C20 lost lease not marked STOPPED; one mutant each | — |
| E-e | 5a | `ingestion/service` | run after compile fixes | — | — |
| C23 | C23, G1-c | `handler/chat_session.go:300-308`, `:332-340` | `forkBody` nil when `req.ChannelContext != nil`, both calls; refusal mapping at `:250-255` present | no fake seam (concrete `*service.ChatSessionService`) | Q-C23 |
| RV-4 pin | §2 RV, §8 RV-4 | `handler/document.go:1812-1833` (code present) | none | (a) handler: fork PATCH `chunk_method:"general"` reaches `UpdateForkDocument` only (fake `documentService`); (b) real-validator refusal cell in `service/document/fork_document_update_integration_test.go` (needs the lab Python runtime; skips here); mutant (a): drop the `if fork` return | Q-RV4 |
| C46 router | 5b, u2_done | `router/router.go:487` + HEAD struct field/ctor param/assignment (`:55,109,145`) + `server/api/server.go:226` (layer 6) | lab function registering HEAD's 4 groups (HEAD `:477-520`): `/workspace-files`, `/folders`, `/workspaces`, `/datasets/:dataset_id` with `CommitFolderResolver`; stub untouched; wire `handler.NewFileCommitHandler(file.NewFileCommitService())` (HEAD `server/api/server.go:329,399`) | one route-table cell per group; mutant: drop one group | Q-C46 |
| D1-KC | finding, PLAN §1 D1 | `ingestion/knowledge_compile/writer.go` (HEAD `:130,216,308,398-430`), HEAD ctors `consumer.go:115`, `service.go:89`; tests `vectorless_store_test.go:84`, HEAD `writer_test.go:14-25` | restore `commitService pageCommitter`, `recordWikiPageCommits` + call, both ctor sites, beside the tag's `pageVersionRecorder` | HEAD's writer-test cells; mutant: skip `recordWikiPageCommits` | Q-D1KC |
| D3b-Go | finding; C46; layer-1 ruling | `parser/parser/{office_table_render.go,csv_parser.go,xls_parser.go,xlsx_parser.go}`, `csv_parser_test.go` | restore `deprecatedHTML4Excel` (HEAD `office_table_render.go:589-594`), 3 call sites, `TestCSVParserHTML4ExcelIsIgnored` (HEAD `csv_parser_test.go:83-102`) | restored test; mutant drop the warning (needs a log-capture cell to go red) | Q-D3b |
| wiki-vectorless | t1 FAIL | `ingestion/task/wiki_products_vectorless_test.go` | one valid active state | as above | — |
| BG-PY | t1 FAIL | 14 comments, layers 1-5 | reword or allowlist | — | Q-BG |
| §2 pins in blocked packages | §2, U0 | `handler` (P-M1); `admin` (L33 `TestBootstrapRefusesOn*`, `bootstrap_test.go:915,1035`); `ingestion/service` (L24 lease tests, DZ/DL/C20/DR); `router` (D1 routes) | first run in round 2 | — | — |

## Shape tables for the guard items (implementer)
**C17.** `apply` fails only through `recordParseVersion` (`doc_state.go:114-117`), whose calls are all CE stubs
returning nil/0 (`chunkversion.OpenChunkIDs` `stub.go:51`; `datasetversion.ReserveVersion` `:88`;
`RecordContentVersionChanges*OwnTx` `:69,75`; `FlushStates` `:44`). In CE the error is unreachable and `dropped` is
always empty. Rows: `db == nil` → early return nil; version write fails → unreachable in CE, discarded today in ee;
ok → nil. Returning the error skips `setPendingVisionStamp` (`:299`) and fails the task into redelivery after
`createEnrichmentRow`, `replayForkMetadata` and `stagePendingCompileEvent` ran; upstream returns it
(`ingestion_service.go:1607`).

**DR (`removeDroppedChunks`, `doc_state.go:134`).** Non-fork dataset → delete (existing pin); fork profile → no delete
(`TestRemoveDroppedChunksKeepsForkProfileRows`, not yet run); profile read fails → no delete, warning (**new cell**);
fork mode off → delete (startup check forbids fork profiles off fork mode); the fork run never reaches the check
(`forkPipelineResult`, `fork_document.go:307-318`, sets no `TenantID`/`WrittenChunkIDs`, so `:135` returns first);
the upstream no-result path (`ingestion_service.go:1624`) is reached only by non-fork datasets (fork returns at
`:1513-1516`). DR is defence in depth.

## Disposition (implementer; condensed to the open rows, full table in `l5/disposition_draft.md` and the reply)
- **Layer 5:** C1, C6, C16, C17, C19 pins (DZ, DL), C20 pin, C23 handler half, C24-tail, C40, C41, C46 router + D1-KC
  + D3b-Go, the 5a pins and E-e, `bootstrap_test.go` `Bootstrap(false)` case, the admin compile/run, the RV-4 pin,
  `chat_session.go:254` (present at `:250-255`, verify in the round-2 run).
- **Closed earlier in U3 (cited):** C9, C10 (lead log), C12 (L2, L4a, L4b r6), C13, C14, C15, C21 (L4b r6), C22 (L3),
  C24 except the tail (L3), C26 (L3 `feature_gate_test.go` → `datasetartifact` and the tag's `ChatCompletions` `nil`;
  L4a `chunk_image_restore_test.go`), C31 (L2), C32 (L2, `dao/migration.go:1483-1484`), C35 (L1 comment; L2 literals +
  D2 pin), C37 (L3 `TestChannelCompletionRefusesForkChatBeforeTheSession`), C38 (L4a), C39 (L4b r6), C45 (L4a; the
  C45-init pin carried to the rest of U3), the U1 `vlm` emitters (L3, no code change), the `infinity/metadata.go`
  comment (L2), the stale-search property (L4; RC-564).
- **C42:** production closed at compile (every layer-5 production user of `NewIngestor`, `BuildIngestLog`,
  `DeleteStale`, `modelcontext`, `GetOwnerFilterByQuery` compiles; `kvrocks.Client.DeleteMany` exists and
  `chunkcache.Client` returns it as a `Store`, `chunkcache.go:56-68`); test sites are L-ING-a.
- **Layer 6:** C2, C4, C5 pins (Q-C5), C8, P-M6c cmd half, `fork_mode_test.go:82`, `migrateEnrichmentVerdicts`,
  `fork_abstain_test.go`, `TestReportArgsError`, the `--migrate` lab-hook pin, the heartbeat starter.
- **Layer 7:** C28, C29, C43, C44, the web half of C46, the layer-7 U3 items.
- **Other units:** C47 (U13), C48 (U4), layer-5b D6 error texts (U10), pipeline preview (U9), DingTalk (U7), Feishu Wiki
  (dropped, D7), U14 records.
- **Deletion sweep:** 71 files deleted vs HEAD in layer-5 dirs (`deleted_vs_head.txt`, `deleted_classified.txt`): 60
  upstream deletions never modified by the lab; 11 lab-only `admin/user_delete_*_test.go` (all present in `service/`,
  C24); the only upstream-deleted file the lab had modified is `admin/user_delete.go` (C24).
- **D1 ee-seam sweep:** `registerWikiPageVersionRoutesEE` `router/router.go:487` (C46 router);
  `recordWikiPageEditVersionEE` `handler/dataset_artifact.go:294` (open in Q-D1KC); `newWikiPageVersionRecorder`
  `knowledge_compile/wiki_page_version.go:49`; `fileCommitDataModelsEE` (`dao/stub.go:109`, no caller, L2 done);
  `deleteFileCommitsEE` (`service/stub.go:463`, no caller, L3 done).

## Questions (as asked)
- **Q-C17** return `apply`'s error at `fork_document.go:298` (upstream `:1607`) or warn? Pin source-shape or none?
- **Q-C23** source-shape pin for `forkBody = nil` on `channel_context`, or no pin (C37's service pin)?
- **Q-RV4** handler dispatch half only, or plus a real-validator integration cell (skips on this tier)?
- **Q-C46** edit `server/api/server.go` in the C46 round (with `./internal/server/...` in the gate), or leave
  `server/api` red until layer 6? All four of HEAD's groups, including `/datasets/:dataset_id` with
  `CommitFolderResolver` (not listed by `u2/report_layer5b.md`)?
- **Q-D1KC** restore all of `recordWikiPageCommits` as lab code in layer 5? Is `recordWikiPageEditVersionEE` at
  `dataset_artifact.go:294` the only page-edit recorder, and did HEAD have a lab call there?
- **Q-D3b** restore the warning and its pin in `parser/parser`? Keep HEAD's `html4excel: false` in
  `ingestion/component/parser.go:313` and `test/api/config.go:108` dropped (it conflicts with the tag's
  `TestSpreadsheetDefaultsDoNotExposeRetiredOption`)?
- **Q-BG** (a) reword all 14; (b) lab exclusion for vendored paths in the upstream guard; (c) both?
- **Q-C5** the `NeedsMigration` readiness pins (`report_layer2.md:70-71`): layer 6 or a layer-2 follow-up?

## Proposed split (implementer)
- **Round 2: compile-only fixes, then a second enumeration pass.** L-TIME + C16; L-DIFY; L-CU; C24-tail (move); L-EMB;
  C40; C41 + L-ING-a/b/c; C6. `vectorless_store_test.go` stays red until Q-D1KC (placeholder overlay). Gate: every
  layer-5 package compiles without the overlay under the four tag sets (`knowledge_compile` excepted), plus
  `./internal/server/...`; the 127 green stay green. Then `-v` runs of `handler`, `router`, `components_testpkg`,
  `admin`, `agent/{canvas,retrievalbridge,tool}`, `agentic_rag`, `ingestion/service` (E-e),
  `ingestion/knowledge_compile`, each FAIL with its root cause.
- **Round 3: behaviour items and pins after the rulings.** handler (C1/P-M1, C23, RV-4); router (+`server/api`) C46;
  ingestion/service (C17, DR, DZ-a/b, DL ×2, C20); knowledge_compile D1-KC; parser D3b-Go; ingestion/task fixture;
  BG-PY; the round-2 FAIL fixes. Gate: package-scoped `-v` all `ok` with pins quoted, every mutant red, the 4 tagged
  compiles, `./internal/server/...` if Q-C46 says so; MySQL only if a ruling adds an integration pin.

## Impact checked (implementer: CodeGraph in the worktree + `git grep`; Serena was not in its toolset)
- C1: `checkDocumentGraphWrite` ← `DeleteDocumentGraph` only (`dataset_artifact.go:816`); route `router.go:458`; test
  `fork_graph_delete_permission_test.go:35`; writer reached: `DatasetArtifactService.DeleteDocumentGraph`
  (`service/datasetartifact/service.go:1675`) → `engine.DeleteChunks`. `datasetOwner`: 17 callers, unchanged.
- C17: `docStateUpdater.apply` ← `runForkDocument` (`:298`, discarded), `defaultRunDocumentTask` (`:1607`, returned),
  `doc_state_test.go`; `runForkDocument` ← `defaultRunDocumentTask:1516`.
- DR: `removeDroppedChunks` ← `apply` (`doc_state.go:118`), `defaultRunDocumentTask` (`:1624`), 2 tests; writer
  `chunkRowDeleter.DeleteChunks`.
- RV-4: `DocumentHandler.UpdateDatasetDocument` ← route; tests `fork_settings_test.go:183,202,215`,
  `dataset_kind_dispatch_test.go:149,170`, `document_test.go:2685,2720`; fork branch → `UpdateForkDocument`
  (`document.go:94` → `fork_document_update.go:83`) → `validate.Validators()`.
- C16: `datasetAppQuotaRefused` ← `CreateDataset` (`dataset.go:298,349`).
- C23: `ChatSessionService.ChatCompletions` ← handler (`chat_session.go:300,332`) + service tests; `forkBody` read only
  in `forkRoute(…, forkBody != nil)` (`:1288`) and `forkTurnInput.body`.
- DZ/DL: `finalizeStoppingTask` ← `recoverStoppingTasks` (`:1774`), `sweepForkStoppingTasks` (`fork_document.go:411`);
  `sweepForkStoppingTasks` ← `startForkPurgeSweep` (`:372,382`); `leaseForkRun` ← `handleAndExecute` (`:666`),
  `finalizeStoppingTask` (`:1789`), 2 tests; `completeOrSettle` ← `completeTask`.
- C40: `structureNodeLoader` ← `readStructureDocCore` (`tool_navigate_structure.go:751`), the C40 test.

## Open risks (implementer)
Vet on the 10 blocked packages; the D4/D8 failures not yet seen; the D1/D3b deletion sweep covered only ee seams (no
`git log -S` sweep of HEAD's D1/D3b symbols deleted outside the seams); tags `s3b`, `cgo_thincner`,
`migration_examples` never compiled.

## Lead check (2026-12-08)
- `git write-tree` = `d31e6c512`, `git diff --quiet` rc 0, only `?? .codegraph/` unstaged.
- **Method-value sweep (the Serena substitute), re-run by the lead:** `git grep -E '\b<sym>\b[^(]'` minus declarations
  and comments for `checkDocumentGraphWrite`, `removeDroppedChunks`, `UpdateForkDocument`, `datasetOwner`,
  `datasetAppQuotaRefused`, `runForkDocument`: 0 each. `.apply` as a value: only `forkindex/visualgraph_test.go:782`
  (`c.apply`, another type).
- **Closed-row citations read by the lead:** `report_layer2.md:13` (C31 done, `common.VectorColumnName` at the Qdrant
  sites), `:18` (C35 done, D2 pin), `:22` (`kvrocks.Client.DeleteMany` exists), `:23` (C32 done: the text names
  `ragflow_server --migrate`; the handover's "C32 open" is stale), `:24` (U1 `infinity/metadata.go` comment);
  `report_layer3.md:19-22` (C26: `feature_gate_test.go` → `datasetartifact`, the tag's `ChatCompletions` `nil`;
  `chunk_image_restore_test.go` → layer 4, closed in `report_layer4a.md`), `:23` (C37 done), `:33-36` (`vlm` emitters
  closed, no code change). All hold.

## Lead rulings (2026-12-08)
**Superseded in part by `report_layer5_r2.md` "Lead rulings":** Q-D1KC's second sub-answer (the lead's "no HEAD call
in `dataset_artifact.go`" came from a truncated grep and is withdrawn: HEAD called `RecordPageEdit` there, now Q-D1H);
Q-D3b's premise (the migration comment is gone in this tree; Q-D3b-2 restores it); the "Dropped-line sweep" item
(the sweep is blind to base lines the tag deleted; R3-7 is keyed on callers). Also: the main checkout is **not** the
merge HEAD; read HEAD as `git -C /home/jo/rf/ragflow_go-wp17 show 72032afa8:<path>`.

- **Split: accepted.** Round 2 = compile-only fixes + the second enumeration pass; round 3 = behaviour items and pins.
  Additions to round 2:
  - **Dropped-line sweep pulled forward from the rest of U3** (the implementer's open risk, widened after the advisor
    pass). A sweep keyed on the D1/D3b file list would have missed D1-KC (`knowledge_compile/writer.go` is not on
    the C46 list): both finds are hunks that clean-merged away inside surviving files. So: apply the known `splitlines`
    fix to `inputs/dropped_lines.py` (a copy in `u3-work/l5/`, the record copy changes with the rest-of-U3 item), run
    it HEAD vs the worktree over **all** files (layers 1-7), and classify every Go row: explained (cite the ruling or
    upstream change) or unexplained. Explicit items: HEAD's wiki page-edit commit path (`knowledge_compile`,
    `service/datasetartifact`, `handler/dataset_artifact.go`), and `task_page_size` beside `html4excel` (D3b keeps
    both). Output: a list for the lead, no fixes.
  - **Compile** the `migration_examples` (dao) and `cgo_thincner` (`ingestion/compilation/extractor`) tags if the
    builder supports them; otherwise say why. `s3b` stays recorded as unreachable (not a `build.sh` tier; a docs-only
    spike file).
- **Q-C17: return the error**, as upstream does at `ingestion_service.go:1607`. PLAN §4 C17 says "handle the error";
  converge on upstream's handling. The error is unreachable in CE; in ee the fork run is built for redelivery (lease,
  `fork_redelivery` tests), and a discarded version write is a silent history gap. Pin: source-shape (`go/ast`, the
  layer-4 r6 C21 precedent): the `apply` call's error is checked and returned. Mutant: discard it again.
- **Q-C23: source-shape pin.** PLAN §1 G1-c requires `forkBody = nil` for a body with `channel_context`; C37's service
  pin covers only the refusal before the session, not the handler body.
  - Q-C17 is **conditional** (advisor pass): "the fork run is built for redelivery" is not yet read. Round 3 first
    shows, citing `fork_redelivery` cells, that a redelivery after `createEnrichmentRow`, `replayForkMetadata` and
    `stagePendingCompileEvent` is covered. If it is not, the item stops and comes back to the lead.
    `fork_document.go:298` joins the astra pass's named questions (handover "Next" 5). Pin: both `ChatCompletions` calls in
  `chat_session.go` pass the variable that is nil when `ChannelContext != nil`. Mutant: pass the raw body at one call.
- **Q-RV4: both halves.** PLAN §8 RV-4 asks for "a lab pin on the fork PATCH route [that] still rejects a value
  outside the fork set; that rejection is its worker's". (a) The handler dispatch cell with its mutant runs on this
  tier. (b) The real-validator cell goes into `fork_document_update_integration_test.go`. It skips here like layer 4's
  two fork-validator tests; it is carried into the rest-of-U3 run of those tests on the lab Python runtime
  (`reference_go_lab_test_from_worktree`: a sidecar-backed integration test runs as a `-c` binary in the app image).
  That run is **added to the handover's rest-of-U3 list** with layer 4's two skipped fork-validator tests. Until it
  runs, cell (b) has no mutant and has never been green or red; it is recorded that way.
- **Q-C46: wire `server/api/server.go` in the same round**, with `./internal/server/...` in that round's compile gate.
  A layer boundary orders the work; it does not justify leaving a package red. Restore **all four** of HEAD's groups
  (HEAD `router.go:477-520`), including `/datasets/:dataset_id` with `CommitFolderResolver`: PLAN §1 D1 brings back the
  routes, and HEAD served that group. `registerWikiPageVersionRoutesEE` stays called and the stub is untouched
  (capability rule). The heartbeat starter stays in layer 6.
  - First grep the merged `router.go` for the four paths, in case the tag registers one itself; list every
    `NewRouter` caller, tests included (the signature changes).
  - The pin builds the **real** router (gin panics on a duplicate registration, so a collision fails the test) and
    checks one route per group; mutant: drop one group.
  - Recorded limit: in ee the kept `registerWikiPageVersionRoutesEE` call could collide with the restored dataset
    group; CE cannot show it.
- **Q-D1KC: restore it as lab code in layer 5.** PLAN §1 D1 is explicit: "HEAD's `recordWikiPageCommits` keeps its own
  call site; it is not mapped onto `pageVersionRecorder`". The field, the function and its call, both constructor sites
  and HEAD's writer-test cells (`recordingPageCommitter`) come back beside the tag's recorder. On the second part: at
  HEAD the handler's commit use is `handler/file_commit.go` (the D1 routes); the lead found no HEAD
  `recordWikiPageCommits`-style call in `handler/dataset_artifact.go`. The implementer confirms at HEAD's page-edit
  site before round 3. If HEAD had a lab recording call there, it comes back beside `recordWikiPageEditVersionEE`;
  otherwise the seam call stays as the only one.
- **Q-D3b: restore the warning and its pin; keep the defaults dropped.** PLAN §1 D3b keeps "the csv/xls/xlsx parsers,
  `office_table_render.go`", and the staged `dao/ingestion_parser_config_migration.go:214` comment still points at
  `deprecatedHTML4Excel`. Restore the function, its 3 call sites and `TestCSVParserHTML4ExcelIsIgnored`. Add a
  log-capture cell so the "drop the warning" mutant goes red. HEAD's `html4excel: false` defaults
  (`ingestion/component/parser.go:313`, `test/api/config.go:108`) stay dropped: the layer-1 ruling (an option with no
  effect is a purposeless divergence), and the tag's `TestSpreadsheetDefaultsDoNotExposeRetiredOption` stays green.
- **Q-BG: (a) reword all 14 comments** to state the behaviour or contract. The guard is an upstream test and stays
  byte-identical. Its purpose ("state the behaviour contract instead") holds for the lab too: the sidecar's contract
  lives in `vision_sidecar/CANONICAL.md`, and a comment may name that document or a sidecar module in words the guard
  does not match. Comment-only edits in layers 1-4 files are allowed (gofmt; no other change in those files).
  `tools/buildguard` joins every later gate: code restored from HEAD (D1-KC, D3b, C46 routes) can bring matching
  comments back.
- **Q-C5: layer 6**, together with the `checkEnrichmentVerdicts` retarget. Layer 2 is closed, and the readiness pins
  read through the same `NeedsMigration` path the retarget touches.
- **wiki-vectorless fixture: accepted** (a merge-caused precondition; the pin's subject, the store refusal, is
  unchanged), with its mutant.
- **C16: accepted with no pin** (the CE `OperationLog` calls are no-ops; the quota check's behaviour is unchanged).
- **C24-tail: accepted** (move + `git rm`, with its mutant).
