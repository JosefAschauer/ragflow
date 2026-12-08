# U0 report: pre-merge pins on HEAD (WP17 step 2)

Worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, base `5df5bd9ce`. Nothing committed.

## 4. Impact checked (codegraph callers, run in the worktree)

- `DatasetArtifactHandler.datasetOwner` (handler/dataset_artifact.go:53): 18 callers, all handler methods of the
  artifact routes (ListStructures, GetSkillPage, ListNavigation, AnyArtifact, ListNavigationChildren, GetArtifactGraph,
  DeleteSkill, GetDocumentClaims, GetDocumentGraph, GetArtifact, DeleteSkills, UpdateArtifact, GetArtifactAlteration,
  AnySkill, ListArtifacts, GetSkillTree, ListArtifactTopics, DeleteDocumentGraph).
- `DatasetArtifactHandler.DeleteDocumentGraph` (:502): router `Setup` + route `DELETE /:dataset_id/documents/:document_id/structure/graph`.
  `DatasetArtifactService.DeleteDocumentGraph` (service/dataset_artifact_service.go:962): only caller is the handler; it
  reads `engine.Get()` directly (no injectable engine), see failure record P-M1.
- `DatasetService.lockAccessibleDatasetForUpdate` (service/dataset/update.go:641): 2 callers, `UpdateDataset` and
  `updateForkDatasetPass`. Its `permission.NewLockingDatabaseChecker(tx).CheckResource` also loads `knowledgebase`
  with `FOR UPDATE` (`permission/database_source.go:1015-1024`, `loadDatasets` with `lockRows`).
- `dao.LockParentFolder` (dao/file_object.go:250): 8 callers: TestLockParentFolderRequiresAFolder, createFolderRecursive,
  CreateSpace, CreateFolder, UploadFile, copyDocumentToDataset, both addFileFromKB.
- `FileDAO.addFileFromKB` (dao/file.go:612): InitDatasetDocs, TestAddFileFromKBRequiresTheDatasetFolder.
  `DocumentService.addFileFromKB` (document_upload.go:337): insertSyncDocument, UploadLocalDocuments, UploadWebDocument,
  updateSyncDocumentFile, UploadEmptyDocument, TestAddFileFromKBRequiresTheDatasetFolder.
- `DocumentService.BatchUpdateDocumentMetadatas` (document_metadata.go:613): handler iface `handleBatchUpdateDocumentMetadatas`
  + 6 tests. `patchDocumentMetadata` (:570): only caller BatchUpdateDocumentMetadatas.
- `DocumentService.SetDocumentMetadata` (:40): replaceDocumentMetadata, writeSyncMetadata, patchDocumentMetadata, itself,
  5 tests (ingestion `docStateSvc.SetDocumentMetadata` is an interface method of another package, separate definition).
- `DocumentService.DeleteDocumentMetadata` (:82): patchDocumentMetadata, itself, TestDeleteDocumentMetadataKeysRequiresLease.
- `dao.InitDB` (database.go:316): `cmd/ragflow_server.go:679 main`, two manual/live tests. `withMigrateLock`
  (migration.go:1353): InitDB + 7 MySQL/unit tests.

## 1. Files created (all new, lab-only)

`git cat-file -e v1.1.0:<path>` exits 128 (absent at the tag) for each:

| Path | Tier | Pins |
|---|---|---|
| internal/handler/fork_graph_delete_permission_test.go | unit | TestDeleteDocumentGraphRefusesACallerWithoutReadAccess (P-M1) |
| internal/service/dataset/fork_update_dataset_lock_test.go | unit | TestUpdateDatasetLocksTheDatasetBeforeItsUpdate (P-M5), TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate (P-M5 fork twin, failure state b) |
| internal/service/document/fork_batch_metadata_lease_test.go | unit | TestBatchMetadataUpdateWritesNothingAfterALostLease (P-L6b, 4 cells) |
| internal/service/document/fork_add_file_lock_mysql_integration_test.go | integration (MySQL) | TestServiceAddFileFromKBWaitsForTheFolderLockOnMySQL (P-M2b service) |
| internal/dao/fork_add_file_lock_mysql_integration_test.go | integration (MySQL) | TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL (P-M2b DAO) |
| internal/dao/fork_init_db_migrate_lock_mysql_integration_test.go | integration (MySQL) | TestInitDBMigrateWaitsForTheMigrateLockOnMySQL (P-M6c, behavioural; no AST fallback needed) |
| internal/service/dataset/fork_delete_dataset_purge_test.go | unit | TestDeleteDatasetPurgesForkDocumentsBeforeTheRows (M6 dataset-delete purge, failure state b) |

