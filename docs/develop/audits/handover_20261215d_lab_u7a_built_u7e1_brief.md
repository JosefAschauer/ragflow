# Handover 2026-12-15d (lab session): U7a built (6964d5ac25); U7e1 brief reviewed and folded; next the U7a diff review

This replaces 15c. Next free register number: **RC-763**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Budget at the break: day 3, weekly 58 % against an allowance of 66.7, so ok. Run
`python3 ~/.claude/tools/daily_budget.py` before every fan-out.

## Done this session

- **U7a built** by the Sonnet implementer: `6964d5ac25` on `rc649/u7` (worktree `/home/jo/rf/ragflow_go-u7`, clean).
  - 12 files, +1267/-49.
  - Report: `/home/jo/rf/ragflow-go-lab/build-wp17/u7a-evidence/implementer_report.md`.
  - Gate: `go`, unit ku/au/mu/su/tu/dsu/du and it ki/ai were all `ok` (implementer). Mutants: 21/21 KILLED (`mutants.tsv`).
  - Lead re-check: `u7a_gate.sh go` → `ok step=scope+gofmt 11 files`; `mutants.tsv` shows 21 KILLED. The unit and it
    runs were not rerun by the lead.
  - Points for the review:
    1. **O4 weakened.** `TestRC649O4FoldPositionsBelowZeroOnMySQL`'s fixture check changed from `>= 0` to `> 0`
       (`rc649_order_mysql_integration_test.go:99`). With the counter, the fold in that fixture ends at 0, not below.
       So the MySQL below-zero fold is no longer exercised. Decide: accept, or restructure O4 so the fold goes
       negative (for example a cancel over a low head with a larger inflight).
    2. Serena was not run (not in the implementer's toolset); CodeGraph and grep only. The implementer found
       `exitScheduler` (`rc649_exit_test.go:29`), which also embeds `FakeScheduler` and was not in the brief's list.
    3. An empty `entries` slice in `EnqueueTx` returns a no-op before the missing-row rule (not in the design).
    4. The commit trailer says `Claude Sonnet 5.5` (the real author model), not the brief's Opus line.
    5. The implementer ran one raw `go vet`, which failed at a CGO header and wrote nothing.
- **U7e1 brief** `audits/rc649_u7e1_implementer_brief.md`, with the gate `scripted_steps_20261212/u7e1_gate.sh` and
  anchors `u7e1_anchors.txt` (33/33 on the main tree). Commits `db8c50dcc7` and the fold `9dc3aff647`.
  - Rank-only probe (throwaway worktree, removed): kc ranked turns exactly one test red,
    `TestDeleteUserRowsFollowTheLockOrder`, and no second transaction group appeared.
  - The statement-recorder cells E1-E5 cover what `locktest`'s collapse cannot see. 14 mutants.
  - **Lead addition LA**: user delete also removes the deleted datasets' backlog and inflight rows. After U7a, a late
    `publishEntry` recreates the kc row at counter 0, and `requireQueueCounter` would refuse the next server start
    over orphan backlog rows.
  - Terra r1 `audits/rc649_u7e1_brief_review_terra_r1.md`: REWORK (small). F1-F6 folded (F1, the queue tables in both
    user-delete fixtures, was lead-verified); F7 recorded as a residual.
  - **Not done:** the dry run. Set `BASE` in `u7e1_gate.sh` (now `U7A_COMMIT`, which the gate refuses) to the
    reviewed U7a commit, then run `CHECK_NAMES=0` `go`, `unit` (all keys) and `it si`, and record each result under
    the brief's "Dry run".

## Next

1. **U7a diff review**: `codex-code-reviewer`, TIER complex. Astra, one pass, narrow: the allocator and lock order of
   `appendLocked`/`EnqueueTx`, the migration and its start check, plus point 1 (O4) above. Diff
   `ce24ad0e3f..6964d5ac25` in `/home/jo/rf/ragflow_go-u7`. Hard facts: the P7d probe result (U7a brief) and the
   implementer's gate lines. Round 2, if needed, goes to Neon.
2. Fix round if needed (implementer, same worktree, amend). Then the U7e1 dry run on the final U7a commit, and the
   U7e1 implementer launch (Sonnet, same worktree).
3. Log the U7a trial numbers in `project_scripted_steps_trial.md` / `trial_record.md`:
   - about 75 tool calls, 22 min, 17 cells, 21/21 mutants;
   - 1 STOP (O4), 1 mutant patch regenerated;
   - brief challenges: 4 (A2/P10/P9e not RED on stubs, the `appendLocked` tenant, empty entries, `exitScheduler`).
4. U7 deploy checklist (when all of U7 is merged):
   - `--migrate` with the app stopped;
   - before it, count the queue rows whose `dataset_id` has neither a kc row nor a knowledgebase row (orphans of
     earlier user deletes, Terra r1 F5); back up, then delete them.
5. RC-383's stub-oracle design (unchanged).

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is ~19.6 KB, close to its read limit: compacting it is due.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
- The operator's `AGENTS.md` change stays unstaged.
