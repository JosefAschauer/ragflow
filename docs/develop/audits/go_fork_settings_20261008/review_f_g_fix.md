# Review — Gate F slice F-g fix round (review_f_g findings 1-3), uncommitted diff (2026-10-11)

Reviewer: codex gpt-6.1-sol (profile: default)

Findings verified and re-graded in-model. Scope: working-tree diff `fg2.diff` (fix round of `f_g_report.md`, section
"Fix round"). Codex ran `-s read-only`; `git status --short` unchanged afterwards. Codex raw output: scratchpad
`codex-fg2/codex.out`. Targeted pins re-run by the reviewer in the pinned builder (`builder-test.sh
./internal/service/document/... ./internal/ingestion/forkrun/... ./internal/forksettings/... -run
'TestForkPatch|TestForkReset|TestClear|TestStartParse|TestForkReparse|TestAdmitDocumentAs|TestPlanConfig'`): all `ok`
(scratchpad `codex-fg2/tests.log`).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (narrow window) | `internal/service/ingestion_task_service.go:366-371` via `internal/service/document/document_parse.go:338` | `SupersedeUnstartedTask` cancels the log named by `transition`'s snapshot (`GetTask` at :568, taken before `UpdateStatusIfCurrent` at :579), not the log bound to the row it actually stops. Interleaving: a retry moves the task FAILED/STOPPED → CREATED (:615); the reset loop reads CREATED; `transition` snapshots the row (old or nil `pipeline_log_id`); the retry runs `ClearPipelineLogID` and `ensureRunIdentity` (row `FOR UPDATE`, status CREATED is non-terminal → new numbered UNSTART log bound, :800-838) and commits; the reset's conditional CREATED → STOPPED then succeeds and `advanceOpenLog` advances the stale id (no-op) or warns on nil (:864). Next round reads STOPPED and deletes the row; the new log stays UNSTART for good, and the retry's `markScheduledAfterPublish` returns the STOPPED task as success (:700-702). The outcome finding 1 targeted, on a two-statement window instead of the Redis-purge window. It lives in `SupersedeUnstartedTask` (the old clear path had it too), not in the loop; it falsifies the "never deleted with its run log left open" claim (`f_g_report.md` race row, `resetForkDocument` doc comment, L31). `TestForkPatchResetSupersedesATaskRequeuedInsideTheTaskStep` completes `IngestDocuments` before the step resumes, so it cannot reach this. Window: the retry must clear and bind between two consecutive SQL statements of the supersede; the consequence (a numbered log open for good) is finding 1's. | In `SupersedeUnstartedTask`, after a successful CREATED/SCHEDULED → STOPPED, re-read the row (`GetTask`) and advance/record on that row's `PipelineLogID`: `ensureRunIdentity` binds under the task row lock and refuses a terminal row (:809), so a post-update read sees any log bound before the update and no log can be bound after it. The two serialize (`UpdateStatusIfCurrent` is an autocommit UPDATE on the same row the bind locks), so the re-read closes the hole. Pin with a fake that binds a new log inside the supersede (between snapshot and update). | VERIFIED (code path; no runtime repro) |
| 2 | Low | `internal/service/document/fork_document_update.go:385-388` | `recheckWritten` reads the row before `Guard.Purge` without any lock against a config-only PATCH (which takes no lease), so a concurrent write landing between the re-read (:340) and the purge is still purged unadmitted. Not recorded in `f_g_report.md` (fix-round row 2) or L31. Millisecond window; the next parse is admitted again before its own purge. | Record as a residual of review_f_g finding 2 (fix-round row 2 and L31). | VERIFIED (code path) |
| 3 | Low | `internal/dao/ingestion.go:298-312` | `IngestionTaskDAO.DeleteIfTerminal` has no production caller left (only `ingestion_task_test.go:341`); AGENTS.md: remove dead code instead of keeping it. | Delete the method and its DAO test. | VERIFIED |
| 4 | Low | `internal/service/ingestion_task_service.go:366-370, 868-870` (reached via `document_parse.go:338` on the lease context) | `SupersedeUnstartedTask` is two steps (autocommit CREATED/SCHEDULED → STOPPED, then `advanceOpenLog`, which only warns on error); with the task step now on the lease context (fix for review_f_g finding 3), a lease lost between them leaves a STOPPED row whose SCHEDULE/UNSTART log is never cancelled; the next round fails with `context canceled` and nothing re-advances that log (a later retry clears the binding). Same class as a request-context cancel before; the new trigger is not recorded. | Make the log advance part of the finding-1 fix point (advance on a context detached from the lease, e.g. `context.WithoutCancel` with a short timeout, once the status update has committed), or record next to fix-round row 3. | VERIFIED (code path) |
| 5 | Low (pin gap) | `internal/service/document/document_parse.go:338-343, 357` | The supersede-conflict branch (`continue` on a changed row) and the 8-round bound ("keeps changing; retry") have no pin; a mutant that returns on every supersede error, or drops the bound, survives. | Add a pin with a supersede that conflicts once (row changed) and one with a row that changes every round. | VERIFIED (grep of `internal/**/_test.go`) |

