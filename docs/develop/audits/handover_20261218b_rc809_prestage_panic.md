# Handover 2026-12-18b (lab session): RC-809 pre-stage panic fixed

This replaces 18a. **The next free register number is RC-812.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18b: weekly 92 %, exit 0).

## Done this session

- **RC-809 DONE** in `e065e4ea61` (spike, unpushed, not deployed). `preStage` (`internal/service/user_delete.go`)
  installs one success-flag defer right after `newDeleteLeaseKeeper`. Before it hands the guard to `DeleteTx`, any
  exit, a panic included, releases the fork guard (nil-checked) and then the keeper. The dataset route already had
  this shape (`crud.go:636-653`), so it has no twin gap.
  - Pins: `internal/service/rc809_user_delete_panic_test.go` (two cells). Both fail on the old code with "kb-1 still
    holds a lease". `./internal/service/ ./internal/service/dataset/ ./internal/admin/` pass. Sol r1: SHIP.
  - Residual (Low): the fixture has no fork-profile dataset, so neither pin releases a real fork guard. This is now
    carried together with the U11c fork-guard release pin below.
- Register: the RC-809 entry, an 18b recount line (DONE 180, C 173, total 489), and the stale "all records" cell
  corrected from 488 to 489.
- `codegraph sync` done on the main tree (it was already up to date).
- `Mythos_session` is not among the live peers (ListAgents 18b), so the RC-798 plan request is still unsent.

## Next

1. Push spike only with the operator's OK. It has no upstream.
2. Deploy RC-811 and RC-809 to the lab together with the next batch. Neither is urgent.

## Carried

- One pin for the fork-guard release on both paths: the U11c failure path and the RC-809 panic path. It needs a
  fork-profile dataset in the `rc787u` fixture and should assert the document run lock can be taken again.
- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. The
  phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease` may be dead.
- No handler-level twin pin for the RC-804 user route (`Handler.DeleteUser` needs `engine.Get()`).
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- The RC-798 plan request to `Mythos_session` (that session is not live).
- The operator's `AGENTS.md` change stays unstaged.
- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test …`
  (the host has no `ld.lld`).
