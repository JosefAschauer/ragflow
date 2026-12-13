## Impact checked

CodeGraph was initialized. I used its callers and impact queries first, then checked the relevant source and test references directly. The diagnostic worktree has no CodeGraph index.

| Symbol | Callers, writers, readers, or implementers found |
|---|---|
| `processBatch` classification | Called in production by `processClaim`; direct test callers include the navigation, fencing, retraction, RC-653, RC-672 and contribution tests. Classification feeds retraction, navigation, structure, Wiki merge, graph projection and contribution commit. See [consumer.go:707](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:707). |
| `LoadDocumentWikiPagesBySlugs` | The consumer is its only production caller. Implementations are `engineReader` and test readers `fenceReader`, `rc672WikiPageReader`, `rc672Reader`, plus `rc710Reader` in the diagnostic worktree. See [consumer.go:1030](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:1030) and [reader.go:447](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/reader.go:447). |
| `enabledDocumentIDs` | Called by the slug reader and `loadActiveDocumentWikiPages`, which supplies graph projection. Changing the helper itself would therefore affect both paths. See [reader.go:88](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/reader.go:88) and [writer.go:1881](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/writer.go:1881). |
| `documentStatuses` | Called by `processBatch`; D1 broadens its inputs, while D2 proposes another call for fallback documents. See [consumer.go:688](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:688). |
| `commitWikiContributions` | Called at both the retraction-only exit and the end of `processBatch`; it puts nonempty completed contributions and deletes empty or retracted ones. See [wiki_contribution.go:442](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_contribution.go:442). |
| `wikiContributionStore` | Implementers: `engineWikiContributionStore`, `memoryWikiContributionStore`, `unconfiguredWikiContributionStore`, and the test `recordingStore`. All four need the proposed interface method. Other writers are rebuild’s `ClearDataset` and restore baseline writes. See [wiki_contribution.go:48](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_contribution.go:48), [rc649_fence_test.go:180](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/rc649_fence_test.go:180), and [restore_state.go:111](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/restore_state.go:111). |

## A. Diagnostic cells and pins

**UNIT: D1/D2 and pins. VERDICT: gap. VERIFIED.**

**REASON:** The proposed decisions address the illustrated status-rule races, conditional on the corresponding document-level rows still being available. They do not prove the stated invariant in general; section B gives a concrete counterexample. Nor can the existing diagnostic cells simply be reused unchanged: their fake reader retains the status filter that D2 removes.

The requested batch walks are:

- **S-1, status rule:** batch 1 classifies `d` completed at status 1; D2 keeps its row despite the subsequent flip to 0 and commits its contribution. Batch 2’s `[D,E,D]` reads status 1 and classifies completed; unchanged contribution leaves the page intact. Batch 3 is likewise unchanged. Agreement and final presence follow, provided the row is still available at the slug load.
- **S-1, event rule:** batch 1 keeps and commits `d`. Batch 2 ends in `D`, so D2 excludes `d`, retraction strips it, and its contribution is deleted. Batch 3 re-adds it. Agreement follows after each batch, assuming the fake now implements the proposed unfiltered slug load.
- **Completion at 0:** with the database, D1 retracts in batch 1; batch 2’s enable at 1 merges and commits. Without the consumer database, completion remains event-classified and D2’s no-database rule merges it in batch 1; the later enable is unchanged.
- **Shared slug:** with the database, batch 1 merges `x`; disabled `d`, with no stored contribution, is excluded by fallback. In batch 2, `d` is completed and `x` is retained from its stored contribution despite its temporary status 0. Batch 3 leaves both present. With *no consumer database*, however, D2’s fallback keeps the untracked `d` in batch 1 too. That is allowed by D2, but means the original event-rule setup no longer models “x merged alone” and needs a two-document rewrite stub.

**EVIDENCE:** [design:122](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:122), [diagnostic test:87](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc710_diag_test.go:87), [diagnostic test:223](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc710_diag_test.go:223), [consumer.go:1510](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:1510).

**SCOPE:** Adapt the diagnostic fake and shared-slug setup to the new reader contract; retain explicit assertions for both database and no-database behavior.

**UNIT: pins P8 and P12. VERDICT: defect. VERIFIED.**

**REASON:** P8 says the retracted document’s rows are “not loaded,” but D2 explicitly makes the reader load all document rows and has the consumer discard retracted rows. The assertion must observe **not merged**, not absence from the load.

P12 requires one search for up to 200 IDs but does not require the result limit to cover all 200. Qdrant defaults an unset search limit to 30. A one-call implementation and call-count test could silently treat the remaining stored contributions as absent and apply the fallback.

