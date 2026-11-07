# Lock order across document / ingestion_task / task / knowledgebase / fork_dataset_profile, and R2-4

v2, 2026-11-06, after review r1 (`review_lock_order_design_r1.md`, sol: REWORK on B.3, OK WITH FIXES elsewhere).
Branch `spike/go-qdrant-rc1`, HEAD `73a6cbc60`. Audit (Part A) and design (Part B); no code was changed, nothing in
the lab was touched. Inputs: `vg_unit_plan.md` ("Diff review", "Also recorded", R2-4), `vg_followup_design.md` (U7
marker writers), rebase invariant L18 (`docs/develop/go_lab_rebase_prompt.md:796`), L24.

v2 changes (review finding in brackets): B.3 replaced, W4 now refuses instead of marking [F1]; P5 rebuilt [F2];
same-table id order in W4 and the W2 hoist moved into B.2 with pins [F3]; the W14 cycle claim withdrawn, the move kept
as rank conformance [F4]; `WriteParserConfig` and `backfillForkDataset` moved to A.1, W17 completed [F5]; the exact W4
placement and the log-table pair recorded [F6]; P7 pins `completeTask` [F7]; the STOPPING suspicion checked and refuted
(A.6); the rule also refuses FAILED/STOPPED rows whose output the sweep has not yet purged (advisor check on P6b).

Hard facts used: the lab runs the qdrant engine, where every dataset carries a `fork_dataset_profile` row (L18); the
rebase invariant L18 already ranks `document < knowledgebase < fork_dataset_profile < fork_object_inventory <
fork_document_config` and pins it with `internal/dao/locktest` (`locktest.go:20-26`, `Record`, `AssertSequence`);
`ingestion_task` and `task` are not ranked anywhere. The visual-graph ledger (due marker, build row, purge-open row)
and the enrichment markers are rows of the shared `task` table (`internal/dao/visual_graph_ledger.go:17-33`,
`internal/ingestion/forkrun/enrichment_marker.go:18-24`); `task.doc_id` is indexed (`internal/entity/task.go:24`).
No foreign keys or cascades exist on the seven tables (review r1), so statement moves need no FK order.

Method: every `Transaction(func` and manual `Begin()` site under `internal/` and `cmd/` (non-test) was classified by the
tables it writes or row-locks (INSERT, UPDATE, DELETE, `SELECT … FOR UPDATE`; a plain read is a consistent read and
locks nothing). The fork, dataset, document, ingestion-task, admin and VG sites were read in full by the auditor; the
remaining ~60 sites were swept by the `explorer` agent and touch at most one of the five tables (A.3); review r1
re-swept all 134 `Transaction(` sites and the three named-function-value transactions (`FencedTransaction`,
`SystemSettingsDAO.Transaction`, `TenantModelInstanceDAO.Create`: task-only or none of the seven). Caller paths come
from `codegraph callers`. Autocommit statements are out of scope: a single statement holds no lock across another
statement and cannot close a cycle on its own.

---

## Part A — Enumeration

### A.1 Transactions that lock rows of two or more of the five tables

Verbs: `FU` = `SELECT … FOR UPDATE`, `I`/`U`/`D` = INSERT/UPDATE/DELETE, `UP` = INSERT … ON DUPLICATE KEY UPDATE.
`task(doc)` = `task` rows keyed by a document id (range ledger, enrichment, purge-open, document tasks);
`task(vg)` = the dataset's visual-graph rows (`doc_id` = kb id). "VG writer" = the transaction contains a visual-graph
or enrichment marker write (U7).

