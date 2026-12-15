# RC-649 U7d re-map sweep (explorer, 2026-12-15, HEAD d918ad8d5a)

Worktree: /home/jo/rf/ragflow_go-u7 (branch rc649/u7, HEAD d918ad8d5a, clean except untracked .codegraph/ and .serena/). Line numbers are HEAD line numbers read from the worktree files. Anything not read directly is marked INFERRED. PREDICTION marks a forecast of U7d behaviour, not a measurement.

## Answer

- 13 top-level tests and 5 F1b subtests (17 cases) call a listed delete function while a publisher is installed. Table A.
- PREDICTION, these fail under U7d: R7, F1a (log order only), F1b iv, F1b v, F1b i, F1b ii, F1b iii, F1d, P74o, P74p, P74s (log order only), P72d (`x.events()` with an empty-variants enqueue).
- PREDICTION, these pass under U7d unchanged: P710p, P711/deleteDocEngineData subtest, P73, P74 (Qdrant), F1c (real MySQL; skipped unless the lab Qdrant runner sets env, INFERRED pass).
- PREDICTION, nil-publisher delete tests (about 60 sites in document_test.go and the other packages in Table C) pass unchanged, because `knowledge_compile.EnqueueTx` is a no-op when `defaultPublisher == nil` (`internal/ingestion/knowledge_compile/event.go:199-200`). U7d must keep that nil path a no-op.
- Correction to the earlier sweep (sweep line 36): `rc649Publisher` already has `EnqueueTx` and `EnsureScheduled` at HEAD (`rc649_cleanup_test.go:212-226`). It is a txEnqueuer, not Publish-only.
- Publish-only fakes (`x5Publisher`, `failingPublisher`, `rc653Publisher`, `dirtyWikiReconcilePublisher`) do not reach any listed delete function (none appears in the delete-caller set), so none is affected.
- Whole-log order assertions containing `publish doc_deleted` on a document DELETE are listed in Table B (R7, F1a, F1b v, F1b ii/iii, F1d, P74s).

## Method

- Publisher installs: `git grep` over `HEAD -- '*_test.go'` for `SetScheduler|InitializePublisher`, plus `git grep` over non-test `.go` (only `cmd/ragflow_server.go:616` installs in production, and `knowledge_compile/service.go:125-127` defines it). No `TestMain` or `init` in `internal/service/document` installs a publisher (`git grep` for `TestMain|func init`). So a document test has a nil publisher unless its own fixture installs one.
- Fixtures that install: `wrapX7` (`rc650_x7_test.go:260-267`), `rc649Setup` (`rc649_cleanup_test.go:272-283`), `rc649CleanupFixture` (`rc649_cleanup_qdrant_integration_test.go:61-71`, used by `newX7IT` at `rc650_x7_qdrant_integration_test.go:246-256`), `rc649DocDeleteSetup` (`rc649_cleanup_test.go:575-582`, calls `rc649Setup`), and the real `InitializePublisher` in `rc649_delete_fence_integration_test.go:72-75`.
- Delete callers: `codegraph callers` run from the worktree for `deleteDocumentFull`, `RemoveDocumentKeepFile`, `deleteDocEngineData`, `deleteDocRecordWithCounters`, `DeleteDocument`, `deleteDocuments`, `DeleteDocumentsForRestore`, `rollbackAddFileFromKBError`, `rollbackSyncInsert`, `DeleteFiles`, `LinkToDatasets`, `convertFiles`, `publishDocumentCleanup`, `deleteCompiledProducts`, `clearParseResults`. Test call sites were mapped to the enclosing test by an awk pass over each document test file, then confirmed by reading the bodies.
- Fixture reach: `git grep` for every fixture name over `HEAD -- '*.go'` to see which test files get a publisher indirectly.
- Not used: Serena (no Serena tool in this session), and the Grep tool (not available here, so `git grep` was used on HEAD; the worktree is clean, so this matches the working tree).
- Blind spots: CodeGraph does not resolve interface dispatch. `DocRemover` → `RemoveDocumentKeepFile` shows up only as `file/file.go:36`. `SyncPruneService` calls `DocumentService.DeleteDocument` through `sync_prune_service.go:30` (codegraph listed it). Callbacks and method values are not checked with Serena.
- Other re-verified facts: `deleteDocEngineData` has exactly two production callers, `deleteDocumentFull` and `RemoveDocumentKeepFile` (CodeGraph). `publishDocumentCleanup` has two callers, `deleteCompiledProducts` (`document_parse.go:578`) and `deleteDocEngineData` (`document_crud.go:663`). `clearParseResults` reaches `deleteCompiledProducts` and `deleteFinalCompiledProducts` and does not reach `deleteDocEngineData` or `deleteDocumentFull` (CodeGraph callees). So the re-parse tests do not reach a listed function.

