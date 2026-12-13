# RC-710 fix design review, round 1
Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default). Codex 0.177.4, exit 0. Raw output: review_rc710_design_terra_r1_last.md. Each finding was then checked against the code by Claude.

Verdict: APPROVE WITH FIXES. Codex said REJECT; see "Verdict" below.

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)

1. pins | defect | The diag cells cannot be the pins as they stand. rc710Reader still applies the status filter that D2 removes. Line 201 of the design ("fake readers need no change") is wrong for rc710Reader. As written, S-1, split and shared-slug would keep failing after D1+D2 because the fake drops d/x. | rc710_diag_test.go:31-51; design:122,201 | Pin harness: the fake slug load returns unfiltered rows. The event-rule shared-slug setup also needs a two-document rewrite stub: with no database, rule 4 keeps the uncontributed d in batch 1.
2. pins/test | defect | rc710Writer.pagesWithD only turns on. A write without d and DeleteMergedWikiPages (deleteMissingScopedWikiPages) never clear it. So it cannot observe P9, a page dropped for a non-wiki completion. It also cannot see any rewrite that omits d. | rc710_diag_test.go:56-75; consumer.go:1602-1665 | Pin writer tracks each key's sources after every batch, including deletes. The shared-slug pin should also assert the state after each batch, not only at the end.
3. D1 / test churn | gap | D1 reverses TestRC653S7_CompletionAndDeletionKeepTheirEventClass/doc_completed_status_0. That test asserts that a completion at status 0 is merged and not retracted. The design's churn list names only the "no document row" tests. | rc653_u5_test.go:244-256; design:198-201 | Churn list + S7 rewritten deliberately (that test becomes P11's status-0 row).
4. D2 / P12 | defect | GetMany must set Limit to the chunk size. The Qdrant engine defaults an unset limit to 30, so a 200-id chunk would silently return 30 contributions. The rest would then fall to rule 4. The existing Get sets Limit:1 for the same reason. | qdrant/chunkstore_search.go:44-46; wiki_contribution.go:96-107; design:136-140,196 | GetMany + P12: assert Limit, a full 200-id chunk, and absent ids.
5. D2/D3, invariant | gap (pre-existing, not widened) | The invariant holds only for rows that exist at the slug load. Rules 1 and 3 can keep only rows the load returns. Missing rows leave "contribution holds k, page lacks doc". Non-batch case: x's document-level rows are removed before its doc_deleted is published (event.go:122-124: "artifacts that were removed before the event was published"; document_parse.go:575). A batch for another doc on the slug then rewrites k without x. Batch case: rows are removed between LoadDocProductsByDocs and the slug load. Both heal on x's own delete, or on a re-parse whose signature differs. They stick only when x's next batch is [deleted, completed] (replaced) with an identical signature. Then there is no affected key, and replaced does not force a reload. Reachability needs an identical re-parse signature: SUSPECTED. | consumer.go:897,1025-1039; wiki_contribution.go:365-375,413-426 | Either narrow the invariant's wording to "rows present at load" and register the residual, or close it cheaply: for a replaced document, mark every key of its previous contribution as affected. The second needs a pin.
6. D4 | defect (the convergence claim) | The early-exit analysis is incomplete. :897 can swallow a status change that shares a batch with a later wiki-only completion. Example: y's [D,E,C(wiki)] (or [E,C(wiki)]) after another batch projected y out while it was at status 0. The winner is C, so the status read is 1. y is completed with Variants ["wiki"], so wikiOnly holds. The contribution is unchanged, so there is no affected key and nothing retracted. The batch exits with no projection and the graph keeps lacking y. Holds with D1 too: D1 keeps the event Variants for completion winners. Pre-existing. | consumer.go:770-793,886-900; design:157-165 | Q2: either drop the "converges" claim and register :897 and :977 together as RC-712 (C), or project in both early exits whenever the batch held a status event (sawDisabled/E). D1's widened read makes the second cheap.
7. design invariant text | low | "The document's own later event heals that: its previous contribution lacks the key" is not true for a document with no stored state. The legacy upgrade path rebuilds its previous contribution from merged pages' source_doc_ids. The resulting state is still correct: the page carries an enabled doc, and the legacy path retracts it correctly later. Only the claim is wrong; behaviour is not. Codex rated this a defect; downgraded after checking. | wiki_contribution.go:398-418; design:93-95 | Wording only.
8. P8 | low | Under D2 the rows of a retracted document ARE loaded and then dropped by rule 2. The observable is "not merged", not "not loaded". | design:117-118,192 | Pin wording.
9. diagnosis | low | "Every later enable is a no-op" holds only while no other document's change affects the key. The graph "on every batch" claim ignores the :875/:897/:977 early exits. | rc710_diagnosis.md:24-26,33-36 | Record wording.
10. brief hard fact | low | diag_run2.txt shows 8 of 10 cells failing: both controls PASS (lines 51-52). The design's "all fail" refers to its table, which excludes the controls, so the design is right. The brief's "all 10 cells fail" is the inaccurate statement. | diag_run2.txt:50-68 | None in the design.

