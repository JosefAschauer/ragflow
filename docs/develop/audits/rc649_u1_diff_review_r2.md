# RC-649 U1 diff review r2 (c2a8051ebd..2efe4b781e, branch rc649/build), last round

Reviewer: codex gpt-6.2-sol (profile: default), binary 0.177.1, read-only, exit 0. The reviewing agent re-checked every finding against the code and made an independent pass of its own. Codex's verdict was BLOCK, on its findings 1 and 2. After those were checked against base, the verdict below is SHIP WITH FIXES: base has both cases too (see R2-1, R2-2), so neither is a regression of this fold.
Tier: regular. `git status --short` after the run: the worktree has only the untracked `.codegraph/` and `.serena/`; the main tree has only the pre-existing `M AGENTS.md`, the untracked `.codegraph/` and `.serena/`, and this file.

## Impact checked
Tool: `codegraph callers` in /home/jo/rf/ragflow_go-rc649. Codex also ran `impact` and `node`.
- `deleteDocEngineData` <- `deleteDocumentFull` (document_crud.go:405) <- `DeleteDocument` (:237) and the batch delete (:332); `RemoveDocumentKeepFile` (:480) <- `file/file_delete.go:181` (`deleteSingleFileRecords`) and `document/file2document.go:242` (`convertFiles`); tests R7 and F1d.
- `sweepDocumentChunks` <- `deleteDocEngineData` only (:636 S, :643 S2).
- `bumpDocumentWikiDirty` <- `clearParseResults` (document_parse.go:488, :546) and `deleteDocEngineData` (document_crud.go:633 B1, :640 B2). `BumpWikiDocumentDirtyRevision` (wiki_dirty.go:169-178) is one autocommit `UPDATE ... SET revision = revision + 1 WHERE document_id = ?` on the PK. `wiki_document_dirty` is migrated in production (dao/database.go:617).
- `publishDocumentCleanup` <- `clearParseResults` (document_parse.go:527) and `deleteDocEngineData` (document_crud.go:655). It detaches internally: `WithTimeout(WithoutCancel(ctx), 15s)` (document_parse.go:572-579).
- Variant source: `documentKnowledgeCompileTypes` (knowledge_compile_status.go:59-) scans the document's rows that carry `compile_kwd` or a compilation kind (nav rows excluded). Both callers run it before `deleteDocEngineData`: `deleteDocumentFull` at :401, right before the call, and `RemoveDocumentKeepFile` at :453, before the fork purge and the task cleanup.
- Consumer: last event per doc wins within a batch (consumer.go:633-672). Retraction keys on the doc id only (StripMergedSources, DeleteStructureForDocs and nav, :743-781). Variants do not scope it.
- L109 number: only `rc649/build` has `## L109` among the local branches (checked with `git show <branch>:docs/develop/go_lab_rebase_prompt.md`). Branches in other clones were not checked.

## Answers

1. **F1 for cells 2 and 3: closed on the paths the addendum pins.** The code order is B1 (:633, request ctx, 15 s) → S (:636) → `fenceCtx = WithoutCancel(ctx)` (:639) → B2 (:640, 15 s) → S2 (:643, `cleanupBatchTimeout` 30 s per attempt) → D (:650-657, detached inside the helper) → return fenceErr (:659) → metadata (:663, request ctx). This matches the addendum.
   - Cell 2: a pre-B1 claim either writes before B1 commits, and S removes the write, or is refused. A claim between the bumps either writes before B2, and S2 removes the write, or is refused. Its C is either ahead of D in the backlog, so D strips it, or consumed after S2, which is an empty load.
   - Cell 3: the B1 revision move refuses the write.
   - Failure table vs code:
     - DELETE-BUMP1-FAILED returns before any engine call (F1b i).
     - Sweep failure returns before D (F1b iv; same as base).
     - DELETE-BUMP2-FAILED skips S2, publishes D and returns the error with the row kept (F1b ii).
     - FINAL-SWEEP-FAILED publishes D after the failed S2 and returns the error with the row kept (F1b iii).
     - A failed D publish is a Warn on the success path (F1b v).
   - **Qualifier.** "D is published on every path where S succeeded" (doc comment document_crud.go:624-627; L109 go_lab_rebase_prompt.md:5514) is false whenever the callers' variant snapshot is empty. See R2-1 and R2-2. Both cases are red on base too.
   - A client cancel after S runs B2, S2 and D, and then fails the metadata delete or the row delete on the cancelled ctx. That leaves D published and the row kept, a state the failure table does not list. The retry handles it: B1, then S on an empty set, no D, then metadata and the row. F1d sets `metadataSvc = nil`, so it does not pin this tail (see R2-6).
