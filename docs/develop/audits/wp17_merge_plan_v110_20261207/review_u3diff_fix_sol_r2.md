# U3 fix diff review, round 2 (the cap): sol on `git diff 3e38ece76 4578af07d`

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.175.0, `-s read-only`. Every finding was re-checked at T4 by
the Claude review agent; the worktree was left at T4 (`git diff --quiet` rc 0, `git write-tree` = `4578af07d`).
Brief: `inputs/u3/u3_fix_diff_r2_brief.md`. Codex did not re-run tests, mutants or `-race`; the gates are the lead's
Phase B round 3.

## Impact checked

CodeGraph is initialised in the main checkout (pre-merge, so its line numbers are T-HEAD). `codegraph callers` ran
there, and each caller set was re-read at T4 in `/home/jo/rf/ragflow_go-wp17` (literal `git grep` only for symbols that
are new in the merge).

| Symbol | Tool | Callers / writers / readers at T4 |
|---|---|---|
| `IngestionTaskService.MarkCompletedIfGeneration` | CodeGraph callers, worktree grep | `Ingestor.completeOrSettle` (`ingestion_service.go:1225`, the only production caller); 7 unit gate tests (`internal/service/ingestion_task_gate_test.go`); `runGate` (integration tag, `ingestion_task_gate_mysql_integration_test.go`). All take `(string, error)`; tagged compile clean (Phase B r3). |
| `completeOrSettle`, `completeTask`, `settleToTerminal`, `terminalRunStatus` | CodeGraph callers | `runTask` → `completeTask` → `completeOrSettle` → `settleToTerminal`; `terminalRunStatus` is called by `completeOrSettle` (`:1227`) and `settleToTerminal` (`:1277`) only. |
| `failVisionGenerationChanged` | CodeGraph callers | `runTask` (`ingestion_service.go:1108`). |
| `DocumentService.ensureSyncDocumentPostWrite`, `syncSkipOwnsRow` | CodeGraph callers | `Upsert` equal-hash branch (`sync_document.go:98`) only; `syncSkipOwnsRow` only from `ensureSyncDocumentPostWrite` (`:442`). |
| `MergeDuplicateFolders` / `mergeDuplicateFolders` / `mergeDuplicateFoldersTx` | CodeGraph callers | `InitDatasetDocs` (`dao/file.go:554`), `initSkillsFolder` (`service/file/file_folder.go:206`), `newAFileFromDataset` via the private wrapper (`dao/file.go:627`); tests in `internal/dao`, `internal/service/file`, MySQL integration. |
| `FileDAO.newAFileFromDataset`, `FileDAO.InitDatasetDocs` | CodeGraph callers | `InitDatasetDocs` (`:566`, `:578`); `FileService.initDatasetDocs`. |
| `FileService.initSkillsFolder` | CodeGraph callers | `listFiles` (`file_folder.go`), tests `TestInitSkillsFolderMergesDuplicates`, `TestInitSkillsFolderMergesFoldersOnly`, `TestDedupAndFolderMoveSerialiseOnTheRootOnMySQL`. |
| `AsyncChat` / `onToolDelta` | CodeGraph | chat session, bot and OpenAI-compatible completion paths reach `AsyncChat`; `onToolDelta` is passed to the tool loop. |
| `ChunkService.UpdateChunk` | CodeGraph | chunk update handler via the service interface; direct service tests. |
| `lifecycleSpy.waitFailed` | worktree grep (test-only, new) | `TestMismatchFailsTheTaskOnce` only. |

## Findings

