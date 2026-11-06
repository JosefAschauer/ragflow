# VG diff review, scope A, round 1 of 2

Reviewer: codex gpt-6.1-sol (profile: default). Every finding below was checked against the code by the reviewer agent.
Tree: /home/jo/rf/ragflow_go-vg, branch feat/vg-followup a71f31d9a, range c7303d015..HEAD (scope A paths and their tests).
Raw Codex output: /tmp/ragflow-go-codex-review-vgA-r1-f675.out (report at the end, from line ~10101). Patches: /tmp/ragflow-go-review-vgA-r1-f675{,-full}.patch.
Codex left the tree unchanged (`git status --short` shows only the untracked .codegraph/ and .serena/ directories).

## Impact checked
Codex used the CodeGraph CLI (`callers`, `impact`, `node`) on PurgeDocument, BumpPurgeTokenUnderFence, ArmBuild, EndBuild, writeBuild,
MarkVisualGraphDue, BumpPurgeToken, ReadFence, Due, OpenPurges, DeleteDatasetRows, DeleteVisualGraphMarker, detachUnderMutex,
DetachDocumentOwner, scrollOwnedRows, deleteScopedIDs, WipeVisualGraph, forkPurgeCandidates, Runner.Run, SQLStore.PurgeOpen,
IngestionTaskDAO.Delete, deleteDatabaseRows, survivingCompletedDatasets, deleteDataset, updateForkDatasetPass, VisualGraphKeysChanged,
AddCounter, Raise/Lower/BumpPending, holdSplit and assertNoLabWork.
The reviewer agent ran `codegraph callers` on PurgeDocument, BumpPurgeTokenUnderFence, MarkVisualGraphDue, DeleteDatasetRows, ArmBuild,
EndBuild, DeleteVisualGraphMarker, detachUnderMutex, forkPurgeCandidates and deleteDataset.
CodeGraph does not follow interface dispatch, so `Guard.Purge` call sites were found by grep for `.Purge()`. That grep covers
user_delete.go:240, connector.go:1263, document_parse.go:471, document_crud.go:292 and :349, fork_document_update.go:384 and crud.go:512.
Each call site was read: none runs inside a SQL transaction (the Reset caller is forksettings/document.go:381 Execute, which runs no transaction).

## Findings

### F1. Medium. Regression. VERIFIED.
- UNIT: admin user delete, due-marker writer R3-2.
- VERDICT: FAIL.
- REASON: `survivingCompletedDatasets` reads task statuses without a lock. The later `removeIDs("ingestion tasks", ...)` deletes the
  enumerated IDs whatever their status is at that moment. Sequence: a member's parse in a surviving dataset K, on a document that is not
  in the user's guarded document set, is read as not COMPLETED; it then completes; the delete removes it, and K gets no due marker.
  The graph stays stale until other evidence arrives. IngestionTaskDAO.Delete guards the same race with a status-filtered delete; this
  path does not. The window is narrow: a parse must complete during the user-delete transaction.
- EVIDENCE: internal/admin/user_delete.go:486-487 (unlocked status read), :723 (unconditional delete by ID). No test covers this interleaving.
- SCOPE: user_delete.go only. Either delete with `status <> COMPLETED OR dataset_id IN markDue/deleted`, or lock the rows with
  `SELECT ... FOR UPDATE`, or recompute markDue from the rows actually deleted. Add one pin for the interleaving.

### F2. Low (Codex rated it High). Regression. VERIFIED that the fence can expire before commit; the harm path is reasoned, not reproduced.
- UNIT: BumpPurgeTokenUnderFence, §10.1 row 4.
- VERDICT: FAIL on the stated invariant.
- REASON: the fence lock has a 2-minute TTL and is never renewed. The bump transaction runs on the caller's context, and the sweep and
  Runner.Run pass contexts without a deadline. If acquiring a SQL connection plus two upserts (each bounded only by MySQL's lock-wait
  timeout) takes more than 2 minutes, the fence expires before commit. A build mutation can then take the fence, read the old token and
  write. With the bump-pending count still set it would be refused; past that TTL as well, its write can overlap the purge's engine deletes
  and detach scroll, so a vg1 row owned by the purged document could survive. The token check still refuses the build's later mutations
  and its publication. Rated Low because it needs more than 2 minutes of SQL latency inside a tiny transaction.
- EVIDENCE: internal/ingestion/forkrun/purge.go:186-192 (fence held across `db.WithContext(ctx).Transaction`), vg_lease.go:22 (vgFenceTTL
  2 min, a plain NewLock with no renewal).
- SCOPE: purge.go only. Bound the transaction with `context.WithTimeout(ctx, < vgFenceTTL)`, or hold the fence through holdSplit with
  renewal. The same pattern exists in fork_visual_graph.go snapshot()/publish(), which is outside scope A; check it there too.

### F3. Low (Codex rated it Medium). Regression. VERIFIED mechanism; the effect is liveness only.
- UNIT: AddCounter / bump-pending, the F-Q1b counter.
- VERDICT: FAIL (weak).
- REASON: the decrement carries no generation. Sequence: A raises; A's raise-to-lower interval goes past the 3-minute TTL (possible only
  together with F2's slow transaction); the key lapses; B raises to 1; A lowers to 0, which deletes B's pending count. B's priority at the
  fence is lost and build mutations can get ahead of it. B's own fence wait is still bounded at 2 minutes, and a timeout fails B before
  any change, so correctness holds and only priority suffers. The existing test covers expiry, then the old decrement, then a new increment,
  but not expiry, then a new increment, then the old decrement.
- EVIDENCE: internal/engine/kvrocks/counter.go:16-26; vg_lease.go:22-23 (fence 2 min, bump-pending 3 min); purge_test/vg_lease_test
  TestBumpPendingLapsedCountNeverGoesNegative.
