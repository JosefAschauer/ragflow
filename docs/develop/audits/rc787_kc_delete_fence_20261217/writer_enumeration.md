# knowledge_compile: persistent writes reachable from processClaim / processBatch (revision 2)

Repo: /home/jo/rf/ragflow_go (read-only enumeration). Paths are under internal/ingestion/knowledge_compile/ unless stated.

## Method
- codegraph callees/callers for processClaim, processBatch and each direct helper; codegraph callers for each writer and store method.
- Read in full: processClaim (consumer.go:287-401), processBatch (707-1415), withWriteLock and the progress/claim helpers (consumer.go:404-450), removeNavLocked/upsertNavLocked (2116-2150), deleteMissingScopedWikiPages (1613-1675), commitWikiContributions and prepareWikiContributionDiff (wiki_contribution.go:416-640), wiki_page_version_batch.go, artifact_version.go, scheduler.go write methods (Ack 618, SetError 701, UpdateProgress 749, CancelInflight 784, ReleaseClaim 864, TouchClaim 889, WithDatasetLock 473), dataset_log.go (160-300), pool.go runCompilerJobs (94-125).
- Read the on-path writer.go bodies: DeleteMergedWikiPages 169-188, removeMergedWikiLinksToPages 194-280, WriteMerged 388-519, WriteMergedStructure 695-860, mergeExistingStructureBuckets 863-, StripMergedSources/StripStructureSources/stripSources 1344-1500, DeleteStructureForDocs 1032-1154, ProjectWikiGraph 1734-1775, insertWikiGraphChunks 2345-2373.
- Read the router and compile-store path (internal/engine/fork_qdrant_router.go 93-200; internal/engine/compile_store.go; qdrant chunkstore.go 130-215, 338-390) and the nav write bodies (internal/service/nlp/datasetnav.go 938-1868, by awk on DeleteChunks/UpdateChunks/InsertChunks/go-func).
- Whole-repo grep for WriteMerged, recordWikiPageCommits, RecordPageEdit, and every Set*Recorder / SetArtifactHeadVersion installer.
- Caveat: codegraph callers are one hop, so "not reachable" verdicts for wiki_map / wiki_dirty / restore / publish paths rest on the processBatch callee list plus the entry points of those writers (Part C).

## Verdicts
- FENCED: inside a withWriteLock fn (lock, then token compare, consumer.go:443-450).
- TOKEN: scheduler write whose WHERE or in-tx compare includes claim_token.
- UNFENCED: neither (includes writes that run before the token compare).
- ROW-REFUSED: refused once the KB row is gone. Only the engine collection-create path is row-gated (note N1); no write in this path is ROW-REFUSED on its own.
- "live" = active in this tree's build; "inert" = the recorder is nil in the community (!ee) build (stub.go, wiki_page_version.go).

## Part A. Writes on the processClaim and processBatch path

