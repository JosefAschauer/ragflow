# Lock order across document / ingestion_task / task / knowledgebase / fork_dataset_profile, and R2-4

Date 2026-11-06. Branch `spike/go-qdrant-rc1`, HEAD `73a6cbc60`. Audit (Part A) and design (Part B); no code was
changed, nothing in the lab was touched. Inputs: `vg_unit_plan.md` ("Diff review", "Also recorded", R2-4),
`vg_followup_design.md` (U7 marker writers), rebase invariant L18 (`docs/develop/go_lab_rebase_prompt.md:796`), L24.

Hard facts used: the lab runs the qdrant engine, where every dataset carries a `fork_dataset_profile` row (L18); the
rebase invariant L18 already ranks `document < knowledgebase < fork_dataset_profile < fork_object_inventory <
fork_document_config` and pins it with `internal/dao/locktest` (`locktest.go:20-26`, `Record`, `AssertSequence`);
`ingestion_task` and `task` are not ranked anywhere. The visual-graph ledger (due marker, build row, purge-open row)
and the enrichment markers are rows of the shared `task` table (`internal/dao/visual_graph_ledger.go:17-33`,
`internal/ingestion/forkrun/enrichment_marker.go:18-24`); `task.doc_id` is indexed (`internal/entity/task.go:24`).

Method: every `Transaction(func` and manual `Begin()` site under `internal/` and `cmd/` (non-test) was classified by the
tables it writes or row-locks (INSERT, UPDATE, DELETE, `SELECT … FOR UPDATE`; a plain read is a consistent read and
locks nothing). The fork, dataset, document, ingestion-task, admin and VG sites were read in full by the auditor; the
remaining ~60 sites (migrations, sync tasks, knowledge compile, memory tasks, files, tenants, agents, chat) were swept by
the `explorer` agent and touch at most one of the five tables (listed in A.3). Caller paths come from `codegraph
callers`. Autocommit statements are out of scope: a single statement holds no lock across another statement and cannot
close a cycle on its own (it can only be the victim).

---

## Part A — Enumeration

### A.1 Transactions that lock rows of two or more of the five tables

Verbs: `FU` = `SELECT … FOR UPDATE`, `I`/`U`/`D` = INSERT/UPDATE/DELETE, `UP` = INSERT … ON DUPLICATE KEY UPDATE.
`task(doc)` = `task` rows keyed by a document id (range ledger, enrichment, purge-open, document tasks);
`task(vg)` = the dataset's visual-graph rows (`doc_id` = kb id). "VG writer" = the transaction contains a visual-graph
or enrichment marker write (U7).

