# Review r4 — vg_followup_design.md §7 v4 (HEAD 28b54bd3f), TIER complex, operator-authorised fourth round

Codex raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/5425d45e-6d2e-44de-9f12-9d61aefd5aad/scratchpad/codex_r4.out (report from line 7363). Main agent re-verified findings 1, 2, 4, 5 against document_crud.go:261-266, handler/document.go:511-520, purge.go:384-391, document_ingest.go:157-179, file_delete.go:73-80, document_parse.go:148-158,436-470, fork_document_update.go:280-392, runner.go:293-301, lease.go:62-96.

# Review r4 — vg_followup_design.md §7 (v4, lines 264-283, HEAD 28b54bd3f), TIER complex
Reviewer: codex gpt-6-astra (profile: default), with every claim checked against the code by the reviewing agent; agent findings added (marked [agent]).
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/5425d45e-6d2e-44de-9f12-9d61aefd5aad/scratchpad/codex_r4.out (report from line 7363). The tree was not changed (git status shows only the untracked files that were already there).

## Impact checked
CodeGraph is initialized; the `codegraph` CLI was used for callers, callees, node and explore, by Codex and again by the agent.
- `Guard.Purge` (purge.go:384): 7 production callers. `deleteDataset` crud.go:511, admin `deleteExternalData` user_delete.go:240, `deleteDocumentFull` document_crud.go:292, `RemoveDocumentKeepFile` :349, `clearParseResults` document_parse.go:471, `forkPatchEffects.Reset` fork_document_update.go:384, `deleteConnectorDocumentChunks` connector.go:1263.
  - Entry points above them: `DeleteDocument` / `DeleteDocuments` (handler/document.go:511); `deleteSingleFile` / `deleteFolderRecordsRecursive` → `deleteSingleFileRecords` (file_delete.go:120); `LinkToDatasets` → `convertFiles` (file2document.go:208, a background goroutine on `context.Background()`); `StartParseDocuments` (the batch ingest at document_ingest.go:176, the chunk parse, and the connector sync update at sync_document.go:248 with `BeforePurge`); `clearDocumentParseResults`; `DeleteDatasets`; `DeleteUser` → `deleteUserData`; `POST /:connector_id/rebuild` → `RebuildConnector`.
- `Purger.PurgeDocument` (runner.go:144): `Guard.Purge`; `Runner.Run` runner.go:298, only when `Ledger` is non-empty (:293-301); `purgeForkDocument` fork_document.go:382.
- `forkPurgeCandidates` (fork_document.go:319): `sweepForkPurges` and the recheck under the lease in `purgeForkDocument` (:375).
- `ingestion_task` deleters:
  - `IngestionTaskDAO.Delete` (dao/ingestion_task.go:101), called by `IngestionTaskService.Remove` and `rollbackCreatedTask`.
  - `DeleteIfTerminal` (:301), called by `resetDocumentTasks` and by `deletePreparedDocumentTask` ← `cleanupDocumentTask` ← `deleteDocumentFull` / `RemoveDocumentKeepFile`. Every one of these purges first.
  - `TaskDAO.DeleteIngestionTasksByDocIDs` (dao/task.go:85): test callers only.
  - `migration.go:346`: a one-shot migration.
  - admin user_delete.go:576-586,686.
- `TaskDAO.GetByDocID` (a `task` reader with no type filter): no production callers.
- `CollectionLock`: a `ProcessSidecar` callback field (sidecar.go:136), consumed through `hold()` (lease.go:67) in index mode (sidecar.go:201) and enrichment (enrich.go:278).
- Fork lease calls: `_kb_build_lock` (visual_graph.py:1760-1825) uses `acquire()` with `blocking_timeout=0`, renews with `lock.lock.extend` (:1800), checks `lock.lock.owned()` (:1709 and `_assert_still_owned` :1888), and calls `release()` after `drain` (:1825).