**EVIDENCE:** [design:117](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:117), [design:192](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:192), [design:196](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:196), [chunkstore_search.go:44](/home/jo/rf/ragflow_go/internal/engine/qdrant/chunkstore_search.go:44).

**SCOPE:** Correct P8’s observable; specify a sufficient search limit and assert all returned contributions, including a full 200-ID chunk and absent IDs.

## B. Remaining sticky direction

**UNIT: D2/D3. VERDICT: defect. VERIFIED.**

**REASON:** D2 reads contributions only for documents represented in the loaded rows. Suppose non-batch document `x` has a stored contribution for `k`, but its document-level row for `k` has been removed. Another document changes `k`, so the batch rewrites that key. The load cannot return `x`; the merge therefore omits it, while D3 leaves `x`’s stored contribution untouched. A later unchanged enable of `x` can still have no affected key. This is precisely “stored contribution holds `k`, merged page lacks `x`.” The design itself identifies a stale-contribution/no-row case as RC-709, so excluding it from this unit is a possible scope choice, but the invariant and claim that D2 does not widen it cannot be stated unconditionally.

The same availability assumption applies to a batch document: `currentByDoc` is built from an earlier product read, then the slug load reads again. A document-level row removed between those reads cannot be kept by D2, yet D3 can commit the earlier contribution. Document cleanup is explicitly independent of the consumer’s dataset-level retraction.

**EVIDENCE:** [design:86](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:86), [design:142](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:142), [design:203](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:203), [wiki_contribution.go:365](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_contribution.go:365), [consumer.go:908](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:908), [consumer.go:1030](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:1030).

**SCOPE:** Either narrow the invariant and acceptance claim to rows present and stable across the reads, with the remaining race and RC-709 explicitly tracked, or design reconciliation for missing rows and add pins for both non-batch and batch-document cases.

**UNIT: D2 legacy fallback. VERDICT: defect. VERIFIED.**

**REASON:** The claim that a later event necessarily heals fallback ownership because “previous contribution lacks the key” overlooks the legacy upgrade path. For a document without stored state, it reconstructs `previous` from merged pages’ `source_doc_ids`; that reconstructed previous can already contain the key. If its signature matches the current document page, the diff has no affected key. A Wiki-only completion can then exit before storing a baseline. Thus the claimed healing is not guaranteed.

**EVIDENCE:** [design:93](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:93), [wiki_contribution.go:401](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_contribution.go:401), [wiki_contribution.go:287](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/wiki_contribution.go:287), [consumer.go:897](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:897).

**SCOPE:** Qualify the healing claim or change and test legacy baseline handling.

**UNIT: D2/D3, topic merge, stripping and rebuild. VERDICT: ok within the checked paths. VERIFIED.**

**REASON:** `StripMergedSources` removes the named retracted IDs, while topic folding operates on the supplied candidates and unions their evidence; neither establishes a separate loss of an otherwise loaded, retained non-batch source. Rebuild invalidates the claim before clearing merged state and contributions under the dataset lock; subsequent batch writes and commits check the token under that lock. I found no additional sticky path from those operations themselves. This does not resolve the missing-row path above.

**EVIDENCE:** [writer.go:1337](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/writer.go:1337), [topic_merge.go:90](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/topic_merge.go:90), [consumer.go:443](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:443), [consumer.go:491](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:491).

**SCOPE:** Preserve those fences and source-union behavior; include missing-row cases in the design’s acceptance boundary.

## C. D1 classification change

**UNIT: D1. VERDICT: ok, with required test changes. VERIFIED.**

**REASON:** D1 intentionally changes a completion at status 0 from merging navigation and structure to retracting them. It directly contradicts the current `TestRC653S7_CompletionAndDeletionKeepTheirEventClass` expectation for that case; that test must be changed deliberately. A missing-row completion becomes dropped unless the same batch contains a deletion; this follows the existing status-winner convention and prevents a late completion from reintroducing a deleted document. For a completion still classified completed, preserving its variants and the `replaced`/`navRetracted` bookkeeping is necessary. I found no demonstrated defect in these choices.

**EVIDENCE:** [design:99](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:99), [rc653_u5_test.go:244](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/rc653_u5_test.go:244), [consumer.go:725](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:725), [consumer.go:834](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:834).

**SCOPE:** Classification and its tests, including status-read errors, missing rows, variants, navigation and structure effects.

## D. Graph convergence and Q2

**UNIT: D4. VERDICT: defect. VERIFIED.**

**REASON:** The early-exit enumeration is incomplete. At `:897`, a status event can be **in the batch without being the winner**. For example, an enabled document with an unchanged stored contribution was omitted from a previous graph projection while temporarily disabled. Its enable commits and publishes `E`; a Wiki completion follows, producing `[E,C(wiki)]`. D1 sees status 1, but the winner is a Wiki-only completion with unchanged contribution, so `:897` exits without projection. No further event is required by that sequence, and the graph can remain stale. Therefore “status changes publish events” does not establish convergence.

