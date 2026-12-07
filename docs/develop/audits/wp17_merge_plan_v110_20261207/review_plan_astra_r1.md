# WP17 step 2 PLAN §5 (A1-A8) — astra pass r1

Reviewer: codex gpt-6-astra (profile: default). Codex 0.174.0, read-only sandbox, exit 0; raw output
/tmp/claude-1000/s/451195747235/scratchpad/astra_codex.out (final report at lines 11326-11430).
Main checkout `git status` unchanged after the run (AGENTS.md M, .codegraph/.serena untracked: as before). The wp17
worktree has no baseline to compare (trial merge in progress); Codex ran with `-s read-only`.
Re-read by the reviewer agent: A1, A3, A4, A5, A8 at the cited lines, plus A7's leaseForkRun (fork_document.go:330-342)
and tag FinalizeStoppingTask. A2 and A6 evidence is Codex-verified, not re-read. Verdict changes are marked [AGENT].
No MySQL EXPLAIN or test run was made by either reviewer.

## Impact checked (Codex, CodeGraph initialized; tag-only symbols via git show)
- DeleteDatasets, InsertDocument: dataset handler; uploads and sync insert (document -> knowledgebase -> fork snapshot).
- addFileFromKB (both), LockParentFolder: upload/sync, InitDatasetDocs; folder lock also in file upload, CreateFolder, link copy.
- ensureKBFolder, newAFileFromKB, copyDocumentToDataset: upload, sync, repair, link paths (CodeGraph callers of copyDocumentToDataset: linkDatasetFile file2document.go:410 + 3 tests).
- ensureRunIdentity, IngestionTaskDAO.Create, labdata importer writeSQL; tag insertEventOnDB (task FOR UPDATE -> log insert).
- deleteDocRecordWithCounters (tag), RebuildConnector (connector service -> DAO).
- DeleteUser, deleteDatabaseRows, lockReleasedObjects; UpdateDataset, permission checker, RemoveMember, DeleteAgent.
- leaseForkRun, executeTaskWithHeartbeat, startForkPurgeSweep; withMigrateLock, tag Migrate/withMigrationLock; Qdrant DropChunkStore, surfaceOfDataset.

## Answers

UNIT: A1 | VERDICT: GAP (pre-existing; DX adds no new cycle; R4 plan still unverified)
REASON: R1->R10 is not cycle-free against admin user delete on a non-fork dataset. Interleaving:
 (1) dataset delete D: R1 `SELECT file ... FOR UPDATE` -> X(file F, the dataset folder);
 (2) user delete U: `DELETE file2document WHERE document_id IN (...)` -> X(mapping M);
 (3) D: R2 `DELETE file2document WHERE document_id IN` -> waits X(M);
 (4) U: lockReleasedObjects `SELECT file ... WHERE id IN removedFileIDs FOR UPDATE` (F is in the set: fileIDs = files with created_by=user OR tenant_id=owned tenant) -> waits X(F). 1213; D has no retry, U has RetryLockConflicts.
 Fork-profile datasets are serialised by both paths' forkrun leases, so this is non-fork only. Same at HEAD.
 R4: locks the matching task rows and blocks task inserts for the dataset while open; real footprint depends on the access plan (EXPLAIN still pending, G2a Q7). Event writers (task -> log, no document) only queue behind R4. Rebuild vs D: no cycle (rebuild never locks F; both queue on M).
EVIDENCE: HEAD internal/service/dataset/crud.go:670 (R1), :682 (R2), :727 (R7); internal/admin/user_delete.go:293-301 (file set), :1064 (mapping delete), :1099 -> :1349 (FOR UPDATE on removed files). [AGENT] checked: no locking read or write on `file` in deleteDatabaseRows before :1064 (Locking only at :813 lockDeletedTasks, :1222, :1349, :1374; survivingFileLinks :89 takes no lock).
[AGENT] tag FinalizeStoppingTask (v1.1.0 ingestion_task_service.go:1591-1650): status transition in its own tx, then the document progress reset as a separate autocommit UpdateByID on dao.DB -> no task-then-document edge against R3->R4.
SCOPE: bug register (pre-existing), or dataset/user-delete file-vs-mapping order; keep L83's first-read placement. Run the R4 EXPLAIN before sign-off.
[AGENT] Related pre-existing inversion found while checking A5: UpdateDataset rename takes knowledgebase X (update.go:641-643) then updates the folder row (renameDatasetFolder, update.go:564), while dataset delete takes folder F at R1 and knowledgebase K at R7 (crud.go:670, :727). Same 1213 class, HEAD, register.

UNIT: A2 | VERDICT: SOUND
REASON: no production writer inserts an ingestion_task and then locks/updates a document in the same tx. Task creation commits on dao.DB before ensureRunIdentity's document-first tx; the tag's retry tx locks document before task; the lab importer writes documents (phase 1) and tasks/logs (phase 2) in separate txs; memory tasks are the `task`/memory_task tables.
EVIDENCE: internal/dao/ingestion_task.go:37; internal/service/ingestion_task_service.go:998, :1153; v1.1.0 internal/service/ingestion_task_service.go:973, :1008; internal/forkquery/labdata/importer.go:716, :757, :1054, :1256; internal/dao/memory_task.go:56 (Codex-cited; agent did not re-read all).
SCOPE: none.

