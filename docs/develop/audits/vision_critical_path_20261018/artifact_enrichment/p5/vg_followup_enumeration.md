# Visual-graph follow-up and `source_name`: enumeration v2 (2026-11-05)

**Changelog.** v1 (387ddd9e1). v2 folds review r1's findings F1-F13 (`review_vg_enumeration_r1.md`, f26fcf553), each
re-checked against code; decision D27 (`decisions.md:94`, b152b8b7c); register entries RC-112 and RC-113
(`production_bug_register.md:2355,2375`); and rebase invariants L24/L27. Changes: E2 has the full purge and delete
inventory (F1, F2, F7) and an owner-field table (F3); E1 fixes Q7 (F4), adds `delete_index` and the refresh writer
(F9, F11), and corrects the line numbers (F13); E3 covers the lock and engine (F5, F6); E4 covers Docling's temp file,
the title tokens and the Go/contract pins (F8, F10); the point-id question is settled (F12); E6 Q2 is restated as the
D27 requirement and RC-113 is an input.

Audit only, for D25 (`decisions.md:92`): replace the plan refusal `visual_graph` with the fork's settle-time
visual-graph (VG) build, run as a lab follow-up ("sidecar runs fork code, Go is the only applier"), and settle the
`source_name` refusal from P5 (`p5/run.md`). No code or lab state was changed. Queries were read-only: lab MySQL
SELECT, lab Qdrant `count`/`scroll` through `ragflow-go-app-api-1` → `qdrant-go`, production MySQL SELECT on
`rf-mysql-1` under `timeout 30`. Production Qdrant was not queried. Vendored fork = `vision_sidecar/vendor` (fork
22bb64331). `ragflow_p1` has the same path and the same line numbers for the checked lines (`document_service.py`
1830/1842; the reviewer checked `visual_graph.py` in p1 fb44e9f4d). **INFERRED** marks anything not observed.

## 0. Corrections to the brief's hard facts

1. **A re-parse does not delete VG rows; it leaves them stale.** VG rows have no `doc_id` field: 0 of the 314,126
   lab TCM `vg1` rows have one (count with `must_not is_empty doc_id`). The document is named only in `source_id`
   (an array). `PurgeDocument` deletes text rows by `{"doc_id": docID}` (`internal/ingestion/forkrun/purge.go:107-111`),
   so the rows survive; the copier records this as G8 (`internal/forkquery/labdata/importer.go:1296`). The fork does
   the same on re-parse: `_delete_document_indexes_for_reparse` deletes by `doc_id` (`vendor/api/apps/restful_apis/
   document_api.py:88-103`; RC-112, 5 callers). Only the fork's document delete and failed-parse purge detach
   `source_id`-owned rows: `detach_document_qdrant_ownership` (`document_service.py:951-1020`) through
   `_purge_document_chunks` (`:1587`, call `:1597`), whose callers are `remove_document` (`:759`) and the settle's
   FAIL purge (`:1770`). D27 makes the detach a requirement for every lab purge (E6 Q2).
2. The fork line cited at `canonical_plan.py:430` and `vision_sidecar/CANONICAL.md:314` (`document_service.py:1654`) is
   out of date: the settle hook is now at `document_service.py:1826-1830` and the helper at `:1842-1886`. The
   `purge.go:32-37` comment is out of date too: it cites `_purge_document_chunks (document_service.py:1406-1470)`,
   which is now at `:1587` and contains the detach that `PurgeDocument` lacks.
3. The `visual_graph_*` keys live in `fork_dataset_profile.parser_config` (`internal/entity/fork_profile.go:16-36`;
   query time reads them through `route.ParserConfigs`, `internal/forkquery/route/datasets.go:15-33`). The lab's
   `knowledgebase.parser_config` holds the upstream DSL instead. The lab `knowledgebase` table has **no
   `visual_graph_task_id` column**; the copier drops it (`internal/forkquery/labdata/columns.go:43,229`).

## E1. The fork's VG build, end to end

**Trigger (settle)**: `DocumentService._sync_progress` → `if finished and not bad and not cancelled:
cls._maybe_queue_visual_graph(d)` (`document_service.py:1826-1830`). It is called just before
`_maybe_queue_artifact_enrichment` (`:1837`). The gate (`:1842-1886`) requires all of:
- the KB's `parser_config.visual_graph_enabled` (`:1855`; a KB key only, no per-doc override);
- no other doc of the KB with `run == RUNNING` (`:1856-1866`, "batch tail");
- `kb.visual_graph_task_id` does not name a task with progress outside {-1, 1} (`:1870-1874`).

