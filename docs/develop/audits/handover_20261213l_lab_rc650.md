# Handover 2026-12-13l (lab session): next unit RC-650 chosen; enumeration delta reviewed and folded

This replaces 13k. The next free register number is **RC-715**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (on exit 2: commit the
  handover, do not use the handoff tool, tell the operator). At 13l it read day 1, ok;
- Sonnet for coding agents when good enough, Fable for hard designs;
- Terra for round 1 reviews, Neon for round 2.

## Done this session (13l)

- **Unit choice: RC-650** (a fork-profile document never starts a knowledge compile).
  - The register sweep found it to be the only open A-class lab item.
  - The operator already decided it on 2026-12-11: shape X, trigger on every parse, wiki rows kept out of fork
    retrieval.
  - Its sequencing is settled. RC-649 U1-U6 covered the ordering prerequisite; RC-649 U7 (OQ11) does not block it.
- **Register** (`c671e7a7af` plus this commit):
  - RC-649 gets a state line: FIXED except U7, class B.
  - RC-650 gets its sequencing note.
  - RC-410's triage A is moved to DONE.
  - New: RC-713 and RC-714, both B, riding RC-650.
- **Enumeration delta:** `audits/rc650_enumeration_delta_20261213.md` (`675166aeee`).
  - Terra r1 (`audits/rc650_delta_review_terra_r1.md`) gave APPROVE WITH CHANGES, folded as delta §7.
  - That was the enumeration's second review round, so its review cap is used.
- **Lead checks:**
  - Lab `wiki_document_dirty` has 0 rows, so RC-713 is not running now.
  - RC-713's path, D1 (the PATCH reset has no `clearParseResults`) and D6 (the fork rename is SQL-only) were read on
    HEAD.

## Next

1. **Shape X design for RC-650** (Fable, design first, one-page-per-unit split).
   - Inputs:
     - the 12-11 enumeration (`audits/rc650_enumeration_20261211.md`);
     - its review (`audits/rc650_enumeration_review_sol_r1.md`, U1-U11);
     - the delta (§2 fold, §3 answers, §4 N1-N5, §5 open list, §7 D1-D6).
   - It must cover:
     - the binding read (`loadWikiCompilerParams` reads only `doc.ParserConfig`);
     - the compile-store selector for every compiled-row pass: re-parse, delete, PATCH reset (D1),
       `deleteDocumentGeneratedChunks` (D2), and the fence sweeps;
     - the RC-713 loop and the RC-714 event;
     - rename (D6);
     - re-arm behaviour (N5/D3);
     - retrieval exclusion.
   - Review: Terra r1, then Neon r2.
2. **Enterprise sync:** check whether the enterprise repository's `*_ee.go` sets the removed `engineReader.db`.
   There is no local checkout, so this is still open.
3. **Triage:** RC-97 and RC-331 have no lab class. U7 of RC-649 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` (the operator's
  change) stays unstaged.
- The worktree `/home/jo/rf/ragflow_go-rc710` and the branches `rc710/diag` and `rc710/fix` are merged and can be
  removed (not done).
