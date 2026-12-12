# RC-672 U4b diff review r1 (82c1d8dbfe..497351a772, worktree ragflow_go-rc649, branch rc672/u4b)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.177.3, read-only sandbox, exit 0. Findings verified against the code by the reviewer agent (Claude). Raw Codex output: /tmp/claude-1000/s/959876224773/scratchpad/codex.out (scratch; not retained).

## Impact checked

| Symbol | Tool | Callers / implementers |
|---|---|---|
| `processBatch` | codegraph callers/callees | production `processClaim`; 16 test callers (incl. U1, rc644, rc649 fence, nav lifecycle) |
| `StripMergedSources` | codegraph callers | production: `processBatch` (consumer.go:847) via `Writer`; implementers `engineWriter`, `fakeWriter`, `exitWriter` (overrides) |
| `StripStructureSources` | codegraph callers/impact | production: `processBatch` (consumer.go:858) via `Writer`; implementers `engineWriter`, `fakeWriter`, `rc672StripRecorder` (B8), `rc672StructureStripper` helper (U2/U3/B6); `exitWriter` and `fenceWriter` inherit from embedded `*fakeWriter` |
| `stripSources` | codegraph callers | `engineWriter.StripMergedSources` (writer.go:1345), `engineWriter.StripStructureSources` (writer.go:1362) only |
| `DeleteStructureForDocs` | codegraph callers/node | production: `processBatch` (consumer.go:874); implementers `engineWriter`, `fakeWriter`, `exitWriter` |
| `structureRowType` | codegraph callers | `structureRowIdentity` (writer.go:971), `StripStructureSources` (writer.go:1369) |
| `Writer` wrappers | codegraph implementations + grep for embeds | no production wrapper; test wrappers `exitWriter`/`fenceWriter` embed `*fakeWriter` |
| knowledge_graph_kwd filter | grep (literal) over internal/engine | qdrant chunkstore_filter.go:103-105, elasticsearch chunk.go:1946, opensearch chunk.go:1898, oceanbase filter.go:145, serenedb common.go:149-162, infinity chunk.go:3266 match `type_kwd` OR `knowledge_graph_kwd` |

## Findings

| # | UNIT | VERDICT | Regression? | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| 1 | (b) early return / nav | FIX | Both: the new trigger is a regression of this diff (Codex labels it a regression); the mechanism is pre-existing (reviewer agent) | A wiki-only completion of an unrelated doc `e` loses its nav entry once the batch leaves the wiki-only fast path. New trigger: `[D(d), C[wiki](d), C[wiki](e)]` with unchanged wiki contributions: base returned early at consumer.go:810 (correct for `e`); now `replaced={d}` keeps going, `productsForVariants` drops `e`'s tree products, `completedDocsWithoutNavInput` (consumer.go:1319) sends `e` to `removeNavLocked` (consumer.go:958). Pre-existing reach of the same mechanism on base: `[D(f), C[wiki](e)]`, `[C[full](f), C[wiki](e)]`, and (SUSPECTED as unintended) a lone `C[wiki](e)` whose wiki diff has affected keys: all bypass the fast path and remove `e`'s nav. That is wider than RC-700 (which covers only the same-doc `C[full],C[wiki]` shape). For `d` itself the removal is correct: it matches the two-batch reference, and since a replaced doc is not in `delIDs` this is the only place its stale nav is removed. VERIFIED (new trigger and the two mixed-batch base shapes) | consumer.go:810, :931-947, :955-961, :1319-1331; wiki publisher knowledge_compiler_wiring.go:456 emits `["wiki"]` and leaves tree rows | A fix may touch the nav-removal selection (`completedDocsWithoutNavInput` or its call at consumer.go:958) and add a two-doc cell next to U1/B5. Constraints: a replaced doc with a wiki-only trailing run must still lose its nav (U1 #4), and `TestProcessBatchRemovesNavigationForGraphOnlyDocument` (nav_lifecycle_test.go:169) must still pass, so a blanket "nav variants only" rule is wrong; Codex's narrow scope (exempt only non-replaced wiki-only completions) fits. Fold into U4b or register: lead's call |
| 2 | (b) unsupported engine | NIT | Pre-existing behaviour extended | On an engine where `DatasetStructureSupported` is false, a same-batch re-parse (`D,C`) now fails the batch at `StripStructureSources`/`DeleteStructureForDocs` (writer.go:1358, :1036); base only failed batches with a retraction. Consistent with the existing fail-loudly contract for retractions, which already fail every delete on such engines. VERIFIED | writer.go:364-382, :1036-1038, :1358-1360 | none required; mention in the ledger if unsupported engines matter |

## Answers to the narrow questions