## Definitions at HEAD (CodeGraph)

- `deleteDocumentFull` defined `document_crud.go:363`; `DeleteDocument` `:218`; `deleteDocuments` `:263`; `DeleteDocuments` `:250`; `DeleteDocumentsForRestore` `:260`.
- `RemoveDocumentKeepFile` defined `document_crud.go:439`; file-service caller `internal/service/file/file.go:36`; `convertFiles` caller `file2document.go:242`.
- `deleteDocEngineData` `document_crud.go:630`; its `publishDocumentCleanup` call `:663`.
- `deleteDocRecordWithCounters` `document_crud.go:724`; callers `rollbackAddFileFromKBError` (`:784`), `rollbackSyncInsert` (`sync_document.go:215`), `RemoveDocumentKeepFile` (`:486`), `deleteDocumentFull` (`:409`).
- `publishDocumentCleanup` `document_parse.go:616`; re-parse caller `deleteCompiledProducts` (`:578`).
- `EnqueueTx` wrapper `event.go:198-211`; nil publisher no-op `event.go:199-200`; Publish-only publisher returns an error `event.go:202-205`.
- `rc649Publisher.Publish` `rc649_cleanup_test.go:198-207`: logs `"publish "+eventType` to `*p.log` (line 201), returns `p.err` (202-204) before appending to `p.events` (205), so a failed Publish logs but records no event.
- `rc649Publisher.EnqueueTx` `rc649_cleanup_test.go:212-223`: for each entry, logs `"enqueue "+entry.EventType` (216), returns `p.err` (217-218) before appending the event (220). So a failed EnqueueTx logs but records no event, and returns the error.
- `rc649Publisher.EnsureScheduled` `:226`: returns nil.
- `rc649Publisher` fields: `log *[]string`, `events []string`, `err error`. Events are `docID/eventType/strings.Join(variants, ",")`. The `"variants"` log line is written by `rc649Store.Search` (`rc649_cleanup_test.go:103`).

## Table A: in-scope tests (publisher installed AND reach a listed function)

Columns: test (file:line) | publisher (where) | scheduling row | event/log assertion (verbatim, whole or filtered) | engine nil | variants snapshot | U7d PREDICTION.

