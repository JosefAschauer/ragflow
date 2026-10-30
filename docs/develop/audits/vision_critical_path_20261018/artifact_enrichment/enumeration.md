# Artifact enrichment in the lab: enumeration (2026-10-30)

Operator D25/D26 (`../decisions.md`): remove the plan refusal `artifact_enrichment`
(`vision_sidecar/canonical_plan.py:403-405`) by running the fork's settle-time follow-up task in the lab; the sidecar runs
fork code, Go stays the only applier. The VLM lane may run live at acceptance only (sample first, estimate, hard caps).
This is an enumeration only: no design, no code. TIER complex.

Sources: two read-only explorer lookups (raw notes kept outside the repo), spot-checked by the main agent where marked
✓; amended after review r1 (`review_enumeration_r1.md`, Grok, every finding re-verified against the code). Fork paths are under `vision_sidecar/vendor/`.

## Hard facts

- Lab TCM copy (`415b04a62bad11f1b4cf95d41b044d0b`): `fork_dataset_profile.parser_config` has
  `artifact_enrichment_enabled` true, `visual_graph_enabled` true, `artifact_enrichment_vlm_model`
  `62812a38b00c11f1b27127838a5dd4f4` (SELECT 2026-10-30 ✓).
- Parity inventory rows 114-157 (`docs/develop/fork_parity_inventory.md:146-190`) list the fork's enrichment slices.
  Row 157: element groups are display and link data, never retrieval units (store-side `must_not exists
  artifact_group_kind`).
- RC-43 (no progress) and RC-44 (stale per-document lock) in `production_bug_register.md:1397-1406` are fork-side
  enrichment defects the lab would inherit (not read in detail here).

## 1. Fork: trigger and gates

| Item | Where |
|---|---|
| Queue helper, called at settle-to-DONE (`finished and not bad and not cancelled`) | `api/db/services/document_service.py:1727` → `:1780-1851` ✓ |
| Enable gate on the raw doc + KB configs (doc False wins, else KB, else doc, default off) | `rag/utils/vision_rag.py:149-179`; default `common/constants.py:257` |
| Skip: stored `artifact_enrichment_version` = expected version | `:1812-1814`; expected version `vision_rag.py:207-234` (base "7", `.vlm1.<xxh64(model)[:10]>` `:228`, `.hp1`) |
| Skip: live enrichment row (progress not -1/1); skip: per-doc Redis lock key exists | `:1818-1823`, `:1830` |
| Task row (task_type `artifact_enrichment`, pages MAX, digest xxh64(doc:version)) then Redis queue `common` | `:1832-1848` |
| Version cleared by `begin2parse` (reparse) | `document_service.py:1462-1476` |
| Other queue callers: settle resweep (batch 100 `common/constants.py:266`, re-checks DONE, no backoff, no retry cap) and per-doc config-change backfill; the settle entry is reached from `update_progress` `:1560` and `update_progress_immediately` `:1570` (from `pipeline_operation_log_service.py:150`) via `_sync_progress` `:1578` | resweep `get_docs_needing_enrichment_resweep` `:1918`, `_resweep_artifact_enrichment` `:1988` (call `:2007`); backfill `:1874` (call `:1899`) from `document_api.py:378` (`update_document` `:227`) |
| Settle loop excludes enrichment rows; a -1 on a non-ingestion task never FAILs the document | `:1590-1593`; non-ingestion set `task_service.py:47-57`, FAIL write `:553-559` |
| Cancel of every non-ingestion task of the document (raptor, graphrag, mindmap, visual graph, enrichment): Redis `-cancel` flag | `cancel_non_ingestion_tasks_of`, `task_service.py:879-894` |

## 2. Fork: the run (`TaskHandler._run_artifact_enrichment`, `rag/svr/task_executor_refactor/task_handler.py:667-919`)

Dispatch: `task_handler.py:213`, routed `:244-246` before the embedding bind; legacy executor refuses
(`task_executor.py:3214-3215`). Stale comment `task_handler.py:237-243` ("stub only").

Ordered steps:
1. Cancel check; document DONE re-check.
2. Redis lock `artifact_enrichment_lock_key(kb, doc)` (`vision_rag.py:182`), 1800 s, non-blocking; DONE re-check under
   the lock; `parse_generation = doc.process_begin_at`; the cancel check renews the lease, a lost lease aborts.
