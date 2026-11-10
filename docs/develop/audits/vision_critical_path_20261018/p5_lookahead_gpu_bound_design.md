# Design v3: look-ahead canonical calls within a child budget (P5, 2026-11-10)

v1 (a free-GPU-memory check when the slot is taken) was blocked by review r1 (sol, `p5_review_gpu_bound_r1.md`,
finding 1, verified on M's samples): a canonical child holds no GPU memory for its first ~45 s and uses 1-2 GiB in a
~10 s burst near its end, so a start-time snapshot always sees the card nearly free. Operator choice (2026-11-10): bound
look-ahead by a **child budget**. v2 → review r2 (sol, SHIP WITH FIXES, `p5_review_gpu_bound_r2.md`): v3 folds F1-F8
in (marked F-n). Reviews are closed (two rounds); the remaining risk is under the gaps.
Binding for later: Docling moves to the CPU (`GPU_MODES` without `"canonical"`) only after a CPU measurement (states as
M2, canonical on CPU).

## Hard facts

- Deployed K=1, C=0. Code: `internal/ingestion/forkrun/lookahead.go` (`lookahead` :73-81, `take` :99-124, `fill`
  :137-180, `start` :199-227, `fail`, `stop`), `runner.go` (`run` :282, `canonical` closure :372-375, `r.lookahead`
  :378, `defer ahead.stop()` :379, `take` :394, `canonicalRange` :447 with its object writes :460-473, `indexRange`
  :715), wiring `internal/ingestion/service/fork_document.go:134-138`, keys `server/config/fork_sidecar_config.go:48-49,
  290-302`.
- One `Runner` per ingestor process (`Ingestor.forkRunner`, `forkOnce`, fork_document.go:44-50); the ingestor's
  workers (`ingestor.concurrent_workers` 5) run fork documents concurrently in it; the lab has one ingestor, which owns
  the card through CDI (`docker/compose.go-app.yml:119`).
- GPU children: modes `canonical` and `index` only (`canonical_bootstrap.py:245,320`). Their only runtime callers are
  `canonicalRange` (runner.go:447) and `indexRange` (:715); plan, admit, enrich and visual-graph children have no GPU
  (r2 Q1). `visioncanonical.Call` kills and reaps its child before returning (caller.go:76, process_linux.go:12-16).
- Per run, at most one GPU child that is not a look-ahead runs at a time (head canonical(n) or index(n), in turn). So
  **GPU children ≤ fork runs in the process + look-ahead calls in flight** (r2 Q1: holds in the code).
- M, GPU children = `children_canonical + children_index` (samples.tsv columns 10-11, F8; plan/admit/enrich children
  come on top): 5 peaked at 22,577 MiB (control, five documents), 6 at 23,980 (no headroom; usable 24,115), 7 hit CUDA
  OOM. Baseline held by others: 15,773 MiB, including production's `ragflow_server` (600 MiB).
- Object writes of a canonical range are idempotent (`RecordObject` OnConflict DoNothing, store.go:73-77; PutObject
  overwrites) (F3).

## Claim (F4)

With budget B=5, the GPU children of the process stay at max(B, runs) at every moment, except for the few
milliseconds while a preempted child is killed and reaped (B+1 processes; a starting child allocates no GPU memory for
about 45 s, so the extra one never adds a burst). Alone, look-ahead runs as in M (idle ≈ 0). The budget never delays
or refuses a run.

## Units

**U1 — child budget (`forkrun`, process-wide).** A `childBudget` on the `Runner` (built in `newForkRunner` from B;
nil → `Runner.lookahead` returns nil, as a nil `LookaheadLock`). Mutex (a leaf: under it only counters, the list and
non-blocking `cancel(errPreempted)` calls; `a.mu` may be held when it is taken, never the reverse), `limit` B, `runs`,
and the look-ahead calls in flight, newest last, each with its cancel func and a `cancelled` flag.
- `enter() (leave func())`: every fork run, sequential ones included. Registered in `run` before `r.lookahead` and its
  `defer leave()` placed before `defer ahead.stop()`, so it runs after every child is reaped (F6f). On `enter`, while
  `runs + (calls not cancelled) > B` and such a call exists, the newest call not cancelled is cancelled with cause
  `errPreempted` and flagged. A cancelled call stays counted until its own leave, at reap (F4). Runs are never
  refused or delayed.
- `tryAhead(cancel) (leave func(), ok bool)`: ok only if `runs + len(calls) + 1 ≤ B` (cancelled calls count, F4).
  `leave` removes the call; idempotent.
- `adopt(call)`: the run's own count now covers the call: it leaves the list and can no longer be preempted (F2).
Failure state: none of its own (in memory). A missed leave would shrink look-ahead for the process life: every grant
has exactly one leave on every exit (F1), pinned.

**U2 — look-ahead uses the budget (`lookahead.go`).**
- `fill`, per wanted range: `tryAhead` first. Denied → count `noBudget`, no look-ahead now; fall through to the `retry`
  test, never `continue` (one `tryAhead` per trigger and per retry). Granted → `a.slots.Shared` as today. Every exit
  after a grant that does not start the call leaves the budget: slot failure (then `noSlot`/`tryErrors`), unwanted or
  `!live` after the slot (release as today, then leave) (F1), and a call already cancelled by `enter` between grant
  and start (checked under `a.mu` right before `start`: release, leave, count `preempted`) (F6c).
- A started look-ahead call runs under its own `context.WithCancelCause(a.pool)`; the slot release and the budget leave
  run after the call returns (child reaped, writes done).
- `take(i)` on a started look-ahead call adopts it (U1 `adopt`) before waiting (F2).
- Preempted: `call.err != nil`, `errors.Is(call.err, context.Canceled)`, the call context's cause is `errPreempted`, and
  `a.pool` is live (F5). Then it is not an error: `fail` is not called, the call is marked `preempted`, slot released,
  budget left, `done` closed. A call that finished before the cancel keeps its result. A preemption that lands during
  the object writes forces a rerun of an idempotent range (accepted cost, F3; pinned).
- `take(i)`, after `done`: origin recorded → return the origin, no rerun (F6d). Preempted → start canonical(i) as head
  (`start(i, nil, nil)` under `a.pool`, no slot, no budget) and wait on it; its failure is an ordinary origin error and
  is never read as preemption (F6e). Count `preempted`.
- Counters log line gains `tries_without_budget`, `preempted`.

**U3 — setting.** `fork_sidecar.canonical_lookahead_children` (B), default 5, minimum 1, in the validated loop
(:290-302); `newForkRunner` builds the budget from it. B applies whatever the device.

**U4 — pins, one per cell, each mutation-tested.**
- Budget: grant at `runs + calls + 1 = B`, deny above; `enter` over budget cancels the newest not-cancelled call, only
  as many as needed, none when there is none; a cancelled call counts until its leave; `leave` idempotent; `adopt`
  removes the call and makes it unpreemptable.
- fill: denied → no slot tried, `noBudget`, one `tryAhead` per trigger; grant + slot failure → leave; grant + unwanted
  after slot → release and leave; grant + `!live` → release and leave; cancelled between grant and start → no child,
  release, leave.
- take/preemption: preempted look-ahead → rerun as head, result from the rerun, run succeeds, slot and budget released,
  workdir removed; preemption during the writes → rerun succeeds; finished before the cancel → its result used; origin
  between preempt and rerun → origin returned, no rerun; failed rerun → origin; independent non-cancel error racing a
  preempt → origin, not a rerun; adopted call is never preempted; a pool cancel is never read as preemption.
- Run: `enter`/`leave` on sequential runs too; the run's leave runs after `ahead.stop()`; K=1 or C=0 → no `tryAhead`.
- Config: default 5, minimum 1, invalid rejected; `Runner.lookahead` with a nil budget → nil; existing look-ahead test
  literals set a budget (F6g, F6h).
- Mutants: drop the deny; `≥` for `>`; no preempt on enter; preempt the oldest; `continue` after a deny; no leave on
  slot failure; no leave on the unwanted branch; leave before `ahead.stop()`; adopted call still preemptable; preempted
  call reported as the error; cause-only classification (no `context.Canceled` test).

## Measurement M2 (after deploy; M's harness `p5_measurement_m/scripts`) (F7, F8)

Config K=2, C=1, B=5. Every sample at 1 s: GPU used, `children_canonical + children_index`. States:
1. One document alone (24 ranges): idle mean ≤ 2 s; look-ahead calls granted ≥ 20.
2. Staggered: four documents; once the log shows a granted look-ahead, the fifth. Gates: `preempted ≥ 1` (the path
   ran), all five COMPLETED, no CUDA OOM, GPU children ≤ 5 in every sample except one-sample kill overlaps,
   GPU used max ≤ 23,089 MiB (M's five-child peak 22,577 + 512).
3. Five documents at once (M's loaded state): all COMPLETED, no CUDA OOM, the same two gates; other documents' per-range
   time not above M's loaded control.
Then the operator decides on enabling K=2, C=1. Restore the config and delete the throwaway dataset as in M.

## Not changed (gaps, binding)

- G-a: the budget counts children, not bytes; B=5 rests on M. Five runs without look-ahead still reach today's control
  peak, about 1.5 GiB below OOM, and production's `ragflow_server` shares the card (pre-existing). A byte-exact GPU bound
  for all children is its own design.
- G-b: a second ingestor process on the same card is not counted (per-process budget; the lab has one).
- G-c: `concurrent_workers` > B lets runs alone exceed B (pre-existing; the Claim says max(B, runs)).
- G-d: if Docling moves to the CPU, B is set again from a CPU measurement.
- Separate lab defect from M (own fix): under CUDA OOM a task message says only `docling_partial`; the cause is lost.
- G-e (code review astra, L2, suspected): a preemption landing inside the MySQL `RecordObject` insert could surface as a
  driver error that does not wrap `context.Canceled`; the range would then fail the document instead of rerunning.
  Unconfirmed; M2's preemption count and task outcomes are the check.
- G-f (M2): plan calls run before `Children.enter()` (runner.go:306 vs :384), so a run's plan child sits outside the
  budget; it holds no GPU memory (M2 s2: 31 s at 6 processes, GPU at baseline). The children gate counts canonical and
  index processes only from now on.