- (a) OK, VERIFIED. Rows #1-#12 produce the §1.1 outcomes. D and X reset the union (default branch sets `variants=e.Variants, allVariants=false`; next C/E sees winEvent not C/E and resets). An empty-Variants entry anywhere in the trailing run sets `allVariants`, emitted as nil (all). `replaced` = sawDeleted && winner C/E, exactly §1.1's rule; `sawDeleted` survives X, so #9 `D,X,C` is replaced; `X,C`/`X,E` without D is not. Strengthened U1 #4 `C[structure,tree],D,C[wiki]` pins the reset at D (notMerged), killing `go-union-spans-deleted`.
- (b) OK, VERIFIED (apart from finding 1). A replaced doc is in `completed`, so neither the "nothing to merge" return nor the fast path (now gated on `len(replaced)==0`) skips it; the only other exits are errors (wiki diff, a preceding locked step, stale claim), which leave the batch for reclaim. Order: StripMergedSources(retracted) -> StripStructureSources(replaced) -> DeleteStructureForDocs(sorted dedup union), each in its own `withWriteLock` with the generation check inside. R6(b) caveat (in-flight update after cancel) is shared by the helper, pre-existing.
- (c) OK, VERIFIED. `WriteMergedStructure` writes the role only in `type_kwd` (writer.go:782-790), but each engine `DatasetStructureSupported` admits (infinity, elasticsearch, opensearch, qdrant; types/structure.go:14-19) maps a `knowledge_graph_kwd` filter to `type_kwd OR knowledge_graph_kwd`, the same filter `DeleteStructureForDocs` already relies on; such rows are found. `structureRowType` prefers `type_kwd`, so a Wiki row cannot pass even with `knowledge_graph_kwd=entity`: `mergedChunkMap` stamps `wiki_<kind>` (writer.go:1272) and `ProjectWikiGraph` stamps `wiki_entity`/`wiki_relation` (writer.go:2260, :2317). R4 (both fields selected) and R7 B6 cells present.
- (d) OK, VERIFIED. `StripMergedSources` passes nil extra filter, the original four select fields and a nil match; filter, Asc("id") ordering, 2000-row offset paging, update-then-delete, history recording unchanged.
- (e) OK, VERIFIED. No remaining reader of `tombs`, `pendingTombClear`, `deletedSet`. The tombstone never changed dispatch (only scheduled its own clear), and `deletedSet` could not match a completed doc since each doc has exactly one class. Failed batches stay unacked and reclaim replays entries in order, so `replaced` is recomputed.

## Verified clean
Classification and union, destructive ordering and locking, structure filter/predicate, shared helper equivalence, dead-code removal, Writer implementers (build-satisfied; exitWriter/fenceWriter inherit). Codex left the tree unchanged (`git status`: only untracked .codegraph/.serena; .serena/project.yml md5 unchanged).

