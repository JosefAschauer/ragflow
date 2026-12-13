# RC-650 X7 review, astra r1

Reviewer: codex gpt-6-astra (profile: default), Codex 0.177.4, `-s read-only`; findings verified by the Claude reviewer agent.
Scope: worktree /home/jo/rf/ragflow_go-rc650x7, `git diff 6a90023bfe..d811ebed58` (10 files). Narrow questions only: Q1 K11/L1 wrapper parity, Q2 L8 Reset order, Q3 sameEngine.
Tree after the run: unchanged (`git status --short`: only untracked .codegraph/ .serena/). No tests or builds run.

## Impact checked

CodeGraph CLI in the worktree (index present), by both reviewers:

- `sameEngine` <- `documentRowStores` (+ P714c).
- `documentRowStores` <- `clearParseResults` (document_parse.go:490), `updateDocumentChunkAvailability` (wiki_refresh.go:47), `deleteDocEngineData` (document_crud.go:637) (+ P714c).
- `compileStore` <- `Reset`, `clearParseResults`, `documentRowStores`, `deleteDocumentCompiledChunks`, `deleteDocumentGeneratedChunks`, `documentKnowledgeCompileTypes`.
- `sweepDocumentStores` <- `deleteDocEngineData` (first sweep :644, final sweep :651).
- `deleteCompiledProducts` / `deleteFinalCompiledProducts` <- `Reset`, `clearParseResults`.
- `updateDocumentChunkAvailability` <- `BatchUpdateDocumentStatus`, `updateDocumentStatusOnly`, `revertStatusToggle`.
- `forkPatchEffects.Reset` <- `DocumentPlan.Execute` via `DocumentEffects`.
- callees of `deleteDocumentFull`: GuardForkDocuments, Purge, documentKnowledgeCompileTypes, deleteDocEngineData, ...; of `resetForkDocument`: resetDocumentTasks, releaseDocumentCounters.
- `recRouter` <- `newRecRouter`; `recView` <- `x7IT.record`, P715k.
- Serena: the Codex prompt did not pass on "do not activate Serena", and Codex reports that it used Serena references. `.serena/project.yml` mtimes: worktree 2026-12-13 21:11:07Z, main checkout 2026-10-29. Both predate the Codex run (output file created 22:58:30Z), so no rewrite happened during the run. `.serena/` is untracked, so `git status` cannot show a change; run the md5 check before staging anyway.
- Type assertions on engines (grep, literal sweep of service/document, ingestion/forkrun, engine): document_dataset_update.go:1036 `indexedChunkProbe`; forkrun/purge.go:75 `engineVision`, :200 `ownerDetacher`; forkrun/visualgraph.go:171 `visualGraphWiper`; engine/fork_qdrant_router.go:470 `datasetFeatureGate`; engine/group.go:33 `ChunkGrouper`; engine/walk.go:58 `types.RowWalker`; engine/compile_store.go:20 type switch. No `== s.docEngine` identity comparison and no direct `engine.CompileStore(s.docEngine)` in service/document outside `compileStoreOf`.

## Findings

### F1
- UNIT: forkPatchEffects.Reset, bump 1 before a refused Purge
- VERDICT: MINOR here; Codex rated it MAJOR (see REASON). VERIFIED (source read; no runtime reproduction).
- REASON: a Reset whose Purge is refused by the held visual-graph fence (ErrLeaseUnavailable, the 102 path) has already committed bump 1 (`revision = revision + 1` on an existing `wiki_document_dirty` row). So the refusal is not strictly write-free. Effect only: a dirty Wiki compile that claimed before has its product write refused and the row is re-claimed at the new revision (a wasted compile, possibly an LLM call; a 102 invites retries, and each refused retry bumps again, so it can be more than one); no product, config or document state changes. The order is what L8 prescribes and is the same as clearParseResults (document_parse.go:499 bump, :502 Purge), which has had it since RC-649. P76r cannot see it, because its bump is the recorder swap (wrapX7 installs `rc649Bump`, rc650_x7_test.go:264-268; the swap at rc649_cleanup_test.go:218-237 replaces `bumpWikiDirtyRevision` and writes no SQL). The brief's "a 102 that promises nothing was written" (L8) is contradicted either way, so the lead has to decide.
- EVIDENCE: fork_document_update.go:415-420; knowledge_compile/wiki_dirty.go:168-178 (counter only, "changes nothing else"); forkrun/purge.go:257 (refusal after the bump).
- SCOPE: optional. Either accept it and record it in L8 ("102 writes nothing but the dirty revision counter"), or reorder. NOT ANALYSED: moving bump 1 after Purge and before the gate. Whether bump 1 only has to come before helper A's compiled deletes is an inference, not checked against the RC-649 U1 fence design. That move would also make Reset differ from clearParseResults. The clearParseResults twin is pre-existing, so it goes to the register, not into this fix.

