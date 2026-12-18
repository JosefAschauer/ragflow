# Handover 2026-12-18a (lab session): RC-811 admission race fixed

This replaces 17z. **The next free register number is RC-812.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18a: weekly 91 %, exit 0).

## Done this session

- **Push:** the operator said not to push spike yet (18a). It still has no upstream.
- **RC-811 registered and DONE** in `801d7f980c` (spike, unpushed, not deployed). The carried
  `TestAdmissionWaitsOnHostPressure` flake was a product race, not a test-timing issue:
  - `progressRule` decided no-progress or cold on a second reading, taken after `admitIdle`'s. When the host freed
    between the two, a fitting head ran cold. The fix admits what fits the final reading first (`admitFitting`).
  - The delay-overlay proof failed 10/10 on the old code with the flake's message and passed 10/10 with the fix.
    The new pin's cell 4 kills the mutant 5/5.
  - `./internal/ingestion/... ./internal/service/dataset/ ./internal/admin/` all pass. Sol r1: SHIP. The residual
    notes (two optional cells, the file-wide failure-path read race) are in the RC-811 entry.
  - Register: the RC-811 entry, a recount line (DONE 179, total 489), and next free RC-812.

## Next

1. Push spike only with the operator's OK.
2. Deploy RC-811 to the lab together with the next batch. It is not urgent: a fitting head ran cold, and nothing
   over-admitted.

## Carried (unchanged from 17z, minus the forkrun flake)

- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. No pin
  for the U11c fork-guard release. The phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease`
  may be dead.
- No handler-level twin pin for the RC-804 user route (`Handler.DeleteUser` needs `engine.Get()`).
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- RC-809 (lab C) is still open.
- `Mythos_session` has not been checked, and the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
- Run `codegraph sync` on the main tree.
- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test …`
  (the host has no `ld.lld`).