No existing test file and no non-test file was edited. Note: `git status` in the worktree also shows
`docs/develop/go_lab_rebase_prompt.md` modified; that edit is not mine (stale-name corrections, presumably the lead's).

## Input-shape table (pre-pin)

| Pin | Row shapes | Code path | Cell / pin |
|---|---|---|---|
| P-M1 | caller w/o membership in owner tenant, dataset `permission=me` | datasetOwner → CheckResource(Read) → respondPermissionError | subtest "caller without read access": HTTP 200, body 403 "Permission denied" |
| P-M1 | owner | datasetOwner passes → svc.DeleteDocumentGraph → engine nil | subtest "owner reaches the delete": body 102 "document engine is not initialized" |
| P-M5 | description-only PATCH (no rename/permission/pipeline) | UpdateDataset tx → lockAccessibleDatasetForUpdate → Updates | first knowledgebase stmt on the tx pool is `FOR UPDATE` read, before the update |
| P-M5 | fork rename | updateForkDatasetPass tx → lockAccessibleDatasetForUpdate → Updates | same assertion (twin) |
| P-L6b | update adds a key, no removal; lease lost / held | Batch → patch → SetDocumentMetadata lease check | "update lease lost": stored unchanged, Updated 0; "update lease held": applied, Updated 1 |
| P-L6b | delete of one key; lease lost / held | Batch → patch → DeleteDocumentMetadata lease check | "key delete lease lost": stored unchanged, Updated 0; "key delete lease held": key gone, Updated 1 |
| P-M2b | no file2document mapping, folder row held FOR UPDATE elsewhere | DocumentService.addFileFromKB → LockParentFolder → Create File + mapping | data_lock_waits on file PRIMARY 'folder-id'; no File row while held; File + mapping after commit |
| P-M2b | same | FileDAO.addFileFromKB → LockParentFolder → Create File + mapping | same |
| P-M6c | migrate lock held by another session | InitDB(ctx,true) → withMigrateLock → migrateSchema | InitDB waits in GET_LOCK (metadata_locks PENDING or processlist), no tables, not returned; after release returns nil and `knowledgebase` exists |

## 5. Failure records

- UNIT: U0 / P-M1 positive control
  VERDICT: deviation (design point not reachable without a non-test edit)
  REASON: the brief's control is "success and the delete runs". `DatasetArtifactService.DeleteDocumentGraph`
  reads `engine.Get()` (package-global, no setter; `internal/engine/global.go:107`), and `docEngine` is unexported
  from package `handler`, so a handler test cannot make the delete succeed or record it. The control therefore proves
  the request passed `datasetOwner` and reached the service: body `102 "document engine is not initialized"` (same
  technique as upstream's `TestArtifactGraph_MissingTopNReachesService`). The negative cell proves non-reach by the
  body being the permission refusal (403) instead of that service answer.
  EVIDENCE: internal/service/dataset_artifact_service.go:962-966; run_pm1.log `--- PASS: .../owner_reaches_the_delete`.
  SCOPE: none needed for U0; a post-merge twin can assert a recorded delete if upstream's handler gains an
  injectable service/engine.

- UNIT: U0 / M6 dataset-delete purge (existing row)
  VERDICT: failure state (b), surviving mutant; strengthened in a new lab-only file
  REASON: the guard acquisition at dataset/crud.go:559 is pinned (`TestDeleteDatasetRefusesALiveForkRunFirst`, red under
  mutant l24ds), but the purge call under the guard, `forkGuard.Purge()` at crud.go:564-566, is not: with it removed the
  whole `internal/service/dataset` unit package (343 tests incl. crud_delete_test.go:120, crud_vision_delete_test.go:216,
  crud_visual_graph_delete_test.go:231, forkmode_off_test.go:113) stays green; every successful-delete fixture uses a
  no-op purger and none asserts the purge happened. Added `TestDeleteDatasetPurgesForkDocumentsBeforeTheRows`
  (recording purger: doc-1 purged while its row still exists, then rows gone; control without a fork profile purges
  nothing), red under m6purge and l24ds.
  EVIDENCE: mx_m6purge_all.log `ok ragflow/internal/service/dataset` (343 `--- PASS`) under m6purge;
  final_m6purge.log `--- FAIL: TestDeleteDatasetPurgesForkDocumentsBeforeTheRows/fork_profile` "purged [] ... want [doc-1] with [1]".
  SCOPE: test-only (new file internal/service/dataset/fork_delete_dataset_purge_test.go).

- UNIT: U0 / existing pin `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock` (Must-keep 5, fork site)
  VERDICT: failure state (b), surviving mutant; strengthened in a new lab-only file
  REASON: mutant (ii) (drop `clause.Locking` in `lockAccessibleDatasetForUpdate`) leaves it green: the helper's read
  becomes plain, but `permission.NewLockingDatabaseChecker(tx).CheckResource` then reads `knowledgebase` FOR UPDATE
  (`permission/database_source.go:1015-1024`), and the existing test only records locking reads, so it still sees a
  "lock knowledgebase" first. Added `TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate` (records every
  knowledgebase read with its lock strength; requires the FIRST knowledgebase statement of the update's transaction to
  be the FOR UPDATE read). It goes red under (ii) and under (iii) (call at fork_routes.go:582 replaced by a plain read).
  EVIDENCE: mut_m5ii.log `--- PASS: TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock` next to
  `--- FAIL: TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate` (`[read(for="") read(for="UPDATE") read(for="") update read(for="")]`).
  SCOPE: test-only; the plan §2 P-M5 row's claim "fork_routes.go:582 pinned by TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock"
  holds for the call-site mutant (iii) but not for the lock-strength mutant (ii).


## 2. New pins: cell x mutant (all rerun on the final pin set, logs `final_<mutant>.log` in the scratchpad)

Mutants are read-only bind overlays of a scratch copy (`scratchpad/mut/<id>/`); the worktree was never edited.
Every red is a test `--- FAIL`, never a build failure.

| Pin | Guard (file:line) | Tier | HEAD | Mutant | Mutant result |
|---|---|---|---|---|---|
| TestDeleteDocumentGraphRefusesACallerWithoutReadAccess | handler/dataset_artifact.go:72-75 (CheckResource Read in datasetOwner) | unit | `--- PASS` (both subtests) | m1: block + `permission` import removed | `--- FAIL: .../caller_without_read_access` "body = 102 "document engine is not initialized", want 403 "Permission denied"" |
| TestUpdateDatasetLocksTheDatasetBeforeItsUpdate | service/dataset/update.go:187 (call) | unit | `--- PASS` | m5i: call replaced by plain `tx.Where(...).First` | `--- FAIL` `[read(for="") update read(for="")]` |
| same | update.go:643 (`clause.Locking` in helper) | unit | `--- PASS` | m5ii: `Clauses(...)` dropped (+import) | `--- FAIL` `[read(for="") read(for="UPDATE") update read(for="")]` |
| TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate (twin) | update.go:643 | unit | `--- PASS` | m5ii | `--- FAIL` `[read(for="") read(for="UPDATE") read(for="") update read(for="")]`; existing `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock` `--- PASS` (survivor, see §5) |
| TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate + existing R8 | fork_routes.go:582 (call) | unit | `--- PASS` | m5iii: call replaced by plain read | both `--- FAIL` (R8: "statements = [update file]") |
| TestBatchMetadataUpdateWritesNothingAfterALostLease | document_metadata.go:69-71 (Set lease check) | unit | `--- PASS` (4 subtests) | l6set | `--- FAIL: .../update_lease_lost` "stored map[author:alice category:paper], updated 1" |
| same | document_metadata.go:88-90 (Delete lease check) | unit | `--- PASS` | l6del | `--- FAIL: .../key_delete_lease_lost` "stored map[b:2], updated 0; want stored map[a:1 b:2]" |
| TestServiceAddFileFromKBWaitsForTheFolderLockOnMySQL | document_upload.go:346-348 (LockParentFolder) | MySQL integration | `--- PASS` | m2svc: lock call dropped | `--- FAIL` "waited on the folder row false, File rows while held 1" |
| TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL | dao/file.go:657-659 (LockParentFolder) | MySQL integration | `--- PASS` | m2dao | `--- FAIL` "waited on the folder row false, File rows while held 1" |
| TestInitDBMigrateWaitsForTheMigrateLockOnMySQL | dao/database.go:379-381 (withMigrateLock around migrateSchema) | MySQL integration | `--- PASS` (1.2 s) | m6c: direct `migrateSchema(ctx, DB)` | `--- FAIL` "InitDB(ctx, true) returned (err <nil>) while another session held the migrate lock" |
| TestDeleteDatasetPurgesForkDocumentsBeforeTheRows | service/dataset/crud.go:564-566 (`forkGuard.Purge()`) | unit | `--- PASS` (2 subtests) | m6purge: Purge call dropped | `--- FAIL: .../fork_profile` "purged [] ... want [doc-1] with [1]" |

P-M6c notes: InitDB is pointed at the throwaway DB via `server.Init(<temp yaml>)` + `t.Cleanup(server.SaveConfig())`; the
test refuses to run InitDB unless `GetMySQLConfig()` equals the test DSN host/port/user/db. It needs `t.Chdir("../..")`
because InitDB's tail loads `conf/models` relative to the cwd (`database.go:433`, `common.Fatal` on failure, which panics
with no logger). InitDB on HEAD then runs the full `migrateSchema` on the empty throwaway DB and returns nil.

## 3. Existing-pin row (HEAD, `-v`, logs `ex_<pkg>.log`; all `--- PASS`)

- L6: metadata_lock_test.go 8/8 (TestSetDocumentMetadataRefusesReplacementWithoutLease, ...InsertsAbsentRecordWithoutLock,
  TestDeleteDocumentMetadataKeysRequiresLease, TestReplaceDocumentMetadataChecksLeaseBeforeDelete,
  TestConcurrentMetadataMergesLoseNoKeys, TestDocumentMetadataLockKeyMatchesFork, TestBatchUpdateReadsAndWritesInsideTheLock,
  TestDeleteDocumentAllMetadataHoldsLockWithoutLease); ingestion/service doc_state_test.go 13/13 (TestDocStateUpdater_*);
  engine/kvrocks lock_test.go 4/4 (no build tag; unit tier).
- L24 (19 names from go_lab_rebase_prompt.md:1386-1410, all found at the current names): ingestion/service 9
  (TestForkRunLeaseGuardsOnlyForkDocuments, ...HeldForTheRunAndReleased, ...Dispositions, TestForkDeliveryLeasesBeforeTheTaskRuns,
  TestForkBatchReparseKeepsAQueuedDeliveryWaiting, TestLostForkLeaseLeavesTheTaskForRedelivery,
  TestForkPurgeSweepPurgesFailedAndStoppedRuns, ...RechecksUnderTheLease, TestForkPurgeZeroesCountsBeforeTheLedgerGoes);
  forkrun 5 (TestGuardHoldsItsTargetsUnderAnEnclosingGuard, TestIndexSkipsCompensationAfterALostLease,
  TestIndexCompensatesACancelledAttempt, TestGuardTakesEveryLeaseOrNone, TestNestedGuardReusesTheEnclosingLeases);
  service/document 3 (TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes, TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard,
  TestForkRunLeaseRefusesDocumentRemovalFirst); service/dataset 1 (TestDeleteDatasetRefusesALiveForkRunFirst, crud_delete_test.go:120);
  admin 1 (TestDeleteUserPurgesForkDocumentOutput).
- L48: TestUpload_UP4_ParentGoneUnderTheLock `--- PASS` with subtests `upload`, `upload_into_a_new_subfolder`, `folder_create`.
- L83: TestDeleteDatasetRefusesALateDocument (:80), TestDeleteDatasetLocksTheFolderThenTheDocuments (:162),
  TestDeleteDatasetKeepsALockConflict (:186).
- M6: handler/chat_fork_test.go 2/2; service/chat_fork_test.go 17/17 (both files exist; the brief's `chat_fork_test.go`
  next to `feature_gate_test.go`/`fork_visible_answer_test.go` resolves to the service one, I ran both);
  service/feature_gate_test.go 4/4; service/fork_visible_answer_test.go 10/10; dataset crud_delete_test.go:120,
  crud_vision_delete_test.go:216 TestDeleteDatasetDropsVisionData, crud_visual_graph_delete_test.go:231
  TestDeleteDatasetRetiresTheVisualGraph, forkmode_off_test.go:113 TestDeleteDatasetOffForkModeTouchesNoForkTable
  (service/dataset); cmd/fork_abstain_test.go 3/3, cmd/repair_linked_files_test.go 4/4.
- ErrFileLinked pins (found by `git grep ErrFileLinked -- '*_test.go'`): service/file TestDeleteLink_L1/L2/L3/L5,
  handler TestFileWriteErrorCode, service TestSpaceWriteErrorCode.

Guard mutants (one per must-keep guard; final pass):

| Guard | Guard line | Mutant | Red pin(s) (quoted) |
|---|---|---|---|
| M2 | document_upload.go:346 / dao/file.go:657 LockParentFolder | m2svc / m2dao | unit: `--- FAIL: TestAddFileFromKBRequiresTheDatasetFolder/folder_gone` (both pkgs); IT: the two new P-M2b pins |
| M5 | update.go:187 / :643, fork_routes.go:582 | m5i / m5ii / m5iii | see §2 (existing R8 red only under m5iii) |
| M6 chat guard | service/chat_fork.go:113-114 (`case !served: return dao.ErrForkChat`) | m6chat: returns `nil, false, nil` | `--- FAIL: TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite` (4 subtests), `...MixedDatasetsRefuseForkProfile`, `...MisspelledDatasetIDRefusesBeforeAnyWrite` ("the upstream pipeline must not run, want ErrForkChat"); the handler, feature_gate and fork_visible_answer pins stay green under it |
| M6 dataset-delete purge | dataset/crud.go:564-566 `forkGuard.Purge()` | m6purge | none of the existing pins (whole dataset package, 343 tests, green under it) -> failure state (b); new `--- FAIL: TestDeleteDatasetPurgesForkDocumentsBeforeTheRows/fork_profile` |
| L6 | document_metadata.go:69-71, :88-90 | l6set / l6del | `--- FAIL: TestSetDocumentMetadataRefusesReplacementWithoutLease` (unavailable, lost) / `--- FAIL: TestDeleteDocumentMetadataKeysRequiresLease`; plus the new P-L6b cells |
| L24 | ingestion_service.go:954-957 (LeaseLost check in runTask) | l24 | `--- FAIL: TestLostForkLeaseLeavesTheTaskForRedelivery` "a lost lease must leave the task for redelivery" |
| L24 at dataset delete (guard acquisition) | dataset/crud.go:559 `GuardForkDocuments(ctx, kb.TenantID, kb.ID, docIDs...)` | l24ds: called with no document ids | `--- FAIL: TestDeleteDatasetRefusesALiveForkRunFirst` (crud_delete_test.go:148 "error = <nil>; want ErrLeaseUnavailable") and `--- FAIL: TestDeleteDatasetPurgesForkDocumentsBeforeTheRows/fork_profile` (final_l24ds.log) |
| L48 | file_folder.go:509 (CreateFolder lock) / :423 (createFolderRecursive lock) | l48a / l48b | `--- FAIL: TestUpload_UP4_ParentGoneUnderTheLock/folder_create` / `.../upload_into_a_new_subfolder` |
| L83 | dataset/crud.go:668-674 (folder FOR UPDATE first in the row tx) | l83 | `--- FAIL: TestDeleteDatasetLocksTheFolderThenTheDocuments` ("missing statements: ...") |
| ErrFileLinked (extra) | file/file_delete.go:147-149 | errlinked | `--- FAIL: TestDeleteLink_L1/L2/L3/L5` "delete err <nil>, want ErrFileLinked" |

M6 file names: `chat_fork_test.go` exists in both internal/handler and internal/service (both run, both green);
`feature_gate_test.go` resolved to internal/service (4 tests); internal/service/wikisearch/feature_gate_test.go was also
run: `--- PASS: TestQueryPagesRefusesUnservedWikiSearch`, `ok ragflow/internal/service/wikisearch` (ex_wikisearch.log).
Other `*feature_gate_test.go` files (agent/tool, agentic_rag, handler/dify_retrieval, service/nlp) were not run.

Surrounding suites on HEAD with the new files (unit, whole package, `-run .`): handler `ok` (635 PASS lines),
service/dataset `ok` (344), service/document `ok` (432), dao `ok` (358). Integration-tag compile + run of the new unit
pins in service/dataset and handler via go-lab-mysql-it.sh: `ok` (no helper-name collision with integration files).
MySQL integration tier, whole package unfiltered (`-run .`): `ok ragflow/internal/dao 14.8s` (381 PASS, 21 SKIP: the
tests that need CREATE DATABASE skip under FORKQUERY_TEST_MYSQL_DB), `ok ragflow/internal/service/document 26.2s`
(438 PASS, 2 SKIP) (itfull_*.log). So the InitDB pin's process globals (provider manager, migrated schema, restored
dao.DB/config) do not disturb the rest of the dao package in the same run.