| # | site (file:line of the write) | path from processClaim / processBatch | write kind | verdict | evidence |
|---|---|---|---|---|---|
| 1 | dataset_log.go:216 FirstOrCreate pipeline_operation_log; dataset_log.go:286 ingestion_task_log Create | processClaim:299 → startDatasetCompileLog dataset_log.go:188 | MySQL insert | UNFENCED | runs before the heartbeat and processBatch; only guard is claimToken=="" (dataset_log.go:167) |
| 2 | scheduler.go:895 Update claim_expires_at WHERE dataset_id AND claim_token | processClaim:318 heartbeat → TouchClaim scheduler.go:889 | MySQL update | TOKEN | WHERE claim_token = ? (scheduler.go:894); RowsAffected 0 means not alive (scheduler.go:900-905) |
| 3 | scheduler.go:637-638 Delete inflight rows; scheduler.go:675 Save row | processClaim:353 → Ack scheduler.go:618 | MySQL delete/save | TOKEN | `row.ClaimToken != token` → ErrClaimTokenMismatch, scheduler.go:629-630, inside the tx |
| 4 | dataset_log.go:271 Updates pipeline_operation_log; dataset_log.go:286 task log Create | processClaim:354 (after successful Ack) → finishDatasetCompileLog dataset_log.go:248 | MySQL update/insert | UNFENCED | no token check; runs after Ack |
| 5 | scheduler.go:885 tx.Save(row) (claim fields cleared, attempts decremented) | processClaim:372 (exitShutdown) → releaseClaim consumer.go:272 → ReleaseClaim scheduler.go:864 | MySQL save | TOKEN | `row.ClaimToken != token` → no-op, scheduler.go:875 |
| 5b | (as 5) | consumer.go:295 (rebuild pause) → releaseClaim | MySQL save | TOKEN | same ReleaseClaim check, scheduler.go:875 |
| 6 | dataset_log.go:271/286 | processClaim:374 (exitShutdown, detached ctx) finishDatasetCompileLog STOPPED | MySQL | UNFENCED | — |
| 7 | dataset_log.go:271/286 | processClaim:382 (exitLostHeartbeat) finishDatasetCompileLog STOPPED, WithoutCancel ctx | MySQL | UNFENCED | this is the write a superseded claim makes when the heartbeat fails first (Part D3) |
| 8 | scheduler.go:708 Update error_msg WHERE claim_token | processClaim:394 (exitBatchError) → recordClaimFailure consumer.go:406 → SetError scheduler.go:701 | MySQL update | TOKEN | WHERE claim_token = ? (scheduler.go:707) |
| 9 | dataset_log.go:271/286 | recordClaimFailure consumer.go:411 FAILED | MySQL | UNFENCED | — |
| 10 | as 8 and 9 | processClaim:398 (exitAckFailed) | MySQL | TOKEN + UNFENCED | — |
| 11 | scheduler.go:771 tx.Save(progress row) | reportProgress consumer.go:417 → UpdateProgress scheduler.go:749. Call sites in processBatch: 717, 887, 899, 909, 913, 998, 1020, 1055, 1084, 1095, 1129, 1259, 1315, 1357, 1388, 1413 | MySQL save | TOKEN | `row.ClaimToken != token` → return nil, scheduler.go:765 |
| 12 | dataset_log.go:271/286 via updateDatasetCompileLog dataset_log.go:232 | same reportProgress sites as row 11 | MySQL update/insert | UNFENCED | recordDatasetCompileLogEvent dataset_log.go:262; no token check, only claimToken=="" (dataset_log.go:233) |
| 13 | wiki_page_version_batch.go:168 artifactVersionRecorder (DatasetVersion rows), 176 artifactRemovalRecorder, 156 writeArtifactRegenVersion → artifactRegenVersionRecorder (wiki_page_version.go:272), 162/244 artifactAnchorVersion | processBatch:713 deferred flushArtifactVersion → flush wiki_page_version_batch.go:126 | versions and tombstones (DB) | UNFENCED, **inert in this tree** | ctx = context.WithoutCancel (wiki_page_version_batch.go:140), 30 s timeout, runs after every fence. No non-test caller of SetArtifactVersionRecorder, SetArtifactRemovalRecorder, SetArtifactHeadVersion or SetArtifactRegenVersionRecorder exists anywhere in /home/jo/rf/ragflow_go (definitions and docs only). Live only in a build that installs them (INFERRED) |
| 14 | writer.go:1460 UpdateChunks (source rewrite); writer.go:1491 DeleteChunks (emptied rows) | processBatch:945 StripMergedSources writer.go:1345 → stripSources writer.go:1381. The UpdateChunks runs in runCompilerJobs (writer.go:1482) | doc-engine update/delete | FENCED | enclosing withWriteLock consumer.go:944 (fn at 945). See Part B on pool jobs outliving the lock |
| 14b | writer.go:1489 RecordRemovals (page history) | as 14 | page history | FENCED, **inert** (recorder nil in !ee, stub.go) | — |
| 15 | as 14 | processBatch:956 StripStructureSources writer.go:1355 → stripSources | as 14 | FENCED | withWriteLock consumer.go:955 |
| 16 | writer.go:1101 DeleteChunks (ghosts), writer.go:1148 DeleteChunks (kg_build_meta marker) | processBatch:972 DeleteStructureForDocs writer.go:1032 | doc-engine delete | FENCED | withWriteLock consumer.go:971 |
| 17 | nav RemoveDoc: datasetnav.go:1868 → deleteNavDoc datasetnav.go:1856 DeleteChunks; cleanupEmptyCluster datasetnav.go:1273 DeleteChunks; removeDocFromCluster | processBatch:980 and 1057 → removeNavLocked consumer.go:2134 → fn consumer.go:2142 → ns.RemoveDoc (NavService impl internal/service/nlp/datasetnav.go:1868) | nav index DeleteChunks/UpdateChunks | FENCED | withWriteLock consumer.go:2142. Synchronous: no `go func` in datasetnav.go 938-1868 |
| 18 | wiki_contribution.go:185 InsertChunks (contribution Put); wiki_contribution.go:245 DeleteChunks (contribution Delete) | processBatch:989-990 and 1398-1399 → commitWikiContributions wiki_contribution.go:622 (Put at 630, Delete at 625 and 635) | doc-engine insert/delete | FENCED | withWriteLock consumer.go:989 and 1398. Not on path: 203 PutMany and 253 ClearDataset (RebuildDataset only, consumer.go:518) |
| 19 | nav UpsertDoc: datasetnav.go:1019 UpdateChunks; 1093, 1147, 1172 InsertChunks; split at 1464/1489/1546; mergeClusterDescription 1663; appendDocToCluster 1809; deleteNavDoc 1856 | processBatch:1066 → upsertNavLocked consumer.go:2116 → fn consumer.go:2117 → ns.UpsertDoc (datasetnav.go:938) | nav index insert/update/delete | FENCED | withWriteLock consumer.go:2117. Synchronous |
| 20 | writer.go:843 InsertChunks (structure rows); writer.go:851 DeleteChunks (superseded re-keyed ids) | processBatch:1075-1076 withWriteLock → mergeStructureDataset consumer.go:1882 → WriteMergedStructure consumer.go:1989 → writer.go:695. The InsertChunks runs in runCompilerJobs (writer.go:847) | doc-engine insert/delete | FENCED | withWriteLock consumer.go:1075. mergeExistingStructureBuckets (writer.go:863) is a Search only (writer.go:877) |
| 21 | writer.go:184 DeleteChunks (scoped page delete); writer.go:182 RecordRemovals (inert) | processBatch:1371 (inside withWriteLock consumer.go:1358); processBatch:1120 → deleteMissingScopedWikiPages consumer.go:1613 → fn consumer.go:1662 → DeleteMergedWikiPages writer.go:169 | doc-engine delete | FENCED | withWriteLock consumer.go:1358 (for 1371) and consumer.go:1660 (for 1662) |
| 22 | writer.go:272 UpdateChunks (link cleanup on surviving pages) | consumer.go:1670 → removeMergedWikiLinksToPages writer.go:194 | doc-engine update | FENCED | withWriteLock consumer.go:1660. Synchronous loop; errors propagate |
| 23 | writer.go:498 InsertChunks (merged rows, runCompilerJobs writer.go:502); writer.go:506 RecordGenerated (inert); writer.go:509 → recordWikiPageCommits writer.go:609 → writer.go:624 commitService.RecordPageEdit (LIVE) | processBatch:1359 WriteMerged writer.go:388 | doc-engine insert; file commit DB | FENCED | withWriteLock consumer.go:1358. commitService is always set (consumer.go:117, service.go:89), so the page-commit write is live |
| 24 | writer.go:2085 DeleteChunks (dropWikiGraph); writer.go:2362 InsertChunks (insertWikiGraphChunks, runCompilerJobs writer.go:2366) | processBatch:1390 ProjectWikiGraph writer.go:1734 → dropWikiGraph writer.go:2073 and insertWikiGraphChunks writer.go:2345 | doc-engine delete/insert | FENCED | withWriteLock consumer.go:1389 |
| 25 | scheduler.go:484 FirstOrCreate(&row) on KnowledgeCompileDataset (table from TableName()) | every withWriteLock → WithDatasetLock scheduler.go:473 (tx with FOR UPDATE, scheduler.go:478-486) | MySQL insert-if-missing | UNFENCED | the insert runs before the token compare at consumer.go:445. An absent row is created with claim_token "" and the call then returns errClaimSuperseded. Writes inside the lock are FENCED (Part D3 and E) |
| 26 | (none) | processBatch:1001 defaultDeduperFactory service.go:135 → kccommon.ResolveDeps → resolver internal/ingestion/task/knowledge_compiler_wiring.go:857 | none found | NO WRITE | the resolver body builds clients, reads model config (ResolveDefaultInfo, ResolveInfo), and constructs the map store (no call). Not traced into the constructor |
| 27 | (none) | LLM and embedding steps: Dedup consumer.go:1137 (dedup.go:87), DecideBatch consumer.go:1336 (dedup.go:170), RouteTopic consumer.go:1287, rewriteMergedWikiPages consumer.go:1543 (via consumer.go:1474 and consumer.go:1454), refreshWikiProductVectors Encode consumer.go:1710 → kcEmbedder.Encode (knowledge_compiler_wiring.go:1071) → dao.InvokeWithGroupFailover | none (community build) | NO WRITE (community) | Encode and Chat have no DB write except through dao.InvokeWithGroupFailover → MarkGroupMemberInactive, whose community stub is a no-op (internal/dao/model_group_failover_stub.go:33). Token usage goes to an in-memory sink (internal/tokenizer/usage.go:211). dedup.go has no DB or engine call. dedup.go:89 `x.group.Add` not traced (job-pool submission by name, INFERRED). ee build not in tree (U6) |
| 28 | (reads only) | prepareWikiContributionDiff wiki_contribution.go:416 (contributions.Get 465, LoadDocProductsByDocs 441, LoadMergedWikiPages 482); selectWikiPagesForMerge 539 (GetMany 567, documentStatuses 580); documentStatuses consumer.go:688; SearchSimilar consumer.go:1221; reader.go:94 SELECT | — | NO WRITE | read-only (engine Search, gorm Pluck) |
| 29 | (in memory) | mergeTopicProducts, prepareTopicProduct, buildTopicPagesByKey, navInputFromProducts, mergeWikiProductsBySlug grouping | — | NO WRITE | — |

