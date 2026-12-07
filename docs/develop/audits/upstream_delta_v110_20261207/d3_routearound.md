<!-- Explorer output (read-only enumeration, 2026-12-07 session after handover 07w). Facts as the explorer reported them; the lead's adjudication is in DESIGN.md "Route-around result" and d3_manual.jsonl. -->
# Route-around enumeration: db1cd5929 (base) .. 43ee1ef65 (tag v1.1.0), HEAD = spike/go-qdrant-rc1

Method: `rtk proxy git grep -n -E` over tag and HEAD, pathspec excluding `*_test.go` (and `internal/engine` / `internal/forkquery` where noted). Enclosing functions from `git grep -n '^func '` on each file. Attribution: `git log -S'<text>'` over db1cd5929..43ee1ef65 with merges included (`--no-merges` missed a merge-introduced hunk once). "base-present" = the same text is in db1cd5929. "NEW (HEAD rule)" = enclosing function absent at HEAD, or present at HEAD without that exact call text (the brief's rule). "NEW-by-text" = same function, different call text (e.g. a different db handle).

---

## Family 1 — L6 document metadata (raw primitive: docEngine UpdateMetadata / DeleteMetadataKeys / DeleteMetadata)

HEAD wrappers: internal/service/document/document_metadata.go:40 SetDocumentMetadata, :82 DeleteDocumentMetadata, :116 DeleteDocumentAllMetadata, :542 replaceDocumentMetadata, :570 patchDocumentMetadata, :613 BatchUpdateDocumentMetadatas; lock in internal/service/document/metadata_lock.go (WithDocumentMetadataLock, replacementLeaseValid). Tag has NO metadata_lock.go and no WithDocumentMetadataLock / lease symbol in any non-test file.

| tag file:line | enclosing func (tag) | NEW? | commit (sha subject) | only-called-from-wrapper? (callers at tag) |
|---|---|---|---|---|
| internal/service/document/document_metadata.go:62 | SetDocumentMetadata (42) | no: HEAD :72 same func, same call. Tag func has no lock | — | callers: sync_document.go:257, :294 (no lock at tag) |
| internal/service/document/document_metadata.go:90 | DeleteDocumentMetadata (76) | no: HEAD :104 same func. Tag func has no lock | — | no caller in non-test code at tag |
| internal/service/document/document_metadata.go:132 | DeleteDocumentAllMetadata (112) | no: HEAD :141 same func. Tag func has no lock | — | document_crud.go:568, :587 |
| internal/service/document/document_metadata.go:593 | clearDocumentMetadataStore (592, new func) | YES | 4572889e8 feat(ee-sync): dataset versioning (#22520) | only caller writeDocumentMetadataSnapshot:631; its only caller replaceDocumentMetadata:652; its caller document_dataset_update.go:398 (UpdateDatasetDocument). No lock at any level. |
| internal/service/document/document_metadata.go:607 | writeDocumentMetadataStore (603, new func) | YES | 4572889e8 feat(ee-sync): dataset versioning (#22520) (`-S 'func ...writeDocumentMetadataStore'`). The bare name also matches efa2e4c31 fix(metadata): consistent doc-meta writes (#22588); which hunk is not checked | callers: writeDocumentMetadataSnapshot:643 (via replaceDocumentMetadata, document_dataset_update.go:398) and patchDocumentMetadata:704 (patch's caller BatchUpdateDocumentMetadatas:839; enclosing func at 715). No lock. |
| internal/service/document/document_metadata.go:690 | patchDocumentMetadata (661) | YES (HEAD patch calls the DeleteDocumentMetadata wrapper, not the engine). KNOWN per brief | 4572889e8 feat(ee-sync): dataset versioning (#22520) (`-S 'DeleteMetadataKeys(ctx, docID, doc.KbID, deleteKeys'`) | caller BatchUpdateDocumentMetadatas:839 |
| internal/service/dataset/crud.go:994 | deleteDatasetEngineData (985; func exists at HEAD crud.go:1134) | by HEAD rule YES: HEAD call is `{"id": docIDs}`, tag is `{"kb_id": kb.ID}`. NOT in range: the tag text is identical to base db1cd5929 crud.go:849 (base deleteDatasetEngineData:840). A HEAD-vs-base divergence, not an upstream addition | none in range (`-S` and `-G` return nothing in db1cd..43ee1ef65) | callers at tag: crud.go:683 in CleanupDatasetExternal (645), which is called by crud.go:511 in DeleteDatasets (407-541). No lock at any level. |
| internal/service/user_delete.go:393 | deleteExternalData (254; file moved) | by path YES: service/user_delete.go does not exist at HEAD. Same call text at base db1cd5929 admin/user_delete.go:378 and HEAD admin/user_delete.go:531 | ef2e601d7 refactor(user): share cascading account cleanup (#22434), rename R096 admin/user_delete.go -> service/user_delete.go | callers at tag: user_delete.go:123 in CleanupUserExternal (113), called by admin/service.go:378. No lock at any level. |

Removed at tag (HEAD sites with no tag counterpart): internal/admin/user_delete.go:531 (file moved, above); internal/ingestion/forkrun/purge.go:210 (file absent at tag).

Notes (not route-arounds, relevant to a rebase):
- The tag's SetDocumentMetadata / DeleteDocumentMetadata / DeleteDocumentAllMetadata bodies do not open with WithDocumentMetadataLock (tag document_metadata.go:42, :76, :112). HEAD's lock wrappers are absent upstream.
- The tag's replaceDocumentMetadata (:649) and patchDocumentMetadata (:661) take no lock; HEAD :542 and :570 did.
- Method values: none outside comments at tag or HEAD.

Family 1 summary: NEW (HEAD rule) = 6 rows: document_metadata.go:593, :607, :690; dataset/crud.go:994 (HEAD-divergent, present at base); user_delete.go:393 (moved). Plus 3 same-function sites that are not NEW. Distinct commits: 4572889e8 (KNOWN for :690; also :593, :607, and the snapshot helper), efa2e4c31 (bare-name match only), ef2e601d7 (moved file); none in range for crud.go:994.

---

## Family 2 — L44 folder-bucket object removal (raw primitive: storage.Storage.Remove, internal/storage/types.go:77, same at HEAD and tag)

HEAD wrapper: internal/dao/file_object.go:186 ReleaseFileObject (store.Remove at :234, inside releaseFileObjectTx :215). Tag: `git grep 'ReleaseFileObject|FileObjectStore' 43ee1ef65` returns nothing; dao/file_object.go is absent at the tag. So NO wrapper exists at the tag.

Sweep: `rtk proxy git grep -n '\.Remove\('` over HEAD and tag, pathspec internal/service, internal/dao, internal/admin, internal/storage, excluding *_test.go. Non-storage Remove hits (os.Remove, callbacks.Remove, the task service's s.Remove, locktest) excluded.

HEAD call sites in scope: admin/user_delete.go:398 (deleteExternalData 336); dao/file_object.go:234 (wrapper); service/chat_session.go:470 (removeSessionUploadFiles 444); service/chunk/chunk.go:2033 (restoreChunkImage 2012), :2062 (removeChunkImage 2046); service/dataset/crud.go:594 (deleteDataset 540); service/document/document.go:341; service/document/document_parse.go:957 (deleteDocumentChunkImages 921); service/document/sync_document.go:110 (Upsert 53). service/file: none at HEAD (file_delete.go releases via ReleaseFileObject at :375, releaseDeletion 358; file_commit.go:130; file_folder.go:692).

| tag file:line | enclosing func (tag) | NEW? | commit (sha subject) | only-called-from-wrapper? (callers at tag) |
|---|---|---|---|---|
| internal/service/chat_session.go:425 | removeSessionUploadFiles (399) | no: HEAD :470 same func, same text `storageImpl.Remove(ctx, bucket, fileID)` | — | not checked (not new) |
| internal/service/chunk/chunk.go:2544 | removeChunkImage (2525) | YES (HEAD rule): HEAD func has the call with `chunkID`; tag text is `objectKey`. Base chunk.go:1904 has the `chunkID` form | 4572889e8 feat(ee-sync): dataset versioning (#22520) (`-S 'storageImpl.Remove(ctx, bucket, objectKey)'`) | no non-test caller at tag (`removeChunkImage\(` matches only the definition) |
| internal/service/dataset/crud.go:668 | CleanupDatasetExternal (645; new func, HEAD has none) | YES (new func) | f4d99ab4f Accept caller-provided db handle in dataset deletion (#22832) (`-S 'storageImpl.Remove(cleanupCtx, plan.KBID, location)'`) | callers at tag: crud.go:511 in DeleteDatasets (407); DeleteDatasets called by handler/dataset.go:756. No wrapper at tag. |
| internal/service/document/document_parse.go:836 | deleteDocumentChunkImages (800) | no: HEAD :957 same func, same text `storageImpl.Remove(batchCtx, datasetID, imageKey)` | — | not checked (not new) |
| internal/service/document/sync_document.go:125 | Upsert (54) | YES (HEAD rule): HEAD :110 in Upsert has `storageImpl.Remove(context.WithoutCancel(ctx), kb.ID, staged.key)`. Tag text `_ = storageImpl.Remove(cleanupCtx, kb.ID, location)` is identical to base db1cd5929 sync_document.go:116 (lab HEAD diverged; no in-range commit) | none in range (base-present) | Upsert callers at tag: internal/syncer/sync_runner.go:467 (via sink interface). No wrapper at tag. |
| internal/service/document/document_crud.go:721 | cleanupDocumentFiles (688) | YES: not a raw call; calls helper `storage.RemoveBlob` (internal/storage/remove.go:33; file added in range, absent at HEAD); the helper calls `impl.Remove` | 4572889e8 feat(ee-sync): dataset versioning (#22520) (`-S 'storage.RemoveBlob('`; remove.go added in 4572889e8, `--diff-filter=A`) | callers at tag: document_crud.go:411 in deleteDocumentFull (360) |
| internal/service/document/document_upload.go:111 | UploadLocalDocuments (35) | YES (HEAD document_upload.go has no Remove; via RemoveBlob) | 4572889e8 | callers at tag: handler/document.go:1090 |
| internal/service/document/document_upload.go:122 | UploadLocalDocuments (35) | YES (via RemoveBlob) | 4572889e8 | as above |
| internal/service/document/document_upload.go:399 | UploadWebDocument (342) | YES (via RemoveBlob) | 4572889e8 | callers at tag: handler/document.go:1173 |
| internal/service/document/document_upload.go:407 | UploadWebDocument (342) | YES (via RemoveBlob) | 4572889e8 | as above |
| internal/service/file/file_delete.go:76 | removeFileObject (71; func absent at HEAD) | YES (HEAD rule: HEAD file_delete.go has no removeFileObject). Text is base-present at db1cd5929 file_delete.go:84 | 22ea6f46d Cut redundant metadata and storage round trips in hot paths (#22791) (`-S 'removeFileObject('`: caller count changed; the raw call itself is base-present) | callers at tag: file_delete.go:65 deleteSingleFile (63), called by DeleteFiles:54; file_delete.go:142 removeFolderObjectsRecursive (131; recursive, and called by deleteFolderRecursive:125). No wrapper at tag. |
| internal/service/file/file_upload.go:162 | UploadFile (26) | YES (HEAD rule): HEAD UploadFile (28) has no Remove; text `_ = storageImpl.Remove(ctx, lastFolder.ID, location)` is base-present at db1cd5929 file_upload.go:172 | none in range (base-present) | caller at tag: handler/file.go:271 |
| internal/service/user_delete.go:272 | deleteExternalData (254) | by path only: HEAD has it at admin/user_delete.go:398 (same text, same func name; file moved R096) | ef2e601d7 refactor(user): share cascading account cleanup (#22434) (rename admin/user_delete.go -> service/user_delete.go) | callers at tag: user_delete.go:123 in CleanupUserExternal (113), called by admin/service.go:378 |
| internal/service/user_delete.go:311 | deleteExternalData (254) | YES (HEAD rule): HEAD admin/user_delete.go has only the :398 call; `store.Remove(ctx, file.ParentID, *file.Location)` is base-present at admin/user_delete.go:288 (no in-range count change; the move is the only in-range change) | ef2e601d7 (move; no separate -S hit) | as above |

Removed at tag (HEAD sites with no tag counterpart): internal/dao/file_object.go:234 (wrapper; file absent at tag), internal/service/chunk/chunk.go:2033 (restoreChunkImage absent at tag), internal/service/dataset/crud.go:594 (deleteDataset absent at tag; split into DeleteDatasetTx and CleanupDatasetExternal), internal/service/document/document.go:341 (no Remove in that file at tag), internal/admin/user_delete.go:398 (file moved; see above).

Out of the brief's directories but on the same primitive (internal/storage; tag-only Remove text): gcs.go:276, :280; memory.go:271, :272; minio.go:492, :493; s3base.go:328, :329 (inside the Move methods at gcs.go:274, memory.go:264, minio.go:489, s3base.go:325); remove.go:39 (RemoveBlob). HEAD internal/storage has no `.Remove(` call at all.

Family 2 summary: in-scope tag sites = 14 table rows. NEW (HEAD rule) = 12 (rows chunk, CleanupDatasetExternal, Upsert, cleanupDocumentFiles, 4 document_upload RemoveBlob, removeFileObject, UploadFile, user_delete :272 (by path), user_delete :311). Not NEW: chat_session:425, document_parse:836. Distinct in-range commits: 4572889e8 (chunk objectKey; RemoveBlob sites), f4d99ab4f (CleanupDatasetExternal), 22ea6f46d (removeFileObject callers), ef2e601d7 (user delete move). Several "NEW" sites are base-present (file_upload:162, user_delete:311, sync_document:125, file_delete:76): the lab HEAD removed or diverged them, not the upstream range.

---

## Family 3 — L24 per-document run lease (wrapper: leaseForkRun in handleAndExecute; raw primitive: IngestionTaskService status writers over ingestionTaskDAO.UpdateStatusIfCurrent)

HEAD wrapper: internal/ingestion/service/ingestion_service.go:593 `e.leaseForkRun(current)` in handleAndExecute (523), before TransitionTaskToRunning at :605. Tag: `git grep leaseForkRun 43ee1ef65` returns nothing. The lease wrapper is absent at the tag.

Primitive set (IngestionTaskService methods that write task status, from HEAD internal/service/ingestion_task_service.go): TransitionTaskToRunning (:290), PrepareValidatedRun, RequestStop, RequestStopMany, RequestStopScoped, MarkStopped, MarkFailed, MarkCompleted, MarkCompletedIfGeneration, SupersedeUnstartedTask, PrepareDocumentTaskForCleanup, CreateForDocuments, CreateAndEnqueue, RemoveMany, ScheduleCreatedTasks, plus the DAO `ingestionTaskDAO.UpdateStatusIfCurrent` (internal/dao/ingestion_task.go:64). Calls were listed by `git grep -n -E '\.(<names>)\('` over HEAD and tag (non-test), then each call's enclosing function was resolved on both sides.

| tag file:line | enclosing func (tag) | NEW? | commit (sha subject) | only-called-from-wrapper? (callers at tag) |
|---|---|---|---|---|
| internal/ingestion/service/ingestion_service.go:594 | handleAndExecute (544) | no: HEAD :605 same func, same method (ctx argument differs: taskRootCtx vs e.ctx). Tag has no leaseForkRun before it | — | TransitionTaskToRunning has exactly one non-test caller at tag: this line |
| internal/ingestion/service/ingestion_service.go:656 | handleAndExecute (544) | no: HEAD :656 same func, same call | — | — |
| internal/ingestion/service/ingestion_service.go:283 | start() (274) | no: HEAD :291 in start() (ScheduleCreatedTasks) | — | — |
| internal/ingestion/service/ingestion_service.go:289 | start() (274) | YES (new call of recoverStoppingTasks; HEAD start() has no such call) | 17046f665 fix(ingestion): recover orphaned STOPPING tasks and settle abandoned leases (#22986) | start() is the caller (internal startup path, not per-delivery; not under any lease) |
| internal/ingestion/service/ingestion_service.go:1580 | recoverStoppingTasks (1570; new func, absent at HEAD) | YES | 17046f665 (`-S 'FinalizeStoppingTask(ctx, taskID)'`, `-S 'recoverStoppingTasks'`) | only caller: ingestion_service.go:289 (start) |
| internal/ingestion/service/ingestion_service.go:923, :927 | markStopped (920) | no: HEAD :884, :888 same func | — | — |
| internal/ingestion/service/ingestion_service.go:942 | markFailed (939) | no: HEAD :909 same func | — | — |
| internal/ingestion/service/ingestion_service.go:1060 | completeOrSettle (1059) | no: HEAD :1112 same func (MarkCompleted) | — | — |
| internal/service/dataset/crud.go:1037 | stopDatasetIngestionTasks (1023; new func, absent at HEAD) | YES | 6810f0447 fix(dataset): delete ingestion tasks and logs when deleting a dataset (#22180) (`-S 'svc.RequestStop(ctx, task.ID)'`, `-S 'stopDatasetIngestionTasks'`) | only caller: crud.go:501 in DeleteDatasets (407). No wrapper at tag |
| internal/service/document/document_ingest.go:65 | IngestDocuments (36) | no: HEAD :22 same func | — | — |
| internal/service/document/document_ingest.go:79 | RemoveIngestionTasks (77) | no: HEAD :37 same func (RemoveMany) | — | — |
| internal/service/document/stub.go:37 | stopIngestionTasks (35; new func; `//go:build !ee` stub file, absent at HEAD) | YES (HEAD rule). The same call (RequestStopMany) was in HEAD StopIngestionTasks at document_ingest.go:32 | d913e2dab fix: align document permission handling (#22756) (`-S 'stopIngestionTasks(ctx'`, `-S 'RequestStopMany(ctx, taskIDs'`) | only caller: document_ingest.go:74 in StopIngestionTasks (73) |
| internal/service/document/document_parse.go:88 | cleanupDocumentTask (87) | no: HEAD :72 same func | — | — |
| internal/service/document/document_parse.go:700 | StopParseDocumentsAll (619) | no: HEAD :821 same func (RequestStopScoped) | — | — |
| internal/service/document/document_parse.go:784 | CancelDocParse (774) | no: HEAD :905 same func (RequestStop) | — | — |
| internal/service/ingestion_task_service.go:383 | RequestStopMany (371) | no: HEAD :264 same func | — | — |
| internal/service/ingestion_task_service.go:424 | TransitionTaskToRunning (409) | YES (call inside the primitive; HEAD TransitionTaskToRunning has no FinalizeStoppingTask call) | 17046f665 (`-S 'FinalizeStoppingTask('`) | the primitive's own caller path (see :594) |
| internal/service/ingestion_task_service.go:726 | Remove (708) | no: HEAD :739 same func | — | — |
| internal/service/ingestion_task_service.go:892, :915 | transitionFrom (882), transition (903) | no: HEAD :905, :928 same funcs | — | — |
| internal/service/ingestion_task_service.go:1026 | retryWithFreshRunIdentity (998; new func) | YES (DAO-level status write; HEAD has the call only in rollbackRetriedTask :1017 with a CREATED-only from-status) | eabd5a2a2 Commit ingestion retry status change and run binding atomically (#22443) (`-S 'retryWithFreshRunIdentity'`) | only caller at tag: ingestion_task_service.go:955 in createAndEnqueueWithKBCache (933) |
| internal/service/ingestion_task_service.go:1064 | markScheduledAfterPublish (1063) | no: HEAD :1037 same func | — | — |

Excluded (different types with the same method name): internal/ingestion/pipeline/pipeline.go:358 (canvas.RunTracker.MarkFailed, runPlain; HEAD :324 same func); internal/service/agent.go:3338 (runTracker.MarkFailed); internal/service/memory_extractor.go:226 (memoryTaskDAO.MarkFailed).

Removed at tag (HEAD call sites with no tag counterpart): document_ingest.go:32 (RequestStopMany moved to stub.go:37), document_parse.go:540 (resetDocumentTasks absent at tag), ingestion_task_service.go:563, :648 (stopUnstartedTask and MarkCompletedIfGeneration absent at tag), ingestion_service.go:1096 (MarkCompletedIfGeneration absent at tag), ingestion_task_service.go:1017 (rollbackRetriedTask absent at tag).

Family 3 summary: NEW (HEAD rule) = 6 rows: ingestion_service.go:289, :1580, ingestion_task_service.go:424, :1026, dataset/crud.go:1037, document/stub.go:37. Distinct commits: 17046f665 (recovery chain: :289, :1580, task_service :424), eabd5a2a2 (:1026), 6810f0447 (crud:1037), d913e2dab (stub.go:37). Of the NEW callers, only the stop/recovery paths are outside handleAndExecute; the TransitionTaskToRunning caller set at tag is unchanged (one caller, handleAndExecute).

---

## Family 4 — L30 retrieval refusal (raw primitive: nlp RetrievalService.Retrieval / Search)

HEAD refusal layer:
- Retrieval refusal: internal/service/nlp/retrieval.go:58 `guardFork` (calls `s.forkGuard`, constructed at :52 as `forkprofile.Guard(dao.ErrForkRetrieval)`), invoked at :743 inside `Search` (:742). `Retrieval` (:125) reaches it through `s.Search` at :223.
- Binding-time refusals (not retrieval entries): forkprofile.RefuseMixed (forkprofile.go:33) called at internal/service/chat.go:448 (validateCreateDatasetIDs, 412), chat.go:1219 (validateRESTDatasetIDs, 1185), internal/service/search.go:584 (UpdateSearch, 528).
Tag: internal/forkprofile absent; `git grep 'ErrFork|forkGuard|forkprofile' 43ee1ef65` returns nothing. nlp Search (:835) and Retrieval (:175) contain no refusal. So NO refusal exists anywhere at the tag.

Calls of nlp RetrievalService.Retrieval / Search, HEAD vs tag (non-test):

| tag file:line | enclosing func (tag) | NEW? | commit (sha subject) | refusal at HEAD-equivalent position? (tag: no refusal anywhere) |
|---|---|---|---|---|
| internal/agent/tool/retrieval_nlp.go:313 | NLPRetrievalAdapter.Search (178) | no: HEAD :311 same func, `a.svc.Retrieval(ctx, nlpReq)` | — | HEAD: reaches nlp guardFork (retrieval.go:743) via Retrieval→Search |
| internal/agent/tool/retrieval_nlp.go:343 | NLPRetrievalAdapter.Search (178), inside InvokeWithGroupFailover closure | YES-by-text (`a.svc.Retrieval(ctx, &attempt)` is new; HEAD has only the :311 form) | b0398e802 Fix: failover and cascade for rerank model (#22918) (`-S 'a.svc.Retrieval(ctx, &attempt)'`) | HEAD equivalent path reaches guardFork (same Retrieval→Search chain). Tag: no refusal |
| internal/service/chat_pipeline.go:950 | AsyncChat (322), closure runRetrieval (946) | YES-by-text (`nlp.NewRetrievalService(docEngine, documentDAO).Retrieval(ctx, &attempt)`); HEAD AsyncChat (245) calls `retrievalSvc.Retrieval(ctx, req)` at :820 | b0398e802 (`-S` on the call text); the closure itself: 5a6266f81 Feat: model group failover (#22796) (`-S 'runRetrieval := func(ctx context.Context, emb'`), 31d14ecd4 Fix: models failover (#22976) | HEAD :820 reaches guardFork via Retrieval→Search. Tag: no refusal |
| internal/service/chunk/chunk.go:467 | RetrievalTest (152) | no: HEAD :466 same func (RetrievalTest, 158) | — | HEAD: reaches guardFork via Retrieval→Search. Tag: no refusal |
| internal/service/dataset/search.go:371 | SearchDatasets (29) | no: HEAD :388 same func (SearchDatasets, 31) | — | HEAD: reaches guardFork. Tag: no refusal |
| internal/handler/dify_retrieval_handler.go:325 | DifyRetrievalHandler.Retrieval (184) | no: HEAD :338 same func (Retrieval, 192). Called through RetrievalServiceIface (concrete type not checked) | — | HEAD: reaches guardFork iff the concrete service is nlp.RetrievalService (INFERRED, not verified) |
| internal/service/nlp/retrieval.go:285 | Retrieval (175) → s.Search | no: HEAD :223 same chain | — | HEAD: guardFork at :743 |
| internal/service/chat_pipeline.go:3296 (+3304, 3330, 3349) | HydrateChunkVectors (3276) / hydrateVectorBatch (3339) | not a Retrieval/Search call: the svc only calls FetchChunkVectors (3349). HEAD counterpart is FetchChunkVectors at chat_pipeline.go:2746, not a retrieval entry | — | n/a |

Agent-tool interface path (no direct nlp call): internal/agent/tool/retrieval.go:232, dataset_navigation.go:215, agentic_search.go:128, agentic_rag/compiled_evidence.go:249, locate_search.go:158 call `GetRetrievalService().Search` (runtime interface). Concrete adapter at tag: internal/server/bootstrap/retrieval.go:46-63 (NewNLPRetrievalAdapterFromDeps → SetRetrievalService); at HEAD: internal/server/api/server.go:155-177. That adapter reaches nlp Retrieval only through the rows above.

Family 4 summary: NEW nlp-entry call texts at tag = 2 (retrieval_nlp.go:343 and chat_pipeline.go:950), both in functions that already call nlp Retrieval at HEAD; commit b0398e802 for both texts. Every nlp entry caller at tag, new or not, has no refusal at any position (no forkprofile at tag). At HEAD, every nlp Retrieval/Search reaches guardFork (retrieval.go:743) before a model call.

---

## Family 5 — L48 folder row lock (raw primitive: FileDAO Create / Insert / CreateFolder / UpdateByID and parent_id writes)

HEAD wrapper: internal/dao/file_object.go:250 LockParentFolder (`FOR UPDATE` on the folder row; ErrParentFolderGone at :242), used by file_upload.go:155, file_folder.go:423/509, skill_space.go:327, document_upload.go:200/346, dao/file.go:657 (HEAD). Tag: `git grep 'LockParentFolder|ErrParentFolderGone' 43ee1ef65` returns nothing. The L48 wrapper is absent at the tag. At the tag every FileDAO writer below runs on `dao.DB` (no transaction) where HEAD used `tx`.

Sweep: `rtk proxy git grep -n` for `[fF]ileDAO...\.(Create|Insert|CreateFolder|UpdateByID|InitDatasetDocs|addFileFromKB|newAFileFromDataset)\(`, plus `"parent_id"` writes and `entity.File{` constructors (HEAD and tag, non-test, excluding internal/engine and internal/forkquery).

| tag file:line | enclosing func (tag) | NEW? | commit (sha subject) | only-called-from-wrapper? (callers at tag) |
|---|---|---|---|---|
| internal/service/file/file_folder.go:177 | initDatasetDocs (176) | no: HEAD :208 same func, same call `InitDatasetDocs(ctx, dao.DB, ...)` | — | caller: initDatasetDocs has file-service callers (not traced) |
| internal/service/file/file_folder.go:198 | initSkillsFolder (183) | YES (HEAD initSkillsFolder has no UpdateByID with parent_id). Base-present at db1cd5929 file_folder.go:225 | none in range (`-S '"parent_id": keepID'` returns nothing; base-present) | caller: file_folder.go:93 in listFiles (74). No wrapper at tag |
| internal/service/file/file_folder.go:221 | initSkillsFolder (183) | no: HEAD :243 same func, same call `Insert(ctx, dao.DB, folder)` | — | — |
| internal/service/file/file_folder.go:421 | createFolderRecursive (415) | YES-by-text (HEAD :427 same func, uses `tx`) | a4b05638c fix: align agent and file permissions (#22855) (`-S 'CreateFolder(ctx, dao.DB, parentFolder.ID'`) | callers at tag: file_folder.go:426 (self-recursion), file_upload.go:104 (UploadFile, 26) |
| internal/service/file/file_folder.go:497 | CreateFolder (438) | YES-by-text (HEAD :513 same func, uses `tx`) | a4b05638c (`-S 'CreateFolder(ctx, dao.DB, parentID, tenantID, userID, name'`) | public method (handler callers not traced) |
| internal/service/file/file_folder.go:647 | MoveFiles (510) | no: HEAD :667 same func, same name-only UpdateByID | — | — |
| internal/service/file/file_folder.go:760 | moveEntryRecursive (735; new func, absent at HEAD) | YES (new func; HEAD moveIntoFolder :705 has no CreateFolder here) | a4b05638c (`-S 'moveEntryRecursive('`; `-S 'CreateFolder(ctx, dao.DB, destFolder.ID'` returns nothing, so the call text is INFERRED to come with the function) | callers at tag: file_folder.go:634 in MoveFiles (510), and self-recursion at :772 |
| internal/service/file/file_folder.go:813 | moveEntryRecursive (735) | YES (HEAD :830 is `UpdateByID(ctx, tx, row.ID, updates)` in moveIntoFolder) | none in range (`-S 'UpdateByID(ctx, dao.DB, sourceFile.ID, updates)'` returns nothing; function attributed to a4b05638c) | as above |
| internal/service/file/file_folder.go:804 | moveEntryRecursive (735) | YES-by-text (`updates["parent_id"] = destFolder.ID`; HEAD :803 in moveIntoFolder is `dest.ID`). Base-present at db1cd5929 file_folder.go:809 | none in range (base-present) | as above |
| internal/service/file/file_upload.go:161 | UploadFile (26) | YES-by-text (HEAD :174 same func, uses `tx`: `Insert(ctx, tx, fileRecord)`) | a4b05638c (`-S 'Insert(ctx, dao.DB, fileRecord)'`) | caller: handler/file.go:271 |
| internal/service/skill_space.go:162 | CreateSpace (175) | no: HEAD :162 same func, same call | — | — |
| internal/service/skill_space.go:303 | CreateSpace (175) | no: HEAD :330 same func, same call `Create(ctx, tx, folder)` | — | — |
| internal/service/skill_space.go:442 | UpdateSpace (387) | no: HEAD :480 same func, same name-only update | — | — |
| internal/service/document/document_upload.go:327 | addFileFromKB (289) | YES-by-text (HEAD :349 same func uses `tx`: `Create(ctx, tx, file)`) | none found in range (`-S 'fileDAO.Create(ctx, dao.DB, file)'` returns nothing) | callers at tag: document_upload.go:118, :189, :405; sync_document.go:180, :328 |
| internal/service/document/document_upload.go:296-298 | addFileFromKB (289) | YES (direct GORM `Updates({"user_id", "parent_id": kbFolderID})` on dao.DB; HEAD addFileFromKB :337 has no parent_id update) | a4b05638c (`-S '"parent_id": kbFolderID'`) | as above |
| internal/service/document/document_dataset_update.go:744 | renameDocumentRow (737; new func, absent at HEAD) | YES (new func; name-only UpdateByID; HEAD applyDocumentRename :948 has the same call) | 4572889e8 feat(ee-sync): dataset versioning (#22520) (`-S 'func (s *DocumentService) renameDocumentRow'`) | callers at tag: document_dataset_update.go:668 (updateDocumentNameOnly, 660), :731 (RenameDocumentForRestore, 697) |
| internal/service/document/sync_document.go:341 | updateSyncDocumentFile (316) | no: HEAD :469 same func, same `UpdateByID(ctx, dao.DB, ...)` form. Map keys NOT compared | — | — |
| internal/dao/file.go:529 | reparentAndDeleteFolder (525; HEAD has no such func) | YES by HEAD rule (HEAD moved the `Update("parent_id", keepID)` into mergeDuplicateFoldersTx at HEAD internal/dao/file_object.go:303, :327). Base-present at db1cd5929 file.go:514 | none in range (base-present) | callers at tag: dao/file.go:576 in InitDatasetDocs (551) |
| internal/dao/file.go:648 | newAFileFromDataset (626) | no: HEAD :593 same func has the same `&entity.File{` constructor; the write statement text is not compared | — | callers at tag: InitDatasetDocs (551) at :591, :603 |
| internal/dao/file.go:688 | addFileFromKB (667) (dao method) | YES (direct `Updates({"user_id", "parent_id": datasetFolderID})`; HEAD dao addFileFromKB :612 has no parent_id update) | a4b05638c (`-S '"parent_id": datasetFolderID'`) | callers at tag: dao/file.go:615 in InitDatasetDocs (551) |
| internal/dao/file.go:706 | addFileFromKB (667) | no: HEAD dao addFileFromKB :636 has the `&entity.File{` constructor; write statement not compared | — | as above |

Also at tag (not in the FileDAO set): internal/service/document/document_upload.go:245-259 (`Updates` and `Update("user_id")` on File rows in ensureKBFolder/newAFileFromKB) and internal/service/file/file_folder.go:804 is covered above. Base-present pattern: `"parent_id": keepID` and `reparentAndDeleteFolder` both exist at db1cd5929.

Family 5 summary: 21 tag rows listed. NEW (HEAD rule) = 12 rows: file_folder:198, :421, :497, :760, :813, :804, file_upload:161, document_upload:327, document_upload:296-298, document_dataset_update:744, dao/file.go:529, dao/file.go:688. Distinct in-range commits: a4b05638c (most new FileDAO writes and parent_id updates), 4572889e8 (renameDocumentRow). Base-present: file_folder:198, :804, dao/file.go:529. No in-range commit found for file_folder:813 and document_upload:327 (UNSETTLED for commit; both have function-level attribution only). Not verified: keys of the sync_document.go:341 map; statement text of dao/file.go:648 and :706.

---

## Overall

Every family's wrapper is absent at the tag: L6 (metadata_lock.go, WithDocumentMetadataLock), L44 (dao/file_object.go, ReleaseFileObject), L24 (leaseForkRun), L30 (internal/forkprofile, ErrForkRetrieval, guardFork), L48 (dao/file_object.go, LockParentFolder). Route-arounds are therefore counted against the HEAD wrapper rule, and the upstream range also contains base-present code that the lab HEAD has changed.