It queues `queue_raptor_o_graphrag_tasks(… ty="visual_graph", fake_doc_id=GRAPH_RAPTOR_FAKE_DOC_ID,
doc_ids=[doc_row["id"]])` and stores `visual_graph_task_id` (`:1880-1883`). Exceptions are swallowed (`:1885`).

**The trigger is lost in two cases (F4 → RC-113).**
- While a build is in flight, a tail document that settles **returns at `:1870-1874` and records nothing**. Nothing
  replays it: the `update_progress` re-sweep covers enrichment only (RC-113). Documents that settle during a build
  (TCM: 16.5 h) stay out of the graph until a later settle or a manual run. v1's claim that "a later tail queues
  another build" was wrong.
- The hook runs only when the last finisher succeeds (`:1826`). A batch whose last document fails queues nothing.
- The docstring's benign race (two tail finishers both pass, a duplicate build, `:1849-1851`) still applies.

**Manual control surface** (`vendor/api/apps/services/dataset_api_service.py`): `_VALID_INDEX_TYPES` includes
`visual_graph` (`:61,78,89`); `run_index` (`:1101`); `trace_index` (`:1164`); `delete_index(…, "visual_graph")` (`:1440`,
F11). For a non-graph type, `delete_index` sets the Redis `<task_id>-cancel` flag (`:1480-1489`), deletes the task row
when `wipe` (`:1491-1493`), and clears the `*_task_id`/`*_finish_at` fields (`:1591`), without wiping rows (INFERRED
from the visible branch; no row delete for `visual_graph` was found in `:1440-1593`). A marker-aware text-graph wipe
that excludes `vg1` is `graphrag_row_delete_condition` (`:1015`) and `delete_knowledge_graph` (`:1086`).

**Second writer (F9)**: `refresh_depicted_in_for_kb` (`vendor/rag/visual_graph.py:2461`) is not a trigger. It is a
separate writer: it replaces only the shared-space `depicted_in` rail and rewrites degree-derived entity `rank_flt`
(`:2317-2330,2361`). It takes its own lease. Callers are tests only (`vendor/test/unit_test/rag/test_visual_graph_
refresh.py:340`). If it is ever wired, it needs its own gateway surface.

**Task / queue**: task type `visual_graph` maps to `PipelineTaskType.GRAPH_RAG` (`vendor/rag/svr/task_executor.py:211`).
It is a non-ingestion type (`vendor/api/db/services/task_service.py:47-48`) and a KB-level fan-out type, hydrated with
`doc_ids`/`kb_id` (`task_executor.py:355-362`), on the fake doc id `graph_raptor_x` (production row). Handler:
`TaskHandler._run_visual_graph` (`task_executor_refactor/task_handler.py:299-300,627-687`). An unresolvable task is set
to -1 so the in-flight guard cannot block forever (`task_executor.py:376-391`).

**Inputs** (`run_visual_graph_for_kb`, `visual_graph.py:1970-2290`):
- All of the KB's vision points: a scroll of `ragflow_<tenant>_<kb>_vision`, else the legacy collection filtered by kb
  (`_load_vision_points:1895-1958`; Qdrant only, `:1912-1919`). GROUP points are skipped, region points are figures,
  and page-only docs degrade (`select_figure_points:94-129`).
- Mutual kNN over the stored pooled dense multivector via `query_batch_points`, batch 16, limit 2k+1, k =
  `visual_graph_knn_k` (default 6); any kNN failure aborts before the write (`:2021-2064`). Scope
  `visual_graph_scope`, default `dataset` (`graph_scope:355-362`): edges can cross documents. TCM has no scope key.
- Text chunks: a KB-wide scroll of `ragflow_<tenant>` that excludes KG rows, `compile_kwd`, raptor, `available_int<1`
  and rows without a dense vector (`_evidence_text_extension:451-590`, filter `:497-508`); then text mutual kNN with
  `text_k` (TCM 6).
- `depicted_in` alignment (`align_k`, TCM 8) reads the KB's graphrag entities (`_align_entities_to_figures:893`). With
  no KG it is a no-op (production log: "no text entities in the KG yet").
- 6b cross-modal (`text_vision_budget`, TCM 2000; `:2138-2164`); harvest (`:2170-2180`) and clusters (`:2183-2189`) are
  off for TCM.

