# Mutation record: P5 look-ahead child budget U1-U4 (2026-11-10)

Design: `p5_lookahead_gpu_bound_design.md` v3 (reviews `p5_review_gpu_bound_r1.md`, `p5_review_gpu_bound_r2.md`).
Code: `internal/ingestion/forkrun/budget.go` (`ChildBudget`: `enter`, `tryAhead`, `adopt`, `budgetCall.leave`),
`lookahead.go` (`Runner.lookahead`, `take`, `fill`, `start`, `stop`), `runner.go` (`run`: enter/leave around
`ahead.stop()`), `internal/ingestion/service/fork_document.go` (`newForkRunner`: `Children`),
`internal/server/config/fork_sidecar_config.go` (`canonical_lookahead_children`).

Method: each mutant changes one line group of committed source (`e6db6d89a`, then the X8/X10 follow-up), runs only the named pins, and is
reverted with `git checkout`. Go: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rangepar bash docker/go-lab-test.sh
-run '^(<pins>)$' <pkg>` (offline builder, `build.sh --test`), driven by one script that applies, runs and reverts in
turn. Every pin waits on events (channels, trace events, budget state) bounded by `pipeWait` (5 s); a failed pin opens
every gate and cancels before it waits, so no mutant hangs the run (M5's spinning fill is detected by the bounded wait
for the fill's return).

Implementation notes against the design text (no behaviour beyond it):
- The budget type is exported (`forkrun.ChildBudget`, `NewChildBudget`) because `newForkRunner` (package `service`)
  builds it; its methods stay unexported. The `Runner` field is `Children`.
- `tryAhead` returns the call's budget entry (`*budgetCall`) instead of a bare leave func, so `adopt` can name it;
  `budgetCall.leave` is the design's idempotent leave.
- `adopt` of a call an entry already cancelled keeps it in the list until its own leave (F4: a cancelled call stays
  counted until it is reaped); an uncancelled call leaves the list at adoption (F2).

## Input shapes and pins

| Row | Input shape | Code path | Pin |
|---|---|---|---|
| B1 | B=3, one run: grants at 2, 3 (= B), denial at 4, grant after a leave | `tryAhead` bound | `TestChildBudgetGrantsUpToTheLimit` |
| B2 | B=3: entry that fits; entry over B with two calls; second entry; entry with none left | `enter` preempts the newest uncancelled, only as needed, none when none | `TestChildBudgetEntryPreemptsTheNewestUncancelledCalls` |
| B3 | B=2: cancelled call in flight, then its leave | cancelled call counts until its leave | `TestChildBudgetCountsACancelledCallUntilItsLeave` |
| B4 | double run leave, double call leave | leaves idempotent | `TestChildBudgetLeavesAreIdempotent` |
| B5 | adopt uncancelled call, then entry over B; adopt cancelled call | adopt removes and protects; cancelled stays counted | `TestChildBudgetAdoptedCallIsNeverPreempted` |
| F1 | B=1 with one run: fill | denial: no slot tried, `noBudget` 1, fill returns | `TestADeniedBudgetTriesNoSlot` |
| F2 | grant, slot held elsewhere / slot try error | grant + slot failure leaves | `TestAGrantWithoutASlotLeavesTheBudget` |
| F3 | grant, head takes the range during the slot try | unwanted after slot: release, leave | `TestAGrantNoLongerWantedReleasesAndLeaves/the_head_took_the_range` |
| F4 | grant, origin recorded during the try (slot taken) / pool cancelled during the try (try fails) | `!live`: release (if held), leave | `TestAGrantNoLongerWantedReleasesAndLeaves/an_origin_…`, `…/the_pool_was_cancelled` |
| F5 | grant, an entry preempts it during the slot try | cancelled between grant and start: no child, release, leave, `preempted` 1 | `TestAGrantPreemptedBeforeItsStartStartsNoChild` |
| T1 | K=2 C=1 B=2, run entry while range 1's look-ahead child runs | preempted → rerun as head; output = sequential; slot, budget, workdir released | `TestAPreemptedLookaheadRerunsAsTheHead` |
| T2 | entry after the child returned, at the object writes | write-phase preemption reruns | `TestAPreemptionAtTheObjectWritesReruns` |
| T3 | entry lands while the finished call releases its slot | finished before the cancel keeps its result | `TestACallFinishedBeforeThePreemptKeepsItsResult` |
| T4 | preempted call adopted by take, origin recorded at its slot release | origin returned, no rerun | `TestAnOriginAfterThePreemptIsReturnedWithoutARerun` |
| T5 | preempted, rerun fails | rerun failure is the origin | `TestAFailedRerunIsTheOrigin` |
| T6 | preempted, call returns a non-cancel error | independent error is the origin, no rerun | `TestAnIndependentErrorRacingAPreemptIsTheOrigin` |
| T7 | take adopted range 1's look-ahead, then an entry over B | adopted call never preempted | `TestAnAdoptedLookaheadIsNeverPreempted` |
| T8 | preempted, then the pool cancelled before the call returned | pool cancel never read as preemption | `TestAPoolCancelIsNeverReadAsAPreemption` |
| R1 | K=1 C=0 sequential run; K=2 C=1 run | every run enters while its canonicals run, leaves at return | `TestEveryRunEntersTheChildBudget` |
| R2 | index error with a look-ahead in flight | run's leave after `ahead.stop()` | `TestARunLeavesTheBudgetAfterItsLookaheadIsReaped` |
| R3 | no lock / no budget / K=1 / C=0 | look-ahead off (no fill, no budget ask) | `TestLookaheadOffRunsTodaysInterleaving` (new row "no budget") |
| C | B default, 1 and 7 accepted, 0, -1, "3", 2.5 rejected | config | `TestForkSidecarCanonicalLookahead` |

Existing look-ahead pins (`lookahead_test.go`, R1-R22 of `p5_range_parallel_mutation.md`) run with the default
budget (B=5, set in `pipeRunner` and the R22 literal) and stay green.

## Mutants

Design mutants (v3 U4 list):

| Mutant | Change | Killed by |
|---|---|---|
| M1 | drop the deny (`tryAhead` always grants) | B1, F1 |
| M2a | `>=` for `>` in `tryAhead` | B1 |
| M2b | `>=` for `>` in `enter` | B2 (an entry that fits cancelled a call) |
| M3 | no preempt on `enter` | B2, T1 |
| M4 | preempt the oldest | B2 |
| M5 | `continue` instead of `return` after a deny | F1 (the fill never returned: bounded wait, 5 s) |
| M6 | no leave on slot failure: no free slot / try error (M6b) | F2 (each subtest) |
| M7 | no leave on the unwanted branch | F3, F4 "an origin was recorded" |
| M8 | run's leave before `ahead.stop()` (defer order swapped) | R2 (the killed look-ahead saw 0 runs) |
| M9 | adopted call still preemptable (`adopt` a no-op) | B5, T7 |
| M10 | preempted call reported as the error | T1, T2 |
| M11 | cause-only classification (no `context.Canceled` test) | T6 |

Further mutants, one per remaining cell:

| Mutant | Change | Killed by |
|---|---|---|
| X1 | classification without the live-pool test | T8 |
| X2 | `take` tests `preempted` before the origin | T4 |
| X3 | no preemption check between the grant and the start | F5 |
| X4 | no leave on `!live` with a failed try | F4 "the pool was cancelled" |
| X5 | preemption read from the cause alone after the slot release | T3 |
| X6 | `Runner.lookahead` without the nil-budget test | R3 "no budget" (nil budget dereferenced) |
| X7 | the run never enters the budget | R1 (both subtests) |
| X8 | no origin check after the rerun | T5 (first run survived; see below) |
| X9 | `tryAhead` counts only uncancelled calls | B3 |
| X10b | run leave without `sync.Once` | B4 |
| X10c | call leave pops the newest instead of removing itself | B4 |
| C1 | `canonical_lookahead_children` defaults to 0 | C |
| C2 | `canonical_lookahead_children` 0 accepted | C |

First run: X8 and X10 survived. X8 (post-rerun origin check removed) was covered by the run's admission check: the
range's index was not admitted, so the run returned the origin anyway (as N2 in `p5_range_parallel_mutation.md`).
T5 now runs with a progress reporter, which reads the range's result before the admission; X8 then dereferences the
missing result and fails. X10 removed a `left` flag from the call's removal; the removal finds the call by identity,
so the flag was redundant and is deleted from the code (X10b and X10c pin both leaves instead).
The deny branch then returned only through the retry test, whose `retry` flag cannot be set while the fill holds
`a.mu` from clearing it to the ask; it now returns directly (same behaviour), and M1 and M5 were rerun against it:
both killed by the same pins.

All 26 mutants killed (13 rows for the design's 11, M2 and M6 split in two each; 13 further). The new pins ran 10 times under `-race` (`-count=10`) with no failure
and no data race; the full forkrun package under `-race` shows only the two pre-existing failures
`TestIndexReturnsTheGatewayCacheRefusals` and `TestIndexChecksTheResultsTOCAgainstTheAdmittedPoint` ("lease lost").