3. Read the document's text chunks in reading order (`load_ordered_chunks_for_enrichment`, `artifact_enrichment.py:134-201`,
   fields `:58-89`, pages of 500 `:90`, requires `available_int: 1` `:165`, excludes `compile_kwd` and existing group
   points, ordered by page / `chunk_order_int` / `chunk_sub_ord_int`; a chunk without ordinals is "unplaced",
   `has_required_ordinals` `:196-199`). Reads go through Qdrant scroll.
4. Deterministic discovery `discover_artifact_groups` (`:475-633`, pure; body not enumerated).
5. VLM lane when a VLM model is picked (§4).
6. Writers, chosen by `is_vision_enabled_for_doc`:
   - vision off: `build_and_index_ordinary_groups` (`:1560-1624`): text **embedding** per group, insert into the text
     collection, member stamps with `set_payload_fields`;
   - vision on: `build_and_index_vision_groups` (`:1689-1807`): no encode. Member vision point ids are derived, not
     stored: xxh64 of `vision::{doc}::block::{chunk}::{block}::{page}` and `vision::{doc}::region::{chunk}`
     (`:1650-1667`) from `source_blocks_json`, `img_id`, `position_int`, `doc_type_kwd`. It reads their late vectors
     (`retrieve_vision_vectors` `:1733`) and, because a point without a late is omitted there, an existence read
     (`get_points_payloads` `:1744`); pools them, inserts the group into the **vision** collection, deletes its text
     twin by id (`:1796`), stamps members in the text collection with exactly `artifact_group_id` and
     `artifact_group_ord` (`:1798-1803`). A group with any missing member or no usable late falls back to the
     ordinary writer (`:1731`, `:1753-1754`).
   - display panel `_stitch_group_display` (`:1427-1499`): reads member crops, writes object `{gid}.display.v3`
     (best effort).
   - group id = xxh64("group::" + doc_id + "::" + member keys) (`:608`, `:1303`), used as the point id (`:1587`); the
     store id is `uuid5(NAMESPACE_URL, "ragflow:" + hex)` for a non-UUID id (`rag/utils/qdrant_conn.py:225`). The
     gateway sees the uuid5 (its `pointKey`, `gateway.go:992-1002`, only normalizes UUID-shaped strings).
7. Parse-generation re-check; GC of stale group points by explicit id on text and vision (`:1810-1867`) and of stale
   member stamps with `delete_payload_fields` (`:1870-1931`).
8. P3 heading-prefix re-embed (`reembed_heading_prefixes_for_doc`, `artifact_enrichment.py:933-973`; call
   `task_handler.py:865-876`) when `artifact_heading_prefix_enabled` **or** any loaded chunk still has
   `heading_prefix_kwd` (rollback path, `:866-867`): per child `get` (Qdrant retrieve, `qdrant_conn.py:1303`), text
   embedding, then `insert` = a full upsert of the **existing** chunk id (`:944-952`, `qdrant_conn.py:1724`).
9. Re-check; on a VLM-lane failure: -1, groups kept, version not stamped; else stamp
   `document.artifact_enrichment_version` (the only document write) and progress 1.0.

## 3. Fork: readers of group points (retrieval, citations)

`rag/nlp/search.py`: `_exclude_group_points` def `:1165` (inv 157), called in the vision branch `:580`
(`_vision_branch_candidates` `:566`) and in text retrieval `:2712`; `_drop_group_candidates` def `:1202`, called
`:2559`, `:2560`, `:2829`; `annotate_group_displays` def `:1235`, called `:2930`, `:3133`; candidate key `:220-229`,
group hydration `:1084-1128`, ranked copy of `artifact_group_id` `:363`. Grounder and citation members: inventory rows 133-134 (`vision_pipeline.py`). The lab query seam runs the
vendored retrieval, so these readers already execute in the lab (unverified against a dataset that holds groups).

## 4. Fork: VLM lane

- Gate `task_handler.py:763`; model = the KB's `artifact_enrichment_vlm_model` only (`vision_rag.py:195-204`),
  resolved as IMAGE2TEXT (`artifact_enrichment.py:1026-1044`); prompt `rag/prompts/artifact_group_adjudication.md`.
