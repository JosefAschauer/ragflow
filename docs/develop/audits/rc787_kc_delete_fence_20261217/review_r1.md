# RC-787 plan review r1 (plan.md + writer_enumeration.md @ 9051110511)

Reviewer: codex gpt-6.2-sol (profile: default); findings re-verified in-model against the code.
Raw Codex output: /tmp/claude-1000/s/340748303857/scratchpad/codex_rc787_r1.out (Codex verdict REWORK).

## Impact checked (codegraph CLI, callers/impact)
- BeginRestoreLease, EndRestoreLease: 7 test callers each, no production caller (EE contract).
- claimWikiDirty: runWikiDirtyWorker + 3 tests.
- deleteDataset: DeleteDatasets + ~25 test callers. preStage: DeleteTx. deleteDatabaseRows: DeleteTx, u7e1Run, deleteRowsInTx, lock-order test.
- replaceDirtyWikiProducts: compileDirtyWikiDocument, writeForkDirtyWindow (wiki_dirty_fork.go:249/263/268), tests.
- EnqueueTx: completion, stale repair, doc status, doc delete (+tests). WithDatasetLock: worker withWriteLock, RebuildDataset, WithDatasetRewriteLock. CancelInflight: RebuildDataset, WithDatasetRewriteLock (EE).
- runVersionedMap -> PutWikiMapVersions (wiki_map_cache.go:152 -> wiki_map_store.go:220, ensure :118), reached from the dirty compiler via ResolveDeps (wiring:899-907).

## Findings

F1 UNIT U0/U1 | VERDICT defect | Medium (Codex: High)
REASON: The wiki-dirty worker's MAP-cache writes (PutWikiMapVersions, incl. ensureInfinityChunkStore collection create) run during dirtyWikiCompile, before the dirty-row fence, so §1's "revoking the token is enough for every engine/storage write" is false; the writer is absent from writer_enumeration.md (Part C lists it only as "not on processBatch").
EVIDENCE: wiring.go:201-206 (component.Invoke), :899-907 (mapStore in Deps), wiki.go:654-655 (versionedMapEnabledForRun true for any tenant+dataset, stub.go:23), wiki_map_cache.go:152, wiki_map_store.go:118-133/220; dirty fence only at wiring.go:451-473.
SCENARIO: dirty claim before the lease, MAP miss in flight; delete leases, revokes, drops the compile store (step 3); compile resumes and recreates/fills the collection while the KB row still exists.
MITIGATION FOUND: dataset route already re-drops the compile store after commit and qdrant AdmitCreate refuses creates once the KB row is gone (crud.go:876-891); user route drops pre-commit and again post-commit (user_delete.go:282-293, dropDatasetStoresAfterDelete). So on qdrant the effect is closed; on Infinity (ensureInfinityChunkStore also runs) it is not.
SCOPE: plan §1 tables (add the row, name dropCompileStoreAfterDelete + AdmitCreate as its closure, Infinity as residual) and §3 (pin: dirty compile resumes after revoke+first drop; no collection after commit).

