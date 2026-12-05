Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.174.0; findings verified in-model against source. Codex left the tree unchanged (git status identical before/after).
Raw Codex output: /tmp/claude-1000/s/477244659073/scratchpad/codex_c3_sol_r1.out

### 1. D classes rest on audit-INFERRED steps without "provisional" [Medium]
UNIT: RC-488 (units E, F, G2), RC-491, RC-472 (lab D of the widening)
VERDICT: REVISE (labels only)
REASON: The twin audit marks a load-bearing step INFERRED, but the register gives plain D.
EVIDENCE: twin_c3f5_class.md:82 (E: "Nav rebuild clear and wiki clear ... not read (INFERRED)"), :83 (F: "Readers not exhaustively read (INFERRED)"), :86 (G2: "'Empty load -> replace all' not found in what was read (INFERRED)"); twin_c3_family.md:424 (RC-491: remove_document/settle "not walked further: INFERRED"); twin_c3_family.md:382 and :394 (RC-472: vendored queue_tasks->total_page_number "INFERRED by call path"; "INFERRED: no writer of fork output without a ledger row"). Register RC-472 itself says "was not traced line by line" yet keeps "unchanged, D".
SCOPE: mark these D, provisional, or close the step (Codex reports the plan path is traceable: canonical_plan.py:498 -> vendored task_service.py:738).

### 2. RC-472 Go twin overstates the purge before ErrNothingToParse [Medium]
UNIT: RC-472 widening, "Go twin of the widening: none"
VERDICT: REVISE
REASON: The register says ErrNothingToParse "follows a full PurgeDocument". runner.go:404-418 purges only when a prior ledger exists or a purge-open row exists. Fork output without ledger rows exists: the lab importer writes points plus a COMPLETED ingestion_task with "no task ledger rows" (internal/forkquery/labdata/columns.go:57). That refutes the audit's INFERRED "no writer of fork output without a ledger row" (twin_c3_family.md:394). Whether a no-delete run on an imported document is reachable (task removal, then ingest without RerunWithDelete) is SUSPECTED, not traced.
EVIDENCE: internal/ingestion/forkrun/runner.go:404-418 (conditional), :419-429; columns.go:57.
SCOPE: state the condition; record the imported-output case (provisional or traced).

### 3. RC-485 / RC-492 Go-twin wording contradicts RC-495 [Medium]
UNIT: RC-485, RC-492
VERDICT: SHIP WITH FIXES
REASON: RC-485 says the non-fork clear "scans images before it deletes the source chunks"; RC-492 says the re-parse "scans and deletes the same non-compile set (document_parse.go:142-157, :950-952)". But clearParseResults first runs deleteDocumentGeneratedChunks with filter available_int:0 (wiki_refresh.go:204-208), which Qdrant maps to available_int < 1 (chunkstore_filter.go:70-74), so hidden source rows go before the image scan at document_parse.go:491. RC-495 already records "Hidden (unavailable) source rows are deleted by the re-parse but not scanned for images." Also :142-157 is ApplyKB / the vision toggle, not a scan.
EVIDENCE: document_parse.go:488-494; wiki_refresh.go:200-208; chunkstore_filter.go:70-74; register RC-495 bullet "Hidden (unavailable)".
SCOPE: RC-485/RC-492 Go-twin sentences point to RC-495 for hidden rows; fix the :142-157 citation. Class D for the vendored half unaffected.

### 4. RC-488 blanket Go statement contradicts RC-458's own residual [Low]
UNIT: RC-488 "Go Qdrant twin: none"
VERDICT: SHIP WITH FIXES
REASON: "Every Go delete probes strictly and returns 0 only on a real exists=false" -- ReindexAll does `exists, _ :=` (skill_indexer.go:465), which RC-458 records as its Go residual; and Qdrant DeleteChunks also returns 0 on a zero match count (chunkstore_update.go:33-40), legitimately.
EVIDENCE: internal/service/skill_indexer.go:465; internal/engine/qdrant/chunkstore_update.go:29-40.
SCOPE: narrow the sentence to the dataset-store delete path and cross-reference RC-458.

