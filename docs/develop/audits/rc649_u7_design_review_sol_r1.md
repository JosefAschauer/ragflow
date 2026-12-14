# RC-649 U7 design review, round 1 (TIER regular)

Reviewer: codex gpt-6.2-sol (profile: default), every finding re-verified against the code by the reviewing agent; findings marked [agent] were added by the agent.
Target: docs/develop/audits/rc649_u7_design_20261214.md @ f09ff00d4b (spike/go-qdrant-rc1). Read-only; no test run.
Counts: 3 BLOCKER, 3 MAJOR, 4 MINOR. Verdict: DO NOT SHIP the design as r0 (OQ11 (a) stands; the mechanism needs the fixes below).

## Impact checked
- Codex: `codegraph explore` + `codegraph callers` (CLI, project initialized) for EnqueueTx (proposed, no definition), publishEntry, appendQueueEntries, claimRow, Ack, foldInflightToHead, WithDatasetLock, MarkCompleted, MarkCompletedIfGeneration, transition, completeTask, completeOrSettle, runTask, deleteForkCompileStale, publishPendingCompileEvent, updateDocumentStatusOnly, revertStatusToggle, deleteDocRecordWithCounters, deleteDocEngineData, processBatch. Callers match design A3; WithDatasetRewriteLock has test callers only.
- Agent: `codegraph callers` CancelInflight, RetryFailed, ReleaseClaim, WithDatasetLock (RetryDatasetCompilation calls RetryFailed outside any tx; no kc holder runs inside a cause-table tx). Reads: scheduler.go:230-560, consumer.go:600-1020, dataset_log.go:95-190, event.go:110-140, document_dataset_update.go:110-300, knowledge_compile_status.go:33-60, document_crud.go:724-779, user_delete.go:160-180, :900-935, :1140-1295, ingestion_task_service.go:760-800, ingestion_service.go:1090-1145, :1215-1270, :1693-1707, file2document.go:113-118, entity/file_commit.go:40-55, entity/knowledge_compile_doc.go:75-94, dao/database.go:690-715, docker/compose.go-stack.yml:28.
- Serena find_referencing_symbols: NOT run (gap; method values of Publisher/txEnqueuer remain the implementer brief's open item, design A3).

## Answers to the narrow questions
1. Lock order: FAIL. Consumer closures, restore lease, Ack/Claim/Cancel/Retry/Release take no cause-table lock (plain reads only; confirmed). But user delete `DeleteTx` takes the kc row BEFORE knowledgebase and fork configs, so M6 and M1 form cycles with it (F1). A4's "user delete already takes it there [last]" is false. Pool: lab MySQL max-connections=100 vs pool max 900/50 (conf/service_conf.yaml); pre-existing publishEntry already holds a pooled connection while waiting on kc, U7 does not change the shape.
2. B2: PASS for the original enqueue (one per winning RUNNING->COMPLETED CAS; rollback appends none; lost-response retry finds COMPLETED; STOPPED/FAILED never reach the hook; terminal redelivery acks). OQ-U7-1 (b): FAIL (F4). Ack deletes inflight by (doc_id, event_type) only (scheduler.go:552), not by position.
3. B3: PASS with fixes. U5 re-reads status per winner, so the in-tx status event converges. The gate holds under REPEATABLE READ: with B1 the waiter is the completion's autocommit EnsureScheduled (insert intention vs the toggle's gap lock), not the completion tx; the design text should say so and state the RR premise (F8). A tentative fork-run product exposure exists but is pre-existing (F9).
4. B4: unscoped doc_deleted is safe for artifact retraction (deleted winners become doc ids only, consumer.go:786-851, :890-987; variants feed logs and progress only, F10). U1 ordering: the strict "every accepted C before D" does not hold on base either (a dirty worker can pause between its write and its publish); U1's actual guarantee (final sweep S2 before D, a late C finds no rows / no document row, same-batch `sawDeleted` retracts) survives B4, because D moves later, not earlier. But F2 (allocator) and F3 (lost retraction on failure) must be fixed.
5. Pins: see F7.

## Findings

### F1 BLOCKER, A4/B5 lock order: user delete takes kc before knowledgebase and fork configs (M6 and M1 cycles)
- VERDICT: FAIL. VERIFIED.
- REASON: DeleteTx order is document (:1149), ingestion_task (:1171), file commits (:1181-1187), kc (:1226), knowledgebase delete/counter update (:1243, :1268), fork document configs (:1287-1290). M6 is document -> kb X -> fork config -> kc; M1 is task -> kb S -> kc. A document (or a running task) of the deleted user's dataset that is not in DeleteTx's snapshot (documents are selected by created_by, :362) lets M6/M1 hold the kb row and wait on kc while DeleteTx holds kc and waits on kb. InnoDB detects it (both single-connection), so one side is a deadlock victim: a cause failure (COMPLETE-/DELETE-ENQUEUE-FAILED) or a user-delete retry. Not a hang, but the design's "no cycle" and "L18 gains one tail entry" claims are wrong.
- EVIDENCE: internal/service/user_delete.go:362, :1149, :1171, :1226, :1243, :1268, :1287; internal/service/document/document_crud.go:745-772; internal/service/ingestion_task_service.go:772-797.
- SCOPE: design A4/B5 and L18: either move user delete's kc removal after kb and fork configs, or make kc not last for M1/M6; pin L1 plus a MySQL cell M6 vs DeleteTx.