**Model calls**: no LLM or VLM. (a) The KB text embedding model embeds every row (`_embed_rows:1646-1675`, batches of
64); this is the long phase. (b) The KB vision retrieval model, only when `align_k>0` or `tv_budget>0`
(`task_handler.py:651-676`, fail-closed). TCM uses jina-v4 for both (lab `knowledgebase.embd_id`;
`fork_dataset_profile`). It runs locally on the GPU and is not paid (INFERRED from the model id).

**Outputs**: rows in the text collection `ragflow_<tenant>` only (`index_name`, `:2195`), in graphrag shape, marked
`visual_graph_kwd="vg1"` (`:63-71`), with deterministic ids `xxh64("visual_graph:<kb>:<identity>")` (`_row_id:
1284-1287`). Lab row fields: `available_int 0`, `content_ltks`, `content_sm_ltks`, `content_with_weight`,
`from/to_entity_kwd` or `entity_kwd`/`entity_type_kwd`/`rank_flt`, `important_kwd`, `kb_id`, `knowledge_graph_kwd`,
`source_id`, `text_lexical_generation_kwd`, `visual_graph_kwd`, `weight_int`, and `q_<dim>_vec` (`:1674`). There is
**no `doc_id`**. Node names are `fig:<doc>:<page>:<vision point id>` and `txt:<doc>:<page>:<chunk id>` (`:77-78,351-352`).

**Scope and idempotence**: the build is dataset-scoped.
- Computation and embedding run **outside** the lease (`_build_rows` call `:2196-2206`).
- Under the KB lease `visual_graph_build:{kb}` (Redis, 300 s, renewed, fail-closed; `_kb_build_lock` defined at
  `:1760`, key at `:1778`) it deletes every `vg1` row of the KB (`:2220-2222`), checks that none remain
  (`:2223-2229`), inserts in batches of 64 (`:2231-2242`) and verifies the count (`:2244-2259`).
- A crash between the delete and the insert leaves the KB without a graph, never a mixed one (`:2214-2215`).
- Building after doc B changes therefore rewrites doc A's rows.

**Cost (production, read-only)**: TCM `visual_graph_task_id = 513b33f0…`, `doc_id graph_raptor_x`, progress 1, run
2026-10-30 18:40:02 → 10-31 11:11:17, "Visual graph done (59471.25s)". Output: 32,953 figures; 106,832 adjacent;
37,738 visually_similar; 0 depicted_in; 15,269 cross_modal_similar; **317,399 rows**. Text kNN was done by 19:40, 6b
took ~50 min (2,000 queries), and "writing graph rows" ran ~14.7 h (embed + write). Earlier attempts were -1:
2026-07-29/30/31, 2026-08-01 (×2, one "could not be resolved"), and 2026-10-30 15:58.

## E2. Writers, readers and deleters of VG (and other owner-field) rows in the lab

**Writers**: none in the lab today.
- The copier wrote the rows (F7): `Importer.write` (`internal/forkquery/labdata/importer.go:840`) with store selection
  `labdata.Stores` (`selection.go:85`, `VisualGraphFilter:52-58` = kb_id ∧ source_id ∈ docs ∧ non-empty
  `visual_graph_kwd`); export `export.go:125,390,437,569,893`.
- The copier also reads them back (`Importer.verify`, `:1100`) and can delete them: `Importer.rollback` (`:1192`) drops
  whole journalled collections.
- Rollback's guard `assertNoLabWork` (`:1243-1287`) checks `ingestion_task`, `pipeline_operation_log`, `document` and
  `knowledgebase`, **not `task`**. A dataset-level VG ledger row, or a VG rebuild with no new parse, would not block a
  rollback that drops the rows it describes (design input).

**Per-document purge paths (F1)**: every one converges on `EnginePurger.PurgeDocument` (`purge.go:66`), so a single
detach step there reaches all of them. Callers (CodeGraph):