UNIT: A3 | VERDICT: GAP  [AGENT: Codex said WRONG; one of its three grounds is overturned]
REASON:
 (a) VALID, the material defect: res_G3.md item 2 / hunk 8 moves the per-dataset Qdrant `DropChunkStore` to CleanupUserExternal (post-commit). After the commit the fork_dataset_profile row is gone, so forkQdrantRouter.surfaceOfDataset returns surfaceUpstream and the drop goes to the upstream store, not the bounded engine. The bounded drop (qdrant/docengine.go:633-639) deletes every point with `kb_id = dataset` from the tenant text collection; the pre-stage forkGuard.Purge() removes per-document output only, so what is lost is the kb_id sweep for points the per-document purge does not reach (orphan or dataset-level points; not enumerated). Lab pin TestDeleteUserDropsBeforeTheProfileRowGoes (R8) requires the drop while the profile row exists and breaks either way. HEAD drop sites: user_delete.go:483 (pre-commit), :599 (post-commit upstream store), :630. This is exactly DX-u's flip condition ("U1 finds such a pin"), though for a fork-profile drop rather than non-fork data.
 (b) Codex: TestDeleteUserKeepsUserWhenDatasetBucketRemovalFails (user_delete_test.go:309) is a non-fork pin requiring pre-commit bucket removal, so DX-u's flip condition is met. [AGENT judgment, overturning]: it is an upstream test, present at merge base db1cd5929 (added by 109dcdb0c, upstream author), and `git diff db1cd5929 HEAD -- internal/admin/user_delete_test.go` has no hunk in its body, so the lab never changed it; upstream inverted the contract itself in deb00e3c6 (tag ...CommitsWhenBucketRemovalFails). L23's "return engine delete errors so a failed delete is retryable" names the dataset and connector helpers only (go_lab_rebase_prompt.md:1268-1270), not user delete. Not a lab pin.
 (c) Lease window: correct for the CE caller (leases held from guard through the row tx, purge-to-row-deletion covered; RetryLockConflicts retries only the tx with a fresh result). Post-commit failures have no durable replay (a repeat delete answers "user not found") — that is the tag's accepted contract for non-fork external data; the fork data is purged pre-commit, so nothing fork-owned becomes unrecoverable except via (a).
EVIDENCE: internal/admin/user_delete_router_order_test.go:34-56; internal/engine/fork_qdrant_router.go:100-113, :197-205; res_G3.md "Ordering resolution" item 2 and hunk 8 row; git grep at db1cd5929 for the bucket test.
SCOPE: move the per-dataset Qdrant DropChunkStore for fork-profile datasets (owned and other-tenant) into the fork pre-stage (before db.Transaction), or have CleanupUserExternal route by a profile snapshot taken before the tx; keep the upstream-store drop post-commit. Re-target the R8 pin.

UNIT: A4 | VERDICT: GAP (fix confirmed)
REASON: the inversion is real for non-fork documents (no shared lease). Interleaving:
 (1) doc delete T: `DELETE document WHERE id=d` -> X(doc d); (2) RebuildConnector R: `DELETE file2document WHERE document_id IN (d)` -> X(M);
 (3) T: counters UPDATE knowledgebase, then `DELETE file2document WHERE document_id=d` -> waits X(M);
 (4) R: `SELECT document ... FOR UPDATE` -> waits X(doc d). 1213.
 Moving the mapping DELETE directly after the mapping read gives f2d -> document -> knowledgebase -> fork config, matching RebuildConnector, dataset delete (R2 before R3) and user delete (user_delete.go:1064 before :1070); no new inversion found.
EVIDENCE: v1.1.0 internal/service/document/document_crud.go:606-660 (delete :618, mappings :643); HEAD internal/dao/connector.go:332 (f2d delete), :352-355 (document FOR UPDATE).
SCOPE: deleteDocRecordWithCounters dropMappings branch only (+ a focused order pin); keep mapping atomicity and RowsAffected-guarded counters.

UNIT: A5 | VERDICT: GAP
REASON: tx { LockParentFolder -> UPDATE file } is enough for the mapped branch (the UPDATE takes X on the File row; no extra FOR UPDATE needed). The new knowledgebase -> folder edge in the tag's newAFileFromKB is reachable against dataset delete without any fork run:
 (1) dataset delete D: R1 X(folder F); (2) ensureKBFolder E: `SELECT knowledgebase ... FOR UPDATE` X(K);
 (3) E: owner normalisation `UPDATE file SET user_id=? WHERE id=F` -> waits on D; (4) D: R7 `DELETE knowledgebase WHERE id=K` -> waits on E. 1213.
 Only when the folder needs re-owning (tag skips the update when it matches, so "skip when matching" is already there and is not the fix). The proposed cycle against an L53 link copy is SUSPECTED only: copy runs ensureKBFolder (and its normalisation) to commit before its own tx locks F. [AGENT] Same shape as the pre-existing rename-vs-delete inversion noted under A1 (rename: knowledgebase X at update.go:641-643, then `UPDATE file SET name` at :587). L18's Gate F order does not rank `file`/`file2document` against `knowledgebase` (go_lab_rebase_prompt.md:902-915), and L83 (:4184) fixes only dataset delete's own order (folder rows first); so knowledgebase-then-folder is not a ruled order. The link copy's comment (document_upload.go:189-196) shows the existing answer to this class is RetryLockConflicts on the copy side; dataset delete and ensureKBFolder have none.
