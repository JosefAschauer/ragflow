Reviewer: codex gpt-6.1-sol (profile: default). Codex verdict: BLOCK. After Step-4 verification: SHIP WITH FIXES (C1 and C2 downgraded, see below).
Tree unchanged after the Codex run (git status --short: only the design doc modified, as before). Raw Codex output: /tmp/ragflow-go-codex-review-p5r2.out

## Impact checked
CodeGraph CLI is initialized. Codex ran impact/callers/callees on all nine symbols and Serena find_referencing_symbols; I re-ran `codegraph callers` myself.
- lookahead.take: called only by Runner.run (runner.go:394). It calls start (:108) and fill (:112), and writes next/calls.
- lookahead.fill: called by take (:112), by start's goroutine (:221) and by TestOneFillTriesAtATimeAcrossAnUnwantedSlotsRelease (lookahead_test.go:1053,1062).
- lookahead.start: called by take (:108), fill (:159) and lookahead_test.go:1057. a.canon is the closure at runner.go:372-375. CodeGraph misses it; Serena (Codex) and the source confirm it.
- lookahead.fail: called by start (:211) and by run's fail closure (runner.go:384).
- Runner.lookahead: called by run (runner.go:378). Runner.run: called by Run (runner.go:277).
- newForkRunner: called by forkRunner (fork_document.go:49) and fork_lookahead_config_test.go:28. forkRunner has callers runForkDocument (:234) and the purge sweep (:369).
- ProcessSidecar.Index and Canonical: the only runtime callers are Runner.indexRange (runner.go:715) and Runner.canonicalRange (runner.go:447). The other references are tests.
- Every other child spawn site, from a grep of `visioncanonical.Call*(` outside tests: CallPlan (sidecar.go:162), CallAdmit (admit.go:63), CallEnrich (enrich.go:306) and CallVisualGraph (visualgraph.go:205). None of their modes is in GPU_MODES = ("canonical","index") (canonical_bootstrap.py:245; the gpu gate is at :86 of the 235-330 excerpt). The purge sweep spawns no child.
- Q1 answer: the invariant "GPU children <= runs + look-ahead in flight" holds in today's code. Neither path has a hidden retry spawn. Index is called once per range and the loop alternates, and visioncanonical.Call reaps the child before it returns (SIGKILL to the process group, WaitDelay 200 ms: caller.go:76, process_linux.go:12-16). The adopted-call case over-counts (see F2), which is safe.

