# Handover 2026-12-17o (lab session): RC-787 pre-merge decisions done; merge plan reviewed; M0 next

This replaces 17n. The next free register number is **RC-805**. The 12c rules still apply: scripted steps, Sonnet for
coding agents, Terra or Sol for round 1, Neon for round 2. Run `python3 ~/.claude/tools/daily_budget.py` before every
launch (at 17o: weekly 87 %, exit 0).

## Done this session

- **Admin 409 (RC-777 residual):** fixed on `rc787/u3@e6e7978e63`.
  - `deleteUserErrorCode` in `internal/admin/handler.go` maps `ErrDatasetLeaseBusy`, `ErrDatasetLeaseLost` and
    `dao.IsLockConflict` to `CodeConflict`.
  - Pin: `TestDeleteUserErrorCode`. Mutants M1 and M2 were killed.
  - Gate: `unit au` green.
  - Review: Terra r1 (`audits/rc787_kc_delete_fence_20261217/review_admin409_r1.md`). Codex said SHIP WITH FIXES;
    the reviewing agent downgraded it to SHIP.
  - Its F1 is registered as **RC-804** (C): a busy fork run lease answers 500 on both delete routes, and it existed
    before this branch. The lead verified it; the dataset route's call is at `crud.go:647` on u2, not `:617`.
  - F2 is open and moved into M0: reverting `handler.go:349` to `CodeServerError` fails no test, so that mutant
    survives today.
  - `TestDeleteUserErrorCode` is not in the gate's `CITED` yet, so `unit au` does not enforce it by name.
- **RC-803:** decided as C, accepted with RC-773.
  - Lead read: a redelivered run fails at `LoadFromIngestionTask` because the knowledgebase row is gone. It ends
    FAILED and acked, so the worst case is one extra delivery, not 16 runs.
  - RC-773's lab fix must also delete late task rows, which closes RC-803 too.
  - The register is updated (17o notes in RC-773, RC-777 and RC-803, and the summary). Tally: 482 (C 177).
- **Merge plan:** `audits/rc787_kc_delete_fence_20261217/merge_plan.md`.
  - Terra r1 SHIP WITH FIXES (`review_merge_plan_r1.md`). F1, F2, F4 and the nit are folded in within the
    reviewer's own scope.
  - **M0 (F3's answer) is new and unreviewed.** It now starts with a shape table (four orders, including the
    stale-snapshot ones), then a placement and import-cycle check, then gate `CELLS`/`ALL_MUT`/`CITED` updates.
    The table and the brief get a Terra review before any code.
  - The advisor's post-review corrections are applied: the RC-803 sentence about 16 runs is struck, the `markFailed`
    outcome is labelled "not read", and the RC-804 line is corrected and added to the summary block.
  - The trial merges onto spike are clean. Spike's newer commits are docs-only.
- Commits: `cab87aad93` (register, plan, admin review) and this handover's commit (plan r1 fold, review file,
  handover).

## Next

1. **M0** (plan §2): the shape table first, then a Terra review, then the cross-route cells, which race a dataset
   delete against a user delete on the same dataset.
   - Work on a new branch `rc787/u5` = u3 + u2, in a new worktree `/home/jo/rf/ragflow_go-rc787u5`; run
     `codegraph init` there.
   - Implementer: Sonnet, with scripted steps. The brief must first verify the exact entry names (dataset delete
     service function, pause points) against the code; the plan names them loosely. Review: Terra.
2. Then M1-M5 per the plan, and the lab deploy (§4) after that. Push only with the operator's OK.
3. Optional, carried: a Sol review of the RC-783/796/797/798 and RC-777/334 entry text.

## Carried (unchanged from 17n)

- The K3/K4/D10b timing margins are not stress-tested. The populated-table lock plans are not measured. The U11c
  fork-guard release has no pin.
- Run `codegraph sync` in `-rc787u3`.
- Keep the untracked `.serena/` in `-rc787u2` and `-rc787u3` out of staging.
- The 17j carried list still stands: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- `Mythos_session` was not checked, and the RC-798 plan request is still unsent. RC-803 and RC-804 are lab-only, so
  no prod relay is needed.
- The operator's `AGENTS.md` change stays unstaged.
