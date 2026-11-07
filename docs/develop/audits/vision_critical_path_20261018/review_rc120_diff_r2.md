# RC-120 diff review, round 2 of 2 (fix round 4d1302733..9e84f99a1)

Reviewer: codex gpt-6.1-sol (profile: default), every finding checked against the code by the Claude reviewer.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/a65a56b5-e316-4d81-b4ca-23edb48eaddb/scratchpad/codex_rc120_diff_r2.out
Scope: `git diff 4d1302733 9e84f99a1` (fork_document_update.go, fork_rc120_test.go, fork_reset_test.go). Tests were not re-run in this review. The invoker reports rc=0 for the four packages, with two mutations killed.

## Impact checked

- `resetForkDocument` (codegraph callers): `forkPatchEffects.Reset` at fork_document_update.go:402, and `TestForkResetFollowsTheL18LockOrder` at fork_reset_test.go:338. No other callers.
- `commitReset` (codegraph impact): `UpdateForkDocument` at :189, reached from handler `UpdateDatasetDocument` (internal/handler/document.go:1656), the unit tests `forkPatch`/`TestForkPatchAnswersInTheForksOrder`, and the integration tests in fork_document_update_integration_test.go.
- Planner reads (internal/forksettings/document.go:524-600): M (`chunkMethodSteps`) is keyed on `doc.ParserID`; same-method-on-a-pipeline on `doc.PipelineID`; P on whether the body contains `pipeline_id`; C on `documentOCROverrideChanged`/`templateGroupIDsChanged`, which compare against the stored fork config row.
- Run-lease takers (`forkrun.GuardForkDocuments`): document_parse.go:448, document_crud.go:287/344, dataset/crud.go:507, connector.go:1259. The worker takes the lease before RUNNING (ingestion_service.go:583, `leaseForkRun`).
- `IngestionTask` has no parser or pipeline snapshot (entity/ingestion_task.go). The run-log input copies `doc.ParserID`/`PipelineID` when the task is queued (ingestion_task_service.go:1078).

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)

### F1: the C-shape retry does not re-plan when commitReset fails
- UNIT: commitReset, retry re-planning (question 2)
- VERDICT: FAIL on the claim, Low on the effect. Not a regression.
- REASON: in the C shape (an OCR-override or template-group change, no parser or pipeline change), the reset trigger lives only in the fork config row. `WriteParserConfig` commits that row before `commitReset`. If `commitReset` then fails (the RUNNING/STOPPING refusal, or a DB error), the identical retry compares against the new row. It plans no reset, takes no lease, and passes no started-run check. M, P, same-method-on-a-pipeline and double reset do re-plan, because their trigger (parser_id, pipeline_id, or the presence of `pipeline_id` in the body) is either deferred or comes from the body. The comments at :386-389 and :422-424 ("the same PATCH re-plans the reset") overstate this for C. Effect: a DB-error failure leaves an equivalent end state, because the purge, the progress reset and the config are all done and commitReset had nothing to write for C. The started-run case needs a run that went RUNNING under a held lease, so a lost lease or a writer that bypasses the lease. Before 9e84f99a1 that same case answered success with no check at all. So the retry is no worse than the pre-fix PATCH. It only does not get the new guarantee.
- EVIDENCE: fork_document_update.go:186-191 (Execute writes the config, then commitReset), :425-456; forksettings/document.go:547-600 (configReset is derived from `old` = stored); compare chunkMethodSteps :612-618.
- SCOPE: either correct the two comments to exclude C, or record the C trigger so that it survives until commitReset succeeds (for example, write the config after the check), plus a C failure/retry pin. Touch fork_document_update.go and fork_rc120_test.go only.

### F2: run-log metadata of a task queued in the window
- UNIT: window states (question 3)
- VERDICT: Low, pre-existing, window widened.
- REASON: execution is safe. The worker takes the run lease before RUNNING and loads the document afterwards, so a CREATED/SCHEDULED task runs on the new row. Not refusing those tasks is therefore correct. The run-log input copies `doc.ParserID`/`PipelineID` when the task is queued, so a task queued during the window (progress reset, parser still old) can log the old method while it executes the new one. Leased enqueue paths (document_parse.go:448) are refused while the PATCH holds the lease. I did not confirm that every enqueue path reads the row under the lease (SUSPECTED for the unleased ones).
- EVIDENCE: ingestion_task_service.go:1074-1082; ingestion_service.go:583-595.
- SCOPE: register only; no change in this round.

### F3: concurrent no-reset PATCH in the window
- UNIT: window states (question 3)
- VERDICT: Low, pre-existing (RC-123), window widened.
- REASON: a no-reset PATCH takes no lease (RC-123). It now sees the old parser_id for the whole PATCH instead of only until the reset's transaction, so it can plan against a parser that the first PATCH is about to replace.
- EVIDENCE: fork_document_update.go:189 (the parser is now written last); RC-123 in the register.
- SCOPE: already registered as RC-123.

## Verified clean

- Q1. commitReset is correct for M, P, same-method-on-a-pipeline and double reset. `e.parserID` and `e.pipelineID` are only overwritten by non-nil fields, so a trailing empty `Reset{}` keeps an earlier pipeline clear (:405-412). The check runs on the lease context (`e.guard.Context`) inside a transaction that locks the document row, and it only locks the document, so the L18 order is unaffected. Not refusing CREATED/SCHEDULED is correct: `resetDocumentTasks` supersedes earlier tasks, and later ones run after the lease is released and load the new row.
- Q2. For M, P, same-method-on-a-pipeline and double reset, a commitReset failure leaves the trigger the planner reads unchanged, so the retry re-plans under the lease. For C, see F1.
- Q4. Both new pins bite. Test 1 fails if the parser write moves back into the reset (ParserID would be "book" after the first failure), and its order string asserts that the reset re-planned under the lease. Test 2 fails if the RUNNING check is removed (commitReset would succeed and answer no error). The `resetForkDocument` signature change weakens no pin: its only other caller is the L18 lock-order test, which passed `nil, nil` before and still asserts the document-then-knowledgebase lock order.

## Tests touched

fork_rc120_test.go (+2 pins), fork_reset_test.go (call-site signature only).

## Remaining risk

- F1: Low, not a regression. The C retry gives no started-run guarantee, and the comments claim one. On the started-run path the end state is the same as before the fix.
- F2: Low, pre-existing. Window widened.
- F3: Low, pre-existing (RC-123). Window widened.

## Verdict

SHIP WITH RECORDED GAPS. F1 should at least get the comment correction, and the C-shape guarantee recorded as a gap. F2 and F3 go to the register.
