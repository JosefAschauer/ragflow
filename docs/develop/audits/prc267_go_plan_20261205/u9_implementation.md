# P-RC267 U9 implementation record (2026-12-07)

Implements `u9_design.md` r2b (§3, §4, §7, §8) on `prc267/go`, from tip `c98933be5`, one commit per step S1-S4 of §7.
This record grows with each commit. Nothing was deployed. No lab data was written, the lab DB `ragflow_go` was not
migrated, no lab container was restarted, and the main checkout and production were not touched. The MySQL cells ran
through `docker/go-lab-mysql-it.sh`, which creates a throwaway database `goit_<UTC timestamp>_<pid>` (refused if it
would be named `ragflow_go`, header `:21-23`) with its own user, and drops both on exit (`cleanup`, `:33-49`).

## Impact (before any edit, at `c98933be5`)

`codegraph callers` / `codegraph impact` in the worktree for every symbol of design §1, then a literal grep for
method values and direct calls (Serena has no index in this worktree):

| Symbol | Found | Delta against §1 |
|---|---|---|
| `Ingestor.completeTask` | `runTask` `ingestion_service.go:981`; test `complete_task_not_found_test.go:51` | **delta:** the grep finds only one direct test call. `run_task_test.go`, `fork_document_test.go:308`, `nil_database_guard_test.go:51` and `redelivery_counter_test.go:99,103,130` reach it through `runTask` (codegraph `callers runTask`), so they need no edit |
| `Ingestor.completeOrSettle` | `completeTask` `:1016` | none |
| `Ingestor.runForkDocument` | `defaultRunDocumentTask` `:1296` | none |
| `Ingestor.createEnrichmentRow` | `runForkDocument` `fork_document.go:283`; test `fork_vision_generation_test.go:61` | none |
| `EnginePurger.purgeDocumentAt` | `PurgeDocument` `purge.go:97`; `impact`: 28 symbols (18 in `purge_test.go`, 3 in `vision_lifecycle_generation_test.go`, 4 in `ingestion/service` sweep/VG tests, 2 enrichment tests, `Runner` `runner.go:162`) | count 28 against §1's 31 (same files); no new production caller |
| `forkrun.Store.RecordVisionSettings` | `visionAttempt` `runner.go:1062`, `PrepareEnrich` `enrich.go:214`; impls `SQLStore` `store.go:105`, `fakeStore` `runner_test.go:248`, `recordingStore` `record_manual_test.go:137` (`//go:build manual`) | none |
| `Runner.visionAttempt` | `indexRange` `runner.go:1016` (`--file runner.go`) | none |
| `Runner.PrepareEnrich` | `runEnrich` `enrich_test.go:247`, `TestPrepareEnrichNamesTheVerdictsVisionGeneration` `vision_generation_test.go:133`, the enrichment handler | none |
| `ForkProfileDAO.SetVisionSettings` | `SQLStore.RecordVisionSettings` `store.go:106`, importer `importer.go:660`, tests | none (after S4 the store no longer calls it) |
| `Ingestor.settleMessage` | `executeTaskWithHeartbeat` `:862`; 4 tests in `execute_task_ack_test.go` | none |
| `Ingestor.markTerminalProgress` | `runTask` `:921, :957, :966` | none |
| `pendingEnrichment` / `pendingCompileEvents` | set/clear/take sites `fork_enrichment.go:30,51-73`, `ingestion_service.go:224-225,1360-1382`, `runTask :945-946, :983` | none |

`IngestionTaskService` already carries `kbDAO` (`ingestion_task_service.go:127`), so S2 adds no field.

## Baseline (before any edit)

`flock …/.unit.lock env GO_LAB_BUILD=…/build-u2adm LAB_RUNTIME_VISION=… bash docker/go-lab-test.sh ./internal/<pkg>/`:

| Package | Result |
|---|---|
| `internal/ingestion/forkrun` | `ok` 26.3 s |
| `internal/ingestion/service` | `ok` 9.9 s |
| `internal/service` | `ok` 10.8 s |
| `internal/dao` | `ok` 2.4 s |
| `internal/ingestion/forkindex` | `ok` 0.7 s |

