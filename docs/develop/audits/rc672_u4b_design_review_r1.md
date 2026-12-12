# RC-672 U4b design review, round 1

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.177.3, read-only sandbox; findings re-verified by the
codex-code-reviewer agent against source at `6fb49a5e44`. Scope: `docs/develop/audits/rc672_u4b_design_20261212.md`.
TIER regular, round 1 of 2. Codex's raw verdict was REJECT; after verification the agent's verdict is
APPROVE-WITH-FIXES (R1 is a mandatory design change, not a reason to discard the design).

## Impact checked

| Symbol | Tool | Found |
|---|---|---|
| `processBatch` | codegraph explore/callers/callees, Serena refs | production caller `processClaim` (goroutine); 14 test/harness callers |
| `StripMergedSources` | codegraph callers, Serena; grep for `func (.*) StripMergedSources(` | called only by `processBatch` (write lock); implementers `engineWriter`, `fakeWriter`, `exitWriter`; `fenceWriter` inherits through embedded `*fakeWriter` |
| `DeleteStructureForDocs` | same | same implementer set; writer, history and Qdrant tests call the concrete method |
| `WriteMergedStructure` | codegraph callers, Serena | `mergeStructureDataset`; `WriteMergedStructureForIntegration`, rc644 harness, writer tests |
| `mergeExistingStructureBuckets` | codegraph callers | sole caller `engineWriter.WriteMergedStructure` |
| `Writer` | codegraph implementations, `callers WithWriter`, Serena | four implementations: `engineWriter`, `fakeWriter`, `exitWriter`, `fenceWriter` (embeds `*fakeWriter`). §1.4 omits `fenceWriter`; it needs no code since it inherits |
| publishers | codegraph callers `PublishDeleted`, `publishDocumentCleanup`, `publishPendingCompileEvent` | D: `clearParseResults` (document_parse.go:527), `deleteDocEngineData` (document_crud.go:656), `CleanupUserExternal` (user_delete.go:301). C: `runTask` → `publishPendingCompileEvent`; wiki dirty `PublishCompleted(..., ["wiki"])` (knowledge_compiler_wiring.go:456) |

## Findings

