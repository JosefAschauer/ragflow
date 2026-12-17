# Handover 2026-12-17x (lab session): RC-810 and RC-804 fixed on spike

This replaces 17w. **The next free register number is RC-811.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (17x: weekly 91 %, exit 0).

## Done this session

- **Prod twins checked** (read-only, `ragflow_p1@84ef07d5f6`; commit `724593589e`):
  - RC-809: no twin. Prod's `delete_user_data` holds no delete lease. This rests on that one file.
  - RC-810: no twin. Prod refuses with HTTP 400 (body code -1), 404 or 400, never 500.
  - Nothing to relay.
- **RC-810 + RC-804 fixed on spike** (`bf32a7c09f` code and pins, `4c696639ef` review follow-ups and the register).
  Unpushed, not deployed.
  - `admin.Service.DeleteUser` returns a code-carrying `userDeleteRefusal`, with the messages unchanged:
    - unknown user: 404
    - duplicate email: 400
    - active user: 400
    - admin account: 403
  - `deleteUserErrorCode` and `deleteDatasetErrorCode` map `forkrun.ErrLeaseUnavailable` to 409. This covers the run
    lease, the visual-graph fence and the detach mutex.
  - **Pins:** `TestDeleteUserPreservesAdminRestrictions` (5 cases on the real service), the
    `TestDeleteUserErrorCode/busy_run_lease` case (real `HoldGuard`), and `TestRC804_BusyRunLeaseAnswersConflict`
    (real `deleteDataset`).
  - **Mutants:** M1, M2 and M3 are all killed. Logs are in the session scratchpad and not kept.
  - **Tests:** admin, service/dataset and service are green through `wp17run.sh test`.
  - **Review:** codex Sol r1 says SHIP. F1 (comments) and F3/F5 (register) are done.
  - Tally: DONE 178, C 174, total 488.

## Next

1. Push spike only with the operator's OK. It has no upstream.
2. Lab deploy of `4c696639ef` when convenient: a binary swap, no migrate. The smoke's active-user step should now
   show code 400 (`deploy_smoke.sh` prints it).
3. Optional, Sol F4: one handler-level pin that drives the busy run lease through `Handler.DeleteUser` or
   `DeleteDatasets`.

## Observed, not registered

- `forkrun` `TestAdmissionWaitsOnHostPressure` failed once in a 4-package unit run
  (`admission_test.go:1173: w: <nil> (cold true); want admitted warm once the host freed`). It passed 3/3 with
  `-count=3` alone, and the load average was about 1.9. It is likely a load-timing flake. Prove it with a delay
  overlay before registering it (`feedback_flake_proof_by_delay_overlay.md`).

## Carried (unchanged from 17w)

- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. No pin
  for the U11c fork-guard release. The phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease`
  may be dead.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- RC-809 (lab C) is still open.
- `Mythos_session` has not been checked, and the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
- Run `codegraph sync` on the main tree.
