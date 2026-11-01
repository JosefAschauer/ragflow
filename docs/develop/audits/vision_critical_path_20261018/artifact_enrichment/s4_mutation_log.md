# Slice S4 (Go handler): impact, writer reach, shape table, mutation log, deviations

Worktree `/home/jo/rf/ragflow_go-enrich`, branch `feat/lab-enrichment` (from `73b1c7d95`). Implements design r2 + the
"S4 design line" (§0 rows owned by S4, §2 Q1, Q4, Q5, Q6 cap/slot, Q8, §3, §4.1 cells P4–P12, P32–P34, P54–P56,
P58, P60–P62) in four commit groups. Test command (every run): `cd /home/jo/rf/ragflow_go-enrich &&
LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision bash docker/go-lab-test.sh <pkgs>`; mutation runs narrow
`<pkgs>` to the touched package.

Baseline before any edit (2026-11-01, the brief's package list): 53 packages `ok`, 0 `FAIL` (session scratchpad
`baseline.log`).

## Impact checked (before any edit)

CodeGraph CLI in the worktree, 2026-11-01:

- `Ingestor.handleAndExecute` (`ingestion_service.go:458`) ← `workerLoop` and 20+ tests; branches on `TaskType`
  (memory `:481`, non-ingestion ack `:497`). S4 adds one branch before the non-ingestion ack; the ingestion branch is
  untouched.
- `runForkDocument` (`fork_document.go:205`) ← `defaultRunDocumentTask:1226` only. Hook after `runner.Run`.
- `completeTask` (`:944`) ← `runTask:913` only; `publishPendingCompileEvent` (`:1306`) ← `runTask:918` only;
  `clearPendingCompileEvent` ← `runTask:878`. The enrichment publish is staged/published/cleared at the same three
  places.
- `sweepForkPurges` (`fork_document.go:321`) ← `startForkPurgeSweep:282,:290` and three tests; `forkPurgeCandidates`
  (`:303`) ← `sweepForkPurges`, `purgeForkDocument`, one test (unchanged: `t.task_type = ''`); `purgeForkDocument`
  ← `sweepForkPurges`.
- `forkrun.HoldRunLease` (`lease.go:43`) ← `HoldGuard` (`purge.go:291`), `leaseForkRun` (`fork_document.go:267`),
  `purgeForkDocument` (`:350`), one manual test. Reused unchanged by the handler, the sweep and the backfill.
- `EnginePurger.PurgeDocument` (`purge.go:65`) — interface `Purger` (`runner.go:137`). Callers (grep `\.Purge()` /
  `\.PurgeDocument(`, CodeGraph lists only tests): `runner.go:270` (rerun), `purge.go:379` (`Guard.Purge`),
  `fork_document.go:366` (sweep); `Guard.Purge` ← `admin/user_delete.go:240`, `service/connector.go:1243`,
  `document/document_dataset_update.go:365`, `document/document_parse.go:260`, `document/document_crud.go:281`,
  `document/document_crud.go:337`, `document/fork_document_update.go:385`, `dataset/crud.go:436`. Eleven callers, the
  design's §0 list re-verified. Test implementers of `Purger`: `ledgerPurger` (`service/fork_redelivery_test.go:68`,
  mirrors the `task_type = ''` delete).
- `SQLStore.Ledger` (`store.go:34`) ← `Runner.Run:265` through `Store` (`runner.go:114`); unchanged.
- `forkrun.Models` (`runner.go:142`) — implementers (grep `ChatConfig(`): `forkModels` (`service/fork_document.go`),
  `fakeModels` (`forkrun/runner_test.go`), `recordModels` (`forkrun/record_manual_test.go`, tag manual), `labModels`
  (`forkrun/vision_replay_manual_test.go`, tag manual), `batchModels` (`service/fork_admission_test.go`),
  `redeliveryModels` (`service/fork_redelivery_test.go`), `reparseModels` (`document/document_reparse_test.go`),
  `parseModels` (`chunk/chunk_reparse_test.go`). Each gains `Image2TextConfig`.
- `forkrun.Runner.Run` → `Output` (`runner.go:195`): 21 affected symbols, consumers `forkPipelineResult` and
  `TestForkRunOutlineReachesDocumentMetadata`; S4 adds fields only.
- `checkSettingsGeneration` (`sidecar.go:290`) ← `Index` only (`:184`, `:193`, `:207`); the enrichment call is its
  second caller.
- `ProcessSidecar.newGateway` (`sidecar.go:341`) ← `Index` and three tests; not changed (the enrichment gateway is
  built by its own function).
- `resetDocumentForRun` ← `PrepareValidatedRun` only (S1, unchanged here).
- `parseForkSidecarConfig` ← `doc_engine_config.go:174` and the config tests; one new key.
- `forkPatchEffects.TriggerEnrichmentBackfill` (`fork_document_update.go:465`) ← interface `DocumentEffects`
  (`forksettings/document.go:341`) ← `DocumentPlan.Execute:374`; test fake `docRecorder` (`forksettings/golden_test.go:406`).
