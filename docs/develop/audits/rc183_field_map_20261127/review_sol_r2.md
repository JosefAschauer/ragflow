# RC-183 design v2 review (sol, round 2 of 2)

Reviewer: codex gpt-6.2-sol (profile: default; codex 0.172.0, exit 0). The invoking reviewer re-checked every finding at
HEAD 09ce44053. Deviations from Codex are marked [diff]. Codex-only claims that were not re-read are marked
"VERIFIED (codex)". Raw Codex output:
/tmp/claude-1000/-home-jo-rf-ragflow-go/1ff33107-173f-417c-aace-47ec2b06b726/scratchpad/codex_rc183_r2.out

## Impact checked
- codegraph callers:
  - UpdateDataset: handler dataset.go:541, router.go:368.
  - UpdateMetadataConfig: service metadata.go:104, called from handler dataset.go:700, router.go:422.
  - KnowledgebaseDAO.UpdateByID: one caller, metadata.go:175. KnowledgebaseDAO.Update: 0 callers.
  - deleteDocRecordWithCounters: document_crud.go:321, 380, 580; sync_document.go:198.
  - clearParseResults: StartParseDocuments :161; clearDocumentParseResults :371, called from document_ingest.go:226.
  - clearDocumentAndKBCountersForRerun: :468.
  - releaseDocumentCounters: :511; fork_document_update.go:512 (fork-only).
  - ConnectorDAO.RebuildConnector: service/connector.go:1149.
  - processOutput :259 and collectDebugOutput :256, both from Execute.
  - AggregateTableDocMetadata: processOutput :327 only.
  - deleteSourceChunks :494; deleteDocEngineData :318, :377; DocumentDAO.Delete: 0 callers.
- Codex also traced: the admin DeleteUser chain, the RefuseDatasetFeature callers, and the ApplyDatasetParserConfig
  chain (router.go:381, document_apply_parser_config.go:37-53).
- Literal greps: Model(&entity.Knowledgebase{}) writers, Delete(&entity.Document{}), DeleteChunks by doc_id, and raw
  JSON_SET / parser_config SQL (none found).

## Lock order (question 2c)
- kb before documents:
  - Re-read: apply parser config locks kb FOR UPDATE (document_apply_parser_config.go:53), then documents FOR UPDATE
    (:97), then ingestion_task (:111).
- documents before kb:
  - Re-read: deleteDocRecordWithCounters (:546, :556); releaseDocumentCounters on its non-zero branch (:572, :596);
    RebuildConnector (dao/connector.go:353-371).
  - VERIFIED (codex): document insert (document_crud.go:161-193, 414-428); chunk counters (chunk.go:1859-1916); admin
    delete (user_delete.go:1047-1171); fork apply.
- Assessment:
  - The design's plain holder read takes no document lock, so it adds no new edge.
  - The documents-then-kb vs kb-then-documents inversion against apply is pre-existing (L18 exception).
  - v2 extends that inversion to the zero-counter clear branch (R2-3).

## Findings (UNIT / VERDICT / REASON / EVIDENCE / SCOPE)

### R2-1 High
- **UNIT:** §2 F4 holder predicate and run state.
- **VERDICT:** NOT RESOLVED [diff: Codex PARTIAL].
- **REASON:**
  - The predicate cannot be implemented as written. entity.Document has no Run field. Run derives from the latest
    ingestion_task: docRunFromTasks maps CREATED/RUNNING/STOPPING to RUNNING, COMPLETED to DONE, and SCHEDULED to
    UNSTART. dao/document.go uses latestIngestionTaskJoin and falls back to the legacy run column only when no task
    exists.
  - The holder rule keys on parser_id = table. A canvas document carries parser_id "", and TableChunker is a
    user-selectable canvas operator.
  - Apply parser config rewrites documents' parser_id and keeps their rows, which changes holder classification (F6).
  - Admin user delete removes ingestion tasks by user_id, including tasks on documents in surviving datasets. Those
    documents then derive UNSTART while their rows survive.
  - A stop after publication moves RUNNING to STOPPING to STOPPED (CANCEL): the map is dropped while rows may survive.
    Whether a stopped run keeps its chunks is SUSPECTED. The fork's predicate behaves the same way.
- **EVIDENCE:** entity/document.go (no Run field); fork_document_update.go:474; ingestion_service.go:1241-1258;
  dao/document.go:150-176; document_parser_selection.go:126-138; document_apply_parser_config.go:163-168;
  user_delete.go:616-626; ingestion_task_service.go:782-798.
