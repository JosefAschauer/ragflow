# Handover 2026-12-17w (lab session): RC-787 deployed to the lab

This replaces 17v. **The next free register number is RC-811.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (17w: weekly 91 %, exit 0).

## Done this session

- **Lab deploy of `6805668b33`** (binary `4e5dd488…`). Ledger checkpoint 17w has every figure.
  - Preflight: 0 active ingestion tasks, and no `artifact_enrichment` rows. 7 orphan kc rows, all `completed` and
    unclaimed. Backlog and inflight orphans: 0.
  - Backups: the DB dump `ragflow-go-lab/backups/ragflow_go.pre-rc787-20261217T215016Z.sql`, and the old binary
    `backups/ragflow_server.pre-rc787-20261217T215016Z` (`bc9f9f71…`).
  - The swap was `.new` + rename, then a recreate of api, ingestor and admin. No `--migrate`.
  - The in-container sha is OK and RestartCount is 0.
- **Smoke** (`audits/rc787_kc_delete_fence_20261217/deploy_smoke.sh` and `deploy_smoke_out.txt`; rerun it with
  `SCRATCH=<dir>`):
  - Retrieval returned 30 chunks for each of the 3 datasets.
  - The throwaway dataset delete and the throwaway inactive-user delete both left 0 rows.
  - The log scan found 0 hits for `byte drift|traceback|panic`.
  - A re-scan by the level column found 0 `error` lines and 3 start warnings, all known.
- **RC-810 registered** (lab C, Low): the admin user delete answers a refused precondition (an active user, etc.)
  with code 500. The tally is 488.
- **Cleanup:** the `rc787/{u1,u2,u3,u5,merge}` branches and their five worktrees are deleted.

## Next

1. Push spike only with the operator's OK. It is unpushed, and the spike branch has no upstream.
2. Optional fix for RC-810 and RC-804 together: map the admin delete refusals and the fork lease to 4xx/409 in
   `deleteUserErrorCode` (RC-804 also covers the dataset route), with pins.
3. Check the prod twins of RC-809 and RC-810, and relay them if they exist.

## Carried (unchanged from 17v)

- The two u2 and u3 test nits from Terra r1 are not fixed. They are optional.
- The K3, K4 and D10b timing margins are not stress-tested. The populated-table lock plans are not measured. The
  U11c fork-guard release has no pin.
- A deadlock between two first takes in phase 2 is not pinned.
- `BeginRestoreLease` and `TouchRestoreLease` may be dead API.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- `Mythos_session` has not been checked, and the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
- Refresh the main-tree CodeGraph index (`codegraph sync`).
