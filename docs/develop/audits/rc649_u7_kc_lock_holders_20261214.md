# kc lock holders trace (branch spike/go-qdrant-rc1, worktree /home/jo/rf/ragflow_go)

Method: codegraph callers/callees/node for each symbol; Read for fn bodies; git grep (read-only) for
non-test call sites where codegraph reports 0 callers (function-value or installer seams). Grep tool unavailable.
Lock tx: mysqlScheduler.WithDatasetLock scheduler.go:388-403 (tx on s.db, FOR UPDATE on knowledge_compile_docs row, fn gets token only).
Handle notes: Consumer.db = WithStorage consumer.go:89-91 (c.db = db, writer db = db); engineWriter.db = c.db; RecordPageEdit uses package-global dao.DB (file_commit.go:914, 933). Lead's D6: same pool.

## Per-site table (fn -> MySQL statements; "engine" = DocEngine/Qdrant only)

| # | site | fn path | MySQL statements | handle | engine writes |
|---|---|---|---|---|---|
| S1 | consumer.go:944 withWriteLock | writer.StripMergedSources writer.go:1344 -> stripSources 1381 | none (versionRecorder nil in !ee; recordArtifactRemovals no-op with no recorder) | - | engine |
| S2 | consumer.go:955 | writer.StripStructureSources writer.go:1355 | none | - | engine |
| S3 | consumer.go:971 | writer.DeleteStructureForDocs writer.go:1032 | none | - | engine |
| S4 | consumer.go:989 and :1398 | commitWikiContributions wiki_contribution.go:622 -> engineWikiContributionStore.Put 180 / Delete 244 | none | - | engine (InsertChunks/DeleteChunks) |
| S5 | consumer.go:1075 | mergeStructureDataset consumer.go:1882 -> writer.WriteMergedStructure writer.go:695 -> datasetTokenizer 151 (line 712) -> datasetLanguageByID wiki_map_store.go:160 -> dao KnowledgebaseDAO.GetByID kb.go:153 | SELECT knowledgebase WHERE id=? AND status='1' (plain read, no lock clause) | w.db = c.db = dao.DB pool (writer resolveLanguage nil in WithStorage) | engine |
| S6 | consumer.go:1358 | writer.WriteMerged writer.go:388 -> recordWikiPageCommits 609 (line 509) -> FileCommitService.RecordPageEdit file_commit.go:867; plus DeleteMergedWikiPages writer.go:169 | (a) SELECT file_commit_item ORDER BY seq DESC LIMIT 1 WHERE file_id=? (dao/file_commit.go:201-209, called file_commit.go:914; plain read); (b) INSERT file_commit + INSERT file_commit_item in dao.DB.Transaction (file_commit.go:933-941); only when commitService set (WithStorage: yes) and diff non-empty | dao.DB (global; separate tx, not the lock tx) | engine; MinIO Put (file_commit.go:958) |
| S7 | consumer.go:1389 | writer.ProjectWikiGraph writer.go:1734 -> loadActiveDocumentWikiPages 1881 -> enabledDocumentIDs reader.go:88; -> projectWikiGraphRows writer.go:2189 -> datasetTokenizer (as S5); dropWikiGraph 2073; insertWikiGraphChunks 2345 | (a) SELECT id FROM document WHERE kb_id=? AND (status IS NULL OR status<>'0') (reader.go:93-96; plain read); (b) SELECT knowledgebase (as S5, via writer.go:2190) | w.db = c.db = dao.DB pool | engine |
| S8 | consumer.go:1660 | Consumer.deleteMissingScopedWikiPages consumer.go:1613 -> DeleteMergedWikiPages (as S6) and removeMergedWikiLinksToPages writer.go:194 | none (versionRecorder nil in !ee) | - | engine |
| S9 | consumer.go:2117 | upsertNavLocked consumer.go:2116 -> nav.NavService.UpsertDoc nlp/datasetnav.go:938 | none (no gorm/dao reference in datasetnav.go or nav/nav.go; only navForkGuard) | - | engine |
| S10 | consumer.go:2142 | removeNavLocked consumer.go:2134 -> nav RemoveDoc datasetnav.go:1868 -> deleteNavDoc 1830, cleanupEmptyCluster 1236, findClusterContainingDoc 1899, removeDocFromCluster 1935 | none (same file, no gorm/dao) | - | engine |
| S11 | consumer.go:506 (RebuildDataset clear, outside the 11 sites) | writer.DeleteMergedForVariant writer.go:1970 (datasetArtifactIDs/ClearIDs engine; versionRecorder RecordAllRemovals nil); writer.DropWikiGraph 1955; contributions.ClearDataset wiki_contribution.go:252 | none | - | engine |
| S12 | restore_state.go:58 and :63 (WithDatasetRewriteLock) | fn supplied by caller | NOT TRACED: WithDatasetRewriteLock has no non-test caller in this tree (git grep: only restore_lock_test.go:80,108,135) | - | - |