| # | Writer | file:line | Lock sequence (ranked tables only, statement order) | Reached from | VG writer |
|---|---|---|---|---|---|
| W1 | `ensureRunIdentity` | `internal/service/ingestion_task_service.go:931-973` | document FU (932, `DocumentDAO.GetByIDForUpdate`, `dao/document.go:59`) → ingestion_task FU (936, `dao/ingestion_task.go:235-241`) → ingestion_task U `pipeline_log_id` (964) | `createAndEnqueueWithKBCache` (739, 762, 782) ← `CreateForDocuments` (186) ← `IngestDocuments` (`document_ingest.go:22`, the parse/run request; **no fork run lease on this path**: the lease is taken only by the re-parse/reset path, `document_parse.go:448`) and `CreateAndEnqueue` (722); `ScheduleCreatedTasks` (857) ← ingestor start (`ingestion_service.go:281`). | no |
| W2 | `applyForkDatasetParserConfig` | `internal/service/document/fork_apply_parser_config.go:43-176` | document FU, paged 200 by id (48-50) → ingestion_task FU per page, `ORDER BY document_id` (61-63) → [next page: document FU → ingestion_task FU] → knowledgebase FU (76-78) → fork_dataset_profile FU (85, `LockProfileConfig` → `dao/fork_profile.go:197`, `166`) → fork_document_config FU + U per document (134, `UpdateDocumentConfig` → `fork_profile.go:318`) → document U `parser_id` (170, a re-touch of a row held since the loop) | `ApplyDatasetParserConfig` (`document_apply_parser_config.go:46`) when the dataset has a profile ← the apply-parser-config route. Every lab dataset. | no |
| W3 | `applyDatasetParserConfig` (non-fork) | `internal/service/document/document_apply_parser_config.go:50-183` | knowledgebase FU (52-53) → document FU, paged (98-100) → ingestion_task FU per page (113-115) → document U (166-170) | `ApplyDatasetParserConfig:46` when the dataset has no profile. **Not reachable in the lab** (qdrant datasets all carry a profile); live on other engines. | no |
| W4 | admin user delete, `deleteDatabaseRows` | `internal/admin/user_delete.go:516-925` (tx at 94) | ingestion_task FU (716 → `survivingCompletedDatasets` 490-491, pluck order, chunks of 1000, `ORDER BY id` within a chunk) → ingestion_task_log D (721, 724) → ingestion_task D (727) → task(doc) D by id (733, memory task records) and by `doc_id IN` (736) → document D (745, `data.documentIDs` in load order, chunks of 1000) → pipeline_operation_log D (784-790) → knowledgebase D (793) → knowledgebase U counters, id order (817-823) → fork_dataset_profile D (826) → fork_object_inventory D (829, 832) → fork_document_config D (835, 838) → task(vg) D (848, `DeleteDatasetRows`) → task(vg) UP marker (852, `MarkVisualGraphDue`; reads the profile without a lock, `visual_graph_ledger.go:169-170`) | `deleteUserData` (66) ← `admin.Service.DeleteUser` (`internal/admin/service.go:357`) ← admin route. Before the tx: run leases on the user's own fork documents only (`guardForkDocuments`, 429-466: `data.documents` = documents the user created or in the user's datasets), then the external deletes (86). | **yes** (852, 848) |
| W5 | dataset delete, `deleteDataset` tx | `internal/service/dataset/crud.go:578-635` | task D by id (581, index tasks) → task(doc) D by `doc_id IN` (592) → document D (603) → knowledgebase D (619) → fork_dataset_profile D, fork_object_inventory D, fork_document_config D (622, `DeleteByDataset`, `fork_profile.go:389-397`) → task(vg) D (629) | `DeleteDatasets` (474) ← dataset delete route. Before the tx: run leases on every document of the dataset (507) and the token bump in its own fenced tx (521). | **yes** (629) |
| W6 | `ConnectorDAO.RebuildConnector` | `internal/dao/connector.go:294-404` | task(doc) D by `doc_id IN` (330) → document FU (349-352) → document D (362) → knowledgebase U (365-372) → fork_document_config D (375) | `service.RebuildConnector` (`internal/service/connector.go:1127`) ← `POST /:connector_id/rebuild` (`router.go:656`). The old documents' run leases are held across it (`service/connector.go:1121-1124`, `1259-1263`; review r1). | no |
| W7 | `InsertDocument` | `internal/service/document/document_crud.go:394-425` | document I (397) → knowledgebase U `doc_num` (405-407) → fork_dataset_profile FU (416, `SnapshotDocumentConfig` → `fork_profile.go:283`) → fork_document_config I (`fork_profile.go:292`) | upload, empty, web, file-manager link, syncer (L18). | no |
| W8 | `deleteDocRecordWithCounters` | `document_crud.go:520-550` | document D (522) → knowledgebase U (533-538) → fork_document_config D (545) | `deleteDocumentFull` (312), 364, `rollbackAddFileFromKBError` (553), `sync_document.go:173`. | no |
| W9 | `ApplyDocCounts` | `document_crud.go:155-190` | document FU (158-160) → document U (169-176) → knowledgebase U (184) | `doc_state.go:78` (every run's completion, before the task's status write), `fork_document.go:384` (purge, under the document lease). | no |
| W10 | `resetDocumentForRun` | `ingestion_task_service.go:280-310` | document FU (283) → document U (286) → knowledgebase U (~302) | run start (318). | no |
| W11 | `clearDocumentAndKBCountersForRerun`; fork document PATCH | `document_parse.go:521-525` → `releaseDocumentCounters` (582-610); `fork_document_update.go:431-444` | document FU (584 / 433) → document U (594 / 439) → knowledgebase U (606) | re-parse; the fork document PATCH. | no |
| W12 | `incrementChunkStats`, `decrementChunkStats` | `internal/service/chunk/chunk.go:1798-1817`, `1833-1852` | document U → knowledgebase U (no FU) | chunk create / delete API. | no |
| W13 | `IngestionTaskDAO.Delete` (manual `Begin`) | `internal/dao/ingestion_task.go:101-181` | ingestion_task plain read (120) → ingestion_task D conditional on status (155-157, refuses when 0 rows; **refuses an executing row outright**, 178-180) → task(vg) UP marker when the row was COMPLETED (166, `MarkVisualGraphDue`) | `Remove` (`ingestion_task_service.go:557`) ← task delete route; `rollbackCreatedTask` (807). | **yes** (166) |
| W14 | fork dataset update | `internal/service/dataset/fork_routes.go:481-535` | knowledgebase FU (482, `lockAccessibleDatasetForUpdate`, `update.go:551`) → fork_dataset_profile FU (505, `UpdateConfig` → `fork_profile.go:247`, `166`) → task(vg) UP marker (519, when a `visual_graph_*` key changed) → [vision change, `applyInTx` `fork_vision_settings.go:455-476`: fork_dataset_profile U (`WriteVisionState`), `propagateForkVisionSettings` (504-541: document read without a lock, then fork_document_config FU + U per unparsed document, 532), task UP enrichment markers (`markDatasetEnrichmentDue` 482-490)] → fork_dataset_profile U (`fork_profile.go:269`, a re-touch of the held row) | fork dataset PUT route. | **yes** (519; enrichment 490) |
| W15 | fork dataset create | `fork_routes.go:303-316` | knowledgebase I (304) → knowledgebase U (310) → fork_dataset_profile I (314) | dataset create route. | no |
| W16 | fork document purge, success tx | `internal/ingestion/forkrun/purge.go:145-154` | fork_object_inventory D → (fork_enrichment_decision D) → task(doc) D (types `''`, enrichment, purging) | `PurgeDocument` ← `Guard.Purge` (document delete `document_crud.go:293`, dataset delete `crud.go:512`, admin delete `user_delete.go:243`), the purge sweep (`fork_document.go:369-388`). Always under the document's run lease (L24). | no (deletes the purge-open row) |
| W17 | lab-data importer, `writeSQL` | `internal/forkquery/labdata/importer.go:1078` (phase 1 at 876, phase 2 at 882) | phase 1: knowledgebase I (654) → fork_dataset_profile I (655-656) → per document: document I (667), fork_document_config I (668); phase 2: ingestion_task I (725, with its pipeline log and events) → fork_object_inventory I (743) | offline lab import, new rows only; no live row is contended. | no |
| W18 | `WriteParserConfig` (fork document PATCH effect) | `fork_document_update.go:452-465` → `UpdateDocumentConfig` (`fork_profile.go:313-`) | fork_document_config FU + U → task(doc) UP enrichment marker (459, `MarkEnrichmentDue`, when an enrichment key changed) | the fork document PATCH. | **yes** (enrichment) |
| W19 | `backfillForkDataset` (migration) | `dao/migration.go:1459-1505` | fork_dataset_profile FU (1465) → fork_dataset_profile U (`UpdateConfig`, 1487) → fork_document_config I per document (`SnapshotDocumentConfig`, 1501) | `--migrate`, app stopped. | no |