| Caller | Path type |
|---|---|
| `Runner.Run` `forkrun/runner.go:298` | rerun / redelivery (prior ledger) |
| `purgeForkDocument` `ingestion/service/fork_document.go:382`, from `sweepForkPurges` `:337` | failed / stopped parse |
| `Guard.Purge` `purge.go:384-391`, reached from `deleteDataset` `service/dataset/crud.go:511` | dataset delete |
| `Guard.Purge` from `deleteExternalData` `admin/user_delete.go:240` | admin user delete |
| `Guard.Purge` from `deleteDocumentFull` `service/document/document_crud.go:292` | document delete |
| `Guard.Purge` from `RemoveDocumentKeepFile` `document_crud.go:349` | document delete (file kept) |
| `Guard.Purge` from `clearParseResults` `service/document/document_parse.go:471` | re-parse (after `PrepareForkReparse` admission) |
| `Guard.Purge` from `Reset` `service/document/fork_document_update.go:384` | fork config reset |
| `Guard.Purge` from `deleteConnectorDocumentChunks` `service/connector.go:1263` | connector |

**Dataset-wide deletes (F2)**:
- Dataset delete removes text rows with `deleteDatasetEngineData` (`service/dataset/crud.go:899-912`):
  `DeleteChunks({"doc_id": docIDs})` only. **VG rows of a deleted dataset survive as orphans in the tenant collection.**
  The fork differs: its dataset delete runs `remove_document` per doc → detach (`dataset_api_service.py:536`), and its
  `delete_idx(idx, kb_id)` returns without deleting for a non-empty dataset id (`vendor/rag/utils/qdrant_conn.py:1250-1252`).
- `DropChunkStore` (`internal/engine/qdrant/docengine.go:634-640`, `kb_id` condition), called from
  `service/tenant.go:358`, does remove them.
- Admin user delete `DeleteChunks({"kb_id": …})` (`admin/user_delete.go:372`) also removes them.
- Under D27 the detach inside `PurgeDocument` closes the dataset-delete gap, because `forkGuard.Purge` runs at
  `crud.go:511` before the engine delete. A kb-scoped marker delete is the alternative.

**Owner-field × family (F3, D27 scope)**. In the lab tenant collection, `source_doc_ids` and `doc_ids_kwd` are present
on 0 points, and `source_id` on 314,126 points, all `vg1`.

| Owner field | Fork family | Lab present | Lab writer | Lab purge reach today |
|---|---|---|---|---|
| `source_id` | visual graph (`vg1`) | 314,126 (TCM) | copier only | none (no doc_id) |
| `source_id` | GraphRAG entity/relation | 0 | none (sidecar refuses `llm_extras`/graph; GraphRAG shapes S4/S6 refused) | none |
| `source_doc_ids` | wiki / knowledge compile, dataset-merged structure (`dataset_api_service.py:2918-2928,3596,3642`) | 0 | none (`structure_compile` refused) | none |
| `doc_ids_kwd` | structure graph / dataset-merged kinds (`structure_graph_common.py:70-71`; `dataset_api_service.py:4045`) | 0 | none | none |
| (nav rows) | dataset nav: the fork detach also calls `remove_dataset_nav_doc_sync` (`document_service.py:961`; `vendor/rag/advanced_rag/knowlege_compile/dataset_nav.py:1948`) | not counted | none | none |
| `doc_id` | enrichment groups (`artifact_enrichment.py:165` scope) | 0 today | enrichment follow-up | yes, the doc_id delete |

The copier copies text rows by `doc_id` only (`TextFilter`, `selection.go:45-47`); VG is the one owner-field family it
copies. Payload indexes for all three owner fields exist on new collections (RC-40, `forkindex/gateway.go:627-631`).

**Query-time readers**:
- Sidecar `_expand_visual_neighbors` (`vendor/rag/nlp/search.py:699-760`; gated by `visual_graph_enabled` `:722` and
  `visual_graph_neighbor_k` `:725`, TCM 2) scrolls `visually_similar` relations (`:746-755`) and then reads the
  neighbours' vision points by id (`neighbor_point_ids`, `visual_graph.py:238`).
- Go gateway: S24 relation scroll and S25 by-id read (`internal/forkquery/shapes.go:68-82,391-396,840-845`;
  `registry.go:55-60`), allowed only when `Vision && VisualGraph`, from `route.DelegationFlags` (`datasets.go:68-91`,
  caller `service/chat_fork.go:165`). Invariant: `go_lab_rebase_prompt.md:1743`.
- KGSearch (`vendor/rag/graphrag/search.py:164-187`) is not live in the lab: GraphRAG shapes S4/S6 are refused
  (`shapes.go:70-72`). The harvest writer is refused (`internal/forkanswer/laberror.go:91,116`;
  `service/chat_fork.go:400`). The reviewer found no Go-native reader that leaks VG rows.

