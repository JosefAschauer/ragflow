# RC-649 U7b brief review, Terra r1 (2026-12-15)

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default; binary 0.177.4), read-only sandbox. The
codex-code-reviewer agent checked each finding against a319e65117 and added F3, F6, F7 and F8.
Scope: rc649_u7b_implementer_brief.md, scripted_steps_20261212/u7b_gate.sh, u7b_anchors.txt.
Nothing was built or run. Mutant kills and the stub-RED list were judged by reading the code. The anchors were not
re-checked against the commit.

## Impact checked

CodeGraph CLI `callers` in /home/jo/rf/ragflow_go-u7 (the agent ran this; Codex used `explore` and a literal search).
- MarkCompleted (6): completeOrSettle ingestion_service.go:1264; ingestion_task_service_test.go:652, 674, 739, 1950;
  pipeline_e2e_test.go:322 (tag e2e). Matches the brief.
- MarkCompletedIfGeneration (9): completeOrSettle; ingestion_task_gate_test.go:132, 171, 189, 207, 224, 233, 257;
  runGate ingestion_task_gate_mysql_integration_test.go:79. Matches.
- completeTask (3): runTask :1114; fork_done_gate_test.go:588; complete_task_not_found_test.go:51. Matches.
- publishPendingCompileEvent (2): runTask :1138; rc650_x10_test.go:103. Matches.
- deleteForkCompileStale (2): runTask :1137; rc650_x5_test.go:565-622 (statements). Matches.
- Publish-overriding fakes on FakeScheduler: rc650_x5_test.go, rc650_x10_test.go, service/document/rc653_u5_status_test.go
  (U7c), kc/rc649_u7a_enqueue_test.go (U7a's own). The other isu publisher installs (fork_done_gate_test.go:106,
  run_task_test.go:21) are plain FakeScheduler, which has the txEnqueuer role.
- locktest.Record users: only ingestion_task_gate_test.go reaches a Mark* method (TestGateLockOrder, no hook, which
  the brief keeps).
- Serena: not run (the active Serena project is the main checkout). Callback and method-value completeness rests on
  CodeGraph; the brief makes the implementer run Serena in step 1.
- Tree: Codex changed nothing in either tree; .serena/project.yml md5 is unchanged. The main checkout's
  rc649_u7e1_implementer_brief.md and u7e1_gate.sh diffs are the lead's U7e1 diff-review fold (E5 and two mutants),
  not Codex's.

## Findings

F1
- UNIT: P6a cell / mutant `isu-u7b-event-taken-first-try`
- SEVERITY: High
- VERDICT: CONFIRMED (Codex + agent)
- REASON: P6a fails the `ingestion_task` UPDATE, which comes before the hook (the hook runs only on
  `updated == true`). A hook that takes the staged event never runs on the failed try, so it takes the event on the
  successful try and still enqueues one row. The mutant survives. Design B7 P6a ("CAS fails before commit") has the
  same gap.
- EVIDENCE: brief :133, :136, :228, :294; design :440.
- SCOPE: the P6a input. Inject the failure after the hook ran in the same tx: a one-shot `Before("gorm:create")` error
  with `Statement.Table == "knowledge_compile_docs_backlog"`, or a commit that errors and rolls back. Keep "exactly
  one backlog row".

F2
- UNIT: P6c (recovered panic as a stand-in for a dead worker)
- SEVERITY: Medium
- VERDICT: CONFIRMED
- REASON: The panic leaves completeTask before `keepForkCompileRows`. `settleMessage`'s recover then runs
  `discardForkCompileDetached` (deletes the run's NewIDs) and `markFailed`; a real exit runs neither (design P6c:
  "the worker exits after the commit"). With a fork slot present, P6c's assertions pass while the COMPLETED
  document's new rows were deleted. That recover-after-commit discard predates U7b (base does the same for a panic in
  the stamped gate's commit).
- EVIDENCE: ingestion_service.go:1114-1128 (keep after DONE), :1331-1364 (recover: discard, markFailed);
  fork_document.go:393-410; brief :230; design :442.
- SCOPE: P6c uses a fixture without fork NewIDs, or asserts them untouched, and says what it simulates. Register
  entry for the pre-existing recover-after-commit discard.

F3
- UNIT: P6b/P6c commit wrapper arming
- SEVERITY: Medium
- VERDICT: CONFIRMED that the extra commits exist; the effect on the fixture is PLAUSIBLE
- REASON: GORM wraps every single write outside a tx in an implicit transaction (`SkipDefaultTransaction` is not set
  in dao or the test helpers), which goes through `Begin`/`Commit` on the pool. A "one-shot wrapper on `dao.DB`'s
  ConnPool" therefore fires on the first commit of any kind: `EnsureScheduled`'s `Create` (scheduler.go:448-453,
  when `s.db` shares the wrapped pool), or a run-time write before the completion. The injection then hits the
  wrong statement, and P6b/P6c test nothing, or fail for an unrelated reason.
- EVIDENCE: gorm v1.25.7 callbacks/transaction.go:7-31; finisher_api.go:662-700; brief :229-230.
- SCOPE: the P6b/P6c input. Arm the wrapper only for the completion's tx, for example armed by an
  `After("gorm:update")` on `ingestion_task` that sets status COMPLETED, and fire on that tx's Commit.
- Note: this withdraws the agent's draft finding "P6c is not RED on the unstamped stub". The same implicit
  transaction makes the base's autocommit CAS commit through the wrapper, so the RED label holds for both forms.

F4
- UNIT: P8a notify order
- SEVERITY: Medium
- VERDICT: CONFIRMED
- REASON: Design (b′) and B7 P8a require the notify after the pair. P8a checks only `deleteCount >= 1` at each
  notify, so an implementation that runs the completion's `after` between the stale delete and the pair passes.
