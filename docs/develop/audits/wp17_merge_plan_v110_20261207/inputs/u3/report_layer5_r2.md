# U3 layer 5, round 2: compile-only fixes + second enumeration (fresh implementer, saved by the lead)

Brief: `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/brief_l5_r2.md`. Logs, overlays, sweep TSVs:
`/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l5/r2/`. The implementer's reply is saved here condensed (facts and
citations kept).

**Outcome.** Part A is staged: 26 paths (25 edited, `admin/forkmode_off_test.go` removed), +139/−135, tree
`fdab4acb0`. Every listed item compiles. Gate A fails in one cell, `./internal/server/api` (F-1, a layer-6 merge
break outside the Part A list). Part B: 6 packages FAIL with 14 failing tests plus 1 panic, each with a root cause.
The dropped-line sweep ran; it is blind to the D1/D3b class (base lines the tag deleted).

## Part A (files and intent)
- `handler/dataset.go`: L-TIME (`"time"`); C16 (`datasetAppQuotaRefused(c, tenantID)`, no `operationLog` lines; the
  stray `operationLog.Code` in `UpdateDataset` deleted). Byte-identical to round 1's probe.
- `handler/dify_retrieval_feature_gate_test.go`, `dify_retrieval_fork_test.go`: L-DIFY `setupDifyTest(t, "user1")`.
- `handler/forkmode_off_test.go`: L-DIFY with the helper call **hoisted** above the test's own `gorm.Open`: the tag's
  helper replaces `dao.DB` (`dify_retrieval_handler_test.go:163-177`), so the plain fix would void
  `ForbidForkTables`. Both use the same `t.Name()` shared-cache DSN. PASS; guard reach unproven until its mutant (R3-6).
- `admin/bootstrap_test.go:1078`: L-CU `nickname ""` (HEAD wrote `Nickname: ""` too).
- C24-tail: `TestDeleteUserOffForkModeTouchesNoForkTable` appended to the existing `service/forkmode_off_test.go`
  (`newUserDelete()`; imports `net/http`, `httptest`, `engine/qdrant`); `git rm admin/forkmode_off_test.go`. PASS.
- L-EMB: `agent/tool/retrieval_fork_served_test.go` (signature; `spyEnhancer.FilterDocuments` + `tenantID`),
  `agent/tool/retrieval_fork_test.go`, `agent/canvas/fork_refusal_test.go`,
  `agent/retrievalbridge/runtime_adapter_fork_test.go`.
- `agentic_rag/deep_read_paging_test.go`: C40; local helper `kb1InTenantT(t)` = `WithDatasetTenants(t.Context(),
  {"kb1":"t"})` keeps HEAD's tenant scope.
- `ingestion/service` tests (14 files): C41 + L-ING-a/b/c by `sed` (`newUnitIngestor(n, 1, []string{"pdf"})` →
  `(n, 1)`, HEAD's `supportedDocTypes` was write-only; `handleAndExecute(x)` → `(nil, x)`, tag guards `w != nil`
  `ingestion_service.go:744,777`; `_, err := completeTask(...)` ×2).
