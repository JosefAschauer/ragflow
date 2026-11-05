# Visual-graph follow-up and `source_name`: enumeration (2026-11-05)

Audit only, for D25 (`decisions.md:92`): replace the plan refusal `visual_graph` with the fork's settle-time
visual-graph (VG) build, run as a lab follow-up ("sidecar runs fork code, Go is the only applier"), and settle the
`source_name` refusal from P5 (`p5/run.md`). No code or lab state was changed. The queries were read-only: lab MySQL
SELECT, lab Qdrant `count`/`scroll` through `ragflow-go-app-api-1` → `qdrant-go`, and production MySQL SELECT on
`rf-mysql-1` under `timeout 30`. Production Qdrant was not queried. Vendored fork = `vision_sidecar/vendor` (fork
22bb64331). For fork lines, `ragflow_p1` has the same path and line numbers for `document_service.py` (checked
1830/1842); other files are cited at their vendored path only. **INFERRED** marks a claim that was not observed directly.

## 0. Corrections to the brief's hard facts

1. **A re-parse does not delete VG rows.** VG rows have no `doc_id` field. Lab: 0 of the 314,126 TCM `vg1` rows have
   `doc_id` (count with `must_not is_empty doc_id`). Each row carries its document only in `source_id` (an array).
   `EnginePurger.PurgeDocument` deletes text rows by `{"doc_id": docID}` (`internal/ingestion/forkrun/purge.go:107`),
   so the rows **survive** the purge as stale rows. The lab copier already records this (G8,
   `internal/forkquery/labdata/importer.go:1296`: "copied visual-graph rows carry source_id but no doc_id; nothing in
   the lab rebuilds or purges them"). The fork's re-parse does the same: `_delete_document_indexes_for_reparse` deletes
   by `doc_id` (`vendor/api/apps/restful_apis/document_api.py:88-103`). Only the fork's **failed-doc purge and document
   delete** remove source_id-owned rows (`detach_document_qdrant_ownership`, `document_service.py:950-1020`, called
   from `_purge_document_chunks:1597`, which `remove_document:759` and the settle's FAIL purge `:1770` call). This is
   D25's "orphan" wording: the graph goes stale, it is not lost.
2. The fork line in `canonical_plan.py:430` (the comment above the refusal) is out of date. It cites
   `document_service.py:1654`; the vendored settle hook is now at `document_service.py:1826-1830` and the helper at
   `:1842-1886`.
3. `visual_graph_*` keys do not live in `knowledgebase.parser_config`; in the lab that column holds the upstream DSL
   (`File`, `Parser:…`). They live in `fork_dataset_profile.parser_config` (`internal/entity/fork_profile.go:16-36`),
   and query time reads them through `route.ParserConfigs` (`internal/forkquery/route/datasets.go:15-33`). The lab
   `knowledgebase` table has **no `visual_graph_task_id` column**: the copier drops it
   (`internal/forkquery/labdata/columns.go:43,229`).

## E1. The fork's VG build, end to end

**Triggers** (three; all queue the same task type):
- Settle time: `DocumentService._sync_progress` → `if finished and not bad and not cancelled:
  cls._maybe_queue_visual_graph(d)` (`document_service.py:1826-1830`; called right before
  `_maybe_queue_artifact_enrichment`, `:1837`). Gate (`:1842-1886`): the KB's `parser_config.visual_graph_enabled`
  (`:1855`; a KB key, no per-doc override); no other doc of the KB is `run == RUNNING` (the "batch tail", `:1856-1866`);
  `kb.visual_graph_task_id` names no task whose progress is outside {-1, 1} (`:1870-1874`). It queues through
  `queue_raptor_o_graphrag_tasks(sample_doc=doc_row, ty="visual_graph", priority=0, fake_doc_id=GRAPH_RAPTOR_FAKE_DOC_ID,
  doc_ids=[doc_row["id"]])` and stores `visual_graph_task_id` (`:1880-1883`). Exceptions are swallowed (`:1885`). The
  docstring says a double queue from a race is harmless: a duplicate build, never corruption (`:1849-1851`).
- Manual: the dataset index API `run_index(dataset_id, tenant_id, "visual_graph")`
  (`vendor/api/apps/services/dataset_api_service.py:61,78,89,1101`); trace `:1164`; delete of the KG rows with the
  marker-aware condition `graphrag_row_delete_condition` (`:1007-1060,1086`).
- Rail-only refresh: `refresh_depicted_in_for_kb` (`vendor/rag/visual_graph.py:2461`) replaces only `depicted_in`
  after a graphrag run. No caller outside `visual_graph.py` was found in the vendored tree (grep), so its entry is
  INFERRED to be a manual or CLI path.

**Task / queue**: task type `visual_graph`, which maps to `PipelineTaskType.GRAPH_RAG`
(`vendor/rag/svr/task_executor.py:211`). It is a non-ingestion type (`vendor/api/db/services/task_service.py:47-48`) and a KB-level fan-out type
(`task_executor.py:355-362`, hydrated with
`doc_ids`/`kb_id`) on the fake doc id `graph_raptor_x` (production task row, below). Handler:
`TaskHandler._run_visual_graph` (`vendor/rag/svr/task_executor_refactor/task_handler.py:299-300,627-687`). An
unresolvable task is set to -1 explicitly so the in-flight guard cannot block forever (`task_executor.py:376-391`).

**Inputs** (`run_visual_graph_for_kb`, `visual_graph.py:1970-2318`):
- All of the KB's vision points: a scroll of `ragflow_<tenant>_<kb>_vision`, else the legacy tenant collection
  filtered by kb_id (`_load_vision_points:1895-1958`). It needs the Qdrant engine (`:1912-1919`). GROUP-scope points
  are skipped; region points are figures; docs with only page points degrade to page nodes (`select_figure_points:94-129`).
- Mutual kNN over the stored **pooled dense multivector** with `query_batch_points` on the vision collection, batch 16,
  `limit 2k+1`, k = `visual_graph_knn_k` (default 6) (`:2021-2060`). Scope `visual_graph_scope`, default `dataset`
  (`graph_scope:355-362`): edges can cross documents. The TCM profile has no scope key, so it uses `dataset`.
- Text chunks: a KB-wide scroll of `ragflow_<tenant>` that excludes KG rows, `compile_kwd`, raptor, `available_int<1`
  and rows without a dense vector (`_evidence_text_extension:451-590`, filter `:497-508`), then text mutual kNN with
  `visual_graph_text_k` (TCM 6).
- `depicted_in` alignment (`visual_graph_align_k`, TCM 8): reads the KB's **graphrag entity rows** and encodes entity
  text with the vision model (`_align_entities_to_figures:893`). With no KG it does nothing (production log: "no text
  entities in the KG yet (run graphrag first) … skipping depicted_in").
- 6b cross-modal (`visual_graph_text_vision_budget`, TCM 2000): encodes up to that many chunk texts with the vision
  model and queries the vision collection (`_cross_modal_text_vision_edges:617`, `:2152-2183`).
- Optional harvest (`visual_graph_harvest`, Redis set, `:2188-2199`) and clusters (`visual_graph_clusters`,
  `:2201-2208`). TCM has neither key set.

**Model calls**: no LLM or VLM. (a) The KB **text embedding model** embeds every node and edge row
(`_embed_rows:1646-1675`, batches of 64), and this is the long phase. (b) The KB **vision retrieval model**, only when
`align_k>0` or `tv_budget>0` (`task_handler.py:651-676`; it fails closed without one). TCM: embedding
`jinaai/jina-embeddings-v4@default@HuggingFace` (lab `knowledgebase.embd_id`), vision the same model
(`fork_dataset_profile`). The vision model is a local Jina runtime (GPU), not paid (INFERRED from the model id and
memory `project_vision_encoding_timing`).

**Outputs**: rows in the **text collection** `ragflow_<tenant>` only (`index_name = search.index_name(tenant_id)`,
`:2215`), in graphrag shape (`knowledge_graph_kwd` entity/relation), each marked `visual_graph_kwd = "vg1"`
(`:63-71`). Row ids are deterministic, `xxh64("visual_graph:<kb>:<identity>")` (`_row_id:1284-1287`). Fields seen
on lab rows: `available_int 0`, `content_ltks`, `content_sm_ltks`, `content_with_weight` (JSON meta),
`from_entity_kwd`/`to_entity_kwd` or `entity_kwd`/`entity_type_kwd`/`rank_flt`, `important_kwd`, `kb_id`,
`knowledge_graph_kwd`, `source_id` (doc id list), `text_lexical_generation_kwd`, `visual_graph_kwd`, `weight_int`,
plus the dense `q_<dim>_vec` (`:1674`). There is **no `doc_id`**. Node names are `fig:<doc>:<page>:<vision point id>`
and `txt:<doc>:<page>:<chunk id>` (`:77-78,351-352`). The build writes nothing to the vision collection.

**Scope and idempotence**: the build is **dataset-scoped**. Under the KB lease `visual_graph_build:{kb}` (Redis,
300 s, renewed, fail-closed; `_kb_build_lock:1678-1828`) it deletes every `vg1` row of the KB
(`docStoreConn.delete({visual_graph_kwd:[vg1]}, index, kb_id)`, `:2229-2231`), checks that none remain (`:2232-2238`),
inserts in batches of 64 (`:2240-2251`), and verifies the stored count equals the inserted count (`:2256-2269`).
Building after doc B changes therefore rewrites doc A's rows. Computation and embedding run **outside** the lease
(`:2211-2222`); only the write window is exclusive. A crash between delete and insert leaves the KB without a graph
until the next run, never with a mixed one (`:2226-2228`).

**Failure handling**: it raises before any write on kNN failures (`:2061-2064`), an encoder skip ratio over 5% (or
3) (`_abort_if_encoder_is_dead:318-350`), a missing vision model, or no vision points (`:2006-2007`). The handler
reports -1 through the generic task failure path (INFERRED from the `progress_cb` contract).

**Progress**: `progress_cb` fractions 0.05 → 1.0, with messages per kNN batch (`:2056-2057`), text kNN and 6b
queries. The production row's `progress_msg` holds the full log.

**Cost / time (production, read-only)**: TCM `knowledgebase.visual_graph_task_id = 513b33f0d49111f1a356d78fb599e43e`,
`task_type visual_graph`, `doc_id graph_raptor_x`, progress 1. It began 2026-10-30 18:40:02 and finished 2026-10-31
11:11:17, "Visual graph done (59471.25s)" (16.5 h). Summary line: 32,953 figures, 106,832 adjacent, 37,738
visually_similar, 0 depicted_in, 15,269 cross_modal_similar, 0 clusters, **317,399 rows**. Phases: text kNN 37,651
chunks, 36,982 text nodes, 58,762 textually_similar, 28,863 structural text-vision edges, done by 19:40; 6b 2,000
queries 19:41→20:30 (~50 min); "writing graph rows" 20:30 → 11:11, about 14.7 h, which is `_build_rows` embedding plus
the write. Earlier attempts were -1: 2026-07-29/30/31 (stopped in alignment queries), 2026-08-01 (stopped in text kNN;
one "Task could not be resolved"), 2026-10-30 15:58 (stopped during kNN at 31,600/32,953).

## E2. Writers and readers of the VG rows in the lab

Writers today: **none in the lab**. The rows came from the copier (`labdata.Stores`, `selection.go:85`, filter
`VisualGraphFilter:52-58` = kb_id ∧ source_id ∈ docs ∧ non-empty `visual_graph_kwd`; `export.go:125,390,437,569,893`).
Deleters: none by doc. `PurgeDocument` deletes by `doc_id` and misses them (§0.1). Whole-dataset delete: NOT CHECKED;
it is open (E6 Q9).

Query-time readers:
- Sidecar query mode, the fork's `Dealer._expand_visual_neighbors` (`vendor/rag/nlp/search.py:699-760`): gated by
  `visual_graph_enabled` (`:722`) and `visual_graph_neighbor_k` (`:725`, TCM 2). It scrolls `relation` rows with
  `important_kwd = visually_similar` by `from_entity_kwd`/`to_entity_kwd` (`:746-755`), then reads the neighbours'
  vision points by id (`neighbor_point_ids`, `visual_graph.py:238`).
- Go gateway for that scroll: shape S24 (`internal/forkquery/shapes.go:68-82,391-396,840-845`). It is admitted only when
  `e.Vision && e.VisualGraph`, with fig names checked by the regex `shapes.go:82`. The flags come from
  `route.DelegationFlags` (`datasets.go:68-91`, caller `service/chat_fork.go:165`); registry doc
  `internal/forkquery/registry.go:55-60` (S24 relation scroll, S25 by-id vision read).
- KGSearch (`vendor/rag/graphrag/search.py:164-187`) reads VG entity/relation rows when KG retrieval runs. In the lab
  the GraphRAG shapes S4/S6 stay refused (`shapes.go:70-72`), so this reader is not live in the lab (INFERRED from the
  refusal comment). The harvest writer (`dialog_service.py:3521`) is refused as `visual_graph_harvest`
  (`internal/forkanswer/laberror.go:91,116`; `service/chat_fork.go:400`).
- The rebase invariant names the gate: `go_lab_rebase_prompt.md:1743` (`visual_graph_enabled` gates S24/S25).

What a stale graph does after a re-parse: relation rows name `fig:<doc>:<page>:<old point id>`. If the re-parse
produces new vision point ids, S25 by-id reads come back empty and expansion adds nothing. If the ids are
deterministic, the old edges resolve to new points of possibly different content. Whether lab vision point ids are
stable across re-parse was NOT CHECKED (E6 Q5).

**Enrichment interaction (order dependence)**:
- VG skips GROUP vision points (`select_figure_points:111-114`), so enrichment's vision groups never become nodes.
- The text universe filter (`visual_graph.py:497-508`) does **not** exclude enrichment GROUP text rows (marked by
  `artifact_group_kind`, `vendor/rag/svr/task_executor_refactor/artifact_enrichment.py:69-72,610-614`). If they have
  a dense vector and `available_int ≥ 1`, a VG build that runs **after** enrichment takes group text rows as text
  nodes and kNN candidates, and the 6b budget can spend on them; a build before enrichment does not. INFERRED, not
  run. Lab TCM today has 0 text rows with `artifact_group_kind` and 0 group vision points.
- In the fork both hooks fire in the same settle tick (`document_service.py:1830,1837`). VG goes to a typed fan-out
  queue and enrichment to `common`, so their order in the fork is a race (INFERRED from the queue split,
  `document_service.py:1893-1902` docstring).
- Enrichment payload writes (member stamps, `/points/payload`, `gateway.go:551-557`) touch text and vision members,
  not `vg1` rows. Enrichment's remint-GC deletes group points (INFERRED from design §Q2).

## E3. The enrichment follow-up as template: reuse vs new

| Piece (enrichment) | Where | VG follow-up |
|---|---|---|
| Ledger row in `task`, `task_type artifact_enrichment`, verdict JSON in `chunk_ids`, deterministic id, supersede | `forkrun/enrichment.go:28-260`; design Q1 `design.md:141-191` | The pattern is reusable. **New**: the row is per **dataset**, not per document. The fork's row uses the fake doc id `graph_raptor_x` and `doc_ids=[one real doc]` (production row). The lab needs a KB-level key; `knowledgebase.visual_graph_task_id` does not exist in the lab (§0.3) |
| NATS wake-up `TaskMessage{TaskType: fork_enrichment}` on `tasks.RAGFLOW`; dispatch branch in `handleAndExecute` | design Q1; `ingestion/service/ingestion_service.go:83,503,543`; `service/fork_enrichment.go:165` | Reusable shape; needs a new type and branch |
| Settle-time enqueue (fork `_maybe_queue_artifact_enrichment`) | Go enqueue in `fork_enrichment.go` (design §3.1) | **New** gate: the fork's batch tail = "no other doc of the KB RUNNING" (`document_service.py:1856-1866`) plus the in-flight guard on the KB task (`:1870-1874`); the lab equivalent is over `ingestion_task` status (INFERRED) |
| Marker/backfill (`artifact_enrichment_backfill`, `MarkEnrichmentDue`, `DueMarkers`, `ResolveMarker`) | `forkrun/enrichment_marker.go:24-200`; S6 design | Possibly reusable for "VG due on dataset X" (e.g. an enable toggle on a KB that is already ingested; the fork builds retroactively, `task_handler.py:628-632`) |
| Bounded sweep (stale rows, retries `MaxEnrichmentRetries 3`, `EnrichmentStaleAfter`, cap re-publish) | `enrichment.go:465-700` | Reusable pattern; the stale bound must scale to a ~16.5 h build, against `EnrichBudget` 3 h (`enrich.go:25`) |
| Run lease `forkrun_<doc>` (Kvrocks, 5 min, renewed) | `forkrun/lease.go:23-48`; design Q4 | **New** KB-level lease mirroring `visual_graph_build:{kb}` (`visual_graph.py:1780-1786`). It must cover the write window and must not block parses for hours (the fork holds it only around the write, `:2211-2214`) |
| Sidecar mode `fork-enrich.v1` (`canonical_enrich.py`), budget `BUDGETS["enrich"]` | `vision_sidecar/CANONICAL.md:318+`; `canonical_bootstrap.py` | **New** mode (e.g. a VG mode). It runs `run_visual_graph_for_kb` with the embedding and vision bundles. The budget must cover a 16.5 h production run |
| Gateway attempt kind `Enrichment` (doc-scoped; refuses foreign doc ids, deletes of unwritten ids) | `forkindex/gateway.go:100-140,286,515-557`; enrichment routes `forkindex/enrichment.go` | **New attempt kind**. VG needs a KB-wide marker delete (`{visual_graph_kwd, kb_id}`), inserts of rows **without doc_id** and with ids from `_row_id`, count/scroll by marker, a text KB-wide scroll, and **`query_batch_points`** (`POST /collections/{c}/points/query/batch`) on the vision **and** text collections (6a text kNN), which `routes` does not list today (`gateway.go:523-557`) |
| Settings fence (`SettingsGeneration`), tenant index lock `forkindex_<collection>` | design Q4; `forkrun/sidecar.go:166-225` | Reusable: VG writes the tenant text collection |
| Vision runtime lease (image encodes) | design Q4 A1 amendment | Needed when `tv_budget>0` or `align_k>0` (the vision model encodes text queries into the shared space; the design calls these "vision-tower cost", `visual_graph.py:2148-2151`). The text-embedding phase needs the embedding runtime for ~14.7 h (production) |
| Go applies sidecar output (single applier): gateway forwards checked writes; Go writes the terminal row and stamp | design Q2/Q3, §3.1 | Same principle; the write volume is ~317 k rows in 64-row upserts with verify-count (`:2240-2269`) |
| Purge widening (`task_type IN ('', artifact_enrichment)`) | `purge.go:129` | A doc purge does not delete a KB-level row. Whether a doc purge should **mark the dataset's VG stale/due** is an open question (E6 Q2) |
| Per-run cap (D26) | design Q6 | Not applicable: no paid call. A cap on `tv_budget` already exists in the config |

## E4. Admission: `visual_graph` and `source_name`

**`visual_graph`**: refused in `admission()` at `vision_sidecar/canonical_plan.py:430-432`, reading the **KB**
parser config only (`(kb or {}).get("visual_graph_enabled")`). Callers: `plan` (`canonical_plan.py:479`) and admit
mode `judge` (`canonical_admit.py:95`). Go turns it into "fork profile: stage not admitted: visual_graph"
(`forkrun/runner.go:41,272-273`; admit `forkrun/admit.go:291-292`). Pins: `test_canonical_plan.py:520,716,736`;
`test_canonical_admit.py:145,178,187,265-266`. Invariant text: `go_lab_rebase_prompt.md:1300` ("the other stages that
stay refused (`visual_graph`, …)"). Datasets with the gate on: TCM only, among TCM, Psychology and music.
`fork_dataset_profile`: TCM `visual_graph_enabled True` (`align_k 8`, `neighbor_k 2`, `text_k 6`,
`text_vision_budget 2000`, `vision_retrieval_id jina-v4`, `tenant_vision_retrieval_id 2c388462…`); Psychology `False`;
music `False`. Document configs carry the key too: Psychology has 17 `fork_document_config` rows with a
`visual_graph_enabled` key, and 13 `gv-*` test datasets have 1 each (values not read). The fork's gate reads the KB
config only (`document_service.py:1855`; `canonical_plan.py:431`).

**`source_name`**: `canonical.check_source_name` (`vision_sidecar/canonical.py:173-179`) refuses `/`, `\`, NUL,
control characters, `.`/`..` and names over 255 bytes. Callers: `read_source` (`canonical.py:185`, plan/index modes)
and `check_document` (`canonical_admit.py:76`). Go reports "fork profile: request not admissible: source_name"
(`forkrun/admit.go:290`). Pins: `test_canonical_admit.py:40-44` (`BAD_NAMES["slash"] = "a/b.pdf"`), `:120-125,148,275`;
`test_canonical_plan.py:131` (`"../unit.pdf"`). Invariant anchor: `go_lab_rebase_prompt.md:2116`. The rule has been
the same since the sidecar's first commit (926246d92, 2026-10-02, `canonical.py:103-106`); that version never used the
name as a filesystem path either (git show grep).

The document (lab = production, both read-only): id `1d68adfb1c2b905477a7725a383d92bf`, `name` = `location` =
`"ebooks / Chin-Medizin_en / Zhou, Jiaju / Encyclopedia of Traditional Chinese (403) / Encyclopedia of Traditional Chi - Zhou, Jiaju.pdf"`
(separator `" / "`, ~140 bytes, under the 255-byte bound), `source_type webdav/1b347a112bae11f1bc2395d41b044d0b`,
`type pdf`, `suffix pdf`. Its `file` row: `source_type knowledgebase`, `location` = the same string, `parent_id
b3b91e0f…`. It is the only TCM doc with `/` in its name (lab count 1). Production parsed it (lab copy: progress 1,
chunk_num 1067).

Where the name and location go in the lab:
- **Object key (Go only).** `GetDocumentStorageAddress` (`internal/service/document/document_crud.go:24-55`):
  `file.source_type` is `knowledgebase`, not local, so it falls through to `(doc.KbID, doc.Location)` (`:51-54`).
  The source key therefore **contains `/`**. Lab MinIO stores it as nested directories
  `/data/ragflow-go/415b…/ebooks /…/ Encyclopedia of Traditional Chi - Zhou, Jiaju.pdf` (read-only `ls`: the object
  exists). Readers: `SQLStore.SourceBytes` (`forkrun/store.go:109-124`) and `Admissions.checkSource`
  (`forkrun/admit.go:345-367`). Other callers: `StartParseDocuments`, `GetDocumentPreview`, `DownloadDocument`
  (codegraph callers).
- **Sidecar: the name is never a path.** Go sends the bytes as base64 with `Source.Name = doc.Name`
  (`forkrun/runner.go:251-261,702,727`). The sidecar keys an **in-memory** pseudo bucket by
  `("canonical-source", name)` (`canonical.py:254-257`; `canonical_plan.py:157`; `canonical_bootstrap.py:398-401`,
  `get_storage_address`). Name checks: equality with `task.name` (`canonical.py:146`, `canonical_plan.py:70`,
  `canonical_index.py:177-178`), `.pdf` suffix (`canonical.py:161`, `canonical_index.py:182`,
  `canonical_plan.py:386`), `.epub` suffix (`is_epub`, `canonical.py:82-86`), element grouping's `.pdf` regex on the
  filename (`vendor/rag/utils/element_grouping.py:50-54`, via `canonical_plan.py:452`), enrich mode's non-empty
  check (`canonical_enrich.py:131`). The Docling parser reads `Path(filepath).name` only for the request's
  `filename` when given a binary (`vendor/deepdoc/parser/docling_parser.py:1178-1190`), which gives the basename.
  Temp files use fixed suffixes (`landscape.py:207`). The fork writes the name into rows as `docnm_kwd` (INFERRED,
  the usual fork chunk field). No sidecar code path was found that joins the name into a filesystem path or an object
  key (grep over `canonical*.py` and the parsers listed).
- The production session's finding (relayed by the coordinator, not re-verified here): the fork's vision path has no
  check that refuses `/`. The only `/`-sensitive key logic found is `rag/utils/minio_conn.py
  _logical_inventory_entry:323-350` (inventory listing, single-bucket split at the first `/`). The rule is lab-only.
- What a `/` could break: objects the sidecar writes are keyed by chunk or image ids in the KB bucket, not by name
  (the inventory keys for this doc are hex ids, e.g. `001e62649f2c2cba`, from `fork_object_inventory`). Observed: the
  source object exists in lab MinIO under the key that contains `/`. **Not observed**: Go reading it in P5. A sidecar
  `Invalid` verdict is refused at `admit.go:289-290` before `admitResources` → `checkSource` (`admit.go:293-294`), so
  the source stat did not run for this doc. Not checked either: Go-side upload/connector name validation, and any Go
  reader that treats `location` as a single path segment.
- Production read it through the fork's own resolver, `File2DocumentService.get_storage_address`
  (`vendor/api/db/services/file2document_service.py:83-96`; the same path in `ragflow_p1`). For a non-LOCAL `file.source_type`
  it returns `(doc.kb_id, doc.location)`, the same rule as Go's `document_crud.go:43-54`. Production's object key
  therefore contained `/`, and the fork parsed it (chunk_num 1067).

## E5. Data facts (read-only)

Lab Qdrant `ragflow_18ae692a25c011f0b40b0242ac140007`: 375,306 points; TCM kb_id 355,876; TCM `vg1` 314,126 (all
`vg1` in the collection are TCM's); of those, 72,260 entities (35,088 `figure`, 37,172 `text_chunk`, 0
`figure_cluster`) and 241,866 relations (143,729 `adjacent`, 38,796 `visually_similar`, 59,341 `textually_similar`,
0 `depicted_in`, 0 `cross_modal_similar`, 0 `in_visual_cluster`). Non-VG KG rows in TCM: **0**, so there is no
graphrag KG and `depicted_in` stays 0 until graphrag runs. TCM non-VG text rows: 41,750, which equals the lab `document.chunk_num` sum (38,164 + 3,586). So the TCM text
collection holds no other derived rows (raptor, groups, KG); there are 0 group text rows.

Lab vision `…_415b04a62bad11f1b4cf95d41b044d0b_vision`: 49,996 points (16,359 page, 33,637 region, 0 group). Payload
keys include `source_chunk_ids_kwd` (the structural rail input), `vision_scope_kwd`, `doc_id`, `page_num_int`.

Per-doc sample (`vg1` rows with `source_id` = doc / text rows with `doc_id` = doc):
`1d68adfb…` 12,872 / 1,067; `f437e7c3…` 5,310 / 690; `1ea7cf83…` 21,459 / 2,320; `69f1d25c…` 30,786 / 3,318.

The lab copy is **not** production's latest build. Production's 10-30 build reported 317,399 rows (15,269
cross_modal_similar, 106,832 adjacent, 32,953 figures); the lab holds 314,126 rows with 0 cross_modal_similar,
143,729 adjacent and 35,088 figure entities. INFERRED: the lab copy predates the 10-30 build, or production changed
after the copy. The copy date was NOT CHECKED.

Lab DB: TCM 55 docs (34 pdf, chunk_num sum 38,164; 21 epub, 3,586); 55 `fork_document_config` rows; no `task` rows
for TCM docs (P5 restored). Production DB: TCM `visual_graph_task_id 513b33f0…`, `graphrag_task_id 586a97c6…`. VG
task history as in E1.

## E6. Open questions and risks for the design step (options only)

1. **Granularity**: the fork rebuilds the whole dataset (delete all `vg1` → insert), with cross-document edges by
   default. Options: (a) mirror the fork, one dataset build at batch tail; (b) a per-doc variant (not fork code; the
   fork has `visual_graph_scope=file`, but that limits only similarity nomination, `:355-362`).
2. **Trigger and staleness**: the fork queues at batch tail (no other doc RUNNING) and on manual run. The lab would
   need a KB-level "due" signal after any re-parse, delete or purge, because doc purges leave stale `vg1` rows (§0.1).
   Should the lab mirror the fork's detach-on-delete (`detach_document_qdrant_ownership`) on its own doc delete? The
   lab's `PurgeDocument` has no source_id pass. This is pre-existing and also affects any copied source_id-owned rows.
3. **P5 ordering**: 55 re-parses, then enrichment per doc, then one VG build. Building VG before enrichment versus after
   changes the text universe (E2 group-row inclusion, INFERRED). The fork's order is a race.
4. **Cost and time**: production took 16.5 h (embedding ~14.7 h, 6b ~50 min) with no paid calls. GPU contention with
   parse and enrichment encodes on the shared Jina runtime. Budgets: `EnrichBudget` 3 h does not fit; the stale
   threshold and lease renewals must cover the run.
5. **Vision point id stability across re-parse** decides how harmful the stale graph is between re-parse and rebuild
   (NOT CHECKED).
6. **Gateway**: a new KB-scoped attempt kind; the routes `points/query/batch` (vision and text), a KB-wide marker delete,
   inserts without doc_id; a count/verify read; the insert ids are `_row_id` hashes, not canonical chunk ids, so the
   per-chunk admission does not apply.
7. **Lease**: a KB-level Kvrocks lease around the write window only, or around the whole run? Interaction with the
   per-doc `forkrun_<doc>` leases of parses that run during a 16 h build (the fork allows concurrent parses; a later
   tail queues another build after the in-flight one ends, `:1870-1874`).
8. **Interim state**: the refusal is dataset-wide. Until the follow-up exists, any TCM re-parse leaves a stale graph
   while `visual_graph_enabled` keeps query-time expansion on (D25 rejects skipping as a standing state).
9. Not checked: whether the lab's whole-dataset delete removes `vg1` rows (they have kb_id); and the
   `visual_graph_task_id` replacement for the in-flight guard and for display (the fork UI trace, `run_index`/`trace_index`).
10. `source_name`: the options are (a) narrow the sidecar rule (for example, admit `/` inside the name, since the name
    is only an in-memory key and a suffix carrier) while keeping the NUL/control/length checks; (b) keep the rule and
    send a basename (this changes `docnm_kwd` relative to production, a parity risk). The pins and invariant listed in
    E4 move with either option.
11. `depicted_in` will stay 0 until a graphrag KG exists; graphrag in the lab is out of scope (D6/D25:
    `use_graphrag` true is not a parse gate).

## Impact checked

CodeGraph CLI (`codegraph callers`):
- `EnginePurger.PurgeDocument` (`purge.go:66`): `Runner.Run` (`runner.go:298`), `Guard.Purge`/`purgeForkDocument`
  (`purge.go:386`, `fork_document.go:382`), tests.
- `Runner.Enrich`: `runForkEnrichment` (`service/fork_enrichment.go:165`).
- `check_source_name`: `read_source` (`canonical.py:185`), `check_document` (`canonical_admit.py:76`).
- `admission`: `plan` (`canonical_plan.py:479`), `judge` (`canonical_admit.py:95`).
- `VisualGraphFilter`: `Stores` (`selection.go:85`).
- `DelegationFlags`: `forkTurn` (`chat_fork.go:165`).
- `Admissions.checkSource`: `admitResources` (`admit.go:339`).
- `GetDocumentStorageAddress`: `SourceBytes`, `StartParseDocuments`, `GetDocumentPreview`, `DownloadDocument`, and the
  func-field wiring in `newForkRunner` (`fork_document.go:113`) and `fork_admission.go:96`.

Serena `find_referencing_symbols` was not run. CodeGraph reported the func-field (dynamic) site for `SourceAddress`.
Python fork call sites (`_maybe_queue_visual_graph`, `run_visual_graph_for_kb`, `detach_document_qdrant_ownership`)
were found by grep in the vendored tree. Grep was also used for literals, prose and invariant text.
