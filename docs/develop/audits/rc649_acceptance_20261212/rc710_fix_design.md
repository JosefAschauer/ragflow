# RC-710 fix design (2026-12-13, lab session 13g)

**Status:** Terra r1 (gpt-6.1-terra, high) gave APPROVE WITH FIXES; Codex itself returned REJECT, downgraded after
each finding was checked against the code. The fixes are folded in below ("Round 1 folds", which overrides the earlier
sections where they conflict). Neon r2 (gemini-4-neon-high): APPROVE WITH CHANGES, folded in "Round 2 folds", which
overrides both. Not implemented. Review files: `res/rc710/review_rc710_design_terra_r1*.md`,
`res/rc710/review_rc710_design_neon_r2.md`.
**Inputs:**
- Diagnosis: `rc710_diagnosis.md`.
- Deterministic matrix: `TestRC710Diag` and `TestRC710DiagSharedSlug`, branch `rc710/diag` `4922fafa18`, worktree
  `/home/jo/rf/ragflow_go-rc710`.
- Runs: `res/rc710/diag_run1.txt` (6 cells) and `res/rc710/diag_run2.txt` (10 cells).

## Hard facts (verified this session, code at `e036172c75`; the `rc710/diag` code is identical outside the test)

**Batch flow** (`internal/ingestion/knowledge_compile/consumer.go`):

1. `processBatch` classifies each document by its last event.
   - Only status winners (`doc_enabled`/`doc_disabled`) read `document.status`: `documentStatuses`, `:797-833`, U5.
   - Completion winners (`doc_completed`) are classified by event (`:834-853`), whatever the status.
2. `prepareWikiContributionDiff` (`wiki_contribution.go:341`) builds each completed document's current contribution
   from `LoadDocProductsByDocs`, which has no status filter. It diffs that against the stored contribution and yields
   the affected keys and slugs.
