# Handover 2026-12-15e (lab session): U7a reviewed and re-gated (f7fd9ea5a7); RC-763 fixed; U7e1 dry run done, ready to launch

This replaces 15d. Next free register number: **RC-764**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Budget at the start: day 3, weekly 58 % against an allowance of 66.7, so ok. Run
`python3 ~/.claude/tools/daily_budget.py` before every fan-out.

## Done this session

- **U7a diff review**: Astra r1 `audits/rc649_u7a_diff_review_astra_r1.md`, **ACCEPT**, with 2 Low findings. The lead
  verified both:
  - **F2 (O4 no longer below zero): folded by the lead.** The backlog seed went to {1,2} and the fixture check back to
    `>= 0`; the final backlog runs from -2 to 5. The commit was amended: **U7a = `f7fd9ea5a7`** on `rc649/u7`.
  - **F1 (gap lock on a missing row): a binding constraint for the U7b-U7d briefs.** Keep a transaction that calls
    `EnqueueTx(OnlyIfScheduled)` short. Call `EnsureScheduled` **before** the caller's transaction, never inside it:
    it uses `s.db` and self-blocks until 1205. When writing the U7b brief, add a missing-row case to
    `scripted_steps_20261212/u7a_p7d_probe.sh` (F1 is PLAUSIBLE and unprobed).
  - Lead re-gate on `f7fd9ea5a7`: `go`, unit (7 keys), `it ki` (O4 PASS), `it ai`, and mutants 21/21 killed, none
    dependent on O4.
  - No round 2.
- **RC-763** (registered). The U7e1 dry run STOPped at `it si`: both cited user-delete MySQL lock pins skip on the
  one-database lab runner, a gap carried since U3. The lead's test-only fix `c0d2d99842` (`userDeleteMySQL` →
  `mysqltest.Open`) makes them run; both PASS. The third pin of that class, `TestAddColumnAcceptsAColumnAddedAfterItsCheckOnMySQL`,
  is class **C** in the entry.
- **U7e1 dry run done.** Base and gate `BASE` = **`c0d2d99842`**. The brief's "Dry run" and hard facts are updated:
  `go` ok, unit (6 keys) ok, `it si` ok with both cited tests PASS.
- Trial record: the U7a entry is in `scripted_steps_20261212/trial_record.md`.

## Next

1. **Launch the U7e1 implementer** (Sonnet, `implementer` agent, worktree `/home/jo/rf/ragflow_go-u7`, base
   `c0d2d99842`). The brief `audits/rc649_u7e1_implementer_brief.md` is the specification. Add the hard facts from
   above: RC-763's line shift in `user_delete_mysql_integration_test.go`, and the untracked `.serena/` in the worktree
   (from Codex; never stage it). U7e1 anchors are 33/33 on the worktree at `c0d2d99842`, re-pointed for RC-763.
   - **Lead re-check:** the gate, plus the X8 user-delete pins `TestRC650X8P84_*`, `P84r`, `P85` on the **qdrant**
     runner (`docker/go-lab-qdrant-it.sh`; they skip on the MySQL runner, and they exercise `DeleteTx`'s
     post-commit drops).
   - **Diff review range `f7fd9ea5a7..HEAD`**, not the gate's `BASE..HEAD`, so RC-763 is reviewed too. Named
     question: does either MySQL lock pin lose strength by polling `performance_schema` through `dao.DB`'s own pool
     on the shared per-run database? Terra or Sol r1; the lock-order part could take one narrow Astra pass.
   - Then the trial entry.
2. U7b brief: carry F1 (above) and the inheriting fakes (`x5Publisher`, `failingPublisher`, `rc653Publisher`,
   `exitScheduler`).
3. U7 deploy checklist (when all of U7 is merged):
   - `--migrate` with the app stopped;
   - before it, count the queue rows whose `dataset_id` has neither a kc row nor a knowledgebase row (Terra r1 F5);
     back up, then delete them.
4. RC-383's stub-oracle design (unchanged).

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is ~19.6 KB, close to its read limit: compacting it is due.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (checked, unchanged). The `-u7`
  worktree has an untracked `.serena/` from the Codex review.
- The operator's `AGENTS.md` change stays unstaged.
- `rc649/u7` log: `c0d2d99842` RC-763, `f7fd9ea5a7` U7a, `ce24ad0e3f` RC-762.
