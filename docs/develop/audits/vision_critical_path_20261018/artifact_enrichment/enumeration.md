# Artifact enrichment in the lab: enumeration (2026-10-30)

Operator D25/D26 (`../decisions.md`): remove the plan refusal `artifact_enrichment`
(`vision_sidecar/canonical_plan.py:403-405`) by running the fork's settle-time follow-up task in the lab; the sidecar runs
fork code, Go stays the only applier. The VLM lane may run live at acceptance only (sample first, estimate, hard caps).
This is an enumeration only: no design, no code. TIER complex.

Sources: two read-only explorer lookups (raw notes kept outside the repo), spot-checked by the main agent where marked
✓. Fork paths are under `vision_sidecar/vendor/`.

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
| Skip: stored `artifact_enrichment_version` = expected version | `:1812-1814`; expected version `vision_rag.py:207-236` (base "7", `.vlm1.<xxh10(model)>`, `.hp1`) |
| Skip: live enrichment row (progress not -1/1); skip: per-doc Redis lock key exists | `:1818-1823`, `:1830` |
| Task row (task_type `artifact_enrichment`, pages MAX, digest xxh64(doc:version)) then Redis queue `common` | `:1832-1848` |
| Version cleared by `begin2parse` (reparse) | `document_service.py:1462-1476` |
| Other queue callers: settle resweep (batch 100, re-checks DONE, no backoff, no retry cap) and per-doc config-change backfill | `:1566`, `:1930-2020`; `:1874-1901` from `document_api.py:378` |
| Settle loop excludes enrichment rows; a -1 on a non-ingestion task never FAILs the document | `:1590-1593`; `task_service.py:45-62`, `:546-556` |
| Cancel of enrichment only | `task_service.py:879-890` |

## 2. Fork: the run (`TaskHandler._run_artifact_enrichment`, `rag/svr/task_executor_refactor/task_handler.py:667-919`)

Dispatch: `task_handler.py:213`, routed `:244-246` before the embedding bind; legacy executor refuses
(`task_executor.py:3214-3215`). Stale comment `task_handler.py:237-243` ("stub only").

Ordered steps:
1. Cancel check; document DONE re-check.
2. Redis lock `artifact_enrichment_lock_key(kb, doc)` (`vision_rag.py:182`), 1800 s, non-blocking; DONE re-check under
   the lock; `parse_generation = doc.process_begin_at`; the cancel check renews the lease, a lost lease aborts.
3. Read the document's text chunks in reading order (`artifact_enrichment.py:134-200`, fields `:58-89`, excludes
   `compile_kwd` and existing group points, ordered by page / `chunk_order_int` / `chunk_sub_ord_int`).
4. Deterministic discovery `discover_artifact_groups` (`:475-639`, pure; body not enumerated).
5. VLM lane when a VLM model is picked (§4).
6. Writers, chosen by `is_vision_enabled_for_doc`:
   - vision off: `build_and_index_ordinary_groups` (`:1560-1632`): text **embedding** per group, insert into the text
     collection, member stamps with `set_payload_fields`;
   - vision on: `build_and_index_vision_groups` (`:1689-1808`): no encode; reads stored late vectors of the members
     (`retrieve_vision_vectors`), pools them, inserts the group into the **vision** collection, deletes its text twin,
     stamps members in the text collection; groups without usable vectors fall back to ordinary groups.
   - display panel `_stitch_group_display` (`:1427-1499`): reads member crops, writes object `{gid}.display.v3`
     (best effort).
   - group point id = xxh64("group::" + doc_id + "::" + member keys) (`:608`, `:1303`).
7. Parse-generation re-check; GC of stale group points by explicit id on text and vision (`:1810-1867`) and of stale
   member stamps with `delete_payload_fields` (`:1870-1931`).
8. P3 heading-prefix re-embed when `artifact_heading_prefix_enabled` (`:933-975`, text embedding, insert).
9. Re-check; on a VLM-lane failure: -1, groups kept, version not stamped; else stamp
   `document.artifact_enrichment_version` (the only document write) and progress 1.0.

## 3. Fork: readers of group points (retrieval, citations)

`rag/nlp/search.py`: `_exclude_group_points` `:575-580`/`:1165-1173` (inv 157), candidate key `:220-229`, group
hydration `:1084-1128`, member stamp fields `:359-367`, `annotate_group_displays` `:1235-1290`, drop guard
`:1202-1207`. Grounder and citation members: inventory rows 133-134 (`vision_pipeline.py`). The lab query seam runs the
vendored retrieval, so these readers already execute in the lab (unverified against a dataset that holds groups).

## 4. Fork: VLM lane

- Gate `task_handler.py:760-763`; model = the KB's `artifact_enrichment_vlm_model` only (`vision_rag.py:196-206`),
  resolved as IMAGE2TEXT (`artifact_enrichment.py:1026-1044`); prompt `rag/prompts/artifact_group_adjudication.md`.
- Candidates `discover_abstain_candidates` (`:642-792`: caption fans, tie runs, formula splits, broken OCR). **One chat
  call per candidate, no call cap** (no `max_calls` passed, `task_handler.py:768-771`); one image per member crop.