### R1. §1.1/§2.1 (Q1): a wiki-only completion winner makes the new strip remove a valid structure contribution
- UNIT: §1.1 classification + §2.1 step 1/4 (completion dispatch)
- VERDICT: FIX (High, VERIFIED code path; exact interleave reachability not demonstrated live)
- REASON: coalescing keeps only the winner's `Variants` (consumer.go:731-734); `productsForVariants` (consumer.go:918, :1659) then routes only those. For `D(d), C(d,[structure,tree,wiki]), C(d,[wiki])` the winner is the wiki dirty replace (knowledge_compiler_wiring.go:456 publishes `["wiki"]`). The design puts d in `replaced`, strips d from every structure row, bypasses the `:809` early return, and merges no structure for d; `completedDocsWithoutNavInput` (consumer.go:1320) also removes d's nav. Two-batch reference `[D,C(full)]`, `[C(wiki)]`: first batch strips and re-merges the new structure and nav; second takes the early return. End states differ: the design loses d's current structure contribution and nav.
- EVIDENCE: consumer.go:731-734, :918-925, :803-809, :951-955; knowledge_compiler_wiring.go:456.
- SCOPE: classification/dispatch in `processBatch`: for a `replaced` doc, dispatch on the union of the `Variants` of every completion/enable entry after its last `doc_deleted` (not entries before it: those carry the old template's variants), and say so in §1.1 ("Variants cannot gate it" stays true for gating; dispatch is the separate point). Add a pin (U1 cell + integration cell) with distinct variant sets on successive completions. Note: `[C(full), C(wiki)]` without D already loses new structure additions and (when wiki keys are affected) nav today: pre-existing, register it.

### R2. §1.2 (Q2): "no stale doc can survive in a page's source_doc_ids" does not hold after a failed batch
- UNIT: §1.2 claim; §2.3
- VERDICT: FIX (Medium, VERIFIED code path; pre-existing, not a U4b regression)
- REASON: the diff marks only keys in the stored snapshot or the current contribution (wiki_contribution.go:385-418, :421-434); the merged-page fallback runs only when no snapshot exists. If a batch writes a new merged page Q{d} (consumer.go:1253) and fails before `commitWikiContributions` (:1294), the snapshot still lacks Q. A folded retry whose winner has a different contribution (stale completion with no products, or a changed one) never marks Q, so Q keeps d. Same on base and with or without a D in the batch.
- EVIDENCE: wiki_contribution.go:387-418; consumer.go:1253-1301.
- SCOPE: correct the §1.2 sentence (rebuilt for affected keys; a page written by a failed batch outside the snapshot is not affected); register as a pre-existing defect. Not U4b's fix.

### R3. §1.1/§1.2 (Q1): equivalence holds for structure rows and markers only; wiki links, wiki graph and nav differ by batch boundary
- UNIT: §1.1 table scope, Oracle E
- VERDICT: FIX (Low; (a) leaf update VERIFIED, cluster kind SUSPECTED; (b) and (c) per Codex, not re-opened by the agent: SUSPECTED; pre-existing)
- REASON: (a) nav: `UpsertDoc` updates `compile_kwd` in place when the summary is unchanged (datasetnav.go:969-1007), while split processing removes and re-places the leaf; cluster kind may then differ (cluster-kind part SUSPECTED). (b) wiki backlink cleanup on delete (consumer.go:1529, writer.go:245) runs in a split `[D]` but not in a same-batch unchanged contribution. (c) wiki graph (Codex): the projector reads enabled documents' staging pages (writer.go:1833); a split `[D(d)]` strips d from an edge and exits before reprojection (delete-only exit consumer.go:873), while the combined batch bypasses the early return and reprojects, which drops the edge. The two outcomes differ; which one is correct was not settled here. None is introduced by the strip itself, but the early-return change makes (c) a U4b-visible difference.
- EVIDENCE: datasetnav.go:969-1007; consumer.go:1505-1540, :873.
- SCOPE: state in §1.1 that the two-batch equality is claimed and pinned for structure rows and markers only; list (a)/(b) as known boundary differences outside RC-672.

### R4. §2.2 (Q3): client predicate needs `knowledge_graph_kwd` selected
- UNIT: §2.2 `StripStructureSources` predicate
- VERDICT: FIX (Low, VERIFIED)
- REASON: Qdrant projects the payload to the requested fields (qdrant/chunkstore_search.go:285-294 `payloadSelector`). `structureRowType` falls back to `knowledge_graph_kwd` (writer.go:983-988), and Qdrant's role filter matches `type_kwd` OR `knowledge_graph_kwd` (qdrant/chunkstore_filter.go:103-105), but the inherited select list is `id, source_doc_ids, type_kwd, compile_kwd` (writer.go:1369). A row carrying only `knowledge_graph_kwd=relation` passes the server filter and fails the client predicate, so d is not stripped while the split reference strips it.
- EVIDENCE: writer.go:983-988, :1369; qdrant/chunkstore_filter.go:103-105.
- SCOPE: add `knowledge_graph_kwd` (not only `type_kwd`) to the strip's select list; one B6/U2 row with only `knowledge_graph_kwd`.

### R5. §2.1/§3 (Q3, Q5): stale `source_chunk_ids` stay on shared rows; Oracle E cannot see it
- UNIT: §2.2 scope, Oracle E
- VERDICT: FIX (Low, VERIFIED; pre-existing, same in the reference)
- REASON: the strip rewrites only `source_doc_ids` (writer.go:1409); the merge unions stored `source_chunk_ids` back (writer.go:897-902). A shared row B{d,e} keeps d's old chunk ids after a re-parse.
- SCOPE: state the limitation in §2.2/§5; register as pre-existing. Not U4b's fix unless U4b promises full contribution removal.

### R6. §2.3 (Q4): failure table misses a partial strip and the cancellation window
- UNIT: §2.3
- VERDICT: FIX (Medium; (a) VERIFIED, (b) lock release VERIFIED, consequence SUSPECTED; the race is pre-existing in `StripMergedSources` and inherited by the shared helper)
- REASON: (a) the update jobs run before the delete pass (writer.go:1409-1440); a failed update returns before the delete, leaving rows whose only source is d (ghosts until the retry). The table's "never a ghost" is for STRIPPED-NOT-MERGED only; add a STRUCTURE-STRIP-PARTIAL row (converges on retry, idempotent). (b) `runCompilerJobs` returns on `ctx.Done()` while a job may still be inside `UpdateChunks` (pool.go:112-121, workerpool.go:35-43); `fn` then returns and `withWriteLock` (consumer.go:444-451) releases the dataset lock with a write in flight (VERIFIED). That a late update can overwrite `source_doc_ids` after the next claim's merge re-added d and leave a lasting under-inclusion is an inference (SUSPECTED; what cancels `ctx` was not traced).
- EVIDENCE: writer.go:1409-1440; pool.go:112-121; utility/workerpool.go:35-43.
- SCOPE: §2.3 rows for (a) and (b); (b) to the bug register as pre-existing (affects `StripMergedSources` today). Not a U4b blocker.

### R7. §3 (Q5): pin gaps
- UNIT: §3.1, §3.2
- VERDICT: FIX (Medium, VERIFIED)
- REASON / SCOPE:
  - Oracle E compares "the same ids" across a second collection, but structure row ids and marker ids hash tenant and kb (writer.go:717 `datasetLevelStructureID(tenant, kb, ...)`, :803 `hashStr(tenant+kb+ckwd)`), and the rc644 harness keys a store by its kb (`rc644Setup(t, kb)`, rc644_qdrant_integration_test.go:50-96), so a second store has a different kb. Compare logical identities (name/type/kind/relation, sorted sources) or derive expected ids per collection.
  - B7's first-run assertion "A and B lack d" passes if B is wrongly deleted; assert B{e} survives both runs. B7 is RED on base (no strip), not NEW.
  - B6: the combined mutant does not isolate dropping the `scope_kwd` filter; add a `scope_kwd=doc` entity row listing d. fakeEngine does not apply the `scope_kwd`, role or `source_doc_ids` clauses (it applies only `doc_id` and exists; fake_engine_test.go:93-110), so U2 proves only the client predicate.
  - U1: `fakeWriter.StripMergedSources` and `DeleteStructureForDocs` record nothing (structure_merge_test.go:30-36); the "StripMergedSources args unchanged" assertion and the `retracted ∪ replaced` argument need recording added there, not only for the new method.
  - Missing cells: R1 (distinct variants on successive completions); one batch with a replaced and a retracted doc sharing a row {d,e}; a strip past the first page (2000 rows) or an injected page size; S12 is U5's pin and is not executable in U4b (keep it as the binding note only). §1.1 row 5 cites "§3.3", which does not exist in the document; point it at §2.5.
- EVIDENCE: writer.go:717, :803; fake_engine_test.go:93-110; structure_merge_test.go:30-36.

## Verified clean

- Q1 core: recording "any D in the batch" independently of the winner's variants correctly classifies D,C / C,D,C / D,E / D,X,C; final D or X already retracts (consumer.go:720-760).
- Q2: `candidates = nil` (consumer.go:1030) leaves the topic/KNN grouping empty; both entity and topic candidates go through `mergeWikiProductsBySlug` (consumer.go:994-1002, :1366-1419), built from document rows loaded by slug (:931-945). For affected keys the stored merged row is not unioned. Holds except R2.
- Q3: strip, then `DeleteStructureForDocs(retracted ∪ replaced)` for the marker pass (markers are read from the store, writer.go:1103-1150, so a kind emptied by the strip loses its marker), then merge re-adds. Server filter matches `DeleteStructureForDocs`/`mergeExistingStructureBuckets` (writer.go:881-883, :1058-1059); wiki graph rows have `type_kwd=wiki_entity/wiki_relation` (writer.go:2212, :2266) and are excluded by both filter and predicate.
- Q4: an errored claim stays unacked and folds ahead of the backlog (per Codex: consumer.go:387, scheduler.go:253; not re-opened by the agent); the U5 S12 binding (status winner + D in batch + missing row → deleted) is correct.
- Q5: B1-B3, B5 bite as stated once Oracle E compares logical identities; B4 (mutant strips wiki page P) and B8 (wrapper-recorded call) guard distinct regressions; U1 mutants are distinguishable; U3 checks the unsupported-engine guard.
- §2.4 / Q1 (open): removing `deletedSet` and `c.tombs` is in scope: `deletedSet` is unreachable after coalescing and `c.tombs` is never read for a decision (consumer.go:700-760, :787-790, :913-915); a literal grep for `tombs` in the package (tests included) finds no use outside consumer.go.
- R5 premise: `mergeExistingStructureBuckets` unions stored `source_doc_ids` and `source_chunk_ids` (writer.go:901-902), read at 6fb49a5e44.

## Tests touched

None. Design-only review; no pin or mutant was run.

## Verdict

APPROVE-WITH-FIXES. Mandatory before code: R1 (dispatch variants for `replaced`), R4 (select field), R7 (oracle identities, B7 assertion, fakeWriter recording, missing cells). Document-only: R2, R3, R5, R6. Pre-existing, for the bug register: R1's no-D variant overwrite, R2, R5, R6(b).