**Staleness after a re-parse (F12, settled from source)**:
- Page point ids are `xxh64("vision::<doc>::<page>")` (`vendor/rag/svr/task_executor.py:1495`). They survive a
  re-parse, so old edges resolve to new points with possibly different content.
- Region ids are `xxh64("vision::<doc>::region::<chunk id>")` (`:917`). They survive only if the chunk id does
  (INFERRED: chunk ids depend on content).
- Text node names embed chunk ids, with the same caveat.

**Enrichment interaction**:
- VG skips GROUP vision points (`visual_graph.py:111-114`).
- The text filter (`:497-508`) does not exclude enrichment GROUP text rows (`artifact_group_kind`,
  `artifact_enrichment.py:69-72,610-614`). A build after enrichment can therefore include them, and the 6b budget can
  spend on them (INFERRED, not run). Lab TCM has 0 such rows today.
- In the fork both hooks fire in the same settle tick (`document_service.py:1830,1837`) on different queues, so the
  order is a race (INFERRED).

## E3. The enrichment follow-up as template: reuse vs new

| Piece | Where | VG follow-up |
|---|---|---|
| Ledger `task` row, verdict JSON in `chunk_ids`, deterministic id, supersede | `forkrun/enrichment.go:28-260`; design Q1 `design.md:141-191` | Pattern reusable; **new**: dataset-scoped key (the fork uses fake doc `graph_raptor_x` + `doc_ids=[one real doc]`; no `visual_graph_task_id` column, §0.3). Must be visible to `assertNoLabWork` (E2) |
| NATS wake-up, `handleAndExecute` branch | design Q1; `ingestion/service/ingestion_service.go:83,503,543`; `fork_enrichment.go:165` | Reusable shape; new type and branch |
| Settle-time enqueue | `fork_enrichment.go` (design §3.1) | **New**. The fork's gate is "no other doc RUNNING" + in-flight guard, which loses triggers (RC-113). The lab needs a **durable "graph due" flag** per dataset: set by every settle and every D27 purge, cleared only by a build that started after it was set, re-checked when a build ends |
| Marker/backfill (`artifact_enrichment_backfill`, `MarkEnrichmentDue`, `DueMarkers`, `ResolveMarker`) | `forkrun/enrichment_marker.go:24-200` | Natural carrier for "due" (RC-113), and for retroactive builds (the fork builds retroactively, `task_handler.py:628-632`) |
| Sweep (`MaxEnrichmentRetries 3`, `EnrichmentStaleAfter`) | `enrichment.go:465-700` | Reusable pattern; the bounds must scale to a 16.5 h run (`EnrichBudget` 3 h, `enrich.go:25`) |
| Run lease `forkrun_<doc>` | `forkrun/lease.go:23-48`; L24 (`go_lab_rebase_prompt.md:1144`) | **New** KB-level lease mirroring `visual_graph_build:{kb}` (`visual_graph.py:1778`) |
| Tenant `CollectionLock` `forkindex_<collection>` | enrichment holds it across the **whole** sidecar call (`forkrun/enrich.go:278-282`, then `CallEnrich` `:310`); index mode the same (`sidecar.go:201`); parse indexing takes it | **Not reusable unchanged (F5)**: held for 16 h it would serialise every parse of the tenant. The fork computes outside its lease (`visual_graph.py:2196-2206`). Options: hold it only around the write window, or accept serialisation explicitly |
| Sidecar mode `fork-enrich.v1` | `CANONICAL.md:318+`; `canonical_bootstrap.py` | **New** mode running `run_visual_graph_for_kb`; budget ≥ 16.5 h |
| Gateway attempt kind `Enrichment` (doc-scoped) | `forkindex/gateway.go:100-140,286,515-557` | **New attempt kind**: KB-wide marker delete, inserts without doc_id with `_row_id` ids, count/scroll by marker, KB-wide text scroll, `points/query/batch` on vision and text (not in `routes`, `gateway.go:523-557`) |
| DocEngine conditions (F6) | Qdrant `parseChunkCondition` `internal/engine/qdrant/docengine.go:177-256`: keys `kb_id`, `doc_id`, `id`, `available_int` only (`:186-228`, default `:228-229`); a delete needs id/doc_id or `kb_id` alone (`:241-247`); no owner-array update | **New** engine primitive (or a direct client with read-back) for (a) the D27 detach: scroll by owner field, rewrite or delete; (b) a `visual_graph_kwd` marker delete. L27 (`go_lab_rebase_prompt.md:1477`) requires every purge step verified |
| Settings fence | design Q4; `sidecar.go:166-225` | Reusable (VG writes the tenant text collection) |
| Vision runtime lease | design Q4 A1 | Needed when `tv_budget>0`/`align_k>0`; the embedding runtime is busy ~14.7 h |
| Single applier: gateway forwards checked writes, Go writes terminal row | design Q2/Q3 | Same principle; ~317 k rows in 64-row upserts plus a count check (`visual_graph.py:2231-2259`) |
| Purge widening | `purge.go:129` | Under D27, `PurgeDocument` also detaches the owner fields and sets "graph due" (E6 Q2) |
| Per-run cap (D26) | design Q6 | n/a: no paid call |

