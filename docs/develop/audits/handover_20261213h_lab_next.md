# Handover 2026-12-13h (lab session): RC-710 design closed (r2 folded); enumeration review, then implementation

This replaces 13g. The next free register number is still **RC-713**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no
  handoff tool, tell the operator). At 13h it read day 1, 0.0 of 16.7.
- Sonnet for coding agents when good enough;
- Terra r1 and Neon r2 for reviews.

## Done this session (13h)

- **Neon r2 on the design folds:**
  - Result: APPROVE WITH CHANGES, 5 findings, all lead-verified. 584 s, 0 denials, no web search, trees unchanged.
  - Folded as "Round 2 folds" N1-N5 in `audits/rc649_acceptance_20261212/rc710_fix_design.md`, plus E1-E3 from the
    enumeration.
  - Record: `res/rc710/review_rc710_design_neon_r2.md` (+ `_brief.txt`).
  - **The design review is closed: 2 of 2 rounds used.** The remaining risk is E3, the cost of re-merging on
    identical-signature re-parses. It was accepted and recorded.
- **Churn enumeration** (r1 fold #3), written before any code:
  `audits/rc649_acceptance_20261212/rc710_churn_enumeration.md`.
  - Reversals: `TestRC653S7…/doc_completed_status_0` (becomes P11) and the slug half of
    `TestWikiReadersFilterDisabledDocuments`.
  - No other test changes by reading. B4/B5 are expected to stay green; my first draft said otherwise and Neon
    corrected it.
  - No test at any tier drives the production-assembled consumer through a completion.
- **The worktree `/home/jo/rf/ragflow_go-rc710` now has a CodeGraph index** (`codegraph init`).

## Next

1. **Review the enumeration** (its own deliverable; it has had no review yet).
   - Reviewer: Terra (`codex-code-reviewer`, TIER regular, gpt-6.1-terra). The brief is scoped to the enumeration
     file and the code it cites.
   - Question: does any test outside the listed reversals change under D1, D2, N4 or GetMany?
   - Fold the result.
2. **The RC-710 implementation unit:**
   - Branch from `rc710/diag` in the existing worktree.
   - One implementer, Sonnet first. The brief carries:
     - the hard-facts block (design §Hard facts plus E1);
     - D1 and D2 with folds r1 #1-#10, N1-N5 and E1-E3;
     - pins P1-P13 and the P11 E2 row;
     - mutants M1-M11;
     - the enumeration's verification list (unit package in full; integration: rc653 S8, rc649 P0, rc672 B4/B5,
       service/document F1c).
   - Then a Terra r1 on the diff.
   - Then the lab deploy (`reference_lab_go_binary_deploy`) and the post-deploy smoke.
3. **After the deploy:** re-run A6 S-1 (`a6.sh` steps 0-2, re-take the references with d5) to close RC-649 A6.
4. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- **Test runner:** `WT=/home/jo/rf/ragflow_go-rc710 bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh
  test -v -run '<re>' ./internal/ingestion/knowledge_compile/` takes about 1 min.
- **Neon setup** that worked this session: the scratchpad `766126889197/neon_settings.json` (read_file prefixes for
  both trees and the scratchpad); invocation in the 13h transcript. The review text is `.result.response` of the
  last jsonl line.
- **Worktrees:** `/home/jo/rf/ragflow_go-rc649` is no longer needed; remove it when convenient.
- **Main checkout:**
  - `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` is the operator's change: leave it unstaged.