## Findings
| # | Severity | Unit | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium-High | U2 | The successful-but-unwanted branch of fill (lookahead.go:161-168: the slot is granted, then the head takes the range or the run fails) releases the slot and `continue`s. v2 names a budget leave only for slot failure. Without a leave here the grant leaks for the life of the process, and the next iteration's tryAhead runs against the run's own leak. | Every exit of a granted try leaves the budget: slot failure, unwanted, !live. Add a U4 cell and a mutant. | VERIFIED (Codex F3 + own) |
| F2 | Medium | U1/U2 | take() adopting a started look-ahead (lookahead.go:106-113) leaves it in inFlight while its run is also counted in runs, so the same child is counted twice. At K=2, C=1, B=5: run A adopts its look-ahead and runs B-D enter (4+1=5). When E enters (5+1>5) it preempts A's current head, which A reruns at once. The bound still holds, but a finished-or-nearly-finished canonical call is thrown away for no gain. | On adoption, remove the call from inFlight (budget leave) so it can no longer be preempted. Pin: an adopted call is never preempted. | VERIFIED |
| F3 | Medium | U2 | The preemptable window also covers the object writes. canonicalRange checks ctx after the child is reaped (runner.go:460-473, ctx.Err() at :465). A preempt in that window kills no GPU child but wastes a finished Docling run and forces a rerun. This is idempotent, so it is waste and not corruption: RecordObject is OnConflict DoNothing (store.go:73-77) and PutObject overwrites. | Scope the cause context to Sidecar.Canonical only, or leave the budget at child reap, before the writes, so that enter can no longer pick the call. | VERIFIED |
| F4 | Low-Medium | U1/Claim | (Codex F1, which rated it High, downgraded here.) enter removes the cancelled call from the list at cancel time, not at reap, and the new run never waits, so B+1 processes exist until the SIGKILL is reaped (milliseconds, WaitDelay 200 ms). This contradicts U2's "leave after reap" and the literal Claim. There is no GPU-memory path: a new child allocates nothing for ~43-48 s (r1 F1, M samples), and the killed child frees its memory on exit. | Either keep the cancelled call counted until it is reaped and restate the Claim as "beyond the kill-and-reap interval", or make enter wait for the reap of the calls it preempted (bounded). | VERIFIED; downgraded |
| F5 | Low | U2 | (Codex F2, rated Medium, downgraded here.) Classifying by cause alone also treats an independent error that races the preemption (for example a PutObject failure) as preemption. The range is then rerun as head from scratch, and the writes are idempotent (F3), so a persistent error recurs as the origin and a transient one heals. | Optional: treat the call as preempted only when errors.Is(err, context.Canceled) or the error is the reaped-by-cancel error. Pin the rerun-fails-becomes-origin cell either way. | VERIFIED; downgraded |
| F6 | Medium | U4 | Missing cells: (a) the unwanted-after-grant leave (F1); (b) adoption leaves the budget (F2); (c) preempt between tryAhead and the slot result, i.e. granted but not started, which must start no child and needs a ctx check before start; (d) an origin arriving between the preempt and the rerun, after which take returns the origin and does not rerun; (e) a head rerun that fails becomes the origin and is never classified as preempted (the rerun runs under a.pool); (f) the run's budget leave is deferred so that it runs after ahead.stop() has reaped every look-ahead (register it before `defer ahead.stop()` at runner.go:379); (g) U3 config cells: the default 5, minimum 1, rejection of invalid values, and Runner.lookahead copying the budget; (h) a nil budget disables look-ahead, and the existing look-ahead tests that build Runner literals (runner_test.go, lookahead_test.go) must set a budget or they go sequential. | Add the pins and the mutants: leave before stop, no leave on the unwanted branch, adopted call preemptable. | VERIFIED |
| F7 | Medium | M2 | Five documents started together likely reach runs=5 before any fill, so look-ahead is never granted and preemption never fires. That reproduces M's s4 and proves nothing about v2. M2 also states no GPU-memory gate although the Claim is a memory statement (Codex F4). | Loaded state: require the counters granted>=1 and preempted>=1, or add a staggered state (4 documents, wait for a logged look-ahead, then the 5th). Gate gpu_used_max (1 s max) <= M's control peak 22,577 + tolerance, or restate the Claim as a count bound only (G-a). Keep r1 F8 in mind: a 1 s sampler misses spikes, so the counters and the absence of CUDA OOM are the gates with teeth. | VERIFIED |
| F8 | Low-Medium | Hard facts/M2 | The design says "children = all sidecar children", but the 5/6/7 counts in M are canonical+index only (s4: GPU children max 5, all children max 9; s6: 6 vs 10, from samples.tsv columns 9-11). An M2 gate "children <= 5" over all children would fail on plan, admit and enrich children. | Hard facts and M2: count children_canonical + children_index. | VERIFIED |

## Verified clean
- Lock order: tryAhead under a.mu takes the order a.mu -> budget.mu. enter and leave never take a.mu. Cancelling a context under budget.mu does not block (exec.CommandContext watches it from a goroutine).
- A preempted call that is not yet taken (j > next) is done when take(j) reaches it. take re-reads under a.mu and reruns as head, and wanted() does not retry j as look-ahead (started[j] stays true), which is acceptable.
- Workdir: canonicalWorkdir(taskID) is deterministic per range (runner.go:446,492), and the preempted call removes it (:452) before it returns and before done closes, so the rerun never shares a live directory.
- Pool cancel vs preemption: if the pool is dead (origin, or a lost run context), the existing path runs: fail records the origin or drops the error. The "a.pool live" condition separates the two correctly. Finished-before-cancel keeps its result because the cause is read only when err != nil.
- With K=1 or C=0, Runner.lookahead returns nil (lookahead.go:74) and the budget is never asked.

## Tests touched
None (design review).

## Remaining risk
- F1, F2, F3, F6 and F7: regressions the design would introduce. Each is a design edit plus a pin.
- F4 (B+1 processes for the duration of the kill): regression, Low, does not affect GPU memory.
- Byte-versus-count bound and the card shared with production (G-a): pre-existing.
- concurrent_workers > B makes runs exceed B: pre-existing on the sequential path, honest in max(B, runs).
- The CUDA-OOM cause is lost in docling_partial: pre-existing, already named.

## Verdict
SHIP WITH FIXES (Codex said BLOCK; its two High findings are downgraded after verification, see F4 and F7).
