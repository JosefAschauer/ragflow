# Handover 2026-12-18d (lab session): RC-811 + RC-809 deployed, spike pushed

This replaces 18c. **The next free register number is still RC-812.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (18d: weekly 92 %, exit 0).

## Done this session (operator OK: push + deploy)

- Spike was pushed to `fork` for the first time. It tracks `fork/spike/go-qdrant-rc1` and sits at `c43a68613e`.
- RC-811 and RC-809 are deployed to the lab: binary `546d0133…` (`a2a8176bad`), with no `--migrate`.
  - Backups: `backups/ragflow_server.pre-rc811-20261218T085814Z` (`2174879f…`) and
    `ragflow_go.pre-rc811-20261218T085814Z.sql`.
  - The smoke is green: `audits/rc811_809_deploy_20261218/deploy_smoke_out.txt`.
  - The ledger entry is 18c.
- Prod relay recorded in the register: RC-806 is FIXED and live, and RC-777 B1 is live (prod main `16209f5c85`).
  RC-808 is unchanged. No recount. The prod session got an ack.

## Next

- Prod's next item is RC-807 (Infinity delete_idx window). Expect a relay from them.
- Work the carried list. Push and deploy each need the operator's OK again.

## Carried (unchanged from 18c)

- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. The
  phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease` may be dead.
- No handler-level twin pin for the RC-804 user route (`Handler.DeleteUser` needs `engine.Get()`).
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- The RC-798 plan request to `Mythos_session` (that session is not live).
- The operator's `AGENTS.md` change stays unstaged.
- Test runner: `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test …`
  (the host has no `ld.lld`).