| # | Test (file:line) | Publisher | Scheduling row | Assertion | Engine nil | Variants | U7d PREDICTION |
|---|---|---|---|---|---|---|---|
| A1 | TestRC649R7DocumentDeleteKeepsItsDocIDDelete (`rc649_cleanup_test.go:513`), calls `deleteDocEngineData` directly at `:517` with variants `["wiki"]` | rc649Publisher via `rc649Setup` `:280-282` | n/a (fake) | whole log `slices.Equal(*env.log, want)` at `:521`; want `:520` = `bump doc-1, delete map[doc_id:doc-1], bump doc-1, delete map[doc_id:doc-1], publish doc_deleted` | no (`rc649DocDeleteEngine` `:515-516`) | non-empty arg | FAIL. `deleteDocEngineData` no longer publishes, so the last `publish doc_deleted` disappears. The test must move to `deleteDocumentFull` or be rewritten. |
| A2 | TestRC649F1aDocumentDeleteOrder (`:594`), `deleteDocumentFull` at `:602` | rc649Publisher via `rc649DocDeleteSetup` `:575-582` | n/a | whole log `slices.Equal(*env.log, want)` at `:611`; want `:605-610` = `variants, bump doc-1, delete map[doc_id:doc-1], bump doc-1, delete map[doc_id:doc-1], publish doc_deleted, metadata`; events `slices.Equal(env.pub.events, []string{"doc-1/doc_deleted/tree,wiki"})` at `:617` | no | tree,wiki (rc649Compiled + rc649Staging) | Log FAIL: the entry becomes `enqueue doc_deleted`, after the metadata delete (PREDICTION). Events PASS (EnqueueTx also records the event, same string). |
| A3 | TestRC649F1bDocumentDeleteFailureStates / subtest "iv sweep" (`:636`) | rc649Publisher (`:648`-style via `rc649DocDeleteSetup`, `:637`) | n/a | whole log at `:642-644` = `variants, bump doc-1, delete map[doc_id:doc-1], delete map[doc_id:doc-1]`, plus row kept | no | tree,wiki | FAIL. First sweep fails, so the row is kept; the best-effort enqueue in its own tx appends `enqueue doc_deleted` and records an event (PREDICTION). |
| A4 | same, subtest "v publish" (`:647`) | rc649Publisher, `env.pub.err = failure` at `:649` | n/a | `err != nil` fails at `:650-651` (`want nil (a failed doc_deleted is a Warn)`); whole log `:653-661` with `publish doc_deleted` | no | tree,wiki | FAIL. U7d enqueues inside the row-delete tx, and `EnqueueTx` returns `p.err` (`rc649_cleanup_test.go:217-218`). So the tx errors, the row is kept, and `deleteDocumentFull` returns an error. This is a semantic change: the "failed doc_deleted is a Warn" contract breaks unless U7d makes the in-tx enqueue best-effort (INFERRED: the brief does not say; `event.go:195-197` says a failed transactional enqueue must not be dropped silently). |
| A5 | same, subtest "i bump 1" (`:663`) | rc649Publisher | n/a | whole log `:669` = `variants, bump doc-1`; rows kept `:672` (3 rows) | no | tree,wiki | FAIL. The bump 1 failure is an exit that keeps the row, so a best-effort `enqueue doc_deleted` is appended (PREDICTION). |
| A6 | same, table subtest "ii bump 2" (`:681`, runs at `:695`) | rc649Publisher | n/a | `:703-706`: `n := slices.Index(log, "publish doc_deleted")`; fails if `n < 0`, or another `publish doc_deleted` follows, or `metadata` present, or `len(env.pub.events) != 1`; `:707` requires the last entry to be `publish doc_deleted` | no | tree,wiki | FAIL. The entry is `enqueue`, not `publish`, so `n < 0` and the last-entry check fail (PREDICTION). |
| A7 | same, table subtest "iii final sweep" (`:688`) | rc649Publisher | n/a | same as A6 | no | tree,wiki | FAIL (same reason as A6). |
| A8 | TestRC649F1dFenceRunsDetachedAfterTheSweep (`:720`), `deleteDocEngineData` at `:733` with variants `["tree"]` | rc649Publisher via `rc649DocDeleteSetup` (`:721`); `metadataSvc = nil` (`:722`) | n/a | whole log `:737` vs want `:736` = `bump doc-1, delete map[doc_id:doc-1], bump doc-1, delete map[doc_id:doc-1], publish doc_deleted`; `len(env.pub.events) != 1` | no | non-empty arg | FAIL. `deleteDocEngineData` no longer publishes, so the log lacks `publish doc_deleted` and the event count is 0. |
| A9 | TestRC650X7P74o_RouterSweepsFirst (`rc650_x7_test.go:398`), `deleteDocumentFull` at `:409` (fails) and `:418` (retry) | `wrapX7` `:265-267` (rc649Publisher `env.pub`) | n/a | `env.wantEvents()` at `:416` (expects no events); `env.wantEvents("doc-1/doc_deleted/tree,wiki")` at `:421` | no (R = x7Engine) | tree,wiki (`env.compiled()` `:400`) | FAIL at `:416` and `:421`. The first failing exit (router sweep, row kept) best-effort enqueues an event. The retry adds a second event, so `:421` sees two entries (PREDICTION). |
| A10 | TestRC650X7P74p_CompileSweepFailureKeepsTheVariants (`:430`), `deleteDocumentFull` at `:441` (fails) and `:450` (retry) | `wrapX7` | n/a | `wantEvents()` at `:445`; `wantEvents("doc-1/doc_deleted/tree,wiki")` at `:453`. Compile rows check `:446-447` | no | tree,wiki | FAIL at `:445` and `:453` (same reason as A9). |
| A11 | TestRC650X7P74s_FinalSweepCoversTheCompileStore (`:458`), `deleteDocumentFull` at `:468` | `wrapX7` | n/a | filtered list `x7With(env.logged(), "bump", "R.delete", "C.delete", "publish")` `:472` vs want `:471` = `bump doc-1, R.delete:doc, C.delete:doc, bump doc-1, R.delete:doc, C.delete:doc, publish doc_deleted`; `wantEvents("doc-1/doc_deleted/tree,wiki")` at `:478` | no | tree,wiki | Filtered log FAIL at `:472`: the line becomes `enqueue doc_deleted` and the prefix filter drops it (PREDICTION). `wantEvents` at `:478` PASS (one successful enqueue). |
| A12 | TestRC650X7P710p_OneStorePerPassOnASingleEngine (`:720`), `deleteDocEngineData(..., nil, nil)` at `:743` (variants nil) | `wrapX7` | n/a | no event assertion. Sweep counts `x7With(..., "R.delete:doc")` len 2 at `:749`; no `publish` or `enqueue` assertion; R.update counts `:760` | no | empty (nil arg) | PASS (PREDICTION). Only `deleteDocEngineData` runs, and the enqueue lives in `deleteDocRecordWithCounters`, which it does not reach. |
| A13 | TestRC650X7P711_StoreSetFailsBeforeBump1 (`:815`), subtest "deleteDocEngineData" (`:832`), `deleteDocEngineData` at `:837` with `["tree"]`, profile probe armed `:836` | `wrapX7` | n/a | filtered absence `x7With(env.logged(), "bump", "R.", "C.", "publish")` len 0 at `:841` | no | non-empty arg, fails before the first sweep | PASS (PREDICTION). The fault is before any sweep, and this is not `deleteDocumentFull`, so no best-effort enqueue. |
| A14 | TestRC650X7P72d_NoCompileStoreIsCreated (`rc650_x7_qdrant_integration_test.go:521`), `deleteDocumentFull` at `:542` (success) | `newX7IT` `:256` via `rc649CleanupFixture` (`rc649_cleanup_qdrant_integration_test.go:70-71`), rc649Publisher | n/a (fake; INFERRED the real scheduler would make OnlyIfScheduled a no-op for a never-scheduled dataset) | `x.events()` at `:545` (expects no events) | no (real router) | empty (never compiled; `compileExists` false at `:546`) | FAIL at `:545` (fake). The empty-variants delete now enqueues `doc-1/doc_deleted/` (PREDICTION). The fake ignores `OnlyIfScheduled`, so this failure is a fake artefact; the real MySQL path would be a no-op (INFERRED). |
| A15 | TestRC650X7P73_DeleteClearsBothStores (`:583`), `deleteDocumentFull` at `:586`, `assertDeleted` `:589` | `newX7IT` (rc649Publisher) | n/a | `x.events("doc-1/doc_deleted/tree,wiki")` at `:603` (exact equality, `rc650_x7_qdrant_integration_test.go:433-437`) | no | tree,wiki (`seedCompiledFork` `:574-579`) | PASS (PREDICTION): one enqueue records the same event string. |
| A16 | TestRC650X7P74_RemoveKeepFileClearsBothStores (`:607`), `RemoveDocumentKeepFile` at `:610`, `assertDeleted` `:613`, row check `:614` | `newX7IT` | n/a | `x.events("doc-1/doc_deleted/tree,wiki")` (via `assertDeleted` `:603`) | no | tree,wiki | PASS (PREDICTION). `RemoveDocumentKeepFile` reaches `deleteDocRecordWithCounters` (`document_crud.go:486`). |
| A17 | TestRC649F1cDocumentDeleteFenceOnTheRealConsumer (`rc649_delete_fence_integration_test.go:44`), `deleteDocumentFull` at `:213` | REAL MySQL scheduler: `SetScheduler(nil)` `:73`, `InitializePublisher(db, nil)` `:74`, restore `:75`; `claimer` check `:76-79` | Real scheduling table in the test DB. The test does not call EnsureScheduled directly. INFERRED: the row is created by the `PublishCompleted` calls at `:203` and `:225` | no assertion on the doc_deleted log. Asserts `bumps == 2` `:216-218`, dirty revision 5 `:220-222`, backlog drained `:223`, `assertGone` `:224` and `:229`. The test skips unless `U7IT_QDRANT_URL` or `U7IT_RUN` is set (`:45-48`). | no (`rc649FinalSweepHook` over `eng`) | non-empty INFERRED (wiki publish at `:203`) | PASS (PREDICTION, INFERRED). The enqueue commits with the row delete, and the consumer drain after the delete retracts it. This test is NOT run by default `go test`. |