## Verified clean

- Finding 1 (loop): `ingestion_task.document_id` is unique (`uniqueIndex:idx_ingestion_task_document_id`), so one row
  per document; CREATED/SCHEDULED are superseded before any delete; the delete is `WHERE id = ? AND status = ?`, so a
  row re-queued between read and delete is read again; RUNNING/STOPPING return "started running (<status>)"; the
  8-round bound covers several re-queue cycles (2 rounds per queued row) and ends with a named error. Equivalent to
  the old path for non-fork documents (supersede → purge state → delete; RUNNING after the read still fails closed).
- Shared with `clearParseResults`: the pre-purge RUNNING/STOPPING refusal is unchanged; the only string consumer
  (`document_test.go:2809`, "started running") still matches; callers `StartParseDocuments` (chunk route
  `document_ingest.go:173`, connector sync `sync_document.go:159/245/411`) and `clearDocumentParseResults`
  (`document_ingest.go:218`) all pass a request context already used for the purge and engine deletes, so
  `clearDocumentAndKBCountersForRerun` taking `ctx` adds no new failure mode. Empty task table → `nil` on round 0.
- Finding 2: `recheckWritten` runs first in `Reset`, on the lease context, before `Guard.Purge`; folds only
  `writes[written:]` (`WriteParserConfig` counts each successful call; `Execute` calls it once per `StepWriteConfig`
  in plan order, matching `UpdateForkDocument`'s collection); compares `RunConfig(row)` with `RunConfig(plan.Config)`
  (one value model); on a difference re-admits through `AdmitDocumentAs` and answers a refusal as an error before
  the purge. `judged` updated after a successful re-admission (a second reset in one PATCH compares against it).
- Finding 3: `Guard.Context` returns `g.ctx` (from `HoldGuard`, a child of the caller's context cancelled with
  `errLeaseLost` by the lease's `AfterFunc` and on `Release`), the outer guard's context for a nested
  `GuardForkDocuments` under `WithGuard`, and the caller's `ctx` for a nil or no-op guard (non-fork dataset). The task
  step and the counter/row transaction use it in both `Reset` and `clearParseResults`.
- Codex and reviewer both found no further regression on the non-fork path, error matching, or context fallback.

## Tests touched

`fork_reset_test.go` (4 new pins: `…RequeuedInsideTheTaskStep`, `…ReadmitsAConcurrentlyWrittenConfiguration`,
`TestForkResetStopsWithALostLease`, `TestClearParseResultsStopsWithALostLease`). Mutations N1-N9 reported KILLED in
`f_g_report.md`; re-run green by the reviewer (targeted set above). Gaps: finding 1 (interleaving not reachable by
the current pin), finding 5.

## Verdict

SHIP WITH FIXES — review_f_g findings 2 and 3 are fixed and pinned; finding 1's loop is correct, but its "never left
open" guarantee still depends on `SupersedeUnstartedTask` cancelling the log bound to the row it stops (finding 1
here: fix + pin). Findings 2-5 are Low (record / delete dead code / add pins / record or fold into the finding-1 fix).
Codex's verdict: SHIP WITH FIXES (one Medium, the same defect as finding 1). Deviations 2 and 3 not re-litigated.