## Fold check
| r3 | Status | Evidence |
|---|---|---|
| R3-1 | FOLDED (recorded gap) | design:277 records clock skew as latent on the single-host lab |
| R3-2 | FOLDED | design:273 covers the user_id-selected tasks at user_delete.go:576-586,686 with the shared dao writer. The other deleters purge first or are not steady-state (list above) |
| R3-3 | PARTIAL | design:272 separates the wait (bound to the request) from the hold (bound to the KB lease). The loss of the CollectionLock itself is not an end condition (finding 5) |
| R3-4 | PARTIAL | design:274 bounds a single purge. Batch and pre-mutating callers break the "409, changes nothing" contract (findings 1-2) |
| R3-5 | PARTIAL | design:276 fixes the reset on re-arm and the crash case. A shutdown cannot be told apart from a crash at reclaim (finding 3) |
| R3-6 | PARTIAL | design:275 adds the driver and the upsert, and the ledger IN-list widening is delete-only (no reader changes). The new candidate set wipes a later successful run (finding 4) |

## New findings

### 1. Medium. Batch callers cannot deliver an unchanged 409
- UNIT: R3-4 (design:274)
- VERDICT: FAIL
- REASON: The 409 "before any change" holds per document, not per request.
- EVIDENCE:
  - `DeleteDocuments` logs each per-document error and continues (document_crud.go:262-266). The handler then answers success with the `deleted` count (handler/document.go:511-520), so ErrDatasetPurgeBusy never reaches the API, even for a single id.
  - `Guard.Purge` loops over its targets (purge.go:385-389). Dataset delete, admin delete and the connector rebuild therefore 409 after earlier documents were already purged.
  - The batch re-parse loop (document_ingest.go:165-179) returns an error after documents 1..k-1 were cleared and re-enqueued. This breaks the L32 note at :143 ("a refusal changes no document of the request").
  - `convertFiles` logs and continues (file2document.go:208-211).
- SCOPE: design text for R3-4 and P25. Either make the busy check a request-scoped precheck before the first mutation, or state the partial-progress contract per caller and how `DeleteDocuments` surfaces the error. Add a multi-document P25 cell.
- Regression of the new contract (the partial-progress shape is pre-existing).

### 2. Medium. Callers mutate before the purge lock is reached
- UNIT: R3-4 (design:274)
- VERDICT: FAIL
- REASON: "changes nothing" is false for callers whose own writes come before `Guard.Purge`.
- EVIDENCE:
  - File and folder delete remove the source blob first (file_delete.go:80, `removeFileObject`). Only then do they reach `RemoveDocumentKeepFile` (:120). A 409 leaves the document with its source object gone.
  - The re-parse writes `enable_vision_rag` (document_parse.go:153, `applyForkVisionToggle`) and the `BeforePurge` hook before `Guard.Purge`. The connector sync's `BeforePurge` sets `content_hash = nil` (sync_document.go:250-252).
  - The fork PATCH writes its configuration before `Reset` (fork_document_update.go:368-371, "comes after the PATCH's writes").
- SCOPE: design text. Name these callers and the state each one leaves on a 409, or move the busy check ahead of the caller's first write. P25 as written ("changes nothing") holds only for single-document `DeleteDocument`, `RemoveDocumentKeepFile` reached directly, and `clearDocumentParseResults`.
- Regression (a new refusal after existing writes).

### 3. Low. A shutdown is indistinguishable from a crash at the stale reclaim
- UNIT: R3-5 (design:276)
- VERDICT: FAIL (spec gap)
- REASON: §1:107 keeps "no terminal write" on shutdown, and §7 counts a stale reclaim as retry+1. Nothing durable marks an attempt as interrupted by a shutdown.
- EVIDENCE:
  - design:107 and design:276.
  - The inherited pattern charges every stale claim (enrichment.go:654-665).
  - Scenario: three restarts during builds exhaust the dataset with no crash. With stale-after = 25 h, each shutdown also delays the rebuild by up to 25 h.
- SCOPE: design text and P21. Write a non-terminal "interrupted" disposition on shutdown (no wipe), or charge the retry at claim time and refund it on a clean shutdown. Add a cell: shutdown, then reclaim ⇒ retry_count unchanged.
- Regression (spec gap).

