I'll review the enumeration as a read-only pass: read the document, then check each named hook and writer with codegraph and the cited lines.The enumeration is not ready to hand to a design. The queue, the run order, and the gateway's refusal of a new group id are real, but the point id the gateway will see, the Qdrant routes the run actually calls, and the heading-prefix write are wrong or missing.

## High

1. The group id the gateway sees is a UUID, not the xxh64 hex. `artifact_enrichment.py:608` and `:1303` set `artifact_group_id` to xxh64 of `"group::" + doc_id + "::" + member keys`. `qdrant_conn.py:225` then stores `uuid5(NAMESPACE_URL, "ragflow:" + that hex)` whenever the id is not already a UUID (`artifact_enrichment.py:1587`). Open question 3 and section 2 tell a designer to admit the xxh64. Admit the uuid5 storage id `pointKey` already normalizes (`gateway.go:1005`).

2. The vision writer and every member stamp use Qdrant retrieve, which the route table does not admit. `routes` (`gateway.go:492-509`) allows count, scroll, and delete-by-id. `retrieve_vision_vectors` (`qdrant_conn.py:1347`), `get_points_payloads` (`:1454`), and `_fetch_scoped_payload` (`:1388`, called before every `set_payload` at `:1421` and `delete_payload` at `:1437`) all call `client.retrieve`. Section 6's "reads (scroll, count) admitted" does not cover that. Add `POST /collections/{c}/points` to the missing-route row next to payload set and payload delete.

3. The vision writer also needs an existence read, not only late vectors. `build_and_index_vision_groups` (`artifact_enrichment.py:1733`) reads `vision_late` via `retrieve_vision_vectors`, then `:1744` calls `get_points_payloads` because a stored point with no late is omitted from the first map. Region ids are xxh64 of `vision::{doc}::block::{chunk}::{block}::{page}` and `vision::{doc}::region::{chunk}` (`:1655-1666`), derived from `source_blocks_json`, `img_id`, `position_int`, and `doc_type_kwd`. A group with any miss falls back to the ordinary writer (`:1753-1754`). The text twin is deleted by id (`:1796`). Member stamps are only `artifact_group_id` and `artifact_group_ord` (`:1799-1802`). Say that in section 2, step 6.

4. Heading-prefix is a full upsert of existing chunk ids, and it also runs when the flag is off. The call is `task_handler.py:865-876`: it runs when `artifact_heading_prefix_enabled` is on or any loaded chunk still has `heading_prefix_kwd`. The glue is `reembed_heading_prefixes_for_doc` at `artifact_enrichment.py:933-973` (the `:933-975` cite is this file, and the function ends at 973). Each child is `get` then `insert` (`:944-952`), which is `PUT /points`, not `set_payload`. `checkUpsert` (`gateway.go:807-839`) admits only a canonical id of this attempt or a TOC point. Open question 3 does not admit that upsert. Replace step 8's line cite and add the upsert to the gateway attempt kind.

## Medium

5. Redis and SQL are denied in the modes the lab has, so section 6's "UNKNOWN" is answered. Parse mode sets `REDIS_CONN = Closed()` and replaces `DocumentService` and `TaskService` with `Closed()` (`canonical_bootstrap.py:390-395`) after `peewee.Database.connect` and `execute_sql` are denied (`:375-376`). Index mode does the same to Redis (`:499`) and Peewee (`:487-488`). The enrichment run's lock, decision hash, `DocumentService.get_by_id` / `update_by_id`, and task progress all need those. State that in the Redis row. Open question 2 already requires a mode that does not use the fork's Redis or SQL.

6. Text retrieval also excludes and drops groups. `_exclude_group_points` is defined at `search.py:1165-1175`. The vision-branch call is line 580, inside `_vision_branch_candidates` (`:566`). The text retrieval call is `:2712`. `_drop_group_candidates` (`:1202-1211`) is called at `:2559`, `:2560`, and `:2829`. `annotate_group_displays` (`:1235`, continues past `:1298`) is called at `:2930` and `:3133`. Section 3's `:575-580` is the vision call's neighborhood, not a second definition. Add `:2712` and `:2829`.