- EVIDENCE: design :271-275 and :447 ("notify after the pair"); brief :156-158, :233.
- SCOPE: P8a's recorder also reads the backlog row count at each notify (all notifies see 3 rows). Add a mutant
  `isu-u7b-notify-before-pair` (brief table and gate MUT_CELLS).

F5
- UNIT: u7b_gate.sh `go`, dry run
- SEVERITY: Low
- VERDICT: CONFIRMED
- REASON: With `CHECK_NAMES=0` and an empty diff, `go` exits 0 before the e2e compile, but the brief's Dry run asks for
  that compile on the base.
- EVIDENCE: u7b_gate.sh:134-136 vs :150-153; brief :332-333.
- SCOPE: u7b_gate.sh `go` (fall through to the compile on an empty dry-run diff).

F6
- UNIT: brief 2.2 ensure-failure branch / E1
- SEVERITY: Medium
- VERDICT: CONFIRMED
- REASON: The vision stamp is taken only as completeTask's argument. The new ensure-failure exit skips completeTask
  and clears enrichment and the compile event, but not the stamp. A stamped run leaves its stamp in
  `pendingVisionStamps`, which breaks P19's invariant that no slot holds the task after any end. E1 does not check
  for it.
- EVIDENCE: ingestion_service.go:1114 (`e.takePendingVisionStamp(task.ID)` inside the completeTask call), :1196;
  fork_done_gate_test.go:545-580 (P19, `assertSlotsEmpty`); brief :145-147, :232.
- SCOPE: brief 2.2 (also clear the stamp, or take it before the ensure). E1 runs stamped and calls `assertSlotsEmpty`.

F7
- UNIT: placement of `enqueueStaleRepair` and its `dao.DB` handle
- SEVERITY: Low
- VERDICT: CONFIRMED (rule); no test fails today
- REASON: The brief allows `ingestion_service.go` or `fork_document.go`. Only fork_document.go is whitelisted for
  `dao.DB` in the ingestion arch rule, and NewIngestor states that the ingestor injects its handles. arch_test has no
  walker that fails on real hits, so nothing would catch a placement in `ingestion_service.go`.
- EVIDENCE: internal/ingestion/arch_test.go:46, :84; ingestion_service.go NewIngestor doc comment.
- SCOPE: brief 4 (prescribe fork_document.go, beside deleteForkCompileStale).

F8
- UNIT: pair condition cells
- SEVERITY: Low
- VERDICT: PLAUSIBLE
- REASON: No cell has `deleted == true` with nothing staged and a kc row present. P8a-P8c always stage an event, so a
  pair enqueued on `deleted` alone (an empty-variant C) passes every cell.
- EVIDENCE: brief :156-157, :233-237.
- SCOPE: one isu cell: StaleIDs deleted, nothing staged, kc row present → no pair.

Rejected: Codex's "gate subtest enforcement" (u7b_gate.sh:112). The grep `"--- SKIP: ${PFX}"` is not anchored, so it
also catches indented subtest SKIP lines, and a subtest FAIL fails its parent.

## Question 2: placement choices

- CompletionHook on both Mark* methods: matches design B2's hook shape. Never-nil after, and the service never runs
  it. OK.
- transitionTx: matches B2 M2; `transition` stays for markFailed and the stop paths. MarkCompleted keeps its pre-read
  task for the emit. OK.
- staleRepairTimeout = 60 s, detached: acceptable, with one cost. The DONE branch, and so the completion's notify,
  can wait up to the lab's 50 s lock wait behind a `WithDatasetLock` closure while the heartbeat holds the lease.
  The hook inside the completion tx can wait the same way, as the design's COMPLETE-ENQUEUE-FAILED paragraph
  accepts. Not a defect.
- dao.DB as the pair's handle: see F7.
- COMPLETE-ENQUEUE-FAILED %w wrapping: a wrapped EnqueueTx error is never an InvalidTaskTransitionError or a
  TaskStatusConflictError (`isTerminalTransitionError` uses errors.As), so it retries 3 times and ends in today's
  error branch. OK.
- deleteForkCompileStale bool: matches design (b′). TestRC650X5P59_SlotAndRecord calls it as a statement and still
  compiles. OK.

## Verified clean (by reading)

- B2 order: the hook after the CAS inside the tx, kc last; EnsureScheduled before the tx and outside it; a never-nil
  after; the retry keeps the hook; the notify after the stale delete; the pair only after a successful non-empty
  delete, with NoRearm + OnlyIfScheduled. Matches design :231-275.
- GORM 1.25.7 lets a ConnPoolBeginner wrapper return a tx whose Commit commits and then errors or panics
  (finisher_api.go:620-700). The delivery-level recover exists (settleMessage :1331), and the "panic" subtest in
  fork_done_gate_test.go drives handleAndExecute, so P6c has a precedent (subject to F2 and F3).
- locktest ignores the unranked backlog table, so L1g's sequences are right.
- B7's pin list against the brief: P1-P8e and P11 are present. P6a and P6b are labelled NEW in the brief and GUARD in
  the design (harmless). B7 P11's "nil after" mutant has no entry in the brief's mutant table (`su-u7b-nil-after`
  covers P4 only), which is minor.
- The ALLOW list matches the callers. CITED matches the brief. The e2e compile picks up the tag through
  BUILDER_EXTRA (not executed).

## Verdict

REWORK: F1, F3, F4 and F6 (brief cells and branch), F2 (P6c fixture plus a register entry for the pre-existing
discard), F5 (gate). F7 and F8 are optional.
