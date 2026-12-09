# Review brief: WP17 U4 callers diff (TIER: complex, gpt-6-astra, one pass) (2026-12-09, lead)

## Hard facts (lead-verified)

**The diff:**
- Run `git -C /home/jo/rf/ragflow_go-wp17 diff 66e460a7e a6ad1c9b9` (branch `wp17/merge-v110`, 20 files, not pushed).
- Review in the worktree `/home/jo/rf/ragflow_go-wp17`. It has its own CodeGraph index.

**The design** is in the main checkout, `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u4/`:
- `enum_u4.md` r3, plus the r3a block in §5;
- `review_enum_dispositions_r2.md`, section "Binding on the callers diff review";
- the brief, `brief_callers_implementer.md`;
- the implementer report, `/home/jo/rf/ragflow-go-lab/build-wp17/u4-work/callers/impl_report.md`. Its mutant logs
  are in `.../callers/mut/`.

**Lead-checked evidence:**
- Full unit tier: `full_unit2.log`, 189 `ok`, 0 FAIL (the baseline is 189).
- MySQL tier: `hcoll_mysql2.log`. `TestU4CollatedDatasetIDMySQL` (4 cells), `TestDBStoreMySQLCollation` and
  `TestGoldensMySQL` pass. The `deepdoc/native` FAIL in that log is pre-existing: gitignored testdata is absent.

**`route.Store` reference sites:** the implementer listed them with gopls `references`/`implementation`. They are in
the report's "Stage 0" table. Every test store embeds `DBStore` or `Store`.

**Scope limits:**
- C3/C4 (`DBStore.JoinedTenant`, `forkrun/chatmodel.go`) are unchanged by ruling (F1). They are out of scope.
- These pre-existing items are recorded and are not findings:
  - `Recheck` does not recheck per-document readability;
  - the status-blind visual-neighbour fetch;
  - the zero-hit scroll and the 10000 cap.

## Method (required)
1. **Impact first.**
   - Run the `codegraph` CLI from the worktree (`codegraph callers|impact|node`) on `forkquery.DatasetReadable`,
     `DBStore.Accessible`, `DBStore.APITokenUser`, `Registry.Recheck`, `Shell.serve`, `Shell.retrieve`,
     `explicitScope`, `implicitScope`, and the new `Store` methods.
   - Check the gopls site list against it.
   - Use Grep only for literals, never for reachability.
   - Put an "Impact checked" section in the report.
2. Read-only. Write nothing in either checkout.

## Questions (narrow)
- **Q1, Register/Release order (binding #2).** In `retrieve`, does an empty scope register first, with
  `Documents: nil`? It must answer `FailDelegation` on a `Register` error. Then the deferred `Release`, then the
  `toc_enhance` refusal, then `use_kg`, then the empty 200, with no frame sent. Does every pre-worker refusal keep
  today's order?
- **Q2, collated ids (binding #1 and r3a).** Confirm that `DatasetReadable` reads by the request id and checks the
  stored id. Confirm that `ReadableDocumentIDs`, `DocumentCounts` and `DocumentReadable` get the stored dataset ids
  on both the explicit and the implicit path. Is there any path where the request spelling still reaches a readable-set
  call before the spelling refusal?
- **Q3, one scope, four consumers (binding #7, F5).** Is the same slice (`nil`, `[]string{}` or a list) used by
  `params.DocIDs`, `Register.Documents`, the frame `Documents` and `checkScope`? Can any path pass `[]string{}` to
  `Register` (rejected at `registry.go:217-219`), or fall back to nil after narrowing (binding #9, F7)?
- **Q4, identity.**
  - `Shell.serve` attaches the identity for every entrant: `Serve`, `Retrieve`, `RetrieveLegs`, and the adapter.
  - `Recheck` binds `e.UserID`, not the ctx user.
  - RV-2: `APITokenUser` plucks `user_id` into `sql.NullString`, and NULL or empty means not found. Is the
    `AccessToken`/`UserByID` path otherwise unchanged?
- **Q5, error rows.** Where `DatasetReadable` now returns an error instead of false (an empty user, M6
  `ErrInvalidPermission`, a DB error), check each entrant's answer against `enum_u4.md` §3 and the brief's "Error
  reach" list.
- **Q6, deletions.** Confirm that no live caller of `AccessibleE`, `Accessible` (DAO) or `GetJoinedTenantIDsByUserID`
  remains. Confirm that the rewrite of `TestKnowledgebaseDAO_LookupsReportDatabaseErrors` still tests something real.
- **Q7, pins.** For each binding item (#1-#4, #6-#9, r3a), confirm against the mutant logs that the named pin exists
  and goes red. The H-blank §6 mutant survives because the row read precedes the guard. Is the guard dead code, and
  should it stay?

## Report
Write incrementally to `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/review_u4callers_astra_r1.md`.

Report each finding as UNIT, VERDICT (CONFIRMED / PLAUSIBLE), REASON, EVIDENCE (file:line or command output), and
SCOPE (what a fix may touch). Label each one as a regression in this diff or as pre-existing. End with a verdict:
ACCEPT, ACCEPT-WITH-FIXES or REVISE.