### F2 BLOCKER, B1/B4: the shared allocator reads MAX(queue_position) from a stale read view inside M6
- VERDICT: FAIL. VERIFIED.
- REASON: Under RR the read view is created by the first plain read of the tx. M6's tx starts with a plain `GetByDocumentID` (file2document.go:116), so `appendQueueEntries`' plain `SELECT COALESCE(MAX(queue_position))` (scheduler.go:242-243), taken after the kc FOR UPDATE, still sees the snapshot from before the lock. A publisher that appended after the snapshot leaves position p invisible; M6 reuses p (no unique index, knowledge_compile_doc.go:76-78). `claimRow` deletes backlog rows by `queue_position IN` (scheduler.go:481), so if the claim limit splits the duplicate pair, the unclaimed doc_deleted is deleted without being moved: the durable event is lost. publishEntry is safe today only because its first statement is the locking read. M1 (GetByIDForUpdate, VisionGenerationForShare, UPDATE) and M3-M5 (UPDATE) have no prior plain read, but EnqueueTx is a general seam.
- EVIDENCE: as above; scheduler.go:444-483.
- SCOPE: B1 `appendLocked`: read MAX with a locking read (or a counter on the kc row), state the requirement in EnqueueTx's contract; MySQL pin with a forced snapshot, a competing append, and a claim across the batch boundary.

### F3 MAJOR, B4: a failure after the sweeps no longer leaves the retraction queued
- VERDICT: FAIL. VERIFIED.
- REASON: Today D is published after S2, before the metadata delete and the row delete. Under B4 the success path does not publish; D exists only if the row-delete tx commits. A metadata-delete error (document_crud.go:658, document_metadata.go:163) or a failed in-tx append (DELETE-ENQUEUE-FAILED; lock wait behind a consumer closure is a new, ordinary cause) leaves engine rows gone, the row kept, and no doc_deleted, so the dataset products keep the contributions until a user repeats the delete (nothing retries automatically). "As a failed row delete today" is not equivalent. B4 also does not say EnsureScheduled runs before `deleteDocEngineData`. Note a best-effort publish on that exit needs the same kc lock that may just have timed out; the fix is open.
- EVIDENCE: internal/service/document/document_crud.go:647-668, :724-779; design B4 lines 196-210.
- SCOPE: design B4 failure states (metadata failure, enqueue failure), EnsureScheduled placement; pins D4 split into these cells.

### F4 BLOCKER, B2 OQ-U7-1 (b): queue position cannot identify the original completion; crash window
- VERDICT: FAIL. VERIFIED.
- REASON: (i) `appendQueueEntries` allocates MAX(backlog)+1, so after the consumer claims and acks the whole backlog the next append reuses position 1: a later same-doc event (toggle, wiki-dirty PublishCompleted) at the original position reads "still there", the repair is skipped, and stale structure stays (structure merges only union). (ii) Claim then release/lease expiry folds the entry back at a new (possibly 0 or negative) position: reads "gone", a redundant pair is appended though the original is still pending (safe, cost only). (iii) A worker exiting after the atomic commit and before the stale delete/repair: the slot is in memory and the terminal redelivery acks without rerun, so StaleIDs stay and the event that merges them is already queued (B6 understates residual (e)). (iv) The pair's doc_deleted re-arms a failed dataset (`rearmsFailed`), which A5 reserves for user actions.
- EVIDENCE: internal/ingestion/knowledge_compile/scheduler.go:73-80, :237-251, :261-290, :472-483; internal/entity/knowledge_compile_doc.go:75-82 (no id column); internal/ingestion/service/ingestion_service.go:703, :1113-1138.
- SCOPE: OQ-U7-1 (b) mechanism (a never-reused identity, e.g. a monotonic sequence on the kc row, or an unconditional pair), B6 residuals, P8 cells.

### F5 MAJOR [agent], B3 revert (M5): statusRevertTimeout 30 s is shorter than the lock wait; partial store state is then never repaired
- VERDICT: FAIL. VERIFIED (lock wait 50 s is the MySQL default, not read on the lab server).
- REASON: The restore tx now waits on the kc row behind a consumer closure on `restoreCtx` (30 s). The toggle's own `after()` notify wakes the consumer for that dataset, so contention at revert time is likely. If the restore fails, the SQL status stays new while text/vision availability was partly written; the retry meets the equal-status early return and never re-applies the stores, the F-V-2 state the revert exists to prevent. The design's "the toggle's event covers" it covers compile only, not store availability.
- EVIDENCE: internal/service/document/document_dataset_update.go:117-119, :142-171, :205, :229-240.
- SCOPE: B3 revert and STATUS-ENQUEUE-FAILED (bound or retry the restore above the lock wait, or another recovery for availability); a MySQL pin with a held kc row.

