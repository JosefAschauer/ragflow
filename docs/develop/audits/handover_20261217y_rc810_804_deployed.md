# Handover 2026-12-17y (lab session): RC-810 and RC-804 deployed to the lab

This replaces 17x. **The next free register number is RC-811.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (17y: weekly 91 %, exit 0).

## Done this session

- **Lab deploy of `4c696639ef`** (binary `2174879f…`, LLD 20.1.8). The ledger's 17y checkpoint has every figure.
  - Backups: the DB dump `ragflow-go-lab/backups/ragflow_go.pre-rc810-20261217T221053Z.sql` and the old binary
    `backups/ragflow_server.pre-rc810-20261217T221053Z` (`4e5dd488…`).
  - The in-container sha is OK in all three containers. RestartCount is 0.
- **Smoke** (output in `audits/rc810_804_deploy_20261217/deploy_smoke_out.txt`):
  - Retrieval: 30 chunks for each of the 3 datasets.
  - The throwaway deletes left 0 rows.
  - The active-user delete now answers body code 400 (it was 500).
  - The log scan found 0 hits, 0 errors and 0 restarts.
- **Register:** the RC-804 and RC-810 entries record the deploy. No recount: DONE 178, C 174, total 488.

## Next

1. Push spike only with the operator's OK. It has no upstream.
2. Optional, Sol F4: one handler-level pin that drives the busy run lease through `Handler.DeleteUser` or
   `DeleteDatasets`.

## Observed, not registered (from 17x)

- `forkrun` `TestAdmissionWaitsOnHostPressure` failed once in a 4-package unit run and passed 3/3 alone. It is likely
  a load-timing flake. Prove it with a delay overlay before registering it.

## Carried (unchanged from 17x)

- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. No pin
  for the U11c fork-guard release. The phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease`
  may be dead.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- RC-809 (lab C) is still open.
- `Mythos_session` has not been checked, and the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
- Run `codegraph sync` on the main tree.