- **SCOPE:**
  - Define the holder as the existing latest-task derivation (reuse latestIngestionTaskJoin plus the legacy fallback).
  - Define writer eligibility: gate publication to parser_id = table, or count canvas TableChunker producers.
  - Record the parser-change and admin task-delete cases.
  - Add the pins listed under "Missing pins".

### R2-2 High [diff: Codex High; first local draft Medium, raised after reading dao/connector.go and entity Task]
- **UNIT:** §2 F4 / §3, merge vs removal of the same producer.
- **VERDICT:** PARTIAL.
- **REASON:**
  - MergeFieldMap(kbID, add) cannot see that its producer is gone.
  - Connector rebuild has no RUNNING refusal. It deletes the document rows and the legacy `task` table
    (entity.Task), not `ingestion_task`.
  - So a rebuild between A's index write and A's merge runs the post-commit drop (A's document row is gone, so A is no
    holder), and A's merge then recreates the map with no holder.
  - That is a persistent holder-less map, which the design's Verdict rules out.
  - Single delete is fenced: cleanupDocumentTask (document_crud.go:303) runs before deleteDocRecordWithCounters (:321).
- **EVIDENCE:** pipeline_executor.go:352; service/connector.go:1137-1159; dao/connector.go:346-385;
  entity/task.go:40 vs entity/ingestion_task.go:43.
- **SCOPE:**
  - MergeFieldMap takes the docID and, under the kb lock, re-checks that the producer's row exists and qualifies
    before it writes.
  - Pin: producer removed between write and merge.

### R2-3 Medium
- **UNIT:** §2 F2 clear-hook placement, with F8.
- **VERDICT:** PARTIAL.
- **REASON:**
  - clearDocumentAndKBCountersForRerun (:468) commits before deleteSourceChunks (:494). A later failure leaves rows in
    the index with the map gone.
  - clearParseResults also returns early with no engine or no chunk store (:477-487). A reset placed after source
    deletion must cover those exits.
  - releaseDocumentCounters returns before touching kb when the counters are zero (:577-579, :591-593). The helper
    would then take kb while holding the document FOR UPDATE, which extends the pre-existing documents-then-kb vs
    kb-then-documents inversion against apply to that branch.
- **EVIDENCE:** document_parse.go:465-512, 570-605; document_apply_parser_config.go:53, 97.
- **SCOPE:**
  - Run the reset in its own kb-only transaction after source deletion succeeds, including the early-exit paths.
  - Pins: engine failure before source deletion; zero-counter clear vs apply (MySQL IT).

### R2-4 Medium [diff: Codex High]
- **UNIT:** §2 F3, debug preview placement.
- **VERDICT:** PARTIAL.
- **REASON:**
  - The canvas preview and Export JSON take raw component output through DebugLogSink.SetResult inside
    runPipelineWithDSL, before collectDebugOutput runs. A finalize step in collectDebugOutput does not reach them.
  - A debug TaskContext has KbID "" by construction, so ServesTextToSQL(kbID) has no input in a dry run.
  - Round 1's F3 pointed v2 at collectDebugOutput.
  - Medium: the impact is preview and export only; nothing is persisted.
- **EVIDENCE:** pipeline_executor.go:1283-1294, 1343-1351, 287-298; task/debug.go:35-76.
- **SCOPE:**
  - Define where dry-run capability comes from (engine-only, with no kb) and apply the transform at the sink payload.
  - Pin 31 checks the Redis preview payload.

### R2-5 Medium
- **UNIT:** §2 F3 / §3, ES stage order and typed values.
- **VERDICT:** PARTIAL.
- **REASON:**
  - The design gives FinalizeTableRows the ES conversion and runs it before :327; pin 1 says ES rows carry no
    chunk_data. Pin 30 needs AggregateTableDocMetadata to read chunk_data. No Elasticsearch engine code reads
    chunk_data. The design contradicts itself (§2 F3 against §3 flow step 2).
  - The aggregator keeps strings only (process.go:345).
  - The aggregator returns nil when no roles or names are configured. §5 already records that Go has no writer of
    table_column_names, so pin 30 lacks its precondition. This is not a new defect.
  - ChunkDoc.Extra decoding turns nested numbers into float64, so integers above 2^53 lose precision.
