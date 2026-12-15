# RC-649 U7 enumeration review, round 1 (2026-12-15)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default). Codex 0.177.4, `exec -s read-only`, exit 0.
Codex did not modify the tree. The lead agent checked every finding against the code; each one below is marked
VERIFIED only where that check confirmed it.
Under review: `docs/develop/audits/rc649_u7_enumeration_20261215.md` at HEAD `d4249544de`. Narrow questions 1-4 only.

## Findings

### F1
- UNIT: §1, row D4a-D4d (M6), production writers
- VERDICT: MISSING (VERIFIED)
- REASON: The row lists the batch delete, `RemoveDocumentKeepFile` and `DeleteDocumentsForRestore`, but leaves out
  two production entries into `deleteDocumentFull`: the single-document HTTP delete and the syncer's stale-document
  prune. Both reach the new M6 row-delete guard, and each returns the guard's error to a different caller.
- EVIDENCE: (a) `internal/router/router.go:328` `documents.DELETE("/:id", r.documentHandler.DeleteDocument)` ->
  `internal/handler/document.go:433` `h.documentService.DeleteDocument(ctx, id)` (500 on error) ->
  `DocumentService.DeleteDocument` -> `s.deleteDocumentFull(ctx, id)` at `internal/service/document/document_crud.go:237`.
  (b) `internal/syncer/syncer.go:59-60` `NewSyncPruneService(documentService, nil)` ->
  `internal/syncer/prune_runner.go:95` `r.pruneService.DeleteStale(...)` -> `internal/service/sync_prune_service.go:62`
  `s.deleter.DeleteDocument(ctx, docID)` (interface dispatch, so CodeGraph misses it). The per-doc error goes to
  `onDelete` ("[ERROR] Could not delete file").
- SCOPE: §1 M6 row: add both paths. Name the stale prune as distinct from the out-of-scope connector rebuild
  (RC-750). §3 and §4: check for prune and single-delete tests that install a publisher.

### F2
- UNIT: §2, publisher installers and `Publish` implementers
- VERDICT: OK (VERIFIED)
- REASON: The production installers are `InitializePublisher` (`kc/service.go:127`) and `Provision` (`kc/service.go:163`).
  Every `func (...) Publish(` implementer under `internal/` with the `Publisher` signature is listed. The one other
  match, `ChatChannelRuntimeCache.Publish` (`internal/service/chat_channel_runtime.go:51`), is a different interface.
  Four types embed `FakeScheduler`: `x5Publisher`, `failingPublisher`, `rc653Publisher` and `exitScheduler`
  (`kc/rc649_exit_test.go:29`). `exitScheduler` does not override `Publish`, so a promoted `EnqueueTx` bypasses
  nothing there.
- EVIDENCE: `grep -rnE 'func \([^)]*\) Publish\(' internal/`; `grep` for `FakeScheduler` embeddings; `grep -rn 'SetScheduler(' internal/`.
- SCOPE: none.

### F3
- UNIT: §3, S10 family (enumeration line 75) and the `rc653_u5_status_test.go` count
- VERDICT: WRONG (VERIFIED)
- REASON: `TestRC653S10e_RestoreContextExpired` exists, in a different file:
  `internal/service/document/rc653_u5_timeout_test.go:28`. It installs `rc653Publisher` (`installRC653Publisher`),
  runs the batch and single status paths for every direction, forces the restore context to expire, and asserts the
  corrective event (M5). The enumeration's "there is no S10b or S10e test, so ... reads as S10c and S10d" is false,
  and this file is missing from the per-file reach list. The sweep also missed it (sweep line 255 grepped only one file).
- EVIDENCE: `rc653_u5_timeout_test.go:28-40` (`installRC653Publisher(t, false)` at :38); enumeration :75; sweep :255.
- SCOPE: §3: add `rc653_u5_timeout_test.go` (S10e) to the reach list and the S10 family, and restore the design's
  "S10c/S10e" reading. §4: add S10e to U7c's re-maps.

