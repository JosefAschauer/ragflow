# RC-649 U6 review, round 2 (final): fix 4b996378f1 for r1 F1

Reviewer: agy gemini-4-neon-high (headless, read-only, default mode + allowlist; 2026-12-13), cross-checked in-model by the codex-code-reviewer agent (Claude) against the code. Tree unchanged after the run (`git status --short` identical).
Scope: `git -C /home/jo/rf/ragflow_go-rc649 diff e6293b4e2b 4b996378f1` (5 files). Tier: regular.
Question: does 4b996378f1 close F1 without changing behaviour for any other MarkCompleted caller or status (incl. the GetTask-then-transition race), and does G5 bite on the right assertion?

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `IngestionTaskService.MarkCompleted` | `codegraph callers MarkCompleted` (6); literal grep confirms no interface, fake or `_ee.go` implementer (`Ingestor.ingestionTaskSvc` is the concrete `*servicepkg.IngestionTaskService`, ingestion_service.go:135) | `Ingestor.completeOrSettle` (ingestion_service.go:1241); `TestPipelineE2E_PipelineExecutor` (pipeline_e2e_test.go:322); 4 tests in internal/service/ingestion_task_service_test.go (652, 674, 739, 1950) |
| `completeOrSettle` | codegraph callers | `completeTask` (1206) only, called from `runTask` (1101) and 2 tests |
| `terminalRunStatus` | codegraph callers | `completeOrSettle` (1227 stamped, 1248 unstamped), `settleToTerminal` (1278) |
| `settleToTerminal`, `isTerminalTransitionError` | codegraph callers | `completeOrSettle` only (1237/1244, 1236/1243) |
| `IngestionTaskService.transition` | codegraph callers | stopRunningTask, MarkCompleted, markFailed, MarkStopped, FinalizeStoppingTask. Body not changed by this diff |
| Reader of the returned status | read | `runTask` 1114-1121: pipeline-log status, progress snapshot, compile publish vs clear |

## Findings

None. No defect in 4b996378f1.

UNIT: F1 closure. VERDICT: PASS. REASON: MarkCompleted returns `task.Status` on its early-return path, which can only be COMPLETED/STOPPED/FAILED. It returns COMPLETED after its own transition and `""` with err otherwise. With nil err, `terminalRunStatus` therefore never hits its error default: COMPLETED -> DONE (unchanged), STOPPED -> CANCEL, FAILED -> FAIL (the fix). `runTask` then records CANCEL/FAIL and clears the staged compile event. The unstamped branch now matches the stamped one. EVIDENCE: internal/service/ingestion_task_service.go:731-745; internal/ingestion/service/ingestion_service.go:1241-1248, 1285-1296, 1114-1120. SCOPE: none.

UNIT: other callers / race path. VERDICT: PASS. REASON: The error path is byte-for-byte the same apart from the extra `""` return value. A status change after the unlocked GetTask is caught in two places. If it happens before transition's own read, validateTransition returns InvalidTaskTransitionError. If it happens between that read and the CAS, UpdateStatusIfCurrent's conflict returns TaskStatusConflictError. Both still reach isTerminalTransitionError -> settleToTerminal, as before (existing pin TestRunTask_PipelineSucceedsConcurrentStopSettlesStopped, run_task_test.go:249). A RUNNING or already-COMPLETED task still yields DONE. The 5 test callers keep their prior assertions and add persisted-status checks. EVIDENCE: ingestion_task_service.go:739-741, 1068-1085, 1007-1031; ingestion_service.go:1242-1246, 1255-1259. SCOPE: none.

UNIT: G5 `TestRunTask_AlreadyTerminalTaskPublishesNoCompileEvent`. VERDICT: PASS. REASON: The test writes STOPPED/FAILED before completion, so MarkCompleted takes the early-return path, which is F1's path and not the race path. If the result were DONE, two assertions would fail independently: (a) publishPendingCompileEvent would raise `compile.PublishedCount()` to 1 (run_task_test.go:378-380), and (b) the seeded open pipeline log would get operation_status DONE instead of CANCEL/FAIL (run_task_test.go:385-387). The run-row assertion is not vacuous, because `db.First` fails if the row is missing. This agrees with the lead's mutant M5 result: 3 FAIL = parent plus 2 subtests. The `task.Status kept` assertion is weak because MarkCompleted never writes a terminal row, but the other two assertions carry the pin. EVIDENCE: run_task_test.go:340-390; testutil/helpers.go:235-258. SCOPE: none.

## Verdict

APPROVE.

Remaining risk:
- Regression: none found.
- Pre-existing (outside this diff, not caused by it):
  1. `runTask` always passes the message "Task completed." to recordTerminalPipelineLog, even when `settled` is CANCEL/FAIL (ingestion_service.go:1114). The settleToTerminal and stamped paths share this.
  2. `publishPendingEnrichment` runs whatever `settled` is (ingestion_service.go:1121). A task that is already STOPPED/FAILED (and now also one reaching CANCEL/FAIL via this path) still gets its staged enrichment published, the same as the concurrent-stop settle path has done since before this diff. If this is unintended, it goes to the bug register and not into this fix loop.
  3. MarkCompleted's first read is unlocked, the same idempotency pattern as MarkStopped. The CAS in transition covers it.
