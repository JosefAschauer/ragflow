# Twin audit: C3-F5 guarded-delete class (lab reach + Go twin), 2026-12-05 (r2, after advisor check + scope addition)

Read-only audit. Prod record: `ragflow_p1 docs/develop/audits/aftermath_cleanup_20261204/enumeration_c3f5_guarded_deletes.md`
(closed r3, lines at prod `e08592027`); scope addition from the closed plan (`plan_c3f5_guarded_deletes.md` "Closure (r3)",
prod `867d1a384`): items H, DI, F84. Lab tree `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` @ `33d7fc2c3`.
Vendored lines are the lab's `vision_sidecar/vendor/` copy (they differ from prod's). No tests, builds, docker or
network were run. INFERRED = not traced to the last call.

## Impact checked
- codegraph `callers` on every vendored helper of the class, chain end recorded in the "Vendored call chains" section:
  `delete_document_metadata`, `delete_vision_points_by_doc_id`, `delete_chunk_images`,
  `delete_vision_regions_by_chunk_ids`, `detach_document_qdrant_ownership`, `_delete_image_objects`,
  `_compiled_index_or_none`, `_collect_structure_pairs` (→ `_run_locked` → `run_structure_merge`),
  `_load_chunks_for_doc`, `reset_document_for_reparse`, `remove_document`, `_purge_document_chunks`,
  `_sync_progress` / `update_progress`, `update_document_metadata`, `batch_update_metadata`, `delete_user_data`,
  `rm_chunk`, `delete_docs`, `_delete_datasets_sync`, `cleanup_partial_document_index`.
  `_remove_verified` does not exist in the vendored `file_service.py` (the vendored copy predates it).
- codegraph `callers` on Go: `deleteDocumentChunkImages` (`clearParseResults`, `document_parse.go:491`),
  `removeChunkImage` (`UpdateChunk`, `chunk.go:1356`), `removeObjectBestEffort` (`copyDocumentToDataset`,
  `cleanupFileReferences`).
- Go consumers of the gateway's signals: `forkrun/enrich.go:369-388`, `forkrun/enrich_failure.go:297-370`;
  `forkindex/resource.go:79-94` (`noteResourceOK` does not clear `firstBackend`).
- Go `ObjExist` callers (8), `ChunkStoreExists`/`MetadataStoreExists` callers (15).
- Go sweep for discarded delete errors (`_ = ….Remove|Delete…|Drop…(`) and for log-only delete/remove/drop
  failures (awk over `if err := ….<delete>(…); err != nil {` with no return/append in the next 4 lines, plus a grep of
  `Warn|Error|Debug(… failed to delete|remove|drop …)`), `internal/` without tests. Results in "Go sweep".
- Go Qdrant delete/drop surface: `storage.go:320-386`, `docengine.go:313-338,634-688,921-935`,
  `chunkstore.go:219-235`, `chunkstore_update.go:15-48`, `vision.go:39-50,228-241`, `vision_lifecycle.go:94-200`,
  `visual_graph.go:31-44`. Gateways: `forkindex/gateway.go:413-455,647-676,867-1056,1105-1124,1269-1289`,
  `forkindex/enrichment.go:186-221,376-421,541-594`, `forkindex/state.go:188-212`, `forkquery/gateway.go:142-158`.

