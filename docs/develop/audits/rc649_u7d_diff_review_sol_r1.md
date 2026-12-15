# RC-649 U7d diff review, round 1 (d918ad8d5a..d988c14639, branch rc649/u7)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.177.4, `exec -s read-only`, exit 0; trees left unchanged, `.serena/project.yml` md5 unchanged). Every finding below was checked against the code by the invoking reviewer.

## Impact checked
- Codex: `codegraph callers/callees/impact` (CLI, worktree indexed) for deleteDocRecordWithCounters, deleteDocEngineData, publishDocumentCleanup, enqueueDeletedBestEffort, deleteDocumentFull, RemoveDocumentKeepFile, rollbackAddFileFromKBError, rollbackSyncInsert, deleteCompiledProducts.
  - deleteDocRecordWithCounters: deleteDocumentFull, RemoveDocumentKeepFile, rollbackAddFileFromKBError, rollbackSyncInsert + 9 tests.
  - deleteDocEngineData: deleteDocumentFull, RemoveDocumentKeepFile + 4 tests.
  - publishDocumentCleanup: deleteCompiledProducts only.
  - enqueueDeletedBestEffort: deleteDocumentFull, RemoveDocumentKeepFile, deleteDocEngineData (x2).
  - deleteDocumentFull: DeleteDocument, deleteDocuments + 31 tests. RemoveDocumentKeepFile: convertFiles, DocRemover (deleteSingleFileRecords) + 11 tests.
  - rollbackAddFileFromKBError: UploadLocalDocuments, UploadEmptyDocument, UploadWebDocument + D5. rollbackSyncInsert: insertSyncDocument (x2) + D5.
  - deleteCompiledProducts: clearParseResults, fork document Reset.
- Invoking reviewer: `codegraph callers` re-run for deleteDocEngineData, deleteDocRecordWithCounters, enqueueDeletedBestEffort, deleteDocumentFull, RemoveDocumentKeepFile (same sets). Lead's Serena find_referencing_symbols result (no method values) taken as given.
- deleteCompiledProducts (document_parse.go:571) calls publishDocumentCleanup directly and never went through deleteDocEngineData, so re-parse and fork reset lose no event.
- EnqueueTx (event.go:198) never returns a nil after; `after()` in enqueueDeletedBestEffort cannot panic.

## Findings

