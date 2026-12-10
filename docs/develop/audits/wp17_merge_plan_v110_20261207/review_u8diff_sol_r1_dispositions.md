# U8 diff review sol r1: dispositions (2026-12-10, lead)

**Review:** `review_u8diff_sol_r1.md`. Codex gpt-6.2-sol reviewed `ae93721420..8bd929e686`. The reviewer's verdict
is APPROVE WITH CHANGES; Codex's own was SHIP WITH FIXES. The lead re-read each finding at the code before acting.

**No code change.** Every disposition is a record or a register entry, so `8bd929e686` stays as reviewed and the
review closes at r1. New evidence is under `inputs/u8/res/` on `lab/u8-timeline`.

| # | Unit | Disposition |
|---|---|---|
| F1 | W6 `use-x6-graph.ts:69` | **Registered as RC-645 (C).** Not fixed in U8. The file is byte-identical to `998096ce38^`; an in-unit fix would break the verified "restored file equals source" claim. The lead read the half the reviewer left open: `representation-content.tsx:90-97` keeps the renderer mounted while `templates.length > 0`, so the chain holds in the lab. Lab reach is nil today (RC-644, and no timeline binding). The fix shape includes a stale-result guard on the async layout `.then()`. A lab fix, if wanted, is its own small unit after the merge. The prod relay goes with class C and one line of reach. |
| F2 | W7 `ja.ts` | **Record only.** The gap is inherited from the source, and prod has it too. The fallback is `en`. Noted under RC-645 and in the prod relay; no translations were added to the reviewed diff. |
| F3 | evidence (known gap c) | **Closed.** WM2 was applied and `npx tsc --noEmit` run: EXIT=2, 70 errors. The only new line is `representation-renderer.tsx(211,34)` TS2339. The file was restored and `git diff --quiet` passed (`res/tsc_wm2.txt`). |
| F4 | `report_impl.md:21-22` | **Amended.** `codegraph callers KindToVariant` also lists `recoverDocTypesFrom` (`consumer.go:491`), `documentKnowledgeCompileTypes` (`knowledge_compile_status.go:80`) and `Invoke` (`component.go:163`). The lead's amendment is in the report. |
| F5 | `.serena/` in the u8 worktree | **Housekeeping.** Never staged: every commit stages by explicit path. |
| gap a | Serena TSX call failed | **Closed by sweep.** `git grep -w` at `8bd929e686` for the six timeline TS symbols finds only direct uses: imports, JSX, calls and types (`res/tsx_sweep.txt`). |
| gap b | full jest not re-run after oxfmt | **Closed.** Full jest on the committed tree: 32 failed / 2561 passed. The red set equals the known 32-line list (`res/web_jest_full_rerun.txt`). |

Carried to the verifier: one named claim. "Legacy structure queue entries with no task types now also count under
Timeline" (`compilation_status.go:136`, `taskTypesForVariants`). The reviewer judged it intended, as at the parent.
The verifier checks that L108 and design §1 actually say so.