- Decisions cache: Redis hash `artifact_enrichment_vlm_decisions::{kb}::{doc}`, field xxh64(version, model, members,
  crops, reason, parse_generation); settled decisions only; **no TTL**; errors are re-asked.
- Any error → `ResidualVlmLaneError` after the kept merges; task -1, no stamp; the resweep re-queues with no backoff.

## 5. Fork: purge interplay

Reparse `_delete_document_indexes_for_reparse` (`document_api.py:89-97`) and delete `_purge_document_chunks`
(`document_service.py:1490-1518`) remove every point with the document's `doc_id` (groups included) and its images
(`img_id`, `display_img_id`).

## 6. Lab: what exists

| Need | Lab today | Where |
|---|---|---|
| Hook at settle-to-DONE | none; fork run settles in `runForkDocument` → `completeTask` | `internal/ingestion/service/fork_document.go:205-228`, `ingestion_service.go:913-918` |
| Config-change backfill | decided and logged, dropped ("lab deferral fork_enrichment_backfill") | `internal/service/document/fork_document_update.go:461-484` ✓ |
| A follow-up task row | `ingestion_task` is one row per document (`uniqueIndex` on `document_id`) ✓; ledger `task` table has `task_type`, purge deletes only `task_type = ''` rows | `entity/ingestion_task.go:22`; `entity/task.go:22-34`; `forkrun/purge.go:129` |
| Queue | NATS subject `tasks.RAGFLOW`, ingestion type only; no follow-up subject | `internal/common/task.go:24-44`; enqueue `ingestion_task_service.go:817-822` |
| Sidecar mode for the work | plan / parse / index only (`canonical.py:406-450`); each call a fresh process | `forkrun/sidecar.go:124-157`; `visioncanonical/index.go` |
| Gateway: group point upsert (text) | refused: id must be a canonical row of this attempt or a TOC point | `internal/ingestion/forkindex/gateway.go:807-841`, `toc.go:329-355` |
| Gateway: vision point with a new id | refused: id must map to a unit of this range; settings fence | `forkindex/visiongateway.go:261-325`, `:222` |
| Gateway: delete by id | only ids this attempt wrote ✓ | `gateway.go:963-977`, `:1005-1016` |
| Gateway: payload set / delete | no route (403) ✓ | `gateway.go:492-509` |
| Gateway: reads (scroll, count) | admitted | `gateway.go:505-506` ✓ |
| Object write (`{gid}.display.v3`) | inventory covers parse-time object writes; follow-up writes not covered | `entity/fork_profile.go:65`, `forkrun/purge.go:65-131` |
| Locks | run lease `forkrun_<doc>` (5 min, renew 1 min), tenant index lock `forkindex_<collection>`, vision runtime lease, settings-generation fence | `forkrun/lease.go:19-43`, `sidecar.go:71,107,157-180,290-310` |
| Models from the sidecar | Go resolves credential-free configs: embedding, vision (`visionmodel.go:49-130`), one chat slot (`chatmodel.go:63`); egress allow list per call (`canonical_index.py:882-895`, `canonical_bootstrap.py:104-189`) | — |
| VLM for enrichment | `artifact_enrichment_vlm_model` known only to settings (`internal/forksettings/parser_config.go:200-201`); no resolution, no endpoint slot | — |
| Purge of groups | covered: text `DeleteChunks {doc_id}` and vision delete by doc | `forkrun/purge.go:107`, `:112` |
| Redis (fork lock key, VLM decisions hash) | the sidecar has no Redis access in index mode (UNKNOWN: confirm) | — |

## 7. Open questions for the design

1. Task carrier: a second row kind (ledger `task` with `task_type`) vs a field on `ingestion_task`; how the purge's
   `task_type = ''` filter and the ingestor's claim loop treat it.
2. Sidecar mode: a new `fork-enrich.v1` schema vs an index-mode variant; it must run the fork's
   `_run_artifact_enrichment` steps without the fork's Redis, SQL and settle loop.
3. Gateway attempt kind for enrichment: admit group ids derived from the fork's id rule and the stored chunks, member
   stamp fields only (`set_payload_fields` field list), GC deletes of this document's group points only, and the
   vision-group insert under the settings fence.
4. Single-flight and fences: the fork's Redis lock → the lab's run lease; parse-generation check → the lab's run
   identity; settings generation.
5. Version stamp: `document.artifact_enrichment_version` column in Go (inventory row 114, 144) and its clear on reparse.
6. VLM lane: a second model slot (IMAGE2TEXT) resolved from the KB pick; the decisions cache without Redis (or a Go-held
   store); **a lab call cap per run** (the fork has none) and stop-on-error instead of unbounded re-queue (D26).
7. Display panel object write and its inventory row (purge coverage).
8. Re-queue policy: the fork re-queues failures with no backoff; the lab needs a bound.
9. Does the lab parse write every field the loader needs (`chunk_order_int`, `chunk_sub_ord_int`, `source_blocks_json`,
   `doc_type_kwd`; inventory row 115)? Check against a lab-parsed TCM document.
10. Settings: `artifact_heading_prefix_enabled` (P3 re-embed) state on TCM.

## Not enumerated

Bodies of `discover_artifact_groups` and `discover_abstain_candidates`; the fork's own tests in detail (listed in the
raw notes); visual graph (its own enumeration after RC-42).