7. The version column is dropped on the lab copy, and neither the Go document nor the document list carries it. `internal/entity/document.go:22-45` and `DocumentListItem` (`:48`) have no `artifact_enrichment_version`. The copier drops it (`internal/forkquery/labdata/columns.go:44` and `:256`). No `artifact_enrichment_version` string exists under `web/`. `web/src/interfaces/database/document.ts:73-74` has the parser-config flags only. Open question 5 should name the copier and these two types.

8. "Cancel of enrichment only" (`task_service.py:879-890`) is `cancel_non_ingestion_tasks_of`, which skips every ingestion task and cancels the rest (raptor, graphrag, mindmap, and enrichment) through `:894`. Say "non-ingestion tasks", and extend the range to 894.

9. The current display object is purged when a point names it. `imageRefs` (`purge.go:143-157`) reads `img_id` and `display_img_id` from every text point of the document, and `VisionDocumentImageIDs` is read at `:91-99`, before the deletes at `:107` and `:112`. `entity/fork_profile.go:65` is only `ForkObjectInventory.TableName`; the struct is `:56-63`. Section 6 should say a follow-up object is purged when the group point's `display_img_id` names it, and an unreferenced object is not. `restitch_group_displays` (`artifact_enrichment.py:1501`) has no production caller.

## Low

| Cite in the enumeration | What is there |
|---|---|
| `vision_rag.py:207-236` | Function is 207-234. The model hash is `xxh64(...).hexdigest()[:10]` (`:228`), and the decision field (`artifact_enrichment.py:1095-1105`) hashes `ARTIFACT_ENRICHMENT_VLM_VERSION`, not the full analysis version. |
| `vision_rag.py:196-206` | `artifact_enrichment_vlm_model_for_doc` is 195-204. |
| `parser_config.go:200-201` as the VLM model | `:200` is `artifact_enrichment_enabled`, `:201` is the model, `:202` is `artifact_heading_prefix_enabled`. |
| `build_and_index_ordinary_groups` `:1560-1632` | Function ends at 1624. `:1631-1633` is `_VISUAL_DOC_TYPES`. |
| `build_and_index_vision_groups` `:1689-1808` | Return is 1807. |
| `load_ordered_chunks_for_enrichment` `:134-200` | Return is 201. The search also requires `available_int: 1` (`:165`) and pages 500 (`:90`). |
| `discover_artifact_groups` `:475-639` | Return is 633. |
| `discover_abstain_candidates` `:642-792` | Return is 789. `:792` is `_section_heading_text`. |
| `checkUpsert` `:807-841` | Function ends at 839. |
| `ingestion_service.go:913-918` as `completeTask` | That is the call in `runTask`. The function is `:944-949`. `runForkDocument` is `:205-227`; `docState.apply` is `:226`. |
| `document_api.py:89-97` | `_delete_document_indexes_for_reparse` is 89-104. |
| `_purge_document_chunks` `:1490-1518` | The function starts at 1490 and still has the image, text, vision, metadata, and task-row deletes after 1518. |
| `task_service.py:546-556` | The document FAIL write is the `if` at 553-559. `:45-62` is the non-ingestion set, and that part is right. |
| `:1930-2020` for the resweep | `get_docs_needing_enrichment_resweep` starts at 1919. `_resweep_artifact_enrichment` is 1988-2011. Batch 100 is `constants.py:266`. |
| VLM gate `:760-763` | The condition is the `if` at 763. The call at 768-771 omits `max_calls`; the callee then caps at `len(candidates)` (`artifact_enrichment.py:1167`). |
| Member stamp fields `:359-367` | The ranked chunk copies `artifact_group_id` at 363. `artifact_group_ord` is not in that span. |

`update_progress_immediately` (`document_service.py:1570`), reached from `pipeline_operation_log_service.py:150`, also enters `_sync_progress` and therefore the queue call at 1727. The three direct callers of `_maybe_queue_artifact_enrichment` are already listed: `:1727`, `:1899`, `:2007`.

## Open question 9