| # | UNIT | Severity | REASON | EVIDENCE | SCOPE | Status |
|---|---|---|---|---|---|---|
| 1 | F6 | Low | The R2 pin ("same hash at a moved location") kills its named mutant (file row from the unlocked row → L0), but it also passes if the skip returns early without any write, because the two inner publishes already left the file row on the current location; a regression that tightens `syncSkipOwnsRow` to require the read location on an equal hash would go unseen. | T4 `internal/service/document/sync_document_test.go:1294-1319` asserts only hash, file-row location = document location and the commit; the inner publishes write the file row at `sync_document.go:280-283`. No equal-hash moved-location cell at T3 (`sync_document_test.go:1108-1155`). | That subtest only: also assert an effect only the skip writes (e.g. name `skipped.pdf`, the skip's metadata). | VERIFIED |
| 2 | F3 | Low | The RUNNING control of `TestStampedRunRecordsThePersistedStatus` accepts a task left RUNNING, so its task-row check passes even if the stamped run recorded DONE without completing the task. | T4 `internal/ingestion/service/fork_done_gate_test.go:322,334-336` (`got != tc.before && !(RUNNING && got == COMPLETED)` passes for RUNNING). Covered elsewhere: `TestStampedRunCompletesAndPublishes` (T3 `:250-264`) requires COMPLETED. | That condition: require COMPLETED for the RUNNING cell. | VERIFIED |
| 3 | RC-602 | Low | `waitFailed(1, …)` returns on the first FAILED event, so the exact-one assertion cannot see a duplicate FAILED event that arrives later; it is bounded, mutex-synchronised and cannot pass without the event. | T4 `fork_done_gate_test.go:64-72,386-388`; async emit `internal/service/ingestion_task_service.go:223`. T3 `:298` read once synchronously, so the blind spot predates the fix. | Test only (e.g. a short settle after the first event before counting), or accept as recorded. | VERIFIED |
| 4 | D | Low | L108's S3-C2 sentence says the snapshot records CANCEL or FAIL; the snapshot labels are STOPPED and FAILED (`progressTerminalStatus`). | T4 `docs/develop/go_lab_rebase_prompt.md:4974-4975` vs `internal/ingestion/service/progress_kv.go:52-59` and the pin's expectations `fork_done_gate_test.go:319-320`. New paragraph (no T3 line). | That sentence. | VERIFIED |
| 5 | D | Low | L32's old-null clause says "the skip re-starts its parse" unconditionally; the code starts one only with `auto_parse` and no task row. | T4 `go_lab_rebase_prompt.md:2473-2475` vs `sync_document.go:464-475`; the task-row exception is already recorded at `go_lab_rebase_prompt.md:2516-2518`. Replaces T3 `:2472-2473`. | That clause (qualify: with auto_parse and no task row). | VERIFIED |
| 6 | D | Low | L108's tag citation for "`<think>`, each reasoning delta and `</think>` as separate deltas" stops before the `</think>` send. | T4 `go_lab_rebase_prompt.md:4964-4965` cites `43ee1ef65:internal/entity/models/chat_tools.go:312-319`; the `</think>` send is at `:321-327`. New paragraph. | Citation range → `:312-327`. | VERIFIED |

No Critical, High or Medium finding. No production code change is needed for any finding; none needs a lock, query or
reorder.

Pre-existing observation (not this diff, not a finding against it; SUSPECTED, for the lead's register triage): when the
stamped gate finds the task already STOPPED or FAILED, `runTask` still logs "Task completed." with the mapped status and
calls `publishPendingCompileEvent` / `publishPendingEnrichment` (`ingestion_service.go:1118-1121`). The unstamped
`settleToTerminal` path did the same at T3; F3 changes only the recorded status. Whether publishing a stopped fork run's
pending events is intended was not checked.

## Answers

1. **F3.** Yes. The one production caller (`completeOrSettle`) and all test callers, including the integration-tagged
   `runGate`, take `(string, error)`. `terminalRunStatus` is exactly T3 `settleToTerminal`'s terminal cases
   (COMPLETED→Done, STOPPED→Cancel, FAILED→Fail, default error with the same text); STOPPING stays in `settleToTerminal`
   (`ingestion_service.go:1271-1275`). `persisted` is set on both success paths (`ingestion_task_service.go:779`,
   `:808`); every error return yields `""` (`:765`, `:812`, `:815`). The transaction body differs from T3 only by those
   two assignments; lock order and permanent cases are unchanged. The unreachable conflict branch leaves `persisted`
   unset but returns an error, so it never reaches the mapping.
2. **F6.** `syncSkipOwnsRow` matches R5: a non-NULL hash qualifies iff equal; a NULL hash qualifies iff the row still
   names `existing.Location` (`stringValue` on both). The new early return unlocks (`sync_document.go:443`); every other
   path passes the single `unlock()` at `:460`. On a re-read error the `err == nil &&` guard short-circuits, all writes
   are skipped and the error returns after unlock: same as T3. Within one syncer process the re-read sees end states
   only, because `StartParseDocuments` holds the parse lock across BeforePurge, Publish and the AfterEnqueue commit
   (`document_parse.go:151-189`) and the non-auto-parse path holds it across publish+commit (`sync_document.go:301-305`).
3. **F5.** No new query, lock or reorder: the two selects gain a `type = ?` predicate on existing queries
   (`dao/file.go:543,604`); the guard checks `Type` on rows `mergeDuplicateFoldersTx` already locked
   (`file_object.go:327,333`); the skills pick filters the listing already fetched (`file_folder.go:190-197`). No caller
   relies on a non-folder keep: `InitDatasetDocs` and `newAFileFromDataset` now only list folders, and
   `initSkillsFolder` keeps `folders[0]`. RC-601 (a lone non-folder `skills` suppresses creation) remains as recorded.
4. **F1, F2, F4.** Match the plan. F1: `inThink` declared per stream (`chat_pipeline.go:1439`), removed from
   `onToolDelta`, no failover reset (R3 holds: `fullAnswer += text` at `:1485` precedes `inThink = true` at `:1488`;
   retry predicate `:1569`). F2: `markProgressTerminal(…Fail)` inside `if ok`, after `recordTerminalPipelineLog`
   (`ingestion_service.go:1147-1150`). F4: comparison by `chunkversion.ImageObjectName` on both ids; an empty new id
   maps to `""` and still removes (`chunk.go:1750-1752`).
5. **Pins.** Each pin asserts its unit's behaviour and, read against the code, kills its tabled mutant: F1 counts
   reasoning/answer/markers across separate deltas; F2 uses a miniredis KV with a seeded RUNNING snapshot and covers
   written / lease-lost / failed-write; F3 asserts run log and snapshot label apart for STOPPED/FAILED/COMPLETED/RUNNING
   (gap: finding 2); F4's first cell is the bug cell, the prefixed cell a control; F5 has a precondition that the untyped
   listing puts the file first (container) and that `Query` lists the file first (skills), both guard halves with
   children; F6 uses the observing metadata engine and a task-less fixture, so metadata and parse assertions bite
   (gap: finding 1). F7: insert-refusal message plus the prior write; S4-1 mocks search params; P2/P6 AST shapes.
6. **RC-602.** Bounded (5 s deadline checked every iteration, 5 ms sleep). Cannot pass without the event: zero events
   at timeout fail `len(failed) != 1`. Race-free: `EmitIngestLog` and `failed()` take the same mutex and `failed()`
   returns a fresh slice. Blind spot: a late duplicate (finding 3).
7. **D.** L24 (`ingestion_service.go:1777` `recoverStoppingTasks`, `:1801-1816` `finalizeStoppingTask` (ends at
   `:1815`), `ingestion_task_service.go:1753` `FinalizeStoppingTask`), L48 (`dao/file.go:664-689`, `:622-637`) and L107
   (`MarkCompletedIfGeneration` at `ingestion_task_service.go:763`) land on the named code at T4. L48's `:664-689` keeps
   T3's span shifted by one; it starts at the count's error check, four lines before the mapped branch (`:668-692`),
   but covers the transaction it names. L108's T4 anchors (`chat_pipeline.go:1439,1478,1485,1488,1569`,
   `ingestion_service.go:1149,1227,1284`, `ingestion_task_service.go:763,779,808`, the chunk.go R03/R09 re-anchors)
   land on the cited operations; its tag citation and snapshot wording are findings 6 and 4. L32 describes
   `syncSkipOwnsRow` and the one-process limit correctly apart from finding 5; L36 names the three remaining open
   scenarios; L49 matches the typed selects, the locked guard, the typed skills pick and RC-601.

## Verdict

**ACCEPT-WITH-FIXES.** Six Low findings, all test assertions (F6 R2 cell, F3 RUNNING cell, RC-602 duplicate window) and
L108/L32 wording; none touches production code or needs a lock, query or reorder. None is a regression of the merge;
findings 1-3 are pin-strength gaps, 4-6 are text in this diff.

## Lead disposition (2026-12-09)
All six findings were verified at T4 by the lead. The operator decided to fix all six before the merge. There is no
further review round (cap); the lead verified each fix. Tree T5 `848a38697`, `refs/wp17/u3-end-code-4` = `abf2cff1a`.

| # | Fix | Proof (`build-wp17/u3-work/fix/r2fix/`, `run.sh`, `run.out`) |
|---|---|---|
| 1 F6 | The R2 cell also asserts the name `skipped.pdf`, which only the skip writes (`sync_document_test.go:1319-1324`) | Mutant m1 (`if err == nil {`: every skip returns early) is red on the new cell (`name "source.pdf"`). The control, the same mutant with T4's test, is green: the blind spot is confirmed |
| 2 F3 | The RUNNING cell requires COMPLETED; the other cells require their status (`fork_done_gate_test.go:334-340`) | Mutant m2 (the gate's update replaced by `true, nil`: reports COMPLETED, writes nothing) is red (`task RUNNING; want COMPLETED`); the control is green |
| 3 RC-602 | After the first event, `waitFailed(2, 500ms)` must still return exactly one (`fork_done_gate_test.go:393-397`) | Mutant m3 (a second FAILED emit 100 ms later) is red (`want exactly one`, two events); the control is green |
| 4 D | L108 S3-C2: the run log records CANCEL or FAIL, the snapshot STOPPED or FAILED (`progressTerminalStatus`) | Text checked against `progress_kv.go:52-59` |
| 5 D | L32: the skip starts its parse only with `auto_parse` on and no ingestion task row (`sync_document.go:464-475`) | Text checked against the code |
| 6 D | L108 tag citation widened to `chat_tools.go:312-327` (it now includes the `</think>` send) | `git show 43ee1ef65:…` read |

The reviewer's out-of-diff SUSPECTED item is registered as RC-603 (C, provisional; intent not established).
