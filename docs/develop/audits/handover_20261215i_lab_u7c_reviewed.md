# Handover 2026-12-15i (lab session): U7c built, reviewed and folded (d918ad8d5a); U7d brief next

This replaces 15h. The next free register number is still **RC-768**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every fan-out. At 15i: day 3, weekly 63 % against an allowance
of 66.7 (headroom +2.2), so ok but tight. Expect a STOP soon if the next unit is expensive.

## Done this session

- **U7c built** by a Sonnet implementer: `a4b71ec221`, 14 cells, 17/17 mutants, 6 brief challenges (all accepted;
  see the trial record).
- **Lead re-check:**
  - gate on `a4b71ec221` ok (`build-wp17/u7c-lead/`);
  - Serena `find_referencing_symbols` on the seven step-1 symbols (main tree; for these files it matches the base
    except U7a's `event.go` additions): every caller is in the diff, no method values, and no deleted name remains in
    the worktree;
  - main-tree `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`, unchanged.
- **Sol r1 diff review: ACCEPT WITH FIXES** (`audits/rc649_u7c_diff_review_sol_r1.md`, with the lead disposition).
  Production code is clean. F1-F3 are Low, test-only pin gaps (T4m ctx, T7 covering 2 of 8 `after()` sites, T5
  retraction).
  - Folded by the implementer into **`d918ad8d5a`** on `rc649/u7`. This is the amended U7c commit and replaces
    `a4b71ec221`.
  - 4 new mutants were added to `u7c_gate.sh` `MUT_CELLS`. Each SURVIVED on the old pins and is KILLED on the new
    ones.
  - Lead re-gate on `d918ad8d5a` (`build-wp17/u7c-lead2/lead_gate.out`): go, unit du/kcu, it di and the controls ok;
    **mutants 21/21 KILLED**.
  - Known gap: the batch nil-engine notify order cannot be pinned, because no store writes happen there.
- Trial-record entry for U7c added.
- **Prod relay:** RC-643 is LIVE in prod (`90d3b77d7e`, 13:26Z, `task.flow_id` on prod MySQL). This is recorded in the
  register entry and the prod session was acked. Lab class D; the `flow_id` adoption decision stays open.
- Prod memory notice: `reference_verify_gate_invocation.md` has the worktree repair recipe
  (`rtk proxy git worktree repair`). The lab rule is unchanged: never use `--relative-paths`.
- Commits:
  - main tree: `8c096bd6f9` (review record, gate ids, trial entry, RC-643 note) plus this handover;
  - `rc649/u7`: `d918ad8d5a`.

## Next

1. **U7d brief** (design member M6; `rc649Publisher` comes from U7c, now with `EnqueueTx` and `EnsureScheduled`).
   Base it on `d918ad8d5a`. Binding lessons from U7b and U7c:
   - name the third-party waiters of every hold a cause transaction keeps while it waits on kc (RC-767);
   - every order or placement cell enumerates **every** site of its form, counted in the code, with one mutant per
     form, not per cell (U7c F2: the brief named 2 sites, the code had 8);
   - a ctx-bound cell asserts the ctx each store write saw (U7c F1).
   - Brief review: Terra or Sol r1. Then the dry run, then the implementer.
2. Later:
   - the U7 deploy checklist, which gains RC-767's hold measurement;
   - T6 (S8, Qdrant) at the U7 merge;
   - RC-383.

## Carried

- RC-68's deferred live checks run at the P-SYNC syncer deploy.
- RC-748/749: their prod classes are still to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is about 19.6 KB; compacting it is due.

## Housekeeping

- The operator's `AGENTS.md` change stays unstaged.
- `rc649/u7` log: `d918ad8d5a` U7c (folded), `39d1fa0c27` U7b F2 fold, `3231e9398e` U7b, `9fbe41cb2f` U7e1,
  `c0d2d99842` RC-763, `f7fd9ea5a7` U7a, `ce24ad0e3f` RC-762. Not merged; U7 merges and deploys as a whole.
- Next session: opus/medium was enough for the lead work in this session.