2. **Locks: no cycle found.**
   - `lockDocumentParse` is process-local (document_parse.go:62). Its users are all in `service/document`, and `knowledge_compile` cannot import that package.
   - The fork guard is a Kvrocks lease (forkrun/lease.go:27-39), with a TTL of 5 min. That is longer than the detached worst case of 15 s + 2×30 s + 15 s = 90 s, even if renewal stopped on a cancel.
   - `ReserveVersion` is the OSS stub (datasetversion/stub.go:88). It is called with `dao.DB` and holds nothing afterwards. The EE body is not readable here.
   - `cleanupDocumentTask` returns before B1.
   - No caller has an open transaction when it calls `deleteDocEngineData`; the batch delete loops outside any transaction (:318-332).
   - B1 can wait up to 15 s on the dirty worker's row lock while that worker writes its product, then fail as DELETE-BUMP1-FAILED, which can be retried.
   - Extra bumps on a retry are harmless: the revision only grows.
   - Retry after each state is correct, except for the variant-snapshot window in R2-2.
3. **F1c reaches the real consumer and bites.** It uses the real MySQL scheduler (`InitializePublisher`), the real `NewConsumer(DefaultClaimer(), WithStorage(qdrant, mysql))` and the production nav service, with only the deduper as a no-op. The late write lands at B2, and its C is published and drained at the S2 hook (rc649_delete_fence_integration_test.go:185-212).
   - M3 (no S2): the hook never fires, so the late page survives, and the second C re-merges it.
   - M4 (D before B2): C lands after D, so the merge survives.
   - By reading, the spec's other M4 placement (D between B2 and S2) also puts C after D and also goes red. The addendum's shape (C at B2) would leave M4 green, so the deviation is justified.
   - The fixture check (:209-211) proves the merge ran. Codex inspected the saved M3/M4 logs; the reviewing agent did not rerun them.
   - Updated existing tests:
     - R7 is stricter: five calls instead of two, and its double now holds rows.
     - R1 is stricter: no doc-1 row left, where it used to log the nav row.
     - R6 is stricter: it asserts the strip's update `[d2]`.
     - R8d is stricter: a production-shaped hidden nav row that must be gone.
     - The keep-file retry test is stricter: 3 calls instead of 2.
     - `TestRemoveDocumentKeepFileCleansUpEngineData` is slightly weaker (R2-5).
4. **F2, F3, F4, F5, F7: resolved.**
   - F2 (consumer.go:729-731): the stale sentence is gone.
   - F3: wiki_refresh.go:242-247 is reworded, R8d uses `available_int: 0` and asserts the row is gone, and R1 asserts that no doc-1 row is left.
   - F4: R6 checks `source_doc_ids=[d2]`, and M8 kills it.
   - F5: R8b's wording is fixed.
   - F7: L109 is written, with the over-claim from R2-1 and R2-2.

## Deviations (implementer report)
1. F1c publishes C at S2 instead of at B2: **accepted**. It is the shape in which M4 can go red; see answer 3.
2. F1c is in its own commit: **accepted**.
3. The extra pins F1d (M7), F1b iv (M9) and F1b v (M10): **accepted**. They are stronger. F1d's publisher double ignores ctx, so it does not pin that D is detached. The helper detaches by construction (document_parse.go:573).
4. MD14 is still killed by R8d through the recorded compiled-pass delete ids: **accepted**. The pin is stronger than the addendum expected, and the end state is the same.
5. F2 keeps the "disabled docs" sentence: **accepted**. It is still true.
6. F7 is written as L109: **accepted**. No collision among the local branches.
7. D's error is a Warn when B2 or S2 also failed: **accepted**. It matches "Warn as today", and the fence error still returns.