Note N1 (ROW-REFUSED). The KC compile writer engine is engine.CompileStore(...) (knowledge_compiler_wiring.go:89, ingestion_service.go:577), which returns compileStoreView (internal/engine/compile_store.go:39-). compileStoreView sends every dataset chunk verb straight to the upstream ChunkStore (`v.r.store`), bypassing the router's profile predicate. ChunkStore.admit (internal/engine/qdrant/chunkstore.go:189-193) runs at chunkstore.go:146 and 155 and gates only collection create or recreate. The ensureStore call on the first InsertChunks into a missing collection and CreateChunkStore reach it. InsertChunks into an existing collection (chunkstore.go:338 onward) has no admit call. Router.admitCreate (fork_qdrant_router.go:131-141) checks the knowledgebase row. So the only ROW-REFUSED case is a KC write that must create the compile collection; the FENCED writes above are ROW-REFUSED only in that case. Other engines were not checked (U4). The wiki_contribution store's engine (its `s.engine`) is not traced to CompileStore (U8), so the ROW-REFUSED reach for row 18 is unconfirmed.

## Part B. Pool jobs can outlive their fenced section
runCompilerJobs (pool.go:94-125) submits each job with ctx and waits with f.Wait(ctx). When ctx is done, Wait returns an error, the loop records it, and the function returns without awaiting jobs that were already submitted. Fenced sites that use it: WriteMerged (writer.go:502), stripSources (writer.go:1482), WriteMergedStructure (writer.go:847), insertWikiGraphChunks (writer.go:2366). So a FENCED engine write can still run after withWriteLock's fn has returned and the lock tx has ended. Whether the write then fails depends on the engine honouring the cancelled ctx (INFERRED; not tested here).