## Tests touched
structure_merge_test.go (fakeWriter records args, new method), rc672_u4b_test.go (U1 #1-#12, U2 predicate, U3 unsupported engine), rc672_u4b_qdrant_integration_test.go (B1-B11). Not re-run (gates already green per lead).

## Verdict
APPROVE-WITH-FIXES: no blocker in the strip/classification logic; finding 1 (new trigger = regression of this diff, mechanism pre-existing and wider than RC-700) needs a narrow fix with a two-doc pin, or a register entry by the lead's decision, before merge.

## Lead disposition (2026-12-12)

- **F1: confirmed in the code. It is fixed inside U4b, not merely registered,** because its new trigger is a
  regression of this diff.
  - Brief: `audits/rc672_u4b_f1_fix_brief.md`.
  - Emitters of `Variants == ["wiki"]`:
    - the dirty Wiki replace (`knowledge_compiler_wiring.go:456`), which leaves the tree rows live;
    - `mergeCompiledVariants(old, current)` (`pipeline_executor.go:537`), which yields `["wiki"]` only for a document
      without tree or pageindex products, so without nav.
  - So the fix exempts a wiki-only completion from nav removal unless its document is in `replaced`. The exemption
    also covers the pre-existing shapes, which are registered separately.
- **F2: accepted.** The failure is pre-existing on retractions, and U3 (`TestRC672U3StripStructureUnsupportedEngine`)
  pins it for the new shape.
- **(c), lead check:** the B-pins run `processBatch` with the real `engineWriter`.
  - Their structure rows come from `WriteMergedStructure`, with the role in `type_kwd` only.
  - B6 adds a hand-built row that carries only `knowledge_graph_kwd` as an extra case.
  - The non-Qdrant engines' handling of `knowledge_graph_kwd` was verified by grep only. All of them already serve
    the same filter in `DeleteStructureForDocs`.

## Round 2 (fix diff 497351a772..86c15cf5c5)

Reviewer: codex gpt-6.1-terra, high effort (profile: default). The brief named this model; the agent file names sol.
Codex returned APPROVE. Claude's Step-4 verification adds finding R2-F1, so the verdict is REJECT.
Codex ran read-only and the tree was unchanged afterwards. The gates were supplied by the lead and were not re-run.

### Impact checked (codegraph CLI, worktree index)
- `completedDocsWithoutNavInput`: one caller, `processBatch`, at consumer.go:958.
- `removeNavLocked`: called by `processBatch` at consumer.go:882 (retraction) and consumer.go:959 (completions without nav input).
- Emitters of an exactly-["wiki"] variant set:
  - from the lead: knowledge_compiler_wiring.go:456 and pipeline_executor.go:537;
  - added in this round: knowledge_compile_status.go:51 (`PublishEnabled`). Its variants come from the doc's persisted
    compiled rows, including unavailable rows (`documentKnowledgeCompileTypes`, :59-108).

### Findings
- **UNIT: Disabled doc, then dirty-Wiki completion in one batch.**
  - **VERDICT:** FIX. This is a regression. Status: VERIFIED for reachability; the user-visible effect is SUSPECTED.
  - **REASON:**
    - Batch `[X(d), C[wiki](d)]`, where d has tree rows.
    - Classification makes C the last event, so d is "completed" with Variants ["wiki"]. `sawDeleted` is false, so d is
      not in `replaced` and not in `retractedDocIDs`.
    - Before the fix, `completedDocsWithoutNavInput` removed d's nav, because d had no nav input. After the fix, the new
      skip keeps d's nav, and the removal at :882 never sees d.
    - Result: the nav of a disabled document stays live.
  - **EVIDENCE:**
    - knowledge_compiler_wiring.go:211-212: a disabled doc (Status "0") goes to `replaceDirtyWikiProducts(..., nil, true)`.
    - That function ends at :456 with `PublishCompleted(..., ["wiki"])` when the claim is current. It has no early return
      on empty rows (:420-456).
    - consumer.go:733-766: C resets variants after X and wins the classification. No disabled flag is analogous to
      `sawDeleted`.
    - consumer.go:1331-1334: the skip.
    - consumer.go:835/882: the retraction covers `retractedDocIDs` only.
    - Nav rows are written with available_int=0 and read with IncludeUnavailable (nlp/datasetnav.go:37-38, :204-208).
      Nav reads therefore do not filter on document availability.
    - Not verified: whether downstream retrieval after nav routing drops the disabled doc's chunks. If it does, the
      effect is a wasted route rather than a leak.
  - **SCOPE:**
    - Fix: the skip condition in `completedDocsWithoutNavInput`. Also do not skip when the doc's batch carried a
      doc_disabled before its trailing completion, for example a `sawDisabled` set built next to `replaced` and sorted
      the same way.
    - Pin: one new cell `[X(d), C[wiki](d)]` in `TestRC672U4WikiOnlyBystanderKeepsNav` that expects d to be removed.
    - The existing pin has no batch with a disable in it.
- **UNIT: Same batch shape, structure contribution.**
  - **VERDICT:** register entry. This is pre-existing and SUSPECTED.
  - **REASON:** in the same `[X(d), C[wiki](d)]` batch, d is in neither `retractedDocIDs` nor `replaced`. The G3 strip
    (consumer.go:870) and the structure retraction therefore skip d's dataset-level structure contribution while d is
    disabled. This was already true at 497351a772.
  - **SCOPE:** the bug register. Not in this fix loop.

### Answers
1. Impact: see above.
2. `replaced` is safe for `slices.BinarySearch`. OK, VERIFIED.
   - Appended at consumer.go:765, sorted at :771, read at :1332.
   - Between those lines it is only copied (:870 `append(append([]string(nil), delIDs...), replaced...)`), never
     mutated.
   - Codex cited :750/:769/:1331; the correct lines are those above.
3. There are two cases.
   - **X then E[wiki]: safe.**
     - E's variants are derived from persisted rows, so a doc with tree or pageindex rows always gets an E that carries
       that variant, and its nav is restored through `navIn`.
     - An E[wiki] means the doc has no tree rows and therefore no nav.
     - An X in its own batch removes nav at :882.
     - pipeline_executor.go:537 unions the old and current variants (:1113-1118), so a tree-to-Wiki template change still
       carries tree, and its nav is removed.
   - **X then C[wiki] in one batch: unsafe** (R2-F1).
4. The pin drives the real `processBatch`, the real nav selection and a recording NavService. OK.
   - The wrappers stub only Wiki merged-page storage: `LoadMergedWikiPages` returns nil and `DeleteMergedWikiPages` is a
     no-op. They do not mask the nav path.
   - Case 1 cannot take the unchanged fast return at :810, because `replaced` is non-empty. Case 2 changes the Wiki
     content.
   - Gap: there is no disable cell (R2-F1).

### Verdict
REJECT. R2-F1 is a narrow but VERIFIED-reachable regression, fixable in one condition plus one pin cell. This is round 2,
the final round, so the operator decides between a scoped fix and merging with R2-F1 recorded as a gap.

## Lead disposition, round 2 (2026-12-12)

- **R2-F1: confirmed by reading.**
  - A disabled document (`Status == "0"`) takes `replaceDirtyWikiProducts(..., true)`
    (`knowledge_compiler_wiring.go:211-212`), which publishes `PublishCompleted(["wiki"])` (`:456`).
  - In `[X(d), C[wiki](d)]`, d is classified as completed and is not in `replaced`. The F1 exemption then keeps a
    disabled document's nav; `497351a772` removed it.
  - It is a regression of `86c15cf5c5`.
  - Candidate fix, not applied: build the nav exemption's "not replaced" set from documents whose batch saw a
    `doc_deleted` **or** a `doc_disabled` (a sorted set next to `replaced`). `replaced` stays D-only for the strip. Add a
    pin cell `[X(d), C[wiki](d)]` that expects d's nav removed.
- **R2-F2: pre-existing, registered as RC-706.** The same shape skips d's structure retraction while d is disabled.
- **Round cap reached.** Per CLAUDE.md, the operator decides between a scoped fix (a third round) and merging with
  R2-F1 recorded as a gap. Nothing merged.

## Round 3 (fix diff 86c15cf5c5..79d64bd454)

Reviewer: codex gpt-6.1-terra, high effort (profile: default). The brief named this model; the agent file names sol.
Codex returned APPROVE, and Claude's Step-4 check agrees. Codex ran read-only and the worktree was unchanged afterwards.
No tests were run. The gates were supplied by the lead.

### Impact checked (codegraph CLI, worktree index)
- `completedDocsWithoutNavInput`: one caller, `processBatch` (consumer.go:970).
- `removeNavLocked`: two calls in `processBatch` (consumer.go:894 retraction, :971 completions without nav input).
- `processBatch`: production caller `processClaim`, plus test callers.
- `navInputFromProducts`: `processBatch` and the nav dispatch tests.
- `navRetracted` (grep, a literal): declared at :710, appended at :776, sorted at :783, passed at :970, and read only
  inside the helper at :1345.

### Findings
- **UNIT: Q1, `navRetracted` construction and lookup.** VERDICT: OK. VERIFIED.
  - The set is appended only in the `EventTypeCompleted, EventTypeEnabled` arm of the winner switch (consumer.go:764-777).
  - It is sorted at :783, before the `slices.BinarySearch` at :1345, and is never mutated in between.
  - `sawDisabled` is set only for `EventTypeDisabled` (:751-753). `sawDeleted` is unchanged.
- **UNIT: Q2, over-removal by the D-or-X union.** VERDICT: OK. VERIFIED. No regression.
  - The removal set is a subset of the set at 497351a772, which removed every completion without nav input. The fix only
    narrows the 86c15cf5c5 exemption by docs whose batch carried an X.
  - The variant union is per document and runs over the trailing completion run (:739-746). A doc_enabled after the X
    takes its variants from persisted rows (`knowledge_compile_status.go`), so a doc with tree or pageindex rows is never
    exactly ["wiki"] and is upserted through `navIn`. A doc with an exactly-["wiki"] E has no tree rows and no nav, so its
    removal is a no-op, as it was at 497351a772.
  - A wiki-only C after an X with no E in between comes from the dirty-Wiki replace of a doc that is still disabled
    (knowledge_compiler_wiring.go:211-212, :456), so removing its nav is correct.
  - A re-enable whose E lands in a later batch than C restores nav in that later batch through `navIn`.
  - No exactly-["wiki"] completion after an X or a D was found whose doc should keep its nav.
- **UNIT: Q3, other changes.** VERDICT: OK. VERIFIED.
  - The diff changes nothing else. `replaced` is still D-only (:772-774) for the strip, and the early return (:822)
    still keys on `replaced`. The accepted unchanged-Wiki gap (RC-706) is unchanged.
- **UNIT: pin `disabled_then_wiki`.** VERDICT: OK.
  - rc672_u4b_test.go:337 drives the real `processBatch` with `[X(d) full, C[wiki](d)]` and changed Wiki content, so the
    early return is not taken. It asserts that d is removed.
  - Codex line citations :758/:780/:1344 are off by a few lines; the correct lines are those above.

### Verdict
APPROVE. Model actually used: gpt-6.1-terra, high effort.