## Canonical mode reach map
| Mode | What it runs from the vendored tree | Store deletes it can send |
|---|---|---|
| index | `embed_chunks`, `ChunkService.insert_chunks`, `create_idx`, `_build_toc`, `run_vision_sidecar` (`canonical_index.py:912-955`) | insert rollbacks only (no probe in front); `cleanup_partial_document_index` replaced by a no-op (`canonical_index.py:515-518,533`); the gateway admits deletes only of points this attempt wrote (`gateway.go:1269-1286`) and objects of the attempt (`state.go:198-201`) |
| enrich | `TaskHandler._run_artifact_enrichment` (`canonical_enrich.py:992`); dry run = loader + discovery only, gateway admits reads only (`gateway.go:416-419`) | GROUP GC deletes (`gateway.go:664-666` → `checkGroupDelete`, `enrichment.go:376-387`: any GROUP point of this document), vision-twin text delete, member-stamp clears (`gateway.go:674-675`) |
| plan | `queue_tasks` only, no store (`canonical_plan.py:1-7`) | none |
| vg | `_run_visual_graph` (`canonical_vg.py:455`) | marker-row deletes with no probe in front (`visual_graph.py:2219-2229`, `:2703`): out of class |
| abstain | adjudication only; gateway admits two object reads (`gateway.go:420-425`) | none |
| query, answer, probe, validate | retrieval/answer reads via the forkquery gateway | none: admits `GET /exists`, `GET`, `PUT /index`, `POST /points/query|scroll|points` only (`forkquery/gateway.go:142-158`) |
| bootstrap, admit | chunk building; bootstrap sets `docStoreConn`, `DocumentService`, `DocMetadataService`, … to `Closed()` in the executor (`canonical_bootstrap.py:601-608`) and binds `MetadataView` on `chunk_builder` / `chunk_post_processor` (`:525-527`, `:666-667`; `canonical.py:367-395`) | none |

