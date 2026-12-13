# RC-650 X5 fix round 2 (lead, 2026-12-13, session 13za): test-only, operator-approved after the round cap

Review: `rc650_x5_diff_review_neon_r2.md` (Neon, SHIP, R2-1..R2-3). The operator chose a test-only fix round; it gets no
further review round. Acceptance is the gate. Everything in `rc650_x5_implementer_brief.md` (hard facts, rules, scope
allowlist, stop rule) and `rc650_x5_fix_r1_brief.md` still binds. **No production code changes.** Only the three X5 pin
files change: `service/rc650_x5_test.go`, `task/rc650_x5_test.go`, `task/rc650_x5_qdrant_integration_test.go`.

## Hard facts (lead-verified at `99d45108bd`, this session)

- Worktree `/home/jo/rf/ragflow_go-rc650x5`, branch `rc650/x5`, HEAD `99d45108bd` (commit C). Clean except the
  untracked `.codegraph/` and `.serena/`; never stage either. `S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`,
  `EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x5-evidence`, mutants in `$EV/mutants/`.
- Lead `x5_gate.sh unit` at C: `ok` for tk, sv, kc and en.
- The gate's `MUT_CELLS` now lists 39 mutants; the lead edited it, and you never edit the gate. The lead put three
  patches in `$EV/mutants/`, each confirmed to SURVIVE the C pins (`unit <key>` printed `ok` with the patch applied):
  `sv-slot-root-child` (`ingestion_service.go:740`: the slot gets `context.WithCancel(taskRootCtx)`, not `leaseCtx`),
  `sv-stale-no-detach` (`fork_document.go:440`: `context.WithoutCancel(ctx)` replaced by `ctx`) and
  `tk-delete-no-dataset` (`fork_compile_run.go:226`: the 4th `DeleteChunks` argument becomes `""`).
  You write two more patches: `tk-structure-not-canonical` and `tq-no-available-default` (step 4).
- The lease loss CAN be driven in a test. `TestLostRunLeaseCancelsTheRunningAttempt`
  (`service/fork_run_lease_context_test.go:169-206`) runs `handleAndExecute` inside `synctest.Test` with
  `useRunLocks(... fakeForkLock{acquire: true, renew: false})`, and the lease lapses in fake time after
  `forkrun.RunLeaseTTL`. This refutes the 13z claim that a forkrun seam is needed.
- `x5Engine.DeleteChunks` (`task/rc650_x5_test.go:266`) records `indexName` but ignores the 4th argument (`datasetID`).
- The structure compile writes `compile_kwd` = `enginetypes.CanonicalCompilationKind(...)` (`component.go:462`), which
  is `"graph"` for structure (`engine/types/compilation.go:12-14`). The Qdrant chunk store defaults
  `available_int` to 1 when it is nil (`engine/qdrant/chunkstore.go:312-314`).

## Changes (pins only)

1. **R2-1, P59, new cell in `TestRC650X5P59_DiscardAndStaleDelete`:** "a lost run lease: the discard deletes nothing".
   Inside `synctest.Test`, follow `TestLostRunLeaseCancelsTheRunningAttempt`'s fixture (`renew: false`). The compile
   fills the record (`x5Fill`) and then blocks until its ctx is done (the lapse), returning an error, so a discard
   site runs after the lease is lost. Assert no delete call of any id, and the task left for redelivery as that test
   asserts. If the `x5NewRun` fixture cannot run inside a synctest bubble (goroutines or timers created outside it),
   build the cell from the `TestLostRunLeaseCancelsTheRunningAttempt` fixture plus the X5 deleter and compile
   seams. It must kill `sv-slot-root-child`. Keep the F1 identity cell.
2. **R2-2a, P59, `TestRC650X5P59_SlotAndRecord`:** a cell that calls `deleteForkCompileStale` with a CANCELLED ctx on a
   slot whose lease ctx is live, and asserts exactly one delete of `x5Stale` whose recorded ctx is live and has a
   deadline. It must kill `sv-stale-no-detach`.
3. **R2-2b, P54, `TestRC650X5P54_DeleteForkCompileIDs`:** record the 4th argument in `x5Engine.DeleteChunks` and assert
   that it equals `x5KB` on every page. It must kill `tk-delete-no-dataset`.
4. **R2-3 (NIT), P54 and P53 structure cells.** In P54's structure cell, assert `compile_kwd == "graph"` on every
   inserted row. Write the patch `tk-structure-not-canonical`: at `component.go:462`, `compileKWD := kindOrVariant(p)`
   (no canonicalisation). In P53, make the visibility check `row["available_int"] != float64(1)` (error) for both
   kinds. Write the patch `tq-no-available-default`: remove the nil default at `chunkstore.go:312-314`. If the P53
   assertion change makes the `tree` cell fail on unmutated code, stop and report it; do not weaken the check.

## Commands (stop rule: at most three cycles per step)

1. Write the pins. For each of the three lead patches: `git -C $WT apply $EV/mutants/<id>.patch`, run
   `bash $S/x5_gate.sh unit <sv|tk>`, which must STOP with the new cell failing (RED). Copy the STOP line, then
   `git -C $WT checkout -- internal`.
2. `bash $S/x5_gate.sh go`, `bash $S/x5_gate.sh unit` (all four keys), `bash $S/x5_gate.sh qdrant`.
3. Commit D, staged by name: "test(ingestion): RC-650 X5d review r2 pins (lease loss, stale detach, dataset id,
   structure kind)". The body names R2-1..R2-3. Trailers: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`
   and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3`. Do not amend A, B or C.
4. Write the two patches (edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- internal`).
5. `bash $S/x5_gate.sh mutants`: it must print `39/39`.

## Report

Commit D id; the three RED STOP lines; the verbatim gate lines of steps 2 and 5; Brief challenges; failures in the
fixed shape (UNIT, VERDICT, REASON, EVIDENCE, SCOPE).