MySQL tier compile baseline (`go-lab-mysql-it.sh -run '^$' ./internal/<pkg>/`): `internal/service` `ok [no tests to
run]`, `internal/dao` `ok [no tests to run]`; both runs exit 1 on `deepdoc/native` (missing testdata, unrelated), and
both removed their database and user.

## S1: the purge covers the ledger's and the enrichment rows' generations (C1)

### What changed

- `forkrun/purge.go`: new `documentVisionGenerations(ctx, db, docID, current)`: the current generation, then every
  other distinct `vision_generation` of the document's `task` rows with `task_type IN ('', EnrichmentTaskType)`,
  ascending (`SELECT DISTINCT vision_generation … ORDER BY vision_generation`). `purgeDocumentAt` reads it first inside
  the vision branch (before the image reads, so before `BumpPurgeTokenUnderFence`), reads image ids at each generation,
  and deletes points at each generation after the text delete. A failed read returns before any change. No vision
  store: no read, as before (`TestPurgeDocumentWithoutVisionReadsNoGeneration` unchanged and green). `Purger` interface
  and `PurgeDocument`'s signature unchanged; the ledger-last delete order (`purge.go` end) unchanged.
- New pins `forkrun/purge_generations_test.go`.

**Deviation (test fixture, reason C1):** `TestPurgeDocumentReadsTheGenerationOnce` (`vision_lifecycle_generation_test.go`)
seeds the dataset at 17 while the shared fixture's ledger row `range-1` is at the column default 0. Its assertion "both
vision calls at [17]" is exactly what C1 changes (the ledger's 0 is now purged too). The test now stamps `range-1` at
17, so it keeps its own claim (one current-generation read, a bump after the read not seen); the new purge set is
pinned by P1-P4, P33, P34. Its assertions are unchanged.

### Shape table (S1 cells) and pins

| Cell | Input shape | Pin |
|---|---|---|
| P1 | ledger g0, dataset g1, images per generation | `TestPurgeCoversTheLedgersGeneration` |
| P2 | ledger (two rows) g1 = dataset g1 | `TestPurgeAtOneGenerationCallsOnce` |
| P3 | no ledger row; a purge-open row at g3; dataset g1 | `TestPurgeWithoutALedgerUsesTheCurrentGeneration` |
| P4 | ledger g0 whose collection is absent (real `qdrant.Client`, httptest: 404 on any non-exists request to it) | `TestPurgeSkipsAnAbsentLedgerGenerationCollection` |
| P33 | the generations read fails (fault only on the `DISTINCT vision_generation` statement of `task`) | `TestPurgeGenerationReadFailureChangesNothing` |
| P34 | enrichment row g5, ledger g0, dataset g1; another document's rows at g7/g8 | `TestPurgeCoversTheEnrichmentRowsGeneration` |

### Mutants (each a read-only overlay; run against the six pins plus `TestPurgeDocumentReadsTheGenerationOnce`)

| # | Mutant | Killed by |
|---|---|---|
| s1_m1 | ledger generations never appended (current only) | P1, P34, P4 |
| s1_m2 | `EnrichmentTaskType` dropped from the read's filter | P34 |
| s1_m3 | no `at != current` dedup | P2, `ReadsTheGenerationOnce` |
| s1_m4 | the read's `task_type` filter removed (purge-open row names g3) | P3 |
| s1_m5 | the read moved after `BumpPurgeTokenUnderFence` | all seven (P33 by the moved token) |
| s1_m6 | the read's error ignored | P33 |
| s1_m7 | points deleted at the current generation only | P1, P34, P4 |
| s1_m8 | `vision_lifecycle.go` `DeleteVisionDocumentPoints`: the `if exists` skip removed | P4 |
| s1_m9 | `vision_lifecycle.go` `VisionDocumentImageIDs`: the `!exists` skip removed | P4 |

