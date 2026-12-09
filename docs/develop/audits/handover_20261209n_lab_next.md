# Handover 2026-12-09n (lab session): U4 M3 closed; enumeration at r3; next is the callers/RV unit

This handover supersedes 09m. Items still open from 09l and 09m:
- RC-603 is open;
- the web jest symlink;
- `AGENTS.md` is modified in the main checkout and is not ours: leave it unstaged.

**Status:**
- **Next free register number: RC-610.** RC-609 (C) and RC-160 item 4 were added this session.
- **Reviewer:** Neon is out of quota until about 2026-12-12 23:00Z. Reviews use codex sol (`codex-code-reviewer`, TIER
  regular).
- **Sol runs this session:** three. Enum r2, the M3 diff r1, and enum r1 in the previous session. Quality was good:
  each found real regressions, and the merging Claude reviewer correctly downgraded Codex's over-severe verdicts.

## Done this session
All records are in `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u4/`.

**Enumeration:**
- r2 (`ea84fc41f`), then sol r2, the cap round (`../../review_u4enum_sol_r2.md`).
- Then r3, applied by the lead (`review_enum_dispositions_r2.md`, `b3646eb54`).
- Two design regressions were fixed:
  - **#1:** `DatasetReadable` reads the row by the request id (collation applies), then checks the **stored** `kb.ID`.
    A MySQL-tier pin covers it.
  - **#2:** on an empty scope, run `Register` with nil documents, then `Release`, then the toc/use_kg refusals, then
    the empty 200.
- The disposition file lists what is **binding on the callers diff review**.

**PLAN text amended** (marked "U4 enum r2"):
- no `Upstream` attach (F9);
- M2 dropped (F8);
- the empty-200 placement (F5/F6);
- the U4 row status.

**M3 closed** on `wp17/merge-v110`:
- Commits: `a8a27c49d` (hunks, 8 pins, L29 bullet) and `66e460a7e` (fix round: shape s5, identity-tenant and
  canvas-dependency pins, L29 reach and RC-160 sentences).
- 8 mutants, all red. Full unit tier: 189 `ok`, 0 FAIL (lead re-checked from the logs). Record: `m3_impl.md`.
- Diff review `../../review_u4m3diff_sol_r1.md`: ACCEPT-WITH-FIXES, dispositions in `review_m3diff_dispositions_r1.md`.
- Round 2 was not run (lead decision: the fix touched tests and docs only and is mutant-proven).
- Remaining gap: the `CheckCanvasDependencies` wrapper is not pinned end to end.

**Register** (`249eb341c`):
- RC-609 (C): the chat list shows dataset names without a read check (upstream).
- RC-160 item 4: a leaver keeps the dataset-linked File grant. This waits on the operator decision for item 1.

## Next, in order
1. **Callers/RV unit**: implementer brief from `enum_u4.md` r3, §2-§6, in `/home/jo/rf/ragflow_go-wp17`. Base it on
   `66e460a7e`.
   - **Hard-facts block:**
     - C3/C4 are unchanged (F1).
     - The deletion list is §2: `Accessible`/`AccessibleE`, `GetJoinedTenantIDsByUserID`, and the
       `AccessibleE`/`Accessible` lines of `TestKnowledgebaseDAO_LookupsReportDatabaseErrors`.
     - The seven owner-row fixture fixes and the M4-golden class.
     - The RV-2 rename.
     - The RV-1 scope, with its four consumers, plus Register/Release.
     - The H-coll pin on the MySQL tier (`wp17run.sh mysql`).
   - **Same commit:** the L29 text for the callers (three sites move, not five; C3/C4 keep `IsJoinedTenant` with the
     CE-refusal line), the L42 Identity bullet, and the comment fix at `fork_embedding_check.go:161`.
   - **Pins:** use the §6 table as is; every mutant edits shipped code or is an overlay.
   - **Afterwards:** a diff review against `review_enum_dispositions_r2.md` "Binding on the callers diff review"; TIER
     complex (astra) is justified for the route/registry wire.
2. After that: U10, U11, U12 (the reindex needs the operator), U14, U13a, U13, U15.
3. Throwaway worktree `/home/jo/rf/ragflow_go-u4tag`: remove it with `git worktree remove --force` when convenient.
   Nothing needs it.