### Subtests not in the table

- P711 subtest "clearParseResults" (`rc650_x7_test.go:816`): re-parse only, excluded (Table D).
- F1b subtest "i bump 1" etc. are in Table A.

## Table B: whole-log order assertions containing `publish doc_deleted` on a document DELETE

These are the order assertions on a document delete path (not re-parse). Each needs a rewrite under U7d (PREDICTION).

1. `rc649_cleanup_test.go:513` TestRC649R7 (A1): whole-list equality `:521`, want `:520`, last element `publish doc_deleted`.
2. `rc649_cleanup_test.go:594` TestRC649F1a (A2): whole-list equality `:611`, want `:605-610`, `publish doc_deleted` then `metadata`.
3. `rc649_cleanup_test.go:647` F1b "v publish" (A4): whole-list `:653-661`, `publish doc_deleted` then `metadata`.
4. `rc649_cleanup_test.go:681`/`:688` F1b "ii bump 2" and "iii final sweep" (A6, A7): position check `:703-709` (index, count, last element).
5. `rc649_cleanup_test.go:720` TestRC649F1d (A8): whole-list `:737`, want `:736`, `publish doc_deleted` last.
6. `rc650_x7_test.go:458` TestRC650X7P74s (A11): filtered list `:472` on prefix `publish`, want `:471`, `publish doc_deleted` last.