### A.2 Transactions on exactly one of the five tables (no cycle possible on their own)

knowledgebase only: dataset update (`dataset/update.go:186`, FU at 551; the pagerank and task writes happen after the
commit), `removeParserConfigKeys` and the parser-config migrations (`dao/migration.go:679`,
`ingestion_parser_config_migration.go:290`, `parser_config_migration.go:127`, one table per call).
ingestion_task only: `stopUnstartedTask` (`ingestion_task_service.go:446`), `repairDuplicateIngestionTasks`
(`dao/migration.go:294`). fork_document_config only: `applyForkKB` (`fork_document_update.go:484`),
`applyForkVisionToggle` (578). task only: `BumpPurgeToken` (own fenced tx, `purge.go:208`), `ArmBuild`, `EndBuild`,
`DeleteVisualGraphMarker` (`fork_visual_graph.go:288`, 445, 496), the enrichment `Create` (`forkrun/enrichment.go:157`;
the document is read without a lock), `CreateLedger` (`store.go:52`), the memory task DAO (`dao/memory_task.go:55, 192,
228, 268`).

### A.3 Transactions on none of the five

`ensureTerminalEvent` (`ingestion_task_service.go:1165-1181`: pipeline_operation_log FU, then ingestion_task_log I; see
A.6 for its pair with W4), the log retention folds (`ingestion_log_retention.go:102, 270`), knowledge compile
(`scheduler.go`, `dataset_log.go`, `wiki_dirty.go`: their own tables), sync tasks (`dao/sync_task.go`), connectors
create/link/schedule (`dao/connector.go:110, 237`, `service/connector.go:323`), files (`file_commit.go`,
`file_folder.go`, `file_upload.go`), tenants, users, agents, memories, chat, bootstrap (explorer sweep, one level of
helpers followed; review r1 re-swept).

### A.4 Pairwise orders and the inverted pairs

| Pair | Writers in order A → B | Writers in order B → A | Verdict |
|---|---|---|---|
| document, ingestion_task | W1, W2, W3 (document first) | **W4** (ingestion_task first) | **INVERTED.** The recorded deadlock: W1 holds the document row and waits for the task row W4 holds; W4 then deletes the document row. MySQL 1213. The cycle needs W4 to delete the document W1 holds: a run requested for a document of the user, or in one of the user's datasets (`data.documentIDs`, 153-175), while W4 holds its task row (selected by `user_id`, `document_id IN`, `dataset_id IN`, 608-618). **Reachable in the lab**: the parse request (`StartIngestionTask`, `handler/document.go:1474` → `IngestDocuments`, `document_ingest.go:21-28` → `CreateForDocuments`) holds no `forkrun.Guard` anywhere on the chain (the handler file has none; the leased path is the re-parse/reset at `document_parse.go:448`), so W4's leases on the user's documents do not keep it out; `ScheduleCreatedTasks` at ingestor start is unleased too. A run on a member's surviving document only waits for the task lock and then fails (R2-4), no cycle. |
| document, knowledgebase | W2, W4-W12 (document first, L18) | **W3** (knowledgebase first), W17 (inserts) | **INVERTED, pre-existing L18 gap**, not reachable in the lab (W3 needs a dataset without a profile). W17 inserts new rows offline; no live row is contended. |
| ingestion_task, knowledgebase | W2, W4 | — | consistent (ingestion_task first) |
| ingestion_task, task | W4, W13 (ingestion_task first) | — | consistent |
| task(doc), document | W4, W5, W6 (task first) | — (W16 locks no document; the enrichment `Create` reads it unlocked) | consistent |
| task(doc), fork_object_inventory | W4, W5 (task first) | **W16** (inventory first) | inverted on paper, **serialized by the run lease**: W4 and W5 delete `task(doc)` rows only of documents whose leases they hold (W4 `data.documents`; W5 every document of the dataset); W16 runs under the same document's lease. No concurrent pair exists. |
| knowledgebase / profile, task(vg) | W4, W5, W14 (knowledgebase, profile, then the VG rows) | — | consistent as statements. Residual (SUSPECTED, A.6): W4's and W5's early `DELETE … WHERE doc_id IN` on `task` takes next-key locks on the `doc_id` index under REPEATABLE READ; a VG marker INSERT of W14 (which holds the knowledgebase row W4/W5 later want) can wait on such a gap when the kb id sorts next to a deleted document id. Closed by B.2 items 3-4 (the task deletes move after the knowledgebase row). |
| fork_document_config, task | W18, W4 (config first) | **W14** (the VG marker at 519 before the propagation's config locks at `fork_vision_settings.go:532`) | **rank violation, no cycle** [F4]: W14 holds K's knowledgebase row before its marker and config rows, and W4 deletes or counter-updates K's knowledgebase row (793, 817-823) before K's config rows and marker, so whichever holds K serializes the other; W18 holds no knowledgebase row and wants a document's enrichment marker, never K's VG marker. The move in B.2 item 5 is rank conformance only. |

The VG marker writers (U7) sit in W4, W5, W13, W14, W18 and in the task-only transactions of A.2.

### A.5 Verified by review r1 (closing v1's open items)

- W6 holds the old documents' run leases (`service/connector.go:1121-1124` defers `forkGuard.Release()` after
  `deleteConnectorDocumentChunks`, which guards at 1259 and purges at 1263).