- SCOPE: fixing F2 by bounding the interval below vgBumpPendingTTL closes this too. The alternative is a per-owner set (SADD/SREM with
  TTL) in place of the counter.

### F4. Low. Regression, new R2-5 path. SUSPECTED (reviewer agent; the build gate is outside scope A).
- UNIT: deleteDataset bump with an empty docID.
- VERDICT: CONCERN.
- REASON: the dataset-level bump writes a new marker revision, so the dataset is Due again, but it writes no purge-open row. Nothing
  therefore stops the gate from arming a new build between the bump (crud.go:523-528) and the delete transaction's commit (crud.go:584ff).
  A build that publishes success before the knowledgebase row is gone still sees kbExists=true. Any vg1 row it wrote after
  WipeVisualGraph (crud.go:572) is then orphaned, because wipeIfGone runs only on a superseded end. The build must finish within the
  delete's cleanup window, and the dataset's chunks are already purged by then, so this is unlikely.
- EVIDENCE: internal/service/dataset/crud.go:518-528, 570-575; internal/ingestion/service/fork_visual_graph.go:376-395 (the gate checks
  only OpenPurges and kbExists).
- SCOPE: crud.go, for example a dataset-scope "purging" row that OpenPurges also reads, or a re-wipe after the transaction. Alternatively,
  record it as an accepted gap.

## Verified clean (both reviewers)
- Q1: only reads run before the bump (purge.go:72-111). After a successful raise exactly one deferred lower runs on every return or panic,
  using WithoutCancel; a failed raise registers none. The defers run in LIFO order: the fence is released after the transaction
  returns, then the count is lowered. A fence or raise failure changes no SQL, object or engine data. A failed lower after commit returns
  an error while the purge-open row stays, and the sweep picks it up (TestPurgeLowerFailureAfterTheCommitKeepsThePurgeOpen).
- Q2: the count is taken before the exhaustion check; an exhausted row is refused without a write; a new marker revision or a later
  COMPLETED task resets the count; EndBuild does not count. Every existing-row writer is a compare-and-set on chunk_ids, and the first
  create uses ON CONFLICT DO NOTHING. Every writeBuild changes chunk_ids: Ended "" to X, a new Owner and snapshot, or Ended set to
  exhausted. So no legitimate write affects 0 rows on MySQL without CLIENT_FOUND_ROWS.
- Q3: rewrites and deletes are filtered on kb_id and has_id; set_payload cannot recreate a deleted point; all pages are read before any
  write; each field is verified after its writes. The detach runs under a renewed mutex, with a 2-minute wait bound.
- Q4: neither reviewer found a verified lock-order inversion. The new task-row writes come after the knowledgebase and profile rows (L18)
  in dataset delete, user delete and the fork update. Kvrocks waits (fence, detach, run lease) all happen outside SQL transactions.
  Note, not a finding: a gap-lock deadlock between dataset delete's `DELETE task WHERE doc_id IN` and a concurrent first-insert of a
  marker is theoretically possible under REPEATABLE READ. MySQL would detect it and fail one request with error 1213.
- Q5: the SQL is valid for MySQL. The optional `AND d.id = ?` applies to the whole parenthesised OR; EXISTS removes row multiplication;
  the columns involved are non-null. A good parse is not purged: the candidate is re-checked under the run lease
  (fork_document.go:376), and Runner.Run finishes an open purge before it writes, deleting the purge-open row
  (TestParseAfterAFailedPurgeLeavesNothingToSweep). As designed (§10.1 row 5), a failed delete-purge of a COMPLETED document is
  completed by the sweep, which zeroes its counts.

## Q6: guards that can fail a write, and writers reached
- Bump-pending and the fence (Kvrocks required, 2-minute wait) reach every PurgeDocument caller: Runner.Run, the sweep, Guard.Purge in
  user delete, connector rebuild, reparse (document_parse), deleteDocumentFull, RemoveDocumentKeepFile and fork PATCH Reset, plus the
  dataset delete's own bump. The guard is pinned in purge_test, and dataset delete in TestDeleteDatasetFenceRefusalChangesNothing. No
  caller-level fence-refusal pin exists for connector rebuild, reparse, document delete, RemoveDocumentKeepFile or PATCH Reset. Their
  shared path is pinned. This is a coverage gap, not a defect.
- Detach mutex and verification: every Qdrant purge. Pinned (P25b/P25c, verification failure).
- Build CAS: ArmBuild and EndBuild. Pinned in the DAO tests. The tests run on SQLite, so they do not pin MySQL rows-affected behaviour.
- MarkVisualGraphDue failure: IngestionTaskDAO.Delete (pinned, including the race), user delete (pinned, but not F1's race) and fork
  dataset update (pinned).
- IngestionTaskDAO.Delete status filter: pinned for "completes between read and delete".
- DeleteDatasetRows and WipeVisualGraph errors in dataset delete: pinned (TestDeleteDatasetWipeErrorKeepsTheDataset).
- Importer rollback guard on task rows: pinned (importer_test.go:418-419). The import itself writes no task rows (checked by grep).

## Verdict
SHIP WITH FIXES. Codex said DO NOT SHIP. After checking each finding against the code, the reviewer agent downgraded F2 and F3: each
needs more than 2 minutes of SQL latency inside a two-statement transaction, and the token check still protects publication.
- Fix before deploy: F1 (Medium), and F2 together with F3 through one change (bound the bump transaction below the fence TTL).
- Decide: F4 (fix, or record as an accepted gap).
- Remaining risk if merged as is: stale-graph liveness (F1, F4) and a theoretical stray vg1 row (F2). None corrupts published retrieval
  state under normal latency.
