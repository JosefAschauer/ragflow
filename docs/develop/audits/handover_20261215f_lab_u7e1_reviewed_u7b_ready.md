# Handover 2026-12-15f (lab session): U7e1 reviewed (9fbe41cb2f); U7b brief reviewed, folded and dry-run, ready to launch

This replaces 15e. Next free register number: **RC-765**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Budget at 15f: day 3, weekly 59 % against an allowance of 66.7, so ok. Run `python3 ~/.claude/tools/daily_budget.py`
before every fan-out.

## Done this session

- **U7e1 built and reviewed.** The Sonnet implementer produced `a319e65117`; gate green; 13/13 mutants killed; 0
  STOPs.
  - Lead re-gate (`build-wp17/u7e1-lead/`): `go`, `unit` (6 keys) and `it si` ok. The X8 pins `P84`, `P84r` and `P85`
    PASS on the qdrant runner. Its exit 1 came from `internal/deepdoc/native` model tests that the integration tag
    pulls in, not from `internal/service`.
  - Serena references were run by the lead, because the implementer had no Serena tool. They match the brief.
  - Terra r1 diff review on `f7fd9ea5a7..a319e65117` (`audits/rc649_u7e1_diff_review_terra_r1.md`): REWORK, test-only.
    F1: E5 pinned neither the member tail nor its sort. The lead folded it into the brief and the gate (two new
    mutants). The implementer amended the commit: **U7e1 = `9fbe41cb2f`**, 15/15 mutants killed, lead `unit su` ok.
  - Q1 (RC-763 strength) and Q2 (lock cycles) were clean. N1 corrected a hard fact: the RC-763 pins poll in their own
    loop.
  - The U7e1 trial entry is in `trial_record.md`. Docs commit `4714fe1fde`.
- **Astra F1 on U7a probed** (`u7a_p7d_probe.sh gap`, lab MySQL): an insert inside a missing row's gap waits, ending
  in 1205; outside the gap it commits in 0.04 s.
- **U7b brief written, reviewed and folded:** `audits/rc649_u7b_implementer_brief.md`,
  `scripted_steps_20261212/u7b_gate.sh` (BASE `9fbe41cb2f`) and `u7b_anchors.txt` (56/56 checked on `a319e65117`; the
  amend touched only U7e1 files).
  - Terra r1 (`audits/rc649_u7b_brief_review_terra_r1.md`): REWORK, 8 findings, all folded; see the brief's "Review
    record". No round 2, because this is prose: the dry run and the step-2 RED lines are the next checks.
  - **RC-764** registered (from F2): `settleMessage`'s recover discards a COMPLETED fork attempt's rows after a panic
    between the commit and `keepForkCompileRows`. Lab class C, prod D.
  - Base dry run done (`build-wp17/u7b-dryrun/`): su, kcu, `it si` and the e2e compile are ok. isu's only miss is the
    renamed cited X10 test, which exists only after the re-map; the brief says to go on past it in step 2.
  - Docs commit `44a225c2c0`.

## Next

1. **Launch the U7b implementer** (Sonnet, `implementer` agent, worktree `/home/jo/rf/ragflow_go-u7`, base
   `9fbe41cb2f`). The brief is the specification. Hard facts to add to the launch prompt:
   - the untracked `.codegraph/` and `.serena/` (stage by name);
   - the implementer agent has no Serena tool, so it reports the CodeGraph lists and the lead runs Serena at the
     re-check;
   - the expected X10 STOP in step 2;
   - the one-connection sqlite DBs hang (not fail) on a `dao.DB` use inside a tx.
   - Lead re-check: the gate, Serena on the four step-1 symbols, and the main tree's `.serena/project.yml` md5
     (`26876eb1f0c84ef9a0595b7e492d5eee`).
   - Diff review: TIER complex (Astra, one narrow pass) is justified here: a cross-boundary completion tx, a retry
     state machine and the notify order. Named questions: P6a-P6c retry/commit semantics, the hook and kc-last order
     on MySQL, and the pair's OnlyIfScheduled gap lock (F1, probed).
   - Then the trial entry.
2. U7c brief (M3-M5 toggle and revert): carries `rc653Publisher` (embeds FakeScheduler, overrides Publish) and S10-S10g
   including S10e; F1 binding (short `OnlyIfScheduled` txs, `EnsureScheduled` never inside a tx).
3. U7 deploy checklist (when all of U7 is merged):
   - `--migrate` with the app stopped;
   - before it, count the queue rows whose `dataset_id` has neither a kc row nor a knowledgebase row (Terra r1 F5 of
     the U7e1 brief); back up, then delete them.
4. RC-383's stub-oracle design (unchanged).

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is ~19.6 KB, close to its read limit: compacting it is due.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (checked 15f, unchanged).
- The operator's `AGENTS.md` change stays unstaged.
- `rc649/u7` log: `9fbe41cb2f` U7e1, `c0d2d99842` RC-763, `f7fd9ea5a7` U7a, `ce24ad0e3f` RC-762. Not merged; U7 merges
  and deploys as a whole.