### 5. R-route shorthand cites an answer-mode-only guard [Low]
UNIT: common facts (R-route), used by RC-480, RC-481, RC-485, RC-491
VERDICT: SHIP WITH FIXES
REASON: The api.apps refusal exists only in canonical_answer.py:308-309; no other mode has it. canonical_validate executes an ast-cut prefix of the vendored update_document (canonical_validate.py:58-75, ROUTE_FUNCTIONS) and states every write comes after UpdateDocumentReq. The D is not refuted, but the cited guard is insufficient for non-answer modes: the evidence should be the route-handler root (e.g. rm_chunk's DELETE decorator, chunk_api.py:1328, VERIFIED) traced to an app no mode serves (not traced in this review) plus validate's statement cut.
EVIDENCE: grep of canonical*.py for api.apps: only canonical_answer.py:308; canonical_validate.py:58-75.
SCOPE: reword R-route evidence; no class change.

### 6. RC-458 widening misstates one site; its Go residual C has no trigger [Low]
UNIT: RC-458
VERDICT: SHIP WITH FIXES
REASON: skill_space.go:284 warns and returns the error (:285), it does not "only log" (:251 and :607 do only log). The Go residual (C, Low) has no named trigger; the trigger under RC-458 belongs to the vendored metadata-read half. The Go residual is pre-existing; the widening inherits the gap. Its "feature inert on Qdrant" is INFERRED (audit) but not labelled provisional.
EVIDENCE: internal/service/skill_space.go:250-252, :283-285, :606-608; register RC-458 "Trigger: prod's store-layer contract fix ... loader itself is not reached".
SCOPE: fix the site list; add a trigger to the Go residual (pre-existing gap).

### 7. RC-494 (and RC-493's no-repair clause) C rests on INFERRED without "provisional" [Low]
UNIT: RC-494, RC-493
VERDICT: SHIP WITH FIXES
REASON: RC-494's premise "no reconciler" is INFERRED (title and twin_c3_family.md:192, :455); class is plain C. RC-493's "INFERRED: no sweep flags COMPLETED with an empty ledger" is a supporting clause only.
EVIDENCE: register RC-494 title "candidate (INFERRED, no reconciler found)", class "Lab: **C.**"; twin_c3_family.md:192, :455.
SCOPE: "C, provisional" for RC-494.

### 8. Citation errors [Low]
UNIT: RC-480..RC-495 common facts, RC-484, RC-486, RC-487, RC-488, RC-489, RC-494, index
VERDICT: SHIP WITH FIXES
- Common facts pin prod lines to e08592027, but at that revision document_api_service.py:183-259 is the C3 fix (in-flight refusal, UNSTART in the row-delete transaction) and the reset text delete is at :267-268; at 13c56c2df it is at :231-232 as RC-488 cites. Pre-fix descriptions need the pre-C3 revision. (VERIFIED: git show in ragflow_p1, read-only.)
- RC-489: "firstBackend is sticky (resource.go:79-94)" -- those lines are noteResourceOK/noteResourceLocked; firstBackend is forkindex/gateway.go:247-252, :572-578 (the audit cites both correctly).
- RC-484/RC-494: ScheduleCreatedTasks cited :975-1004; the function starts at ingestion_task_service.go:998.
- RC-487: AfterEnqueue cited document_parse.go:186-188; :186-188 is the enqueue-response check, the callback is :189-190.
- RC-486/RC-487: the syncer root cited sync_data_source.py:232-234 is a frame; the duplicate_and_parse call is :284 (codegraph callers), standalone `__main__` entry at :2424 (VERIFIED).
- RC-492: "route handler with no caller" -- rm_chunk is registered by a DELETE decorator (chunk_api.py:1328, VERIFIED); evidence should be "route, no mode serves the app".
- Index line: "RC-488, except unit G (C) and F45 (RC-489)" omits F72/F73 (RC-490, C).
- RC-483: the missing-row path fails at the gateway's checkpoint read (forkindex/state.go:151-155, VERIFIED) before SetChunkIDs; outcome (gateway refusal) and D unchanged.
- RC-488 unit I: the audit's Go evidence `memory_message_service.go:388` is the insertion-path probe (VERIFIED). The delete-side guards are MemoryService.DeleteMemory's OceanBase/Vastbase-only drop (memory.go:987-988, VERIFIED) and the vendored UnsupportedMessageStoreConnection on Qdrant (vendor/common/settings.py:251, :486/:495, VERIFIED).

### 9. RC-489 class A check [Low]
UNIT: RC-489
VERDICT: NOTE (A, provisional supported)
REASON/EVIDENCE (VERIFIED):
- canonical_enrich.py:992 calls TaskHandler(ctx)._run_artifact_enrichment(); enrich mode installs the vendored QdrantConnection over the gateway (canonical_enrich.py:972 -> canonical_index.py:607-623).
- codegraph callers load_ordered_chunks_for_enrichment -> task_handler.py:778.
- artifact_enrichment.py:157-158 ungrouped -> []; :160-161 index_exist False -> [] (its own docstring says store errors must propagate).
- qdrant_conn.py:1320-1325 swallows after _retry (:1064-1074).
- task_handler.py:888-889 keep_gids from empty groups, GC unconditional.
- enrich_failure.go:311-328 returns done on stamp == expected before Refusal (:353) and Backend (:363).
- Precision: the GC probes each collection separately (artifact_enrichment.py:1883-1885), so "both text and vision" holds only per collection whose probe succeeds.
- The audit's INFERRED "permanent until re-parse/version bump" is supported: EnrichmentRows.Create returns no row when the stored version equals the expected one (forkrun/enrichment.go:231-233), and that check precedes the RearmSupersededOrDone path (:239-243); sweepKinds select no done row (:578-585).

### 10. RC-488 F30 and F84 reach evidence is "no caller" [Low]
UNIT: RC-488 (F30, F84)
VERDICT: SHIP WITH FIXES
REASON: The audit's F30 evidence is "no caller in canonical*.py, internal/, docker/", the form the rule calls insufficient alone. A guard exists: F30 deletes through settings.STORAGE_IMPL.rm (storage_artifact_gc.py:301), and the audit's B2 row shows no canonical STORAGE_IMPL has rm. F84 is a __main__ script (audit_vision_image_refs.py:148) whose delete runs only under --requeue (:123-125); cite those.
EVIDENCE: twin_c3f5_class.md F30/F84 rows; vendor/api/db/services/storage_artifact_gc.py:270,301; vendor/scripts/audit_vision_image_refs.py:74,123-125,148 (all VERIFIED).
SCOPE: evidence only; D stands.

### 11. INFERRED steps the register can close instead of marking provisional [Low]
UNIT: RC-487 (ii), RC-483
VERDICT: NOTE
- RC-487 (ii): "INFERRED: StoredFingerprint is the committed hash" is closable: GetFingerprintsByIDs selects content_hash (internal/service/sync_document_id_resolver.go:126-135, VERIFIED).
- RC-483: the audit leaves the document-delete ingestion_task delete INFERRED (twin_c3_family.md:241); cleanupDocumentTask -> PrepareDocumentTaskForCleanup -> deletePreparedDocumentTask (document_parse.go:71-78, VERIFIED) is status-predicated per Codex (DeleteIfTerminal; the last hop not opened by the lead).

## Killed / not carried
- Codex on RC-484 ("needs the plan guard"): the audit gives a call-path argument (queue_tasks does not call queue_dataflow; every caller is api.apps, the syncer or a script; twin_c3_family.md:263-268). Adequate; not a defect.
- Codex on RC-487 (i) ("needs an auto-parse qualifier"): the non-auto-parse branch commits the hash without queuing a parse (sync_document.go:176, :429), so the "hash before a failed parse" shape does not arise there. Not a defect.
- Codex RC-472 task-removal step (ingestion_task_service.go:671): opened; it shows settlement before the row delete, not the reach of a no-delete rerun on an imported document. Kept SUSPECTED in finding 2.

## Impact checked
- CodeGraph initialized (CLI). Lead: codegraph callers duplicate_and_parse (-> sync_data_source.py:284 _run_sync_task_logic), gc_stale_group_points (tests only; real call task_handler.py:889 found by read), load_ordered_chunks_for_enrichment (-> task_handler.py:778).
- Codex (codegraph callers/callees/impact/explore): reset_document_for_reparse, _write_reset_fields, _unfinished_docs_query, total_page_number, reuse_prev_task_chunks, _receive_task, TaskService.update_progress, update_chunk_ids, SetChunkIDs, credit_task_chunks, queue_dataflow, delete_chunk_images, rm_chunk (decorator missed), duplicate_and_parse, delete_document_metadata, delete_vision_points_by_doc_id, remove_document, _delete_datasets_sync, MessageService.has_index, resetDocumentTasks, clearParseResults, DeleteIfTerminal, settlePublishFailure, ScheduleCreatedTasks, TransitionTaskToRunning, markTerminalProgress, RequestStop, updateSyncDocument, ensureSyncDocumentPostWrite, RemoveChunks, removeChunkImage, storeChunkImage, cleanupFileReferences, deleteSkillByName, ReindexAll, _run_artifact_enrichment, checkGroupDelete, ClassifyEnrichment. CodeGraph missed the canonical_enrich -> _run_artifact_enrichment call (dynamic modules[...] lookup); verified by read.

## Verified clean (spot-checked)
RC-493 order (document_parse.go:459 Purge then :465 resetDocumentTasks; fork_document_update.go per audit); RC-480 Go core (resetDocumentTasks :528-563 deletes rows, fails on RUNNING/STOPPING); RC-481 Go residual lines (:465 rows before :491-494 chunks); RC-491 clear-before-enqueue (:160-188); MaxDeliver 16 (nats.go:281); markTerminalProgress at ingestion_service.go:997.

## Overall: REVISE (agrees with Codex's REVISE)
Finding 1 is a binding-rule violation (D resting on INFERRED steps without "provisional": RC-488 E/F/G2, RC-491, RC-472), and finding 2 is a Go-twin sentence the code does not support. Neither is expected to move a class to A/B; the RC-489 A, provisional, holds. The rest (3-8, 10-11) are wording, cross-reference and citation fixes.
