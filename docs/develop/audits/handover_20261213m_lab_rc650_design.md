# Handover 2026-12-13m (lab session): RC-650 shape X design written; review next

This replaces 13l. The next free register number is still **RC-715**. The 12c rules still apply:
- scripted steps;
- run `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks. At 13m it read day 1, ok.
  On exit 2: commit the handover, do not use the handoff tool, and tell the operator;
- Sonnet for coding agents when good enough; Fable for hard designs;
- Terra for round 1 reviews, Neon for round 2.

## Done this session (13m)

- **Lab census (read-only):** 0 fork-side compile bindings, 0 compile scheduling rows for fork datasets, and 0 dirty
  rows. 27 fork datasets hold 116 documents. No backfill unit is needed. The figures are in the ledger.
- **Unit 0, engine call-site table:** `audits/rc650_engine_site_table_20261213.md` (`0ce6850b08`).
  - Written by a Sonnet agent and lead-checked; its "Lead check" section is at the end.
  - Serena was not run. The lead's grep sweep for method values stands in for it.
- **Design:** `audits/rc650_fix_design_20261213.md` (`e6bf494da9`, Fable, 716 lines).
  - Part 1 holds the selector decision (engine view `engine.CompileStore`), the unit map and the coverage matrix. The
    lead approved it.
  - Part 2 has one page per unit: X1-X10, R713 and R714. It ends with §2.13 "Impact checked" and §2.14 "Open and
    INFERRED", which bind the implementation briefs.
  - The lead's answers to Part 1 §1.4 are folded into Part 2. The lead spot-checked X3 and the rename refusal (see
    the ledger).
- **Ledger:** the 13m checkpoint is at the top of `go_migration_execution.md`.

## Next

1. **Terra r1 review of the design** via the `codex-code-reviewer` agent, tier complex, model Terra, on the 716-line
   design file.
   - Brief: the hard-facts block from the ledger checkpoint, plus CodeGraph and Serena first and impact checked.
   - The reviewer writes to a named file, `audits/rc650_design_review_terra_r1.md`.
   - Scope the brief to the named questions; do not ask it to review the whole document against the source.
   - Named questions:
     - (a) Are the selector view's injections complete? Name a site where a missed or misplaced handle silently acts
       on the wrong store.
     - (b) X5: compile placement versus the DONE gate, and `DiscardForkCompile` at its four sites.
     - (c) X7: fence order on two stores (RC-649 U1 contract).
     - (d) The `COMPILE-FAILED` deviation: the parse fails here, while prod returns silently.
     - (e) R713/R714: the trace that no insert is reached.
     - (f) Is X3's single sidecar deletion enough, and is the golden real?
2. Fold Terra's findings, then run Neon r2. First check the Neon quota: look for a 429 in the `*.err` files, as
   described in `reference_agy_neon_headless_review.md`. That is the last round (cap 2). Then write the implementer
   briefs in the dependency order of §1.2: X1-X4 in parallel first.
3. **Carried over from 13l:**
   - Enterprise sync on the removed `engineReader.db` is still open (there is no local checkout).
   - Triage: RC-97 and RC-331 have no lab class, RC-649 U7 is blocked (OQ11), RC-673 waits on prod's RC-643.
4. **Register:** no new entries this session. N4 and F39 are reported only. Part 2 reports two more:
   - admin user delete's nil-variant `doc_deleted`;
   - the upstream-kind twin of leftover rows after a STOPPED pipeline run.

   Decide at the review fold whether either needs its own entry.

## State notes

- **Main checkout:**
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee`.
  - `AGENTS.md` holds the operator's change and stays unstaged.
- **Merged and removable (not done):** the worktree `/home/jo/rf/ragflow_go-rc710` and the branches `rc710/diag` and
  `rc710/fix`.