## 6. Commands run (all with GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm, LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision, under `flock .../.unit.lock timeout 1500`, `-v -count=1`)

Wrapper: `scratchpad/runmut.sh <unit|it> <log> <regex> <pkg> [<copy> <repo path>]...` → `bash docker/go-lab-test.sh` or
`bash docker/go-lab-mysql-it.sh` with `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<path>,readonly"`.
- P-M1 HEAD (run_pm1.log) rc 0; m1 rc 1.
- P-M5 HEAD (run_pm5.log, run_pm5b.log) rc 0; m5i/m5ii/m5iii rc 1.
- P-L6b HEAD (run_pl6b.log) rc 0; l6set/l6del rc 1.
- dao IT HEAD (run_dao_it.log): first attempt TestInitDB panicked "logger not initialized" (conf/models load at
  database.go:433 from the package cwd); fixed with `t.Chdir("../..")`; rerun `ok ragflow/internal/dao`. Script rc 1
  only from `internal/deepdoc/native` missing testdata (expected per brief), as in every IT run.
- service IT HEAD (run_svc_it.log) `ok ragflow/internal/service/document`.
- existing row: 10 package runs (ex_*.log) all rc 0 / `ok`; plus ex_servicechat.log (service/chat_fork_test.go) `ok`.
- existing-row mutants (mx_*.log), whole-package purge check (mx_m6purge_all.log: `ok`, 343 PASS → survivor).
- baseline full packages (full_*.log) and final IT runs (final_head_*.log) `ok`.
- final mutant pass on the final pin set: scratchpad/final_mutants.sh → final_mutants.out; 18 mutants, all red; plus l24ds (final_l24ds.log) red.
- IT whole-package runs (itfull_dao.log, itfull_service_document.log) `ok`; wikisearch gate (ex_wikisearch.log) `ok`.