All nine killed; none survived. (s1_m7 and s1_m8 first failed to compile on an unused variable; rebuilt as
`generation+0*at` and `exists || true` and re-run.)

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -run TestPurge ./internal/ingestion/forkrun/` | `ok` |
| `go-lab-test.sh -v -run '<the seven tests>' ./internal/ingestion/forkrun/` | `ok`, seven `--- PASS` |
| `go-lab-test.sh ./internal/ingestion/forkrun/` | `ok` 26.1 s |
| `go-lab-test.sh ./internal/ingestion/service/` | `ok` 10.2 s |
| nine mutant runs (`BUILDER_EXTRA` read-only overlay) | each `FAIL` as tabled |

Commit: `10f451c0d`.

## S2: the DONE gate in the task service (§3.2), L18 text

### What changed

- `dao/kb.go`: `KnowledgebaseDAO.VisionGenerationForShare(ctx, db, id) (int32, found bool, error)`:
  `SELECT vision_generation FROM knowledgebase WHERE id = ? LIMIT 1 FOR SHARE` through `clause.Locking{Strength:
  "SHARE"}`, filtered on the id alone (not `GetByID`, which adds `status`).
- `service/ingestion_task_service.go`: `ErrVisionGenerationChanged` and `MarkCompletedIfGeneration(ctx, taskID,
  stamp)` as §3.2 steps 0-5: nil-database guard; one `dao.DB` transaction: `GetByIDForUpdate` (not found →
  `common.ErrTaskNotFound`); COMPLETED/STOPPED/FAILED → nil, nothing read further; any status but RUNNING →
  `InvalidTaskTransitionError{From: locked}`; RUNNING → the FOR SHARE read of the locked row's `DatasetID`; no row or
  a different generation → `ErrVisionGenerationChanged` wrapped with `%w` (task, dataset, both generations in the
  text); equal → `UpdateStatusIfCurrent(RUNNING → COMPLETED)` in the transaction; `false` → `TaskStatusConflictError`
  (C5, unpinned); "completed" emitted after the commit with the locked row. Lock and read errors are returned as the
  driver reported them.
- `docs/develop/go_lab_rebase_prompt.md` L18 writer list: "the DONE gate (`MarkCompletedIfGeneration`: the ingestion
  task `FOR UPDATE`, then the knowledgebase row `FOR SHARE`; P-RC267 U9)".
- New pins `service/ingestion_task_gate_test.go` (unit) and `service/ingestion_task_gate_mysql_integration_test.go`
  (`//go:build integration`; the first MySQL test file of `internal/service`).

**Pin adjustment found by mutation:** P7 first used stamp 4 with the dataset row deleted. The mutant that ignores
`!found` survived that shape, because the zero value 0 differs from 4. P7 now stamps 0, so only the found check
refuses.

**P12 hygiene:** the first mutant runs showed a gate goroutine of a failed cell outliving its test and panicking the
next one on the restored nil `dao.DB`. `runGate` now registers a cleanup that waits (≤ 60 s) for its goroutine, and
that cleanup runs before `gateMySQL`'s restore (LIFO). Every wait is bounded: lock-wait detection 20 s
(`mysqltest.AwaitLockWait`), gate results 10-30 s, the pause 45 s (under `innodb_lock_wait_timeout` 50 s), the
release closed by `defer` on every path.

### Shape table (S2 cells) and pins