## E4. Admission: `visual_graph` and `source_name`

**`visual_graph`** is refused in `admission()` at `vision_sidecar/canonical_plan.py:430-432`, from the KB config only.
Callers: `plan` (`:479`) and `judge` (`canonical_admit.py:95`). Go maps it to "stage not admitted"
(`forkrun/runner.go:41,272-273`; `forkrun/admit.go:291-292`). Contract row: `vision_sidecar/CANONICAL.md:314`, which
carries the stale `:1654` (F10).

Pins and anchors that move (F10):
- Python: `test_canonical_plan.py:520,716,736` and `test_canonical_admit.py:145,178,187,265-266`.
- **Go integration pin**: `internal/visioncanonical/admit_integration_test.go:82-110` (`//go:build integration`),
  which expects `["visual_graph"]` when the flag is on.
- Go unit tests use `"visual_graph"` only as a sample refusal string. They keep passing but become fiction once the
  stage is admitted, so they should move to a stage that is still refused: `forkrun/admit_test.go:87`,
  `runner_test.go:505`, `service/document/document_reparse_test.go:367,443,542,637,662,694,798`,
  `sync_document_test.go:382`, and `visioncanonical/admit_test.go` (per the reviewer, `:27-90`).
- Invariants: `go_lab_rebase_prompt.md:1300`, `:1743`, plus L24 `:1144` (one fork purge under the run lease) and L27
  `:1477` (purge, dataset and user delete coverage), which the D27 detach extends.

Gate values: in `fork_dataset_profile`, TCM has `visual_graph_enabled True` (`align_k 8`, `neighbor_k 2`, `text_k 6`,
`text_vision_budget 2000`); Psychology and music have `False`. The key also appears in `fork_document_config`:
Psychology 17 rows, 13 `gv-*` test datasets 1 each (values not read). The gate reads only the KB config.

**`source_name`**: `canonical.check_source_name` (`canonical.py:173-179`) refuses `/`, `\`, NUL, control characters,
`.`/`..` and names over 255 bytes. Callers: `read_source` (`:185`) and `check_document` (`canonical_admit.py:76`). Go
reports "request not admissible: source_name" (`forkrun/admit.go:290`). Pins: `test_canonical_admit.py:40-44`
(`"a/b.pdf"`), `:120-125,148,275`; `test_canonical_plan.py:131`. Anchor: `go_lab_rebase_prompt.md:2116`. The rule is
unchanged since 926246d92 (2026-10-02).

The document (lab = production): `1d68adfb1c2b905477a7725a383d92bf`, `name` = `location` = `"ebooks / Chin-Medizin_en
/ Zhou, Jiaju / Encyclopedia of Traditional Chinese (403) / Encyclopedia of Traditional Chi - Zhou, Jiaju.pdf"`
(~140 bytes), `source_type webdav/1b347a11…`; `file.source_type knowledgebase`, the same `location`. It is the only TCM
doc with `/` in its name. Production parsed it (chunk_num 1067).

Where the name goes:
- **Object key.** Go `GetDocumentStorageAddress` (`service/document/document_crud.go:24-55`) returns `(doc.KbID,
  doc.Location)` for a non-local file (`:51-54`). The fork's `File2DocumentService.get_storage_address`
  (`vendor/api/db/services/file2document_service.py:83-96`) uses the same rule, so production's key also contained
  `/`.
- The lab object exists at `/data/ragflow-go/415b…/ebooks /…/ Encyclopedia of Traditional Chi - Zhou, Jiaju.pdf` (read-only `ls`).
- **Not observed**: Go reading that key in P5. An `Invalid` verdict is refused at `admit.go:289-290`, before
  `admitResources` → `checkSource` (`:293-294`, `:339-367`).
