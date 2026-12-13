# RC-649 U6 review r1 (e6293b4e2b on f133180327)

Scope: `git -C /home/jo/rf/ragflow_go-rc649 diff f133180327 e6293b4e2b` (3 files, +50/-2).
Design: rc649_fix_design_20261211.md §2.6, pins G1-G4.

## Impact checked (codegraph callers, worktree index)
- publishPendingCompileEvent: 1 caller, runTask (ingestion_service.go:1117 at HEAD).
- clearPendingCompileEvent: runTask (:1061 pipeline error, :1108 completeTask error, :1119 new non-DONE branch), settleMessage (:1331), failVisionGenerationChanged (:1134).
- stagePendingCompileEvent: defaultRunDocumentTask (:1607), runForkDocument (fork_document.go:297).
- completeOrSettle: 1 caller, completeTask (:1202) <- runTask. Returns DONE on: MarkCompleted ok (unstamped); MarkCompletedIfGeneration ok with persisted COMPLETED (stamped); settleToTerminal default with row COMPLETED.

## Findings (in progress)

### F1 (Medium, pre-existing root cause; defeats the U6 gate on the unstamped path)
- UNIT: U6 (RC-654 first half), narrow question 3.
- VERDICT: CHANGES (fix here or register; lead decides).
- REASON: on the unstamped path `completeOrSettle` returns DONE whenever `MarkCompleted` returns nil, and `MarkCompleted` returns nil without writing for a task already STOPPED or FAILED ("already terminal, idempotent"). A task settled STOPPED/FAILED by another writer before this run's completion read therefore reaches `runTask` as `settled == DONE`, the new gate publishes its staged `doc_completed`, and the run row is also recorded DONE. §2.6's premise "completeOrSettle returns the persisted status" holds for the stamped path (`MarkCompletedIfGeneration` returns the locked status -> `terminalRunStatus`) and for the CAS-lost path (`settleToTerminal`), not for this one.
- EVIDENCE: internal/service/ingestion_task_service.go:729-736 (`if task.Status == COMPLETED || STOPPED || FAILED { return nil }`); internal/ingestion/service/ingestion_service.go:1241-1247 (nil -> `return entity.TaskStatusDone, nil`); :1116-1120 (gate). Writers that can make the task STOPPED while the unstamped run is in its pipeline: `TransitionTaskToRunning` on a redelivered message of a STOPPING task (ingestion_task_service.go:420-426 -> FinalizeStoppingTask), `recoverStoppingTasks` on another ingestor instance (ingestion_service.go:1777-1815; unstamped datasets finalize unleased). Code-verified path; the multi-delivery interleaving itself not run (SUSPECTED as to runtime frequency). Found by Codex Terra, confirmed by reading.
- SCOPE: `completeOrSettle` unstamped branch (e.g. on a nil from `MarkCompleted`, map the persisted status, or have `MarkCompleted` report it the way `MarkCompletedIfGeneration` does) plus one pin in run_task_test.go: task seeded STOPPED (and FAILED) before completion, staged event, recorder -> 0 publishes, slot empty, run row not DONE. Callers of MarkCompleted: completeOrSettle only (plus tests incl. TestIngestionTaskServiceMarkCompletedIdempotentOnAlreadyTerminal, pipeline_e2e_test.go:322).

## Verified clean
- Diff implements §2.6: one shared call site in runTask after completeTask; publish iff `settled == entity.TaskStatusDone`, else `clearPendingCompileEvent`. Stamped and unstamped both pass through it (completeOrSettle is the only status source).
- No vacuous pins: `recordCompilePublishes` and the gate fixture both install a FakeScheduler via `knowledge_compile.SetScheduler`, which sets `defaultPublisher`, the instance `PublishCompleted` (event.go:115-120) calls. G1/G2 stage through the real `stagePendingCompileEvent` with the closure's `task.ID`, which is the seeded `taskID` passed to runTask and read by `compileSlotHolds`. G4's fixture `run` stages a compile event for `task.ID` (fork_done_gate_test.go:118-140) and `slotsHold` reads `f.taskID`; D14 is settled. G3 (existing TestStampedRunCompletesAndPublishes) asserts exactly one publish. No test in the package uses t.Parallel, so the global publisher swap is safe.
- Mutant table matches the lead's logs (/tmp/claude-1000/u6/pins_m1|m2|m4.log, pins_fix.log, pkg.log `ok`).
- Other DONE returns (stamped persisted COMPLETED; settleToTerminal on COMPLETED) correspond to a task really COMPLETED (possibly by another delivery: a duplicate doc_completed, behaviour unchanged from base). Not a U6 finding.
- Out of scope per brief: publishPendingEnrichment on a non-DONE settle.

## Verdict
CHANGES: the diff is correct to §2.6, but F1 lets a non-completed unstamped task settle DONE and publish. Lead decides: fix in U6 (small, scoped above) or register as pre-existing with the gap recorded.