### F4
- UNIT: §3, per-installing-file reach list
- VERDICT: MISSING (VERIFIED)
- REASON: `rc650_x7_qdrant_integration_test.go` is not counted. Its fixture `newX7IT` (:246, `rc649CleanupFixture`
  at :256) installs the `Publish`-only `rc649Publisher` (`rc649_cleanup_qdrant_integration_test.go:61-70`). P72d (:521)
  and P73 (:583) reach M6 through `deleteDocumentFull`, and P74 (:607) through `RemoveDocumentKeepFile`. Under P10
  their cause write fails, and the event assertions in P73 and P74 need re-mapping. The sweep's §7 table (sweep :208)
  records that these tests reach M6, but the lead fold dropped them. The fixture also shows that
  `rc649_cleanup_qdrant_integration_test.go`'s fixture serves member paths, not only the re-parse R1/R2.
- EVIDENCE: `rc650_x7_qdrant_integration_test.go:246-256, 521, 542, 583, 607`; `rc649_cleanup_qdrant_integration_test.go:61-71`.
- SCOPE: §3: add the file and its member-reaching count, and the fix choice for the shared `rc649CleanupFixture`
  publisher (role or sqlite scheduler). §4: add the file to U7d's re-maps.

### F5
- UNIT: §4, the dependency statement ("A later unit reads an earlier unit's output ... so there is no parallel arm")
- VERDICT: WRONG (VERIFIED)
- REASON: The table's own Input column gives U7b, U7c and U7d one prerequisite, U7a. No output of U7b is read by U7c,
  and none of U7c is read by U7d. Only U7e reads two of them (P7b needs U7b and U7d). The dependency graph is
  U7a -> {U7b, U7c, U7d} -> U7e (U7e after U7b and U7d). Running the units serially with one implementer is still a
  valid execution choice, for example because U7c and U7d both edit files under `internal/service/document/`. But
  that is a choice, not a data dependency, and the text presents it as a dependency.
- EVIDENCE: enumeration :100-102, :106-110 (the Input column); design P7b (`rc649_u7_design_20261214.md` ≈:444).
- SCOPE: §4 prose: state the real graph, and give the reason for serial execution as a choice.

## Lead verification notes (not findings)

- `rc649_bump_lock_mysql_integration_test.go:44` installs `rc649Publisher` and reaches only the re-parse path
  (`clearParseResults`), which is not a member. The re-parse list in §3 does not name it, but that does not change
  any re-map.
- `rc650_x6*`, `knowledge_compiler_wiki_reconcile_test.go` and `preview_lab_test.go` (ingestion/task) install
  publishers but reach no member. This matches §3's "four files".

## Impact checked

- Codex: CodeGraph was initialized. Codex ran `codegraph callers` and `codegraph impact` on MarkCompletedIfGeneration,
  MarkCompleted, completeOrSettle, BatchUpdateDocumentStatus, updateDocumentStatusOnly, UpdateForkDocument,
  revertStatusToggle, deleteDocumentFull, RemoveDocumentKeepFile, DeleteDocumentsForRestore, SetScheduler,
  InitializePublisher, Provision, ForkStepsReady, deleteDatabaseRows, publishDocumentCleanup and appendQueueEntries.
  It also ran `rg` for `SetScheduler(`, `func (...) Publish(`, `FakeScheduler` embeddings and the callers of the
  deletion interfaces. That interface search found the syncer prune path (F1).
- Lead: `codegraph callers` on RemoveDocumentKeepFile, DeleteDocumentsForRestore (0 callers), updateDocumentStatusOnly,
  UpdateForkDocument (handler `document.go:1825`) and deleteDocumentFull. Grep for `SetScheduler(` (17 call sites,
  2 production: `kc/service.go:127,163`), `func (...) Publish(` (8) and `FakeScheduler` embeddings (4). Read the
  cited lines for F1-F5.

Overall verdict: ENUMERATION OK WITH FIXES (2 MISSING, 2 WRONG, 1 OK). The fixes are confined to §1 M6, §3 and the
§4 dependency prose. The design is unaffected.