F2 UNIT U0-U3 | VERDICT defect | Medium (Codex: High)
REASON: A dirty write whose transaction committed before the revoke still calls PublishCompleted after the dirty-row lock is released, with no re-check; publishEntry FirstOrCreate then appends under the delete lease or, if it waits on the row tx's kc FOR UPDATE, recreates the kc row with a backlog entry after the commit. §1's recreator table ("closed by U1 skip + revoke, U2 dirty-row delete") and W2 ("no publish") do not cover this interleaving.
EVIDENCE: wiring.go:473-484 (current decided in tx, publish after commit), scheduler.go:360-385 (publishEntry FirstOrCreate under FOR UPDATE).
SCENARIO: dirty tx commits -> delete lease + revoke -> publish delayed -> blocks on the row tx's kc lock -> after commit inserts a new kc row + backlog; a worker claims a dataset with no KB row and burns attempts to failed (orphan row).
SCOPE: either a guard in the publish (skip when the dataset is under a delete: lease / KB row gone, inside publishEntry's kc lock) or list it as a residual next to R1; add a W-cell pin "write committed, publish paused across revoke".

F3 UNIT U1-U3 | VERDICT defect | Medium (Codex: High)
REASON: The lease is never renewed (no TouchRestoreLease in §2.2/§2.3), so if the destructive interval exceeds RestoreLeaseTTL a fresh compile claim can write (engine, page-commit storage Put which recreates the removed bucket) before the commit-time check refuses; S10's "rows kept; repeatable" hides those writes. A dirty claim after lapse does not change the kc token, so the check passes for it (its later write is then refused because the dirty rows are gone in the dataset route, but MAP writes are F1).
EVIDENCE: restore_lease.go:76,100 (30 min, expiry computed before the lock wait), scheduler.go:508-511 (claim on lapse), wiki_dirty.go:216-219; crud.go:611 cleanupCtx 5 min bounds only the calls that take it; user route preStageExternal runs on the caller ctx (user_delete.go:181-182, 253-292) with no bound.
SCOPE: §2.2/§2.3: renew (TouchRestoreLease, treat false as ErrDatasetChanged) between destructive steps or prove a bound < TTL; S10 expected text + pin "lapse then fresh claim writes" and "lapse then dirty claim".

F4 UNIT U2/U3 | VERDICT defect | Low (Codex: High)
REASON: The new row-tx `DELETE file_commit_item WHERE commit_id IN (...)` is a range on the (commit_id,file_id) unique prefix and takes next-key locks before the kc FOR UPDATE; a worker holding kc in withWriteLock inserts its page-commit item on a separate connection (dao.DB), so the cycle is invisible to InnoDB and ends in a 50 s lock-wait timeout.
EVIDENCE: entity/file_commit.go:47-50, file_commit.go:933-941 (insert on dao.DB, separate tx), scheduler.go:478-488, consumer.go:1358.
REACH: only after the lease is lost (F3) — a valid delete token makes every fn fail before RecordPageEdit. Closing F3 closes this.
SCOPE: §2.2 note + one MySQL pin with F3; no reorder needed if F3 is fixed.

F5 UNIT U1 | VERDICT defect (pin/spec gap) | Low (Codex: Medium)
REASON: RevokeWikiDirtyClaims `UPDATE ... WHERE dataset_id=? AND state=running` is a locking range scan; it may pick the `state` index (both indexed, entity/wiki_document_dirty.go:30,49) and then lock running rows of every dataset and wait on unrelated dirty writes; via dataset_id it can meet a member-delete's PK delete of the same dirty row (user_delete.go:1231) in secondary-vs-primary order. Both are InnoDB-detectable (1213) or bounded waits, not hangs; the predicate is correct for a concurrent claim (the locking read waits for the claim's FOR UPDATE).
SCOPE: §2.1: force the dataset_id index (or FOR UPDATE PK read then PK update) and map 1205/1213 to the busy refusal; pin revoke vs member delete.

F6 UNIT U3 (and U2) | VERDICT defect | Medium (Codex: Medium)
REASON: "On a failure at dataset k, release the k-1 leases" leaks lease k when BeginDeleteLease(k) succeeds and RevokeWikiDirtyClaims(k) fails (a retried delete then gets busy for 30 min); and the lease loop sits after guardForkDocuments, but DeleteTx returns before `defer forkGuard.Release()` when preStage fails, so preStage must release the fork guard on a lease failure too.
EVIDENCE: plan §2.3; user_delete.go:181-185, 235-243 (preStage releases forkGuard only on preStageExternal failure).
SCOPE: §2.3 (register each token on acquisition; release fork guard), §2.2 (defer registered right after the take); pin "revoke fails after a successful take" on both routes. Also S11: EndRestoreLease keeps a failed row failed (restore_lease.go:193-198), so "a worker can claim again" holds only for a non-failed row with backlog — split the cell.

F7 UNIT U3 | VERDICT plan claim inaccurate; defect pre-existing | Low (Codex: High)
REASON: §2.3 says ownerCompileIDs are kc rows "whose dataset is already gone"; the query is every kc row of the owner tenant (user_delete.go:1014), read inside the row tx after the dataset snapshot, so a dataset created in between loses its kc row unleased. Pre-existing, not introduced by the plan.
SCOPE: fix the §2.3 sentence; register candidate, not in this unit.

F8 UNIT U1 | VERDICT pin gap | Low
REASON: S5 says the lease take "blocks until the write's transaction ends"; a fenced section (WriteMerged with per-page storage Put + commit inserts) can exceed innodb_lock_wait_timeout, then the take returns 1205 -> busy refusal. The cell needs that outcome.
EVIDENCE: restore_lease.go:136-137, writer.go:609-640.
SCOPE: §3 S5 expected text + pin.

## Verified clean
- Takeover via claimRow/findClaimableID: a live delete: lease (owner set, expiry future) blocks both (scheduler.go:508-511, 955-962).
- Lock order of the lease tx (kc -> inflight/backlog), publishEntry/EnqueueTx (kc -> backlog), and the row tx (… -> kc -> backlog -> inflight) are consistent; dirty reconciliation releases the dirty row before PublishCompleted (no dirty<->kc edge).
- Revoke vs an in-progress claimWikiDirty: the claim's FOR UPDATE makes the revoke's current read wait and then see running.
- withWriteLock FirstOrCreate on a missing row is rolled back with errClaimSuperseded (scheduler.go:478-488).

## Verdict
SHIP WITH FIXES (plan r1 text + pins; mechanism stands). Codex said REWORK; downgraded because F1's lab-engine effect is already closed by dropCompileStoreAfterDelete/AdmitCreate and F4 needs F3's lease lapse.
