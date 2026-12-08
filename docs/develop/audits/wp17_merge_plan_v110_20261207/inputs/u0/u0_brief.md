# U0 brief: pre-merge pins on HEAD (WP17 step 2)

## Hard facts (verified by the lead this session, 2026-12-08)
- Worktree `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, at `5df5bd9ce` (= lab code base). The trial merge
  was aborted; the tree is clean except an untracked `.codegraph/` (fresh `codegraph init` was just run there).
  Work ONLY in this worktree. Never touch `/home/jo/rf/ragflow_go` (main checkout) source or `/home/jo/rf/ragflow_p1`.
- Upstream tag `v1.1.0` = `43ee1ef65`. The pins must live in **lab-only test files**: new `_test.go` files whose path
  does not exist at the tag (`git cat-file -e v1.1.0:<path>` must FAIL for each). Do not edit any existing test file
  or any non-test file (mutants are overlays, never edits that stay).
- Go tests only through the lab scripts (never raw `go test`). Env for every run:
  `export GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`
  and wrap each run in `flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock timeout 1500 …`.
  - Unit tier: `bash docker/go-lab-test.sh -v -run '^(TestA|TestB)$' ./internal/<pkg>/`.
  - MySQL integration tier: `bash docker/go-lab-mysql-it.sh -v -run '^TestX$' ./internal/<pkg>/` — one package per
    run. Verified working this session: `TestLinkRacingDatasetDeleteWaitsForTheFolderOnMySQL` PASS. The script exits 1
    because of `internal/deepdoc/native` missing testdata: expected; read the package's own `ok`/`FAIL` line.
  - The mount points `.cache`, `internal/binding/cpp/cmake-build-release`, `deps/cl100k_base.tiktoken` already exist.
  - A `-run` filter can match nothing and print `ok`: every claim must quote `=== RUN` / `--- PASS|FAIL` lines from
    `-v` output with anchored real names.
- Mutants: write the mutated copy of the production file to your scratch dir and overlay it read-only:
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/<repo-relative path>,readonly"` (works for both scripts).
  Never leave the worktree mutated. Rerun every mutant on the FINAL pin set.
- Integration tests in this repo carry `//go:build integration`; the MySQL helper is `internal/dao/mysqltest`
  (see existing `*_mysql_integration_test.go`, e.g. `internal/service/document/link_race_mysql_integration_test.go`,
  `internal/dao/file_object_mysql_integration_test.go`, `internal/dao/migrate_lock_mysql_integration_test.go`).
  The test DB user can read `performance_schema.data_lock_waits`, `data_locks`, `metadata_locks` and the process list.
- Rules: CodeGraph (`codegraph explore/callers/impact` CLI, run in the worktree) and Serena first for symbols;
  impact-check each production symbol a pin targets and report it in an "Impact checked" section. GORM: bind string
  ids (`Take(&x, "id = ?", id)`). Use `/usr/bin/git`, `/usr/bin/grep` for evidence. Do NOT commit; the lead commits.

## Deliverable 1: five new pins (plan §2 pre-merge table, rows as the lead resolved them against the code)