The lab parse and index path writes those four fields into the text payload when the fork chunker put them on the chunk. None of `vision_sidecar/canonical*.py` names them. `serialize_result` keeps the chunk dict (`canonical.py:310-339`; `test_canonical.py:235-245` keeps `source_blocks_json`). The runner forwards `canonical.Chunks` on the index request (`internal/ingestion/forkrun/runner.go:546`). Index mode deep-copies those chunks and `insert_chunks` runs (`canonical_index.py:770-794`). `_make_point` copies the whole row into the payload (`qdrant_conn.py:951`). `checkUpsert` checks `id`, `kb_id`, `doc_id`, `available_int`, and vector shape (`gateway.go:822-831`) and does not strip other payload keys. `ChunkFromRow` keeps `source_blocks_json` for vision unit ids (`gateway.go:1065`) and does not record the two ordinals or `doc_type_kwd`.

The fork sets them only on some chunks: `source_blocks_json` when blocks serialize (`rag/nlp/__init__.py:1005-1006`); `chunk_order_int` and `chunk_sub_ord_int` only for a tag-matched `flow_ord` (`:1025-1029`) or a table `docling_flow_ord` (`:1158-1159`); `doc_type_kwd` on the table and image producers (for example `:1178`). A chunk with no ordinal is stored without those keys, and the loader treats it as unplaced (`artifact_enrichment.py:147-150`). This was not checked against a live TCM point.

## Impact checked

Codegraph callers and impact, production edges only. Serena did not connect. `checkUpsert` and `checkVisionUpsert` are method values, so codegraph reports no callers. The registrations are `gateway.go:503` and `:507-508`.

| Symbol | Production callers codegraph reports | Enumeration |
|---|---|---|
| `_maybe_queue_artifact_enrichment` | `_sync_progress:1578` (call `:1727`), `trigger_enrichment_backfill_on_config_change:1874` (call `:1899`), `_resweep_artifact_enrichment:1988` (call `:2007`). Impact also reaches `update_progress:1560`, `update_progress_immediately:1570`, and `document_api.py:227` (`update_document`, call at `:378`). A same-named stub in `vision_sidecar/harness/gen_fork_settings_golden.py:596` is not the fork. | The three direct callers are listed. The immediate settle entry is not. |
| `_run_artifact_enrichment` | `handle:213`, branch `:244-246` | Matches |
| `build_and_index_vision_groups`, `build_and_index_ordinary_groups`, `gc_stale_group_points`, `gc_stale_member_stamps` | Only `_run_artifact_enrichment` | Matches |
| `runForkDocument` | `defaultRunDocumentTask` `ingestion_service.go:1213` | The function is cited; this caller is not |
| `completeTask` | `runTask:846`, call at `:913` | Cites the call range as the function |
| `checkVisionPoint` | `checkVisionUpsert:245` only | Cites the check, not the method-value route |
| `EnginePurger.PurgeDocument` | `runner.go:138`, then `purge.go:377` `Purge`, `runner.go:206` `Run`, `fork_document.go:349` `purgeForkDocument` | Cites the deletes at `purge.go:107` and `:112`, which are the right lines |

`mempalace wake-up` failed with permission denied on the Docker socket, so no palace context was loaded.

---

## Main-agent verification (2026-10-30)

Every finding was re-checked against the code (explorer pass, raw notes outside the repo). Findings 1-4, 6, 7 and 9
hold. Corrections: `pointKey` is `gateway.go:992-1002` and only normalizes UUID-shaped ids (finding 1); a fifth
retrieve site, `qdrant_conn.py:1303` (`get`, used by the heading-prefix path), was missed (finding 2); index mode closes
Redis and denies Peewee (`canonical_bootstrap.py:488-489`, `:499`) but does not replace `DocumentService`/`TaskService`
(finding 5); `checkVisionUpsert` is registered at `gateway.go:504`, not `:507-508` (Impact); the `PurgeDocument` callers
are `runner.go:270` and `fork_document.go:366`, the other rows are declarations (Impact); the loader's ordinal check is
`has_required_ordinals` `artifact_enrichment.py:196-199`; `get_docs_needing_enrichment_resweep` starts at `:1918`.
Open question 9 was additionally checked against the lab store and the fork's EPUB path (fork parity: EPUB chunks carry
no ordinals). All accepted corrections are folded into `enumeration.md`.
