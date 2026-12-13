# Handover 2026-12-13g (lab session): RC-710 fix design reviewed; implementation is next

This replaces 13f. The next free register number is **RC-713**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no
  handoff tool, tell the operator);
- Sonnet for coding agents when good enough;
- Terra r1 and Neon r2 for reviews.

## Done this session (13g)

- **Two new diag cells** on `rc710/diag` (`4922fafa18`, worktree `/home/jo/rf/ragflow_go-rc710`; output
  `res/rc710/diag_run2.txt`). Both fail today under both rules:
  - a completion winner at status 0 (deterministic, no race);
  - a non-batch document on a shared slug (`TestRC710DiagSharedSlug`).
- **Fix design** `audits/rc649_acceptance_20261212/rc710_fix_design.md`.
  - Terra r1 (gpt-6.1-terra): APPROVE WITH FIXES. Codex itself said REJECT; it was downgraded after every finding was
    checked.
  - All 10 findings are folded into the "Round 1 folds" table, which is binding and overrides the earlier sections.
  - Review files: `res/rc710/review_rc710_design_terra_r1*.md`.
- **RC-712 (C) registered:**
  - the graph stays stale after the early exits at `consumer.go:897`/`:977`;
  - the enterprise restore baseline contract.
- **The diagnosis record's wording** was corrected (r1 #9).

## Next

1. **Optional Neon r2 on the folds only** (the "Round 1 folds" table and P13). The operator's 12-12 rule sends
   round-2 reviews to Neon. Skip it if Neon's quota is out, and record that.
2. **The RC-710 implementation unit:**
   - Work on a new branch from `rc710/diag` (or reuse its worktree). Run `codegraph init` on the worktree before
     briefing.
   - One implementer (Sonnet first). The brief carries: the hard-facts block from the design, D1 and D2 plus the r1
     folds, and pins P1-P13 with mutants M1-M10.
   - Order: **first** the churn enumeration (r1 #3: every test that processes `doc_completed` with a database
     consumer), reviewed before any code.
   - Then the code, `--test` for the package, and a Terra r1 on the diff.
   - Then a lab deploy (`reference_lab_go_binary_deploy`) and the post-deploy smoke.
3. **After the deploy:** re-run A6 S-1 (`a6.sh` steps 0-2, re-take the references with d5) to close RC-649 A6.
4. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- **Worktrees:**
  - `/home/jo/rf/ragflow_go-rc710` (`rc710/diag`), no CodeGraph index.
  - `/home/jo/rf/ragflow_go-rc649` is no longer needed; remove it when convenient.
- **Test runner:** `WT=<worktree> bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test -v
  -run '^TestRC710Diag' ./internal/ingestion/knowledge_compile/` takes about 1 min.
- **Lab:** no stub run is active. The fixture is unchanged from 13f.
- **Main checkout:**
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` is the operator's change: leave it unstaged.
- **Process slip this session:** the register and diagnosis edits went through a Python script instead of Edit. The
  diff was checked (+9 register lines, 2 diagnosis lines). Use Edit next time.