## 7. Open risks

- Predictable post-merge compile breaks (verified with `git grep` at v1.1.0): both `addFileFromKB` implementations gain
  `ownerUserID` (`v1.1.0:internal/service/document/document_upload.go:289` `(ctx, doc, kbFolderID, tenantID, ownerUserID string)`,
  `v1.1.0:internal/dao/file.go:667` `(..., datasetFolderID, tenantID, ownerUserID string, file2DocumentDAO)`), so both P-M2b
  integration pins (and the existing unit `TestAddFileFromKBRequiresTheDatasetFolder` in both packages) stop compiling.
  `InitDB` becomes `InitDB() error` (`v1.1.0:internal/dao/database.go:634`) and `migrateLockName` / `withMigrateLock`
  do not exist at the tag, so P-M6c stops compiling (planned re-target to `runServer --migrate` → `migration.Migrate`).
  These breaks are in `integration`-tagged files: a unit-tier `build.sh --test` does not compile them, so the merge
  unit must run the MySQL tier to see them.

- P-M1 control reaches the service but cannot observe a successful delete (no engine seam in the handler package).
- Reused helpers live in upstream-owned test files (`setupArtifactGraphDB`, `insertArtifactGraphKB`,
  `setupDatasetUpdateTestDB`, `testDatasetUpdateService`, `insertDatasetUpdateKB`, `testDocumentService`) and lab-only ones
  (`metadataLockFixture`, `forkUpdateFixture`, `forkRename`, `forkRenameFolders`, `freeRunLock`, `useDatasetVGKeys`).
  All exist at v1.1.0 or in lab-only files today; a merge that changes their signatures breaks compilation of the new
  pins (a loud failure, not a silent pass).