### F1
- UNIT: pin D4e, "store set" cell (TestRC649U7dD4e_PreSweepExitsEnqueueNothing)
- VERDICT: MAJOR (pin gap on a required B7 cell; production code at that exit is correct)
- REASON: the armed fork_dataset_profile probe fails the first profile read, which is forkrun.GuardForkDocuments in deleteDocumentFull, before deleteDocEngineData and documentRowStores run. The cell returns errX7Profile with no bump for that reason, so it would still pass if the real store-set exit enqueued a doc_deleted. The implementer's own flag is a real gap.
- EVIDENCE: rc649_u7d_delete_test.go:345-347 (probe armed), rc650_x7_test.go:224-236 (probe fails every armed fork_dataset_profile query), forkrun/purge.go:444 (GuardForkDocuments reads forkprofile.Of first), document_crud.go:376 (guard before the engine delete), document.go:115 (store-set read), document_crud.go:702-705 (store-set exit).
- SCOPE: D4e fixture only: fail the read inside documentRowStores (for example, arm the probe after the guard's read or count probe.queries) and assert the fault reached it. No production change.

### F2
- UNIT: pin D3 (TestRC649U7dD3_UnscopedDeleteRetractsLikeAScopedOne), the "touches nothing of d2" claim
- VERDICT: MINOR
- REASON: the fixture has no d2-owned row, so the `strings.Contains(call, "d2-")` loop can never fire. Deletes are only compared between the two runs, so a consumer issuing the same delete by `doc_id: d2` in both runs passes. The d2 survival inside merged-1 is carried by the exact update check (`merged-1 source_doc_ids=[d2]`). The implementer's own flag is a real but narrow gap.
- EVIDENCE: internal/ingestion/knowledge_compile/rc649_u7d_retract_test.go:31-35 (fixture), :63-85 (assertions).
- SCOPE: D3 test only: seed a d2 row (e.g. `d2-tree`) and assert no delete or update touches it in either run.

### F3
- UNIT: pin D12 (TestRC649U7dD12_NotifyRunsAfterTheCommit)
- VERDICT: NIT
- REASON: u7dCountingQueue records any GetByID error as "row gone", so a failed read would satisfy the assertion as if the row had been deleted.
- EVIDENCE: rc649_u7d_delete_test.go:160-165, :516-523.
- SCOPE: D12's recorder: require gorm.ErrRecordNotFound and fail on other errors.

### F4
- UNIT: docs/develop/go_lab_rebase_prompt.md L18 (:960-961) and L109 (:5524-5530)
- VERDICT: MINOR
- REASON: (a) line cites are stale: L109 names `document_crud.go:628` for deleteDocEngineData (now :695) and L18 names `document_crud.go:678-726` for the row delete (now deleteDocRecordWithCounters at :792). The diff edits both sentences but keeps the old numbers. (b) L18 says the kc row is locked "with an event" but omits "and only when the row was removed" (document_crud.go:843; L1d "already gone" pins it). (c) L109 does not mention the nil-engine path (no sweep; the row transaction still appends, document_crud.go:696-698; pin D2n). The rest of both entries matches the code, including the pin names (TestRC649U7dD*, TestRC649U7dL1d*).
- EVIDENCE: go_lab_rebase_prompt.md:960-961, :5524-5530; document_crud.go:695, :792, :843.
- SCOPE: the two documentation entries.

## Named questions
1. B4/M6: implemented as specified. `removed := RowsAffected > 0` gates the append. EnqueueTx runs with OnlyIfScheduled after the counters and the optional fork config delete (kc last). An append error returns DELETE-ENQUEUE-FAILED and rolls the transaction back (D4a, both paths). `after()` runs only after a nil Transaction result (D12). Best effort runs only on the fence exit, the metadata exit and the row-transaction error exits. There is none before the sweep (store set, bump 1, first sweep), though F1 leaves the store-set cell unpinned. The best effort uses context.WithoutCancel plus deleteRetractTimeout (10 s; D8). Callers return their original error (D4b/c/d, D8). With a nil engine the row transaction still appends (D2n). There is no EnsureScheduled call. The publish removed from deleteDocEngineData has no other dependent: deleteCompiledProducts publishes itself.
2. Rollback callers pass nil: correct. Both compensate an insert whose upload or sync failed, before any parse or compile of the document could start. The row was committed briefly, so "never visibly created" is slightly overstated, but no compile event of the document can exist to retract (D5).
3. Emission count: a successful delete appends exactly once when the dataset is scheduled and a publisher is installed. It appends zero times when the dataset is unscheduled (by design, D7), when no publisher is installed, or when the row was already gone (the concurrent deleter's transaction appended it; D9). A double is possible only across calls: a failed attempt's best effort, then a successful retry whose row transaction appends again. A single call can also double when the commit reports an error after it actually committed, followed by the best effort. Both are harmless: the retraction by doc_id is idempotent and never deletes by doc_id (L109; consumer.go processBatch).
4. Pins: D1+D4a together prove "commits with the row" (D1 orders it, D4a proves rollback). D2, D2n, D4a-d, D5-D9, D12 and L1d assert what their names claim, with the gaps in F1 (D4e store set: real gap), F2 (D3 d2 check: real, narrow) and F3 (D12: nit). The D10m integration pin checks the X locks on document and knowledgebase during the kc wait and the single backlog row.
5. Docs: the content matches the code; stale line cites and two missing conditions (F4).

## Verified clean
- document_crud.go row transaction, enqueueDeletedBestEffort, deleteDocEngineData exit placement; sync_document.go:214 and rollbackAddFileFromKBError pass nil; EnqueueTx after-func contract; deleteCompiledProducts unaffected; amended older pins (R7, F1a, F1b "v enqueue", F1d, X7 P74s, P72d) match the new behaviour.

## Tests touched
- New: rc649_u7d_delete_test.go, rc649_u7d_delete_mysql_integration_test.go (integration tag), knowledge_compile/rc649_u7d_retract_test.go. Amended: rc649_cleanup_test.go, rc650_x7_test.go, rc650_x7_qdrant_integration_test.go, document_test.go, cleanup_file_key_test.go, document_delete_order_test.go, fork_snapshot_test.go (signature). Not re-run by this review.

## Verdict
REWORK, limited to tests and docs: F1 (D4e store-set cell must reach documentRowStores) is required. F2-F4 belong in the same round. Production code: no defect found.