**P-M1 — graph-delete permission (Must-keep 1).** Handler test driving the route handler
`DatasetArtifactHandler.DeleteDocumentGraph` (`internal/handler/dataset_artifact.go:501`), NOT `datasetOwner`
directly (upstream's handler no longer calls that helper, so the pin must survive the merge by entry point).
- Negative: an authenticated caller who lacks read access to the dataset gets HEAD's contract:
  `respondPermissionError(c, err, false)` → `common.RespondError` → JSON body with the permission error code
  (`handler/common.go:37-39`), NOT HTTP 403. Assert the exact body `code`, and that the service delete was not called
  (the graph/rows still exist, or a recording service saw no call).
- Positive control: a caller who CAN read the dataset gets success and the delete runs — so the negative can't pass
  for the wrong reason (GetUser failure, not-found).
- Mutant: remove the permission check in `datasetOwner` (`CheckResource … OperationRead` block, :72-75). Must go red.
- Look at `dataset_artifact_topn_test.go` and other handler tests for the fixture pattern.

**P-M5 — locking read on `knowledgebase` before writes, same tx (Must-keep 5).** Call sites of
`lockAccessibleDatasetForUpdate`: `internal/service/dataset/update.go:187` (upstream `UpdateDataset`, NO pin today)
and `fork_routes.go:582` (already pinned by `TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock`,
`fork_rename_folder_test.go:137`). `update.go:641` is the helper's definition, not a site.
- New pin for the `update.go:187` route (`UpdateDataset`): reuse the recording-callback technique of that existing
  test: the first FOR-locking query on table `knowledgebase` comes before the `knowledgebase` update, both on the same
  transaction ConnPool.
- Two mutants: (i) the call at `:187` replaced by a plain read without locking; (ii) the `clause.Locking` dropped in
  the helper at `:643`. Both must go red (mutant ii must also turn the existing fork test red — record it).

**P-M2b — real row-lock blocking (Must-keep 2). Required; integration tier.** MySQL integration test(s) that
`addFileFromKB` blocks while another transaction holds the dataset folder row `FOR UPDATE`. Pin BOTH implementations:
`(*DocumentService).addFileFromKB` (`internal/service/document/document_upload.go:337`) and `(*FileDAO).addFileFromKB`
(`internal/dao/file.go:612`), one package per run.
- The holder locks exactly as `dao.LockParentFolder` (`internal/dao/file_object.go:250`) does (read it).
- Prove the wait from `performance_schema.data_lock_waits` (the waiter blocked on the folder's PRIMARY record), not
  from timing; then release the holder and assert the File row + mapping commit.
- The fixture must have NO existing file2document mapping for the document (the service version returns early if one
  exists).
- Mutant: drop the `LockParentFolder` call in each implementation; it must go red in the integration tier.

**P-L6b — lease loss on the batch metadata path (Must-keep 3 / L6).** Enter through
`(*DocumentService).BatchUpdateDocumentMetadatas` (`document_metadata.go:613`), using the `metadataLockFixture` /
`memoryLease` (`loseLease`) machinery in `metadata_lock_test.go` (same package; you may reuse its helpers from your
new file).
- HEAD behaviour with `loseLease = true`: `patchDocumentMetadata` returns `ErrMetadataLeaseLost` (from
  `SetDocumentMetadata` :70 on an update, from `DeleteDocumentMetadata` :89 on a key delete); the batch logs it,
  does NOT count the document, and returns `CodeSuccess`. Assert `Updated == 0` and the stored record untouched, for
  BOTH an update case and a delete case. Do NOT pin the response code (the merge changes it to `CodeServerError`;
  that is the post-merge twin's job). A control case with the lease held shows `Updated == 1` and the change applied.
- Mutants: remove the lease check in `SetDocumentMetadata` (:69-71) → update case red; remove it in
  `DeleteDocumentMetadata` (:88-90) → delete case red.

**P-M6c — `--migrate` runs through the migrate lock (Must-keep 3 wiring).** HEAD: `dao.InitDB(ctx, true)` →
`withMigrateLock(ctx, DB, migrateLockTimeout, … migrateSchema …)` (`internal/dao/database.go:379`). The lock itself is
pinned (`migrate_lock_mysql_integration_test.go`); the wiring from `InitDB` is not.
- Preferred: a behavioural MySQL integration test: hold `GET_LOCK(migrateLockName(<test db>), …)` on another
  connection, call `InitDB(ctx, true)` against the throwaway DB, observe it waiting (process list / `metadata_locks`
  shows the GET_LOCK wait, and InitDB has not returned), release, and InitDB completes. Only if `InitDB` cannot be
  pointed at the throwaway DB from a test without changing non-test code (it reads `server.GetConfig()`), fall back
  to an AST wiring pin in the style of `cmd/fork_mode_wiring_test.go` (the `migrateDB` branch calls `withMigrateLock`
  and `migrateSchema` runs only inside its closure) and state why in the report.
- Mutant: `withMigrateLock(...)` replaced by a direct `migrateSchema(ctx, DB)` call. Must go red.

## Deliverable 2: the existing-pin row (plan §2 "existing")
Run green on HEAD, `-v`, named: L6 (`metadata_lock_test.go`, `doc_state_test.go`, kvrocks `lock_test.go`), L24 (the
19 names: `fork_document_test.go`, `document_test.go`, forkrun tests — get the exact list from
`docs/develop/go_lab_rebase_prompt.md` §L24), L48 (`TestUpload_UP4_ParentGoneUnderTheLock` subtests "folder create" and
"upload into a new subfolder"), L83 unit order pins (`crud_delete_late_document_test.go`: …LocksTheFolderThenTheDocuments
:162, …RefusesALateDocument :80, …KeepsALockConflict :186), M6 (`chat_fork_test.go`, `feature_gate_test.go`,
`fork_visible_answer_test.go`; `crud_delete_test.go:120`, `crud_vision_delete_test.go:216`,
`crud_visual_graph_delete_test.go:231`, `forkmode_off_test.go:113`; `cmd/fork_abstain_test.go`,
`cmd/repair_linked_files_test.go`), and the `ErrFileLinked` pins (find them). For each must-keep guard (M2, M5, M6 chat
guard, M6 dataset-delete purge, L6, L24, L48, L83) one mutant on the guard line, which must turn at least one pin red.
A named pin red on HEAD: record it as pre-existing (failure state a) and carry on. A surviving mutant: strengthen the
pin (in a NEW lab-only file) before moving on (failure state b).

## Report (write incrementally to /tmp/claude-1000/s/879824850687/scratchpad/u0_report.md)
1. Files created (paths), each with the `git cat-file -e v1.1.0:<path>` result.
2. Cell × mutant table: pin | guard (file:line) | tier | HEAD result (quoted `--- PASS`) | mutant | mutant result
   (quoted `--- FAIL`). Every row rerun on the final pin set.
3. Existing-pin table, same shape.
4. Impact checked: per targeted production symbol, the codegraph callers/impact you saw.
5. Failures in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE, SCOPE.
Stop condition: if the MySQL integration tier stops working, stop and report (failure state c).