- Publishers: the ingestor has no `TaskPublisher` today (grep `PublishTaskMessage|TaskPublisher` in
  `internal/ingestion/service`: none outside tests); the API's `DocumentService` gets one at `document.go:53-55`.
- Plan-capable sidecar outside the ingestor (grep `ProcessSidecar{` / `visioncanonical.Command{`): only
  `newForkRunner` (`service/fork_document.go:88`). The API builds none (see group 4).
- Boundary code readers (grep `ErrProcess` outside `visioncanonical`): none; the S3 log's "as the TOC path does" has no
  Go reader to copy, so S4 adds one (`visioncanonical.FailureCode`).

## Writer reach of the new guards

Group 1. The widened ledger delete and the decisions delete in `EnginePurger.PurgeDocument` (one transaction, after
every other purge step) are not a refusal; they widen what one write removes. Reach: all eleven `PurgeDocument`
callers of "Impact checked" (rerun, sweep, the eight `Guard.Purge` sites, admin user delete through its guard). Each is
a purge of the whole document's output, so removing its follow-up rows with it is in scope; none is excluded. The
direct `removeIDs` deletes of `admin/user_delete.go:788-797` (inventory and document configs by `kb_id`/`doc_id`) are
not extended to the decisions table: every document of the user reaches `forkGuard.Purge()` first (`:240`), which
deletes its decisions; a decisions row exists only for a fork document. The whole-row task deletes
(`document_crud.go:352`, `user_delete.go:695`, `dataset/crud.go:496`, `dao/connector.go:330`, `dao/task.go:99`) already
drop every task row of the document. The readers that select a document for purge (`forkPurgeCandidates`) or a prior
run (`SQLStore.Ledger`) keep `task_type = ''`.

## Shape table (input shape × code path; one pin per cell)

### Group 1 (decisions table, purge widening; P12)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| P12a | `forkPurgeCandidates`, `sweepForkPurges` | a -1 enrichment row on a COMPLETED fork document; the only ledger row (enrichment, -1) of a STOPPED fork document | no candidate; no purge; counts, progress and the row unchanged | `service.TestEnrichmentRowNeverMakesAPurgeCandidate` |
| P12b | `SQLStore.Ledger` | a document with a range row, an enrichment row and a foreign-kind row | the range row only | `forkrun.TestEnrichmentRowsStayOutOfTheLedgerAndGoWithThePurge` |
| P12c | `EnginePurger.PurgeDocument` | doc-1 and doc-2 each with range/enrichment rows and a decision; purge doc-1 | doc-1's range, enrichment and decision rows gone; doc-2's rows and the foreign kind kept | same |
| D1 | `SQLDecisionStore.Get/Put` | miss; abstain (ids nil); overwrite with merge [a b]; another document's field | not found / ids nil / merge [a b], model updated, one row / not found | `forkindex.TestSQLDecisionStoreKeepsTheForksShape` |

## Mutation log

Driver: session scratchpad `mut/mutate.py` + `mut/g<N>.json` (one exact-string mutant at a time, overlaid read-only
on the worktree path with `BUILDER_EXTRA="--mount type=bind,src=<mutant>,dst=/src/<file>,readonly"`, the touched
package run in full). The first group-1 pass reported every mutant SURVIVED: the driver did not pass `env=` to the
subprocess, so no overlay reached the builder (checked by hand: G1-3 under the overlay fails the pin). Fixed and re-run;
the table is the second pass.

### Group 1: 6 mutants, 6 killed

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| G1-1 (P12a) | `forkPurgeCandidates` drops `t.task_type = ''` (any task type) | `TestEnrichmentRowNeverMakesAPurgeCandidate` |
| G1-2 (P12b) | `SQLStore.Ledger` drops `task_type = ''` | `TestEnrichmentRowsStayOutOfTheLedgerAndGoWithThePurge` |
| G1-3 (P12c) | purge delete narrowed back to `task_type IN ('')` | same |
| G1-4b (P12c) | decisions delete scoped to another document id | same |
| G1-5 (D1) | `Put` writes `ids_json` for a nil list (JSON `null`) | `TestSQLDecisionStoreKeepsTheForksShape` |
| G1-6 (D1) | `Put` does nothing on conflict (no overwrite) | same |

## Test-run summaries

- Group 1, narrow: `./internal/ingestion/forkrun/... ./internal/ingestion/forkindex/... ./internal/ingestion/service/...
  ./internal/dao/... ./internal/entity/...`: first run FAIL (`TestEnrichmentRowNeverMakesAPurgeCandidate` counted the
  seed's own task row; the pin now counts the enrichment row), re-run of `service` ok; the other four packages ok.
- Group 1, full brief list: 53 packages ok, 0 FAIL (exit 0; scratchpad `g1full.log`).

## Design deviations

## Open questions