- **EVIDENCE:** process.go:293-352; schema/chunk_types.go:437-452; grep for chunk_data (no elasticsearch file).
- **SCOPE:**
  - Order the stages explicitly: role filter, then aggregate on the raw view, then engine conversion.
  - State pin 30's preconditions.
  - Pin a large integer through the Extra decode.

### R2-6 Low
- **UNIT:** §1 F2 inventory.
- **VERDICT:** PARTIAL.
- **REASON:** Chunk DELETE with delete_all, or with the last chunk ids, removes a document's rows with no reset. The
  fork's chunk API also keeps the map, so this is a parity decision to record.
- **EVIDENCE:** chunk.go:1393-1424.
- **SCOPE:** §1 table plus one pin.

### R2-7 Low
- **UNIT:** §4 pin 33.
- **REASON:** Re-parsing the only holder drops the map first, so "no UPDATE" holds only with a second holder or a
  direct repeat merge.
- **SCOPE:** pin wording.

### R2-8 Low
- **UNIT:** §2 F1 placement.
- **REASON:**
  - The carry must sit after update.go:466 (ApplyComponentScopedParserConfig), immediately before Updates at :470.
  - UpdateMetadataConfig resolves the default model (metadata.go:167-170). Keep that outside the new row lock.
- **SCOPE:** wording.

## Settled now (the design's "verify in implementation" items)
- Go run-state names: no document.run column. State is the latest ingestion_task; see R2-1.
- Continuity: TransitionTaskToRunning runs before execution (ingestion_task_service.go:297); RUNNING then COMPLETED.
  The full chain is VERIFIED (codex) (ingestion_service.go:948-1064).
- Reusable-task rule: on the Go clear path, always exclude the cleared document. Clear deletes task rows and source
  chunks.
  - VERIFIED (codex): re-queue of a completed task without a clear is rejected (ingestion_task_service.go:873-921).
- ChunkDoc.Extra survives the Tokenizer: VERIFIED (codex). Numbers become float64 (R2-5).

## Missing pins (question 3)
- STOPPING after the merge (R2-1).
- Legacy run '3' with no task row (R2-1).
- Admin task-only delete on a surviving document (R2-1).
- Canvas TableChunker producer (R2-1).
- Document parser change with rows kept (R2-1/F6).
- Producer removed between write and merge (R2-2).
- Engine failure before source deletion; zero-counter clear vs apply (R2-3).
- Redis preview payload in a dry run (R2-4).
- Pin 30 preconditions; integer above 2^53 (R2-5).
- delete_all, and deleting the final chunk (R2-6).

## Verified clean
- F1 writer set is complete.
  - Only UpdateDataset and UpdateMetadataConfig write an existing upstream KB's parser_config.
  - fork_routes.go:352 and :700 do not write it.
  - KnowledgebaseDAO.Update is unused.
  - lockedKB is a locked read (update.go:187).
  - The migrations keep root keys. A fourth one, model_migration.go:1122 (recursive model-id walk), also keeps keys.
- Dataset delete (crud.go:694) removes the KB row with its map.
- fork_document_update.go:512 is fork-profile only (SQL refused).
- Router GetType returns "qdrant" (fork_qdrant_router.go:366).
- RefuseDatasetFeature wraps the gate (:469-475).
- Line drift at HEAD changes no conclusion: chat_pipeline 531/543/1490/4111/4427; clearParseResults is now 416 and
  clearDocumentAndKBCountersForRerun 509.
- F7 and F9 RESOLVED: VERIFIED (codex). chat_pipeline.go:4119-4148 was re-read.

## Tests touched
None (plan review).

## F1-F10
| Finding | Verdict | Open items |
|---|---|---|
| F1 | RESOLVED | |
| F2 | PARTIAL | R2-3, R2-6 |
| F3 | PARTIAL | R2-4, R2-5 |
| F4 | NOT RESOLVED | R2-1, R2-2 |
| F5 | PARTIAL | R2-5 typed metadata |
| F6 | PARTIAL | R2-1 |
| F7 | RESOLVED | |
| F8 | PARTIAL | R2-3 |
| F9 | RESOLVED | |
| F10 | RESOLVED | |

## Remaining risk (round 2 close)
- Introduced by v2: R2-2, R2-3, R2-4 (placement round 1 pointed at), R2-5, R2-8.
- Carried over from v1, not closed: R2-1 (F4).
- Pre-existing, or parity with the fork: the L18 lock inversion; R2-6; dropping the map on a stopped run.

Overall verdict: REVISE
