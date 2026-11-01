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
- Group 4 additions: `startForkPurgeSweep` (`fork_document.go:282`, its only caller `Start`) gains the enrichment sweep
  on the same ticker; the API start-up (`server/api/server.go`, after `startForkAdmission`) gains
  `startForkEnrichmentBackfill`; `forkrun.EnrichmentBackfills` follows `forkrun.Admitters` (one reader,
  `TriggerEnrichmentBackfill`).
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

Group 3.
- `enrichmentCheckpoint` (the `TaskCheckpoint` of every enrichment attempt's gateway) fails `GET|PUT /task/chunk_ids`.
  Reach: that route on an enrichment attempt only (index attempts keep `SQLTaskCheckpoint`). The fork's enrichment run
  has no caller of it (`TaskService` is not reached, design Q2 table, S3 binding sites); without the guard a
  checkpoint write of the row id would overwrite the row's verdict. It answers 500 ("checkpoint read failed"), which
  the gateway's `record` does not keep as a refusal, so a hit ends as the retryable sidecar row, not the refused one
  (pinned as such; a 403 would be a gateway change, S2's file).
- `EnrichmentRows.WriteVersion` writes only when the column differs (`IS NULL OR <> ?`). Reach: the gateway's
  `PUT /enrichment/version` (W8), its only caller; it makes rows-changed explicit on MySQL (changed rows) and sqlite
  (matched rows) alike.
- The claim's three document checks (`current`) and its `0 <= progress < 1` predicate fail a delivery, never a parse
  write; reach: the handler only.

Group 4.
- The sweep's per-row rules (`SweepRow`) write enrichment rows only (re-queue, abandon, supersede, exhaust); reach: the
  sweep pass, under each document's run lease. The selection (`SweepCandidates`) reads rows by the verdict Go wrote
  (`encoding/json`'s compact form) and every row is decoded and re-checked before a write; a 0.01 row, a published
  progress-0 row and every terminal cause other than `retryable` and `lane`/`capped` are never selected.
- The backfill (`EnrichmentBackfill.Queue`) writes through `EnrichmentRows.Create` (group 2's guard: skip on stored ==
  expected, no-op on an existing id, supersede within the generation) and `PublishUnpublished`; reach: the document
  PATCH's `TriggerEnrichmentBackfill` only, under the document's run lease. A PATCH that also resets the document holds
  that lease through its guard, so the backfill's own `HoldRunLease` answers `ErrLeaseUnavailable` and is logged (the
  reset leaves the document not DONE anyway; the new parse queues its own row).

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

### Group 3 (dispatch / claim / handler; P8–P11, P32, P33 handler half, P54, P58, P60, P62)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| H0 | `handleForkEnrichment` happy path | published row, task COMPLETED gen-1, doc progress 1, sidecar done with the gateway's stamp | row 1 with the fork's message, ack, document untouched | `service.TestForkEnrichmentRunsAPublishedRow` |
| P8 | dispatch | `fork_enrichment` wake-up for a row with `task_type ''` whose chunk_ids decodes as a verdict | ack, no run, row untouched | `service.TestForkEnrichmentSkipsANonEnrichmentRow` |
| P9 | run lease | lease held elsewhere | broker handle renewed (InProgress), no ack/nack, row untouched | `service.TestForkEnrichmentWaitsForAHeldLease` |
| P10 | claim | `pipeline_log_id` gen-2 | -1 `abandoned: reparsed`, cause abandoned, no run, ack, document untouched | `service.TestForkEnrichmentAbandonsAStaleRow/reparsed` |
| P11a | claim | ingestion task FAILED | same | `/failed` |
| P11b | claim | ingestion task STOPPED, document progress -1 (cancelled, RC-45) | same; document progress -1 and chunk_num kept; `LiveDocument` not current (the stamp route's 409, S2-pinned) | `/stopped, cancel` |
| P11c | claim | document progress 0.5 | same | `/document not done` |
| P60 | claim + run | row left at 0.01 with retry_count 1; then a further delivery | claimed and run to 1, retry_count 1, one row; the later delivery acked without a run | `service.TestForkEnrichmentResumesAClaimedRow` |
| P58 | lease gate | the run's lease context ends during the call (ingestor shutdown); sidecar returns done with stamp / lease_lost | no terminal row (0.01, no cause), nack | `service.TestForkEnrichmentLeavesALostRunForRedelivery` |
| P33h | handler + classify | lane_failed, `stopped_at_cap`, the row names a lane model, `VLMCallCap` 3 | -1, cause lane, lane {capped, 3}, retry_count 0, request cap 3 | `service.TestForkEnrichmentRecordsTheLaneAndTheRefusal/lane capped` |
| P62h | handler + classify | refusal recorded + exit `gateway_refused` | -1 `gateway refused: …`, cause refused | `/refused with an exit` |
| U | claim | a delivery that finds the row unpublished | ack, no run, row queued | `service.TestForkEnrichmentLeavesAnUnpublishedRowToTheSweep` |
| C | `ClassifyEnrichment` | 22 shapes: lease lost × (done, lease_lost, setup error); done ± stamp, other stamp, stamp on abandoned (P32); refusal × (exit, done) and exit without refusal (P62); backend + exit; deadline; `document_stale`; setup error; `ErrVLMUnresolved`; fork abandoned; lane capped / error / error after cap / unresolvable; lease_lost with the lease held; no call | the table's terminal per row | `forkrun.TestClassifyEnrichmentFollowsTheResultOrder` |
| P54 | `Runner.Enrich` request | vision_for_doc with dataset and document refs differing, lane model, cap 7; vision off lane off; lane model unresolvable | qdrant settings, vision slot with the dataset's ref (effective config), image2text slot on the stub, cap 7, gateway VLM model, inventory keys, sentinel task / no slots, cap 0 / `ErrVLMUnresolved` before any call. The design's "result `vision_written > 0`" half is the sidecar's (S3 P51), not asserted here | `forkrun.TestRunnerEnrichBuildsTheRequest` |
| F | request golden | `EnrichRequest` JSON keys | exactly `REQUEST_FIELDS` parsed from `vision_sidecar/canonical_enrich.py` (17) | `visioncanonical.TestEnrichRequestCarriesTheSidecarsFields` |
| RQ | `validEnrichRequest` | other collection, generation, foreign bucket, repeated key, nil keys, cap without lane, negative cap, chat-type lane, lane without mode | refused each; base and lane request admitted | `visioncanonical.TestEnrichRequestValidation` |
| RS | `validateEnrichResult` | done, lane (null stamp), dry run; done without stamp, stamp on abandoned, dry_run on a run, unknown outcome, bad stamp, missing stat, negative count, `stopped_at_cap` 0, extra key, other request id, 4097-rune message, done on a dry run | admitted ×3 / ErrResult ×12 | `visioncanonical.TestEnrichResultValidation` |
| FC | `ProcessError`, `FailureCode` | wrapped coded failure; bare `ErrProcess`; a plain error with the same text | Is ErrProcess, code, text kept / no code ×2 | `visioncanonical.TestFailureCodeReadsTheProcessCode` |
| S1 | `documentPointIDs` | two scroll pages; a group (`artifact_group_kind` set), a compiled product, an empty kind | text: the plain and the empty-kind points; vision: all four | `forkrun.TestDocumentPointIDsReadsTheForksMembers` |
| S2 | `ProcessSidecar.Enrich` | helper stamps through the gateway and reports done | stamp `7`, result done, no refusal, `WriteVersion` once | `forkrun.TestProcessSidecarEnrichCallsWithoutCompensation` |
| S3 | same | helper PUTs `/task/chunk_ids` of the row | not admitted, exit code reaches the call, retryable row | `forkrun.TestProcessSidecarEnrichRefusesTheCheckpoint` |
| S4 | same | an existing vision collection without / with recorded settings | `ErrVisionSettingsUnrecorded` before the call / admitted, vision points scrolled | `forkrun.TestProcessSidecarEnrichAdmitsAnExistingVisionCollection` |
| S5 | same | settings generation moved | `ErrSettingsChanged`, no stamp | `forkrun.TestProcessSidecarEnrichFencesTheSettings` |
| W8 | `WriteVersion` | NULL → 7; 7 again; another value | 1 / 0 / 1 | `forkrun.TestEnrichmentWriteVersionCountsChangedRows` |
| K | config | absent; 10; -1, `"10"`, 2.5 | 0 / 10 / start-up error | `config.TestForkSidecarEnrichmentVLMCallCap` |

### Group 4 (sweep, cap-raise rule, backfill; P7 sweep half, P33, P34, P56, P61, P62 second shape, R12)

| Cell | Code path | Input shape | Expected | Pin |
|---|---|---|---|---|
| SC | `SweepCandidates` | unpublished 0; published 0; 0.01; retryable -1; capped -1; refused, abandoned, superseded, exhausted -1; lane-error -1; done 1; unpublished abandoned -1 | the unpublished 0, retryable and capped rows only | `forkrun.TestEnrichmentSweepCandidatesSelectByVerdict` |
| P56 | `SweepRow` | unpublished, parse RUNNING on the row's generation | left (progress 0, unpublished, no message) | `forkrun.TestEnrichmentSweepRowFollowsTheRules/unpublished, parse running` |
| P7s | same | unpublished, COMPLETED / FAILED | published (one message) / -1 abandoned | `/unpublished, parse completed`, `/parse failed` |
| P34 | same | retryable at retry 0, 2, 3 | re-queued retry 1, re-queued retry 3, -1 exhausted (no message) | `/retryable, first retry`, `/third retry`, `/exhausted` |
| R1 | same | retryable on another generation | -1 abandoned, no message | `/retryable, reparsed` |
| P62s | same + ingestor | refused -1 with a raised cap; the retryable sidecar row through the ingestor's sweep | left / re-queued once with retry 1 and run to 1 | `/refused`, `service.TestForkEnrichmentSweepRequeuesUnderTheLease` |
| R2 | same | claimed 0.01 | left | `/claimed` |
| P33 | same | capped `cap_used` 3 at configured 3; lane error with configured 4 | left, no message (both) | `/capped at the configured cap`, `/lane error, cap raised` |
| P61b | same | capped `cap_used` 3, retry 2, configured 4, current generation | the same row at 0, published, retry 2, lane cleared, one message | `/capped, cap raised` |
| P61c | same | the same on generation gen-2 | -1 abandoned, no message | `/capped, cap raised, reparsed` |
| P61a,d | `Create`, `SweepRow` | a create for the capped row's (generation, version); re-published, run capped again at 4, a pass at 4 | no-op (same id, row -1, no message) / left | `forkrun.TestEnrichmentCapRaiseCannotLoop` |
| SS | `SweepRow` | retryable row, document already stamped with its version | -1 superseded, no message | `forkrun.TestEnrichmentSweepSupersedesAnEnrichedRow` |
| SL | ingestor sweep | a held run lease, then a free one | untouched / re-queued | `service.TestForkEnrichmentSweepRequeuesUnderTheLease` |
| B1 | `EnrichmentBackfill.Queue` | COMPLETED parse, plan enabled with a new version, a live row of the generation | one plan on gen-1; a new published row {gen-1, settings 5, version, lane model}, one message; the older row superseded (P55 through the backfill) | `forkrun.TestEnrichmentBackfillQueuesTheParsedDocument/queued` |
| B2 | same | parse RUNNING; enrichment off; stored version equal; plan refused | nothing (no plan for RUNNING) / nothing / nothing / `ErrNotAdmitted` | `/parse not completed`, `/enrichment off`, `/already enriched`, `/plan refused` |
| R12 | `TriggerEnrichmentBackfill` | PATCH of `artifact_enrichment_enabled` on a parsed document; PATCH of another key | `EnrichmentBackfills().Queue("doc-1")` once / no further call | `document.TestForkPatchQueuesTheEnrichmentBackfill` |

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

### Group 3: 29 mutants, 28 killed, 1 equivalent (survived)

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| G3-P8 | `DecodeEnrichmentVerdict` drops the task-type check | `TestForkEnrichmentSkipsANonEnrichmentRow` |
| G3-P9 | ack instead of renewing on a held lease | `TestForkEnrichmentWaitsForAHeldLease` |
| G3-P10 | `current` drops the generation | `TestForkEnrichmentAbandonsAStaleRow/reparsed` |
| G3-P11a | `current` drops COMPLETED | `/failed` |
| G3-P11c | `current` drops document progress 1 | `/document not done` |
| G3-P60a | claim only `progress = 0` | `TestForkEnrichmentResumesAClaimedRow` |
| G3-P60b | a non-zero progress is stale | same |
| G3-P58a | `leaseEnded := false` in the handler | **survived, equivalent**: the terminal write runs on the lease context (`rows.Finish(held, …)`), so with the lease ended it fails and the delivery is nacked exactly as the gate does; the gate in `ClassifyEnrichment` is G3-P58b |
| G3-P58b | `ClassifyEnrichment` without the lease gate | `TestClassifyEnrichmentFollowsTheResultOrder/lease lost ×3` |
| G3-P32 | `stamped` ignores the gateway's stamp | `/done without a stamp write`, `/done with another stamp` |
| G3-P62 | the refusal only when the process succeeded | `/refused, process exited`, `TestForkEnrichmentRecordsTheLaneAndTheRefusal/refused with an exit` |
| G3-L1 | `stopped_at_cap` before `errors` | `/lane error after the cap` |
| G3-L2 | the lane row without `cap_used` | `/lane capped`, `/lane model error`, `/lane bundle unresolvable` |
| G3-L3 | the configured cap sent without a lane | `TestRunnerEnrichBuildsTheRequest/vision off, lane off` |
| G3-L4 | `ErrVLMUnresolved` as a retryable setup failure | `/lane model not resolvable in Go` |
| G3-P54 | no vision slot for a vision_for_doc row | `TestRunnerEnrichBuildsTheRequest/vision on, lane on` |
| G3-P54b | the document's vision ref wins over the dataset's | same |
| G3-RF | json tag `parse_generation` renamed | `TestEnrichRequestCarriesTheSidecarsFields` |
| G3-SC | compiled products kept in `TextChunkIDs` | `TestDocumentPointIDsReadsTheForksMembers` |
| G3-CK | the attempt's checkpoint store is the index one | `TestProcessSidecarEnrichRefusesTheCheckpoint` |
| G3-VS | an unrecorded vision collection admitted | `TestProcessSidecarEnrichAdmitsAnExistingVisionCollection` |
| G3-FN | no settings fence | `TestProcessSidecarEnrichFencesTheSettings` |
| G3-WV | the stamp write unconditional (sqlite then counts matched rows) | `TestEnrichmentWriteVersionCountsChangedRows` |
| G3-EK | the envelope check refuses a null stamp | `TestEnrichResultValidation` |
| G3-PE | `ProcessError` does not unwrap to `ErrProcess` | `TestFailureCodeReadsTheProcessCode` |
| G3-RV | a cap admitted without a lane | `TestEnrichRequestValidation` |
| G3-DR | dry_run admitted on a real run | `TestEnrichResultValidation` |
| G3-CAP | a negative cap admitted | `TestForkSidecarEnrichmentVLMCallCap` |
| G3-UNP | an unpublished row claimed | `TestForkEnrichmentLeavesAnUnpublishedRowToTheSweep` |

### Group 4: 18 mutants, 18 killed

| Mutant (cell) | Edit | Killed by |
|---|---|---|
| G4-1 (SC) | selection without the progress condition | `TestEnrichmentSweepCandidatesSelectByVerdict` (the unpublished abandoned row) |
| G4-2 (SC) | any lane cause selected | same (the lane-error row) |
| G4-3 (P34) | bound `>` instead of `>=` | `TestEnrichmentSweepRowFollowsTheRules/retryable, exhausted` |
| G4-11 (P34) | no exhausted case | same |
| G4-4 (P61b) | the cap-raise re-queue increments retry_count | `/capped, cap raised` |
| G4-5 (P61d, P33) | `<=` instead of `<` | `/capped at the configured cap`, `TestEnrichmentCapRaiseCannotLoop` |
| G4-6 (P61c, R1) | no generation check in the rule | `/capped, cap raised, reparsed`, `/retryable, reparsed` |
| G4-7 (P33) | an error-lane row re-published on a cap raise | `/lane error, cap raised` |
| G4-9 (P62s) | refused rows retried | `/refused` |
| G4-10 (SS) | no stored == expected skip | `TestEnrichmentSweepSupersedesAnEnrichedRow` |
| G4-12 (SL) | the sweep runs the row without its lease | `TestForkEnrichmentSweepRequeuesUnderTheLease` |
| G4-18 (P7s, P56) | the sweep never publishes an unpublished row | `/unpublished, parse completed`, `/parse failed` |
| G4-13 (B2) | the backfill plans a parse that is not COMPLETED | `TestEnrichmentBackfillQueuesTheParsedDocument/parse not completed` |
| G4-14 (B1) | the backfill records settings generation 0 | `/queued` |
| G4-15b (B2) | the backfill ignores plan refusals | `/plan refused` (a first G4-15 deleted the check together with the only `strings` use: build failure, no test name; replaced by this mutant) |
| G4-17 (B1) | the backfill does not publish | `/queued` |
| G4-16 (R12) | the PATCH does not call the backfill | `TestForkPatchQueuesTheEnrichmentBackfill` |

Total: 6 + 11 + 29 + 18 = 64 mutants; 63 killed, 1 equivalent survivor (G3-P58a, explained above).

## Test-run summaries

- Group 1, narrow: `./internal/ingestion/forkrun/... ./internal/ingestion/forkindex/... ./internal/ingestion/service/...
  ./internal/dao/... ./internal/entity/...`: first run FAIL (`TestEnrichmentRowNeverMakesAPurgeCandidate` counted the
  seed's own task row; the pin now counts the enrichment row), re-run of `service` ok; the other four packages ok.
- Group 1, full brief list: 53 packages ok, 0 FAIL (exit 0; scratchpad `g1full.log`).
- Group 2, narrow (`forkrun`, `service`, `common`): ok. Full brief list: 53 packages ok, 0 FAIL (`g2full.log`).
- Group 3, narrow (`visioncanonical`, `forkrun`, `service`, `server/config`, `service/document`, `service/chunk`): first
  pin run FAIL ×2 (the envelope check `exactObject` refuses a null `stamp_version`, fixed with `exactKeys`; a pin read
  `from_page` through `fmt.Sprint` of a float64), then ok. `-v` run of the helper-process pins: all four ran and passed.
  Full brief list: 53 packages ok, 0 FAIL (`g3full.log`).

- Group 4, narrow (`forkrun`, `service`, `service/document`, `server/api`): ok on the first run. Full brief list after
  the group-4 mutants: 53 packages ok, 0 FAIL (`g4full.log`).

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

5. (Group 3) A stamp mismatch (outcome `done` without the gateway's stamp, or a stamp with another outcome) carries
   cause `refused`: the design names the row ("stamp mismatch", P32) but no cause; it is an inconsistency, not a
   transient, so the sweep does not retry it.
6. (Group 3) The attempt's vision settings snapshot is the dataset's recorded create-time record (`Store.VisionSettings`),
   not a plan snapshot: the row carries no plan settings, and the existing collection's record is what the gateway's
   fence compares against. The vision model ref is the effective `vision_retrieval_id` of the configs the parse
   planned with (`effectiveVisionRef`, the one key of `_effective_vision_parser_config` the slot needs: the dataset's
   value when set); the sidecar's `check_inputs` refuses a different ref by name.
7. (Group 3) `TextChunkIDs` omits the loader's `available_int = 1` condition (a superset of what the loader reads: a
   member is still a chunk of the document). It excludes group points and compiled products by payload truthiness
   (the loader's belt-and-suspenders), not by a Qdrant `must_not`.
8. (Group 3) `forkModels.Image2TextConfig` refuses every model (`errNoImage2TextResolver`): S5 writes the resolver.
   Until then every lab document whose dataset names a lane model ends `lane: unresolvable_model` before any call
   (classified from `ErrVLMUnresolved`, never retried at the same model).
9. (Group 3) Failures before the call (model resolution, inventory, scroll, tenant lock, settings fence) end the row -1
   `setup: …` with cause `retryable` (bounded by the sweep's three retries), except an unresolvable lane model (lane
   failure) and a lease that ended (no row).
10. (Group 3) `GatewayLease.renew()` is answered from the run-lease context the handler passes (`ctx.Err() == nil`); an
    ingestor shutdown therefore answers 409 too, which ends the fork's run as "lost the document lock"; Go writes no
    row (lease gate) either way.

11. (Group 4) The sweep's skip #1 (stored == expected) marks the row -1 `superseded` instead of leaving it: a left row
    would be selected on every pass forever. A retryable or capped row of a non-current generation is abandoned (P61
    (c) allows "abandoned or untouched"), for the same reason.
12. (Group 4) The sweep's re-queue publishes the wake-up before it resets the row (as deviation 1): a delivery that
    finds the row still -1 is acked as a duplicate and the next pass re-queues again.
13. (Group 4) "Batch 100 per pass" is 100 per kind (unpublished, retryable, capped), three bounded queries, so one kind
    cannot starve another. The selection matches the verdict JSON with `LIKE` on Go's compact encoding; every
    selected row is decoded and re-checked before a write.
14. (Group 4) Retry bound: three re-queues (`retry_count` 1, 2, 3); the failure after the third ends `exhausted` with a
    warning naming the document.
15. (Group 4) The API mode had no plan-capable sidecar (impact list); the backfill's "re-plan once" is served by
    `startForkEnrichmentBackfill` (`internal/server/api/fork_enrichment.go`): plan mode as a child process per
    backfill, the run's `SQLStore` and the message-queue publisher, installed as `forkrun.EnrichmentBackfills` (the
    `forkrun.Admitters` pattern). It is installed whenever `fork_sidecar.python` and `dir` are set. A plan refusal
    (e.g. `artifact_heading_prefix` switched on by the PATCH) queues nothing and is logged (`ErrNotAdmitted`).

## Open questions

None blocked a group. Open risks, with their class:

- (new, unverified at runtime) The API container must run plan mode for the backfill (Python and `vision_sidecar`
  there, as the admission pool already needs); no lab run exercised `startForkEnrichmentBackfill`.
- (new) First delivery latency: the wake-up after `completeTask` is published while the parse delivery still holds the
  document's run lease, so the first enrichment delivery always renews (P9) and the row runs on redelivery: the
  consumer's BackOff is 5 s / 15 s / 30 s / 60 s with `MaxDeliver: 16` (`internal/engine/nats/nats.go:280-286`). A
  published row whose message reaches `MaxDeliver` without a terminal row (16 lease-busy or lease-lost deliveries)
  stays at 0 or 0.01 with no message; the sweep never re-publishes a published progress-0 or 0.01 row, so it waits
  for a re-parse or a config change. Pre-existing broker policy, newly reached by this row kind (the same bound as
  the 0.01 resume of design §7).
- (new) A `lane_failed` outcome with neither `errors > 0` nor `stopped_at_cap` is classified `unresolvable_model`
  (S3's `outcome()` reports `lane_failed` for any lane-on run without a stamp, which includes a fork -1 from another
  exception caught at `task_handler.py:915`); such a row is not re-published. The lane row's message carries the
  lane counts, not the fork's progress text, so such a case is read from the sidecar log.
- (S5 hand-off) `forkModels.Image2TextConfig` refuses every model; every document with a lane model ends `lane:
  unresolvable_model` until S5's resolver lands.
- (new) `TextChunkIDs` meets the fork loader's real points first at acceptance A1 (a member the loader reads that Go
  does not list is refused for every group of the document).
- (new) The enrichment attempt's `LeaseAlive` is the run-lease context: an ingestor shutdown also answers the fork's
  `renew()` with 409 (no row either way).
- (contract question, S1/S3) The lane model ref S4 sends is the row's `VLMModel`, which S1 records as
  `artifact_enrichment_vlm_model_for_doc` (the document's override when set); S3's `_read_vlm_config` compares the
  ref with `task["kb_parser_config"]["artifact_enrichment_vlm_model"]` only (`canonical_enrich.py:58-60`). A document
  whose own config names another lane model than its dataset (or one while the dataset names none) is refused
  `vlm_model_ref` before any work: retried three times, then `exhausted`. Not changed here (neither file is S4's).
- (new) PATCH latency: `TriggerEnrichmentBackfill` runs the backfill synchronously in the PATCH request, a plan child
  reading the whole source, bounded by `PlanBudget` (170 s). The design accepted the source read per PATCH; the
  request waiting for the plan's wall time is stated here.
- (new) A document with more inventoried objects than `MaxObjects` (2048) fails `validEnrichRequest` with the bare
  `ErrRequest`: `setup`/`sidecar` rows without the cause named, three retries, then `exhausted`.
- (hardening not done) `ClassifyEnrichment` dereferences `call.Result` when a call returns neither an error nor a
  result; `ProcessSidecar.Enrich` never does (a nil result always carries an error), a fake could.
- (test gap) `startForkEnrichmentBackfill` has no zero-config start-up test (the admission start-up has one).
- (process) The group-3 shape table was written into this log after its pins existed (before the mutant run); the
  brief orders the table first.
- (equivalent mutant) G3-P58a: the handler's lease gate is shadowed by the terminal write on the lease context; the
  gate that bites is `ClassifyEnrichment`'s (G3-P58b).