Absence checks on the delete path (not an order assertion, listed for completeness): F1b "iv sweep" (`rc649_cleanup_test.go:642-644`, whole log, no publish), F1b "i bump 1" (`:669`, whole log), P711 "deleteDocEngineData" (`rc650_x7_test.go:841`, filtered, len 0).

## Table C: delete-caller tests with NO publisher installed (unchanged under U7d; PREDICTION)

Nil publisher means `EnqueueTx` is a no-op (`event.go:199-200`). These pass unchanged, if U7d keeps the nil path a no-op (a risk if not; see Risks).

- `document_test.go` (nil publisher; no SetScheduler in the file): deleteDocumentFull at `:934`, `:978`, `:1001`, `:1042`, `:1113`, `:1162`, `:1190`, `:1243`, `:6377`; RemoveDocumentKeepFile at `:1020`, `:1049`, `:1117`, `:6223`, `:6298`, `:6326`, `:6353`, `:6404`; DeleteDocuments at `:1736`, `:1766`, `:1794`, `:1810`, `:1826`, `:1847`; DeleteDocument at `:2802`, `:6076`; deleteDocRecordWithCounters at `:2886`, `:2922`, `:2927`, `:2956`, `:2999`; `DeleteFiles` at `:5784`, `:5867`, `:5975`, `:6133`, `:6153`.
- `fork_snapshot_test.go` L18 TestInsertAndDeleteDocumentFollowTheL18LockOrder (`:184`): `deleteDocRecordWithCounters` at `:198`; lock sequence assertion `:201` = `document, knowledgebase, fork_document_config`. Nil publisher, so unchanged (PREDICTION). A real scheduler would add a kc-row lock; not in this test.
- `fork_snapshot_test.go` TestLinkAndSyncInsertsWriteTheForkSnapshot (`:213`): `convertFiles` at `:225`, no publisher.
- `document_delete_order_test.go` TestDeleteDocRecordDropsTheMappingsFirst (`:93`): `deleteDocRecordWithCounters` at `:126`, exact statement list `:130` = `delete file2document, delete document, update knowledgebase, delete fork_document_config` (and the other two cases). Nil publisher, so no statement is added (PREDICTION PASS).
- `cleanup_file_key_test.go:49` (helper `cleanup`, caller test not mapped): `deleteDocRecordWithCounters`; no publisher.
- `fork_bounded_engine_test.go:75`, `:91` (deleteDocumentFull, RemoveDocumentKeepFile); no publisher.
- `linked_file_repair_owner_gone_test.go:124` (DeleteDocuments); no publisher.
- `forkmode_off_test.go:252` (`DeleteFiles`, via `newReparseFixture`, which does not install a publisher).
- `file2document_copy_test.go:159` (`convertFiles`); no publisher in that file.
- `internal/service/file/*_test.go` (`DeleteFiles` callers, e.g. `file_delete_test.go:147`, `file_delete_object_test.go:21`, `file_object_mysql_integration_test.go:430`): no SetScheduler or InitializePublisher in the file package.
- `internal/service/dataset/crud_delete_linked_test.go:89` (`LinkToDatasets`): dataset package `compilation_retry_test.go:19-21` installs `InitializePublisher`, but restores it with `t.Cleanup`, so none is installed during `crud_delete_linked_test.go` (INFERRED from Cleanup ordering, not run).
- `internal/forkquery/labdata/import_linked_file_test.go:144` (`LinkToDatasets`): no publisher in that package.
- `internal/syncer/syncer_test.go:970`, `:1965` (`NewSyncPruneService` with fakes): no publisher in the syncer package.
- `internal/handler/document_test.go:672`, `:706`, `:968`, `:1086`, `:1105`, `:1130`, `:1155`, `:1179` (fake document service): no publisher.
- `test/api/files_api_test.go:165` (`TestFilesLinkToDatasetsContract`, matched only the `LinkToDatasets` name in the broad grep; body not read): no publisher in the test process (no SetScheduler or InitializePublisher in test/api). If it talks to a running server, that server's publisher is production `cmd/ragflow_server.go:616` in another process (INFERRED).
- `rollbackSyncInsert` and `rollbackAddFileFromKBError`: no test calls them directly (`git grep` for both names in `*_test.go` found no hits). They are reached only through `insertSyncDocument`, `UploadEmptyDocument`, `UploadLocalDocuments`, `UploadWebDocument` (CodeGraph), and no test in this sweep installs a publisher there.
- `DeleteDocumentsForRestore`: no test caller found (`git grep`).