| Cell | Input shape | Pin |
|---|---|---|
| P5 | RUNNING, stamp = dataset generation 4 | `TestGateCompletesAtTheRunsGeneration` (the spy reads the task status on a fresh `dao.DB` read with a 2 s bound when the event arrives: COMPLETED) |
| P6 | RUNNING, stamp 3, dataset 4 | `TestGateRefusesAnotherGenerationOrNoDataset/generation_bumped` |
| P7 | RUNNING, dataset row deleted, stamp 0 | `…/dataset_row_absent` |
| P8 | COMPLETED, STOPPED, FAILED (subtests) | `TestGateLeavesATerminalTask` (no write, no event, 0 knowledgebase reads by a query callback) |
| P9 | STOPPING, CREATED, SCHEDULED (subtests) | `TestGateRefusesANonRunningTask` |
| P10 | task id absent | `TestGateWithoutTheTaskRow` |
| P11 | lock order + MySQL-dialect SQL | `TestGateLockOrder` (`locktest.AssertFirstTouches([ingestion_task, knowledgebase])`; DryRun on `gorm.io/driver/mysql`: `SELECT * FROM `ingestion_task` WHERE id = ? LIMIT ? FOR UPDATE`, `SELECT `vision_generation` FROM `knowledgebase` WHERE id = ? LIMIT ? FOR SHARE`) |
| P12(a) | route-shaped tx holds kb X, gate waits, route bumps and commits | `TestGateWaitsForARouteAndSeesItsBumpOnMySQL` |
| P12(b) | tx holds task X, gate waits, tx then takes kb X and commits | `TestGateQueuesBehindTheTaskRowWithoutADeadlockOnMySQL` |
| P12(c) | gate 1 paused after its kb read (callback on `tx.Statement.Table == "knowledgebase"` and a context marker), gate 2 on another task of the dataset | `TestGatesOfOneDatasetShareTheKnowledgebaseRowOnMySQL` |
| P35 | `dao.DB == nil` | `TestGateToleratesANilDatabase` |
| §9 | EXPLAIN of both reads, row present and absent | `TestGateReadsExplainOnMySQL` |

### EXPLAIN (§9 binding; migrated throwaway database `goit_20261207120444_574992`, lab MySQL 8.4.5)

| Statement | Row | EXPLAIN |
|---|---|---|
| `SELECT * FROM ingestion_task WHERE id = ? LIMIT ? FOR UPDATE` | present | `type=const possible_keys=PRIMARY key=PRIMARY key_len=130 ref=const rows=1 filtered=100` |
| same | absent | `Extra=no matching row in const table` |
| `SELECT vision_generation FROM knowledgebase WHERE id = ? LIMIT ? FOR SHARE` | present | `type=const possible_keys=PRIMARY key=PRIMARY key_len=130 ref=const rows=1 filtered=100` |
| same | absent | `Extra=no matching row in const table` |

The same as §9's substitute-column plans; the real column changes nothing.

### Mutants

| # | Mutant (file) | Killed by |
|---|---|---|
| s2_m1 | "completed" emitted inside the transaction, not after the commit (service) | P5 |
| s2_m2 | the generation compare removed | P6 |
| s2_m3 | `!found` ignored | P7 (after the stamp-0 adjustment) |
| s2_m4 | the terminal case removed | P8 |
| s2_m5 | the kb read moved before the status switch | P8, P9 |
| s2_m6 | an unlocked task peek and the kb FOR SHARE taken before the task row FOR UPDATE | P8, P9, P10, P11; on MySQL P12(b) (`Error 1213 (40001): Deadlock found`) |
| s2_m7 | the kb read without a locking clause (`dao/kb.go`) | P11; on MySQL P12(a) ("the gate never waited on the route's lock") |
| s2_m8 | the kb read `FOR UPDATE` (`dao/kb.go`) | P11; on MySQL P12(c) ("gate 2 did not complete while gate 1 held…") |
| s2_m9 | the not-found mapping removed | P10 |
| s2_m10 | the nil-database guard removed | P35 (panic) |
| s2_m11 | the non-RUNNING default returns nil | P9 |

All eleven killed; none survived. s2_m7 first failed to compile (the `clause` import unused); it was rebuilt keeping
the import, and re-run.

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run TestGate ./internal/service/` | first run `FAIL` (P11's expected text had `LIMIT 1`; the MySQL dialect binds `LIMIT ?`; expectation fixed), then `ok` |
| `go-lab-mysql-it.sh -v -run TestGate ./internal/service/` (db `goit_20261207120444_574992`) | `ok ragflow/internal/service 0.679s`; removed database and user |
| same with `-run MySQL` after the goroutine wait (final pins) | `ok ragflow/internal/service 0.489s`; removed |
| 11 unit mutant runs; 3 MySQL mutant runs (`s2_m6/7/8`) | each `FAIL` as tabled; each MySQL run removed its database and user |
| `go-lab-test.sh ./internal/service/` | `ok` 11.2 s |
| `go-lab-test.sh ./internal/dao/` | `ok` 2.3 s |
| `go-lab-test.sh ./internal/ingestion/service/` | `ok` 10.6 s |
