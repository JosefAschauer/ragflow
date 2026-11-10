Reviewer: codex gpt-6-astra (profile: default) — verdict SHIP, no findings; confirmed and extended by in-model verification
Scope: git diff daf3a7b10..74f41c6e0 -- internal/ingestion/forkrun/{budget,lookahead,runner}.go (worktree /home/jo/rf/ragflow_go-gpubudget)
Raw codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/91d1fd47-ea9d-42fe-a4bb-14948476ab3b/scratchpad/codex_astra.out

## Impact checked
- codegraph callers: ChildBudget.tryAhead -> lookahead.fill only (+tests); ChildBudget.adopt -> lookahead.take:121 only; lookahead.fill -> take:125, start goroutine:285 (+tests); canonicalRange -> Runner.run closure `canonical` (runner.go:375-378), which reaches lookahead via r.lookahead(..., canonical) and the sequential path runner.go:400; ChildBudget.enter -> Runner.run:384 only (CodeGraph name collides with countingObjects.enter; checked by file); NewChildBudget -> service/fork_document.go:140.
- context.AfterFunc users that could run under b.mu cancel: slot_lock.go:122 (on set.held, derived from a.pool not the call ctx), purge.go:408, visualgraph.go:351 — all run in their own goroutine; none on the call ctx.
- Call ctx reach: canon(ctx) -> canonicalRange -> ProcessSidecar.Canonical -> visioncanonical.Call/runProcess (ctx.Err() checks before start and after Run, caller.go:55,67,86-91) -> RecordObject (GORM) / PutObject (MinIO retryObjectOp returns ctx.Err(), storage_common.go:37-43).

## Findings
L1 | Low | lookahead.go:195-204 | counter only: a pool cancel (parent ctx or stop, which do not take a.mu) landing between the `live` read and the `ctx.Err()` read sends the grant to the "preempted before start" branch and counts a.preempted++. Release and leave are correct; only the run-end log counter is off on a run that is ending. Fix (optional): test errors.Is(context.Cause(ctx), errPreempted) in that case. VERIFIED.
L2 | Low | runner.go:476 (RecordObject under the call ctx) | SUSPECTED: a preemption landing in the MySQL insert could surface as a driver error that does not wrap context.Canceled (go-sql-driver invalid-connection race), which start() reads as an origin error and fails the document instead of rerunning. Not confirmed against the vendored driver version; design F3 accepts preemption during writes and pins the MinIO/ctx.Err path only.

## Verified clean (interleavings)
- Lock order: a.mu -> b.mu only (take->adopt, fill->tryAhead/drop). enter/leave/budgetCall.leave never take a.mu; cancel under b.mu has no synchronous callback into a.mu.
- adopt vs enter: atomic under b.mu; either removed (unpreemptable) or cancelled (stays counted, take reruns after done, which follows leave and the reap).
- Every grant: start (goroutine leaves before close(done)) or drop on every other switch arm; slot released on every err==nil arm. No leak; double leave is a no-op by identity.
- Denial path: a.mu held from retry=false to return, so no pending retry is lost; an own call finishing leaves the budget without a.mu and then runs fill, which runs fresh after the denying fill releases (trying cleared before Unlock by defer order).
- Cross-run room (another run's leave or another doc's calls) does not wake this fill: per design ("one tryAhead per trigger"); next own take/finish retries.
- Classification: preempted requires grant, Canceled, cause errPreempted, pool live; pool cancel never reads as preemption; independent error (ErrLimit, ProcessError, timeout DeadlineExceeded) stays an error; finished-before-cancel keeps its result.
- stop(): all fill callers are take (run goroutine) or tracked goroutines before wg.Done; no Add-after-Wait; run leave after stop by defer order.

## Verdict
SHIP (L1 optional, L2 suspected/accepted cost). Remaining risk: source-level interleaving analysis, not schedule exploration; L2 would be a regression introduced by preemption (pool-cancel analogue is pre-existing and harmless since an origin already exists).