- **Sidecar.** The source arrives as base64 (`forkrun/runner.go:251-261,702,727`). The sidecar keys an in-memory pseudo
  bucket by `("canonical-source", name)` (`canonical.py:254-257`; `canonical_plan.py:157`;
  `canonical_bootstrap.py:398-401`). Other name uses:
  - equality with `task.name` (`canonical.py:146`, `canonical_plan.py:70`, `canonical_index.py:177-178`);
  - `.pdf` / `.epub` suffix checks (`canonical.py:82-86,161`, `canonical_index.py:182`, `canonical_plan.py:386`);
  - element grouping's `.pdf` regex (`vendor/rag/utils/element_grouping.py:50-54`, through `canonical_plan.py:452`);
  - enrich mode's non-empty check (`canonical_enrich.py:131`).
- **Correction (F8): the name does reach a file path through Docling.** Docling is an admitted local layout
  (`LOCAL_LAYOUT_PARSERS`, `canonical.py:28`; TCM `layout_recognize: Docling`). `parse_pdf` writes the binary to
  `<output_dir or cwd/.docling_tmp>/Path(filepath).name` (`vendor/deepdoc/parser/docling_parser.py:1361-1372`), and the
  server request uses the same basename (`:1189`). With `/`, `Path(...).name` is the last segment, `" Encyclopedia of
  Traditional Chi - Zhou, Jiaju.pdf"` (leading space), so there is no traversal. Two concurrent parses with the same
  basename in one temp dir could collide (INFERRED; the output_dir is not traced).
- **Title tokens (F8)**: `naive.py:1284` sets `docnm_kwd = filename` and `title_tks = tokenize(filename minus
  extension)`. A full path name puts every path segment into the title tokens and `docnm_kwd`, as production does.
- Production session (relayed, not re-verified): the fork's vision path has no `/` check; the only `/`-sensitive key
  logic is `rag/utils/minio_conn.py _logical_inventory_entry:323-350` (inventory listing).
- Objects the sidecar writes are keyed by id (inventory keys for this doc are hex, e.g. `001e62649f2c2cba`).

## E5. Data facts (read-only)