- No FK/cascade on the seven tables (`constraint:` only in `entity/conversation_history.go`).
- Isolation level: no `transaction_isolation` override in `docker/`, `internal/dao`, `internal/server`, `conf`; the
  lab runs MySQL's default REPEATABLE READ unless the server config sets it (SUSPECTED; one `SELECT
  @@transaction_isolation` on the lab settles it, not run while the 16 h build is live). The gap-lock residual and the
  log-table pair (A.6) therefore likely apply.
- W17's `ForkProfileDAO.Create` is a plain INSERT (`fork_profile.go:37-39`).

### A.6 Recorded, not changed by this design

- **Log-table pair (SUSPECTED, lab-only Go code, stays out of the production register)** [F6]: `ensureTerminalEvent`
  locks pipeline_operation_log FU then inserts ingestion_task_log (`ingestion_task_service.go:1165-1181`); W4 deletes
  ingestion_task_log by `pipeline_log_id` (724) before pipeline_operation_log (784-790, and all tenant logs at 876 when
  the user owns a tenant). Under REPEATABLE READ an API-side terminal write for one of those logs while W4 runs can
  close a cycle. B.2 item 1 places the moved ingestion-task block ahead of the pipeline-log deletes so that W1's
  `CreateOpenLog` (960, after its task lock) does not add a second inversion. Fix sketch, not in this change: move W4's
  `ingestion task logs by pipeline_log_id` delete (724) after the pipeline-log deletes (790), or rank
  `pipeline_operation_log < ingestion_task_log` after `ingestion_task` in `locktest`.
- **W3** (A.4 row 2): fix sketched in B.2 item 6, deferred.
- **STOPPING suspicion: refuted for fork datasets.** The review suspected that a STOPPING run whose chunks landed ends
  STOPPED (`settleToTerminal`, `ingestion_service.go:1048-1063`; `markStopped` 872-895 deletes nothing) and is never VG
  evidence (`completedAfter` counts COMPLETED only). Checked: the purge sweep selects every fork document that has a
  range-ledger row (`task_type = ''`, written by `CreateLedger` when a range landed) and whose ingestion task is FAILED
  or STOPPED (`forkPurgeCandidates`, `fork_document.go`, `status IN (FAILED, STOPPED)`), purges its chunks, images and
  ledger under the document's lease (`purgeForkDocument`, 369-388) and bumps the dataset's purge token, which writes
  the due marker (U4: every purge writes `visual_graph_due`). So a stopped or failed fork run's partial chunks never stay
  in the index without a marker **while its FAILED/STOPPED row exists**: the sweep's trigger is that row (or a
  `visual_graph_purging` row, which exists only once a purge has started). Not a gap by itself. Non-fork datasets
  have no purge sweep and no VG, so nothing to cover.
- **Deleting a FAILED/STOPPED row with unpurged output removes the sweep's trigger (pre-existing).** W13 `Remove`
  deletes FAILED and STOPPED rows (`ingestion_task.go:140-157`), and W4 deletes U's FAILED/STOPPED task on a member's
  unleased document D in a surviving dataset without purging D (`guardForkDocuments` leases and purges `data.documents`
  only). After the delete, D's partial chunks and images stay in the index with no marker and no row the sweep selects.
  W4's share is closed by the B.3 rule (refuse while the output is unpurged); W13's share is recorded here as a
  pre-existing lab defect with the same fix shape (refuse a FAILED/STOPPED row whose document still has `task_type =
  ''` rows, "retry after the sweep"), not in this change.
- The `task.doc_id` gap-lock residual (A.4 row 7) is closed by B.2 items 3-4; recorded here for the isolation-level
  caveat only.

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
Only W4 takes the other order, and W4 is already fork-shaped around L18. Why `task` last: W13 (ingestion_task → task),
W14 (knowledgebase → profile → task) and W18 (config → task) already end on `task`; the early `task(doc)` deletes of
W4/W5/W6 lock rows no other transaction holds together with a ranked row, so moving them is free.

`task` has one rank. The doc-scoped rows and the VG rows are the same table; the order holds for both. Within a
table, bulk writers lock rows in primary-key order (B.2 item 7).

### B.2 The smallest change, and every writer it reaches

Checked against the order: W1, W7-W13, W15-W19 and every A.2 transaction already comply. The changes:

1. **W4 `deleteDatabaseRows`** (required: the confirmed inversion). Move the block
   `survivingCompletedDatasets` + `ingestion task logs` (by `task_id` and by `pipeline_log_id`) + `ingestion tasks`
   (716-729) to **immediately after `documents` (745), ahead of the file-commit deletes (748-760) and the
   pipeline-log deletes (784-790)**. Move `memory task records` (733) and `document tasks` (736) to after `fork
   document configs` (838) and before `DeleteDatasetRows` (848). No FK between them; the marker computation does not
   read documents. Resulting ranked sequence: document, ingestion_task, knowledgebase, fork_dataset_profile,
   fork_object_inventory, fork_document_config, task. Update the comment at 711-715.
2. **W2 `applyForkDatasetParserConfig`** (required once W4 is fixed). Today's per-page interleave (document p1,
   ingestion_task p1, document p2, …) forms a cycle with the fixed W4: W2 holds the page-1 task of a member's
   document (a task W4 selects by `user_id`) and waits for a page-2 document W4 holds; W4 holds that document and
   waits for the task. Fix: drop the per-page task lock (61-69); after the document loop, read the task ids of the
   collected documents without a lock (`Pluck("id")` over `document_id IN`), sort them, then lock them in chunks of
   1000 with `WHERE id IN ? ORDER BY id` and run the non-terminal check on the locked rows [F3]. A task created
   between the read and the lock belongs to a document W2 holds, so it waits (W1 locks the document first).
3. **W5 `deleteDataset`** (same rule; closes the gap-lock residual). Move the two task deletes (581, 592) to after
   `DeleteByDataset` (622), before `DeleteDatasetRows` (629); they can merge with it into one `task` delete phase.
   The purge-open comment at 625-627 still holds.
4. **W6 `RebuildConnector`** (same rule). Move the task delete (330) to after `DeleteDocumentConfigs` (375).
5. **W14 fork dataset update** (rank conformance only, no deadlock [F4]). Move the `MarkVisualGraphDue` call
   (`fork_routes.go:517-523`) to the end of the `UpdateConfig` apply callback, after `held.applyInTx` (and after the
   `change == nil` / `held == nil` returns, which must then also mark). Resulting sequence: knowledgebase,
   fork_dataset_profile, [fork_document_config, task (enrichment)], task (vg), fork_dataset_profile (re-touch). The
   marker still commits with the config change.
6. **W3 `applyDatasetParserConfig`** (pre-existing L18 gap, lab-unreachable, upstream code): recorded (A.6), not in
   this change. Its fix is W2's shape: scan and lock the documents, lock the tasks, then lock the knowledgebase row and
   resolve the per-family settings in a second pass. Until then the narrowed guard is: the rank pin covers the fork
   path only.
7. **Same-table order** [F3]: `sort.Strings(data.documentIDs)` once after it is built (`user_delete.go:173-175`) and
   `sort.Strings(ingestionTaskIDs)` after the pluck (608-618), so W4's chunked deletes and task locks walk primary-key
   order, as W2's document pages (`ORDER BY id`) and its hoisted task lock (item 2) do. Case closed: a user with more
   than 1000 documents (document chunks in load order vs W2's id order), and U's tasks on a member's documents in K
   (W4 by task id vs W2 by document id — the task-index case is SUSPECTED, it depends on the scan plan; sorting both
   sides by id removes the question).
8. **`locktest`**: `rank` gains `ingestion_task: 1`, `task: 6`, the L18 tables shift by one; `AssertSequence`'s
   error text names the seven tables. The recorder becomes transaction-aware (B.4), because `ingestion_task` is also
   written by autocommit statements that today's recorder would interleave into a ranked sequence from a different
   transaction.
9. **L18 text** (`go_lab_rebase_prompt.md:796`): the order gets the two ranks and the W4/W2/W14 writers, the id-order
   rule, and W3 as the known exception. Owned by U15's invariant pass.

Writers reached by the new ranks and unchanged: W1 (document → ingestion_task), W13 (ingestion_task → task), W18
(config → task), W16 (inventory → task), W19 (profile → config).

### B.3 R2-4 — confirmed from code; the rule is "W4 refuses while a task it would delete is executing"

**Diagnosis (unchanged from v1, verified by review r1).** User U's task T is RUNNING on another member's document D in
dataset K, which survives U's deletion (T is selected by `user_id = U`, 608; D is not in `data.documents`, so W4 holds
no lease on D and the parse runs concurrently).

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
   the COMPLETED `ingestion_task` row itself (`completedAfter`, `visual_graph_ledger.go:220-226`; `Due` 244), and that
   row is gone. The only marker write for K is W4's, conditional on the status read under the lock being COMPLETED.

**Why v1's fix (mark RUNNING/STOPPING due) was wrong** [F1]. The marker is consumed too early: once W4 deletes T, the
VG gate's `parsing` term (an active `ingestion_task` of the dataset, `fork_visual_graph.go:190`) is false, the sweep
builds and a successful build consumes the marker revision (`EndBuild`, `visual_graph_ledger.go:393-398`); meanwhile
the orphaned worker keeps landing chunks (its cancel check returns false on a missing task,
`ingestion_service.go:1159-1171`) and its completion updates 0 rows. Nothing covers the late chunks.

**Rule (v2, final).** Admin user delete refuses while any ingestion task it would delete is
(a) RUNNING or STOPPING, as W13 refuses an executing row (`ingestion_task.go:178-180`), or
(b) FAILED or STOPPED with output the purge sweep has not yet removed: its document still has range-ledger rows
(`task` rows with `task_type = ''` and `doc_id` = the document) and is not purged by W4 itself (not in
`data.documents`); see A.6, the row is the sweep's only trigger.
Only COMPLETED, CREATED, SCHEDULED and purged FAILED/STOPPED rows are deleted; the COMPLETED-only marker (496) stays
correct, because a parse that would have become evidence is never removed and partial output keeps its sweep trigger.
Engine-independent (no lease needed; L24 leases exist only for profile datasets). In practice the refused rows are
exactly the surviving-dataset member tasks: a task on a document W4 leases cannot be RUNNING (the worker leases before
RUNNING, L24, and W4 holds the guard) and its output is purged by the guard before the transaction (W16 deletes the
range rows), so the check needs no dataset filter; the message names the dataset anyway. Case (b) clears itself: the
sweep runs every 30 s (`forkSweepInterval`, `fork_document.go:261`) and purges under the document's lease.

Two checks, same message:
- **Pre-check** in `deleteUserData` before `guardForkDocuments`/`deleteExternalData` (66-86): a plain read of the
  tasks W4 would delete (the pluck of 608-618, hoisted into `loadUserDeletionData`) joined to the range rows of their
  documents; refuse on (a) or (b) before any external object or chunk is removed.
- **Authoritative check** under the row lock in the transaction: `survivingCompletedDatasets` becomes
  `lockDeletedTasks(ctx, tx, taskIDs, deleted) (markDue []string, err error)`: it locks the rows as today, re-reads
  the range rows of the FAILED/STOPPED ones, refuses on (a) or (b) (a task that started, or a purge that has not
  landed, since the pre-check), and returns the surviving datasets of the COMPLETED rows. The refusal rolls the whole
  transaction back.

**Operator-visible behaviour.** `DeleteUser` returns, and the admin API/CLI shows:
`failed to delete user data: user <email> has <n> ingestion task(s) that cannot be removed yet: task <id> (dataset
<name/id>, status RUNNING), task <id> (dataset <name/id>, status FAILED, output not yet purged), …; wait for them to
finish or be purged, then retry the delete`. What the admin does: for (b), wait one sweep interval and retry. For (a),
wait for the parse to end (bounded by its run budget); the stop route is owner-bound (`RequestStopMany`,
`ingestion_task_service.go:203-212`, "task does not belong to the user"), so nobody else can stop a deactivated user's
task; the escape hatch is to reactivate the user, stop the task as that user (STOPPING, finalized STOPPED by the worker
or by `TransitionTaskToRunning`'s stop branch on redelivery), deactivate, and retry. A retry after the in-transaction
refusal is safe: the transaction rolled back, and the external deletes are idempotent (`ObjectExists`/"already
missing" warnings, chunk deletes by id); the pre-check makes that case rare.

**Worker-side marker: unnecessary after the refusal.** It was rejected in v1 as a second writer; re-checked against
the facts [F1]: with W4 refusing, no live path deletes a RUNNING or STOPPING row: W13 refuses executing rows
(178-180); W5 and W6 hold every affected document's run lease, so no run is executing on their rows (the worker takes
the lease before RUNNING); `resetDocumentTasks` deletes terminal rows only (`DeleteIfTerminal`,
`document_parse.go:563`); `repairDuplicateIngestionTasks` is a migration. A completion update can no longer hit a
deleted RUNNING row, so there is nothing for the worker to cover.

The lock-order change (B.2) does not alter R2-4 either way: the 0-row outcome is the same whichever row W4 locks
first; only the refusal closes it.

### B.4 Pins, each with the mutation that kills it

Recorder change first (`internal/dao/locktest/locktest.go`): record only statements whose `Statement.ConnPool`
implements `gorm.TxCommitter` (a transaction; check the interface, not `*sql.Tx`, since `PrepareStmt` mode wraps it in
`PreparedStmtTX`), grouped by that pool's identity; `AssertSequence` checks the sequence of the one transaction the
test ran (or of each, when the test names several). Autocommit statements lock nothing across statements and are
dropped. Add `rank` entries for `ingestion_task` (1) and `task` (6). Existing pins (9 tests in 7 files, review r1)
keep their expected sequences unless their fixture's flow has task rows in the same transaction, in which case they
gain the rank (a loud failure, fixed by the implementer when extending them).

| Pin | Tier | What it asserts | Mutation that must fail it |
|---|---|---|---|
| P1 `TestDeleteUserRowsFollowTheLockOrder` (extend `user_delete_lockorder_test.go`) | unit | sequence `document, ingestion_task, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config, task`; the ad-hoc "visual_graph task after every ranked row" loop becomes redundant and goes | current code: sequence starts `ingestion_task, task, document` |
| P2 `TestForkApplyParserConfigLocksAllDocumentsBeforeTasks` | unit | fixture of 201 documents each with a terminal task: sequence `document, ingestion_task, knowledgebase, fork_dataset_profile, fork_document_config` (no parser change, so no document re-touch); a query callback captures the task lock statement: `WHERE id IN` with sorted vars, `ORDER BY id` | restore the per-page task lock: `document, ingestion_task, document, ingestion_task, …`; lock by `document_id`: the captured statement fails |
| P3 `TestDeleteDatasetFollowsTheLockOrder` (extend `crud_delete_lockorder_test.go`) with a document task row and a VG marker | unit | `document, knowledgebase, fork_dataset_profile, fork_object_inventory, fork_document_config, task` | current code: `task, document, …` |
| P4 `TestRebuildConnectorFollowsTheLockOrder` (extend `connector_lockorder_test.go`) with a task row of the old document | unit | `document, knowledgebase, fork_document_config, task` | current code: `task, document, …` |
| P5 `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` (twin of `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL`, `lock_order_mysql_integration_test.go:42-175`) [F2] | integration (`FORKQUERY_TEST_MYSQL_DSN`) | Fixture: user U owning a **non-fork** dataset K (no profile row, so no guard/purge/engine stubs; the DB order is the same for a fork dataset, whose run request takes no lease either, A.4 row 1) with document D created by U and a CREATED task T of U on D. Pause: a callback registered on the recorder's callback set (create/update/delete + locking query) fires on the first statement of `deleteDatabaseRows` whose `Statement.Table` is ranked (context value marks the admin goroutine), so the plain `Pluck` of `ingestion_task` (608-618) cannot trigger it. Race: a second goroutine runs `CreateAndEnqueue` (publisher stubbed) for T, which reaches `ensureRunIdentity` with no lease in between (`createAndEnqueueWithKBCache` 728-795 takes none). Rendezvous: poll `performance_schema.data_lock_waits` joined to `data_locks` for any wait with `OBJECT_SCHEMA` = the test schema (any table), 200 × 50 ms; "never waited" fails. Then release. Expected on the fixed code: W4 paused after `document D`; the run waits on D; after release W4 locks T (free), deletes, commits; the run's document FU finds no row, `CreateAndEnqueue` returns a wrapped `gorm.ErrRecordNotFound`; `deleteErr == nil`; no 1213 in either error. | current code: W4 pauses after the task FU; the run locks D and waits on T (rendezvous satisfied); after release W4's document delete waits on D: MySQL kills one side with 1213 (asserted absent on both errors), or, if the pause point misses, the rendezvous times out. SQLite cannot show this (database-level lock); the test says so. |
| P6a `TestDeleteUserRefusesWhileAMemberParseIsRunning` | unit | fixture as `user_delete_lockorder_test.go:36-37` with `status = RUNNING` (second case STOPPING): `deleteDatabaseRows` returns an error naming `joined-task` and `team-kb`; row counts of every table are unchanged (the transaction rolled back); `deleteUserData` with the engine/storage stubs of the existing tests (`s.deleteEngine`, `s.deleteStorage`) records no engine or storage delete call (the pre-check fired first) | drop RUNNING (or STOPPING) from the refusal set: the delete succeeds; drop the pre-check: a stub delete call is recorded |
| P6b `TestDeleteUserDeletesQueuedAndTerminalMemberTasks` | unit | COMPLETED member task in `team-kb`: deleted and `team-kb` gets its `visual_graph_due` row; CREATED and SCHEDULED: deleted, no marker; FAILED/STOPPED whose document has **no** range-ledger row: deleted, no marker; FAILED/STOPPED whose document (not in `data.documents`) still has a `task_type = ''` row: **refused**, naming the task and "output not yet purged"; the same FAILED row on a document in `data.documents`: deleted (W4 purges it) | add CREATED to the marker set: a marker where none is wanted; drop COMPLETED: no marker; drop rule (b): the unpurged FAILED row is deleted |
| P6c `TestRefusedDeleteKeepsTheParseAsVisualGraphEvidence` (the "through build consumption and a late chunk write" pin) | unit | RUNNING member task T in `team-kb`, no marker, a build row whose `built_through_ms` is before T's `update_time`. Sequence: (1) `deleteDatabaseRows` is refused; (2) the sweep's gate for `team-kb` still reports `parsing = true` (`visualGraphGateRows`), so no build is armed and nothing consumes a marker; (3) the worker's completion `UpdateStatusIfCurrent(T, [RUNNING], COMPLETED)` affects 1 row; (4) `Due(team-kb)` is true via `completedAfter`. With the v1 mutant (delete T and mark due): (2) `parsing = false`, a simulated successful `EndBuild` consumes the marker, (3) affects 0 rows, (4) `Due` is false — the gap the review described | the v1 variant (mark RUNNING due instead of refusing) fails at (3) and (4) |
| P7 `TestCompleteTaskRetriesThenReturnsNotFound` [F7] | unit | delete the task row, call `completeTask` (not `completeOrSettle`): a query callback counts SELECTs on `ingestion_task` by task id = 3 (one `GetTask` per attempt; no UPDATE runs, since `MarkCompleted` fails on the read); the error is `common.ErrTaskNotFound`; no panic | `backoff.WithMaxTries(1)`: count 1; treating not-found as terminal: nil error |
| P8 `TestForkDatasetUpdateMarksTheVisualGraphAfterTheConfigRows` | unit | one request changing a `visual_graph_*` key and a vision key on a dataset with one unparsed document: first-touch order `knowledgebase, fork_dataset_profile, fork_document_config, task` (the profile re-touch at the end is the known exemption, asserted by a `FirstTouch` variant of the recorder for this pin only) | current code: `knowledgebase, fork_dataset_profile, task, fork_document_config, …` |
| P9 `TestDeleteUserLocksRowsInIdOrder` [F3] | unit | fixture inserts three documents and three tasks whose load order (create_time) is the reverse of their ids; callbacks capture the `Vars` of the `document` delete and of the `ingestion_task` FU: each sorted ascending | remove either `sort.Strings` |

A lock-order assertion helper for production code was considered (a per-transaction rank check in a GORM callback,
on by default in tests) and rejected: the recorder already does this in the pins, and a runtime check would need the
same transaction grouping plus an exemption for row re-touches (W2's document UPDATE at 170, W14's profile UPDATE)
that it cannot verify without parsing the WHERE clause.

### B.5 Failure states

- W4 after the moves: identical rows deleted; a lock wait on a task row now happens after the document rows are held
  (on a member's CREATED→SCHEDULED or STOPPING→STOPPED update at most; a wait timeout rolls the whole delete back, as
  today).
- W4 refusal: the pre-check refuses before any external change; the in-transaction refusal rolls back the rows, and
  the external deletes already done are redone idempotently on the retry. A task that completes between the pre-check
  and the lock is read COMPLETED under the lock and marked; one that starts in that window is refused.
- A RUNNING row orphaned by a dead worker blocks the delete until it settles. Normally the broker redelivers the
  message after its ack wait and the next worker resumes or settles the row (`TransitionTaskToRunning` returns a
  RUNNING row as is to the redelivered worker; `ingestion_task_service.go:241-271`). If the message is gone, the row
  stays RUNNING, and the delete is refused indefinitely, exactly as today's `Remove` refusal on an executing row; the
  escape hatch is the stop above (reactivate, stop, deactivate): a STOPPING row with no worker is finalized STOPPED by
  the stop branch on the next delivery or read, and after that the sweep purges its output and the delete goes through.
- A FAILED/STOPPED member row whose purge keeps failing (the sweep logs "retried next sweep") keeps the delete refused;
  the purge error is the thing to fix, as for any stuck purge.
- W2 after the hoist: a task created for one of the scanned documents between the id read and the lock belongs to a
  document W2 holds and waits (W1 locks the document first); the non-terminal check sees the same rows it would have
  seen page by page.
- Recorder change: a pin whose flow mixes transactions now fails loudly ("want ≠ got"), never silently.
- P5 without the DSN: skipped, as its template; its 60 s pause bound releases a stuck admin goroutine.

### B.6 Impact checked

`codegraph callers` on `ensureRunIdentity` (3: `createAndEnqueueWithKBCache` ×3, `ScheduleCreatedTasks`, one test),
`createAndEnqueueWithKBCache` (`CreateForDocuments`, `CreateAndEnqueue`), `CreateForDocuments` (one production caller,
`IngestDocuments`, `document_ingest.go:22`), `CreateAndEnqueue` (tests only), `ScheduleCreatedTasks` (ingestor start),
`deleteUserData` (`DeleteUser`), `applyForkDatasetParserConfig` (`ApplyDatasetParserConfig`), `IngestionTaskDAO.Delete`
(`Remove`, `rollbackCreatedTask`, 3 tests), `RebuildConnector` (service → handler → route). `survivingCompletedDatasets`:
one caller (`deleteDatabaseRows:716`, grep); `loadUserDeletionData`: one caller (`deleteUserData:67`).
`MarkVisualGraphDue` writers: `user_delete.go:852`, `fork_routes.go:519`, `dao/ingestion_task.go:166` (grep; no method
values). Review r1 ran Serena on the W14 callbacks and `writeSQL`. None of the changed symbols is passed as a callback
or method value (the handlers in the route table are unchanged).

### B.7 Report line

Inverted pairs: (document, ingestion_task) W4 vs W1/W2/W3 — the confirmed deadlock, reachable in the lab through the
parse request; (document, knowledgebase) W3 vs L18 — pre-existing, lab-unreachable; (task(doc), inventory) W16 vs
W4/W5 — lease-serialized, no fix; (fork_document_config, task) W14 — rank violation only, no cycle. Proposed order:
document → ingestion_task → knowledgebase → fork_dataset_profile → fork_object_inventory → fork_document_config →
task, rows in id order within a table; changes in W4 (two block moves, immediately after the document delete; sorted
ids), W2 (one hoist with sorted id locks), W5 and W6 (task deletes to the end), W14 (marker upsert to the end of the
apply callback, rank only), `locktest` (two ranks, transaction grouping). R2-4 confirmed; rule: admin user delete
refuses while any task it would delete is RUNNING or STOPPING, or FAILED/STOPPED with output the sweep has not yet
purged (pre-check before external deletes, authoritative check under the row lock); the COMPLETED-only marker stays;
the worker-side marker is unnecessary. Recorded: the log-table pair (SUSPECTED, isolation level unverified), W3,
STOPPING refuted while the row exists (purge sweep covers STOPPED/FAILED fork runs), W13's FAILED/STOPPED delete of
unpurged output (pre-existing, same fix shape).

## Review cap reached (r2, sol, 2026-11-06): REWORK limited to B.3 (`review_lock_order_design_r2.md`)

Binding on the implementation unit (operator 2026-11-06: bind and implement, no third design round):
- **R2-1 (High), B.3 rule (b):** refuse ANY non-COMPLETED ingestion task row (CREATED, SCHEDULED, FAILED, STOPPED) on a
  document outside `data.documents` that still has range-ledger rows (`task.task_type = ''`). A retry moves the same row
  FAILED/STOPPED → CREATED → SCHEDULED while the prior ranges and chunks stay. P6b gains CREATED/SCHEDULED cells, with
  and without range rows.
- **R2-3 (Medium):** the range part of the authoritative check is a locking read (`FOR SHARE`) in W4's task phase
  (rank 6, after `fork_document_config`), which refuses and rolls back there. A plain re-read sees the
  REPEATABLE READ snapshot. The status part stays at the ingestion_task row lock.
- **R2-2:** in B.3/B.5, record the lost-message STOPPING gap as open and operational: no reaper finalizes STOPPING, and
  the refusal, like `Remove` today, then blocks indefinitely. Pre-existing underneath.
- **R2-4:** the refusal message names `POST /datasets/:dataset_id/documents/stop` first (any member with `OperationRun`).
- **R2-5:** P9's fixture makes the append order differ from id order.
- **R2-6:** state the behaviour change: the pre-check refuses a RUNNING task on the user's own document on non-fork
  engines too. Add one own-document cell to P6a.
- **Recorded, lab-only Go, not a production-register candidate:** W13 `Remove` deletes unpurged FAILED/STOPPED rows
  (upstream `686663845`; the sweep trigger it removes comes from D5 `a814a577d`). The fork has no `ingestion_task` table.

### Implementation deviations (recorded 2026-11-07, after the diff reviews `review_lock_order_diff_r1.md` and `review_lock_order_astra.md`)

- **Against R2-1, deviation (b):** rule (b) exempts a task of a dataset the delete removes (`deletionScope.unpurgedCandidate`,
  commit `d2c0206d3`). The loader puts every document of a deleted dataset into `data.documents`, so the exemption
  reaches only tasks whose document row is gone (or whose `dataset_id` differs from the document's `kb_id`, which run
  creation rules out). Such a dataset's chunks go by `kb_id` and its vision per dataset, and the purge sweep (which
  joins `document`) could never clear the row, so without the exemption the delete would be refused forever. The
  refusal contract reads: not COMPLETED, on a document outside the delete, in a dataset that survives the delete,
  with range-ledger rows. Pin: the P6b cell "FAILED with ranges in a deleted dataset".
- **Lock-conflict retry (astra #1, Medium; covers astra #2 where W4 is the victim):** two concurrent W4s can deadlock
  on `task.doc_id` gap locks (each one's FOR SHARE range read over documents without ledger rows, then each one's
  due-marker insert). `deleteUserData` retries the row transaction alone on MySQL 1213/1205, three attempts with a
  short jittered pause; the pre-check and the external deletes are not re-run. Pins:
  `TestDeleteUserRetriesTheTransactionOnALockConflict` (unit) and `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`
  (integration, not run in the implementing session).