## Vendored call chains (where each class helper's callers end)
- `delete_document_metadata` (`doc_metadata_service.py:696`): `document_api._delete_document_indexes_for_reparse`,
  `reset_document_for_reparse`, `canvas_app.rerun`, `agent_api.rerun_agent`, `user_account_service.delete_user_data`
  (← `admin/server/services.delete_user`), `_purge_document_chunks` (← `remove_document`, `_sync_progress` ←
  `update_progress` ← `api/ragflow_server.py:66`, the API server's settle loop), `cleanup_partial_document_index`
  (replaced in index mode), and inside the service: `batch_update_metadata` (← `document_api` routes) and
  `update_document_metadata:674,687` (← `build_chunks`, `do_handle_task`, `apply_built_in_metadata`,
  `extract_outline`, `run_dataflow`, `document_api.update_document`, a backfill script). The pipeline callers are
  reached only in bootstrap, where the guard above replaces `DocMetadataService` (`MetadataView.update_document_metadata`
  records and never deletes; executor's binding is `Closed()`). The enrich and index paths call no metadata writer
  (grep of `artifact_enrichment.py`, `task_handler.py`, `chunk_service.py`, `embedding_service.py`, `visual_graph.py`).
  **Not reached.**
- `delete_vision_points_by_doc_id`: API routes, `reset_document_for_reparse`, `_purge_document_chunks`, `rm_chunk`
  (no callers), `scripts/audit_vision_image_refs.main`, `cleanup_partial_document_index` (replaced). **Not reached.**
- `delete_chunk_images` → `_delete_image_objects`: `reset_document_for_reparse`, `rm_chunk`, `_purge_document_chunks`,
  `cleanup_partial_document_index` (replaced). **Not reached.**
- `delete_vision_regions_by_chunk_ids`: `rm_chunk` only (no callers). `detach_document_qdrant_ownership`:
  `_purge_document_chunks` only. **Not reached.**
- `remove_document`: `file2document_api._convert_files`, `file_api_service._delete_single_file`,
  `dataset_api_service._delete_datasets_sync` (← `delete_datasets`), `FileService.delete_docs` (← connector service,
  `document_api.delete_documents`). **Not reached.**
- `_compiled_index_or_none`: only `dataset_api_service` functions (`generate_nav`, `delete_nav`, `delete_nav_node`,
  `_skill_index_or_none`, `_wiki_index_or_none`, …). **Not reached.**
- `_collect_structure_pairs` → `_run_locked` → `run_structure_merge` (task handler `handle:291,345`, API
  `dataset_api_service.py:1708`). `TaskHandler._load_chunks_for_doc` ← `chunk_post_processor._stream_doc_batches`
  and `handle:331`. `handle` is called by no canonical mode (the `.handle(` hits in `canonical*.py` are frame
  workers). **Not reached.**
- `reset_document_for_reparse` ← `document_api.update_document`, `update_chunk_method` (API); the other definition
  is the offline golden generator `harness/gen_fork_settings_golden.py:669` (not a canonical mode). **Not reached.**

## Per unit (prod A..G2, H, I)
| Unit | Lab reach | Go twin | Proposed lab class |
|---|---|---|---|
| A. text delete before re-parse (reruns, chunk_api, document_api, C3 reset F11, script F84) | **Not reached** (chains above). | `clearParseResults` (`document_parse.go:476-494`): `ChunkStoreExists` error returned (`:477-480`); `deleteSourceChunks` → `DeleteChunks` strict. Canvas/agent rerun: no Go route or service (no `rerun` in `internal/router/router.go`; `rerun` grep of `internal/` finds only comments). **No twin.** | **D**; Go clean. |
| B. vision points / regions / chunk-image scan / ownership detach | **Not reached** (chains above; the one pipeline caller is replaced, `canonical_index.py:515-518,533`, installed at `:950-955` before `run_vision_sidecar`). | Fork purge `EnginePurger.PurgeDocument` (`forkrun/purge.go:78-160`): strict probes, image refs read before deletes, `DeleteVisionDocumentPoints` verifies nothing remains (`vision_lifecycle.go:124-152`), `DetachDocumentOwner` strict (`visual_graph.go:31-44`). **No twin.** | **D** |
| B2. MinIO `obj_exist` / `rm` swallow | **Not reached**: no canonical `STORAGE_IMPL` has `rm` (index `Storage` `canonical_index.py:398-436`; enrich `EnrichStorage` `canonical_enrich.py:759-798`, delete raises; query get only `canonical_query.py:507`; vg `Closed()`; bootstrap a capture). | **Twin, Go-native.** `MinioStorage.ObjExist` returns false on any stat error (`storage/minio.go:217-235`; `s3base.go:185-197` the same for S3); `Remove` returns real errors, NoSuchKey nil (`minio.go:201-214`). Guard-then-remove: `deleteDocumentChunkImages` (`document_parse.go:954-959`, from `clearParseResults:491`, upstream-dataset re-parse; fork documents' images go first in the strict purge) and `removeChunkImage` (`chunk.go:2062-2065`, from `UpdateChunk:1356`): a stat error skips the remove, both return nil, object leaked. The guard is redundant. **Swallowing remove, same class:** `cleanupFileReferences` (`document_crud.go:655-661`) logs a failed blob remove (after `removeObjectBestEffort`'s 3 tries) and returns nil, so the document delete reports success with the blob kept. Opposite direction: `storeChunkImage` (`chunk.go:1962`) reads a stat error as "no prior", an append overwrites the old image, and `restoreChunkImage` (`:2030-2033`) then removes it on a refused index write. Adjacent: upload location loops (`document_upload.go:91`, `:419`) pick an occupied key on a stat error and `Put` overwrites. Strict `ObjectExists` is used on dataset delete (`dataset/crud.go:569-580`), linked-file repair (`linked_file_repair.go:537-541,745,762`), file folders (`file_folder.go:942`) and the fork purge. | Vendored **D**. Go: new lab-Go candidate, **C, Low**. Trigger: a MinIO error drill, or go-live of upstream-dataset re-parse / chunk-image edit / document delete with KB-owned files. Fix shape: drop the `ObjExist` guards (Remove tolerates absence) or use `ObjectExists`; return the blob-remove error or record the orphan. |
| C. dataset delete, legacy vision collection | **Not reached** (`_delete_datasets_sync`, API). | `forkrun.DropDatasetVision` → `qdrant.DropDatasetVision` (`vision_lifecycle.go:195-200`, `vision.go:228-241`); error fails the delete (`dataset/crud.go:602-604`). **No twin.** | **D** |
| D. document metadata (delete half) | **Not reached** (chain above; bootstrap guard cited). Answer-path metadata **reads** are reached (RC-458, C). | `DeleteMetadata` / `DropMetadataStore` strict (`docengine.go:676-688,921-935`); `DeleteDocumentAllMetadata` returns errors (`document_metadata.go:112-140`); purge `:138-145` strict; admin user delete strict and every error returned (`admin/user_delete.go:442-532`, `dropUserChunkStore :602-614`). The only log-only drop there is the documented post-commit second drop (`:586-600`). **No twin.** | **D** (delete half) |
| DI (scope addition). Qdrant `delete_idx(idxnm, kb_id)` with a non-empty kb_id is a no-op, unchecked (prod `dataset_api_service.py:682`) | **Not reached.** Vendored call at `dataset_api_service.py:662` (and `:670`), inside `_delete_datasets_sync` (← `delete_datasets`, API). | No no-op twin. Fork dataset: points are deleted by `DeleteChunks(doc_id ∈ docIDs)` (`crud.go:1099-1111`, strict), vision dropped (`:602-604`), VG rows wiped (`:607-611`). Upstream dataset: its own collection is dropped before the rows go, error returned (`crud.go:617-622`), dropped again after commit (log-only by design, `:753-765`). Residual, INFERRED and not this class: a fork dataset's rows not keyed by a listed document id (dataset-scoped rows) are not deleted; in the lab no writer produces such rows on the bounded engine (`InsertChunks` is unsupported there, `qdrant/docengine.go:85-87`) except VG rows, which are wiped. | **D** |
| E. compiled products by API | **Not reached** (`_compiled_index_or_none` chain). | `DeleteSkills` (`dataset_artifact_service.go:1087-1113`) and `deleteNavDoc` (`nlp/datasetnav.go:1633-1663`): search errors propagate, `DeleteChunks` strict, no probe. Nav rebuild clear and wiki clear beyond `clearWikiActiveStates` not read (INFERRED). **No twin** in what was read. Adjacent: `DeleteSkills` deletes at most the first 10000 hits (`:1096`); `deleteNavDoc` the first 100 (`datasetnav.go:1642`). | **D** |
| F. wiki executor | **Not reached** (`handle:304-318`; RC-457, RC-442 lab half). | Go wiki dirty compile: `DeleteChunks` strict (`ingestion/task/knowledge_compiler_wiring.go:372-376,394-405`); `wiki_map_store.go:123-127` strict. Readers not exhaustively read (INFERRED). | **D** |
| F2. skill executor (F59) | **Not reached** (`handle:335-339`). | Go's skill indexer is a different feature (file-space skills) and is RC-458's Go residual: `ReindexAll` drops the probe error (`skill_indexer.go:465`) and only warns on a failed drop (`:467-469`), then recreates and reports success; `deleteSkillByName` swallows every delete error at Debug (`:404-406`, callers `:194,:303,:419` also log only); `:927-929` warns only (Infinity branch). On the lab's Qdrant `IndexDocument` and `DeleteDocument` are `unsupported` (`qdrant/docengine.go:88-93`, routed at `fork_qdrant_router.go:330-332`), so the skill index cannot be written there (INFERRED: feature inert on Qdrant). | Vendored **D**. Go: fold the drop and delete swallows into RC-458's Go residual (C, Low). |
| G. artifact enrichment GC (F47, F48) | **Reached.** `canonical_enrich.enrich` (`canonical_enrich.py:956-992`) → `_run_artifact_enrichment` (`task_handler.py:690`) → `gc_stale_group_points` (`:889` → `artifact_enrichment.py:1885` probe `continue`, delete `:1908-1910`) and `gc_stale_member_stamps` (`:895` → `:1939` probe `return 0`). Store: vendored `QdrantConnection` over the gateway (`canonical_enrich.py:972`, `canonical_index.py:607-623`), `index_exist` swallows after `_retry` (`qdrant_conn.py:1320-1325`; `_retry` `:1064-1074`, `ATTEMPT_TIME = 2` `:55`). `/exists` relayed (`gateway.go:649`; vision name admitted for reads `:901-904`). The `counters.install` wrappers call through (`canonical_enrich.py:848-864`). | No Go enrichment GC (Go coordinates; the fork code runs). See "Go coordinator". | **C** (stale GROUP kept = the double-chip, ranking only). Trigger: prod's fix taken at the re-vendor, or a lab store-outage drill. |
| G2. structure merger (F51/F52) | **Not reached** (chain above); `canonical_plan.py:414-418` refuses `structure_compile`. | Upstream Go structure merge deletes through `DeleteChunks` with errors returned (`knowledge_compile/writer.go:640-645`); `ChunkStore.Search` lists collections strictly (`chunkstore_search.go:187-212`). "Empty load → replace all" not found in what was read (INFERRED). | **D** |
| H (scope addition). Infinity / SereneDB / GaussDB `delete` swallow internally | **Not reached.** Qdrant is forced in every store mode: `set_engine_settings` sets `DOC_ENGINE_QDRANT = True` (`canonical_index.py:536-545`) and each store mode installs `qdrant_connection(...)` as `docStoreConn` (`canonical_index.py:928`, `canonical_enrich.py:972`, query `canonical_query.py:609`, answer `canonical_answer.py:340-346`); bootstrap closes `docStoreConn` (`canonical_bootstrap.py:603`). No other engine's connection is constructed. | Go non-Qdrant engines (not run in the lab: `doc_engine: qdrant`, `docker/config_go/service_conf.go-lab.yaml.tmpl:6`; engine switch `engine/global.go:59-86`): **Infinity `DeleteChunks` has the twin** (`infinity/chunk.go:862-866`: any `GetTable` error → warn "does not exist, skipping", returns 0, nil); also warn-only deletes in `infinity/document.go:81,166`, `infinity/chunk.go:468`, `infinity/metadata.go:191`. ES (`elasticsearch/chunk.go:1029-1037`, `common.go:68-83`), SereneDB (`serenedb/chunk.go:382-387`), OceanBase (`oceanbase/crud.go:309-314`) and Vastbase (`vastbase/crud.go:427-432`) probe with an error-returning check. No GaussDB engine in Go. | **D** (lab runs Qdrant only). Note for upstream/go-live if the engine ever changes: Go Infinity `DeleteChunks` swallows. |
| I. memory store | Not reached. | `memory_message_service.go:388` checks the error. **No twin.** | **D** |

## Opposite direction (an empty or failed load drives a deletion of live data)
| Site | Lab reach | Go twin | Proposed class |
|---|---|---|---|
| **F45** loader `[]` → GC of every GROUP point | **Reached; traced to the stamp.** `canonical_enrich.py:992` → `task_handler.py:778` → `artifact_enrichment.py:160-161` (`index_exist` False → `[]`) → `groups` empty, VLM lane and writer skipped (`task_handler.py:803,834`) → generation re-check (`:875-879`) → `keep_gids = {}` (`:888`) → `gc_stale_group_points` (`:889`): if its own probe (`artifact_enrichment.py:1885`) answers True, every GROUP point of the document in the text and vision collections is deleted (`:1897-1910`) → `gc_stale_member_stamps` clears the ex-members' stamps (`:1935-1975`) → heading-prefix stage skipped (`task_handler.py:910`) → second generation re-check (`:928-932`) → no lane failure (`:939-946`) → stamp (`:947-957`) → `progress(1.0)` (`:958`). Nothing on this path gates on the chunk or group count. In the lab `update_by_id` is `DocumentAdapter.update_by_id` (`canonical_enrich.py:894`) → gateway W8 (`enrichment.go:541-594`), which checks the version value, the document's currency and the generation, not earlier failures. The gateway admits the GC delete (`gateway.go:1285-1288`, `enrichment.go:376-387`). `ClassifyEnrichment` returns **done** whenever the stamp equals the expected version, before it reads `call.Refusal` / `call.Backend` (`enrich_failure.go:311-328` vs `:353-370`). Permanent until a re-parse or version bump: INFERRED (the settle re-queue rule was not read in Go; the fork's design is that a matching version is not re-enriched, `task_handler.py:697-702`). Precondition: the text-collection probe fails on both `_retry` attempts (2, 1 s apart) or is refused by the gateway, while the GC probe a moment later succeeds. | Go has the signal: a 5xx/transport failure on the probe is recorded (`gateway.go:1027-1046`) and logged (`enrich.go:383-386`), but the stamp outranks it. **Caveat on that lever:** `firstBackend` is never cleared (`gateway.go:572-578`; `noteResourceOK`, `resource.go:79-94`, only clears the in-flight mark), so gating the stamp on it would also fail runs whose vendored `_retry` recovered. A narrower Go-side check: Go knows the document's text point ids before the run (`enrich.go:294`, `enrichment.TextChunkIDs`) and the run reports `stats.chunks` (`visioncanonical/enrich.go:214,241`); a non-empty id set with `chunks == 0` and `gc_removed > 0` is the F45 signature. | **A proposed** (reached in a live canonical mode, deletes live data, reports success, no automatic retry). If the operator weighs the precondition as rare: **C**, trigger "first lab outage drill, or first enrichment run that logs `fork enrichment gateway check failed on a backend` and ends done". |
| **F72/F73** vision twin survives a fallback (prod SUSPECTED) | **Reached; vendored copy has the same shape.** `task_handler.py:853` (vision-ON) → `build_and_index_vision_groups` → `retrieve_vision_vectors` (`artifact_enrichment.py:1785`) and `get_points_payloads` (`:1796`) answer `{}` on a probe False **or** any read error (`qdrant_conn.py:1373-1400`, `:1476-1506`) → `missing` → fallback (`:1805-1807`) → ordinary writer puts a text GROUP with the same gid (`task_handler.py:857-868`, `artifact_enrichment.py:1617-1641`). The vision GROUP of that gid is never deleted (the dedup at `:1841` runs only on the vision branch and deletes the text twin), and the GC keeps the gid (`task_handler.py:888`). A genuine fallback (a member that lost its late) does the same. | No Go enrichment writer; the gateway's text GROUP upsert check is shape and scope only (`gateway.go:1105-1124` → `checkGroupPoint`, `enrichment.go:186-221`). | **C**, Low (ranking duplicate). Trigger: prod confirms F72/F73, or a lab A/B shows a doubled group citation. |
| F51/F52, F59 | Not reached (G2, F2 rows). | see rows | **D** |
| F30 `storage_artifact_gc` (`vendor/api/db/services/storage_artifact_gc.py`) | **Not reached**: no caller in `canonical*.py`, `internal/`, `docker/`; operator tool. | none | **D** |
| F84 `scripts/audit_vision_image_refs.py --requeue` (scope addition) | **Not reached**: operator script, no caller (it calls `delete_vision_points_by_doc_id`, `audit_vision_image_refs.py:143`, but nothing calls `main`). | Go has no requeue-on-missing-blob path. Go blob-missing checks use the strict `ObjectExists` (`linked_file_repair.go:537-541,745,762`; `dataset/crud.go:569`); the gateway's `/objects/exists` answers through `g.ObjectExists` (`enrichment.go:425-447`). The swallowing `ObjExist` is not used for any missing-blob verdict that deletes or requeues (its 8 callers, B2 row). | **D** |

## Go twin: Qdrant connector and the prod fact correction
- `Client.CollectionExists` returns transport/status errors and treats an answer without `exists` as an error
  (`vision.go:39-50`). On delete paths only `skill_indexer.go:182,465` drop it (F2 row).
- Deletes on a missing collection: every Go delete probes first with that strict check and returns 0 only on a real
  `exists=false` (`docengine.go:323-326,931-934,683-686`; `chunkstore_update.go:32-35`; `vision_lifecycle.go:99-101,
  114-116,130-133`; `storage.go:372-378`). A raw delete without the probe (`DeleteMatchingPoints`, `storage.go:330-355`)
  scrolls first and returns the 404 as an error. **No Go code infers "absent" from a 404 text match on a delete**; the
  prod regex shape has no twin.
- 404 treated as success: `ChunkStore.DropChunkStore` (`chunkstore.go:228-233`) maps a 404 on the collection DELETE to
  nil, only after `CollectionExists` said true; the hidden case is the collection vanishing in between (goal state).
  Benign. Other 404→absent mappings are by-id reads (`chunkstore.go:90-94,442-446`; `docengine.go:540-544`, inv-204).
- The vendored delete under the lab gateway behaves as prod's: Qdrant's 404 is relayed unchanged
  (`gateway.go:1051-1055`), so `QdrantConnection.delete` raises on a missing collection (`qdrant_conn.py:1955-1959`).
  Nothing in the lab relies on it returning 0.
- The gateway's object delete returns 500 on a failed remove (`state.go:207-210`), so the index-mode rollback sees
  the failure.

## Go coordinator observation (G, F45, F72/F73)
`ClassifyEnrichment` (`enrich_failure.go:297-328`) treats an accepted stamp as done before `call.Refusal` (`:353`)
and `call.Backend` (`:364`); the W8 stamp route does not check them (`enrichment.go:541-594`). A probe the vendored
code swallowed (gateway 5xx, transport error, or a refusal of `/exists`) is logged (`enrich.go:378-386`) but cannot
fail the run. `firstBackend` is sticky (never cleared on a later success), so it is not by itself a safe gate (see
F45 row for a narrower signature).

## Go sweep: discarded or log-only delete/remove/drop errors (internal/, non-test)
- Discarded (`_ =`): `sync_document.go:110` (staged-object cleanup on an aborted sync; orphan only, the request
  already fails or committed): adjacent, Low. The rest are `os.Remove` of temp files.
- Log-only, success reported:
  - `document_crud.go:655-661` `cleanupFileReferences` blob remove (B2 row, new C);
  - `skill_indexer.go:194,303,404-406,419,467-469,927-929` (F2 row, RC-458 Go residual);
  - `skill_space.go:251,284,607` (skill spaces, same inert-on-Qdrant feature, INFERRED);
  - `admin/user_delete.go:586-600`, `dataset/crud.go:753-765`: documented post-commit second drops (orphan with no
    route); not this class;
  - `document_crud.go:269` `DeleteDocuments` per-document failure is logged and the count excludes it (reported
    through the count, not silent);
  - `infinity/*` warn-only deletes (H row; not run).
- Heuristic limits: matched by pattern; a delete whose error is handled through another variable name or more than
  4 lines later can be missed.

## Item 3 (new prod candidates)
- **(a) reset deletes chunks before `delete_chunk_images` scans them.** Vendored `reset_document_for_reparse` is
  reached only from API routes and the offline golden harness: **not reached** (chain above). For the record,
  Go `clearParseResults` calls `deleteDocumentChunkImages` (`document_parse.go:491`) before `deleteSourceChunks`
  (`:494`), and the fork purge reads text and vision image refs before any delete (`forkrun/purge.go:88-118`).
  Vendored half: **D**. Go ordering is the other agent's.
- **(b) F72/F73**: vendored copy identical in shape, reached via canonical enrich, proposed **C**. Go has no
  enrichment fallback of its own.

## Item RM (scope addition, prod `9fa4b7a93`, SUSPECTED): `rm_chunk` delete_all scans every row for images but deletes only non-compile rows
- **Lab reach: not reached.** Vendored `rm_chunk` (`vendor/api/apps/restful_apis/chunk_api.py:1331`, image scan
  `:1350`, vision regions `:1383`) is a route handler; codegraph finds no caller, and no canonical mode reaches an API
  route (forkquery gateway admits no delete, `forkquery/gateway.go:142-158`). The visual-graph figure entities that
  carry `img_id` are written by canonical vg, but the delete half of this item is API-only. Class **D**.
- **Go twin, delete-all route** (`DELETE /datasets/:dataset_id/documents/:document_id/chunks`, `router.go:445` →
  `ChunkService.RemoveChunks`, `chunk.go:1366-1426`): it does **no** image scan or image delete at all; `delete_all`
  deletes every row with that `doc_id` (`:1406-1408`, `DeleteChunks` strict, compile rows included). So the prod
  shape (images deleted, compile rows kept pointing at them) has no twin; the Go defect is the opposite: the deleted
  chunks' image objects are never removed (leak, no dangling reference). Whether the bounded fork engine accepts a
  bare `doc_id` delete condition was not read (INFERRED). Proposed lab-Go candidate, **C, Low** (orphan objects);
  trigger: go-live of the chunk delete-all route for datasets with chunk images.
- **Go twin, re-parse** (`clearParseResults`, `document_parse.go:476-494`):
  - image scan `deleteDocumentChunkImages` (`:921-960`) skips rows with a `compile_kwd` (`:950-952`) and sets no
    `IncludeUnavailable`;
  - row deletes: `deleteDocumentGeneratedChunks` (`wiki_refresh.go:200-212`, `doc_id` + `available_int: 0`, compiler
    products) and `deleteSourceChunks` (`:171-196`, ids from `loadSourceChunkIDs(..., includeUnavailable=true)`,
    which drops `compile_kwd` rows, `:142-157`).
  - So compile rows are neither scanned nor deleted here: no dangling image reference. The sets still differ in one
    place: hidden (unavailable) source rows and hidden generated rows are deleted but not scanned, so any image they
    carry leaks. INFERRED: on the upstream `ChunkStore` the search may apply a default availability filter; the
    bounded `DocEngine` comment says it applies none (`docengine.go`, Search doc comment), and the fork documents'
    images go first through the purge anyway. Low; fold into the B2 Go candidate.
- **After a `delete_chunk_images` raise the rows keep references to deleted objects until a retry**: the vendored
  path is not reached (above). Go: `clearParseResults` deletes images first and the rows after (`:491` then `:494`);
  a failed remove returns before any row delete, so rows can reference objects already removed earlier in the same
  scan until the retry. Same pre-existing shape, converges on retry; and the `ObjExist` guard (B2) can skip a remove
  silently, so that retry leaks rather than converges. No new class beyond B2.

## Proposed register changes (for the lab register writer)
1. Widen RC-458 (or a sibling entry) to the guarded-delete class, lab half:
   - vendored, reached: G (C), F45 (**A proposed**), F72/F73 (C);
   - vendored, not reached (D, chains above): A, B, B2, C, D (delete half), DI, E, F, F2, G2, H, I, F30, F84, the
     reset order;
   - Go: B2 twins (`ObjExist` guards, `cleanupFileReferences` log-only blob remove; C, Low, new); F2 skill-indexer
     swallows folded into RC-458's Go residual; Go Infinity `DeleteChunks` swallow noted, D (engine not run).
2. If F45 goes to A, a lab-side fix is possible in Go without touching the vendored tree (refuse or fail the run on
   the F45 signature). Needs its own design and review; not proposed as code here.
