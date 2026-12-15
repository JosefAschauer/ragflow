# Handover 2026-12-15h (lab session): U7b reviewed and folded (39d1fa0c27); U7c dry-run done, ready to launch

This replaces 15g. The next free register number is **RC-768**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every fan-out. At 15h: day 3, weekly 61-62 % against an
allowance of 66.7, so ok.

## Done this session

- **U7b lead re-check passed** on `3231e9398e` (`build-wp17/u7b-lead/lead_gate.out`): `go`, `unit` su/isu/kcu and
  `it si` ok.
  - Serena `find_referencing_symbols` on `MarkCompleted`, `MarkCompletedIfGeneration`, `completeTask` and
    `deleteForkCompileStale`: every caller is in the diff. The five other files with matches have comments only.
  - The six implementer challenges are all accepted (trial_record).
- **Astra r1 diff review: ACCEPT** (`audits/rc649_u7b_diff_review_astra_r1.md`, which includes the lead disposition).
  - F1 Medium → **RC-767** (lab C, reach SUSPECTED; prod D). It is a third-party lock wait: the task X and kb S rows
    are held while the hook waits behind the consumer's kc `withWriteLock` hold. Not a deadlock (A4, re-read by the
    lead). No production change. A bounded kc wait was rejected: it would turn routine consumer writes into re-runs.
    - The trigger is the U7 deploy checklist: measure the consumer's `withWriteLock` hold durations.
    - Noted in design B5 and in the U7c brief.
  - F2 Low folded by the lead: commit **`39d1fa0c27`** (test-only). P1's hook reads the task on tx and must see
    COMPLETED. The new mutant `su-u7b-gate-hook-before-cas` is in `u7b_gate.sh`.
  - Lead re-gate on `39d1fa0c27`: `go` and `unit su` ok, **mutants 25/25 KILLED** (`build-wp17/u7b-lead/mutants.out`).
- **U7c prepared.**
  - The gate's `BASE` is `39d1fa0c27`. The worktree was fast-forwarded through `wt_setup.sh` and the anchors are 57/57.
  - Dry run with `CHECK_NAMES=0` (`build-wp17/u7c-dryrun/dryrun.out`): `go`, `unit kcu` and `it di` ok. `unit du` has
    only the expected miss, `TestRC653S10f_BothRestoresFailLeaveNoRevertEvent`. Recorded in the brief.
- Trial-record entry for U7b added (implementer: 86 messages, 89 calls, 33.4 min).
- **Prod notice handled.** `extensions.relativeworktrees` is unset in the shared `.git` (operator-approved, by the
  prod session). Lab rule: never `git worktree add --relative-paths` and never `worktree.useRelativePaths=true`. The
  prod session was acked.
- Commits:
  - main tree: `25de8b6e7e` (disposition, RC-767, design B5, U7c base) plus the 15h commit (trial entry, dry run,
    this handover);
  - `rc649/u7`: `39d1fa0c27`.

## Next

1. **Launch the U7c implementer.**
   - Sonnet `implementer` agent, worktree `/home/jo/rf/ragflow_go-u7`, base `39d1fa0c27`.
   - The specification is `audits/rc649_u7c_implementer_brief.md`; the gate is `scripted_steps_20261212/u7c_gate.sh`.
   - Launch-prompt hard facts (from 15f, adapted):
     - the untracked `.codegraph/` and `.serena/`: stage by name;
     - no Serena tool for the implementer: it reports CodeGraph lists, and the lead runs Serena at the re-check;
     - the one-connection sqlite DBs hang (not fail) on a `dao.DB` use inside a tx;
     - the document package's test DB is `cache=shared`;
     - T4m's holder is released when the fallback starts;
     - RC-767 is a known residual, not a finding;
     - the expected dry-run miss is S10f's renamed test.
2. **Lead re-check of U7c:**
   - the gate;
   - Serena on the changed symbols;
   - the main tree's `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (checked 15h, unchanged).
3. **U7c diff review.** Round 1 is Terra or Sol. Astra only for a narrow concurrency question. Then the trial entry.
4. **Lesson for U7d's brief** (from the U7b review): name the third-party waiters of every hold a cause transaction
   keeps while it waits on kc, and add a placement mutant for **each** completion form, not one.
5. Later:
   - U7d brief (M6; `rc649Publisher` comes from U7c);
   - the U7 deploy checklist, which gains RC-767's hold measurement;
   - RC-383.

## Carried

- RC-68's deferred live checks run at the P-SYNC syncer deploy.
- RC-748/749: their prod classes are still to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is about 19.6 KB; compacting it is due.
- T6 (S8, Qdrant) runs once at the U7 merge.

## Housekeeping

- The operator's `AGENTS.md` change stays unstaged.
- `rc649/u7` log: `39d1fa0c27` F2 fold, `3231e9398e` U7b, `9fbe41cb2f` U7e1, `c0d2d99842` RC-763, `f7fd9ea5a7` U7a,
  `ce24ad0e3f` RC-762. Not merged; U7 merges and deploys as a whole.
