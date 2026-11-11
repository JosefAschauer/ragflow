Reviewer: codex gpt-6.1-sol (profile: default), plus a local verification pass (tests rerun, mutation check)

Scope: git -C /home/jo/rf/ragflow_go-excl diff 57a32a8a0..8c04ccd14 (4 files, +120/-19). The tree was unchanged after Codex ran (git status shows only .codegraph/ and .serena/).
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_u2_r2.out (verdict SHIP, no defects)

## Impact checked (codegraph CLI callers; Serena used by Codex for Runner.Run -> Exclusive, which CodeGraph lumps with another Exclusive)
- ProcessSidecar.VisualGraph (visualgraph.go:163): called by service visualGraphBuilder.VisualGraph (fork_visual_graph.go:30), which is called by build (:347), and by the visualgraph_test run helper.
- ChildExclusion.wait (exclusion.go:138): called by Shared (:75) and Exclusive (:117) only.
- ChildExclusion.Shared: Plan (sidecar.go:171), Canonical (:187), Index (:212), Enrich (enrich.go:241), VisualGraph (visualgraph.go:174). Look-ahead and head canonical calls go through Canonical. Backfill ResolveMarker goes through Plan.
- ChildExclusion.Exclusive: Runner.Run (runner.go, after holdLargeSource). The codegraph hit on updateForkDatasetVision is a different Exclusive (tenant settings lock), so it is not a reader here.
- LeaseLost (lease.go:60): runTask (ingestion_service.go:913, 944), VisualGraph (switch), lookahead start (lookahead.go:264), runForkEnrichment (fork_enrichment.go:166), and tests.
- leaseError (sidecar.go:594): Runner.Run (runner.go:289, 297), Index (sidecar.go:238, 261, 291), Enrich (enrich.go:288, 321), Queue (enrichment.go:797).

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/ingestion/forkrun/exclusion_entries_test.go:1027 | awaitLogs calls t.Fatalf from the index hook, and that hook runs on runAsync's goroutine (exclusion_entries_test.go:222-227), not on the test goroutine | Return an error from the hook, or signal the test goroutine and let it call awaitLogs | VERIFIED (failure path only) |

#1 in the fixed shape:
- UNIT: pin TestARunStoppedWhileItsLookaheadIsBlockedReturns
- VERDICT: Low, test-diagnostic defect only. Production code is not affected.
- REASON: FailNow from a goroutine other than the test's only calls runtime.Goexit on that goroutine, here Runner.Run's. If the waiter never logs, Run never sends on done. awaitRun then fails with a "run never returned" timeout instead of awaitLogs' "waiter never arrived" message, and the run goroutine leaks. When the code is correct, the pin still passes; it was green at -count=5.
- EVIDENCE: exclusion_entries_test.go:1023-1029 (sidecar.index calls awaitLogs), :1030 (err = awaitRun(t, runAsync(runner, ctx))), :222-227 (runAsync starts runner.Run in a go func). The same pattern in TestALookaheadBlockedAtSharedReturnsPreempted (:952-961) is safe: there, runner.Run is called synchronously on the test goroutine (:973), so its index hook runs on that goroutine.
- SCOPE: that one test function. Optional; not a blocker.

No other findings. Codex found none either.

