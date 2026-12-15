# Handover 2026-12-15a (lab session): U7 pre-brief enumeration done; prod relay RC-753..761 closed

This replaces 14zc. Next free register number: **RC-762**. The 12c rules still apply (scripted steps, Sonnet for
coding agents, Terra/Sol round 1, Neon round 2). Budget at the break (08:5xZ): day 3, weekly 56 % against an
allowance of 66.7, headroom about 9 points → ok. Run `python3 ~/.claude/tools/daily_budget.py` before every
fan-out; on exit 2, write the handover and do not auto-hand-off.

## Done this session

- Register: RC-753..759 (prod N1-N7), RC-760 (webhook stub red set), RC-761 (stale message-routes stub), with lab
  classes (704f501b8d) and prod's classes from prod session 80 (d1820a0c72). Prod has been told both times. Prod's
  RC-643 `task.flow_id` column: the lab is not adopting it for now (the register's "lab adoption open" stands; the
  operator decides).
- **U7 enumeration** (`audits/rc649_u7_enumeration_20261215.md`, 8848ed87f0), with the explorer sweep
  `audits/rc649_u7_remap_sweep_20261215.md`:
  - §0: no drift since the design's read (`9c1f09ac32..704f501b8d`). **RC-644 is fixed in the code**
    (`types/structure.go:16` admits qdrant), so the design's B2/B8 "acceptance waits on RC-644" premise is stale
    and B8 has no blocker.
  - §1: every new failing guard (P2/P3, EnsureScheduled, T2, T4c/d, D4a-d, P10, P9, B5) with the production writers
    it reaches, traced up to the routes. `DeleteDocumentsForRestore` has no production caller. The P9 check goes
    into `dao.ForkStepsReady`'s list and `errors.Is` set (`dao/fork_steps.go:42-50`).
  - §2: the publisher seam (one global, `SetScheduler`), seven implementers.
  - §3: the re-map fold. G1-G4 map to real tests. The S10 family has no S10b or S10e test.
    `publishDocumentCleanup` stays, because the non-member re-parse path uses it. **Three fakes embed
    `FakeScheduler` and override `Publish`**: a promoted `EnqueueTx` would bypass their overrides, so each must
    override `EnqueueTx` too or move to the sqlite scheduler.
  - §4: five units U7a-U7e, serial, each with its pins, re-maps and failure state.

## Next

1. **Review the enumeration** (one round, `codex-code-reviewer`, TIER regular, Terra default per
   `feedback_terra_default_reviewer.md`). Scope the brief to the enumeration file and the narrow question: is any
   writer, installer or re-map missing, and is the unit split's dependency order right? Name the codegraph/Serena
   rules and the hard facts in §0-§3. Have it write findings to `audits/rc649_u7_enumeration_review_terra_r1.md`.
   Verify each finding before folding it.
2. Then the U7 implementer brief, U7a first (the template is `audits/rc736_implementer_brief.md`):
   - a hard-facts block;
   - a gate script `scripted_steps_20261212/u7a_gate.sh` (ALLOW includes the re-mapped existing tests and
     `dao/locktest/locktest.go`, kept separate from CITED), dry-run on base;
   - an anchors file for `wt_setup.sh`;
   - the worktree `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`, `codegraph init` first;
   - Serena `find_referencing_symbols` on `Publisher` and the new role as step 1;
   - one scoped Terra r1 review of the brief, then the Sonnet implementer;
   - the diff review at TIER complex.
   Log the scripted-steps trial numbers (`project_scripted_steps_trial.md`).
3. RC-383's stub-oracle design (unchanged).

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748/749: prod classes to come.
- The X8 stale comment in `dropDatasetStoresAfterDelete` (U7e touches `user_delete.go`).
- Merged worktrees that can be removed: the 14u list and `-rc68r1`.
- MEMORY.md is 19.6 KB, close to its read limit: compacting it is due.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
- The operator's `AGENTS.md` change stays unstaged.