No other findings.

## Verified clean

- Q1 (K11/L1): `recRouter` forwards exactly the router's six optional methods and `recView` forwards only `RefuseDatasetFeature`. `x7Wrap` embeds the `DocEngine` interface, so it promotes nothing else. Neither wrapper exposes `ChunkGrouper` or `RowWalker`, and neither does the router or the view, so `VisitChunkGroups` takes the Search fallback on both. P715k (integration_test.go:771-831) pins this parity. Assertions along the four entries:
  - `CompileStore`'s type switch: the `record()` swap (integration_test.go:422-431) unwraps the recRouter before it derives the real view and wraps it.
  - `engineVision` / `ownerDetacher` in the purge run on `p.Engine`. In the test that is the bare router (`Purgers`, :309-311). In production it is `engine.Get()`, the same object as `s.docEngine`.
  - `SetVisionDocAvailability(s.docEngine)` reaches `recRouter.VisionStore`, which is forwarded.
  - `indexedChunkProbe` runs only on the rename precheck; it is forwarded.
  No assertion is hidden or wrongly exposed.
- Q2 (L8): the order is exactly recheckWritten -> bump 1 -> Purge -> gate (`compileStore().ChunkStoreExists`) -> deleteCompiledProducts -> bump 2 -> deleteFinalCompiledProducts -> resetForkDocument (fork_document_update.go:411-442). Every error returns before resetForkDocument and before the PATCH's config/name/meta writes:
  - Purge already wraps its error with %w (purge.go:613).
  - The gate and both bumps wrap with %w.
  - The helpers wrap internally (document_parse.go:571-597).
  After a refused or failed Purge there is no compile-store call and no doc_deleted. Of the writes X7 adds to Reset, only bump 1 precedes Purge (F1). Not checked: what `recheckWritten`'s admission (`admitForkReparseAs`, fork_document_update.go:374) and `PurgeDocument` (beyond purge.go:250-262) write before a refusal; both are pre-existing. After a failed compiled delete, Purge and the earlier passes stand, as RESET-COMPILED-PASS-FAILED allows. Lost lease: everything after Purge runs on leaseCtx, so the first step that sees the cancellation stops the reset before resetForkDocument. The bump errors keep `context.Canceled` reachable through %w. TestForkResetStopsWithALostLease (fork_reset_test.go:456-478) loses the lease in `onPurge` and asserts `errors.Is(err, context.Canceled)` plus untouched task, document and kb counters. It does not assert anything about bump 1.
- Q3 (sameEngine): the only production handle is `engine.Get()` (document.go:69). Every backend constructor returns a pointer: *forkQdrantRouter, *elasticsearch/opensearch/infinity/oceanbase/vastbase/opengauss.Engine, *serenedbEngine. `CompileStore` makes a new handle (a `*compileStoreView` pointer) only for the router. An uncomparable handle is therefore always one that `CompileStore` returned unchanged, so "same" is correct and no two stores collapse in production. go 1.27: `reflect.Value.Comparable` checks dynamic types recursively.

## Tests touched

rc650_x7_test.go and rc650_x7_qdrant_integration_test.go: read only. The gate was not re-run, per the brief.

## Verdict

Codex verdict: SHIP-WITH-FIXES (F1 as MAJOR).
Adjusted: SHIP-WITH-FIXES, with F1 as MINOR. F1 follows the order the contract prescribes and has a clearParseResults twin, but it contradicts L8's "102 writes nothing". The fix is the lead's choice: amend L8's wording to name the dirty-revision bump, or reorder Reset (not analysed). Q1 and Q3 are clean.