## Explicit answers

Q: Does any fn touch ingestion_task, knowledgebase, document, wiki_document_dirty, knowledge_compile_docs_backlog/_inflight, or dataset_version* with a locking read or write?
- ingestion_task: NO. No reference in internal/ingestion/knowledge_compile non-test code (git grep).
- knowledgebase: YES, plain SELECT, no locking clause. S5 (consumer.go:1075) and S7 (consumer.go:1389). Path: wiki_map_store.go:164 -> kb.go:153-158 (Where id AND status, First). Via writer.go:155 and writer.go:2190.
- document: YES, plain SELECT, no locking clause. S7 only: reader.go:93-96 via writer.go:1886 (enabledDocumentIDs). The other document read, consumer.go:693 (documentStatuses, Table("document") Scan), is NOT inside any fn: its callers are processBatch consumer.go:811 and selectWikiPagesForMerge wiki_contribution.go:580, the latter called at consumer.go:1045, outside every lock closure.
- wiki_document_dirty: NO. Only wiki_dirty.go:119 (markWikiDocumentDirty, FOR UPDATE) and :219 (claimWikiDirty, FOR UPDATE SKIP LOCKED). Callers are MarkWikiDocumentDirty (document path) and runWikiDirtyWorker (own goroutine). Neither is in any fn callee tree.
- knowledge_compile_docs_backlog / _inflight: NO. Only scheduler.go methods use them. No fn callee tree calls a Claimer method. The row lock on knowledge_compile_docs itself is the scheduler tx (scheduler.go:397), not a fn statement.
- dataset_version*: NO in this tree. datasetversion/stub.go:63-72 is the !ee build and returns 0 with no DB. In the ee build (not in this tree), dataset_version writes can only come from writeArtifactRegenVersion, which is reached only from the deferred flush (see below), not from inside a fn.
- Extra finding, not asked: file_commit and file_commit_item are written inside S6 (WriteMerged, consumer.go:1358) on dao.DB, a separate tx from the lock tx, with a plain read on file_commit_item first. This runs whenever commitService is set, which WithStorage does (consumer.go:89).

Q: Per site, can a call outside a batch reach writeArtifactRegenVersion while the lock is held?
- No, for every site. writeArtifactRegenVersion (wiki_page_version_batch.go:268) has callers only in flush (wiki_page_version_batch.go:156 and artifactAnchorVersion 244, which is called from flush at 162). flush is the deferred closure from withArtifactVersionBatch, deferred in processBatch (consumer.go:712-713). It runs when processBatch returns, after every withWriteLock closure has returned, so no lock tx is held by the batch then.
- The only other route to writeArtifactRegenVersion is recordArtifactPageChanges (wiki_page_version_batch.go:92-100, outside-batch branch). It has 0 callers (codegraph; git grep: no non-test use). Unreached in this tree.
- Installers: SetArtifactRegenVersionRecorder (wiki_page_version.go:69), SetArtifactVersionRecorder, SetArtifactRemovalRecorder, SetArtifactHeadVersion (artifact_version.go:60-75) have no call site in tracked code (git grep). Knowledge_compiler_wiring.go:96-101 says the build that keeps history installs them. So in this tree the recorders are nil: writeArtifactRegenVersion returns 0 at line 269-270, recordArtifact* no-op, and datasetHeadVersion (knowledge_compiler_wiring.go:107, a knowledgebase read) is never installed. INFERRED for the ee build: installed there, so the flush path would write dataset_version* from the deferred flush, after lock release.

## NOT TRACED / caveats
- S12 restore_state.go:58/63: WithDatasetRewriteLock has no non-test caller here; fn unknown. Reason: no production caller in tree.
- Edition-dependent paths not traced (ee-only, not in this tree): versionRecorder implementation (wiki_page_version.go:45; community stub.go:29 returns nil), ArtifactVersionRecorder/RemovalRecorder installs, datasetversion real implementation. Any MySQL in those would sit under S6 (WriteMerged RecordGenerated/ExistingContent), S1/S8/S11 (RecordRemovals/RecordAllRemovals) and S5/S7 via recordArtifact* only if installed.
- Nav (S9, S10): traced by grep for gorm/dao references in the nlp/nav files. Engine-only calls were not traced line by line through the engine implementation.
- Tool note: one Bash call returned an unexpected instruction to re-run a rewritten command. Not followed. Grep tool unavailable, so searches used codegraph and git grep.