- Candidates `discover_abstain_candidates` (`:642-789`: caption fans, tie runs, formula splits, broken OCR). **One chat
  call per candidate, no call cap** (no `max_calls` passed, `task_handler.py:768-771`; the callee caps only at
  `len(candidates)`, `artifact_enrichment.py:1167`); one image per member crop.
- Decisions cache: Redis hash `artifact_enrichment_vlm_decisions::{kb}::{doc}`, field xxh64(`ARTIFACT_ENRICHMENT_VLM_VERSION`,
  model, members, crops, reason, parse_generation) (`artifact_enrichment.py:1095-1105`); settled decisions only; **no TTL**; errors are re-asked.
- Any error → `ResidualVlmLaneError` after the kept merges; task -1, no stamp; the resweep re-queues with no backoff.

## 5. Fork: purge interplay

Reparse `_delete_document_indexes_for_reparse` (`document_api.py:89-104`) and delete `_purge_document_chunks`
(`document_service.py:1490`, deletes continue past `:1518`) remove every point with the document's `doc_id` (groups included) and its images
(`img_id`, `display_img_id`).

## 6. Lab: what exists

| Need | Lab today | Where |
|---|---|---|
| Hook at settle-to-DONE | none; fork run settles in `runForkDocument` (from `defaultRunDocumentTask`, `ingestion_service.go:1213`, call `:1226`) → `docState.apply` → `completeTask` (from `runTask` `:846`, call `:913`) | `internal/ingestion/service/fork_document.go:205-227` (`:226`), `ingestion_service.go:944-949` |
| Config-change backfill | decided and logged, dropped ("lab deferral fork_enrichment_backfill") | `internal/service/document/fork_document_update.go:461-484` ✓ |
| A follow-up task row | `ingestion_task` is one row per document (`uniqueIndex` on `document_id`) ✓; ledger `task` table has `task_type`, purge deletes only `task_type = ''` rows | `entity/ingestion_task.go:22`; `entity/task.go:22-34`; `forkrun/purge.go:129` |
| Queue | NATS subject `tasks.RAGFLOW`, ingestion type only; no follow-up subject | `internal/common/task.go:24-44`; enqueue `ingestion_task_service.go:817-822` |
| Sidecar mode for the work | plan / parse / index only (`canonical.py:406-450`); each call a fresh process | `forkrun/sidecar.go:124-157`; `visioncanonical/index.go` |
| Gateway: group point upsert (text), heading-prefix re-upsert of existing chunk ids | refused: id must be a canonical row of this attempt or a TOC point | `checkUpsert` `internal/ingestion/forkindex/gateway.go:807-839` (registered `:503`), `toc.go:329-355` |
| Gateway: vision point with a new id | refused: id must map to a unit of this range; settings fence | `checkVisionPoint` `forkindex/visiongateway.go:261-325` (only from `checkVisionUpsert` `:245`/`:254`, registered `gateway.go:504`), `:222` |
| Gateway: delete by id | only ids this attempt wrote ✓ | `gateway.go:963-977`, `:1005-1016` |
| Gateway: payload set / delete, points retrieve (`POST /collections/{c}/points`: `get` `qdrant_conn.py:1303`, `retrieve_vision_vectors` `:1347`, `_fetch_scoped_payload` `:1388` before every set `:1421` / delete `:1437`, `get_points_payloads` `:1454`) | no route (403) ✓ | `gateway.go:492-509` |
| Gateway: reads (scroll, count) | admitted | `gateway.go:505-506` ✓ |
| Object write (`{gid}.display.v3`) | not inventoried; the purge still removes it while a point's `display_img_id` names it (`imageRefs` reads `img_id`/`display_img_id` of every text point, `forkrun/purge.go:142-157`; vision refs `:91-99`, before the deletes `:107`/`:112`); an unreferenced object leaks. `restitch_group_displays` (`artifact_enrichment.py:1501`) has no production caller | `ForkObjectInventory` `entity/fork_profile.go:56-63` |
| Locks | run lease `forkrun_<doc>` (5 min, renew 1 min), tenant index lock `forkindex_<collection>`, vision runtime lease, settings-generation fence | `forkrun/lease.go:19-43`, `sidecar.go:71,107,157-180,290-310` |
| Models from the sidecar | Go resolves credential-free configs: embedding, vision (`visionmodel.go:49-130`), one chat slot (`chatmodel.go:63`); egress allow list per call (`canonical_index.py:882-895`, `canonical_bootstrap.py:104-189`) | — |
| VLM for enrichment | `artifact_enrichment_vlm_model` known only to settings (`internal/forksettings/parser_config.go:201`; `:200` enabled, `:202` heading prefix); no resolution, no endpoint slot | — |
| Version column | `document.artifact_enrichment_version` absent from `entity/document.go:22-45` and `DocumentListItem` `:48`; the lab copier drops it (`internal/forkquery/labdata/columns.go:44`, `:256`); nothing under `web/src` (`interfaces/database/document.ts:73-74` has the parser-config flags only) | — |
| Purge call sites | `PurgeDocument` interface `forkrun/runner.go:138`; called `runner.go:270` (`Run`) and `service/fork_document.go:366` (`purgeForkDocument` `:349`); CodeGraph misses both (interface call) | — |
| Purge of groups | covered: text `DeleteChunks {doc_id}` and vision delete by doc | `forkrun/purge.go:107`, `:112` |
| Redis and SQL (fork lock key, VLM decisions hash, `DocumentService.get_by_id`/`update_by_id`, task progress) | none in any lab mode: `REDIS_CONN = Closed()` and Peewee `connect`/`execute_sql` denied in parse (`canonical_bootstrap.py:375-376`, `:393`; `DocumentService`, `TaskService` and three more services `Closed()` `:394-395`) and index mode (`:488-489`, `:499`; services not replaced) | — |

