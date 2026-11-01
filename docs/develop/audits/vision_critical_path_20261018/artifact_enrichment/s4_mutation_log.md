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

### Group 2 (row create / supersede / publish; P4–P7, P55)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| P4 | `runForkDocument` → `createEnrichmentRow` → `runTask` → `publishPendingEnrichment` | enabled plan, expected `7`, stored NULL, settings generation 3; parse COMPLETED | one row: `artifact_enrichment`, digest `e0b3707a21cda635` (Python `xxhash.xxh64("docling_outline:7")`), pages 1e8-1e8, progress 0, retry 0, verdict {generation = pipeline_log_id, 3, `7`, vision_for_doc, published true}; one wake-up {row id, `fork_enrichment`} | `service.TestForkParseQueuesAndPublishesTheEnrichmentRow` |
| P4d | `EnrichmentDigest` | three (doc, version) pairs | the Python digests | `forkrun.TestEnrichmentDigestIsTheForks` |
| P5a | `EnrichmentRows.Create` | stored version equals expected | "" returned, no row | `forkrun.TestEnrichmentCreateSkipsAndKeepsExistingRows/stored equals expected` |
| P5b | `createEnrichmentRow` | plan with enrichment off | no row, no wake-up | `service.TestForkParseSkipsADisabledDocument` |
| P6 | `Create` on an existing id | existing row at 0, 0.01, 1, -1 (published, cause, retry 2, message) | same id returned; the row unchanged; one row | `forkrun.TestEnrichmentCreateSkipsAndKeepsExistingRows/existing *` |
| P7a | `runTask` with a failing `completeTask` | task moved out of RUNNING during the run | row created (progress 0, unpublished), no wake-up | `service.TestForkParseWhoseCompletionFailsLeavesTheRowUnpublished` |
| P7b | `PublishUnpublished` | task RUNNING / SCHEDULED on the row's generation; COMPLETED; FAILED; STOPPED; COMPLETED or RUNNING on another generation; COMPLETED with a failing broker | left / published (one message, marked) / -1 abandoned ×4 / error, unpublished; a second pass never publishes again | `forkrun.TestEnrichmentPublishFollowsTheParse` |
| P55 | `Create` + `supersede` | same generation, a new expected version, the generation's other row at 0.01, a finished row of the generation, a live row of another generation | new id and digest, progress 0, unpublished; the 0.01 row -1 `superseded`; the finished and the other generation's rows untouched; one live row of the generation | `forkrun.TestEnrichmentCreateSupersedesTheGenerationsLiveRow` |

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

### Group 2: 11 mutants, 11 killed

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| G2-1 (P4) | digest of the doc id only | `TestEnrichmentDigestIsTheForks`, `TestForkParseQueuesAndPublishesTheEnrichmentRow`, `TestEnrichmentCreateSupersedesTheGenerationsLiveRow` |
| G2-2 (P5a) | `stored != expected` skips | `TestEnrichmentCreateSkipsAndKeepsExistingRows/stored equals expected` (and every existing-row subtest) |
| G2-3 (P5b) | drop the `Enabled` check | `TestForkParseSkipsADisabledDocument` |
| G2-4 (P6) | a create over an existing id replaces it | `TestEnrichmentCreateSkipsAndKeepsExistingRows/existing queued, claimed, done, failed` |
| G2-5a (P7) | publish before `completeTask` | `TestForkParseQueuesAndPublishesTheEnrichmentRow` (the publish rule leaves a RUNNING task's row, the pending entry is consumed, no wake-up ever goes out) |
| G2-5b (P7b) | publish whatever the task's status | `TestEnrichmentPublishFollowsTheParse/RUNNING`, `/SCHEDULED` |
| G2-6 (P7b, P56's rule) | abandon any non-COMPLETED task | same two subtests |
| G2-7 (P7b) | ignore the generation | `/COMPLETED/gen-2`, `/RUNNING/gen-2` |
| G2-8 (P55) | row id without the digest | `TestEnrichmentCreateSupersedesTheGenerationsLiveRow` |
| G2-9 (P55) | supersede across generations | same |
| G2-10 (P55) | no supersede | same |

## Test-run summaries

- Group 1, narrow: `./internal/ingestion/forkrun/... ./internal/ingestion/forkindex/... ./internal/ingestion/service/...
  ./internal/dao/... ./internal/entity/...`: first run FAIL (`TestEnrichmentRowNeverMakesAPurgeCandidate` counted the
  seed's own task row; the pin now counts the enrichment row), re-run of `service` ok; the other four packages ok.
- Group 1, full brief list: 53 packages ok, 0 FAIL (exit 0; scratchpad `g1full.log`).
- Group 2, narrow (`forkrun`, `service`, `common`): ok. Full brief list: 53 packages ok, 0 FAIL (`g2full.log`).

## Design deviations

1. (Group 2) Publish order: §3.1 step 2b reads "set `published true`, publish the message". `PublishUnpublished`
   publishes the wake-up first and marks the row after: a crash between the two then leaves an unpublished row the
   sweep publishes again, where the stated order would leave a published row with no message, which nothing re-sends
   (the sweep never touches a published progress-0 row). A delivery that finds the row still unpublished leaves it to
   the sweep (group 3 claim). Under the run lease the two orders are otherwise equal: at the publish after
   `completeTask` the parse delivery still holds the document's run lease, so the handler cannot claim before the
   mark.
2. (Group 2) The parse-time create cannot meet the fork's skip #1 (stored == expected): the run start clears the
   stored version (S1, `resetDocumentForRun`). The skip is pinned on `EnrichmentRows.Create` itself (P5a); it is live
   for the backfill (group 4).
3. (Group 2) The publish after `completeTask` and the sweep share one rule (`PublishUnpublished`), which re-reads the
   ingestion task: `completeTask` returns nil also when it settled a concurrently stopped task to STOPPED
   (`completeOrSettle`), and that row is then abandoned instead of published.
4. (Group 2) A failed row create is logged by document and does not fail the parse (the fork's queueing is non-fatal,
   `document_service.py` "auto-queue failed (non-fatal)").

## Open questions
