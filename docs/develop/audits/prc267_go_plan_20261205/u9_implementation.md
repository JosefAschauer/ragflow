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
