# Fork predicate — code review r1 (astra)

Reviewer: codex gpt-6-astra (profile: default)
Scope: `git -C /home/jo/rf/ragflow_go-forkpred diff cc4482158...d5fba1e7a -- internal/ cmd/` (55 files, +1930/-96).
The branch moved to `567ed202f` during the review. That commit changes only two MySQL integration tests
(`fork_apply_mysql_integration_test.go`, `lock_order_mysql_integration_test.go`), so it is in the brief's allowed
envelope. It was not reviewed.
Read-only review. Codex left the tree untouched (`git status --short` shows only the untracked `.codegraph/` and `.serena/`).
The Codex raw output is at /tmp/ragflow-go-codex-review-forkpred.out. The coordinating Claude agent checked every
claim below against the source.

## Impact checked

CodeGraph CLI (index present in the worktree) for impact, callers and callees. Serena find_referencing_symbols was
used for the stored guard function values. Grep was used for table-name literals only.

| Symbols | Tool | Callers / readers / writers reached |
|---|---|---|
| `forkmode.Init/Enabled/Set`, `initForkMode` | CodeGraph | `main` sets the signal from `Config.DocEngineType()`. Predicates, settings routes, lifecycle guards and sweep starters read it. Only tests call `Set`. |
| `checkForkMode`, `dao.CheckForkProfiles` | CodeGraph | `main` runs it after `InitDB` and before `checkDatabaseVersion`, the engine, Kvrocks, MQ and `StartServer`, for api, ingestor, admin and syncer. On-mode does no read. |
| `forkprofile.Scope` | CodeGraph | agent `retrieval_nlp` Search, chunk `RetrievalTest`, dataset `SearchDatasets`, Dify `classifyForkScope` |
| `forkprofile.Of` | CodeGraph | `forkProfileOf` (ingestor dispatch + `leaseForkRun`), `hasForkProfile`, `GuardForkDocuments`, `deleteDataset` |
| `forkprofile.Config` | CodeGraph | `GetDataset`, `applyParserConfigRoute`, `refuseForkMetadataConfig` |
| `forkprofile.Any` / `ForkDocumentConfigs` | CodeGraph | document list (`handler/document.go:1349`) and PATCH response (`:1801`) |
| `forkprofile.Guard` (stored `forkGuard`) | CodeGraph + Serena | `chat_pipeline.go:77` (AsyncChat, and ChatbotCompletion via `s.pipeline.forkGuard`), `chat_channel.go:54`, `nlp/retrieval.go:52`, `agent/tool/dataset_navigation.go:102`, `document_dataset_update.go:253` |
| `insertDocumentTx`, `insertLinkedDocument`, `linkDatasetFile` (unit 5) | CodeGraph | upload, sync, ordinary inserts and link copies. The `SnapshotDocumentConfig` call and the source `GetDocumentConfig` read are gated. The link mapping stays in the transaction. |
| `MoveFiles`/`moveIntoFolder` (`file_folder.go:726`), `deleteSingleFile`/`deleteFolderRecursive` (`file_delete.go:101,196`), `CreateCommit` (RC-153 unit 3) | CodeGraph | Every path goes through `GuardDocumentsByID`, which is gated at its entry (`purge.go:467`). The commit path reads `File`/`FileCommitItem` and no fork table. |
| `GuardForkDocuments` | CodeGraph | `document_crud.go:292,357`, `document_parse.go:436`, `crud.go:527`, `connector.go:1300`, `fork_document_update.go:298`. Each one reads the profile through `forkprofile.Of`. |
| `deleteDocRecordWithCounters`, `deleteDataset`, `RebuildConnector`, `IngestionTaskDAO.Delete`, admin `guardForkDocuments`/`deleteDatabaseRows` | CodeGraph | The fork-row deletes and `MarkVisualGraphDue` are gated on the caller's `tx`. The upstream statements around them are unchanged. |
| `ForkSettingsMode` (dataset, document), `CreateForkDataset`, `UpdateForkDataset`, `UpdateForkDocument` → `forkDocumentConfig` | CodeGraph | These are entered only behind `ForkSettingsMode`, which is now `forkmode.Enabled()`. |
| `checkForkDocumentRow`, `checkForkKB`, `applyForkKB`, `applyForkVisionToggle` | CodeGraph | Reached only after a guarded positive profile check, or they are gated at entry. |
| `engineVision`, `forkVisionStoreOf` | CodeGraph | Gated, so the vision store is nil when mode is off. |
| `startForkSweeps`, `startForkPurgeSweep`, `startForkVisualGraphSweep`, `startForkEnrichmentMarkers` | CodeGraph | `Ingestor.start`. Purge and VG are gated. The enrichment-marker sweep reads `task` only (design §2 exclusion) and stays ungated. |
| `runRepairLinkedFiles` → `RepairLinkedFiles`, `runForkAbstain`, labdata import/export | CodeGraph + source | Repair touches no fork table. Abstain is a fork-owned command (`forkeval/abstain/wire.go` reads profile and doc config directly). Labdata runs offline with mode unset, which means on. |

