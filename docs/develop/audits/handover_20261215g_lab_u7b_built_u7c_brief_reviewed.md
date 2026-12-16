# Handover 2026-12-15g (lab session): U7b built (3231e9398e, not yet lead-rechecked); U7c brief reviewed and folded

This replaces 15f. The next free register number is **RC-767**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every fan-out. At 15g: day 3, weekly 61 % against an allowance of
66.7, so ok.

## Done this session

- **U7b built** by the Sonnet implementer: commit **`3231e9398e`** on `rc649/u7` (worktree
  `/home/jo/rf/ragflow_go-u7`, base `9fbe41cb2f`). 16 files, +1298 −114. Clean apart from the untracked
  `.codegraph/` and `.serena/`.
  - Implementer's gate on the final HEAD: `go`, `unit` su/isu/kcu and `it si` ok. **Mutants 24/24 KILLED**
    (`build-wp17/u7b-evidence/mutants.tsv`). No STOP. Step-2 RED lines are in `u7b-evidence/step2/`.
  - **Brief challenges the implementer raised.** The lead has not judged them yet. Each needs a decision at the
    re-check:
    1. L1g(a): the gate's CAS re-touches `ingestion_task` after the kb read, so it uses `AssertFirstTouches` rather
       than `AssertSequence`. The hook-dropped mutant is still killed.
    2. N2 seeds the kc row, because otherwise `OnlyIfScheduled` no-ops and the mutant survives.
    3. P11(a): "runTask true" is observed through the "Task <id> completed" log line plus exactly one notify.
    4. The commit trailer reads `Claude Sonnet 5.5`, the implementer's own model, not the brief's Opus line. That is
       accepted as truthful attribution.
    5. `settleToTerminal` keeps its signature; `completeOrSettle` wraps the no-op `after`.
    6. The ensure-failure line is logged with `common.Warn`.
  - **Open risks the implementer reported.** Feed these into the diff review:
    - P6b shape: the commit's answer was lost, so its `after` is dropped and there is no notify. Workers poll every
      2 s.
    - The pair's `after` runs after `rctx` was cancelled. Harmless today: notify ignores its ctx.
    - `EnsureScheduled` creates an empty kc row for a task that then settles STOPPED.
    - RC-764 (already registered).
  - Serena was not available to the implementer. Its CodeGraph caller lists match the brief's hard facts.
- **U7c brief written, reviewed and folded:** `audits/rc649_u7c_implementer_brief.md`,
  `scripted_steps_20261212/u7c_gate.sh` and `u7c_anchors.txt` (57/57 on `9fbe41cb2f`; U7b touches none of those
  files). Commits `81fb577532` and `0975759092`.
  - Terra r1 (`audits/rc649_u7c_brief_review_terra_r1.md`): REWORK, F1 High plus four Lows, all folded. There is no
    round 2: the brief is prose.
  - The gate's `BASE` is still the placeholder `U7B_COMMIT`, and its guard fires.
- **Register.** RC-765 (prod K4 dataflow `tenant_id` taken from the body `user_id`; SECURITY; prod B, lab D) and
  RC-766 (`CommonService.get_by_id` swallows errors; prod C, lab C with reach SUSPECTED) were added from the prod
  relay (session 81), commit `41f08a9897`. The prod session was answered.
- **Prod notice about shared git config.** `/home/jo/rf/ragflow_p1/.git/config` now has
  `extensions.relativeworktrees=true`; the cause is probable, not proven. Container git 2.43 refuses the repo. The lab
  shares that `.git`, but the U7 gates are unaffected: the runners pass `-buildvcs=false`, run no git inside a
  container, and the gates run git on the host. The operator decides whether the config changes; no session touches
  it.

## Next

1. **Lead re-check of U7b:**
   - rerun `bash $S/u7b_gate.sh go`, `unit` and `it` on `3231e9398e`, with `EV` set to a lead dir such as
     `build-wp17/u7b-lead/`;
   - run Serena `find_referencing_symbols` on `IngestionTaskService.MarkCompleted`, `MarkCompletedIfGeneration`,
     `Ingestor.completeTask` and `Ingestor.deleteForkCompileStale`;
   - check the main tree's `.serena/project.yml` md5, `26876eb1f0c84ef9a0595b7e492d5eee`;
   - judge challenges 1-6.
2. **Diff review**, TIER complex (one narrow Astra pass) on `9fbe41cb2f..3231e9398e`. Named questions:
   - P6a-P6c retry and commit semantics, including the lost-notify risk;
   - the hook and kc-last order on MySQL (P7);
   - the pair's `OnlyIfScheduled` gap lock (F1);
   - whether `AssertFirstTouches` in L1g(a) still pins kc-last.
   Then add the trial entry to `trial_record.md`.
3. **U7c.**
   - Set the gate's `BASE` to `3231e9398e`, or to the amend if the review changes it.
   - Re-run the anchors through `wt_setup.sh`.
   - Dry run with `CHECK_NAMES=0`: `go`, `unit du`, `unit kcu`, `it di`. The expected miss is the renamed `S10f` test.
     Record the result in the brief.
   - Launch the Sonnet implementer with the U7b launch prompt's hard facts. The U7c brief adds two of its own: the
     document package's test DB is `cache=shared`, and T4m's holder is released when the fallback starts.
4. Later:
   - U7d brief (M6). The `rc649Publisher` role is added in U7c, so U7d's `publish doc_deleted` log assertions are
     re-mapped there.
   - The U7 deploy checklist and RC-383, as carried in 15f.

## Carried

- RC-68's deferred live checks run at the P-SYNC syncer deploy.
- RC-748/749: their prod classes are still to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is about 19.6 KB, close to its read limit; compacting it is due.
- T6 (S8, Qdrant) runs once at the U7 merge.

## Housekeeping

- Main tree `.serena/project.yml` md5: `26876eb1f0c84ef9a0595b7e492d5eee` (checked 15g, unchanged). The U7 worktree's
  untracked copy differs, which is expected: it is not staged.
- The operator's `AGENTS.md` change stays unstaged.
- `rc649/u7` log: `3231e9398e` U7b, `9fbe41cb2f` U7e1, `c0d2d99842` RC-763, `f7fd9ea5a7` U7a, `ce24ad0e3f` RC-762.
  Not merged; U7 merges and deploys as a whole.