## Part C. Writers NOT reachable from processBatch / processClaim
- wiki_map_store.go:94 PutWikiMapActiveState, 152 ensureInfinityChunkStore, 236 PutWikiMapVersions: reached from knowledge_compiler_wiring.go:742, task/fork_compile_run.go:189, and wiki_map_cache.go:42-152 (runVersionedMap, called by the wiki pipeline run, wiki.go:378). Not in processBatch's callee list.
- wiki_dirty.go:117-157 markWikiDocumentDirty and 212 claimWikiDirty: called by MarkWikiDocumentDirty (wiki_dirty.go:84), chunk.go:2362, wiki_refresh.go:284, and runWikiDirtyWorker. Not from processBatch.
- restore_state.go:128/135 RebuildWikiContributionBaselines; restore_lease.go:102-178 BeginRestoreLease/EndRestoreLease: restore paths.
- event.go:122/135 PublishCompleted/PublishDeleted; scheduler.go:344/360 Publish/publishEntry; scheduler.go:970 notify (NATS publish): producer paths (document service, EnqueueTx, RetryFailed). Not in the processBatch chain.
- consumer.go:512-518 DeleteMergedForVariant, DropWikiGraph and ClearDataset; consumer.go:546 rs.Publish; writer.go:1964-2058 DeleteMerged and DeleteMergedForVariant: RebuildDataset only.

