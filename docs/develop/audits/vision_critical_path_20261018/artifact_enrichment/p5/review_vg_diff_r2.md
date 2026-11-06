# VG diff review, round 2 of 2 (final): fix diff a71f31d9a..0347fc9dc

Reviewer: codex gpt-6.1-sol (profile: default). Exit 0. The tree was unchanged afterwards (`git status --short` shows only the untracked .codegraph/ and .serena/ directories).
The reviewer agent checked every finding against the code. Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/f67549cd-8524-4f0d-a4c1-2aebdac68968/scratchpad/codex_vg_r2.out (report at line 10072).
Patch: /tmp/claude-1000/-home-jo-rf-ragflow-go/f67549cd-8524-4f0d-a4c1-2aebdac68968/scratchpad/vg_r2.patch. No tests were run, and no container was touched.

## Impact checked
Codex used the CodeGraph CLI (callers/callees/impact/node) after `codegraph sync .`. The reviewer agent ran codegraph callers on deleteDataset and DeleteVisualGraphMarker and read the call sites.
- VisualGraphAttempt.Token / initVisualGraph: called by gateway New, populated by ProcessSidecar.VisualGraph.
- BumpPurgeTokenUnderFence: called by EnginePurger.PurgeDocument and DatasetService.deleteDataset.
- FencedTransaction / VGFencedTxTimeout: used by the purge bump, sweep snapshot and sweep publish. VGFencedTxTimeout also bounds the post-delete wipe.
- VGFenceLocks: used by the purge bump, snapshot, publish and wipeVisualGraphAfterDelete. vgBuildFenceLocks / vgBuildFenceWait / vgBuildForwardTimeout: used by vgFence.run only. ProcessSidecar.VisualGraph passes vgFence.run as a method value, the gateway's Fence hook.
- survivingCompletedDatasets: called by admin deleteDatabaseRows, which is called by deleteUserData.
- deleteDataset: called by DeleteDatasets, which loops over the datasets sequentially (crud.go:474). wipeVisualGraphAfterDelete: called by deleteDataset.
- Marker deletion paths (the ABA question): EndBuild success (only the armed revision, only by the owner), sweep deleteMarker (dataset gone, fork_visual_graph.go:246), deleteOffMarker (under the dataset lease, :295), DeleteDatasetRows (dataset delete and user delete).

## Findings

### R2-1. Low. Pre-existing remainder of A-F2/A-F3. VERIFIED.
- UNIT: FencedTransaction (purge bump, snapshot, publish) and the build fence's token-read transaction.
- VERDICT: CONCERN. The fix holds for statements, not for COMMIT.
- REASON: The 30 s bound covers connection acquisition and every context-aware statement. database/sql Tx.Commit checks the context once, marks the transaction done and cancels its watcher. go-sql-driver/mysql v1.7.0 then runs a plain `COMMIT` with no context watch. The DSN sets no readTimeout/writeTimeout. A COMMIT that stalls on the server, for example on an fsync stall, can therefore outlive VGFencedTxTimeout, the fence TTL (2 min) and the bump-pending TTL (3 min). A deadline that fires during COMMIT also leaves the outcome uncertain. Both are safe for the purge bump: if the bump commits but is reported failed, its purge-open row exists and the sweep completes it. Both are safe for publish: an error is only logged and the row stays armed. The doc sentence "a transaction still open at the bound is rolled back and the purge fails before any change" overstates this.
- EVIDENCE: internal/ingestion/forkrun/purge.go:205-209. ~/.local/go/src/database/sql/sql.go:2292-2319. ~/go/pkg/mod/github.com/go-sql-driver/mysql@v1.7.0/transaction.go:14-20. internal/dao/database.go:117 (DSN without timeouts). The pins block before COMMIT (purge_test blockMarkerUpsert, fork_visual_graph_test test:block).
- SCOPE: docs/develop/go_lab_rebase_prompt.md wording ("bounded ... except a COMMIT in flight"), or a DSN readTimeout. Record it as a gap. Do not fix it in a loop: it needs a server stall longer than 30 s inside COMMIT.
- On (3): cancellation during a statement closes the MySQL connection, and the server rolls the transaction back. database/sql discards the bad connection, so the pool is not poisoned. No half-applied rows result. The server may keep the cancelled transaction's row locks until it notices the disconnect, for example at the end of a lock wait. That costs liveness only.

