# P-RC267 U9 implementation record (2026-12-07)

Implements `u9_design.md` r2b (§3, §4, §7, §8) on `prc267/go`, from tip `c98933be5`, one commit per step S1-S4 of §7.
This record grows with each commit. Nothing was deployed. No lab data was written, the lab DB `ragflow_go` was not
migrated, no lab container was restarted, and the main checkout and production were not touched. The MySQL cells ran
through `docker/go-lab-mysql-it.sh`, which creates a throwaway database `goit_<UTC timestamp>_<pid>` (refused if it
would be named `ragflow_go`, `:23-25`, the refusal at `:25`) with its own user, and drops both on exit (`cleanup`, `:33-50`).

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
| P35 | `dao.DB == nil` | `TestGateToleratesANilDatabase`. The design's stamped `TestRunTaskToleratesNilDatabase` clause was not added in S2/S3; added in review r1 as `TestRunTaskToleratesNilDatabaseWithAStamp` (`nil_database_guard_test.go`) |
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

Commit: `fd80d5073`.

## S3: the ingestor's stamp slot, the gate call and the mismatch branch (§3.1, §3.3)

### What changed

- `ingestion_service.go`:
  - `pendingVisionStamp map[string]int32` with its own mutex, made in `NewIngestor`; `setPendingVisionStamp`,
    `takePendingVisionStamp` (read and delete; nil without an entry), `clearPendingVisionStamp`.
  - `runTask`: the `runDocumentTask` failure branch also clears the stamp. After a nil run it takes the stamp and
    calls `completeTask(ctx, id, stamp)`. On `errors.Is(err, ErrVisionGenerationChanged)` it goes to
    `failVisionGenerationChanged`. The completion-failure branch now also clears `pendingCompileEvents` (the
    pre-existing leak of enumeration §1.4).
  - `completeTask(ctx, taskID, stamp *int32)`; `completeOrSettle(ctx, taskID, stamp)`. With a stamp it calls
    `MarkCompletedIfGeneration`: a mismatch → `backoff.Permanent`; `InvalidTaskTransitionError` from CREATED or
    SCHEDULED → `backoff.Permanent` (no `settleToTerminal`); other terminal transition errors → `settleToTerminal`;
    anything else → returned (retried). Without a stamp it is `MarkCompleted`, unchanged.
  - `failVisionGenerationChanged` (§3.3): clear compile and enrichment; `forkrun.LeaseLost(ctx, err)` → false;
    `markTerminalProgress`; `markFailed` with `visionGenerationChangedMessage` ("the dataset's vision settings changed
    during this parse; re-parse"); on success the FAIL pipeline log with the same text.
  - `settleMessage`'s panic recovery clears the three slots first, inside its guarded block, before `markFailed`.
- `fork_document.go` `runForkDocument`: clears the task's stamp at its start. After `runner.Run` it refuses `out ==
  nil || out.VisionGeneration == nil` with `errNoVisionGeneration` before `createEnrichmentRow`, and sets the stamp
  right before its nil return.
- `fork_enrichment.go` `createEnrichmentRow(…, visionGeneration int32)`: the nil branch is gone (the comment of
  `errNoVisionGeneration` now names the run-level refusal).
- Tests: `complete_task_not_found_test.go` gains only the `nil` argument (P20 rule). The other four files of the
  brief call `runTask`, not `completeTask` (impact delta above), and are untouched.
  `TestCreateEnrichmentRowRefusesAnOutputWithoutAVisionGeneration` is deleted (§1: replaced by P13; see the P13 stop
  below). New pins `ingestion/service/fork_done_gate_test.go`.

Every existing test of `ingestion/service` passed unchanged behind the gate, the redelivery fixture's real fork runs
included: run before any new pin was written (`s3_pre.log`, `ok` 8.0 s).

### Stop report: P13

- UNIT: U9 S3, cell P13 ("a fork run whose `Output` has no stamp → the task FAILED with the no-generation error,
  the gate not called").
- VERDICT: not implementable as written; the refusal is implemented, its pin is not.
- REASON: the cell needs a successful `runner.Run` that returns an `Output` without `VisionGeneration`. `Run`'s only
  success return sets it (`forkrun/runner.go:468`, `out := &Output{…, VisionGeneration: &visionGeneration}`; the return at `:537`).
  `Ingestor.fork` is a concrete `*forkrun.Runner` (`ingestion_service.go`, field `fork`; `forkRunner()`
  `fork_document.go:46`), so no test can substitute a runner. Reaching the cell needs a new production seam (a runner
  interface or an extracted check function), which the design does not have.
- EVIDENCE: mutant s3_m14 (the refusal deleted) survives the full pin set (`ok`, below).
- SCOPE: a fix may add a seam to `runForkDocument` (for example `func runStamp(out *forkrun.Output) (int32, error)`
  pinned directly) or a `Runner` interface on `Ingestor.fork`. Both are design changes, so they go to the lead.
  `TestCreateEnrichmentRowRefusesAnOutputWithoutAVisionGeneration` was deleted with the nil branch it pinned, as §1
  directs, so the no-stamp refusal has no pin today.

### Shape table (S3 cells) and pins

| Cell | Input shape | Pin |
|---|---|---|
| P13 | `Output` without a stamp | **stopped** (above) |
| P14 | stamped (stand-in run), equal | `TestStampedRunCompletesAndPublishes` (COMPLETED; run log `pipeline_operation_log` DONE; terminal event "Task completed.", one compile publish on `knowledge_compile.FakeScheduler`, one enrichment publish, slots empty) |
| P14 / P15 real | real fork run (`newRedeliveryFixture`, enrichment on), dataset at 4: equal / bumped to 5 in the sidecar's index step | `TestForkRunThroughTheGate/{equal, bumped_during_the_run}` (Ack; COMPLETED + terminal event "Task completed." + 1 publish / FAILED + re-parse terminal text + 0 publishes; the run log's `operation_status` is not read here) |
| P15 | stamp 3, dataset 4 | `TestMismatchFailsTheTaskOnce` (FAILED; FAIL log and terminal event with the re-parse text; the FAILED lifecycle event's `ErrorInfo` = the text; no compile or enrichment publish) |
| P16 | same; a second gate try would find the row COMPLETED (written inside that try's transaction at its `FOR UPDATE` read) | `TestMismatchFailsTheTaskOnce` (exactly one gate read) |
| P17 | stamp 3; the lease lapses in the gate after its knowledgebase read (callback; the held context observed cancelled) | `TestMismatchAfterALostLeaseLeavesTheTask` (false; RUNNING; no terminal log; nothing published; slots empty) |
| P18 | `handleAndExecute`, stamp 3, the FAILED write refused; redelivery stamped 4 | `TestMismatchWithAFailedWriteIsRedelivered` (Nack + RUNNING + slots empty; then Ack + COMPLETED) |
| P19 | run failure / completion failure (3 failed gate reads) / mismatch / panic (`handleAndExecute`) | `TestRunSlotsAreEmptyAfterEveryEnd/*` |
| P20 | no stamp, dataset at 4 | `TestUnstampedTaskCompletesWithoutTheGate` (COMPLETED, 0 gate reads); plus `complete_task_not_found_test.go`, `run_task_test.go` unchanged and green |
| P21 | stamped, task row absent | `TestStampedCompletionOfAMissingTaskRetries` (`ErrTaskNotFound` after 3 gate reads) |
| P22 | stamp 3, ledger at 3, dataset 4, then the sweep with the real `EnginePurger` | `TestMismatchedRunIsSwept` (counts 0/0, points deleted at [4 3], ledger gone) |
| P29 | gate fails twice transiently, refuses on try 3 | `TestMismatchOnTheLastTryFailsTheTask` |
| P30 | row moved to STOPPING during the run; stamp 4 / 3; then the sweep | `TestStoppingRunSettlesStoppedAndIsSwept/{equal,different}` (STOPPED, Ack by status; points at [4] / [4 3]) |
| P31 | row reset to CREATED / SCHEDULED during the run | `TestUnstartedRowAtCompletionIsLeftAlone/*` (false; 1 gate read, 0 plain task reads after the run; settle Nack; row unchanged; nothing published) |
| P32 | stamp 3, document progress 1 | `TestMismatchMarksTheDocumentFailedFirst` (progress read inside the FAILED write = -1) |

**Fixture note (P17):** the ingestion fixture's SQLite database is a shared-cache in-memory one with
`MaxOpenConns(1)`. The lapse cancels the gate's transaction, and `database/sql` discards a cancelled transaction's
connection, which dropped the database ("no such table: pipeline_operation_log" on the first run). P17 now holds a
second, idle connection (`MaxOpenConns(2)`, `sqlDB.Conn`) for its duration. This is a test artifact; MySQL is
unaffected.

### Mutants (each a read-only overlay; run against the S3 pins plus `TestCompleteTaskRetriesThenReturnsNotFound` and `TestRunTask*`)

| # | Mutant | Killed by |
|---|---|---|
| s3_m1 | the mismatch not `Permanent` (retried) | P16 |
| s3_m2 | the CREATED/SCHEDULED `Permanent` arm removed | P31 (both) |
| s3_m3 | `err == ErrVisionGenerationChanged` in `runTask` (§8 P29's mutant) | P15, P29, P32, P22, real P15 |
| s3_m4 | the mismatch branch's `LeaseLost` check removed | P17 |
| s3_m5 | `markTerminalProgress` removed from the mismatch branch | P32 |
| s3_m6 | the mismatch branch's compile clear removed | P15, P17, P18, P19/mismatch |
| s3_m7 | the mismatch branch's enrichment clear removed | P15, P17, P18, P19/mismatch |
| s3_m8 | the completion-failure branch's new compile clear removed | P19/completion_failure |
| s3_m9 | the run-failure branch's stamp clear removed | P19/run_failure |
| s3_m10 | the panic recovery's three clears removed | P19/panic |
| s3_m11 | take does not delete (peek) | P14, P15, P17, P18, P19 |
| s3_m12 | take returns a zero stamp when there is none (a non-fork task gated at 0) | P20 |
| s3_m13 | `runForkDocument` sets no stamp | real P15 (`TestForkRunThroughTheGate/bumped_during_the_run`) |
| s3_m14 | `runForkDocument`'s no-stamp refusal removed | **survives** (P13 stopped) |
| s3_m15 | `runForkDocument`'s start-of-run stamp clear removed | **survives**: equivalent under every current path. A stamp is set only on the nil return, right before `runTask` takes it; the run-failure branch and the panic recovery clear it. No delivery reaches `runForkDocument` with an entry left. Kept as the design's §3.1 step 2 |
| s3_m16 | the `Permanent` arm for CREATED only (SCHEDULED dropped) | P31/SCHEDULED |
| s3_m17 | the mismatch's FAIL pipeline log removed | P15, P29, real P15 |

s3_m12 first failed to compile (`ok` unused); rebuilt with `_ = ok` and re-run.

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh ./internal/ingestion/service/` (code changed, no new pins) | `ok` 8.0 s |
| `go-lab-test.sh -v -run '<S3 pins>' ./internal/ingestion/service/` | first `FAIL`: P17 only ("no such table", fixture note above); all others `PASS` |
| `go-lab-test.sh -v -run TestMismatchAfterALostLease ./internal/ingestion/service/` | `ok` |
| `go-lab-test.sh ./internal/ingestion/service/` (final pins) | `ok` 12.8 s |
| 17 mutant runs | 15 `FAIL` as tabled; s3_m14 and s3_m15 `ok` (survivors, above) |

Commit: `f3070d7a7`.

## S4: the run's vision settings record checks its settings generation (RC-544, §4)

### What changed

- `dao/fork_profile.go`: `ErrSettingsGenerationChanged`; `ForkProfileDAO.RecordVisionSettingsAt(ctx, db, kbID,
  settingsGeneration, settings)` in its own transaction: `SELECT settings_generation … WHERE kb_id = ? LIMIT ? FOR
  UPDATE`; no row → "dataset %s has no fork profile"; a different generation → the sentinel (`%w`), nothing written;
  else the `vision_settings` UPDATE, affected rows not read. `SetVisionSettings` stays for the importer (V3); its
  comment now names that use.
- `forkrun.Store.RecordVisionSettings(ctx, kbID, settingsGeneration int64, snapshot)`. `SQLStore` calls
  `RecordVisionSettingsAt` and maps the sentinel to `forkindex.Verdict(fmt.Errorf("%w (%v)", ErrSettingsChanged, err))`.
- V1: `visionAttempt(…, visionGeneration int32, settingsGeneration int64)`; `indexRange` passes its `generation`; the
  `Record` closure passes it. V1b: `PrepareEnrich`'s `Record` passes `v.SettingsGeneration`.
- Fakes: `fakeStore` (`runner_test.go`) records the generations it is given (`recordedAt`); `recordingStore`
  (`record_manual_test.go`, `manual` tag: not compiled by the unit tier) gains the parameter only.
- `docs/develop/go_lab_rebase_prompt.md` L18 list: "the vision settings record (`RecordVisionSettingsAt`: the
  profile row only, `FOR UPDATE`, then its update; P-RC267 U9)".
- `enrichment_recovery_test.go`: `enrichmentRulesDigest` re-recorded, `enrichmentRulesVersion` not raised (deviation
  D-S4-1 below).

### Shape table (S4 cells) and pins

| Cell | Input shape | Pin |
|---|---|---|
| P23 | profile at 6: record at 6 / at 5 and 7 / dataset without a profile | `TestRecordVisionSettingsAt` (written; sentinel + row unchanged, both sides; today's text, not the sentinel) |
| P23b | the same settings recorded twice at 6 | `TestRecordVisionSettingsAtSameValue` (SQLite) and `TestRecordVisionSettingsAtSameValueOnMySQL` (MySQL); see D-S4-2 |
| P24 | the record's lock order and statement | `TestRecordVisionSettingsAtLockOrder` (`AssertFirstTouches([fork_dataset_profile])`, `AssertSequence(fork_dataset_profile)`; MySQL-dialect DryRun first statement "SELECT `settings_generation` FROM `fork_dataset_profile` WHERE kb_id = ? LIMIT ? FOR UPDATE") |
| P25 | index call, run at settings generation 5 (`CurrentGeneration` answers 5, both fences pass), profile at 6 on SQLite through the real `SQLStore`, vision collection absent → the gateway's gate calls `Record` | `TestIndexRecordAtAStaleSettingsGenerationIsASettingsChange` (`errors.Is(callErr, ErrSettingsChanged)`, a 403 `forkindex.Refusal`, not a lost lease; record unchanged) |
| P26 | the same; in `Record` the store's guarded write yields the verdict, then the tenant lease stops renewing and `Record` returns only after its request context is cancelled (the lapse kills the child, which ends the request) | `TestIndexRecordVerdictUnderALostLeaseIsTheLeaseError` (store verdict is `ErrSettingsChanged`; `callErr` is `errLeaseLost`, not `ErrSettingsChanged`, not `context.Canceled`; record unchanged) |
| P27 | `PrepareEnrich`'s `Record`, verdict at 4, a live read would answer 9 | `TestPrepareEnrichRecordsAtTheVerdictsSettingsGeneration` (store given [4]) |
| P27b | `visionAttempt`'s `Record`, run at profile generation 6, a live read would answer 9 | `TestVisionAttemptRoutes` extended (store given [6]) |
| P28 | the importer (V3) writes without a generation | existing `forkquery/labdata` importer tests (`importer_test.go:62`), `ok`; importer unchanged, so no mutant |

The S4 stop condition (P25: the verdict must reach `errors.Is(callErr, ErrSettingsChanged)` on the index path) did
not fire: P25 passed on its first run.

### EXPLAIN (MySQL tier, migrated throwaway database)

| Read | Existing row | Absent row |
|---|---|---|
| `SELECT settings_generation FROM fork_dataset_profile WHERE kb_id = ? LIMIT ? FOR UPDATE` | `type=const possible_keys=PRIMARY key=PRIMARY key_len=130 ref=const rows=1 filtered=100` | `Extra=no matching row in const table` |

### Mutants

| # | Mutant | Killed by |
|---|---|---|
| s4_m1 | the generation compare in `RecordVisionSettingsAt` disabled | P23; on the forkrun pins P25 and P26 (`s4_m1f`) |
| s4_m2 | no profile → nil | P23 |
| s4_m3 | the `FOR UPDATE` clause removed | P24 |
| s4_m4 | a `RowsAffected == 0` → "no fork profile" check added after the UPDATE | **survives** on SQLite (expected) and on MySQL (`s4_m4_it`, `ok`): D-S4-2 |
| s4_m5 | `SQLStore` returns the sentinel without `forkindex.Verdict` | P25 |
| s4_m6 | V1's closure passes 0 | P27b |
| s4_m7 | V1's closure passes a live `SettingsGeneration` read | P27b |
| s4_m8 | V1b's closure passes 0 | P27 |
| s4_m9 | V1b's closure passes a live read | P27 |
| s4_m10 | `!LeaseLost(held, callErr)` deleted at the refusal fold (`sidecar.go`) | P26 |
| s4_m11 | `indexRange` passes the vision generation as the settings generation | P27b |

### Deviations

- **D-S4-1, the enrichment rules digest (open; lead decision).**
  - `enrich.go` is one of the files `TestEnrichmentRulesDigest` hashes, so the one-line V1b change failed it.
  - The digest was re-recorded and `enrichmentRulesVersion` stays 5.
  - **Letter of the rule:** raise "if the change can change a Go code's outcome". It can: a V1b record at a stale
    settings generation used to be written, and now ends as `EnrichmentRefused` / `CodeGatewayRefused`, which is in
    `goCodes`.
  - **Purpose of the rule:** a raise re-runs once every row that failed or was refused with a Go code, which serves
    rules that let more rows pass. This change only adds a refusal, so no row that failed under 5 could pass now.
  - A raise would also edit `enrich_failure.go`, which the brief and design §4 fence.
  - Not settled here: the lead chooses between no raise (the current state) and a raise at 6 outside the fence.
- **D-S4-2: P23b stop report.**
  - UNIT: U9 S4, cell P23b ("the same value written again → nil on MySQL; a `RowsAffected == 0` mutant survives on
    SQLite only").
  - VERDICT: implemented as written and green on both tiers, but it cannot kill its design-named mutant (s4_m4
    survives on MySQL too).
  - REASON: the cell assumes MySQL reports 0 affected rows for the unchanged value.
    - `entity.BaseModel.BeforeUpdate` (`entity/base.go:103-122`) adds `update_date` and `update_time` (milliseconds)
      to every model `Update`.
    - So the second record changes the row and affects 1 row, unless both writes land in the same millisecond.
  - EVIDENCE: a throwaway overlay probe in the MySQL tier, with the worktree unchanged.
    - The model `Update` is `UPDATE fork_dataset_profile SET update_date=?, update_time=?, vision_settings=? WHERE
      kb_id = ?` and reports `rows affected 1` on each of three same-value writes.
    - A raw `UPDATE … SET vision_settings = vision_settings` reports `rows affected 0`, so the DSN has no
      `clientFoundRows`.
    - `s4_m4_it` returns `ok`.
  - SCOPE: the method needs no change: it does not read affected rows (§4 step 4), so its result does not depend on
    this.
    - To make the cell bite, a fix could pin it on a statement that skips the hook (for example
      `UpdateColumn`, which also changes what the record writes).
    - Or accept s4_m4 as equivalent outside a one-millisecond window.
    - Either is a design decision.
- **P26 observation.** P26 observes the cancellation through the gateway request's context, not through `held`
  itself, which the test cannot reach. The lapse kills the child, the child's connection closes, and the server
  cancels the request. `Record` returns the verdict only after that. s4_m10 shows that the fold is then reached
  with the refusal recorded.

### Commands

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run TestRecordVisionSettingsAt ./internal/dao/` | first `FAIL` (P24's DryRun saw no statements: `Transaction` could not begin without a server); a `dryPool` that begins itself fixed it; then `ok` |
| `go-lab-mysql-it.sh -v -run TestRecordVisionSettingsAt ./internal/dao/` | `ok ragflow/internal/dao 0.084s` (EXPLAIN above); database and user removed; `deepdoc/native` exit 1 as expected |
| `go-lab-test.sh -v -run '<S4 forkrun pins>' ./internal/ingestion/forkrun/` | `ok` (P25, P26, P27, P27b `PASS`) |
| `go-lab-test.sh ./internal/ingestion/forkrun/` | first `FAIL`: `TestEnrichmentRulesDigest` only (D-S4-1); after the re-record `ok` 26.2 s |
| `go-lab-test.sh ./internal/dao/` | `ok` 2.4 s |
| `go-lab-test.sh ./internal/ingestion/service/` | `ok` 13.7 s |
| `go-lab-test.sh ./internal/service/` | `ok` 11.0 s |
| `go-lab-test.sh ./internal/ingestion/forkindex/` | `ok` 0.7 s |
| `go-lab-test.sh ./internal/forkquery/labdata/` | `ok` 1.6 s (P28) |
| 12 unit mutant runs (11 mutants; s4_m1 run on `dao` and on `forkrun`), 1 MySQL mutant run | 10 mutants killed as tabled; s4_m4 survives (`ok` on both tiers, D-S4-2). The S4 commit message says "11 of 12 mutants killed": wrong; the count is 10 of 11 |
| `go-lab-mysql-it.sh -v -run TestProbeSameValueUpdateOnMySQL ./internal/dao/` (overlay probe, not committed) | `ok`; evidence of D-S4-2 |

## Post-S4 checks (formatting commit)

| Command | Result |
|---|---|
| grep for `RecordVisionSettings(`, `completeTask(`, `createEnrichmentRow(`, `visionAttempt(` over the tree, tagged files included | implementers and callers are only in `forkrun` (incl. `record_manual_test.go`) and `ingestion/service`; `forkindex`'s `visionAttempt` is an unrelated test helper |
| `go-lab-mysql-it.sh -run '^$' ./internal/ingestion/forkrun/` and `./internal/ingestion/service/` | `ok [no tests to run]` each (integration-tagged files compile); databases removed |
| `gofmt -l` over every `.go` file changed since `c98933be5` | 4 files listed (`record_settings_generation_test.go`, `runner_test.go`, `fork_done_gate_test.go`, `ingestion_service.go`: an alignment from S3 and long lines); `gofmt -w`, then none |
| `go-lab-test.sh ./internal/ingestion/forkrun/`, `./internal/ingestion/service/` after `gofmt` | `ok` 26.6 s, `ok` 13.4 s |
| `go-lab-test.sh -count=20 -run '<P25, P26 names>' ./internal/ingestion/forkrun/` | `ok` 1.9 s; **not evidence**: the run was not `-v`, so its RUN count is unknown, and the regex this row first quoted (`P25\|P26`) matches no test name. Superseded by review r1 (below) |
| `go-lab-test.sh -count=20 -run '<P15-P17 names>' ./internal/ingestion/service/` | `ok` 1.1 s; same caveat; superseded by review r1 |

S3's commit was gated on `ingestion/service` alone; it changed no other package. The surrounding packages
(`forkrun`, `service`, `dao`, `forkindex`, `labdata`) were run green at the S4 tip.

## Lead decisions on the open items (lead, 2026-12-07)

- **P13 (stop report): resolved with a seam.**
  - The refusal moved into `runStamp(out *forkrun.Output) (int32, error)` (`fork_enrichment.go`).
  - `runForkDocument` takes the stamp through it, before `createEnrichmentRow` and the slot.
  - Pin: `TestRunStampRefusesAnOutputWithoutAVisionGeneration` (`fork_vision_generation_test.go`). Its cells: nil output, an output without a generation, g0 and g7.
  - Mutant `m_p13` (the no-generation branch returns `0, nil`): killed (`nil output: err = <nil>`).
  - `go-lab-test.sh ./internal/ingestion/service/`: `ok` 12.5 s.
  - **Residual:** a mutant that bypasses `runStamp` in `runForkDocument` and dereferences directly is not pinned. No run-level fixture can produce an unstamped success, since `forkrun.Runner`'s only success return sets it (`runner.go:468`, returned at `:537`). The residual also covers a non-panicking bypass in `runForkDocument` (for example a zero stamp when `out.VisionGeneration` is nil), which completes the task through the gate at generation 0 instead of failing it; no pin catches it.
  - The run-level form of P13 needs a `Runner` seam. That is not taken: the lab carries no interface only for a test.
- **P23b (stop report): `s4_m4` is accepted as equivalent.**
  - `entity.BaseModel.BeforeUpdate` stamps `update_time` (ms) on every model `Update`, so a same-value write affects 1 row on MySQL too. The exception is two writes in the same millisecond.
  - `RecordVisionSettingsAt` reads no affected-row count (design §4 step 4).
  - P23b is kept as the MySQL regression pin for "the same value again → nil".
  - The design's claim that the mutant survives on SQLite only is wrong: it survives on both tiers, for the hook's reason.
- **D-S4-1: `enrichmentRulesVersion` stays 5.**
  - A raise re-runs every Go-coded failed row once. Its purpose is a rule change that could let a previously failed row pass.
  - U9 S4 only adds a refusal (a stale-generation record), so no row failed under 5 can pass now.
  - The re-recorded digest and its comment (`enrichment_recovery_test.go:93-100`) stand.
- **S4 commit message:** it says "11 of 12 mutants killed"; the correct count is 10 of 11 (S4 mutants table). Not amended.

## Review r1 (2026-12-07)

Astra (S2/S3, narrow): no findings, SHIP. Neon: SHIP WITH CHANGES. The lead verified each finding against the code.
The review records are copied in by the lead.

| Finding | Severity | Disposition |
|---|---|---|
| 1, P13 pins only `runStamp`, not the run path | Medium | Accepted as a residual (lead decision on P13, widened above to a non-panicking bypass); no `Runner` seam |
| 2, P35 lacks the stamped `runTask` case | Low | Fixed: `TestRunTaskToleratesNilDatabaseWithAStamp` |
| 3, P11 checks lock strengths only on DAO calls outside the gate | Low | Fixed: `TestGateLockOrder` records the `clause.Locking` strength per table of the gate's own statements (`ingestion_task UPDATE`, `knowledgebase SHARE`) |
| 4(1), an enrichment row's generation is overwritten in place | Low | Recorded as a residual of the W4 class, not fixed (below) |
| 4(2), no cell with a repeated non-current generation | Low | Fixed: `TestPurgeReadsARepeatedLedgerGenerationOnce` |
| 5, six record mismatches | Low | Fixed in this file: run regexes, `runner.go:468`/`:537`, `go-lab-mysql-it.sh` `:23-25`/`:33-50`, the `TestForkRunThroughTheGate` claim, `base.go:103-122`, the P35 note |

**Residual (W4 class, Neon finding 4(1)).** `rearmRow`, `Finish` (on `Requeue`) and `release` overwrite the
enrichment row's `vision_generation` in place; the row id is not keyed on the generation. If enrichment wrote group
points at an intermediate generation under a W4 tenant-lock lapse and the row was then re-armed, requeued or released
at a later generation, `documentVisionGenerations` no longer names the intermediate one and the purge misses its
points. Closing it would need the history of an enrichment row's generations, beyond U9. It joins the W4 residual
of design §3.2.

### Mutants (review r1)

| # | Mutant | Killed by |
|---|---|---|
| r1_m1 | the gate's task read `FOR SHARE` (an inline read in `MarkCompletedIfGeneration`) | P11 (`[ingestion_task SHARE knowledgebase SHARE]`) |
| r1_m2 | `VisionGenerationForShare` reads `FOR UPDATE` | P11 (`[ingestion_task UPDATE knowledgebase UPDATE]`) |
| r1_m3 | the gate's nil-database guard removed | `TestRunTaskToleratesNilDatabaseWithAStamp` (nil pointer panic) |
| r1_m4 | `Distinct()` dropped from `documentVisionGenerations` | `TestPurgeReadsARepeatedLedgerGenerationOnce`, and P33 (its fault matches the DISTINCT statement) |

### Commands (review r1)

| Command | Result |
|---|---|
| `go-lab-test.sh -v -run TestGateLockOrder ./internal/service/` | `ok`, 1 RUN |
| `go-lab-test.sh -v -run TestRunTaskToleratesNilDatabase ./internal/ingestion/service/` | `ok`, 2 RUN (unstamped and stamped) |
| `go-lab-test.sh -v -run TestPurgeReadsARepeatedLedgerGenerationOnce ./internal/ingestion/forkrun/` | `ok`, 1 RUN |
| 4 mutant runs | each `FAIL` as tabled (r1_m1 first failed to build: its anchor matched twice; re-anchored on the gate's signature) |
| `go-lab-test.sh -v -count=20 -run '^(TestIndexRecordAtAStaleSettingsGenerationIsASettingsChange\|TestIndexRecordVerdictUnderALostLeaseIsTheLeaseError)$' ./internal/ingestion/forkrun/` | `ok` 1.7 s; 40 RUN (20 each), 40 PASS, 0 FAIL |
| `go-lab-test.sh -v -count=20 -run '^(TestMismatchFailsTheTaskOnce\|TestMismatchAfterALostLeaseLeavesTheTask\|TestForkRunThroughTheGate)$' ./internal/ingestion/service/` | `ok` 2.0 s; 100 RUN (20 each, the two `TestForkRunThroughTheGate` subtests included), 0 FAIL |
| `go-lab-test.sh` on `./internal/service/`, `./internal/ingestion/service/`, `./internal/ingestion/forkrun/`, `./internal/dao/` | `ok` 11.1 s, 14.0 s, 26.5 s, 2.5 s |

## Review r2 and close (lead, 2026-12-07)

- **Neon r2** (`u9_diff_neon_r2.md`, 218 s): **SHIP**, no findings. Of the r1 findings, 4 are resolved and 2 are accepted with recorded residuals (P13 run-level bypass; W4-class enrichment-generation overwrite). Each of the three new pins kills its mutant.
- **Lead re-run at `928f65d7e`** (go-lab-test, `-v`):
  - `-count=20` of P25/P26 + the P1 dedup cell: 60 RUN / 60 PASS.
  - `-count=20` of P15/P16/P17 (`TestMismatchFailsTheTaskOnce|TestMismatchAfterALostLeaseLeavesTheTask|TestForkRunThroughTheGate`) + `TestRunTaskToleratesNilDatabaseWithAStamp`: 120 RUN / 0 FAIL.
  - Packages `service`, `dao`, `forkrun`, `ingestion/service`, `forkindex`, `forkquery/labdata`: all `ok`.
- **U9 is closed** at the review cap (Neon r1 + r2, one astra pass).
- **Not deployed.** Per PLAN D4, the deploy is U12, and the live lab schema has no `vision_generation` until U12's `--migrate`.
- **Residuals carried to U11's records:**
  - the P13 run-level bypass;
  - the W4-class enrichment-generation overwrite;
  - the §3.2 W4 residual;
  - RC-493 (decided in handover 07o).