The `:977` residual described in the design is also real. A dropped-only `:875` batch likewise does not project; its safety depends on a separate deletion having already produced the necessary graph state, not merely on the row being gone.

**EVIDENCE:** [consumer.go:768](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:768), [consumer.go:886](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:886), [consumer.go:897](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:897), [consumer.go:977](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:977), [design:157](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:157).

**SCOPE:** For Q2, I recommend fixing and pinning the graph convergence paths in this unit if D4 continues to claim convergence. Projecting only at `:977` is insufficient; account for coalesced status events at `:897` and establish the deletion assumption for `:875`. Alternatively, register the broader residual explicitly and remove the convergence claim; the next merging batch is a correction opportunity, not a guaranteed future event.

## E. Restore baselines and other slug-load consumers

**UNIT: D2, Q3. VERDICT: gap. VERIFIED.**

**REASON:** The restore helper builds contributions from the supplied document IDs without reading status, including intentionally stored empty baselines. This tree does not establish which IDs the enterprise caller supplies. Requiring live status in rule 3 would reopen the shared-slug race, as the design says; simply recording “caller must pass enabled documents” is not verified to preserve restore semantics or empty baselines. The restore contract needs an agreed, tested ownership/status rule before claiming the invariant across restore.

**EVIDENCE:** [restore_state.go:92](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/restore_state.go:92), [restore_state.go:111](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/restore_state.go:111), [design:210](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:210).

**SCOPE:** Enterprise restore caller and baseline contract, with a restore-to-next-merge test; do not silently add the live-status condition to D2 rule 3.

**UNIT: D2, Q4. VERDICT: ok. VERIFIED.**

**REASON:** The consumer is the only production caller of the slug-load result found. Its loaded rows enter `incoming`, then participate in Wiki candidate filtering and merge; the design’s consumer-side filter therefore covers that production result. The separate graph reader still relies on `enabledDocumentIDs`.

**EVIDENCE:** [reader.go:447](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/reader.go:447), [consumer.go:1030](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:1030), [consumer.go:1069](/home/jo/rf/ragflow_go/internal/ingestion/knowledge_compile/consumer.go:1069).

**SCOPE:** Reader tests and fake implementations; retain the graph filter.

## F. Diagnosis and diagnostic test

**UNIT: diagnosis/test. VERDICT: defect. VERIFIED.**

**REASON:** The saved run does **not** show all ten cells failing: both controls pass, and eight cells fail. The diagnosis table and latest migration checkpoint correctly say the controls pass; the design’s “all fail” statement and the supplied hard fact conflict with the actual run.

**EVIDENCE:** [diag_run2.txt:50](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/res/rc710/diag_run2.txt:50), [diag_run2.txt:59](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/res/rc710/diag_run2.txt:59), [design:64](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_fix_design.md:64).

**SCOPE:** Correct the design’s count and describe the controls separately.

**UNIT: diagnosis/test. VERDICT: gap. VERIFIED.**

**REASON:** The event-rule harness deliberately gives the consumer no database while the fake reader still uses the SQLite database. It models the old **classification rule with the production page filter**, but does not model a fully database-free production reader. Also, the single-document writer sets `pagesWithD` when it writes a page containing `d`, but does not clear it when a later rewrite omits `d`; it is not a general model of merged-page state. The shared writer does update both presence and absence, but asserts only final `x` presence, not the intermediate state or complete per-batch invariant.

The diagnosis’s “every later enable is a no-op” also needs the stated unchanged-contribution and unaffected-by-other-documents conditions. Its graph statement “on every batch” overlooks the early exits.

**EVIDENCE:** [diagnostic test:62](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc710_diag_test.go:62), [diagnostic test:87](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc710_diag_test.go:87), [diagnostic test:186](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc710_diag_test.go:186), [diagnostic test:249](/home/jo/rf/ragflow_go-rc710/internal/ingestion/knowledge_compile/rc710_diag_test.go:249), [diagnosis:24](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_diagnosis.md:24), [diagnosis:35](/home/jo/rf/ragflow_go/docs/develop/audits/rc649_acceptance_20261212/rc710_diagnosis.md:35).

**SCOPE:** Tighten the record’s claims and make fix pins track page state per key after every batch, including removal and shared-slug intermediate states.

**Overall verdict: REJECT.** D1/D2 are a useful direction for the demonstrated status races, but the stated invariant and graph convergence argument are false as written, and the pin plan can miss a truncated batched contribution read. No files were edited and no tests were run. TokenSave reported approximately 13,559 tokens saved, but its index pointed to a different worktree and was not used as evidence.