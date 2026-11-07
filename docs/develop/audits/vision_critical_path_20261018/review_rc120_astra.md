# RC-120 reset-first PATCH: narrow state-machine review (astra)

Reviewer: codex gpt-6-astra (profile: default), read-only, one pass. Findings verified against the code by the codex-code-reviewer agent.
Scope: `git diff 0e992ce42 4d1302733 -- internal/forksettings/document.go internal/service/document/fork_document_update.go` (branch fix/rc120-reset-retry).
Question: can a PATCH end with success while its config, meta_fields or rename is lost, or while its writes land on a document whose parse already started with the old settings? Is any write left before the reset, or anything a retry cannot re-plan?

## Impact checked

CodeGraph is initialised in the worktree (CLI impact/callers/callees/node/explore).
- `PlanDocumentPatch`, `orderResetsFirst`, `chunkMethodSteps`: called from route to planner to reset ordering to `configAfterWrites`.
- `DocumentPlan.Precheck`/`Execute`, `DocumentEffects`: the production implementation is `forkPatchEffects`; the tests use `docRecorder` and `orderRecorder`.
- `CheckReset` → `forkrun.GuardForkDocuments` → `HoldGuard` → `HoldRunLease` (TTL 5m, renewal every 1m, cancelled at 4m without a renewal): this runs before any write.
- `Reset` → `recheckWritten` (reads only) → `Guard.Purge` (deletes the metadata record, ledger and enrichment rows; leaves the marker task type alone) → `resetForkDocument`. The task reset comes first, then one transaction sets progress, `parser_id`, `pipeline_id` and the counters.
- `BeforeWrites` → `replaceDocumentMetadata`, then `applyDocumentRename`. `WriteParserConfig` → `UpdateDocumentConfig` (locked re-read and merge) plus `MarkEnrichmentDue` in the same transaction. Enabled → `updateDocumentStatusOnly`. All of these run on `Guard.Context`, which falls back to the request context for a nil guard.
- Readers: the ingestor's `leaseForkRun` → `LoadFromIngestionTask` and then `Runner.Run` → `DocumentConfig`, both under the same run lease. The sweep's `purgeForkDocument` re-reads eligibility under the lease. `ResolveMarker` runs under the lease and compares the revision.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High (regression) | internal/forksettings/document.go:610 (chunkMethodSteps) with internal/service/document/fork_document_update.go:423-443 (resetForkDocument commits parser_id/pipeline_id) | The reset's row transaction now commits the new `parser_id`/`pipeline_id` before BeforeWrites and WriteParserConfig. If anything after that commit fails (lost lease, a metadata or rename error, a config write error), the retry no longer plans the method reset, because `doc.ParserID == method`. The retry then takes no lease, skips the prior-parse refusal and admission, and writes the config on the request context. | Keep the purge and the task reset first, and commit the row change (parser_id, pipeline_id, progress, counters) last, after BeforeWrites and the config writes, still under the lease. Until that last commit, a retry still sees the old parser and re-plans the reset. Pin: a failure injected after the reset with `chunk_method` changed plus `parser_config`; the retry must plan StepReset and take the lease. | VERIFIED |
| 2 | Medium (pre-existing) | internal/service/document/fork_document_update.go:148-156 with internal/ingestion/forkrun/purge.go:484 | PATCH B without a reset takes no lease. If its meta_fields write lands before A's purge, A's purge deletes it, and B has already answered success. | Register entry (RC-121 class). It is not introduced by this diff. | VERIFIED (B takes the lease only through CheckReset, which needs a reset step) |
| 3 | Low (pre-existing) | document_dataset_update.go:891/916 (checkRename/applyDocumentRename) | A rename without a reset runs without the run lease, so a running ingestor can read the old name. | Register entry if it matters. Fork-equal. | SUSPECTED (codex trace, not re-read) |
| 4 | Low (pre-existing) | document.go:547, parser_config.go:390 | The reset decision comes from the planning snapshot while the write re-merges against the locked row. A PATCH B planned with no reset can write its OCR override after A's reset was admitted and the run read A's value. | Register entry. Fork-equal (the fork has the same planning snapshot). | SUSPECTED (codex trace, not re-read) |

Interleavings that cannot happen:
- The ingestor reading between a reset and its writes: it needs the same lease, which the PATCH holds until `release` runs, after enabled.
- A sweep candidate that was selected stale and then deletes A's new metadata: the sweep re-checks eligibility under the lease, and A's purge removed the rows that qualified the document.
- Lease loss: the guard cancels at 4 minutes without a renewal, before the 5-minute TTL, so a write made on the guard context cannot commit after another holder has taken the lease.
- `recheckWritten` writes nothing. The enrichment marker is written in the same transaction as the config, after the reset, and the purge does not delete it. A retry re-marks it together with the config.

## Verified clean

- No meta_fields, rename, config, enabled or marker write runs before the resets (Execute, BeforeWrites, orderResetsFirst).
- For a reset triggered by the config (an OCR or template-group change) or by `pipeline_id`, the retry re-plans the reset, because the stored config is unchanged until after the reset.
- A failure inside `resetForkDocument` before its row transaction leaves parser_id unchanged, so the retry re-plans the reset. Finding 1 needs a failure after that transaction.

## Tests touched

None; the green suites were taken from the brief, not re-run.

## Verdict

SHIP WITH FIXES (finding 1). Findings 2-4 are pre-existing and go to the production bug register, not to this fix loop.
