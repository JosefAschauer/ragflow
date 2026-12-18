# Handover 2026-12-18c (lab session): fork-guard release pinned

This replaces 18b. **The next free register number is still RC-812.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18c: weekly 92 %, exit 0).

## Done this session

- Carried item closed: the fork-guard release pin. It is a test-only change in
  `internal/service/rc809_fork_guard_release_test.go`, on spike, unpushed.
  - An opt-in helper, `rc787uEnv.forkDataset`, sets up the fork-profile row and `forkmode.Set(true)`. It also installs
    a stateful `forkrun.RunLocks` table and restores both in Cleanup.
  - There are two cells: the U11c revoke failure and the RC-809 leased-seam panic. Each asserts that the guard took
    `doc-kb-1`'s run lease and that `HoldRunLease` can take it again.
  - Mutation check: with the `forkGuard.Release()` removed from the `preStage` defer, both cells fail and every
    earlier pin passes.
  - `./internal/service/`, `./internal/service/dataset/` and `./internal/admin/` pass. Sol r1: SHIP, no findings.
- Register: the RC-809 residual and the RC-787 U2/U3 "no pin" note are both closed. No tally change.

## Next

1. Push spike only with the operator's OK. It has no upstream.
2. Deploy RC-811 and RC-809 to the lab together with the next batch. Neither is urgent. This pin changes no code.

## Carried

- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. The
  phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease` may be dead.
- No handler-level twin pin for the RC-804 user route (`Handler.DeleteUser` needs `engine.Get()`).
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- The RC-798 plan request to `Mythos_session` (that session is not live).
- The operator's `AGENTS.md` change stays unstaged.
- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test …`
  (the host has no `ld.lld`).