EVIDENCE: v1.1.0 internal/service/document/document_upload.go:202-228 (kb FOR UPDATE), :245-262 (conditional folder UPDATEs); HEAD internal/service/document/document_upload.go:150, :197-210; internal/service/dataset/crud.go:670, :727.
SCOPE: ensureKBFolder/newAFileFromKB transaction boundary (e.g. do the re-own in its own tx after the knowledgebase tx commits, under LockParentFolder, re-validating the owner), or RetryLockConflicts around ensureKBFolder; both addFileFromKB mapped branches get tx { LockParentFolder -> update }.

UNIT: A6 | VERDICT: SOUND
REASON: no lab writer was found that relies on the locking checker's row locks inside UpdateDataset; membership (RemoveMember) and canvas (DeleteAgent) writers are inherited paths with no fork invariant tied to UpdateDataset. The kept knowledgebase locking read covers the fork's dataset serialisation. The change in revocation-vs-check serialisation is the adopted upstream access model (D8).
EVIDENCE: HEAD internal/service/dataset/update.go:201, :221, :641-654 (NewLockingDatabaseChecker sites); internal/permission/database_source.go:46, :937; internal/service/tenant.go:424, :462; internal/service/agent.go:1435; v1.1.0 internal/service/dataset/update.go:226, :246.
SCOPE: keep P-M5; no change.

UNIT: A7 | VERDICT: SOUND
REASON: lease-before-finalize closes the recoverStoppingTasks bypass; the sweep re-drive covers a crashed holder's 5-min lease; FinalizeStoppingTask re-reads status rather than trusting the scan; a busy lease leaves STOPPING (the single cancel signal after 03c422f7a) for the live worker. leaseForkRun(taskRootCtx) with the attempt ctx derived from the lease ctx keeps queue metadata and lease-loss cancel. Keep HEAD's LeaseLost handling and the tag's abandoned-broker-lease Nacks; they are separate mechanisms.
[AGENT] note: HEAD leaseForkRun returns e.ctx on the non-fork and nil-DB branches too (fork_document.go:331-339); DL must swap all three returns to taskRootCtx, or non-fork runs lose the queue/attempt values.
EVIDENCE: internal/ingestion/service/fork_document.go:330, :361; internal/ingestion/forkrun/lease.go:43, :60; internal/ingestion/service/ingestion_service.go:922, :954; v1.1.0 internal/ingestion/service/ingestion_service.go:546, :652, :692, :887, :1570; v1.1.0 internal/service/ingestion_task_service.go:1591.
SCOPE: lease-parent plumbing, startup + periodic STOPPING recovery, existing lease-loss/redelivery pins. Does not settle RC-494's SCHEDULED/RUNNING exhaustion.

UNIT: A8 | VERDICT: GAP
REASON: a literal port of the watcher does not cancel the migration. HEAD cancels via the handle: `fn(db.WithContext(fnCtx))`. The tag's Migrate captures the caller's ctx and passes it to migrate(ctx, locked, ...), whose readVersion, baseline(ctx, db) and step.apply(ctx, db) call db.WithContext(ctx), replacing any watched context on the handle; steps keep running after loss. Also (pre-existing, same at HEAD): cancel-on-loss is not strict exclusion; another migrator can GET_LOCK within the 2 s check interval while statements in flight on pool connections finish.
EVIDENCE: HEAD internal/dao/migration.go:1383-1404; v1.1.0 internal/migration/runner.go:71-80 (Migrate passes ctx), :82-118 (migrate uses ctx per step); v1.1.0 internal/migration/lock.go:51-69 (`run(db)`).
SCOPE: in withMigrationLock derive the watched ctx and hand it to run (signature change to `run(ctx, db)`), so Migrate's migrate, the baseline, numbered steps, the lab hook (G1-a) and recordVersion all see it; pin that a lost lock stops the next step (not only that the ctx is cancelled). Keep the runbook's single-migrator rule for the residual window.

## Verdict for §5: SHIP WITH FIXES
Plan changes before the merge: A3(a) fork-profile Qdrant drop back before the row tx; A4 mapping-delete order fix accepted;
A5 re-own outside the knowledgebase tx (or retry); A8 thread the watched ctx through the tag runner.
Register (pre-existing, not merge blockers): A1 user-delete vs dataset-delete file/mapping inversion; rename vs dataset-delete knowledgebase/folder inversion; A8 residual 2 s exclusion window. Open: R4 EXPLAIN.