Lab Qdrant `ragflow_18ae692a25c011f0b40b0242ac140007`:
- 375,306 points in total; TCM 355,876; TCM `vg1` 314,126 (all `vg1` rows in the collection are TCM's).
- Entities: 72,260 (35,088 `figure`, 37,172 `text_chunk`).
- Relations: 241,866 (143,729 adjacent, 38,796 visually_similar, 59,341 textually_similar, 0 depicted_in,
  0 cross_modal_similar, 0 in_visual_cluster).
- No non-VG KG rows. Owner fields: `source_doc_ids` 0, `doc_ids_kwd` 0, non-`vg1` `source_id` 0.
- TCM non-VG text rows 41,750 = the lab `document.chunk_num` sum (38,164 + 3,586), so there are no other derived rows.

Lab vision collection `…_415b…_vision`: 49,996 points (16,359 page, 33,637 region, 0 group).

Per-doc sample (`vg1` rows via `source_id` / text rows via `doc_id`):

| Doc | `vg1` rows | text rows |
|---|---|---|
| `1d68adfb…` | 12,872 | 1,067 |
| `f437e7c3…` | 5,310 | 690 |
| `1ea7cf83…` | 21,459 | 2,320 |
| `69f1d25c…` | 30,786 | 3,318 |

The lab copy is not production's 10-30 build: production has 317,399 rows and 15,269 cross_modal, the lab 314,126
rows and 0 cross_modal. INFERRED: the copy predates that build. The copy date was not checked.

Lab DB: TCM has 55 docs and 55 `fork_document_config` rows; no `task` rows (P5 restored). Production:
`visual_graph_task_id 513b33f0…`, `graphrag_task_id 586a97c6…`.

## E6. Requirements, open questions and risks for the design step

Inputs: D25, D27, RC-112, RC-113, L24, L27.

1. **Granularity**: the fork rebuilds the whole dataset, with cross-document edges by default. Options: (a) mirror
   that; (b) a per-doc variant (not fork code; `visual_graph_scope=file` limits only similarity nomination).
2. **Requirement (D27)**: on every purge (re-parse, delete, failed parse, and also reset and connector, all through
   `PurgeDocument`, E2), remove the document from every row that names it through `source_id`, `source_doc_ids` or
   `doc_ids_kwd`. Solely owned rows are deleted; shared rows drop the owner. The detach includes the fork's
   `remove_dataset_nav_doc_sync` counterpart.
   - The single insertion point is `PurgeDocument`. That also closes the dataset-delete orphan gap (E2).
   - It needs an engine primitive (E3, F6) and verification per L27.
   - Pin (RC-112 shape): after a purge, no row names the document through any owner field except rows the new parse
     wrote.
   - Shared VG edges (cross-doc `visually_similar`/`textually_similar`, `source_id` of 2 docs) keep the other owner
     and then point at a dead node until the rebuild (INFERRED from the rule).
3. **Requirement (RC-113)**: the "graph due" signal must be durable. It is set on every settle and every D27 purge of
   a VG-enabled dataset, including a failed tail. It is cleared only by a build that started after it was set, and
   re-checked at build end. Pin: a doc that settles during an in-flight build leads to a second build.
4. **P5 ordering**: 55 re-parses → enrichment per doc → one VG build. VG before or after enrichment changes the text
   universe (E2, INFERRED). The fork's order is a race.
5. **Cost and time**: 16.5 h in production with no paid calls. It competes for the GPU with parse and enrichment
   encodes, so budgets, stale bounds and lease renewals must cover it.
6. **Gateway and engine**: a new KB-scoped attempt kind (E3), the `points/query/batch` routes, the marker delete,
   inserts without doc_id.
7. **Locks**: a KB-level VG lease (write window, like the fork) versus the per-doc `forkrun_<doc>` leases (L24) and the
   tenant `CollectionLock` (F5). Concurrent parses during a build are allowed in the fork; their trigger is
   what RC-113 loses.
8. **Interim state**: until the follow-up exists, any TCM re-parse leaves stale VG rows while query-time expansion
   stays on (D25 rejects skipping as a standing state). Page-id edges resolve to new content (F12).
9. **Importer**: a VG ledger row or rebuild must be visible to `assertNoLabWork` (E2, F7), or a rollback drops rows
   that lab work depends on.
10. **Control surface**: replacements for `visual_graph_task_id`, `run_index`, `trace_index` and `delete_index`
    (cancel, no wipe) are needed, or the decision not to provide them recorded. `refresh_depicted_in_for_kb` stays
    unwired; `depicted_in` is 0 until a graphrag KG exists (out of scope, D6/D25).
11. **`source_name` options**: (a) narrow the sidecar rule, i.e. admit `/` and keep the NUL, control-character and
    length checks. Boundary: Docling's temp file is `Path(name).name` (no traversal), the object key is Go's, and
    `docnm_kwd`/title tokens carry the full path as in production. (b) Keep the rule and send a basename. This changes
    `docnm_kwd` and `title_tks` relative to production (`naive.py:1284`), a parity break. Either way, the E4 pins
    and `go_lab_rebase_prompt.md:2116` move.

## Impact checked

CodeGraph CLI (`codegraph callers`):
- `EnginePurger.PurgeDocument` → `Runner.Run` (runner.go:298), `Guard.Purge` (purge.go:386), `purgeForkDocument`
  (fork_document.go:382).
- `Guard.Purge` → crud.go:511, user_delete.go:240, document_crud.go:292/349, document_parse.go:471,
  fork_document_update.go:384, connector.go:1263.
- `Runner.Enrich` → `runForkEnrichment` (fork_enrichment.go:165).
- `check_source_name` → `read_source`, `check_document`; `admission` → `plan`, `judge`.
- `VisualGraphFilter` → `Stores`; `DelegationFlags` → `forkTurn`; `Admissions.checkSource` → `admitResources`.
- `GetDocumentStorageAddress` → `SourceBytes`, `StartParseDocuments`, `GetDocumentPreview`, `DownloadDocument`, and
  the func-field sites `newForkRunner` (fork_document.go:113) and `fork_admission.go:96` (Serena-confirmed by the
  reviewer).

I did not run Serena on the vendored Python (the reviewer reports Serena ignores that path). Python reach comes from
grep and source reads: `_maybe_queue_visual_graph`, `run_visual_graph_for_kb`, `refresh_depicted_in_for_kb` (test
callers only), `detach_document_qdrant_ownership` (`_purge_document_chunks:1597`), `delete_index`. Direct reads were
used for the KB-wide deletes (crud.go:899-912, docengine.go:634-640, tenant.go:358, user_delete.go:372) and
`parseChunkCondition`.