## wait() reconciliation (asked separately): CORRECT for every caller
exclusion.go:146-154: a cause that Is errLeaseLost is returned bare. If cause == ctx.Err(), the error is returned as is. Otherwise wait returns "%w (%w)" of ctx.Err() and the cause.
- runTask (ingestion_service.go:913, 944): LeaseLost(ctx, err) is checked before errors.Is(err, context.Canceled). A bare errLeaseLost does not wrap Canceled, so it can never be read as a user stop and leads to redelivery. A plain stop returns Canceled, which leads to STOPPED unless the ingestor is shutting down. Correct.
- leaseError: Runner.Run passes Exclusive's error through leaseError(gated, err). When the gate lease or the run lease is lost, the cause reaches gated through cancel propagation, so the error becomes errLeaseLost (wrapped twice, which is harmless). Correct.
- LeaseLost: it matches on the cause or the error chain, so both the bare errLeaseLost and a wrapped one match. Correct.
- VisualGraph: a lost lease during the wait gives LeaseLost true and the outcome VisualGraphLeaseLost. A stop gives Canceled, so LeaseLost is false and the outcome is VisualGraphShutdown. errNoChildExclusion is handled first. Correct.
- Look-ahead (lookahead.go:270-271): for cancel(errPreempted), wait returns "context canceled (preempted)", which Is both Canceled and errPreempted, so the call is classified as preempted. For a run lease lost on the pool, call.err is errLeaseLost, so preempted is false and a.fail(rangeError(...)) runs. rangeError wraps with %w (runner.go:639-644), so the run's error still Is errLeaseLost. A look-ahead slot lapse does not reach this wait: the canon ctx is a child of the pool, not of the slot's held context (lookahead.go:192-198, 257-263).
- Enrich / runForkEnrichment (fork_enrichment.go:166): leaseEnded is true whenever held.Err() != nil, so every way the wait can end gives the lease-ended classification. Correct.
- Backfill ResolveMarker: a stop leaves the marker uncounted (pinned by TestBackfillOfASmallSourceBlockedBehindALargeRunLeavesTheMarkerOnStop, which passes).
- No caller in internal/ingestion or internal/service compares context errors by identity (grep for "== context.Canceled" and similar found none outside tests).

## Verified clean
- visualgraph.go:172-184: `case err == nil:` comes first, so every successful take reaches `defer releaseShared()`. Shared does not check ctx when uncontended (exclusion.go:65-84), so a context that is already lease-lost still takes a holder, which is exactly the leak the fix closes. Mutation check: overlaying the 57a32a8a0 visualgraph.go makes TestVisualGraphReleasesSharedWhenTheLeaseIsAlreadyLost fail with "holders 1 after the call; want 0 (leaked holder)", so the pin catches the bug.
- vision_replay_manual_test.go:437: the forkrun. qualifier is correct. The forkrun package compiles under -tags manual (run with -run XXX_none: ok).
- awaitLogs and the line constants (exclusion_test.go:298-315) match the literal messages at exclusion.go:72 and :113. The gate line in TestTwoLargeRunsSerializeAtTheGate is logged unconditionally when wait > 0 (large_source.go:52-55), so n=2 marks the second run's arrival. observeLogs swaps the global logger, and the package has no t.Parallel tests, so this is safe.
- TestAnOrdinaryChildWaitsForTheLargeRun: the os.Stat check is the strong assertion, because it runs while the large run is held at plan under its exclusive. The event-order check after it is best-effort.
- TestTheLargeRunWaitsForAnInFlightChild: the event-order assertion is weaker than in r1 ("stopped" is logged just before the stop, not after the release). The stillWaiting check, made after drainLine is confirmed, still guards the boundary, and the rewrite removes r1's ordering flake. Acceptable.
- TestALookaheadBlockedAtSharedReturnsPreempted: the replaced index hook does the same as preemptRun's hook (budget_test.go:426-435), plus the arrival wait.

## Tests touched / run
- Run from the worktree with GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-p5conc: forkrun with -run 'Exclusion|Exclusive|Shared|LargeRun|OrdinaryChild|InFlightChild|Lookahead|VisualGraph|Backfill|Entries|Serialize' -count=5 passed (33.3 s). forkrun with -tags manual compiled.
- Not rerun: the full forkrun and service suites (the invoker reported them green on HEAD) and -race.

## Remaining risk
- #1 (Low): introduced by this commit, so a regression in a test's failure diagnostics. It has no production effect.
- The two -race-only Index test failures: pre-existing on the base and outside this diff. They belong in the bug register, not in this review loop.
- The awaitLogs pins depend on the exact text of the lock's Info lines. Rewording a log line breaks the pins loudly (a fatal timeout), not silently. This is a design property, not a defect.

## Verdict
SHIP. #1 is an optional cleanup.