## 7. Open questions for the design

1. Task carrier: a second row kind (ledger `task` with `task_type`) vs a field on `ingestion_task`; how the purge's
   `task_type = ''` filter and the ingestor's claim loop treat it.
2. Sidecar mode: a new `fork-enrich.v1` schema vs an index-mode variant; it must run the fork's
   `_run_artifact_enrichment` steps without the fork's Redis, SQL and settle loop.
3. Gateway attempt kind for enrichment: admit group point ids (the uuid5 of the fork's xxh64 group id) derived from the
   stored chunks, the points-retrieve route scoped to this document, member stamps (`artifact_group_id`,
   `artifact_group_ord` only) through payload set/delete, the heading-prefix re-upsert of existing chunk ids (content
   fields fixed, embed fields changed), the text-twin and GC deletes of this document's group points only, and the
   vision-group insert under the settings fence. Name every writer that reaches the new kind.
4. Single-flight and fences: the fork's Redis lock → the lab's run lease; parse-generation check → the lab's run
   identity; settings generation.
5. Version stamp: `document.artifact_enrichment_version` column in Go (inventory row 114, 144) and its clear on reparse.
6. VLM lane: a second model slot (IMAGE2TEXT) resolved from the KB pick; the decisions cache without Redis (or a Go-held
   store); **a lab call cap per run** (the fork has none) and stop-on-error instead of unbounded re-queue (D26).
7. Display panel object write and its inventory row (purge coverage).
8. Re-queue policy: the fork re-queues failures with no backoff; the lab needs a bound.
9. Answered (review r1 + lab store counts 2026-10-30): the lab path keeps whatever the fork chunker set (no sidecar or
   gateway code names the fields; `_make_point` copies the row, `qdrant_conn.py:951`; `checkUpsert` strips nothing).
   Lab TCM PDFs: ordinals on every chunk (1042/1042, 1062/1062), `source_blocks_json` on 1008/1042 and 592/1062,
   `doc_type_kwd` 34 and 470 (table/image producers only). Lab TCM EPUBs (153 and 442 chunks): none of the four.
   **Fork parity**: the fork's EPUB path sets no ordinals or source blocks (`rag/app/naive.py:1124-1127`,
   `:1432-1447`, `:1536-1562`; `deepdoc/parser/epub_parser.py`), so every EPUB chunk is unplaced and the vision
   writer cannot derive member ids. Producers: `rag/nlp/__init__.py:1005-1006`, `:1021-1029`, `:1143-1159`, `:1178`;
   the flow tokenizer also stamps `chunk_order_int` (`rag/flow/tokenizer/tokenizer.py:148`, not on the lab path).
10. Settings: `artifact_heading_prefix_enabled` (P3 re-embed) state on TCM.

## Not enumerated

Bodies of `discover_artifact_groups` and `discover_abstain_candidates`; the fork's own tests in detail (listed in the
raw notes); visual graph (its own enumeration after RC-42).