## Table D: publisher installed, reaches re-parse or Reset only (excluded: not a listed function)

These reach `publishDocumentCleanup` through `clearParseResults`, `Reset`, or PATCH. They do not reach a listed function (CodeGraph callees of `clearParseResults`). Under U7d the re-parse path keeps `publishDocumentCleanup`, so they are unaffected (PREDICTION). Listed for completeness.

- `rc649_cleanup_test.go`: R8d `:322` (ordered log incl. `publish doc_deleted`, re-parse), R1b `:369`, R3 `:382`, R5 `:409`, R8c `:422`, R8f `:440`, R8i `:473` (subtests `i one pass skipped`, `ii every pass`), R9 `:501`.
- `rc649_cleanup_qdrant_integration_test.go`: R1 `:83`, R2 `:163`.
- `rc649_bump_lock_mysql_integration_test.go`: R8b `:26`.
- `rc649_notify_test.go`: N1b `:34` (real scheduler).
- `rc650_x7_test.go`: P72u `:365`, P75o `:524` (`resetOrder` at `:484-501` includes `publish doc_deleted` at `:491`; Reset path), P76 `:567`, P76r `:616`, P76b `:638`, P78f `:659`, P79u `:688`, P710e `:707`, P711t `:768` (BatchUpdate toggle, no listed function), P714c `:849`, P711 subtest "clearParseResults" `:816`.
- `rc650_x7_qdrant_integration_test.go`: P71 `:471` (re-parse), P72 `:503` (re-parse), P75 `:622` (Reset), P77 `:648`, P78 `:674`, P710 `:707`, P715k `:771`.

## Risks for U7d (from the re-map)

- Nil-publisher no-op: `EnqueueTx` returns `noAfter, nil` with no publisher (`event.go:199-200`). About 60 sites in Table C depend on this. Keep it.
- Publish-only fakes: `EnqueueTx` errors on a publisher without the txEnqueuer role (`event.go:202-205`). None of them reaches a listed function, so no test is affected today (verified by the delete-caller set).
- In-tx enqueue failure: `rc649Publisher.EnqueueTx` returns `p.err` (`rc649_cleanup_test.go:217-218`). If U7d puts the enqueue in the row-delete tx without making it best-effort, A4 (F1b "v publish") flips from a Warn to a delete failure. The brief does not say which.
- Fake `OnlyIfScheduled` is ignored by `rc649Publisher` (it ignores `opts`). A14 (P72d) fails only because the fake records the empty-variants event. The real scheduler would decide differently (INFERRED).
- Best-effort exits: A3-A7 and A9-A10 depend on whether the best-effort enqueue runs for each failing exit. The brief's list (fence error, metadata-delete error, row-delete tx error) must match each test's failure point.
- F1c (A17) runs only with the lab Qdrant runner env. A default `go test` skips it, so a pass here needs the lab run.