## Findings

### R2-1 MEDIUM, pre-existing (red on base, narrowed by this fold). No D when the caller's variant snapshot is empty.
- UNIT: U1 fold, `deleteDocEngineData` publish gate.
- VERDICT: OPEN RESIDUAL (not a regression).
- REASON: D is gated on `len(variants) > 0` (document_crud.go:650). The callers snapshot variants before B1 (document_crud.go:401, :453). Take a document that has source chunks and a pending Wiki dirty row but no compiled row at snapshot time. A worker can claim after B1, read the sources before S and commit a page between S and B2. That write is accepted, and its C is consumed before S2 and merged into dataset-level products. S2 then removes the document-level page, but no D is ever published. The deleted document stays in the merged products and the Wiki contribution.
- Base: identical gate (`if len(variants) == 0 { metadata; return nil }`, the removed lines of this diff). Base had no bumps, so the base window was wider. The fold narrows it to [S, B2].
- F1c seeds a compiled page, so the cell is not covered.
- EVIDENCE: document_crud.go:650-657; knowledge_compile_status.go:59-90; the removed base lines in `git diff c2a8051ebd..2efe4b781e -- internal/service/document/document_crud.go`.
- SCOPE: either the register (new pre-existing candidate) and a corrected over-claim (R2-4), or a fix inside `deleteDocEngineData`. The fix would resolve variants again after B1 (before S) and after B2 (before S2) and publish D on the union. After B2, every accepted write is committed and visible to the scan. This also closes R2-2. Cost: two `VisitChunkGroups` scans per document delete.

### R2-2 LOW, pre-existing class (cell 3 family; red on base without any failure). A retry after DELETE-BUMP2-FAILED can miss D for a write accepted between its variant scan and B1.
- UNIT: U1 fold, retry after DELETE-BUMP2-FAILED.
- VERDICT: OPEN RESIDUAL.
- REASON: After B2 fails, a worker that claimed after B1 and read the sources before S still holds the current revision. If it commits after the retry's variant scan but before the retry's B1, and its C is consumed before the retry's S, the retry sweeps the page but has no variants, so it publishes no D. Every other placement of that write is covered:
  - before the retry's scan: the scan finds the rows, so D;
  - after the retry's B1: refused.
- The window is narrow, a few milliseconds in `deleteDocumentFull` (:401 → :405). In `RemoveDocumentKeepFile` it is wider (:453 → :480: fork purge, task cleanup and the task delete). It also needs a 15 s B2 failure first.
- Base was red for this worker with no failure at all.
- Codex rated this High and a regression. It is downgraded here because base already loses the retraction in every timing of this worker.
- EVIDENCE: document_crud.go:401-405, :453-480, :640-657.
- SCOPE: same as R2-1 (variants resolved after B1). Otherwise the register.

### R2-3 MEDIUM, pre-existing (consumer, not touched by this diff). A C after D in the same batch erases D's retraction.
- UNIT: knowledge_compile consumer.
- VERDICT: OPEN RESIDUAL.
- REASON: The last event per doc wins within a batch (consumer.go:633-643). A C appended right after D, for example a claim after S whose sources are already empty (cell 4, which is current only through a racing mark), turns the doc into "completed" with an empty load. StripMergedSources and DeleteStructureForDocs (:743-766) then never run for it. Merged products of non-Wiki variants that name the deleted doc stay; whether its Wiki contribution survives was not traced.
- F1c drains D before it appends its second C, so only the separate-batch case is pinned.
- Base has the same last-wins rule. The fold does not widen it, and moving D after S2 makes a C ahead of D more likely, not less.
- EVIDENCE: consumer.go:620-672, :743-781; rc649_delete_fence_integration_test.go:223-229.
- SCOPE: the register (consumer: a doc_completed for a document whose row is gone should not override a doc_deleted). Outside U1.