## Answers
A. Walking D1+D2 with an unfiltered fake gives the following, batch by batch:
- S-1, status rule: the batch-1 rule-1 keep gives agreement. [D,E,D]@1 classifies completed, the contribution is unchanged and the page stays.
- S-1, event rule: batch 2 retracts d (rule 2 + strip). Batch 3 re-merges it.
- Split, both rules: passes the same way.
- Completion at 0, status rule: batch 1 is disabled (no previous; the legacy path finds no merged page), exits at :977, then the enable merges.
- Completion at 0, event rule: P6 merges d at status 0 by design.
- Shared slug, status rule: rule 3 keeps x in batch 2 (needs the rewrite stub). x's [D,E] exits at :897 with x on the page.

All of this holds only with the fixes to findings 1 and 2. The expected values in the pin table are correct apart from P8's wording.

B. StripMergedSources, mergeTopicProducts/staleTopicIDs and ClearDataset (the claim fence under withWriteLock) add no sticky path. Two qualifiers: the missing-row path in finding 5, and the legacy path (finding 7, wording only).

C. D1 is sound. The status-0 completion now retracts nav and structure too, which is right for a disabled document; S7 must change (finding 3). Dropping a completion winner whose row is gone matches the status-winner rule and stops a late completion from resurrecting a deleted document. One query per batch is acceptable. replaced and navRetracted are unchanged for completion winners that classify as completed.

D. The analysis is incomplete (finding 6).

E. Q3: keep rule 3 status-free; adding a status read reopens the shared-slug cell. Record a register or contract note that the enterprise restore must pass only the documents that are enabled at the restored point, and pin it in the enterprise repository. Q4: the consumer at consumer.go:1030 is the only production reader. The graph keeps its own filter.

F. See findings 1, 2, 9 and 10. Codex also noted that the event-rule harness models "pre-U5 classification + production page filter", not a fully database-free deployment. The diagnosis text states this, so it is not a defect.

## Impact checked (Codex, CodeGraph CLI, main checkout; the diag worktree has no index)
- processBatch: production caller is processClaim; tests in the nav, fence, retraction, RC-653, RC-672 and contribution suites.
- LoadDocumentWikiPagesBySlugs: one production caller, consumer.go:1030. Implementers: engineReader, plus test fakes fenceReader, rc672WikiPageReader, rc672Reader and rc710Reader (diag).
- enabledDocumentIDs: LoadDocumentWikiPagesBySlugs and loadActiveDocumentWikiPages (via ProjectWikiGraph).
- documentStatuses: processBatch only.
- commitWikiContributions: consumer.go:979 and :1388.
- wikiContributionStore implementers that GetMany must cover: engineWikiContributionStore, memoryWikiContributionStore, unconfiguredWikiContributionStore, and the test recordingStore (rc649_fence_test.go:180). The design omits recordingStore.
- Other contribution writers: ClearDataset (rebuild), RebuildWikiContributionBaselines (restore_state.go:111).

## Verdict
APPROVE WITH FIXES. Fix before code: findings 1, 2, 3 and 4 (pins/harness, S7 churn, GetMany limit). Decide finding 5 (narrow the invariant or add the replaced-keys closure) and finding 6 (drop the convergence claim or project on both exits) explicitly.

Why not REJECT: the core mechanism (D1+D2) closes all cells in the diag matrix. Codex's REJECT rests on the invariant and convergence claims. Those are pre-existing residuals that the design under-states; D1+D2 does not regress them.
