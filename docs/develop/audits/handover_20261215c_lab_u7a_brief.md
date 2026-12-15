# Handover 2026-12-15c (lab session): U7a brief reviewed and folded; next the Sonnet implementer

This replaces 15b. Next free register number: **RC-763**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Budget at the break: day 3, weekly 57 % against an allowance of 66.7, headroom +8.2 → ok. Run
`python3 ~/.claude/tools/daily_budget.py` before every fan-out. On exit 2, write the handover and do not auto-hand-off.

## Done this session

- **U7a implementer brief** `audits/rc649_u7a_implementer_brief.md`, with the gate
  `scripted_steps_20261212/u7a_gate.sh` and anchors `u7a_anchors.txt` (36/36). Commits `6727b3feae` and the fold
  `e764603cfd`. Additions to design B1:
  - seam cells A1-A8 and P10, with mutants;
  - a deterministic P7d. The lab MySQL probe (`scripted_steps_20261212/u7a_p7d_probe.sh`, scratch tables dropped)
    showed that the locking-MAX allocator makes the second dataset's first append wait (1205), while the counter
    does not;
  - dialect-neutral P9 SQL;
  - `appendQueueEntries` narrowed to inflight;
  - re-maps of the O4 fixture counter and the O9 `:157` call. The seed sweep `audits/rc649_u7a_seed_sweep_20261215.md`
    found only O3 and O4;
  - regression keys for every package that installs a scheduler.
- **Terra r1** (`audits/rc649_u7a_brief_review_terra_r1.md`): SHIP WITH CHANGES. All 7 findings were verified and
  folded. One was the `database_change_log.md` entry that `AGENTS.md:103` requires, now an allowed edit.
- **RC-762** (our regression from RC-736 U2): the dao integration tier did not build (`ptr redeclared`). Fixed
  test-only on `rc649/u7` at `ce24ad0e3f`; it is registered. The gate dry run on `ce24ad0e3f` is green on every key
  (brief, "Dry run"). RC-740's test passes on base, so the gate has no `KNOWN_FAIL`.

## Next

1. **Launch the Sonnet `implementer`** on U7a.
   - Worktree `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`, at `ce24ad0e3f`, CodeGraph-indexed.
   - The brief is the whole prompt: point the agent at the file and add the hard-facts block from CLAUDE.md
     (codegraph/Serena rules, `build.sh` only through the gate).
   - The gate has been edited since the dry run (base `ce24ad0e3f`, an added mutant `au-u7a-negative-needs-backlog`).
     A `bash -n` check passed.
2. Diff review at TIER complex (Astra or Neon r2 per the 12-12/12-11 rules; Neon quota permitting). Then the lead
   merges `rc649/u7`, with RC-762's commit, into `spike/go-qdrant-rc1`. U7a is not deployed alone: the counter needs
   `--migrate` at the U7 deploy.
3. Log the scripted-steps trial numbers for U7a (`project_scripted_steps_trial.md`).
4. Then the U7e1 brief: B5 reorder, `locktest.rank`, L1 user cell (enumeration §4).
5. RC-383's stub-oracle design (unchanged).

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- The X8 stale comment in `dropDatasetStoresAfterDelete` (U7e1 touches `user_delete.go`).
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is ~19.6 KB, close to its read limit: compacting it is due.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
- The operator's `AGENTS.md` change stays unstaged.