## Part D. Answers

(1) WriteMerged and recordWikiPageCommits callers in non-test code
- WriteMerged: the only non-test caller is consumer.go:1359 (whole-repo grep). The interface is writer.go:45 and the implementation writer.go:388.
- recordWikiPageCommits: only writer.go:509 (inside WriteMerged). It is reached from the compile path only through WriteMerged.
- RecordPageEdit has a second non-test caller, internal/handler/dataset_artifact.go:300 (a user page-edit path, outside the compile path).

(2) Does an UNFENCED write run after a fenced section in the same batch?
Yes.
- a. reportProgress runs after the fenced sections at 944-972, 989-997, 1066-1083, 1358-1378, 1389-1397 and 1398-1406. Its dataset-log half (row 12) is UNFENCED. The progress half (row 11) is TOKEN. The sites after the first fence are consumer.go:998, 1020, 1055, 1084, 1095, 1129, 1259, 1315, 1357, 1388 and 1413.
- b. The deferred flush (row 13) runs after every fence, under WithoutCancel. It is inert in this tree.
- c. After processBatch returns, processClaim issues the unfenced finish-log writes (rows 4, 6, 7, 9, 10).
- d. After a token change (CancelInflight), processBatch keeps running its unfenced steps until its next fence. processClaim waits on `<-done` in both the ctx.Done branch (consumer.go:339-341) and the hbFailed branch (consumer.go:342-345). So the unfenced dataset-log writes and LLM steps continue after supersession.
- The fence checks the claim token, not ctx. WithDatasetLock uses gorm WithContext (scheduler.go:479) and engine calls take ctx, so a cancelled ctx makes a fenced write fail only where the call honours it (INFERRED; not tested).

(3) What processClaim does on exitSuperseded
- classifyExit (consumer.go:243-260) checks in this order: ctx error (exitShutdown), heartbeatLost (exitLostHeartbeat), errClaimSuperseded (exitSuperseded), other batch error, ack error, else exitAck.
- exitSuperseded: consumer.go:386-387 is an empty case. It writes nothing. It is reached only when ctx is live and the heartbeat has not failed, which is when a fence trips before TouchClaim fails.
- A rewrite's CancelInflight (scheduler.go:784-811) clears claim_token. The next TouchClaim (scheduler.go:895 WHERE claim_token = ?) then matches 0 rows, returns false, and the heartbeat goroutine closes hbFailed (consumer.go:318-325). So the usual exit is exitLostHeartbeat, which writes STOPPED to the dataset log (consumer.go:382, row 7, UNFENCED). exitSuperseded is the exit only when a fence returns errClaimSuperseded before the heartbeat fails.
- Either way, no processClaim write is fenced. The processBatch flush (row 13) ran inside the batch goroutine before done closed. The claim's dataset-log rows are finished only on the lost-heartbeat path (row 7), not on exitSuperseded (U3).

## Part E. Unresolved
- U1. Nav persistence beyond the engine calls listed in rows 17 and 19 is not traced (datasetnav.go:938-1868). Fenced either way.
- U2. FileCommitService.RecordPageEdit internals (internal/service/file/file_commit.go:867) not traced. FENCED via consumer.go:1358.
- U3. Who finalises the dataset compile log for a superseded claim with exitSuperseded is not traced. The rows stay RUNNING unless another path closes them.
- U4. Non-qdrant engines' CreateChunkStore and InsertChunks row gating not checked (only qdrant ChunkStore.admit).
- U5. The enterprise (ee) build's installers for the artifact recorders are not in this tree. The flush (row 13) is inert here and live only where installed. Prod behaviour not verified.
- U6. The ee build's dao.MarkGroupMemberInactive and any usage persistence are not in this tree (community stub only, model_group_failover_stub.go:33).
- U7. codegraph callers are one hop. The "not reachable" verdicts in Part C rest on the processBatch callee list.
- U8. The wiki_contribution store's engine (`s.engine`, wiki_contribution.go:67) is not traced to CompileStore, so the ROW-REFUSED reach for row 18 is unconfirmed.
- U9. The heartbeat interval and c.ttl values are not read, so the timing of the TouchClaim failure (Part D3) is not measured.
