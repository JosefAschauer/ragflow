# Handover 2026-12-15m (lab session): U7e2 is implemented, reviewed in two rounds and SHIP; rc649/u7 is ready for the U7 deploy checklist

This replaces 15l. The next free register number is still **RC-774**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

Run `python3 ~/.claude/tools/daily_budget.py` before every launch. At 15m start it said ok: day 3, weekly 65 %, stop line
65.2, headroom +0.2. Its allowance grows by 16.7 about 11 h after 15:00Z. Weekly read 66 % near the end of the session,
so the next launch may hit STOP before the allowance grows. A STOP means do not launch: write the handover and tell
the operator, with no auto-handoff.

## Done this session

- **U7e2 implemented** by a Sonnet implementer from `audits/rc649_u7e2_implementer_brief.md`.
  - Commit: `9200dab107`, amended by the lead to **`3890c2615b`** on `rc649/u7` in `/home/jo/rf/ragflow_go-u7`.
  - It adds one file, `internal/service/document/rc649_u7e2_user_delete_race_mysql_integration_test.go`, with cells
    P7bd and P7bc. There is no production change.
  - Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/u7e2-evidence/`.
- **Gate on `3890c2615b`**, re-run by the lead:
  - `ok step=scope+gofmt 1 files`.
  - `ok step=it-di whole package ok (tag integration, mysql runner), cells PASS: P7bd P7bc, 3 SKIP`. The log has 0
    recorder lines.
  - `di-u7e2-kc-delete-early KILLED (failing: P7bc P7bd ; 1213 recorded)`, then `ok step=mutants 1/1 killed`.
- **Behaviour the cells pin on HEAD:**
  - P-A pauses after `SELECT id FROM dialog`; P-B pauses after the `knowledge_compile_docs` DELETE.
  - M6 returns `knowledgebase kb-1 not found`, and `doc-late` survives. This is RC-773's residual.
  - M1 returns `ErrVisionGenerationChanged`.
  - With the mutant, M is the side that gets the 1213, and `DeleteTx` returns nil.
- **Review:**
  - **Terra r1:** APPROVE with two Low findings, both folded into `3890c2615b`: one 60 s deadline for both results,
    and a cancellable actor context. Record: `audits/rc649_u7e2_diff_review_terra_r1.md` (commit `f9420f915f`).
  - **Neon r2:** SHIP with no findings. Record: `audits/rc649_u7e2_diff_review_neon_r2.md` and its `_brief.txt`
    (commit `c90b9d835f`).
  - Neon named three mutants that would survive these two cells. U7e1's E1, E2 and E3 pins already pin all three
    (`internal/service/rc649_u7e1_user_delete_test.go:197/228/253`).
- **Implementer deviations, accepted:**
  - No Serena run: the implementer had no Serena tool, so the caller lists come from CodeGraph.
  - A wait-check miss is `t.Errorf`, so the mutant run reaches the cycle.
  - The implementer's step-3 `it` run overwrote the green `it_di.log`. The lead's re-run restored it.
- The Neon setup for this run is in the volatile `/tmp/claude-1000/s/055301482125/scratchpad/neon/` (`settings.json`
  with `read_file` rules for `-u7` and the evidence dir). The brief is copied into audits.

## Next

1. **The U7 deploy checklist.** It includes RC-767's hold measurement and the lab-DB orphan-queue check (U7e1 LA). Read
   the U7 enumeration (`audits/rc649_u7_enumeration_20261215.md`) for the merge and deploy steps of `rc649/u7`, which
   is now at `3890c2615b`.
2. T6 at the U7 merge.
3. RC-383.
4. Optional: a D3 mutant for U7d's tightened D3 assertion.

## Carried

- RC-773's prod class: no reply from the prod session yet. The notification queue was empty at 15m end.
- RC-68's deferred live checks, at the P-SYNC syncer deploy.
- RC-748 and RC-749: their prod classes are still to come.
- RC-771's lab residual, not read.
- Merged worktrees can be removed: the 14u list and `-rc68r1`.
- MEMORY.md compaction is due.
- The operator's `AGENTS.md` change stays unstaged.

## Notes

- Neon r2 took 343 s with 0 denials, using the RV/U9 allowlist setup plus `codegraph callees/node` and `--add-dir` for
  the worktree, the evidence dir and the scratchpad. It made one third-party web query (go-sql-driver context cancel).
- opus/medium was enough for this lead work.
