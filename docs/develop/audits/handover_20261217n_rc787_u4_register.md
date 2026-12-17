# Handover 2026-12-17n (lab session): RC-787 U4 register record done; pre-merge decisions next

This replaces 17m. The next free register number is **RC-804**. The 12c rules still apply: scripted steps, Sonnet
for coding agents, Terra or Sol for round 1, Neon for round 2. Run `python3 ~/.claude/tools/daily_budget.py` before
every launch (at 17n: weekly 87 %, exit 0).

## Done this session

- **U4 register and ledger**:
  - `0adf39715d`: the register record and ledger checkpoint 17n.
  - The follow-up commit with this handover: Terra r1 fixes F1-F4.
  - Review: `audits/rc787_kc_delete_fence_20261217/review_u4_register_r1.md`, SHIP WITH FIXES. F5 (adding the U3
    line numbers) was skipped. No round 2.
  - What the register now holds:
    - RC-787, RC-777 and RC-792 carry the fix status "implemented, unmerged". Their classes stay C until the merge.
    - Residuals:
      - R2 → RC-792;
      - R8 and the admin 500 → RC-777;
      - R10 → RC-751 (with G4u);
      - R12 → RC-734;
      - R6 → RC-697 and RC-715 (line fix);
      - R7/R11 → RC-668 (narrowed);
      - R1 and RC-803 → RC-773.
    - **New RC-803** (lab C provisional, branch-introduced by the U1 kc-row guard):
      - Scope: an unstamped task with compile variants, on the user route only, inside RC-773's window.
      - Effect: the hook's `EnqueueTx` finds no kc row, so the task stays RUNNING and is nacked. The pipeline then
        re-runs up to MaxDeliver 16.
      - The dataset route is not reached: the task row is gone, so `MarkCompleted` fails before the hook.
      - Static only. Not read: whether a re-run fails earlier on the missing KB row.
    - Admin 500: `internal/admin/handler.go:346` maps U3's busy and lost-lease refusals to 500. The plan only asked
      for 409 on the dataset route, so this is recorded as an RC-777 residual, not as a defect.
  - Tally: 481 (C 176).

## Next

1. **Pre-merge decisions** (operator, or judge them yourself under the autonomy rule; neither needs prod):
   - RC-803: make the completion terminal on `errDatasetNotScheduled` for a missing KB row (fail and ack), or
     accept it alongside RC-773. If it is fixed, it is a small unit on top of U1/U2. `ingestion_service.go` is
     identical on U1, U2 and U3.
   - Admin 500: map `ErrDatasetLeaseBusy`, `ErrDatasetLeaseLost` and `dao.IsLockConflict` to `CodeConflict` in
     `Handler.DeleteUser`, mirroring `deleteDatasetErrorCode` (`crud.go:66-72` on U2). This would be a small U3
     follow-up with a pin.
2. **Merge and integration plan** for `rc787/u2` and `rc787/u3`, both based on U1 `12b7d425a4`. Their production
   files are disjoint. Push only with the operator's OK. After the merge, move RC-787, RC-777 and RC-792 to DONE
   for the delete routes.
3. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Carried (unchanged)

- The K3/K4/D10b timing margins (~200 ms) are not stress-tested. The populated-table lock plans are not measured.
  The U11c fork-guard release has no pin.
- The U3 worktree's CodeGraph index is stale: run `codegraph sync` in `/home/jo/rf/ragflow_go-rc787u3`. Keep the
  untracked `.serena/` in `-rc787u2` out of staging.
- From 17j:
  - RC-334 (e);
  - RC-68's deferred live checks;
  - RC-748/749's prod classes;
  - RC-771's lab residual;
  - the U7d D3 mutant;
  - RC-775's trigger items;
  - RC-767's measurement (needs the operator's OK).
- `Mythos_session` was not checked, and the RC-798 plan request is still unsent. Prod has not been told about
  RC-803; it is lab-only, so no relay is needed.
- The operator's `AGENTS.md` change stays unstaged.