### 4. Medium [agent]. The purge-open sweep wipes the output of a later successful run
- UNIT: R3-6 (design:275)
- VERDICT: FAIL
- REASON:
  - The second candidate set is "documents with a visual_graph_purging row".
  - `Runner.Run` purges, and so clears that row, only when the ledger is non-empty (runner.go:293-301). `Ledger` is type-filtered (design:179), so it does not see the purging row.
  - A document whose purge failed with an empty ledger therefore keeps its purging row through a fresh, successful parse. The sweep then purges that parse's output.
- EVIDENCE:
  - runner.go:293-301.
  - The `purgeForkDocument` recheck checks only the FAILED/STOPPED + ledger predicate (fork_document.go:319-331, :375).
  - Scenario: delete a fork document that has no fork output while Qdrant is unavailable. The purge-open row is written, the text delete fails, and the document row stays (document_crud.go:292-294). The user then parses it without delete. The run writes output and completes. The next sweep takes the lease, purges, and zeroes the counts (fork_document.go:378-382). The result is a COMPLETED document with no chunks, and nobody is told.
- SCOPE: design text and P23. Have `Runner.Run` purge when a purging row exists, or make the second set's recheck under the lease skip a document whose ingestion task was created after the purging row. Add a P23 cell: failed purge, then a successful parse, then the sweep ⇒ output kept.
- Regression (new driver).
- Status: VERIFIED against the code and the design text. Whether an empty-ledger purge can fail after the bump depends on the implementation's step order, which follows §2 V5 (bump at step 1).

### 5. Low [agent]. The loss of the CollectionLock itself is not an end of the hold
- UNIT: R3-3 (design:272)
- VERDICT: PARTIAL
- REASON:
  - §7 ends the hold at `release()`, at the loss of the KB lease, or at the end of the call. It never says what happens when the CollectionLock's own renewal fails. `hold()` cancels `held` with errLeaseLost when that renewal fails (lease.go:90-94).
  - Index mode refuses gateway writes on `held.Err()` (sidecar.go:212). §2 V5's fence checks only the token and the knowledgebase row.
  - So the stand-in's `.lock.owned()` and the fence must also report or refuse once the CollectionLock is lost. Otherwise schema calls and inserts can continue while a tenant index run holds the lock (F5).
  - Also, `hold()` binds the wait and the hold to one context (lease.go:67-75). The R3-3 split (wait on the request context, hold on the lease context) cannot reuse `hold()` as it is.
- EVIDENCE: lease.go:67-105; sidecar.go:201-212; visual_graph.py:1709,1888.
- SCOPE: design text for R3-3 and a P16 cell (CollectionLock renewal lost ⇒ `owned()` false and mutations refused).
- Regression (spec gap).

### Notes (no finding)
- R3-2 wording at design:273: "in its own transaction" and "call it with their transaction" read as contradictory. The intended meaning is admin delete's `deleteDatabaseRows` transaction (user_delete.go:94). The shared writer should also filter to fork-profile datasets and leave the marker's `digest` (the purge token) untouched. If it rewrites the token, every running build is refused. That is safe, but a build is lost.
- R3-4: §7 lists the connector as a request path. The connector sync update (sync_document.go:248) runs in syncer mode, and `convertFiles` runs on `context.Background()`. Both reach the purge lock through `Guard.Purge` and so get the 30 s bound. The design should say how the bound is chosen: per Guard, as opposed to the direct `PurgeDocument` callers.
- R3-5: no endless loop. With evidence-only resets, a deterministic crash exhausts after 3 attempts. A reset needs a marker write or a later completion.

## Remaining risk
- Regressions if v4 ships as is: findings 1, 2 and 4 (Medium); 3 and 5 (Low).
- Still waiting for §4 runtime evidence: a late Qdrant write after the wipe's `verify 0`, and the ≤ 1 h CollectionLock claim.
- Pre-existing: partial progress of multi-document deletes on any purge failure; the dataset-delete 5-min cleanupCtx (crud.go:500); RC-116; RC-117; N2; R3-1 clock skew.

## Verdict
NEEDS FIXES. All five are design-text fixes plus pin cells; no change of approach. Findings 1, 2 and 4 must be fixed; 3 and 5 are small spec additions.