- P-M6c runs the full `migrateSchema` + seeding + provider load on the throwaway DB; anything new in InitDB's tail that
  needs services (config, files) would fail the pin for an unrelated reason. Post-merge it is re-targeted anyway
  (plan §2: `runServer --migrate` → `migration.Migrate`).
- P-M2b probe keys on `LOCK_DATA = '<folder id>'` (quoted PK string, MySQL 8 format); a MySQL version that formats
  LOCK_DATA differently would read as "no wait" (red, not green).
- `docs/develop/go_lab_rebase_prompt.md` is modified in the worktree by someone else; not touched by me, not reviewed.
- Stale-name row (plan §2 "stale names") was not in my brief; all 19 L24 names and the L48/L83/M6 names resolved at
  their current names.

## 3a. Existing-pin row, quoted HEAD lines (from ex_*.log; subtests where the brief names them)

### ex_sdoc.log
```
--- PASS: TestForkRunLeaseRefusesDocumentRemovalFirst (0.04s)
--- PASS: TestFileDeleteRefusesALiveForkRunBeforeTheSourceGoes (0.02s)
--- PASS: TestFileAndFolderDeleteRemoveForkDocumentsUnderOneGuard (0.04s)
--- PASS: TestBatchMetadataUpdateWritesNothingAfterALostLease (0.07s)
--- PASS: TestSetDocumentMetadataRefusesReplacementWithoutLease (0.04s)
--- PASS: TestSetDocumentMetadataInsertsAbsentRecordWithoutLock (0.02s)
--- PASS: TestDeleteDocumentMetadataKeysRequiresLease (0.02s)
--- PASS: TestReplaceDocumentMetadataChecksLeaseBeforeDelete (0.02s)
--- PASS: TestConcurrentMetadataMergesLoseNoKeys (0.12s)
--- PASS: TestDocumentMetadataLockKeyMatchesFork (0.00s)
--- PASS: TestBatchUpdateReadsAndWritesInsideTheLock (0.02s)
--- PASS: TestDeleteDocumentAllMetadataHoldsLockWithoutLease (0.15s)
```
### ex_ingsvc.log
```
--- PASS: TestDocStateUpdater_NilResultIsNoop (0.00s)
--- PASS: TestDocStateUpdater_EmptyMetadataSkipsMerge (0.00s)
--- PASS: TestDocStateUpdater_MergesNewKeys (0.00s)
--- PASS: TestDocStateUpdater_MetadataMergesHoldTheDocumentLock (0.00s)
--- PASS: TestDocStateUpdater_PreservesExistingKey (0.00s)
--- PASS: TestDocStateUpdater_UnionsListValues (0.00s)
--- PASS: TestDocStateUpdater_PreservesExistingScalar (0.00s)
--- PASS: TestDocStateUpdater_IncrementArgs (0.00s)
--- PASS: TestDocStateUpdater_AppliesBuiltInMetadata (0.00s)
--- PASS: TestDocStateUpdater_BuiltInMetadataGatedOff (0.00s)
--- PASS: TestDocStateUpdater_BuiltInMetadataOverwritesExisting (0.00s)
--- PASS: TestDocStateUpdater_BuiltInMetadataEmptyConfig (0.00s)
--- PASS: TestDocStateUpdater_BuiltInNotWrittenWhenEnabledFalse (0.00s)
--- PASS: TestForkDeliveryLeasesBeforeTheTaskRuns (0.14s)
--- PASS: TestForkBatchReparseKeepsAQueuedDeliveryWaiting (0.02s)
--- PASS: TestForkRunLeaseGuardsOnlyForkDocuments (0.02s)
--- PASS: TestForkRunLeaseDispositions (0.03s)
--- PASS: TestLostForkLeaseLeavesTheTaskForRedelivery (0.03s)
--- PASS: TestForkPurgeSweepPurgesFailedAndStoppedRuns (0.03s)
--- PASS: TestForkPurgeSweepRechecksUnderTheLease (0.01s)
--- PASS: TestForkPurgeZeroesCountsBeforeTheLedgerGoes (0.02s)
--- PASS: TestForkRunLeaseHeldForTheRunAndReleased (0.02s)
```
### ex_kv.log
```
--- PASS: TestAcquireWithinWaitsForReleaseThenAcquires (0.30s)
--- PASS: TestAcquireWithinTimesOutUnderContention (0.30s)
--- PASS: TestAcquireWithinHonoursCancellationAndReportsUnavailable (2.23s)
--- PASS: TestRenewAndOwnedAreTokenChecked (0.00s)
```
### ex_forkrun.log
```
--- PASS: TestGuardHoldsItsTargetsUnderAnEnclosingGuard (0.01s)
--- PASS: TestGuardTakesEveryLeaseOrNone (0.00s)
--- PASS: TestNestedGuardReusesTheEnclosingLeases (0.00s)
--- PASS: TestIndexSkipsCompensationAfterALostLease (0.11s)
--- PASS: TestIndexCompensatesACancelledAttempt (0.02s)
```
### ex_dataset.log
```
--- PASS: TestDeleteDatasetRefusesALateDocument (0.04s)
--- PASS: TestDeleteDatasetLocksTheFolderThenTheDocuments (0.02s)
--- PASS: TestDeleteDatasetKeepsALockConflict (0.02s)
--- PASS: TestDeleteDatasetRefusesALiveForkRunFirst (0.02s)
--- PASS: TestDeleteDatasetDropsVisionData (0.02s)
--- PASS: TestDeleteDatasetRetiresTheVisualGraph (0.04s)
--- PASS: TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock (0.03s)
--- PASS: TestUpdateDatasetLocksTheDatasetBeforeItsUpdate (0.02s)
--- PASS: TestUpdateForkDatasetLocksTheDatasetBeforeItsUpdate (0.02s)
--- PASS: TestDeleteDatasetOffForkModeTouchesNoForkTable (0.02s)
```
### ex_admin.log
```
--- PASS: TestDeleteUserPurgesForkDocumentOutput (0.04s)
```
### ex_file.log
```
--- PASS: TestDeleteLink_L1_LateLinkOnALinkedFileRefusesTheDelete (0.01s)
--- PASS: TestDeleteLink_L2_LateLinkOnAnUnlinkedFileRefusesTheDelete (0.01s)
--- PASS: TestDeleteLink_L3_RepeatDeletesTheFileAndTheLateLink (0.01s)
--- PASS: TestDeleteLink_L5_LateLinkStopsTheFolderDelete (0.01s)
--- PASS: TestUpload_UP4_ParentGoneUnderTheLock (0.03s)
    --- PASS: TestUpload_UP4_ParentGoneUnderTheLock/upload (0.01s)
    --- PASS: TestUpload_UP4_ParentGoneUnderTheLock/upload_into_a_new_subfolder (0.01s)
    --- PASS: TestUpload_UP4_ParentGoneUnderTheLock/folder_create (0.01s)
```
### ex_handler.log
```
--- PASS: TestChatCompletionsForkRefusalAnswersCode102 (0.01s)
--- PASS: TestChatCompletionsForkRouteBodies (0.01s)
--- PASS: TestFileWriteErrorCode (0.00s)
--- PASS: TestDeleteDocumentGraphRefusesACallerWithoutReadAccess (0.01s)
```
### ex_service.log
```
--- PASS: TestAsyncChatRefusesUnservedFeaturesBeforeAnyModel (0.02s)
--- PASS: TestChatFeatureGateAdmitsServedChats (0.01s)
--- PASS: TestDeepResearchRefusesGraphSearchFirst (0.00s)
--- PASS: TestWikiGraphKeywordSearchGate (0.00s)
--- PASS: TestAsyncChatStreamFinalIsForkVisibleForm (0.13s)
--- PASS: TestDecorateStreamFinalCitesTheBodyOnly (0.00s)
--- PASS: TestAsyncChatSoloStreamFinalIsForkVisibleForm (0.05s)
--- PASS: TestAsyncChatNonStreamToolAnswerDropsReasoning (0.02s)
--- PASS: TestChatCompletionsErrorMarkerReadsTheBody (0.00s)
--- PASS: TestChatCompletionsStreamStoresAuthoritativeFinal (0.00s)
--- PASS: TestChatCompletionsNonStreamAnswerDropsReasoning (0.00s)
--- PASS: TestAskServiceFinalIsForkVisibleForm (0.00s)
--- PASS: TestAgenticFinalAnswerIsForkVisibleForm (0.00s)
--- PASS: TestOpenAIFinalContentForms (0.03s)
--- PASS: TestSpaceWriteErrorCode (0.00s)
```
### ex_servicechat.log
```
--- PASS: TestAsyncChatRefusesForkProfileChats (0.01s)
--- PASS: TestAgenticChatIsRefusedBeforeTheAgent (0.01s)
--- PASS: TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite (0.00s)
--- PASS: TestChatCompletionsNonForkDatasetsKeepTheUpstreamPath (0.00s)
--- PASS: TestChatCompletionsMixedDatasetsRefuseForkProfile (0.00s)
--- PASS: TestForkRefusals (0.01s)
--- PASS: TestForkRefusalsStreamFlag (0.00s)
--- PASS: TestChatCompletionsMisspelledDatasetIDRefusesBeforeAnyWrite (0.00s)
--- PASS: TestForkTurnUnreadableRowWritesNoQuestion (0.00s)
--- PASS: TestForkTurnFrame (0.00s)
--- PASS: TestForkTurnOrder (0.00s)
--- PASS: TestForkTurnRegisterFailureWritesNothing (0.00s)
--- PASS: TestForkTurnDelegation (0.00s)
--- PASS: TestForkRouteWithoutDatabaseErrorsByName (0.00s)
--- PASS: TestChatbotCompletionRefusesForkChatByName (0.01s)
--- PASS: TestChannelMessageRefusesForkChatBeforeTheSession (0.01s)
--- PASS: TestOpenAIChatCompletionsRefusesForkChatByName (0.05s)
```
### ex_cmd.log
```
--- PASS: TestParseArgsForkAbstain (0.00s)
--- PASS: TestPrintHelpForkAbstain (0.00s)
--- PASS: TestReportArgsError (0.00s)
--- PASS: TestParseArgsRepairLinkedFiles (0.00s)
--- PASS: TestRepairReportWriter (0.00s)
--- PASS: TestRepairLinkedFilesWritesTheReportToItsFile (0.00s)
--- PASS: TestRepairLinkedFilesRefusesAnExistingReport (0.00s)
```