- `ingestion/forkrun/vision_replay_manual_test.go:315`: C6 `dao.InitDB()` (no migrate, as HEAD's `false`).
- `knowledge_compile/vectorless_store_test.go` unchanged; read-only placeholder overlay
  `r2/probe/internal__ingestion__knowledge_compile__vectorless_store_test.go` (mount in `r2/probe_mounts.txt`).
- Impact: `datasetAppQuotaRefused` ← `CreateDataset:298,349` (6 handler tests PASS); `UpdateDataset` ← route
  `router.go:376`, tests `fork_settings_test:134`, `dataset_error_response_test:122`, `dataset_kind_dispatch_test:90`,
  `fork_embedding_check_test:111` (PASS). gofmt clean.

## Gate A (`-run '^$' -gcflags=-e`)
| Run | Log | rc | Result |
|---|---|---|---|
| no tag, `pkgs.txt` + `service/...` + `server/...` | `a1_notag.log` | 1 | 159 ok; FAIL `knowledge_compile` (D1-KC, expected); FAIL `server/api` (F-1) |
| no tag, KC overlay | `a1b_notag_kc_overlay.log` | 0 | ok |
| `integration` + KC overlay | `a2_integration_kcoverlay.log` | 1 | 159 ok; FAIL `server/api`; `test/api` environment (no server on :9380) |
| `manual` + KC overlay | `a2_manual_kcoverlay.log` | 1 | 163 ok; FAIL `server/api` only (C6 compiles) |
| `e2e` + KC overlay | `a2_e2e_kcoverlay.log` | 1 | 161 ok; FAIL `server/api` only |
| `migration_examples` (`migration/...`, `dao/...`) | `a4_migration_examples.log` | 0 | ok |
| `cgo_thincner` (`ingestion/compilation/...`) | `a4_cgo_thincner.log` | 0 | ok |
| unit `test_pkgs.txt` (129) | `a3_unit_129.log` | 1 | 127 ok; same 2 FAILs as round 1; per-package verdicts identical to `t1_unit.log` |
| `./internal/service -v` | `a5_service_unit.log` | 0 | ok; `TestDeleteUserOffForkModeTouchesNoForkTable` PASS |

**F-1** (UNIT Gate A `server/...`; VERDICT FAIL, not fixed; REASON layer-6 merge break): `server.go:217`
`wireForkRetrieval(forkGateway, retrievalAdapter, …)`, but the tag moved the adapter into
`server/bootstrap/retrieval.go:46` (`agenttool.SetRetrievalService`); `fork_retrieval_kind_test.go:395`
`server.InitLocalVariables()` used as a value; `:401` `router.NewRouter` arity. SCOPE `server/api/server.go` + that
test.

## Part B.1: `-v` of the newly compiling packages (`b1_unit.log`; `b2_ingsvc_skip1.log`)
ok: `router`, `handler/components_testpkg`, `agent/canvas`, `agentic_rag`, `ingestion/knowledge_compile` (overlay).

| Test (package) | Root cause | Class / proposal |
|---|---|---|
| `TestDeleteDocumentGraphRefusesACallerWithoutReadAccess` (handler; intruder, member cells; owner PASS) | `fork_graph_delete_permission_test.go:71` gets `102 "document engine is not initialized"`, not 403 | P-M1, red until C1 |
| `TestDifyRetrievalForkRequestMapping`, `TestDifyRetrievalForkErrors` (handler) | several `forkDifyHandler` calls under one `t` (`dify_retrieval_fork_test.go:179,193,202,220,239`); the tag helper seeds `kb1` into a `t.Name()` shared-cache DB, 2nd seed `UNIQUE constraint failed: knowledgebase.id` (`dify_retrieval_handler_test.go:184`) | L-DIFY consequence; R3-2 |
| `TestCreateUserNickname` (admin; tag test, byte-identical; 5 cells) | wants `"'s Kingdom"`; the lab writes U+2018 (`admin/service.go:1268`; fork `admin/server/auth.py:312`) | Q-TN |
| `TestRuntimeAdapterCarriesTheForkRefusal` (agent/retrievalbridge) | `retrieval: tenant context is required`: tag `retrieval_nlp.go:219-221` needs `canvasTenantID`; test sets only `Sys["user_id"]` (`runtime_adapter_fork_test.go:58`) | D4/D8 identity; R3-3 |
| `TestNLPRetrievalAdapterBatchesDatasetAuthorization` (agent/tool; tag test) | `no such table: fork_dataset_profile`: mode unset → `forkmode.Enabled()` true (`forkmode.go:43`, fails closed) → `forkprofile.Scope` | Q-TT |
| `TestRemoveDroppedChunksDeletesTheRowsAReparseLeftOut` (ingestion/service; tag test) | **panic**: DR profile read `forkProfileOf` → `forkprofile.Of(ctx, dao.DB=nil)` → `ForkProfileDAO.Get` (`dao/fork_profile.go:27`), mode unset (`b1_unit.log:9063-9086`) | Q-TT; DR |
| `TestForkBatchReparseKeepsAQueuedDeliveryWaiting` (ingestion/service) | `Parse = 500`; raw `permission: invalid permission request: incomplete resource authorization facts` (`permission/policy.go:520-521`, `b3_diag_batch.log`); `SeedTestData`'s kb (`ingestion/testutil/helpers.go:194-200`) lacks `UserID`/`CreatedBy` | D4/D8 fixture; R3-4 |
| `TestUnstampedTaskCompletesWithoutTheGate`, `TestMismatchFailsTheTaskOnce`, `TestMismatchOnTheLastTryFailsTheTask` (ingestion/service) | one more `FOR UPDATE` on `ingestion_task` than allowed (1/0, 2/1, 4/3), deterministic ×5 (`b4_donegate_x5.log`); the pins count every locking read on `ingestion_task` (`fork_done_gate_test.go:189-222`); tag `insertEventOnDB` adds one (`ingestion_task_service.go:1678-1679`). **Inferred**, no SQL trace | R3-5 |

Named: P-M1 red as expected; L33 `TestBootstrapRefusesOnATenantLookupError`, `…OnAMembershipLookupError` PASS; L24
lease tests PASS (`TestForkRunLeaseGuardsOnlyForkDocuments`, `…Dispositions`, `TestLostForkLeaseLeavesTheTaskForRedelivery`,
`TestForkRunLeaseHeldForTheRunAndReleased`, `TestForkRunLeaseOffForkModeReadsNoProfile`,
`TestForkDeliveryLeasesBeforeTheTaskRuns` 8 cells); DR `TestRemoveDroppedChunksKeepsForkProfileRows` PASS;
`chat_session.go:250-255` byte-identical to the tag's `:238-243`, `TestChatChannelCompletionPreservesErrorEnvelope`
PASS (no handler pin for the fork-refusal mapping; C37 covers the service side).

## Part B.2: dropped-line sweep
- Script copy `r2/dropped_lines.py`: all sides split on `"\n"` with universal newlines; full list in
  `<out>.full.tsv`. No row is byte-identical to HEAD (no `splitlines` artifacts left).
- **Correction to the brief:** the main checkout is at a docs commit, not the merge HEAD `72032afa8` (which carries 7
  U0 pin test files). Authoritative run on the worktree's HEAD: `lab files 1432; with drops 155; clean-merged with
  drops 134; gone 21; clean dropped lines 1136` (`r2/sweep_mergehead.tsv`, `.full.tsv`), measured on `fdab4acb0`.
  Helper `r2/tools/similar.py` (`similar.tsv`): modified-in-place vs removed (a pattern signal only).
- **Blind spot:** the script counts only lab-added lines (`db1cd5929..HEAD`). The D1/D3b drops are base lines the
  tag deleted in files the lab never changed (`knowledge_compile/writer.go`, `parser/parser/office_table_render.go`,
  `handler/dataset_artifact.go` are unchanged in `db1cd5929..72032afa8`). A clean sweep does not close that class.
- **Unexplained / needs a ruling:**
  1. **D1 handler page-edit commit.** HEAD `handler/dataset_artifact.go` `UpdateArtifact` (`:144-190`) read the page
     before the edit and called `h.fileCommitSvc.RecordPageEdit(...)` best-effort when `content_md` changed (field
     `:40`, `NewDatasetArtifactHandler(svc, datasetSvc, fileCommitSvc)` `:44`, wired HEAD `server/api/server.go:349`).
     Base code the tag deleted. Merged: only `recordWikiPageEditVersionEE` (`:294`, CE no-op `handler/stub.go:146`).
     `FileCommitService.RecordPageEdit` (`file_commit.go:867`) has no production caller. **This contradicts the lead's
     round-1 premise** (the lead's HEAD grep was cut by `head`). Q-D1H.
  2. D1-KC: already ruled; sweep-blind.
  3. **D3b: the Q-D3b premise is false in this tree.** The `deprecatedHTML4Excel` comment is gone from
     `dao/ingestion_parser_config_migration.go` (HEAD `:213-214`; tag dropped it, with `analyze_hyperlink` and
     `hyperlink_urls`); the keys stay at `:215,218`. Also missing vs HEAD: `common/parser_config.go:69`
     `"html4excel": false` in `ExtractPipelineDefaults` naive; `office_table_render_test.go`
     `TestXLSXParserHTML4ExcelIsIgnored` (HEAD `:60-88`); `TestCSVParserHTML4ExcelIsIgnored`; the
     `component/parser_test.go` nested-setups cell (the tag rewrote it to `parse_method`). Q-D3b-2.
  4. `task_page_size`: Go complete vs HEAD (`r2/d3b_counts.txt`: migration `:218`, `entity/fork_profile.go:9`, fork
     golden `fork_document_patch_golden_test.go:144` + 2 testdata JSONs, fork-settings JSONs). Web missing vs HEAD
     (layer 7): `hooks/parser-config-utils.ts:76`, `interfaces/database/dataset.ts:216`,
     `interfaces/database/document.ts:67`, `interfaces/request/document.ts:5`. Locales 18 = 18.
- **140 Go rows classified** (implementer; "explained" = citation read, "pattern-only" = ruling-covered, not
  line-read): 21 rows exactly Part A (`git diff -U0 d31e6c512 fdab4acb0`) + the C24-tail FILE-GONE; mixed
  `handler/dataset.go` (C16), `fork_document_test.go` / `ingestion/service/forkmode_off_test.go` (U2 5a
  `leaseForkRun(ctx, task)`); explained by G1-a/G1-b (dao migrate lock and lab hook; 3 FILE-GONE lock tests; P17),
  C24, layer 6 (`cmd/ragflow_server.go` kingpin, help text, enrichment verdicts; `cmd/fork_mode.go`; FILE-GONE
  `server/admin/server.go`, `server/syncer/server.go`; `server/api/server.go`), u2 layer 1/2 files, C11/C12, U1 gap 1,
  C31, C7, C25/C40, layer 3 (C23/C37/C36, `SetForkGuard`), DC/C26, L34/RV-4, QD, C39, U1 sweep rows, u2 5b, u2 5a
  h6-h9. Pattern-only: `service/document/*` (D8/C12/C14 signatures), `service/dataset/{list_test,
  fork_vision_converge_test,crud_delete_lockorder_test}`, `dao/{connector_lockorder_test,connector_rebuild_files_test,
  forkmode_off_test}`, `engine/serenedb/metadata.go`, `utility/metadata.go`, `huggingface_runtime_test.go`,
  `service/{model_service_test,bot_completion_history_test,connector_syncer_test,chat_fork}.go`,
  `agent/tool/retrieval_nlp_test.go`, `handler/document_apply_parser_config_test.go`, `chunk/chunk_test.go`.
- **Non-Go rows (15):** `AGENTS.md`, `build.sh`, `docker/entrypoint.sh`, FILE-GONE `docker/launch_backend_service.sh`
  → layer 6. Web → layer 7: `package-lock.json`, `use-llm-request.tsx`, `markdown-remark-plugins.ts`,
  `interfaces/database/dataset.ts` (`fork_parser_config`), `use-manage-values-modal.test.ts`, FILE-GONE
  `agent/version-dialog/index.test.tsx`, `parsing-status-cell.test.tsx`, `apply-parser-config-dialog.tsx`,
  `setting/index.tsx` (the `fork-profile` page route), `document-viewer/index.tsx`, `dataset-action-cell.tsx` (the
  fork-profile action button). **The last three look like lost fork UI.**

## Proposed round-3 additions (implementer)
R3-1 F-1 with C46; R3-2 Dify per-case `t.Run`; R3-3 `Sys["tenant_id"]`; R3-4 owner on the batch-reparse kb; R3-5
narrow the done-gate counter to the gate's lock; R3-6 mutant for the hoisted Dify off-mode test; R3-7 HEAD-vs-tree
check of the kept capabilities (base lines). Questions Q-TN, Q-TT, Q-D1H, Q-D3b-2 (below, with rulings).

## Open risks (implementer)
`server/api` red until the C46 round; the done-gate cause inferred; pattern-only rows not line-read; the base-line
drop class unswept beyond D1/D3b; `test/api` needs a live server; full `go vet` not run.

## Lead check (2026-12-08)
- `git write-tree` = `fdab4acb0`; `git diff --quiet` rc 0; only `?? .codegraph/` unstaged; `git diff --cached --stat
  d31e6c512`: 26 files, +139/−135.
- Re-run, no tag, `-run '^$' -gcflags=-e` over `pkgs.txt` + `service/...` + `server/...`
  (`r2/lead_gateA_notag.log`): 159 `ok`; FAIL only `knowledge_compile` (`vectorless_store_test.go:84`, D1-KC) and
  `server/api` (`server.go:217`, `fork_retrieval_kind_test.go:395,401`, F-1). Matches the report.
- **Snapshot:** `refs/wp17/u3-l5r2` = `96aef0d42` (tree `fdab4acb0`, parents `72032afa8`, `v1.1.0`).
- Q-TT precedent found by the lead: tag-origin test files already carrying the lab's `forkmodetest.Off`:
  `handler/dataset_list_test.go`, `service/dataset/create_test.go`, `service/dataset/list_test.go`,
  `service/document/document_applykb_chain_test.go`.

## Lead rulings (2026-12-08)
- **F-1 → R3-1: a behaviour item, not a compile fix** (advisor pass), in the C46 round (Q-C46 already puts
  `./internal/server/...` in its gate). `wireForkRetrieval` puts fork retrieval in front of agents, and the tag now
  registers its own adapter (`server/bootstrap/retrieval.go:46`, `agenttool.SetRetrievalService`). Reading the
  adapter back compiles whether or not the lab's wrapper is the one agent tools get. First read HEAD's
  `wireForkRetrieval` and the tag's bootstrap and settle: (1) after wiring, agent tools get the lab's wrapped adapter,
  not the tag's plain one; (2) which server modes run the tag's registration vs the modes HEAD wired. Pin: a mutant
  that leaves the tag's registration in place (skips the lab wrap) goes red in `fork_retrieval_kind_test.go`. Impact
  first on `wireForkRetrieval` and `InitLocalVariables`.
- **Q-TN: edit the tag test's expectation to U+2018.** `res_G1.md:177` (U2 hunk 3) kept the lab's
  `createOwnerTenant` with the U+2018 name on purpose ("admin user-create pins (U+2018 tenant name)"), matching
  production (`admin/server/auth.py:312`). Q-BG kept its guard byte-identical because the comments could change
  instead; here the behaviour is a ruled keep-lab, so the test follows the behaviour. Record for U14: the tag's
  `TestCreateUserNickname` carries the lab suffix.
- **Q-TT: (a) `forkmodetest.Off(t)` in the two tag tests** (`TestNLPRetrievalAdapterBatchesDatasetAuthorization`,
  `TestRemoveDroppedChunksDeletesTheRowsAReparseLeftOut`). They test the upstream profile, and an unset mode is
  designed to fail closed (`forkmode.go:40-45`); the four tag-origin files above set the precedent.
  - **Consequence for DR (advisor pass):** with `Off`, the tag test becomes the mode-off row. Round 1's DR table
    counted it as the "fork mode on, dataset without a profile → delete" pin, which has never run. Add a lab cell for
    that row on a real DB, with a mutant that skips the delete whenever fork mode is on.
  - **Nil-DB panic: read before recording.** `apply` has a `db == nil` return and the package has
    `nil_database_guard_test.go` (C41). Read what that guard pins. If it pins "no DB → no panic" for this path, the
    profile read on a nil DB is a defect of the merged DR code and is fixed in round 3, with a cell. Otherwise it is
    a finding only. DR's "profile unreadable" cell uses a real read error (a profile table missing on a real DB
    handle).
- **Q-D1H: restore HEAD's handler page-edit commit** beside `recordWikiPageEditVersionEE`, in the C46 round (it
  needs the `fileCommitSvc` field, the `NewDatasetArtifactHandler` signature and the `server.go` wiring). PLAN §1 D1:
  "the 2026-12-07 deletions come back: service, DAO, entity, handler, routes". The lead's round-1 Q-D1KC sub-answer
  ("no HEAD call in `dataset_artifact.go`") was wrong (a truncated grep) and is withdrawn. Pin: changed content
  records one commit; unchanged content records none; a recorder error does not fail the edit (HEAD's best-effort).
  Mutant: skip the call. Impact first on `NewDatasetArtifactHandler` (every caller, tests included).
- **Q-D3b-2:** restore the migration comment together with `deprecatedHTML4Excel` (the function it names comes
  back), and restore **both** `TestCSVParserHTML4ExcelIsIgnored` and `TestXLSXParserHTML4ExcelIsIgnored` plus the
  log-capture cell. `common/parser_config.go:69` `"html4excel": false` **stays dropped**: the lead checked HEAD and
  `:69` is inside `GetParserConfig` (`:56-83`), not `ExtractPipelineDefaults` (`:84`), so it is exactly the default
  the layer-1 ruling dropped (no caller). The other two defaults stay dropped on the same ground: HEAD had retired
  the option (the parser only warns), and the migration deletes the key from stored configs, so a default that
  re-emits it reintroduces the key the migration removes. The
  `component/parser_test.go` cell keeps the tag's `parse_method` form.
- **R3-2, R3-3, R3-4: accepted** as proposed, each with its mutant. R3-4 sets the owner on the test's own kb, not in
  the shared `SeedTestData`.
- **R3-5: trace first.** Record the statements (a statement-recording callback, as `recordTxStatements` in layer 4)
  for the three done-gate tests and confirm the extra `FOR UPDATE` is `insertEventOnDB`. Then narrow the counter to
  the gate's own lock, and check the last-try `n<=2` injection still hits the gate. If the extra lock is something
  else, stop the item and report.
- **R3-6: accepted.**
- **R3-7: its own read-only unit before round 3's restores** (audit and implement are not one brief). Keyed on
  **callers, not file lists** (advisor pass: PLAN names neither `writer.go` nor `dataset_artifact.go`, and D1-H
  surfaced as a kept symbol with no production caller, `RecordPageEdit`):
  - sync the worktree CodeGraph index first;
  - for every exported and package-level symbol of every PLAN-kept capability (§1 D1, D3b, the kept parts of D7, and
    any other "Keep as lab code" row), compare its production callers at `72032afa8` (HEAD tree:
    `git -C /home/jo/rf/ragflow_go-wp17 show 72032afa8:<path>`, or a scratch index of a HEAD export) with its callers
    in the tree; each lost caller is a row (HEAD file:line, PLAN row);
  - **the same unit line-reads the pattern-only sweep rows** (PLAN §7 U3 needs every `dropped_lines.py` row
    explained), production files first: `service/document/*`, `service/chat_fork.go`, `utility/metadata.go`,
    `engine/serenedb/metadata.go`, then the test files.
  Output: a list for the lead, no fixes. Its result feeds round 3.
- **Round 3 runs as sequential sub-rounds, with a lead snapshot between each:** 3a the wiring cluster (F-1, C46,
  D1-H, D1-KC: they all change constructor signatures into `server/api`); 3b `ingestion/service` (C17 conditional,
  DR cells, DZ-a/b, DL ×2, C20, R3-4, R3-5, Q-TT); 3c handler/agent/admin (C1/P-M1, C23, RV-4 (a), R3-2, R3-3, R3-6,
  Q-TN); 3d parser D3b and the `ingestion/task` fixture; 3e BG-PY last (restored code can bring comments back).
  `tools/buildguard` is in every sub-round's gate.
- **Lead re-run scope:** the lead re-ran only the no-tag compile; Gate A's tagged compiles, the two extra tags and the
  unit runs are implementer-run.
- **Layer 7 flag:** the three web rows that look like lost fork UI (`setting/index.tsx` fork-profile route,
  `document-viewer/index.tsx`, `dataset-action-cell.tsx`) go to layer 7's work list with this report as the source.