### R2-2. Low. Regression (narrow, introduced by B-F2). VERIFIED control flow, no timing experiment.
- UNIT: vgFence.run timing (vgBuildFenceWait 15 s, vgBuildForwardTimeout 40 s).
- VERDICT: CONCERN, accepted trade-off.
- REASON:
  (a) Uncontended case. A forward that takes 40-55 s used to fit inside the child's 60 s client timeout. It now hits Go's 40 s deadline and is recorded as a backend failure, so the run fails, is wiped and gets retry+1. Example: an upsert with wait=true, or a first-time PUT index on a large tenant collection.
  (b) Contended case. The build reads pending=0. A purge then raises bump-pending and takes the fence. If the bump transaction is held more than 15 s, which needs a SQL stall bounded by 30 s, the build fails as backend "failed" instead of being superseded on its next step. That costs retry+1 instead of a free supersede.
  Snapshot and publish do not contend with their own build, because the dataset lease serializes them. The post-commit wipe contends only after the dataset is gone. A fixed 15/40 split under 55 s is correct for the 60 s invariant. A deadline of (55 s minus the time already waited) would keep the full budget when the fence is free.
- EVIDENCE: internal/ingestion/forkrun/vg_lease.go:34 (15 s wait), internal/ingestion/forkrun/visualgraph.go:446-484 (wait, then a shared 40 s heldCtx). forkindex/visualgraph.go:392 and gateway.go:888 record a backend failure. forkrun/visualgraph.go:239 sets the outcome and wipes. vision_sidecar/vendor/rag/utils/qdrant_conn.py:1712 runs upsert with wait=True.
- SCOPE: forkrun/visualgraph.go vgFence.run and vg_lease.go only. Optional: compute the forward deadline as budget minus the wait already spent. Otherwise record the gap. Liveness only: no stale or mixed publication.

### R2-3. Low. Gap left by A-F4 on its failure path. VERIFIED.
- UNIT: wipeVisualGraphAfterDelete (crud.go:636, 998-1028).
- VERDICT: the fix is PASS on the success path and leaves a GAP on the failure path.
- REASON: When the post-commit fence acquisition or the wipe fails, the failure is only logged. The dataset, profile, marker and build row are already gone, so no sweep or ledger row retries the wipe. vg1 rows that a build published between the first wipe and the commit stay as orphans in ragflow_<tenant>. Retrieval reaches them only through the deleted kb_id, so they waste space but are not served. The in-flight build's own path does not clean them either: its later mutations are refused because the dataset is gone, and EndBuild returns ErrBuildRowChanged, which skips wipeIfGone.
- EVIDENCE: internal/service/dataset/crud.go:1004-1027. internal/ingestion/service/fork_visual_graph.go:452-456 (ErrBuildRowChanged returns "" with no wipe). internal/dao/visual_graph_ledger.go:414-420.
- SCOPE: record it as a gap, or add a durable retry. Example: keep a tombstone task row that the sweep wipes. That is outside a round-2 fix.
- On (5): the post-commit phase adds at most about 2 min fence wait plus 30 s wipe. Realistic contention is at most about 40 s, the length of one build forward or purge transaction, unless a holder died and its 2-minute TTL must lapse. The request path already allowed 2 min + 30 s for the bump and a 5-minute cleanupCtx before this change, so the worst case already exceeded the 180 s WriteTimeout (internal/server/api/server.go:447). The fix doubles that pre-existing exposure. DeleteDatasets runs the datasets one after another, so the cost adds up per dataset. WithoutCancel lets the wipe finish after a client disconnect. Once WriteTimeout fires, the client sees a failed response although the delete committed. A retry then finds the dataset gone. Low, user-facing only.