### F6 MINOR, A4: pre-existing cross-connection cycle user delete vs consumer S6 (file_commit_item)
- VERDICT: claim inaccurate; not reached by M1-M6. VERIFIED (schema), not reproduced.
- REASON: DeleteTx deletes `file_commit_item` by `file_id` (:1184), which has no leading index (unique (commit_id, file_id)), so under RR the delete scans and next-key locks the table, then waits on kc. A consumer holding kc inserts `file_commit_item` in S6 on a second connection and waits on user delete. InnoDB cannot see the cycle; lock wait timeout ends it. A4's "inserts lock only new rows of tables no cause transaction touches" does not rule this out.
- EVIDENCE: internal/service/user_delete.go:1181-1187, :1226; internal/entity/file_commit.go:47-51; trace S6 (file_commit.go:933-941).
- SCOPE: A4 text; the pre-existing cycle to the bug register.

### F7 MAJOR, B7 pins: labels and missing cells
- VERDICT: FAIL. VERIFIED unless noted.
- REASON: P6 is GUARD (base publishes once after a second successful try); split pre-commit rollback, commit with lost response, terminal redelivery, and observe rows at the tx boundary (P1's count alone does not kill append-after-commit). P7's mutant (kc before task) can pass against a closure that takes no cause lock; add a cause-lock observation and M6 vs DeleteTx (F1), and the snapshot/allocator cell (F2). P8: fold, reuse, crash cells (F4). T3's label depends on the fixture: with no products base publishes nothing (GUARD); with products and no row base publishes and creates the row (RED); state which, and add the two first-ensure orderings under MySQL (F8). T5 "no write" is not guaranteed: an enabled no-product winner can still remove navigation, project the graph and commit contribution state (consumer.go:1054, :1389; SUSPECTED). T6 with the same order passes a last-event-wins mutant; keep S8's opposite order. D4 is RED on base (base logs the failure and deletes the row), not NEW; add the metadata-failure cell (F3) and the revert cell (F5).
- EVIDENCE: design B7 lines 234-256; ingestion_service.go:1113-1138; knowledge_compile_status.go:37-46; rc653_u5_qdrant_integration_test.go:105.
- SCOPE: B7 table only.

### F8 MINOR [agent], B3 gate premise and wording
- VERDICT: PASS WITH FIX. VERIFIED.
- REASON: The gate's gap lock is load-bearing: under READ COMMITTED or sqlite the toggle's FOR UPDATE on a missing row locks nothing, so a completion can be enqueued and processed at the old status before the toggle commits without an event. Lab MySQL runs the default RR (docker/compose.go-stack.yml:28, no override); the design should state RR as a premise and name EnsureScheduled (not the completion tx) as the waiter.
- EVIDENCE: design B3 lines 168-172; scheduler.go:317-322.
- SCOPE: B3 text, B7 (MySQL cell).

### F9 MINOR (pre-existing), B3: a status event can merge a fork attempt's tentative products
- VERDICT: pre-existing, not widened. VERIFIED by Codex; agent read the base filter.
- REASON: A status winner loads products by doc_id (reader.go:190-194), including rows of a running fork attempt; if STOPPED wins, the attempt's rows are discarded but the merged output remains. Base has the same exposure: `documentKnowledgeCompileTypes` finds the tentative rows and publishes (knowledge_compile_status.go:38-46). Codex rated this MAJOR as a U7 defect; the agent downgrades it because base already reaches it.
- EVIDENCE: internal/ingestion/task/fork_compile_run.go:160; internal/ingestion/service/fork_document.go:305, :398; knowledge_compile_status.go:38-46.
- SCOPE: register candidate, outside U7.

### F10 MINOR, B4: unscoped doc_deleted changes logs and counters, not artifacts
- VERDICT: PASS WITH FIX. VERIFIED.
- REASON: An unscoped doc_deleted in a delete-only batch yields no task types, so no dataset-log row is written (dataset_log.go:106-110, :146-155, :170-190); the compilation status API counts empty-routing entries against every kind (compilation_status.go:159). The same holds for B3's nil-variant doc_disabled. D3 should assert artifact equivalence and state the log/counter expectations separately.
- EVIDENCE: as above.
- SCOPE: B4 text, D3.

## Verified clean
- Consumer closures S1-S11, restore lease, Claim/Ack/Cancel/Retry/Release: no locking read or write of ingestion_task, document, knowledgebase on any connection.
- B2 original enqueue: exactly one per winning CAS across retry, lost response, STOPPED, redelivery.
- processBatch to its end: deleted entries contribute doc ids only.

## Verdict
DO NOT SHIP (design r0). Required: F1-F5 and F7 fixed in the design; F6, F9 to the register.