## Findings

None is a defect. Codex reported no verified defects. The coordinator's own pass agrees. Four observations follow for the record.

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| O1 | sweep start order | PASS | The visual-graph sweep now starts before the enrichment markers. Each starter only does `forkSweepWg.Add(1)` and launches an independent goroutine, so launch order carried no ordering guarantee before and carries none now. Fork-mode behaviour is unchanged. | `ingestion_service.go:292-293`, `fork_document.go:314-321`, `fork_visual_graph.go:103-108`, `fork_enrichment.go:223-229` | none |
| O2 | unset mode / ForkSettingsMode | PASS (informational) | `ForkSettingsMode` used to return false when `docEngine` was nil or not Qdrant. It now returns true when the mode is unset. Production always calls `Init` before `InitDB` (`ragflow_server.go:670`), and `Init` derives the mode from the same `DocEngineType()` that `engine.InitDocEngine` uses (`engine/global.go:55`). The two answers therefore agree in every server mode. Only unit tests run with mode unset, and the branch adjusts them (`create_test.go`, `list_test.go`, `fork_routes_test.go`, ...). | `fork_routes.go:42`, `fork_document_update.go:33`, `forkmode.go:43-45` | none |
| O3 | abstain / repair entry points | PASS (informational) | `checkForkMode` skips `--fork-abstain` and `--repair-linked-files`. Repair reads no fork table. Abstain is a fork-owned offline command that reads the fork tables ungated, and it should keep doing so. Neither one serves upstream requests. | `cmd/fork_mode.go:21-26`, `internal/forkeval/abstain/wire.go:46,84`, `internal/service/document/linked_file_repair.go` (no fork reads) | none |
| O4 | startup check precondition | PASS | `CheckForkProfiles` counts `fork_dataset_profile`. The table always exists because `autoMigrateRuntimeModels` creates the fork tables in every non-migrate start (`database.go:612-614`), so an off-mode start over a fresh DB does not fail on a missing table. Exactness of the "none" answer still rests on design preconditions P1 and P2 (one effective engine per stack; import, rollback and restore run with the app stopped). These are documented and not enforced. | `dao/fork_profile.go:414-430`, `dao/database.go:612` | runbook only |

## Narrow questions — answers

1. **Completeness.** With fork mode off, no upstream request path reads or writes `fork_dataset_profile`,
   `fork_document_config` or `fork_object_inventory`. The unit-5 paths are gated: `insertDocumentTx` at
   `document_crud.go:438`, `linkDatasetFile` at `file2document.go:382`, and the fork create/update routes behind
   `ForkSettingsMode`. The RC-153 unit 3 file move and delete paths are gated through `GuardDocumentsByID`. The
   remaining direct `NewForkProfileDAO()` calls are inside fork-only bodies: `fork_routes.go`,
   `fork_vision_settings.go`, `fork_apply_parser_config.go`, `fork_document_update.go` and forkrun internals. Each of
   these is entered only after a gated check. The enrichment-marker sweep reads `task` only.
2. **Fail-closed.** `Enabled()` returns true for an unset mode. `initForkMode` runs before `dao.InitDB`, and
   `checkForkMode` runs after it, before the engine, cache, MQ and `StartServer`, so no request can be served
   first. `--migrate` returns before the check, which is intended: migrations and backfills keep their direct
   access. Repair and abstain are covered under O3. Labdata and tests run with mode unset, which means on, so they
   keep the earlier reads.
3. **Fork mode on.** Every gate wraps the original call unchanged: same query, same `tx`, same position in the L18
   lock order, same error text. O1 covers the sweep reorder, which has no effect.

## Tests touched

The branch adds a `forkmode_off_test.go` to each gated package. `forkmodetest.ForbidForkTables` covers all four
fork tables. `cmd/fork_mode_test.go` and `fork_mode_wiring_test.go` test the startup wiring. Existing tests are
adapted to pin the mode explicitly. This review did not run any of them. The coordinator observed 168 ok, 42
mutants killed and MySQL integration ok.

## Verdict

**SHIP**
