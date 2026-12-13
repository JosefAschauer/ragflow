# Handover 2026-12-13n (lab session): RC-650 design reviewed and closed; implementer briefs next

This replaces 13m. The next free register number is **RC-717**. The 12c rules still apply:
- scripted steps;
- run `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks. At 13n it read day 1, ok.
  On exit 2: commit the handover, do not use the handoff tool, and tell the operator;
- Sonnet for coding agents when good enough; Fable for hard designs.

## Done this session (13n)

- **Terra r1** on the design: APPROVE WITH CHANGES, 3 MAJOR in X5, all verified. The fold is `c36a15509b`.
  - X5 follows prod: a compile error does not fail the run.
  - RC-715 and RC-716 registered (class C).
- **Neon r2** on the fold: APPROVE WITH CHANGES, 4 MAJOR and 1 MINOR. Lead-checked and folded (see the ledger 13n
  checkpoint). The review is **closed** (2 rounds). The remaining risk is in design §2.14 #12.
- Design: `audits/rc650_fix_design_20261213.md`. The status line, the §2.0 corrections and §2.14 #11 and #12 bind the
  briefs.

## Next

1. **Implementer briefs, in the dependency order of §1.2.**
   - First X1 (selector view, inventory pin, planted-row pins), X2 (binding read and writer pins), X3 (sidecar
     admission; no ingestion task RUNNING when it lands, because `vision_sidecar` is a live bind mount) and X4 (source
     selection), in parallel.
   - Each runs in its own worktree `/home/jo/rf/ragflow_go-<topic>` (not `isolation: worktree`), with `codegraph init`
     right after creating it.
   - Each brief carries the hard-facts block, the scripted setup and stop-on-failure command list, the class (RC-650
     A; RC-713 and RC-714 B), and pins with killed mutants.
   - The X1 site-inventory table is its own deliverable, reviewed before code (First-shot rule).
   - Then X5 and X6 (they wait for X1, X2 and X4), then X7, X8, X9, R713 and R714 (after X1), then X10 (after X5).
   - The X5 brief re-reads first the INFERRED Neon citations listed in §2.14 #12. The X6 brief settles §2.14 #11 (the
     dirty worker against the run lease).
2. **Carried over:**
   - The enterprise sync on the removed `engineReader.db` is still open.
   - Triage: RC-97 and RC-331 have no lab class, RC-649 U7 is blocked (OQ11), RC-673 waits on prod's RC-643.
   - N4 and F39 are reported only.

## State notes

- **Main checkout:**
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` holds the operator's change and stays unstaged.
- **Merged and removable (not done):** the worktree `/home/jo/rf/ragflow_go-rc710` and the branches `rc710/diag` and
  `rc710/fix`.
- **Neon run recipe that worked this session:** settings and brief in the scratchpad `825926742755`
  (`neon_settings.json`, `neon_r2_brief.txt`). The run used `--add-dir` for the scratchpad and ragflow_p1, with
  `--output-format stream-json`; the review is `.result.response` of the last line.
