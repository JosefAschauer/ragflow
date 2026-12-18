# Handover 2026-12-18e (lab session): restore-lease question settled, RC-798 escalated

This replaces 18d. **The next free register number is still RC-812.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18e: weekly 92 %, exit 0, headroom +6.5).

## Done this session

- The carried item "`BeginRestoreLease` and `TouchRestoreLease` may be dead" is settled: **keep both**, with no code
  change. The note is in `rc787_kc_delete_fence_20261217/rc805_design.md` "Not addressed" (commits `8c548e614b` and
  `0ca2fe5fa0`).
  - Upstream's `ee-sync` commit `72ea8b06dd` added them. Its `arch_test.go` whitelist names the only production caller,
    `internal/service/datasetcontent`. That package is not in this tree and not in upstream `origin/main`.
  - Upstream `origin/main` and `v1.1.0` still carry both functions.
- **RC-798 (class A, fix before go-live) was escalated to the operator in chat.** `Mythos_session` is still not live:
  ListAgents on 18e showed only the prod session and two cloud sessions. Do not draft the plan here unless the operator
  says so.

## Next (in this order)

1. RC-798: act on the operator's answer, either send the plan request to `Mythos_session` or plan it here.
2. Guards on deployed code:
   - The K3, K4 and D10b timing margins (about 200 ms each). Use the delay-overlay method, not `-count`.
   - The phase-2 first-take deadlock pin.
   - The RC-804 handler-level twin. `Handler.DeleteUser` (`internal/admin/handler.go:338`) runs a fork guard that
     reads the global `engine.Get()`. That global has no test setter, so a pin needs a test seam first. That makes it
     a small design unit, not just a test.
3. Re-read each entry's current register status before taking it: the 17j list (RC-334 (e), RC-68, RC-748/749,
   RC-771, the U7d D3 mutant, RC-775 and RC-767). Several may be waiting on prod.
4. Also carried: the u2 and u3 Terra r1 test nits, the lock plans for populated tables, and the `forkrun`
   `TestAdmissionWaitsOnHostPressure` flake from 17x. Prove that flake with a delay overlay before registering it.

## Standing

- Prod's next item is RC-807 (the Infinity `delete_idx` window). Expect a relay from them.
- Push and deploy each need the operator's OK.
- The operator's `AGENTS.md` change stays unstaged.
- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test …`
  (the host has no `ld.lld`).