| # | Writer | file:line | Lock sequence (ranked tables only, statement order) | Reached from | VG writer |
|---|---|---|---|---|---|
| W1 | `ensureRunIdentity` | `internal/service/ingestion_task_service.go:931-973` | document FU (932, `DocumentDAO.GetByIDForUpdate`, `dao/document.go:59`) → ingestion_task FU (936, `dao/ingestion_task.go:235-241`) → ingestion_task U `pipeline_log_id` (964) | `createAndEnqueueWithKBCache` (739, 762, 782) ← `CreateAndEnqueue` (722), `CreateForDocuments` (186); `ScheduleCreatedTasks` (857). Every run creation (parse, re-parse, batch run, scheduler). | no |
| W2 | `applyForkDatasetParserConfig` | `internal/service/document/fork_apply_parser_config.go:43-176` | document FU, paged 200 (48-50) → ingestion_task FU per page (61-63) → [next page: document FU → ingestion_task FU] → knowledgebase FU (76-78) → fork_dataset_profile FU (85, `LockProfileConfig` → `dao/fork_profile.go:197`, `166`) → fork_document_config FU + U per document (134, `UpdateDocumentConfig` → `fork_profile.go:318`) → document U `parser_id` (170, a re-touch of a row held since the loop) | `ApplyDatasetParserConfig` (`document_apply_parser_config.go:46`) when the dataset has a profile ← the apply-parser-config route. Every lab dataset. | no |
| W3 | `applyDatasetParserConfig` (non-fork) | `internal/service/document/document_apply_parser_config.go:50-183` | knowledgebase FU (52-53) → document FU, paged (98-100) → ingestion_task FU per page (113-115) → document U (166-170) | `ApplyDatasetParserConfig:46` when the dataset has no profile. **Not reachable in the lab** (qdrant datasets all carry a profile); live on other engines. | no |
| W4 | admin user delete, `deleteDatabaseRows` | `internal/admin/user_delete.go:516-925` (tx at 94) | ingestion_task FU (716 → `survivingCompletedDatasets` 490-491) → ingestion_task D (727) → task(doc) D by id (733, memory task records) and by `doc_id IN` (736) → document D (745) → knowledgebase D (793) → knowledgebase U counters, id order (817-823) → fork_dataset_profile D (826) → fork_object_inventory D (829, 832) → fork_document_config D (835, 838) → task(vg) D (848, `DeleteDatasetRows`) → task(vg) UP marker (852, `MarkVisualGraphDue`; reads the profile without a lock, `visual_graph_ledger.go:169-170`) | `deleteUserData` (66) ← `admin.Service.DeleteUser` (`internal/admin/service.go:357`) ← admin route. Before the tx: run leases on the user's own fork documents only (`guardForkDocuments`, 429-466: `data.documents` = documents the user created or in the user's datasets). | **yes** (852, 848) |
| W5 | dataset delete, `deleteDataset` tx | `internal/service/dataset/crud.go:578-635` | task D by id (581, index tasks) → task(doc) D by `doc_id IN` (592) → document D (603) → knowledgebase D (619) → fork_dataset_profile D, fork_object_inventory D, fork_document_config D (622, `DeleteByDataset`, `fork_profile.go:389-397`) → task(vg) D (629) | `DeleteDatasets` (474) ← dataset delete route. Before the tx: run leases on every document of the dataset (507) and the token bump in its own fenced tx (521). | **yes** (629) |
| W6 | `ConnectorDAO.RebuildConnector` | `internal/dao/connector.go:294-404` | task(doc) D by `doc_id IN` (330) → document FU (349-352) → document D (362) → knowledgebase U (365-372) → fork_document_config D (375) | `service.RebuildConnector` (`internal/service/connector.go:1127`) ← `POST /:connector_id/rebuild` (`router.go:656`). | no |
| W7 | `InsertDocument` | `internal/service/document/document_crud.go:394-425` | document I (397) → knowledgebase U `doc_num` (405-407) → fork_dataset_profile FU (416, `SnapshotDocumentConfig` → `fork_profile.go:283`) → fork_document_config I (`fork_profile.go:292`) | upload, empty, web, file-manager link, syncer (L18). | no |
| W8 | `deleteDocRecordWithCounters` | `document_crud.go:520-550` | document D (522) → knowledgebase U (533-538) → fork_document_config D (545) | `deleteDocumentFull` (312), 364, `rollbackAddFileFromKBError` (553), `sync_document.go:173`. | no |
| W9 | `ApplyDocCounts` | `document_crud.go:155-190` | document FU (158-160) → document U (169-176) → knowledgebase U (184) | `doc_state.go:78` (every run's completion, before the task's status write), `fork_document.go:384` (purge, under the document lease). | no |
| W10 | `resetDocumentForRun` | `ingestion_task_service.go:280-310` | document FU (283) → document U (286) → knowledgebase U (~302) | run start (318). | no |
| W11 | `clearDocumentAndKBCountersForRerun`; fork document PATCH | `document_parse.go:521-525` → `releaseDocumentCounters` (582-610); `fork_document_update.go:431-444` | document FU (584 / 433) → document U (594 / 439) → knowledgebase U (606) | re-parse; the fork document PATCH. | no |
| W12 | `incrementChunkStats`, `decrementChunkStats` | `internal/service/chunk/chunk.go:1798-1817`, `1833-1852` | document U → knowledgebase U (no FU) | chunk create / delete API. | no |
| W13 | `IngestionTaskDAO.Delete` (manual `Begin`) | `internal/dao/ingestion_task.go:101-181` | ingestion_task plain read (120) → ingestion_task D conditional on status (155-157, refuses when 0 rows) → task(vg) UP marker when the row was COMPLETED (166, `MarkVisualGraphDue`) | `Remove` (`ingestion_task_service.go:557`) ← task delete route; `rollbackCreatedTask` (807). | **yes** (166) |
| W14 | fork dataset update | `internal/service/dataset/fork_routes.go:481-535` | knowledgebase FU (482, `lockAccessibleDatasetForUpdate`, `update.go:551`) → fork_dataset_profile FU (505, `UpdateConfig` → `fork_profile.go:247`, `166`) → task(vg) UP marker (519, when a `visual_graph_*` key changed) → [vision change, `applyInTx` `fork_vision_settings.go:455-476`: fork_dataset_profile U (`WriteVisionState`), `propagateForkVisionSettings` (504-541: document read **without a lock**, then fork_document_config FU + U per unparsed document via `UpdateDocumentConfig`, 532), task UP enrichment markers (`markDatasetEnrichmentDue` 482-490)] → fork_dataset_profile U (`fork_profile.go:269`, a re-touch of the held row) | fork dataset PUT route. | **yes** (519; enrichment 490) |
| W15 | fork dataset create | `fork_routes.go:303-316` | knowledgebase I (304) → knowledgebase U (310) → fork_dataset_profile I (314) | dataset create route. | no |
| W16 | fork document purge, success tx | `internal/ingestion/forkrun/purge.go:145-154` | fork_object_inventory D → (fork_enrichment_decision D) → task(doc) D (types `''`, enrichment, purging) | `PurgeDocument` ← `Guard.Purge` (document delete `document_crud.go:293`, dataset delete `crud.go:512`, admin delete `user_delete.go:243`), the purge sweep (`fork_document.go:369-388`). Always under the document's run lease (L24). | no (deletes the purge-open row) |
| W17 | lab-data importer, `writeSQL` | `internal/forkquery/labdata/importer.go:1078` (phase 1 at 876, phase 2 at 882) | phase 1: knowledgebase I → fork_dataset_profile I → document I; phase 2: ingestion_task I | offline lab import, new rows only. | no |

