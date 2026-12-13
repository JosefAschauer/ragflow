# X5 clear-sites enumeration review r1 (Terra)

Doc: `docs/develop/audits/rc650_x5_clear_sites_20261213.md` at HEAD 3041499684. Reviewer: Codex gpt-6.1-terra, high
effort, Codex 0.177.4, read-only sandbox, exit 0 (via codex-code-reviewer, TIER regular). Copied from the reviewer's
scratchpad by the lead (13t). Lead verification of each finding is in the enumeration's "Terra r1 fold" section.

F1 NEW (TransitionTaskToRunning) MISSING Medium: STOPPING->STOPPED settled in the ingestor with no clear.
   ingestion_task_service.go:420-428 -> handleAndExecute :679, ack :700-702. Runs before claimTask, so a non-fork
   duplicate delivery can take it while the owning attempt is in flight. The owner still clears on its own exit
   (:1062/:1120), so the entry stays in the map only while that attempt runs. No permanent leak.
F2 NEW/B3 (recoverStoppingTasks, sweepForkStoppingTasks -> finalizeStoppingTask) MISSING Medium:
   ingestion_service.go:1779-1793, :1803-1818; fork_document.go:395-417. Ingestor-side STOPPED writers, no clear.
F3 B3 WRONG Medium: FinalizeStoppingTask/TransitionTaskToRunning are labelled "API process, no clear possible";
   the ingestor calls them (:1813, :679). Correct fact: the service methods never touch pendingCompileEvents.
F4 A3 WRONG Medium: else branch :1119-1120 is any settled != DONE: FAIL as well (terminalRunStatus :1292-1293 via
   :1228/:1249/:1279).
F5 Sub-note (ack) WRONG Low-Medium: DB truth decides only if safeGetTerminal ok (:1358-1360); else the runTask bool.
F6 C MISSING Low: publishPendingCompileEvent deletes (:1676) before PublishCompleted (:1680); failure only logged (:1681).
F7 A2 incomplete Low: completeTask error set includes CREATED/SCHEDULED permanent error (:1233-1236, a run that
   lost its task, no lease check) and the settleToTerminal markStopped failure (:1274-1275).
Settled INFERRED: ctx.Done branch (:1041-1058): CORRECT. claimTask (:1500) excludes a concurrent in-process attempt
   and the prior attempt clears before releaseTask (deferred :970). Method-value uses: none (Codex Serena + literal grep).
CORRECT: A1, A1a-e, A4, A5, B2, B4, C line numbers, fork :297/:309-320, markStopped sites :1053/:1076/:1274.
Verdict: ACCEPT-WITH-EDITS.