### R2-4 LOW, regression (new prose). The comment and L109 over-claim "D on every path where S succeeded".
- UNIT: U1 fold doc comment, L109.
- VERDICT: FAIL (doc fidelity).
- REASON: Both state the claim unconditionally, but D needs a non-empty variant snapshot (R2-1, R2-2). AGENTS.md: no stale or false comments.
- EVIDENCE: document_crud.go:624-627; go_lab_rebase_prompt.md:5513-5515.
- SCOPE: wording only ("on every path where S succeeded and the callers found compiled variants"), unless the R2-1 fix lands.

### R2-5 LOW, regression (test coverage). The keep-file cleanup test checks the index and dataset of the last sweep only.
- UNIT: `TestRemoveDocumentKeepFileCleansUpEngineData`.
- VERDICT: WEAK PIN.
- REASON: `keepFileCleanupDocEngine` keeps only the last call's fields (document_test.go:6189-6197), so a wrong index on S with a correct one on S2 passes. `rc649DocDeleteEngine` checks the dataset of both sweeps (rc649_cleanup_test.go, `datasetID != "kb-1"`) but not the index name.
- Both sweeps take the same `indexName`/`kbID` computed once (document_crud.go:632), so only a future edit could split them.
- EVIDENCE: document_test.go:6189-6197, :6227-6240.
- SCOPE: the test double records each call. Optional.

### R2-6 LOW, new test. F1c's drain can pass on a failed MySQL read, and F1d does not pin the cancelled-ctx tail.
- UNIT: F1c, F1d.
- VERDICT: WEAK PIN (robustness).
- REASON:
  - F1c's drain ignores the `Count` errors and treats any `Take` error as drained (rc649_delete_fence_integration_test.go:138-145). A MySQL error would end the drain early, and the later asserts could pass on stale state.
  - F1d nils `metadataSvc`, so the production tail after a client cancel is unpinned (D published, then the metadata delete fails on ctx with the row kept). Answer 1 shows that the retry handles that state correctly.
- EVIDENCE: rc649_delete_fence_integration_test.go:136-151; rc649_cleanup_test.go F1d (`env.svc.metadataSvc = nil`).
- SCOPE: check the errors in the drain, and only `ErrRecordNotFound` counts as drained. Optional.

## Verified clean
- Order B1 < S < B2 < S2 < D < metadata in code and in F1a.
- B2, S2 and D are detached; B1 stays on the request ctx; the bounds are 15 s / 30 s per attempt / 15 s.
- The failure branches match the table.
- No lock cycle; the fork lease TTL covers the detached worst case.
- The `knowledge_compile` import was removed from document_crud.go, and the publish goes through `publishDocumentCleanup`. No dead code.
- F2-F5 and F7 are done.

## Tests touched
- New: rc649_delete_fence_integration_test.go (F1c, integration tag).
- In rc649_cleanup_test.go: F1a, F1b (i-v) and F1d are new; R7 and R8d are updated.
- Updated elsewhere:
  - document_test.go (two keep-file tests);
  - rc649_cleanup_qdrant_integration_test.go (R1);
  - rc649_bump_lock_mysql_integration_test.go (R8b comment);
  - knowledge_compile/rc649_retraction_test.go (R6).
- The reviewer did not run any of them. The run evidence is the implementer's report and the saved logs that Codex read.

## Remaining risk (round 2 close)
- R2-1: pre-existing and narrowed. Register it, or apply the variant re-scan fix.
- R2-2: pre-existing class. Narrow window, and it needs a B2 failure first.
- R2-3: pre-existing, in the consumer. Register.
- R2-4: a regression in prose. Fix the wording.
- R2-5 and R2-6: test weaknesses introduced by this fold. Optional.
- Not verifiable here: the EE `ReserveVersion` body and other branches' L-numbers.

## Verdict
SHIP WITH FIXES. The fold closes F1, the regression a0 introduced (cell 2), on the path the addendum pins, and it also closes cell 3, which was red on base. Required fix: R2-4's wording, unless the lead chooses the R2-1 variant re-scan, which would also close R2-2 and make the comment true. R2-1, R2-2 and R2-3 go to the register as pre-existing candidates.