### A.2 Transactions on exactly one of the five tables (no cycle possible on their own)

knowledgebase only: dataset update (`dataset/update.go:186`, FU at 551; the pagerank and task writes happen after the
commit), `removeParserConfigKeys` and the parser-config migrations (`dao/migration.go:679`,
`ingestion_parser_config_migration.go:290`, `parser_config_migration.go:127`, one table per call).
ingestion_task only: `stopUnstartedTask` (`ingestion_task_service.go:446`), `repairDuplicateIngestionTasks`
(`dao/migration.go:294`). fork_dataset_profile only: `backfillForkDataset` (`dao/migration.go:1459`, then
fork_document_config inserts, L18's subsequence). fork_document_config → task: `WriteParserConfig`
(`fork_document_update.go:452-465`, config FU then enrichment marker UP). fork_document_config only: `applyForkKB`
(484), `applyForkVisionToggle` (578). task only: `BumpPurgeToken` (own fenced tx, `purge.go:208`), `ArmBuild`,
`EndBuild`, `DeleteVisualGraphMarker` (`fork_visual_graph.go:288`, 445, 496), the enrichment `Create`
(`forkrun/enrichment.go:157`; the document is read without a lock), `CreateLedger` (`store.go:52`), the memory task DAO
(`dao/memory_task.go:55, 192, 228, 268`).

### A.3 Transactions on none of the five

`ensureTerminalEvent` (`ingestion_task_service.go:1165`: pipeline_operation_log FU, ingestion_task_log), the log
retention folds (`ingestion_log_retention.go:102, 270`), knowledge compile (`scheduler.go`, `dataset_log.go`,
`wiki_dirty.go`: their own tables), sync tasks (`dao/sync_task.go`), connectors create/link/schedule
(`dao/connector.go:110, 237`, `service/connector.go:323`), files (`file_commit.go`, `file_folder.go`,
`file_upload.go`), tenants, users, agents, memories, chat, bootstrap (explorer sweep, one level of helpers followed).

### A.4 Pairwise orders and the inverted pairs

| Pair | Writers in order A → B | Writers in order B → A | Verdict |
|---|---|---|---|
| document, ingestion_task | W1, W2, W3 (document first) | **W4** (ingestion_task first) | **INVERTED.** The recorded deadlock: W1 holds the document row and waits for the task row W4 holds; W4 then deletes the document row. MySQL 1213. The cycle needs W4 to delete the document W1 holds: a run created for a document of the user, or in one of the user's datasets (`data.documentIDs`, 153-175), while W4 holds its task row (selected by `user_id`, `document_id IN`, `dataset_id IN`, 608-618). A run on a member's surviving document only waits for the task lock and then fails (R2-4), no cycle. |
| document, knowledgebase | W2, W4-W12 (document first, L18) | **W3** (knowledgebase first), W17 (inserts) | **INVERTED, pre-existing L18 gap**, not reachable in the lab (W3 needs a dataset without a profile). W17 inserts new rows offline; no live row is contended. |
| ingestion_task, knowledgebase | W2, W4 | — | consistent (ingestion_task first) |
| ingestion_task, task | W4, W13 (ingestion_task first) | — | consistent |
| task(doc), document | W4, W5, W6 (task first) | — (W16 locks no document; the enrichment `Create` reads it unlocked) | consistent |
| task(doc), fork_object_inventory | W4, W5 (task first) | **W16** (inventory first) | inverted on paper, **serialized by the run lease**: W4 and W5 delete `task(doc)` rows only of documents whose leases they hold (W4 `data.documents`; W5 every document of the dataset); W16 runs under the same document's lease. No concurrent pair exists. |
| knowledgebase / profile, task(vg) | W4, W5, W14 (knowledgebase, profile, then the VG rows) | — | consistent as statements. Residual (speculative, A.5): W4's and W5's early `DELETE … WHERE doc_id IN` on `task` takes next-key locks on the `doc_id` index under REPEATABLE READ; a VG marker INSERT of W14 (which holds the knowledgebase row W4/W5 later want) can wait on such a gap when the kb id sorts next to a deleted document id. |
| fork_document_config, task | `WriteParserConfig`, W4 (config first) | **W14** (the VG marker at 519 before the propagation's config locks at `fork_vision_settings.go:532`) | **INVERTED**, only when one request changes both a `visual_graph_*` key and a vision key (the propagation runs only on a vision change). Cycle shape with W4 (today's and the fixed one both end config → task(vg) marker of a surviving dataset): W14 holds K's marker row and waits for a config row of one of the user's documents W4 has deleted; W4 waits for K's marker (852). Pre-existing; fix in B.2 item 5. |

The VG marker writers (U7) sit in W4, W5, W13, W14 and in the task-only transactions of A.2. None of them locks a row
of the five tables after a `task` row except W14 (the config locks and the profile re-touch after its marker upsert,
the row above).

### A.5 Not verified in this audit

- The lab MySQL isolation level (whether the gap-lock residual above applies; under READ COMMITTED it does not).
- Whether `service.RebuildConnector` holds the old documents' run leases before W6 (not read).
- Same-table order, outside this brief's cross-table scope: W4 deletes documents in chunks of 1000 in
  `data.documentIDs` order (load order, 153-175, not sorted), W2 pages them in id order; two bulk writers on the same
  rows in different orders are the next cycle shape once the ranked one is closed. One `sort.Strings(data.documentIDs)`
  at load time closes it, if picked up.
- Explorer-inferred items: `Transaction(fn)` calls passing a named function value (none found by pattern); W17's
  `ForkProfileDAO.Create` is a plain INSERT (`fork_profile.go:37-39`, confirmed by the auditor).

---

## Part B — Design

### B.1 Canonical lock order

L18's order extended by one rank for `ingestion_task` and one for `task`:

```
document (0) → ingestion_task (1) → knowledgebase (2) → fork_dataset_profile (3)
             → fork_object_inventory (4) → fork_document_config (5) → task (6)
```

Why `ingestion_task` after `document` and not before: W1, W2 and W3 take document first, W3's comment names it as the
upstream convention ("document -> task order, matching ingestion run creation"), and W1 is the hot path of every run.
Only W4 takes the other order, and W4 is already fork-shaped around L18. Why `task` last: W13 (ingestion_task → task)
and W14 (knowledgebase → profile → task) both already end on `task`; the early `task(doc)` deletes of W4/W5/W6 lock rows
no other transaction holds together with a ranked row, so moving them is free.

`task` has one rank. The doc-scoped rows and the VG rows are the same table; the order holds for both.

### B.2 The smallest change, and every writer it reaches

Checked against the order: W1, W7-W13, W15, W16 and every A.2 transaction already comply. The changes:

1. **W4 `deleteDatabaseRows`** (required: the confirmed inversion). Move the block
   `survivingCompletedDatasets` + `ingestion task logs` + `ingestion tasks` (716-729) to after `documents` (745) and
   before `datasets` (793). Move `memory task records` (733) and `document tasks` (736) to after `fork document
   configs` (838) and before `DeleteDatasetRows` (848). The deletes have no foreign keys between them; the marker
   computation does not read documents. Resulting ranked sequence: document, ingestion_task, knowledgebase,
   fork_dataset_profile, fork_object_inventory, fork_document_config, task. Update the comment at 711-715 (it claims
   the order is unchanged "before the L18 rows"; the new claim is "after the document rows, before the knowledgebase
   rows").
2. **W2 `applyForkDatasetParserConfig`** (required once W4 is fixed). Today's per-page interleave (document p1,
   ingestion_task p1, document p2, …) forms a cycle with the fixed W4: W2 holds the page-1 task of a member's
   document (a task W4 selects by `user_id`) and waits for a page-2 document W4 holds; W4 holds that document and
   waits for the task. Fix: drop the per-page task lock (61-69); after the document loop, lock the tasks in one
   chunked statement (`document_id IN` over the collected ids, chunks of 1000, `ORDER BY document_id`), then run the
   non-terminal check. Nothing else moves (knowledgebase, profile, configs follow).
3. **W5 `deleteDataset`** (same rule, cheap, removes the gap-lock residual). Move the two task deletes (581, 592) to
   after `DeleteByDataset` (622), before `DeleteDatasetRows` (629); they can merge with it into one `task` delete
   phase.
4. **W6 `RebuildConnector`** (same rule). Move the task delete (330) to after `DeleteDocumentConfigs` (375).
5. **W14 fork dataset update** (the config/task inversion of A.4). Move the `MarkVisualGraphDue` call (`fork_routes.go:517-523`)
   to the end of the `UpdateConfig` apply callback, after `held.applyInTx` (and after the `change == nil` /
   `held == nil` returns, which must then also mark). Resulting sequence: knowledgebase, fork_dataset_profile,
   [fork_document_config, task (enrichment)], task (vg), fork_dataset_profile (re-touch). The marker still commits
   with the config change.
6. **W3 `applyDatasetParserConfig`** (pre-existing L18 gap, lab-unreachable, upstream code): recorded, not in this
   change. Its fix is W2's shape: scan and lock the documents, lock the tasks, then lock the knowledgebase row and
   resolve the per-family settings in a second pass. Until then the narrowed guard is: the rank pin covers the fork
   path only; W3 stays listed here and in the register note as an open L18 gap.
7. **`locktest`**: `rank` gains `ingestion_task: 1`, `task: 6`, the L18 tables shift by one. The recorder must
   become transaction-aware (B.4), because `ingestion_task` is also written by autocommit statements that today's
   recorder would interleave into a ranked sequence from a different transaction.
8. **L18 text** (`go_lab_rebase_prompt.md:796`): the order gets the two ranks and the W4/W2/W14 writers; the sentence
   "every other writer either takes document then knowledgebase … or locks rows of one ranked table only" gets W3 as
   the known exception. Owned by U15's invariant pass.

Writers reached by the new ranks and unchanged: W1 (already document → ingestion_task), W13 (ingestion_task → task),
`WriteParserConfig` (config → task), W16 (inventory → task).

### B.3 R2-4 — confirmed from code

The interleaving: user U's task T is RUNNING on another member's document D in dataset K, which survives U's deletion
(T is selected by `user_id = U`, 608; D is not in `data.documents`, so W4 holds no lease on D and the parse runs
concurrently).

1. W4 locks T `FOR UPDATE` and reads `status = RUNNING` (`user_delete.go:490-491`); K is not added to `markDue`
   because only `COMPLETED` counts (496). W4 deletes T (727) and commits later.
2. The worker has already landed D's chunks and counts (`ApplyDocCounts`, `doc_state.go:78`) before `completeTask`
   (`ingestion_service.go:978`). `MarkCompleted` → `transition` → `UpdateStatusIfCurrent`: **the statement that
   updates 0 rows** is `UPDATE ingestion_task SET status = 'COMPLETED' WHERE id = ? AND status IN ('RUNNING')`
   (`dao/ingestion_task.go:66-69`). It waits on W4's row lock, runs after the commit against a deleted row, returns
   `RowsAffected = 0` (73).
3. `transition` (710-716) then calls `newTaskStatusConflictError` → `GetTask` → `common.ErrTaskNotFound` (591-592).
   `isTerminalTransitionError` does not match it (`ingestion_service.go:1036-1040`), so `completeTask` retries three
   times with the same result, the body returns false (980), `safeGetTerminal` cannot read the task, the message is
   Nacked, and the redelivery finds no task and Acks ("task … not found, skipping", 576).
4. **No marker is written anywhere on this path.** The completion path never writes one: the evidence `Due` reads is
   the COMPLETED `ingestion_task` row itself (`completedAfter`, `visual_graph_ledger.go:220-226`; `Due` 244), and that row is gone.
   The only marker write for K is W4's, and it is conditional on the status read under the lock being COMPLETED, not on
   any rows-affected. K's chunks changed, K is not due.

So R2-4 holds. The comment above `survivingCompletedDatasets` ("none is deleted unmarked") is true for COMPLETED rows
only. The lock-order change (B.2) does not alter this: the 0-row outcome is the same whichever row W4 locks first.

**Fix** (one function, transactional with the delete): `survivingCompletedDatasets` marks a surviving dataset due when
the locked task is COMPLETED, RUNNING or STOPPING (chunks have landed or may have), and still not for CREATED or
SCHEDULED (nothing landed). Rename it (`survivingDatasetsWithParseEvidence`) and correct its comment. A parse that
would have failed after the delete costs one spurious build; a parse that landed chunks gets its build. The
alternative, a marker write by the worker when its completion update returns 0 rows, was rejected: it is a second
marker writer outside the deleting transaction, it cannot tell admin delete from the other row removals, and it races
dataset delete into an orphan marker that only the sweep cleans.

### B.4 Pins, each with the mutation that kills it

Recorder change first (`internal/dao/locktest/locktest.go`): record only statements whose `Statement.ConnPool`
implements `gorm.TxCommitter` (a transaction; check the interface, not `*sql.Tx`, since `PrepareStmt` mode wraps it in
`PreparedStmtTX`), grouped by that pool's identity; `AssertSequence` checks the sequence of
the one transaction the test ran (or of each, when the test names several). Autocommit statements lock nothing across
statements and are dropped. Add `rank` entries for `ingestion_task` (1) and `task` (6). Existing pins keep their
expected sequences unless their fixture's flow has task rows in the same transaction, in which case they gain the
rank (a loud failure, fixed by the implementer when extending them).

| Pin | Tier | What it asserts | Mutation that must fail it |
|---|---|---|---|
| P1 `TestDeleteUserRowsFollowTheLockOrder` (extend `user_delete_lockorder_test.go`) | unit | sequence `document, ingestion_task, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config, task`; the ad-hoc "visual_graph task after every ranked row" loop becomes redundant and goes | current code: sequence starts `ingestion_task, task, document` (the recorder sees it as soon as the two ranks exist) |
| P2 `TestForkApplyParserConfigLocksAllDocumentsBeforeTasks` | unit | fixture of 201 documents each with a terminal task: sequence `document, ingestion_task, knowledgebase, fork_dataset_profile, fork_document_config` (no parser change, so no document re-touch) | restore the per-page task lock: `document, ingestion_task, document, ingestion_task, …` |
| P3 `TestDeleteDatasetFollowsTheLockOrder` (extend `crud_delete_lockorder_test.go`) with a document task row and a VG marker | unit | `document, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config, task` | current code: `task, document, …` |
| P4 `TestRebuildConnectorFollowsTheLockOrder` (extend `connector_lockorder_test.go`) with a task row of the old document | unit | `document, knowledgebase, fork_document_config, task` | current code: `task, document, …` |
| P5 `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` (twin of `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`, `lock_order_mysql_integration_test.go:42`) | integration (`FORKQUERY_TEST_MYSQL_DSN`) | a GORM callback pauses `deleteDatabaseRows` after its **first statement on a ranked table** (context value + `Statement.Table` ∈ rank); a second goroutine runs `CreateAndEnqueue` (publisher stubbed) for a document whose task W4 selects; the test waits for one row in `performance_schema.data_lock_waits` on `document`, releases, and requires both to finish without 1213 | current code: the first ranked statement is the task lock; `ensureRunIdentity` locks the document and waits for the task; W4 resumes to delete the document: 1213 observed. SQLite cannot show this (database-level lock); say so in the test. |
| P6 `TestDeleteUserMarksSurvivingDatasetDueForRunningParse` | unit | fixture as `user_delete_lockorder_test.go:36-37` but `status = RUNNING` (and a second case STOPPING): after `deleteDatabaseRows`, `team-kb` has a `visual_graph_due` row; CREATED case: no row | drop RUNNING (or STOPPING) from the status set: no marker; add CREATED: a marker where none is wanted |
| P7 `TestCompletionAfterTaskRowDeleteIsNotRetriedAsTransient` (optional, documents today's behaviour) | unit | delete the task row, call `completeOrSettle`: returns `ErrTaskNotFound`, no panic | — (behaviour pin, no code change) |
| P8 `TestForkDatasetUpdateMarksTheVisualGraphAfterTheConfigRows` | unit | one request changing a `visual_graph_*` key and a vision key on a dataset with one unparsed document: sequence `knowledgebase, fork_dataset_profile, fork_document_config, task` (first-touch; the profile re-touch at the end is the known exemption, asserted by a `FirstTouch` variant of the recorder for this pin only) | current code: `knowledgebase, fork_dataset_profile, task, fork_document_config, …` |

A lock-order assertion helper for production code was considered (a per-transaction rank check in a GORM callback,
on by default in tests) and rejected for now: the recorder already does this in the pins, and a runtime check would
need the same transaction grouping plus an exemption for row re-touches (W2's document UPDATE at 170, W14's profile
UPDATE) that it cannot verify without parsing the WHERE clause.

### B.5 Failure states

- W4 after the move: identical rows deleted; a lock wait on a task row now happens after the document rows are held
  (the wait is on a member's completion update at most; a timeout rolls the whole delete back, as today).
- W2 after the hoist: a task created for one of the scanned documents between the scan and the task lock needs the
  document row (W1) and waits for W2; the non-terminal check sees the same rows it would have seen page by page.
- R2-4 fix: a RUNNING parse that later fails leaves a spurious marker → one build on unchanged chunks (bounded by the
  build budget, not by `VisualGraphMaxRetries`, which counts failures). A STOPPING parse whose chunks never landed:
  the same. Both are the conservative side.
- Recorder change: a pin whose flow mixes transactions now fails loudly ("want ≠ got"), never silently.
- P5 without the DSN: skipped, as its template.

### B.6 Impact checked

`codegraph callers` on `ensureRunIdentity` (3: `createAndEnqueueWithKBCache` ×3, `ScheduleCreatedTasks`, one test),
`createAndEnqueueWithKBCache` (`CreateForDocuments`, `CreateAndEnqueue`), `deleteUserData` (`DeleteUser`),
`applyForkDatasetParserConfig` (`ApplyDatasetParserConfig`), `IngestionTaskDAO.Delete` (`Remove`,
`rollbackCreatedTask`, 3 tests), `RebuildConnector` (service → handler → route). `survivingCompletedDatasets`:
one caller (`deleteDatabaseRows:716`, grep). `MarkVisualGraphDue` writers: `user_delete.go:852`, `fork_routes.go:519`,
`dao/ingestion_task.go:166` (grep; no method values). Serena was not run: none of the changed symbols is passed as a
callback or method value (the handlers in the route table are unchanged).

### B.7 Report line

Inverted pairs: (document, ingestion_task) W4 vs W1/W2/W3 — the confirmed deadlock; (fork_document_config, task)
W14 vs W4/`WriteParserConfig` — pre-existing, needs a VG key and a vision key in one request; (document,
knowledgebase) W3 vs L18 — pre-existing, lab-unreachable; (task(doc), inventory) W16 vs W4/W5 — lease-serialized, no
fix. Proposed order: document → ingestion_task → knowledgebase → fork_dataset_profile → fork_object_inventory →
fork_document_config → task; changes in W4 (two block moves), W2 (one hoist), W5 and W6 (task deletes to the end),
W14 (marker upsert to the end of the apply callback), `locktest` (two ranks, transaction grouping). R2-4 confirmed;
fix: the marker for RUNNING and STOPPING rows too, in W4's transaction.