## Round 2 (Neon review, SHIP WITH CHANGES) — fix round, 2026-12-08

Method per finding: the named mutant was first run as a read-only overlay against the round-1 pins (`r2before_*.log`,
`r2before.out`); every one that survived was strengthened in the same 7 lab-only files (one existing file content
rewritten: `fork_delete_dataset_purge_test.go`); then every mutant, the old 18 + l24ds + 13 new, was rerun on the final
pin set (`r2after_*.log`, `final_*.log`, `final2_l24ds.log`, aggregate `r2_all.out`). No production edits;
`docs/develop/go_lab_rebase_prompt.md` untouched.

| # | Pin | Guard (file:line) | Tier | Mutant | Before (round-1 pin) | After (final pin) | Resolution |
|---|---|---|---|---|---|---|---|
| 1a | TestDeleteDatasetPurgesForkDocumentsBeforeTheRows | dataset/crud.go:564-566 | unit | `_ = forkGuard.Purge()` | `--- PASS` (survived) | `--- FAIL: .../failing_purge_keeps_the_rows` "deleteDataset = <nil>; want the purge failure" | fixed: failing-purger subtest (error returned, document + kb rows kept) |
| 1b | same | crud.go:559 | unit | tenant "" to GuardForkDocuments | `--- PASS` | `--- FAIL: .../fork_profile` "purges [{tenantID: kbID:kb-1 ...}]; want one {tenantID:tenant-1 ...}" | fixed: recorder asserts tenantID, kbID, docID |
| 1c | same | crud.go:563-564 | unit | `forkGuard.Release()` before Purge | `--- PASS` | `--- FAIL: .../fork_profile` "... ctxErr:0x... ; want ... ctxErr:<nil>" | fixed: recorder asserts ctx.Err()==nil at purge time |
| 2a | TestServiceAddFileFromKBWaitsForTheFolderLockOnMySQL | document_upload.go:346 | MySQL IT | LockParentFolder on `dao.DB` (autocommit) | `--- PASS` | `--- FAIL` | fixed: GORM callback recorder in the integration test (my choice: in the IT, not a unit twin) requires `[lock file, create file, create file2document]` on one `gorm.TxCommitter` ConnPool |
| 2a' | same | document_upload.go:343-352 | MySQL IT | lock in its own transaction before the creates' transaction | `--- PASS` | `--- FAIL` | fixed: same recorder (lock pool != create pool) |
| 2a'' | TestDAOAddFileFromKBWaitsForTheFolderLockOnMySQL | dao/file.go:657 | MySQL IT | LockParentFolder on `db` (autocommit) | `--- PASS` | `--- FAIL` | fixed: same recorder (DAO copy) |
| 2b | both P-M2b pins | dao/file_object.go:252 | MySQL IT | Strength "SHARE" | `--- PASS` (both) | `--- FAIL` (both): data_locks shows the waiter `LOCK_MODE=S,REC_NOT_GAP`; "waited on the folder row false" | fixed: probe requires `LOCK_MODE LIKE 'X%'` |
| 2c | both P-M2b pins | — | — | — | — | — | fixed (no mutant): `.Error` checked on every Count; `testDocumentService(t)` hoisted out of the goroutine |
| 3a | TestInitDBMigrateWaitsForTheMigrateLockOnMySQL | dao/database.go:379-381 | MySQL IT | `withMigrateLock(ctx, DB, t, func(*gorm.DB) error { return nil })` then unlocked `migrateSchema(ctx, DB)` | `--- PASS` (survived) | `--- FAIL` "InitDB's migrate runs (waiting for the knowledgebase table) while nobody holds the migrate lock" | fixed, deterministic (no timing): knowledgebase pre-created and held by a third session with `LOCK TABLES knowledgebase WRITE`; after the migrate lock is released, the test waits until InitDB's migrate shows a PENDING metadata lock on that table, then requires `IS_USED_LOCK(name)` NOT NULL; then UNLOCK TABLES and InitDB must return nil and create `document` |
| 3b | same | — | — | — | — | — | fixed: the process-list arm now requires `STATE = 'User lock'` in this DB (the GET_LOCK name cannot be matched in INFO: the driver sends it as a bound parameter); the metadata_locks arm matches the lock's name; HEAD log: "metadata_locks PENDING 1, process list 'User lock' 1". t.Cleanup releases both locks, cancels ctx and waits on `<-done` (bounded 2 min) before the config and dao.DB restores run |
| 4a | TestBatchMetadataUpdateWritesNothingAfterALostLease | metadata_lock.go:94 (`active.lease != nil`) | unit | nil lease treated as valid | `--- PASS` | `--- FAIL` (lock-unavailable cells) | fixed: `lock unavailable` cells (nil lease) for update, key delete, last-key delete |
| 4b | same | document_metadata.go:88-90 | unit | Delete lease check removed (l6del) | red only on key delete | `--- FAIL: .../key_delete_lease_lost`, `.../last_key_delete_...` | fixed: last-key-delete cells added (after empty; held control leaves no keys) |
| 4c | same | — | unit | — | — | — | fixed: lease-held controls assert `err == nil && code == CodeSuccess` |
| 5 | TestDeleteDocumentGraphRefusesACallerWithoutReadAccess | handler/dataset_artifact.go:72-75 | unit | CheckResource replaced by a tenant-membership-only check | `--- PASS` | `--- FAIL: .../caller_without_read_access_member-1` | fixed: member-1 (joined "normal" member of owner-1's tenant, dataset permission "me") expects 403 "Permission denied" |
| 6 | TestUpdateDatasetLocksTheDatasetBeforeItsUpdate + fork twin | update.go:643 | unit | `clause.Locking{Strength:"UPDATE", Options:"NOWAIT"}` | `--- PASS` (both) | `--- FAIL` (both) | fixed: recorder appends Options (and OF table) to the strength; first read must be exactly "UPDATE" |

All earlier mutants rerun on the final pin set, all red with test `--- FAIL` (no build failure): m1, m5i, m5ii, m5iii,
m6purge, l83, l6set, l6del, m2svcunit, m2daounit, m6chat, l24, l48a, l48b, errlinked, m2svc, m2dao, m6c, l24ds.
Quoted reds are in `r2_all.out` / `final_<id>.log`.

HEAD runs of the final pins (`r2head_*.log`): all `--- PASS`, incl. the new subtests
`caller_without_read_access_member-1`, `failing_purge_keeps_the_rows`, the 9 P-L6b cells, and
`TestInitDBMigrateWaitsForTheMigrateLockOnMySQL (1.33s)`.

Surrounding suites (final pin set, `-run .`, `r2full_*.log`, `r2itfull_*.log`): unit `ok ragflow/internal/handler`
(635 PASS), `ok ragflow/internal/service/dataset` (344), `ok ragflow/internal/service/document` (432),
`ok ragflow/internal/dao` (358); MySQL tier `ok ragflow/internal/dao` (381 PASS, 21 SKIP), `ok
ragflow/internal/service/document` (438 PASS, 2 SKIP). Every MySQL-tier script run still exits 1 only from
`internal/deepdoc/native` missing testdata.

Note (non-code): the DumpLockState output of the two SHARE-mutant runs lists the whole server process list, including
idle `golab` sessions of the lab app database `ragflow_go` (read-only probe, lab MySQL; nothing touched).

## Round 3: M6 sibling guards

Impact checked (codegraph callers): `deleteDataset` (crud.go:540; 20 callers, all tests in internal/service/dataset plus the service entry); `dropVisionCollectionsAfterDelete` (sole caller deleteDataset crud.go:756); `wipeVisualGraphAfterDelete` (sole caller crud.go:758); `forkAbstainArgs` and `repairLinkedFilesArgs` (sole caller parseArgsFrom, cmd/ragflow_server.go:249/246). Guard lines are at HEAD 4cb5c984b. Every mutant is a read-only BUILDER_EXTRA overlay (copies in scratchpad/mut/r3_*), run by runmut.sh through docker/go-lab-test.sh under flock. The worktree was never mutated, nothing was committed, and no new file was written.

| id | guard (file:line, HEAD) | mutation | pin run | result (quoted) |
|---|---|---|---|---|
| r3_a1 | (a) post-commit vision collection drop, crud.go:756 `messages := d.dropVisionCollectionsAfterDelete(ctx, kb)` | `var messages []string` | TestDeleteDatasetDropsVisionData | RED: `crud_vision_delete_test.go:224: drops []; want [..._g3_vision gone ..._vision gone] (after the commit)` / `--- FAIL: TestDeleteDatasetDropsVisionData (0.02s)` |
| r3_a2 | (a) pre-commit legacy vision points delete, crud.go:619 `forkrun.DeleteDatasetLegacyVision(...)` | `if err := error(nil); err != nil {` | TestDeleteDatasetDropsVisionData | RED: `crud_vision_delete_test.go:228: the legacy points delete must run before the row transaction: [...]` / `--- FAIL: TestDeleteDatasetDropsVisionData (0.02s)` |
| r3_b1 | (b) pre-commit visual-graph wipe, crud.go:624 `ok && forkProfile != nil` | `ok && false` | TestDeleteDatasetRetiresTheVisualGraph | RED: `crud_visual_graph_delete_test.go:252: wipes [[ragflow_tenant-1 kb-1]]; want two of ragflow_tenant-1/kb-1` / `--- FAIL: .../with_documents (0.02s)` / `--- FAIL: .../with_no_documents (0.02s)` |
| r3_b2 | (b) post-commit fenced wipe, crud.go:757 `if forkProfile != nil { d.wipeVisualGraphAfterDelete` | `if false {` | TestDeleteDatasetRetiresTheVisualGraph | RED: `crud_visual_graph_delete_test.go:244: fence [kb-1], marker committed at release [true]; want the bump and the post-commit wipe of kb-1` / `--- FAIL: .../with_documents (0.02s)` / `--- FAIL: .../with_no_documents (0.02s)` |
| r3_c | (c) fork-mode-off branch, crud.go:730 `if forkmode.Enabled() {` (fork profile row delete) | `if forkmode.Enabled() \|\| true {` (keeps the import used) | TestDeleteDatasetOffForkModeTouchesNoForkTable | RED: `forkmode_off_test.go:142: deleteDataset = delete dataset kb-1: delete the fork profile: forkmodetest: fork-table statement with fork mode off; want the upstream delete` / `--- FAIL: TestDeleteDatasetOffForkModeTouchesNoForkTable (0.02s)` |
| r3_d1 | (d) --fork-abstain standalone guard, cmd/ragflow_server.go:300 `case modeSet:` | `case false:` | TestParseArgsForkAbstain, TestParseArgsRepairLinkedFiles | RED: `fork_abstain_test.go:65: [--ingestor --fork-abstain=export --dataset kb1]: <nil>, want "combines with no mode flag"` / `--- FAIL: TestParseArgsForkAbstain (0.00s)` (repair test `--- PASS`, as expected) |
| r3_d2 | (d) --repair-linked-files standalone guard, cmd/ragflow_server.go:335 `if modeSet \|\| args.ForkAbstain != nil {` | `if false {` | same two | RED: `repair_linked_files_test.go:60: [--migrate --repair-linked-files --report r.jsonl]: <nil>, want "combines with no mode flag"` / `--- FAIL: TestParseArgsRepairLinkedFiles (0.00s)` (abstain test `--- PASS`) |

Survivors: none (failure state b did not occur), so no new pin file was written.

Whole unit tier, unmutated, after the mutants:
- `./cmd/`: rc=0, 85 PASS, 0 FAIL, 0 SKIP, `ok  	ragflow/cmd	0.079s` (log scratchpad/r3_whole_cmd.log)
- `./internal/service/dataset/`: rc=0, 659 PASS, 0 FAIL, 1 SKIP, `ok  	ragflow/internal/service/dataset	14.075s` (log scratchpad/r3_whole_dataset.log)
- `git status --short` afterwards: only the lead's `M docs/develop/go_lab_rebase_prompt.md` and `?? .codegraph/`.

Scope note: (d) covers the two standalone-mode guards, the only branches in parseArgsFrom that are specific to these commands and also refuse input. These cases were not mutated: the flag registration at ragflow_server.go:155-156, the mode mapping at :209-212, and the other forkAbstainArgs/repairLinkedFilesArgs cases. Many of those other cases also have rows in the same parse tables.