3. The page load `LoadDocumentWikiPagesBySlugs` (`reader.go:447`) re-reads the status (`enabledDocumentIDs`, `:455`,
   upstream #20154). It keeps only rows whose `doc_id` is not at status 0.
   - It returns every document-level page on the affected slugs, from batch and non-batch documents alike. The consumer
     keeps the rows whose key is affected (`consumer.go:1030-1038`).
4. `mergeWikiProductsBySlug` (`consumer.go:1463`) folds only the loaded rows. `current` starts from the first candidate
   and does not union with the stored merged row. So a document the load drops falls out of the rewritten page.
5. `ProjectWikiGraph` (`writer.go:1734`) runs before the contribution commit (`consumer.go:1378` vs `:1387`).
   - It reprojects the whole dataset graph from `loadActiveDocumentWikiPages` (`writer.go:1881`), which reads the
     status again over every document.
6. `commitWikiContributions` (`wiki_contribution.go:442`) stores each completed document's contribution from step 2
   and deletes each retracted document's contribution.

**Where things happen and who calls what:**
- **One batch per dataset at a time:** `TryClaim` takes a dataset with no live lease (`scheduler.go:155`). Writes are
  fenced by the claim token under the dataset lock (`withWriteLock`, `consumer.go:443`).
- **Status events are published after the status write commits:**
  - Bulk path: `document_dataset_update.go:177`, after the status and vision-availability writes.
  - Single-document path: `document_parse.go:1152`.
  - A publish failure is only logged (`knowledge_compile_status.go:61`). A lost event is a separate gap, outside this
    unit.
- **Completion publishers do not check status:**
  - `ingestion_service.go:1680` (parse completion).
  - `knowledge_compiler_wiring.go:456` (Wiki refresh).
  - One route to a completion winner at status 0: a disable that commits while the document's parse or Wiki refresh
    is running. Not observed in the lab.
- **`LoadDocumentWikiPagesBySlugs`:**
  - One production caller: `consumer.go:1030`.
  - Implementers: `engineReader`, plus the test fakes `rc672WikiPageReader`, `rc672Reader`, `fenceReader` and
    `rc710Reader` (diag).
  - Tests: `reader_test.go:63` (`TestWikiReadersFilterDisabledDocuments`) and `deps_failfast_test.go`.
- **`enabledDocumentIDs`** has two callers (`codegraph callers`):
  - `LoadDocumentWikiPagesBySlugs`.
  - `loadActiveDocumentWikiPages`, whose own callers are `ProjectWikiGraph` and the two tests above.
- **Contribution writers:**
  - `commitWikiContributions`: the consumer, both commit sites `:979` and `:1388`.
  - `ClearDataset`: the rebuild, `consumer.go:518`.
  - `RebuildWikiContributionBaselines` (`restore_state.go:111`). No caller in this tree (whole-repo grep): the
    enterprise restore calls it, and its `docIDs` cannot be read here.
- **No-database path:**
  - `enabledDocumentIDs` reports `statusAvailable=false` and the reader applies no filter.
  - The consumer classifies by event (`c.db == nil`).
- **Test seam for the merge LLM:** a two-document group on one slug calls `rewriteMergedWikiPages`, which needs
  `kccommon.ResolveDeps`. Tests install a stub with `kccommon.SetDepsResolver` (`deps.go:276`).

## The cells (all fail today; run 2)

"Disagree" means the stored contribution says the merged page carries the document, and the page does not, or the
reverse.

| Cell | Batches | Today |
| --- | --- | --- |
| S-1, status rule | d `[E]`@1, flip to 0 before load; `[D,E,D]`@1; `[E]`@1 | disagree after 1-3; end without d |
| S-1, event rule | same | disagree after 1-2 (2 = mirror); healed by 3 |
| split, both rules | d `[E]`@1→0; `[D,E]`@1 | end without d |
| **completion at 0** (new), both rules | d `[C]`@0, no flip; `[E]`@1 | disagree after 1-2; end without d |
| **shared slug** (new), both rules | x merged alone; d `[E]`@1 with x flipped to 0 before load; x `[D,E]`@1 | x ends enabled with a stored contribution and off the page |

- **The completion-at-0 cell is deterministic** (no race). Its first batch merges by event, the load drops d, and the
  contribution is stored.
- **The shared-slug cell involves a document outside the batch.**
  - x's contribution stays stored and is not part of the batch.
  - The load drops x because x is momentarily disabled.
  - x's own `[D,E]` batch reads status 1, finds previous == current and writes nothing.
  - So fixing only the batch's own documents (handover option (a) as worded: "others by the DB filter") leaves this
    cell failing.

## Invariant the fix restores

For every key an affected batch rewrites, the merged page's source documents are:
- the documents whose contribution, as committed by this batch, holds that key;
- plus documents with no stored contribution whose status is not 0. This fallback keeps today's behaviour for
  legacy rows.

The fallback can only produce "page without contribution". The document's own later event heals that: its previous
contribution lacks the key, so the key is affected. It never produces "contribution without page", which is the
direction that sticks.

## Design

### D1. One status read classifies every winner (`processBatch`, `consumer.go:797-853`)

When `c.db != nil`, read the status of every winner, not only of status winners (one query, as today).

| Winner | status 0 | row gone, batch has `doc_deleted` | row gone, no `doc_deleted` | other (NULL included) |
| --- | --- | --- | --- | --- |
| status event (unchanged) | disabled | deleted | dropped | completed, nil Variants |
| `doc_completed` (new) | disabled | deleted | dropped | completed, **its event Variants** (unchanged) |

- **Reason:** a disabled document must not merge. Today its completion merges its nav, structure and contribution,
  and only the Wiki load filters it. That is the completion-at-0 cell.
- **`replaced` / `navRetracted`:** bookkeeping is unchanged for completion winners that classify as completed.
- **Row gone without `doc_deleted`:** today such a winner merges a document whose row is deleted. If its delete batch
  already ran, nothing retracts the merge again. Dropping it matches the status-winner rule.
- **`c.db == nil`:** unchanged. Every winner is classified by event.

### D2. The page load is decided by the batch and the contribution store, not by a second status read

**`engineReader.LoadDocumentWikiPagesBySlugs`** drops its status filter.
- It returns every document-level page row on the slugs.
- Its only production caller is the consumer.
- `enabledDocumentIDs` stays for the graph (D4).

**The consumer** (`consumer.go:1025-1039`) keeps a loaded row `(doc, key)` only if the key is affected and:

1. `doc` is completed in this batch → keep iff `key ∈ currentByDoc[doc]`.
   - This is the contribution the batch commits.
   - It also drops the rows of a completion whose Variants exclude `wiki`. Today those rows merge while the committed
     contribution is empty: a healable mirror.
2. `doc` is retracted in this batch (deleted or disabled) → drop. This is the mirror direction, made explicit.
3. `doc` is outside the batch and has a stored contribution → keep iff `key ∈ stored[doc]`. This covers the
   shared-slug cell.
4. `doc` is outside the batch with no stored contribution:
   - `c.db != nil`: keep iff the row exists and the status is not 0. One `documentStatuses` call for these documents
     only.
   - `c.db == nil`: keep (today's no-database behaviour).

**The stored contributions in rule 3 come from one batched read.** A new `GetMany(ctx, tenant, dataset, docIDs)`
(`map[docID]contribution`):
- on `wikiContributionStore`, with an engine implementation: one `Search` per chunk of 200 state ids, filter
  `id IN`, `type_kwd`, `available_int 0`;
- on the memory and unconfigured stores.

Only documents present in the loaded rows and outside the batch are read.

**Not chosen: (b) "the stored contribution follows the pages loaded".**
- It covers the batch's own documents only. To cover the shared-slug cell, it would also rewrite non-batch documents'
  stored contributions, so it needs the same read and adds writes.
- It keeps the second status read as the decider.
- Signatures must come from `currentByDoc` either way.

### D3. Contribution commit

Unchanged. Under D1 and D2, the batch's own documents are merged exactly as committed. The contributions of
non-batch documents are untouched and are what the load used.

### D4. Graph projection

The projection stays on its live status read. The argument that it converges:
- It reprojects the whole dataset on every batch that reaches `:1378`.
- Every status change publishes an event after its commit.

**Early exits that skip the projection:**
- `:875` (nothing classified): only dropped documents, whose rows are gone.
- `:897`: needs `wikiOnly`. A status winner never qualifies (it classifies with nil Variants, `:824`). A completion
  winner qualifies only with no affected key and no retraction.
- `:977` (no completion, no affected key): a retraction of a document with no stored contribution.

**One residual staleness, pre-existing and not caused by RC-710's mechanism:**
1. y has no contribution and is enabled.
2. Another batch projects y into the graph while y's enable is pending.
3. y is disabled before its own batch runs.
4. y's `[E,D]` batch reads 0, has no previous contribution, and exits at `:977` without projecting.
5. The graph keeps y until the next batch of the dataset that merges.

**Proposal:** record this as its own register entry (RC-712, class C: a stale graph that the next merge corrects) and
keep it out of this unit. The alternative is to project in the `:977` path whenever a retracted document has
document-level Wiki pages. That puts a full-dataset projection on such disables. See question Q2.

## Pins (the fix unit's tests; each with a mutant that must fail it)

The diag cells become the pins, with the assertion reversed to "agree after every batch". Status-rule cells also
assert the end state. Cells marked * need the `SetDepsResolver` chat stub, because two documents share a slug.

| Pin | Cell | Expected after the fix | Mutant that must fail it |
| --- | --- | --- | --- |
| P1 | control, both rules | agree; d on page | none (control) |
| P2 | S-1, status rule | agree after 1-3; end with d | M3: classified documents fall back to the status filter |
| P3 | S-1, event rule (mirror at 2) | agree after 1-3 | M1: remove the batch-retracted drop |
| P4 | split, both rules | agree; end with d | M3 |
| P5 | completion at 0, status rule | batch 1 classifies d disabled (retracted, no contribution stored); end with d after `[E]` | M4: completion winners skip the status read |
| P6 | completion at 0, no database | agree, and d is merged (status unknown → merge) | none (documents the no-database contract) |
| P7* | shared slug, status rule | x on the page after batch 2 and at the end | M5: non-batch documents decided by status, not by contribution |
| P8 | mirror, explicit: d `[D]`@0, enable commits before the load | d's rows not loaded; no contribution; agree | M1 |
| P9 | completion whose Variants exclude `wiki`, rows on an affected slug | its rows not merged | M2: rule 1 keeps every row of a completed document |
| P10 | fallback, non-batch document without a contribution: status 0 / 1 / NULL / row gone / no database | drop / keep / keep / drop / keep | M6: the fallback ignores status; M7: NULL treated as 0 |
| P11 | D1 table: completion winner at 0 / row gone with `doc_deleted` / row gone without / NULL | disabled / deleted / dropped / completed with event Variants | M4; M8: event Variants replaced by nil |
| P12 | `GetMany` engine store: one `Search` per 200 ids, filter shape; memory parity | as stated | M9: per-document `Get` loop (call count) |

**Expected test churn (to enumerate before code, not to guess):**
- Unit tests that process `doc_completed` with a database consumer but no document row now drop the document (D1).
- `TestWikiReadersFilterDisabledDocuments` loses its slug-load half (D2). Its graph half stays.
- The fake readers implementing `documentWikiPageReader` need no change, because the interface is unchanged.
  **Wrong for `rc710Reader`** (r1 finding 1): see "Round 1 folds".

## Out of scope

- **RC-709** (stale contribution row after a re-parse with no variants). It stays separate.
  - Under D2 rule 3, such a row keeps a key only if the document still has a page row on that slug. Its rows are
    gone after the re-parse, so nothing is merged from it.
  - D2 neither fixes nor widens it.
- **Lost status events** (publish failure is only logged).
- **Restore baselines for disabled documents.** If the enterprise restore passes disabled documents to
  `RebuildWikiContributionBaselines`, rule 3 merges them while they stay disabled. Today, the reverse happens: a
  stuck "contribution without page".
  - This tree cannot read the enterprise caller.
  - Q3 asks how to record it.

## Round 1 folds (Terra r1, 2026-12-13; binding on the implementation)

| r1 # | Change |
| --- | --- |
| 1 | **Pin harness.** `rc710Reader` drops its status filter, because the production reader no longer has one after D2. It keeps only the `beforeLoad` flip hook. The pins install a chat stub through `kccommon.SetDepsResolver` wherever two documents share a slug: the shared-slug cells, both rules (under the no-database rule, rule 4 keeps d in batch 1). |
| 2 | **Pin writer.** It tracks, per key, the source documents of the last write. A write without d clears d. `DeleteMergedWikiPages` and `StripMergedSources` clear it. The agreement is asserted after every batch in every cell, including the shared-slug cell. P9 relies on this. |
| 3 | **Churn.** D1 reverses `TestRC653S7_CompletionAndDeletionKeepTheirEventClass/doc_completed_status_0` (`rc653_u5_test.go:244-256`, which asserts "merged, not retracted"). It becomes the status-0 row of P11. Before writing code, the implementer lists every other test that processes `doc_completed` with a database consumer. |
| 4 | **`GetMany`.** It sets `Limit` to the chunk size: Qdrant defaults an unset limit to 30 (`qdrant/chunkstore_search.go:44-46`). P12 asserts the limit, a full chunk of 200 ids, and absent ids. Implementers: the engine, memory and unconfigured stores, **plus the test `recordingStore`** (`rc649_fence_test.go:180`). |
| 5 | **Replaced documents.** A document's rows can be absent at another batch's slug load (removed before its `doc_deleted`, or between `LoadDocProductsByDocs` and the slug load). Rule 3 then drops the document while its contribution keeps the key. That sticks only if the replace batch finds an identical signature. **Fix in this unit:** for every document in `replaced`, every key of its previous contribution is affected. New pin **P13:** x stored on k; another document's batch loads k while x's row is absent (x dropped); then x `[deleted, completed]` with an identical signature. x ends on k. Mutant M10: replaced documents get no forced keys. The invariant's wording is narrowed to "rows present at the slug load". |
| 6 | **D4 is wrong as argued.** A `[D,E,C(wiki)]` or `[E,C(wiki)]` batch whose winner is C classifies as completed, wiki-only and unchanged. It exits at `:897` without projecting, even under D1. **Decision (Q2):** D4's convergence claim is withdrawn. The graph keeps its live read in this unit. The stale graph after the `:897` and `:977` exits is registered as **RC-712 (lab, class C:** the next merging batch of the dataset corrects it). This is pre-existing. |
| 7 | **Invariant wording.** "Previous lacks the key" does not hold on the legacy upgrade path (previous rebuilt from `source_doc_ids`). The end state is still correct. |
| 8 | **P8 wording.** P8 asserts "the retracted document is not merged". Its rows are loaded and then dropped. |
| 9 | **Diagnosis record wording.** "Every later enable is a no-op" holds only while no other document affects the key. "The graph reprojects on every batch" holds except at the early exits. Corrected in `rc710_diagnosis.md`. |
| 10 | **No design change.** The brief's "all 10 fail" was wrong: the 2 controls pass. |

**Q3 decision.** Rule 3 stays free of any status read. RC-712's register entry also records the enterprise restore
contract: `RebuildWikiContributionBaselines` must receive only the documents that were enabled at the restored point.
Unverifiable here, and pinned in the enterprise repository.

**Q4.** `consumer.go:1030` is the only production reader of the slug-load result.

## Round 2 folds (Neon r2, gemini-4-neon-high, 2026-12-13; binding, override r1 where they conflict)

**Review.**
- Neon r2 returned APPROVE WITH CHANGES with 5 findings. The lead verified each against the code.
- Record: `res/rc710/review_rc710_design_neon_r2.md`, brief `…_neon_r2_brief.txt`.
- Run: 584 s, 0 denials, 3 `read_file` range errors, no web search; both trees unchanged.
- The churn enumeration (`rc710_churn_enumeration.md`) was written in parallel. Its items are folded here too (marked E).

| # | Change |
| --- | --- |
| N1 | **The pin reader serves live merged pages.** `rc710Reader` embeds `rc672WikiPageReader`, whose `LoadMergedWikiPages` returns nil (`rc672_u4b_test.go:232`). `deleteMissingScopedWikiPages` takes its deletion ids only from that snapshot (`consumer.go:1614-1624`), so `DeleteMergedWikiPages` never runs in a pin. `rc710Reader.LoadMergedWikiPages` returns the pin writer's current merged pages, each with `ID`, `Meta["slug"]`, `Meta["page_type"]` and `Meta["source_doc_ids"]`. The writer maps `ID → key`, so a `DeleteMergedWikiPages(ids)` clears those keys. |
| N2 | **Scope of the agreement assertion** (narrows r1 #2). After every batch, every cell asserts: (i) no document with a stored contribution holding `k` is missing from `k`'s page (the direction that sticks); (ii) every document on `k`'s page either has a stored contribution holding `k`, or has none and is kept by rule 4 (status ≠ 0 or no database). **P13 batch 2** is exempt by construction: x's row is absent. It asserts the disagreement exists, then agreement after batch 3. |
| N3 | **Chat stub in every pin.** Each pin installs the `kccommon.SetDepsResolver` stub, not only the `*` cells. P13 always folds two documents on k, and P9 and P10 can. |
| N4 | **Fold #5 mechanics.** `replaced` is passed into `prepareWikiContributionDiff`. For each replaced document, every page of `previousByDoc[doc]` (the legacy-rebuilt previous included) adds `page.Key` to `affectedKeys` **and** its non-empty `page.Slug` to `affectedSlugs`. Without the slug, the load omits the slug and the scoped cleanup deletes the live page. |
| N5 | **P12 extended.** A 201-id input makes 2 `Search` calls with `Limit` 200 and 1. Duplicate ids are deduplicated before chunking. Empty input returns an empty map with no `Search`. `unconfiguredWikiContributionStore.GetMany` returns `errEngineNotConfigured`, and `TestNewWikiContributionStoreWithoutEngineFailsFast` gains a `GetMany` row. |
| E1 | **D1 query scope.** "Every winner" means status and completion winners only. A batch with neither issues no status query. `newExitHarness` (`rc649_exit_test.go:131-151`) has no `document` table and runs `doc_deleted` batches. |
| E2 | **P11 gains a row:** a status-read error in a batch whose only winner is a completion fails the batch. Mutant **M11:** the read error is ignored when no status winner is present. |
| E3 | **Fold #5 cost, accepted and recorded.** A replaced document whose new contribution has the identical signature now re-merges every one of its keys. On a slug shared with another document that is an LLM rewrite (`rewriteMergedWikiPages`). Identical Wiki output after a re-parse needs identical LLM compile output, so this is expected to be rare. The narrower alternative was not reviewed and is not taken: force only keys whose stored merged page lacks the document in `source_doc_ids`. Revisit if lab logs show re-parse rewrites. `TestRC672B4/B5` stay green: `rc672Reader` serves no merged pages, so nothing is deleted. Neon r2 (a) and the lead re-read of `consumer.go:1614-1660` agree. |

Review rounds: 2 of 2 used (Terra r1, Neon r2). The remaining risk is E3 (cost only, no correctness gap).

## Questions for the reviewer (round 0; answered above)

- **Q1.** Is D1's widening (every winner's class decided by one status read) sound? In particular: the "row gone, no
  `doc_deleted` → dropped" row for completion winners, and the cost of one status query per batch instead of per
  status-winner batch.
- **Q2.** Should D4's residual graph staleness go to the register as RC-712 (C), or be fixed in this unit by projecting
  on the `:977` path?
- **Q3.** Restore baselines: record a register note that the enterprise caller must pass enabled documents only, or
  have D2 rule 3 also require status ≠ 0? The second reintroduces a status read for non-batch documents. A non-batch
  document at status 0 with a stored contribution is exactly the shared-slug cell, so it would reopen that cell.
- **Q4.** Is there a reader of the slug-load result other than the consumer filter at `:1034-1037` that relied on the
  reader's status filter?