### R2-4. Low. Pre-existing, outside A-F1's interleaving. SUSPECTED: the fork runner's completion path was not traced end to end.
- UNIT: survivingCompletedDatasets (A-F1 fix).
- VERDICT: A-F1 PASS for the interleaving it named. Same end state on a neighbouring path.
- REASON: The FOR UPDATE makes a completion that races the delete wait. After the commit, that completion's UpdateStatusIfCurrent matches 0 rows (ingestion_task_service.go:675-683), so no COMPLETED row ever exists and the surviving dataset K gets no marker. The parse's chunk writes, which precede the status flip, have still landed in K. K is therefore left stale exactly as in round-1 F1. The same holds for any task that is RUNNING throughout and is deleted. This is pre-existing (deleting a running member parse) and not caused by the fix. The fix's doc claim "no COMPLETED task goes unmarked" is literally true.
- EVIDENCE: internal/admin/user_delete.go:712-724. internal/service/ingestion_task_service.go:481-490 and 675-683. internal/dao/visual_graph_ledger.go:220-224 (completedAfter needs a COMPLETED row).
- SCOPE: record it in the bug register if the fork run does not mark K itself. Possible fix: mark due every surviving dataset of a deleted non-terminal task, not only COMPLETED ones. That is a single-file change in user_delete.go.

## Verified clean
- (1) The empty token is accepted, with no ABA path. A "" to UUID move by a purge supersedes a build armed on "" (TestVisualGraphEmptyTokenThenPurgeSupersedes). A move back from a token to "" needs a marker deletion. EndBuild deletes the marker only for the lease-holding owner's own success, and then only when the armed revision is still current. A purge after arming changes the revision, so it cannot match. deleteOffMarker runs under the dataset lease. deleteMarker and DeleteDatasetRows run only when the dataset is gone, and then the fence refuses because exists=false. A build that lost its lease has its context cancelled (HoldLease), and EndBuild's owner CAS refuses it. Tokens are UUIDs, so ABA could only ever arise through "", and no path reaches it.
- (2) 15 s + 40 s = 55 s < 60 s, and the cross-boundary pin reads the literal from canonical_index.py:595. The forward stays inside the 2-minute fence TTL. The BumpPending check runs before the fence on the caller's context and is a fast Kvrocks read.
- (4) Admin delete lock order. The ingestion_task to document inversion against ensureRunIdentity (document FOR UPDATE, then task FOR UPDATE, ingestion_task_service.go:932-936) is PRE-EXISTING: at a71f31d9a, removeIDs("ingestion tasks") already ran before removeIDs("documents"). The fix moves the pipeline_operation_log delete ahead of the task lock. That order (pipeline log, then task, then document) was already the order before the fix, because the status read was unlocked. The only new edge is task before task_log. No transaction found takes task_log and then ingestion_task: ensureTerminalEvent and ingestion_log_retention lock pipeline_operation_log and task_log without the task. Under REPEATABLE READ, a primary-key IN list of existing ids takes record locks only.
- A-F4 success path. Under the post-commit fence no build forward is in flight. Every later mutation reads exists=false and is refused, and a later EndBuild is superseded or hits ErrBuildRowChanged. TestDeleteDatasetWipesABuildPublishedBeforeTheCommit pins it.
- A-F2/A-F3 (statements). FencedTransaction honours the caller's cancellation and adds the 30 s bound. 2 min wait + 30 s stays under the 3-minute bump-pending TTL (pinned).

## Tests touched
forkindex/visualgraph_test.go (the empty token is now admitted). forkrun/purge_test.go (bounded bump transaction, TTL arithmetic pin). forkrun/vg_lease_test.go (build fence factory, 60 s golden). forkrun/visualgraph_test.go (empty-token build and supersede, fence bounds). service/fork_visual_graph_test.go (bounded snapshot and publish). admin/user_delete_vg_test.go (locked read before the delete, MySQL dry-run FOR UPDATE). service/dataset/crud_visual_graph_delete_test.go (post-commit wipe and its failure states). All pins block before COMMIT (see R2-1).

## Verdict
SHIP WITH RECORDED GAPS. All five round-1 findings are resolved on their stated paths, and no new Critical, High or Medium defect was found.
Remaining risk:
- R2-1 COMMIT not bounded: pre-existing remainder (the commit was unbounded before the fix). Fix the doc wording.
- R2-2 the 40 s forward cuts 40-55 s mutations, and a 15 s wait fails instead of superseding: small regression, liveness only.
- R2-3 orphan vg1 rows when the post-commit wipe fails: a gap the fix leaves; the latency exposure is pre-existing and the fix doubles it.
- R2-4 a completion that waits on the lock still leaves the surviving dataset unmarked: pre-existing, belongs in the bug register.
