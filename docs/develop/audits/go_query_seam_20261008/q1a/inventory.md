# Q1-a — measured boundary inventory of the fork's `/retrieval` route body (2026-10-08)

Purpose: list every adapter and every read-gateway shape that Gate Q1 plan v2 needs, from runs instead of
code reading, and settle review findings F2–F11, F14–F18, F20 and F23 (`../review_gate_q1_plan_v1.md`).

## How it was measured

- Probe: `inventory_probe.py` (this directory). Each branch runs in its own container:
  `docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --tmpfs /tmp -v <q1a>:/tmp/q1a:ro
  --user 0:1000 --cap-drop ALL --security-opt no-new-privileges -w /sidecar --entrypoint /lab-python/bin/python
  ragflow-go-lab-app:local -B /tmp/q1a/inventory_probe.py <branch> [--inject <site>]`. The JSON after
  `=====Q1A-JSON=====` is the record; `python3 inventory_probe.py render <dir>` produces the appendix.
- Environment: image `sha256:ebdc7a26ff2c`; vendored fork `2d3c63ea42b5` (manifest `source_head`); repo HEAD
  `7beb8ed95`; `canonical_bootstrap.isolate("index")` + `allow_endpoint(127.0.0.1, <fake Qdrant>)`.
- The real API import runs: `import api.apps` (`settings.init_settings()`, every blueprint, `chunk_api` via
  `register_page`) with `DOC_ENGINE=qdrant` and a probe `service_conf.yaml` (Qdrant → the fake; MinIO host
  `minio.invalid`, never contacted; `redis: {}`). The route body is `chunk_api.retrieval_test` followed through
  `__wrapped__` (`login_required` → `add_tenant_id_to_kwargs` → body), with `get_request_json` replaced in the
  module namespace. Afterwards `settings.docStoreConn` = `canonical_index.qdrant_connection(<fake>)`,
  `settings.retriever`/`kg_retriever` rebuilt on it, `settings.QDRANT` = production's
  `{sparse_model: token, sparse_vocab_size: 2**32, text_index_tokenizer: multilingual}`.
- Tracing that denies nothing silently: every class/static method of every `*Service` class in
  `api.db.services`/`api.db.joint_services` (1,018 methods) and every `api.db.joint_services` module function
  (rebound in every module that imported it) is recorded with its nearest vendored caller and served from a
  named fixture, passed through (marked composite), or raises `Unmapped` (an ordinary `Exception`, so a fork
  site that swallows it shows up). Also recorded: peewee model class methods and `execute_sql` (raises
  `Unmapped`), `Database.connect`, `REDIS_CONN` (recording fake bound before the import), every
  `QdrantClient` method plus the HTTP request it makes, `settings.STORAGE_IMPL`, the models
  (`TenantLLMService.model_instance` returns stubs: 2048-d embedding with the base class's token sparse,
  vision 12×128 multivector, multimodal rerank, chat; SPLADE via `get_vision_sparse_model`), Langfuse,
  `increase_usage_by_id`, environment reads, sockets, WARNING+ log records, and every exception seen by a
  vendored frame (`sys.settrace` exception events; the last vendored frame is where it stopped).
  `thread_pool_exec` is wrapped so work in pool threads keeps its caller anchor (`pool<-…`).
- Fake Qdrant: evaluates `must`/`must_not`/`should`/`is_empty`/`match`/`range`/`has_id` at every prefetch level
  (the connector re-filters results client-side), serves text points (incl. `mom_id` children and their parent,
  a GROUP point with members, a navigation point, a `compile_kwd` point, a chunk of a deleted document), two
  vision collections (per-KB and legacy) with page/region/GROUP/context-only points, the doc-meta collection, a
  second tenant's collection; collection info = production's schema bodies (`fixtures/`). Refusal injection
  answers HTTP 500 (qdrant-client raises the same `UnexpectedResponse` for a gateway 403, so the same `except`
  catches it). In-process injection raises `RuntimeError` at a named fixture/model/storage call.
- Convergence: every baseline branch below ends with no `Unmapped` crossing (fixtures listed in (a)). The final
  matrix (29 baseline runs + 32 injection runs) was rerun from scratch with the committed probe; codes, chunk
  counts, totals, log counts and the shape table equal the development runs.
- Production reads (read-only, permitted): the two collection-info GETs and the TCM KB vision settings reused
  from `wire_probe.py` (`fixtures/`); `SELECT` shape counts on `knowledgebase` (`tenant_embd_id` form, rows
  with `tag_kb_ids`, vision KBs), `SELECT COUNT(*) FROM tenant_langfuse` (0); Qdrant `GET /collections` and
  `points/scroll` (3 points, payload `image_width`/`vision_scope_kwd` only) and `points/count` on the eight
vision collections (and the same counts on the lab's `qdrant-go`); a grep of `json_repair` in
  `ragflow_test`. No production data entered a fixture. No model, cloud endpoint or other store was reached;
  sockets recorded during requests: none.

Limits (stated, not hidden): payloads are synthetic; scroll pagination never continued (the fake answers
`next_page_offset: null`; real scrolls of more than 256 points send `offset` continuations); score thresholds
are not evaluated by the fake; one request per process, so cross-request state (`_doc_exists_cache`, Redis
caches) is recorded as reads/writes only, never replayed (F23 not measured); the fake does not score, so
ranking questions (F16 IDF, F17 exact vs HNSW) are outside this probe. A first version used
`sys.monitoring` `EXCEPTION_HANDLED`; the container exited 137 in every run where a vendored `except` handled
an exception (cause not investigated), so the probe uses `sys.settrace` exception events instead.

## Start-up crossings (what loading the route costs)

`chunk_api` can only be loaded through `api.apps` (it uses the `manager` blueprint `register_page` injects).
`import api.apps` took 18.6–22.3 s (61 runs of the final matrix, mean 21.3 s) and the process peaked at
1,823–1,833 MiB RSS (import done and after the request alike). During the import: `QdrantConnection()`
connects (`GET /collections`, `GET /` version check); `RAGFlowMinio()` builds a client from `minio.host`
(nothing is contacted). Observed in one-off imports outside the committed probe: without a reachable Qdrant the
import dies on the audit hook (`qdrant_conn.py:81-88` via `settings.py:454`); without `minio.host` it dies with
`KeyError` at `minio_conn.py:120`. `RedisDB()` warns
"Redis can't be connected"; `REDIS_CONN.is_alive` ×2 (`rag/nlp/query.py:34` via `settings.py:531,534`);
`REDIS_CONN.get_or_create_secret_key("ragflow:system:secret_key")` (`settings.py:301` via
`api/apps/__init__.py:89`); processes `/sbin/ldconfig` ×3, `uname` ×1. Toolkit: `is_toolkit_available()` is
true (`visual_rag` 0.2.0), so three-stage vision search is live in the lab image.

## Branch matrix (baseline, no injection)

Shape ids S1–S23 refer to the shape table in the appendix. Every branch also does `exists` + `info` GETs on
the collections it searches. "rows" = KB columns read.

| branch | request | Qdrant (beyond exists/info) | ORM/model adapters beyond the T1 set | Redis | storage | response |
|---|---|---|---|---|---|---|
| T1 | one text KB | S1 PUT index, S2 hybrid | — (T1 set, see (a)) | — | — | code 0, 4 chunks, total 4; the deleted document's chunk pruned (WARNING) |
| T2 | KB1 (tenant A) + KB2 (tenant B, team) | S1+S2 on **each** tenant collection, filter `kb_id ∈ {KB1,KB2}` on both | `TenantService.get_joined_tenants_by_user_id`; row `permission` | — | — | code 0, 5 chunks from both tenants |
| T3 | `document_ids` | S1, S10 (adds `doc_id`) | `KnowledgebaseService.list_documents_by_ids` (`chunk_api.py:440`, before the route's `try`) | — | — | code 0, 2 chunks |
| T4 | `rerank_id` | S1, S2 | `resolve_model_config` (`chunk_api.py:541`), rerank `model_instance`, `supports_multimodal`, `score_multimodal` (4 candidates, 0 images) | — | — (text KB: no `img_id`) | code 0, 4 chunks, reordered |
| T5 | `highlight` | S1, S2 (no wire change) | — | — | — | code 0, 4 chunks with `highlight` |
| T6 | page 2, size 2 | S1, S2 (limit 1024, **no offset**: paging is local) | — | — | — | code 0, 2 chunks, total 4; `doc_aggs` over all 4 |
| T7 | zero hits | S1, S2 → S1, S15 (retry: dense `score_threshold` 0.17, otherwise identical) | — | — | — | code 0, 0 chunks, `doc_aggs: []` |
| T7d | zero hits + `document_ids` | S1, S10 → S16 (filter-only **scroll** of the documents) | `list_documents_by_ids` | — | — | code 0, 2 chunks (every chunk of the document, unranked) |
| T8 | hits with `mom_id` | S1, S2, S17 (retrieve by id, **no filter**, `with_vector: ["dense"]`, `search.py:2908`) | — | — | — | code 0, 5 chunks: the two children replaced by parent `p1` |
| T9 | GROUP members, enrichment on | S1, S2, S18 (group lookup scroll `id`+`doc_id`+`kb_id`, `search.py:1101`) | `get_by_ids` at `search.py:1077`; row `id` | — | — | code 0, member carries `group_display_*` |
| T10 | `metadata_condition` | S9 doc-meta scroll (`kb_id` only), S1, S10 | `DocMetadataService.filter_doc_ids_by_meta_pushdown` → `_filter_doc_ids_by_metadata_es` → fallback `get_flatted_meta_by_kbs`; peewee `Knowledgebase.get_by_id` ×2 (`doc_metadata_service.py:1025,923`) | — | — | code 0, 2 chunks (documents with `author=alice`) |
| T10x | same, doc-meta collection absent | only `exists(doc_meta)` | pushdown returns `[]` | — | — | code 0, **total 0**, `doc_aggs: {}` (dict), no search at all |
| T11 | `include_metadata` | S1, S2, S11 doc-meta scroll (`id`+`kb_id`) | `DocMetadataService.get_metadata_for_documents`; peewee `Knowledgebase.get_by_id` (`:263`) | — | — | code 0, 4 chunks with `document_metadata` |
| T11x | same, doc-meta collection absent | S1, S2, **S12 create collection `ragflow_doc_meta_<t>`** (`doc_metadata_service.py:273`), S11 | as T11 | — | — | code 0, 4 chunks, no metadata |
| T12 | `include_knowledge_compilation: false` | S1, S13 (adds `is_empty compile_kwd`) | — | — | — | code 0, 3 chunks |
| T13 | question `? ? ?` (empty token sparse) | S14: plain dense `nearest` query, **no** sparse leg, **no** fusion, no PUT index | — | — | — | code 0, 4 chunks |
| V1 | TCM vision KB | S1, S2; per-KB + legacy vision: S19 (MaxSim) ×2, S20 (SPLADE) ×2; S21 hydration scroll (`id`+`available_int`+`kb_id`, `search.py:890`); S18 + S22 group lookups | `get_vision_model_config_by_name` (`search.py:475`), vision `model_instance`, `get_vision_sparse_model` (`:458`), `encode_visual_query`, SPLADE `encode_queries` | — | — | code 0, 4 chunks (`vision_hit`, `expansion_*`, group panel) |
| V2 | V1 + `rerank_id` | as V1 | rerank `score_multimodal` (4 candidates, 4 with image) | — | `get(bucket=<kb_id>, fnm=<object>)` ×4 (`base64_image.py:179` via `search.py:2080`) | code 0, 4 chunks |
| V3 | `vision_search_stages: 3` | as V1 but S23: `vision_global` prefetch nested inside `vision_dense` | `pool_multivector` | — | — | code 0, 4 chunks |
| V4 | page points with `image_width/height` | as V1 up to the vision sparse step | — | — | — | **code 100** `TypeError: '>' not supported between 'str' and 'int'` (`search.py:812`) |
| U1 | V2, model configs carry `id` | as V2 | `increase_usage_by_id` ×2: `encode_visual_query` (`llm_service.py:235`), `score_multimodal` (`:313`); none for `encode_queries` | — | ×4 | code 0 |
| R1 | `toc_enhance` | S1, S2, S3 TOC scroll (`doc_id`+`kb_id`+`toc_kwd`) | `get_tenant_default_model_by_type` (`chunk_api.py:570`), chat `model_instance`, `async_chat` | LLM cache `get`/`set` (`graphrag/utils.py:207,218`) | — | code 0 |
| R2 | `use_kg` | S1, S2, S4, S5 ×2, S6 (KG rows; `knowledge_graph_kwd`, `visual_graph_kwd`, `entities_kwd`) | `get_tenant_default_model_by_type` (`:576`), chat, `get_by_ids` (`graphrag/search.py:171`) | LLM cache get/set | — | code 0; ERROR log (see (d)) |
| R3 | `keyword` | S1, S7 (sparse leg grows to 5 terms) | `get_tenant_default_model_by_type` (`:547`), chat | — | — | code 0 |
| R4 | `cross_languages` | S1, S2 | `get_tenant_default_model_by_type` (`generator.py:1208`), chat | — | — | code 0 |
| R5 | KB with `tag_kb_ids` | S8 ×2: **unfiltered-by-dataset scrolls of the whole tag KB** (`all_tags_in_portion`, `tag_query` with client-side text scoring), then S1, S2 | `get_by_ids(tag_kb_ids)` (`tag.py:139`) | tag cache `get`/`set` key `xxh64(str(tag_kb_ids))`, 600 s (`graphrag/utils.py:278,290`) | — | code 0 |
| R6 | `meta_data_filter.method: auto` | S9 doc-meta scroll, S1, S2 | `get_tenant_default_model_by_type` (`chunk_api.py:453`), chat (`generator.py:1446`), `get_flatted_meta_by_kbs` | — | — | code 0 (stub's non-JSON swallowed, see (d)) |
| R7 | `search_id` | S1, S2 | `SearchService.get_detail` (`chunk_api.py:404`) | — | — | code 0 |
| H | response helpers | — | — | — | — | see F18 below |

Response shape (all code-0 branches): top level `{code, data}` (no `message`); `data` keys
`aggregation_scope, chunks, doc_aggs, total, total_relation, total_scope`; `doc_aggs` is a list of
`{doc_name, doc_id, count}` over the whole fused candidate pool. Early returns (`empty question`,
T10x) answer `data: {total, chunks, doc_aggs: {}}` (dict, three keys). Text chunk keys:
`id, content, content_ltks, dataset_id, document_id, document_keyword, important_keywords, image_id, positions,
similarity, vector_similarity, term_similarity, doc_type_kwd, artifact_*, display_image_id, display_positions,
mom_id, source_chunk_ids_kwd, modality, source_branch, vision_scope` (+ `highlight`, `document_metadata`,
`group_display_{image_id,kind,highlight}` when on). Vision chunks add `cited_content_with_weight, page_num,
vision_hit, expansion_{image_id,scope,positions,source_chunk_ids}, grounded_bbox, source_pdf_sha256,
source_region_provenance, vision_region_chunk_id_kwd`. A `retrieval_by_children` parent has only 13 keys.
No response in any branch carried a dataset or document outside the request (scope check in the probe).

## (a) Union adapter list

"Before try" = reached before the route's `try:` (`chunk_api.py:531`): an exception there leaves the route
body and reaches Quart's `errorhandler(Exception)` (measured: T3, R6, T10 injections, "route body raised").

| adapter (crossing) | first anchor(s) | must return | branches | failure behaviour (measured) |
|---|---|---|---|---|
| `get_request_json` | `chunk_api.py:393` | the request body (aliases applied by the body itself) | all | — |
| `KnowledgebaseService.accessible` (composite) | `chunk_api.py:420`, before try; enters `DB.connection_context()` | bool; inside: `get_by_id`, row `status`, `tenant_id`, `permission` (team), `TenantService.get_joined_tenants_by_user_id` | all; joined tenants T2 | before try (code) |
| `KnowledgebaseService.get_by_id` | `knowledgebase_service.py:578`; `chunk_api.py:533` | `(True, row)` | all | — |
| `KnowledgebaseService.get_by_ids` | `chunk_api.py:422`; `search.py:430` (vision context); `search.py:1077` (group display); `tag.py:139` (tag KBs); `graphrag/search.py:171` | iterable of rows | all; T9/V*; R5; R2 | `search.py:1077` swallowed, logged (code) |
| KB row columns read | — | `tenant_id, status, embd_id, tenant_embd_id, parser_config` (all); `permission` (team KB); `id` (V*, T9, R2) | | strict row: nothing else was read |
| `TenantService.get_joined_tenants_by_user_id` | `knowledgebase_service.py:591` | `[{tenant_id}]` | T2 | before try (code) |
| `tenant_model_service.get_composite_model_name_by_ids` | `knowledgebase_service.py:88` | `{id: composite name}` | all | **swallowed** (`validate_dataset_embedding_models`), check silently degrades to raw ids |
| `KnowledgebaseService.list_documents_by_ids` | `chunk_api.py:440` | document ids of the KBs | T3, T7d | before try |
| `tenant_model_service.get_model_config_by_id` | `chunk_api.py:225` (because `kb.tenant_embd_id` is set) | embedding config | all with a search | code 100 (code) |
| `tenant_model_service.get_model_config_from_provider_instance` | `chunk_api.py:226` | embedding config | not reached (needs empty `tenant_embd_id`; production: 2 of 25 KBs) | — |
| `tenant_model_service.resolve_model_config` | `chunk_api.py:541` | rerank config | T4, V2, U1 | code 100 (code) |
| `tenant_model_service.get_vision_model_config_by_name` | `search.py:475` | vision-retrieval config | V*, U1 | **swallowed**: vision skipped, text-only answer, code 0 |
| `vision_sparse.get_vision_sparse_model` | `search.py:458` | SPLADE model object (`encode_queries`) | V*, U1 | code 100 (not swallowed) |
| `tenant_model_service.get_tenant_default_model_by_type` | `chunk_api.py:453/547/570/576`, `generator.py:1208` | chat config | R1–R4, R6 | before try at `:453` (R6) |
| `SearchService.get_detail` | `chunk_api.py:404` | `{tenant_id, search_config}` | R7 | before try (code) |
| `TenantLLMService.model_instance` | `tenant_llm_service.py:716` (every `LLMBundle`) | the model client: embedding, rerank, vision_retrieval, chat | all | code 100 (code) |
| `TenantLangfuseService.filter_by_tenant` | `tenant_llm_service.py:723` (every `LLMBundle`) | keys or `None` (production table empty) | all | code 100 (not swallowed) |
| `TenantLLMService.increase_usage_by_id` | `llm_service.py:235` (`encode_visual_query`), `:313` (`score_multimodal`) | bool | only when the config has `id` (U1) | — |
| `DocumentService.get_by_ids(...).dicts()` | `search.py:1259` (`_prune_deleted_chunks`) | `[{id}]` of existing documents | every branch with hits | code 100 (not swallowed) |
| peewee `Knowledgebase.get_by_id` (model, not the service) | `doc_metadata_service.py:1025` (pushdown), `:923` (flattened), `:263` (enrichment); `get_flatted_meta_by_kbs` also enters `DB.connection_context()` at `chunk_api.py:465/472` | row (`tenant_id`) | T10, T10x, T11, T11x, R6 | **swallowed**: T10 → total 0 code 0; T11 → no metadata |
| `DocMetadataService.*` (composite) | `metadata_utils.py:301`, `chunk_api.py:465/472`, `reference_metadata_utils.py:107` | passes to peewee + doc-meta collection | T10*, T11*, R6 | as above |
| `settings.STORAGE_IMPL.get(bucket=, fnm=)` | `base64_image.py:179` via `search.py:2080` | image bytes | V2, U1 (multimodal rerank, every candidate with `image_id`) | **swallowed** per image (ERROR log), rerank continues text-only |
| models: `encode_queries` (`llm_service.py:212`, pool), `encode_visual_query` (`:233`), `pool_multivector` (`:239`, V3), SPLADE `encode_queries` (`search.py:595`), rerank `supports_multimodal` (`:292`) + `score_multimodal` (`:309`), chat `async_chat` (`:596`) | | as stubbed | see matrix | embedding/vision encode: code 100; rerank: **swallowed** (RRF order) |
| `REDIS_CONN` | import: `query.py:34` ×2, `settings.py:301`; request: `graphrag/utils.py:278/290` (tag cache), `:207/218` (LLM cache) | `get` → cached value or `None`; `set` | R5; R1, R2 | — |
| `DB.connect` (connection context) | `chunk_api.py:420`, `:465`, `:472` | no-op | all | — |
| `settings.*` | `docStoreConn`, `retriever`, `kg_retriever`, `STORAGE_IMPL`, `QDRANT`, `DOC_ENGINE_QDRANT` | | all | — |
| environment (request phase) | `NLTK_DATA` (`rag_tokenizer.py:27`), `PYDANTIC_DISABLE_PLUGINS` (qdrant-client) | | all | — |
| import phase | `QdrantConnection()` constructor, `RAGFlowMinio()` config, `RedisDB()`, secret key | | worker start | import fails without Qdrant / `minio.host` |

Not reached by any branch: raw SQL (`execute_sql` never ran — every DB read went through a service or the
peewee `Knowledgebase.get_by_id`), sockets, Langfuse client construction (no keys), grounding vector reads
(see "unreached" in (b)). Failure behaviour marked "(code)" was read from the code (the call sits inside or
before the route's `try`), not injected.

## (b) Read-gateway shapes and scope rules

Collections touched: `ragflow_<t>` for **every** tenant owning a requested KB (T2), `ragflow_<t>_<kb>_vision`
and the legacy `ragflow_<t>_vision` (both always probed with `exists`, then searched when present),
`ragflow_doc_meta_<t>` (for `metadata_condition`/`meta_data_filter` the first KB's tenant,
`doc_metadata_service.py:923,1025`; for enrichment each KB's own tenant, `:263`), and for R5 the tenant
collection of the last KB in the request loop (`all_tags_in_portion`, `tag.py:135`) and the tag KBs' tenants
(`tag_query`, `tag.py:142`), filtered to the tag KBs. Every `exists` refusal is swallowed (see (d)).

| id | shape | rule the gateway needs (measured scope) |
|---|---|---|
| exists / info | `GET …/exists`, `GET …` (info before every hybrid search and every vision sparse search) | admit for the collection set above; a refused `exists` turns into "collection absent" silently, a refused `info` fails the request (code 100) |
| S1 | `PUT …/index` `content_with_weight` text index — once per `search()` call on a text collection, also on the other tenant's collection (T2) and on the zero-hit retry (T7) | never forwarded; answer success or refuse. A refusal is retried once (2 PUTs) and swallowed at `qdrant_conn.py:837` with no effect on the answer |
| S2 / S10 / S13 / S15 / S7 | hybrid: two prefetches (dense 2048 `score_threshold` 0.2 or 0.17 on retry; token sparse), `fusion: rrf`, `limit` 1024; filter keys `kb_id, available_int, is_empty artifact_group_kind, is_empty navigation_kind_kwd` (+`doc_id`, +`is_empty compile_kwd`) on each prefetch, none at top level | each prefetch filter: `kb_id` ⊆ delegated KBs (**the full delegated list on every tenant's collection**), `doc_id` ⊆ allowed documents when given; `with_vector` false |
| S14 | dense-only `nearest` query, filter at top level (empty token sparse) | same filter rule at top level |
| S16 | filter-only scroll (`doc_id` given, zero hits) | `kb_id` + `doc_id` required; paginated by `offset` on real data |
| S17 | `POST …/points` retrieve: parent ids, **no filter**, `with_vector: ["dense"]` (`search.py:2908`) | identity read: check every returned payload's `kb_id`/`doc_id` before release; the fork asks for the dense vector (the route then drops `vector`) |
| S18 / S22 | group lookup scroll on text and per-KB vision collections: `id` + `doc_id` + `kb_id` (single KB) | `kb_id` ⊆ delegated, `doc_id` ⊆ allowed |
| S19 / S23 | vision MaxSim: `vision_dense` prefetch 128 (S23: inside it a `vision_global` dense-128 prefetch 512), `nearest` multivector `vision_late`, limit 20; filter keys `kb_id, available_int, is_empty artifact_group_kind, is_empty navigation_kind_kwd, must_not vision_context_only_b` **only on the innermost prefetch** | rule must be "every leaf prefetch carries the filter", not "every level"; outer levels have no filter |
| S20 | vision SPLADE `nearest` sparse, limit 24, same filter at top level | as S19 |
| S21 | hydration scroll on the text collection: `id` (source chunk ids) + `available_int` + `kb_id` (`search.py:890`) | `kb_id` ⊆ delegated |
| S9 / S11 | doc-meta scroll: `kb_id` (S9, all documents of the KBs) or `id` + `kb_id` (S11) | `kb_id` ⊆ delegated; payload `meta_fields` |
| S12 | `PUT /collections/ragflow_doc_meta_<t>` create (enrichment when the collection is absent) | write: refuse; the fork then logs and answers without metadata (code 0) |
| S3–S6, S8 | refused-branch shapes: TOC scroll; KG scrolls/dense queries; tag scrolls of tag KBs outside `dataset_ids` | out of Q1 (refuse the request parameters) |
| unreached | `retrieve_vision_vectors` (grounding) | not reachable on stored data (see (e) 5); do not admit |
| S24 / S25 | visual-graph neighbour expansion (`_expand_visual_neighbors`): relation scrolls on the first tenant's text collection, by-id fetch on the vision collections | section (f) (Q1-vg, 2026-10-09) |

## (c) Branches that need a chat model

R1 `toc_enhance` (`chunk_api.py:570`), R2 `use_kg` (`:576`), R3 `keyword` (`:547`), R4 `cross_languages`
(`generator.py:1208`), R6 `meta_data_filter.method ∈ {auto, semi_auto}` (`chunk_api.py:453`, measured with
`auto`). R1 and R2 additionally read and write the Redis LLM cache. No T*, V*, U1, R5 or R7 branch built a chat
model. R5 (tag KBs) needs no model but widens scope and reads Redis.

## (d) Swallowed-exception sites (F2), measured

Fault injection, one boundary per run (full table with baselines in the appendix):

| refused / failed boundary | branch | observed | site that stopped it |
|---|---|---|---|
| `exists` on the text collection | T1, T2 | **code 0, 0 chunks, total 0** | `qdrant_conn.py:1161` `index_exist` → search skips the collection |
| `exists` on vision collections | V1 | **code 0, text-only (2 of 4 chunks)** | `qdrant_conn.py:1161` |
| `exists` on doc-meta | T10 / T11 | **T10: code 0, total 0**; T11: code 0, no `document_metadata` (and S12 create attempted) | `qdrant_conn.py:1161` |
| doc-meta scroll | T10 / T11 | **T10: code 0, total 0**; T11: no metadata | `doc_metadata_service.py:940` / `:1253` |
| peewee `Knowledgebase.get_by_id` | T10 / T11 | **T10: code 0, total 0**; T11: no metadata | `doc_metadata_service.py:1025` + `:923` / `:1253` |
| `get_vision_model_config_by_name` | V1 | code 0, vision skipped (WARNING) | `search.py:446` |
| group lookup scroll (text / vision) | T9 / V1 | code 0, group panel missing | `search.py:1101` (ERROR) |
| `PUT …/index` | T1 | code 0, no visible effect | `qdrant_conn.py:837` (debug log only) |
| `get_composite_model_name_by_ids` | T1 | code 0 (embedding-equality check falls back to raw ids) | `knowledgebase_service.py:88` (no log) |
| rerank `score_multimodal` | T4, V2 | code 0, RRF order kept (WARNING) | `search.py:2097` |
| `STORAGE_IMPL.get` | V2 | code 0, rerank without images (ERROR per image) | `base64_image.py:179` |

Not swallowed (request fails with code 100 through `server_error_response`, or the body raises before the
`try`): text `info`, hybrid query, vision `info`, vision query, hydration scroll S21, children retrieve S17, tag
scroll S8, `DocumentService.get_by_ids`, `TenantLangfuseService.filter_by_tenant`, `get_vision_sparse_model`,
embedding and vision query encoding; before the try: `list_documents_by_ids`, `get_tenant_default_model_by_type`
(meta filter), `filter_doc_ids_by_meta_pushdown`. Every Qdrant failure is retried once by `_retry`
(`qdrant_conn.py:948-958`, 1 s sleep) before either outcome.

Handled exceptions with no injection (baseline): `_to_qdrant_point_id` `ValueError` for non-UUID ids (T8,
normal), `metadata_utils.py:110` `ValueError` from `ast.literal_eval` (T10, normal), R6 `gen_meta_filter`
AssertionError on non-JSON model output (`generator.py:1450`, ERROR "Loading json failure"), R2
`AttributeError: module 'json_repair' has no attribute 'JSONDecodeError'` at `graphrag/search.py:59→185`
(KG query rewrite falls back to the raw question; ERROR log), V4 `TypeError` (not swallowed, code 100).

## (e) Contradictions with `measurements.md` and the review

1. **M2 step 2 "PUT index ×2"**: the fork sends one PUT per `search()` call. The second PUT in M2 matches the
   `_retry` pattern measured here when the reply is refused (T1 `http:WRITE:create-payload-index`: two PUTs,
   swallowed); M2's fake answered `{}` to the PUT, which qdrant-client does not accept as an update result
   (inference; not re-run).
2. **M1 start-up** measured `dialog_service` only. The route needs `api.apps`: 18.6–22.3 s and ≈1.83 GiB RSS,
   a Qdrant connection and a `minio.host` at import, and the Redis secret-key read. The plan's worker must load
   (or replace) `api.apps`, not just the services.
3. **F7**: `metadata_condition` goes first through `filter_doc_ids_by_meta_pushdown`
   (`doc_metadata_service.py:1025`, peewee `Knowledgebase.get_by_id`, `exists`), then `get_flatted_meta_by_kbs`
   only as the fallback; an absent doc-meta collection yields `[]` and the route returns total 0 without
   searching (T10x) — no create on this path. The create (`create_doc_meta_idx`, S12) happens on the
   **enrichment** path (T11x, `doc_metadata_service.py:271-273`), confirmed. Production has
   `ragflow_doc_meta_*` for two tenants, one of which has no text collection.
4. **F2**: every site F2 lists was confirmed as swallowed (`index_exist`, `_ensure_text_indexes`, metadata,
   vision model config, group display, rerank image, rerank call). F2 misses the worst ones: a refused
   text-collection `exists` returns **code 0 with zero chunks** (T1, T2), and a refused doc-meta read or KB
   lookup under `metadata_condition` returns **code 0, total 0** (T10); also `get_composite_model_name_by_ids`
   (no log at all). The vision branch's query and encoding failures are *not* swallowed (code 100,
   `search.py:551-552`).
5. **Grounding (F2 `search.py` list, plan's "rerank image" shapes)**: `_ground_page_candidates` needs
   `image_width > 0` on page payloads. No stored vision point carries the field at all (read-only counts with
   `must_not is_empty image_width`, any type: 0 in all eight production vision collections, incl. 25,332 TCM
   points; 0 of 122 in the lab's six), although the ingest unit
   carries it (`task_executor.py:1312`). When present (V4), `get_fields` stringifies it
   (`qdrant_conn.py:1766-1787`) and `search.py:812` raises `TypeError` → code 100 for the whole request. The
   grounding vector read (`retrieve_vision_vectors`) is therefore unreachable; a latent fork defect, not changed
   here.
6. **F9**: zero-hit retry = same hybrid shape with dense `score_threshold` 0.17 (T7); with `document_ids` the
   retry is a filter-only **scroll** returning every chunk of the documents (T7d, non-empty answer); an empty
   token-sparse query produces a plain dense query with **no fusion** (T13) — `weighted_sum` never reaches the
   wire; page > 1 sends no `offset` (T6); with KBs in two tenants each tenant collection receives the full
   KB list (T2).
7. **F10**: three-stage vision is live in the lab (`visual_rag` 0.2.0); S23 recorded; its filter sits on the
   innermost prefetch only, as in the two-stage shape.
8. **F8** confirmed (S17). **F11** confirmed: T6 returns 2 chunks with `doc_aggs` counting all 4 candidates.
9. **F5**: tag reads are two scrolls of the whole tag KB (no relevance limit, client-side text scoring for
   `tag_query`), plus a Redis cache keyed by `xxh64(str(tag_kb_ids))`, 600 s. Production: 0 of 25 KBs has a
   non-empty `tag_kb_ids` (one stores `[]`), so refusing tag KBs by name costs production nothing today.
10. **F20**: usage accounting fires only from `encode_visual_query` and `score_multimodal` (U1); `encode_queries`
    and `similarity` never call it. Production: 1 of 25 KBs stores a numeric (legacy `tenant_llm`) embedding id;
    whether its legacy config carries `id` was not measured.
11. **F18** confirmed (H): bare helpers return dicts; in a request context every helper answers HTTP 200,
    including `code` 100/102 bodies; only the 401 branch sets HTTP 401 with body `code 401` — and only inside a
    request context (bare: `code 100, repr(e)`).
12. **F3**: the KB row columns actually read are `tenant_id, status, embd_id, tenant_embd_id, parser_config`,
    plus `permission` (team KB) and `id` (vision, groups, KG); nothing else.
13. **F23**: not measured (one request per process).
14. Duplicate chunk ids: when a KB's vision points exist in both the per-KB and the legacy collection, the
    fused answer contains the same chunk id twice (V1: `vc2` ×2). Fixture-dependent (whether production KBs
    have points in both collections was not checked).
15. Dependency drift seen in passing: lab `json_repair` 0.60.1, production 0.35.0; neither exports
    `JSONDecodeError` at package level (production's `__init__.py` exports only `from_file, load, loads,
    repair_json`), so the R2 `except json_repair.JSONDecodeError` clause fails in both.
16. **F14** (what the unchanged route writes or contacts, i.e. what an oracle harness against production
    would do): S1 `PUT …/index` on every text collection of the request, once per `search()` call (twice on a
    zero-hit retry); S12 doc-meta collection create when enrichment meets an absent collection; no
    `PATCH` (`_ensure_sparse_schema`) because the collection already has the `sparse` vector; one
    `TenantLangfuseService.filter_by_tenant` per `LLMBundle` (production table empty, so no Langfuse client);
    Redis LLM-cache/tag-cache writes only on R1/R2/R5; `increase_usage_by_id` only for configs with `id`.
17. **F15** (fixture completeness): document existence prunes candidates (T1: the chunk of a document without a
    row is dropped with a WARNING, `search.py:1302`); multimodal rerank reads one object per candidate with an
    `img_id` (V2: 4 reads, bucket = KB id); doc-meta points are read for `metadata_condition`, `meta_data_filter`
    and enrichment. An export without document rows, image objects and doc-meta points changes the answer.

## (f) Visual-graph neighbour expansion (Q1-vg, recorded 2026-10-09)

The branch matrix above ran with the TCM fixture's `visual_graph_enabled: false`. Production TCM has
`visual_graph_enabled: true`, `visual_graph_neighbor_k: 2` (review of the import plan, F1), so
`Dealer._expand_visual_neighbors` (`search.py:620-710`) runs after the vision searches whenever they produced
candidates. Recorded with the Q1-b worker harness (`test_canonical_query.py` `WorkerProcess` + `harness/q1_fake_gateway.py`,
image `ragflow-go-lab-app:local` `sha256:ebdc7a26ff2c`, `--network none`) on the golden world with the flag
`visual_graph` (`harness/gen_retrieval_goldens.py`, cases VG0/VG1/VG2); bodies in
`internal/forkquery/testdata/recorded_requests.json` (cases `VG`, `VGdoc`). Plan and scope rules: `../q1vg_plan.md`.

| id | kind | collection | shape (filter keys, query, using, limits) | vectors / ids | scope | caller | runs |
|---|---|---|---|---|---|---|---|
| S24 | scroll | text (`ragflow_<tenant_ids[0]>`) | `{"filter": ["from_entity_kwd", "important_kwd", "kb_id", "knowledge_graph_kwd", "visual_graph_kwd"], "limit": 256, "query": "none"}`, then the same with `to_entity_kwd`; **no `must_not`** (the request carries no `available_int`; the rows are stored `available_int: 0`), no `is_empty` | | kb_id | rag/utils/qdrant_conn.py:780 ← rag/nlp/search.py:664 | VG, VGdoc |
| S25 | retrieve | vision (per-dataset first, legacy last, while ids remain) | `` | ids (uuid5 of the neighbours' point ids), `with_vector: false` | NO FILTER | rag/utils/qdrant_conn.py:1310 ← rag/nlp/search.py:684 | VG, VGdoc |

Each S24 scroll is preceded by `GET …/exists` on the text collection and follows the continuation rule of
`continuation.md` (its own chain; measured with 300 relation rows: first request, then first request + `offset`).
Each S25 fetch is preceded by `GET …/exists` on that vision collection; a collection is skipped once every id was
found in an earlier one. No `PUT …/index` and no collection info read on this path.

Recorded bodies (VG; ids as the golden world names them):

```json
{"filter": {"must": [{"key": "knowledge_graph_kwd", "match": {"any": ["relation"]}}, {"key": "from_entity_kwd", "match": {"any": ["fig:<DV>:1:vp1pk", "fig:<DV>:1:vr1pk", "fig:<DV>:1:vr1lg", "fig:<DV>:2:vp2pk"]}}, {"key": "important_kwd", "match": {"any": ["visually_similar"]}}, {"key": "visual_graph_kwd", "match": {"any": ["vg1"]}}, {"key": "kb_id", "match": {"any": ["<KBV>"]}}]}, "limit": 256, "with_payload": true, "with_vector": false}
{"ids": ["a2f34fd9-35cf-5b4f-b001-d1dbf021d623", "bb50cad3-542c-5af3-a01e-45e458751a24", "5c30ea92-b8ea-5c49-a4d2-45b99dc5c512", "f0920462-7842-58bc-b10f-d70c02e9fc50"], "with_payload": true, "with_vector": false}
```

Gateway rules (implemented in `internal/forkquery/shapes.go`): S24 admitted for `Vision` delegations only, marker
values pinned (`relation`, `vg1`, `visually_similar`), exactly one endpoint key, names `fig:<doc>:<page>:<point>` with
`<doc>` among the delegation's documents when it names any, `kb_id` ⊆ delegated; pages checked by `kb_id` only (no
`doc_id` on relation rows). S25: payload-only ids, no filter; every returned point checked for `kb_id` and, under a
document restriction, `doc_id` — a point outside the delegated datasets refuses the request (`neighbour_scope`); under
a document restriction a point of another document is dropped from the answer (F-Q-13 fixed in the lab: the fork appends
cross-document neighbours under `document_ids`, `../q1vg_plan.md`). The refused GraphRAG scrolls S4/S6 keep their
refusal (value pins).

## Appendix — generated (`python3 inventory_probe.py render <final run dir>`)

#### Qdrant request shapes (union; `exists`/`info` GETs omitted)

| id | kind | collection | shape (filter keys, query, using, limits) | vectors / ids | scope | caller | runs |
|---|---|---|---|---|---|---|---|
| S1 | WRITE:create-payload-index | text | `` |  | NO FILTER | pool<-rag/nlp/search.py:1563; pool<-rag/nlp/search.py:1581 | R1, R2, R3, R4, R5, R6, R7, T1, T10, T11, T11x, T12, T2, T3, T4, T5, T6, T7, T7d, T8, T9, U1, V1, V2, V3, V4 |
| S2 | query | text | `{"limit": 1024, "prefetch": [{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "dense2048", "score_threshold": 0.2, "using": "dense"}, {"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "indices+values:dense3", "using": "sparse"}], "query": "fusion:rrf"}` |  | kb_id | pool<-rag/nlp/search.py:1563 | R1, R2, R4, R5, R6, R7, T1, T11, T11x, T2, T4, T5, T6, T7, T8, T9, U1, V1, V2, V3, V4 |
| S3 | scroll | text | `{"filter": ["doc_id", "kb_id", "toc_kwd"], "limit": 256, "query": "none"}` |  | kb_id | rag/utils/qdrant_conn.py:780 | R1 |
| S4 | scroll | text | `{"filter": ["kb_id", "knowledge_graph_kwd"], "limit": 256, "query": "none"}` |  | kb_id | rag/utils/qdrant_conn.py:780 | R2 |
| S5 | query | text | `{"filter": ["kb_id", "knowledge_graph_kwd", "visual_graph_kwd"], "limit": 1024, "query": "nearest:dense2048", "score_threshold": 0.3, "using": "dense"}` |  | kb_id | rag/utils/qdrant_conn.py:595 | R2 |
| S6 | scroll | text | `{"filter": ["entities_kwd", "kb_id", "knowledge_graph_kwd", "visual_graph_kwd"], "limit": 256, "query": "none"}` |  | kb_id | rag/utils/qdrant_conn.py:780 | R2 |
| S7 | query | text | `{"limit": 1024, "prefetch": [{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "dense2048", "score_threshold": 0.2, "using": "dense"}, {"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "indices+values:dense5", "using": "sparse"}], "query": "fusion:rrf"}` |  | kb_id | pool<-rag/nlp/search.py:1563 | R3 |
| S8 | scroll | text | `{"filter": ["kb_id"], "limit": 256, "query": "none"}` |  | kb_id | rag/utils/qdrant_conn.py:780 | R5 |
| S9 | scroll | doc_meta | `{"filter": ["kb_id"], "limit": 256, "query": "none"}` |  | kb_id | rag/utils/qdrant_conn.py:780 | R6, T10 |
| S10 | query | text | `{"limit": 1024, "prefetch": [{"filter": ["available_int", "doc_id", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "dense2048", "score_threshold": 0.2, "using": "dense"}, {"filter": ["available_int", "doc_id", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "indices+values:dense3", "using": "sparse"}], "query": "fusion:rrf"}` |  | kb_id | pool<-rag/nlp/search.py:1563 | T10, T3, T7d |
| S11 | scroll | doc_meta | `{"filter": ["id", "kb_id"], "limit": 256, "query": "none"}` |  | kb_id | rag/utils/qdrant_conn.py:780 | T11, T11x |
| S12 | WRITE:create-collection | doc_meta | `` |  | NO FILTER | api/db/services/doc_metadata_service.py:273 | T11x |
| S13 | query | text | `{"limit": 1024, "prefetch": [{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:compile_kwd", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "dense2048", "score_threshold": 0.2, "using": "dense"}, {"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:compile_kwd", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "indices+values:dense3", "using": "sparse"}], "query": "fusion:rrf"}` |  | kb_id | pool<-rag/nlp/search.py:1563 | T12 |
| S14 | query | text | `{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "nearest:dense2048", "score_threshold": 0.2, "using": "dense"}` |  | kb_id | pool<-rag/nlp/search.py:1563 | T13 |
| S15 | query | text | `{"limit": 1024, "prefetch": [{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "dense2048", "score_threshold": 0.17, "using": "dense"}, {"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 1024, "query": "indices+values:dense3", "using": "sparse"}], "query": "fusion:rrf"}` |  | kb_id | pool<-rag/nlp/search.py:1581 | T7 |
| S16 | scroll | text | `{"filter": ["available_int", "doc_id", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id"], "limit": 256, "query": "none"}` |  | kb_id | pool<-rag/nlp/search.py:1570 | T7d |
| S17 | retrieve | text | `` | ["dense"] ids | NO FILTER | rag/nlp/search.py:2908 | T8 |
| S18 | scroll | text | `{"filter": ["doc_id", "id", "kb_id"], "limit": 256, "query": "none"}` |  | kb_id | pool<-rag/nlp/search.py:1101 | T9, U1, V1, V2, V3 |
| S19 | query | vision | `{"limit": 20, "prefetch": [{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id", "vision_context_only_b"], "limit": 128, "query": "multivector", "using": "vision_dense"}], "query": "nearest:multivector", "using": "vision_late"}` |  | kb_id | pool<-rag/nlp/search.py:538 | U1, V1, V2, V4 |
| S20 | query | vision | `{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id", "vision_context_only_b"], "limit": 24, "query": "nearest:sparse", "using": "sparse"}` |  | kb_id | pool<-rag/nlp/search.py:598 | U1, V1, V2, V3, V4 |
| S21 | scroll | text | `{"filter": ["available_int", "id", "kb_id"], "limit": 256, "query": "none"}` |  | kb_id | pool<-rag/nlp/search.py:890 | U1, V1, V2, V3 |
| S22 | scroll | vision | `{"filter": ["doc_id", "id", "kb_id"], "limit": 256, "query": "none"}` |  | kb_id | pool<-rag/nlp/search.py:1101 | U1, V1, V2, V3 |
| S23 | query | vision | `{"limit": 20, "prefetch": [{"limit": 128, "prefetch": [{"filter": ["available_int", "is_empty:artifact_group_kind", "is_empty:navigation_kind_kwd", "kb_id", "vision_context_only_b"], "limit": 512, "query": "dense128", "using": "vision_global"}], "query": "multivector", "using": "vision_dense"}], "query": "nearest:multivector", "using": "vision_late"}` |  | kb_id | pool<-rag/nlp/search.py:538 | V3 |

#### H — response helper pin (no route run)

- request: `null`
- `get_result(data)`: bare dict `{"code": 0, "data": {"total": 0, "chunks": [], "doc_aggs": []}}`; in request context Response HTTP 200 `{"code": 0, "data": {"chunks": [], "doc_aggs": [], "total": 0}}`
- `get_result(code=DATA_ERROR)`: bare dict `{"code": 102, "message": "m"}`; in request context Response HTTP 200 `{"code": 102, "message": "m"}`
- `get_error_data_result`: bare dict `{"code": 102, "message": "m"}`; in request context Response HTTP 200 `{"code": 102, "message": "m"}`
- `get_json_result`: bare dict `{"code": 0, "message": "ok", "data": {"x": 1}}`; in request context Response HTTP 200 `{"code": 0, "data": {"x": 1}, "message": "ok"}`
- `server_error_response(ValueError)`: bare dict `{"code": 100, "message": "ValueError('boom')", "data": null}`; in request context Response HTTP 200 `{"code": 100, "data": null, "message": "ValueError('boom')"}`
- `server_error_response(401)`: bare dict `{"code": 100, "message": "E401('Unauthorized')", "data": null}`; in request context Response HTTP 401 `{"code": 401, "data": null, "message": "Unauthorized"}`
- `server_error_response(not_found)`: bare dict `{"code": 102, "message": "No chunk found! Check the chunk status please!"}`; in request context Response HTTP 200 `{"code": 102, "message": "No chunk found! Check the chunk status please!"}`

#### R1 — toc_enhance true

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction", "toc_enhance": true}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_tenant_default_model_by_type [fixture] @api/apps/restful_apis/chunk_api.py:570`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5 · exists(ragflow_<TA>) · S3(ragflow_<TA>) →1
- Redis: `get` {"key": "30319c9b59462531", "argc": 1, "kwargs": []} — rag/graphrag/utils.py:207 < rag/prompts/generator.py:1462 < rag/prompts/generator.py:2087; `set` {"key": "30319c9b59462531", "argc": 3, "kwargs": []} — rag/graphrag/utils.py:218 < rag/prompts/generator.py:1475 < rag/prompts/generator.py:2087
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "chat", "llm_name": "chat-model", "factory": "OpenAI-API-Compatible", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:571; `chat.async_chat` {"system_chars": 3546, "history": 1} — api/db/services/llm_service.py:596 < rag/prompts/generator.py:1471 < rag/prompts/generator.py:2087
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:571
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### R2 — use_kg true

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction", "use_kg": true}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_tenant_default_model_by_type [fixture] @api/apps/restful_apis/chunk_api.py:576`; `KnowledgebaseService.get_by_ids [fixture] @rag/graphrag/search.py:171`
- row columns read: knowledgebase.embd_id, knowledgebase.id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5 · exists(ragflow_<TA>) · S4(ragflow_<TA>) →0 · exists(ragflow_<TA>) · S5(ragflow_<TA>) →0 · exists(ragflow_<TA>) · S5(ragflow_<TA>) →0 · exists(ragflow_<TA>) · S6(ragflow_<TA>) →0
- Redis: `get` {"key": "daa3e301a55c47bb", "argc": 1, "kwargs": []} — rag/graphrag/utils.py:207 < rag/graphrag/search.py:41 < rag/graphrag/search.py:53; `set` {"key": "daa3e301a55c47bb", "argc": 3, "kwargs": []} — rag/graphrag/utils.py:218 < rag/graphrag/search.py:47 < rag/graphrag/search.py:53
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "chat", "llm_name": "chat-model", "factory": "OpenAI-API-Compatible", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:577; `chat.async_chat` {"system_chars": 5718, "history": 1} — api/db/services/llm_service.py:596 < rag/graphrag/search.py:44 < rag/graphrag/search.py:53; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:577
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- log: ERROR `root` rag/graphrag/search.py:188: module 'json_repair' has no attribute 'JSONDecodeError' [exc AttributeError: module 'json_repair' has no attribute 'JSONDecodeError']
- handled: AttributeError: 'str' object has no attribute 'get' — stopped in rag/graphrag/search.py:56 (query_rewrite)
- handled: AttributeError: module 'json_repair' has no attribute 'JSONDecodeError' — stopped in rag/graphrag/search.py:185 (retrieval) (raised/propagated via rag/graphrag/search.py:59 (query_rewrite))
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### R3 — keyword true

- request: `{"dataset_ids": ["KB1"], "keyword": true, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `tenant_model_service.get_tenant_default_model_by_type [fixture] @api/apps/restful_apis/chunk_api.py:547`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S7(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `model_instance` {"type": "chat", "llm_name": "chat-model", "factory": "OpenAI-API-Compatible", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:548; `chat.async_chat` {"system_chars": 406, "history": 1} — api/db/services/llm_service.py:596 < rag/prompts/generator.py:928 < api/apps/restful_apis/chunk_api.py:548; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:548
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### R4 — cross_languages given

- request: `{"cross_languages": ["English", "German"], "dataset_ids": ["KB1"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `tenant_model_service.get_tenant_default_model_by_type [fixture] @rag/prompts/generator.py:1208`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `model_instance` {"type": "chat", "llm_name": "chat-model", "factory": "OpenAI-API-Compatible", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < rag/prompts/generator.py:1211; `chat.async_chat` {"system_chars": 659, "history": 1} — api/db/services/llm_service.py:596 < rag/prompts/generator.py:1215 < api/apps/restful_apis/chunk_api.py:545; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < rag/prompts/generator.py:1211
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### R5 — KB with parser_config.tag_kb_ids

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `KnowledgebaseService.get_by_ids [fixture] @rag/app/tag.py:139`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · S8(ragflow_<TA>) →2 · exists(ragflow_<TA>) · S8(ragflow_<TA>) →2 · exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- Redis: `get` {"key": "f615d620cef82469", "argc": 1, "kwargs": []} — rag/graphrag/utils.py:278 < rag/app/tag.py:133 < api/apps/restful_apis/chunk_api.py:564; `set` {"key": "f615d620cef82469", "argc": 3, "kwargs": []} — rag/graphrag/utils.py:290 < rag/app/tag.py:136 < api/apps/restful_apis/chunk_api.py:564
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### R6 — meta_data_filter method auto

- request: `{"dataset_ids": ["KB1"], "meta_data_filter": {"method": "auto"}, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `tenant_model_service.get_tenant_default_model_by_type [fixture] @api/apps/restful_apis/chunk_api.py:453`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `DocMetadataService.get_flatted_meta_by_kbs [passthrough] @api/apps/restful_apis/chunk_api.py:465`; `DocMetadataService._get_doc_meta_index_name [passthrough] @api/db/services/doc_metadata_service.py:928`; `DocMetadataService._iter_search_results [passthrough] @api/db/services/doc_metadata_service.py:951`; `DocMetadataService._extract_doc_id [passthrough] @api/db/services/doc_metadata_service.py:213` ×2; `DocMetadataService._extract_metadata [passthrough] @api/db/services/doc_metadata_service.py:969` ×2; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- peewee/SQL: `peewee:Knowledgebase.get_by_id` @api/db/services/doc_metadata_service.py:923
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_doc_meta_<TA>) · S9(ragflow_doc_meta_<TA>) →2 · exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "chat", "llm_name": "chat-model", "factory": "OpenAI-API-Compatible", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:454; `chat.async_chat` {"system_chars": 4529, "history": 1} — api/db/services/llm_service.py:596 < rag/prompts/generator.py:1446 < common/metadata_utils.py:245; `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:454; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952
- log: ERROR `root` rag/prompts/generator.py:1454: Loading json failure:  [exc AssertionError: ]
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- handled: AssertionError:  — stopped in rag/prompts/generator.py:1450 (gen_meta_filter)
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### R7 — search_id given

- request: `{"question": "cold herb decoction", "search_id": "5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e"}`
- ORM/service: `SearchService.get_detail [fixture] @api/apps/restful_apis/chunk_api.py:404`; `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T1 — text-only, one KB

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T10 — metadata_condition given (doc-meta collection present)

- request: `{"dataset_ids": ["KB1"], "metadata_condition": {"conditions": [{"comparison_operator": "is", "name": "author", "value": "alice"}], "logic": "and"}, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `DocMetadataService.filter_doc_ids_by_meta_pushdown [passthrough] @common/metadata_utils.py:301`; `DocMetadataService._get_doc_meta_index_name [passthrough] @api/db/services/doc_metadata_service.py:1033`; `DocMetadataService._filter_doc_ids_by_metadata_es [passthrough] @api/db/services/doc_metadata_service.py:1043`; `DocMetadataService.get_flatted_meta_by_kbs [passthrough] @api/apps/restful_apis/chunk_api.py:472`; `DocMetadataService._get_doc_meta_index_name [passthrough] @api/db/services/doc_metadata_service.py:928`; `DocMetadataService._iter_search_results [passthrough] @api/db/services/doc_metadata_service.py:951`; `DocMetadataService._extract_doc_id [passthrough] @api/db/services/doc_metadata_service.py:213` ×2; `DocMetadataService._extract_metadata [passthrough] @api/db/services/doc_metadata_service.py:969` ×2; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- peewee/SQL: `peewee:Knowledgebase.get_by_id` @api/db/services/doc_metadata_service.py:1025; `peewee:Knowledgebase.get_by_id` @api/db/services/doc_metadata_service.py:923
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_doc_meta_<TA>) · exists(ragflow_doc_meta_<TA>) · S9(ragflow_doc_meta_<TA>) →2 · exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S10(ragflow_<TA>) →2
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952
- handled: ValueError: malformed node or string on line 1: <ast.Name object at 0x7f090440ae90> — stopped in common/metadata_utils.py:110 (filter_out)
- handled: ValueError: malformed node or string on line 1: <ast.Name object at 0x7f090440b150> — stopped in common/metadata_utils.py:110 (filter_out)
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 2 ['c1', 'c2']; total 2; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}]; scope violations []

#### T10x — metadata_condition given, doc-meta collection ABSENT in the store

- request: `{"dataset_ids": ["KB1"], "metadata_condition": {"conditions": [{"comparison_operator": "is", "name": "author", "value": "alice"}], "logic": "and"}, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `DocMetadataService.filter_doc_ids_by_meta_pushdown [passthrough] @common/metadata_utils.py:301`; `DocMetadataService._get_doc_meta_index_name [passthrough] @api/db/services/doc_metadata_service.py:1033`
- peewee/SQL: `peewee:Knowledgebase.get_by_id` @api/db/services/doc_metadata_service.py:1025
- row columns read: knowledgebase.embd_id, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_doc_meta_<TA>)
- env reads: `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952
- response: code 0; data keys ['chunks', 'doc_aggs', 'total']; chunks 0 []; total 0; doc_aggs dict ; scope violations []

#### T11 — response metadata enrichment (include_metadata true)

- request: `{"dataset_ids": ["KB1"], "include_metadata": true, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `DocMetadataService.get_metadata_for_documents [passthrough] @api/utils/reference_metadata_utils.py:107`; `DocMetadataService._search_metadata [passthrough] @api/db/services/doc_metadata_service.py:1253`; `DocMetadataService._get_doc_meta_index_name [passthrough] @api/db/services/doc_metadata_service.py:268`; `DocMetadataService._iter_search_results [passthrough] @api/db/services/doc_metadata_service.py:1261`; `DocMetadataService._extract_doc_id [passthrough] @api/db/services/doc_metadata_service.py:226` ×2; `DocMetadataService._extract_metadata [passthrough] @api/db/services/doc_metadata_service.py:1263` ×2
- peewee/SQL: `peewee:Knowledgebase.get_by_id` @api/db/services/doc_metadata_service.py:263
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5 · exists(ragflow_doc_meta_<TA>) · exists(ragflow_doc_meta_<TA>) · S11(ragflow_doc_meta_<TA>) →2
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T11x — include_metadata true, doc-meta collection ABSENT in the store

- request: `{"dataset_ids": ["KB1"], "include_metadata": true, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `DocMetadataService.get_metadata_for_documents [passthrough] @api/utils/reference_metadata_utils.py:107`; `DocMetadataService._search_metadata [passthrough] @api/db/services/doc_metadata_service.py:1253`; `DocMetadataService._get_doc_meta_index_name [passthrough] @api/db/services/doc_metadata_service.py:268`
- peewee/SQL: `peewee:Knowledgebase.get_by_id` @api/db/services/doc_metadata_service.py:263
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5 · exists(ragflow_doc_meta_<TA>) · exists(ragflow_doc_meta_<TA>) · S12(ragflow_doc_meta_<TA>) · exists(ragflow_doc_meta_<TA>) · S11(ragflow_doc_meta_<TA>) →0
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T12 — include_knowledge_compilation false

- request: `{"dataset_ids": ["KB1"], "include_knowledge_compilation": false, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S13(ragflow_<TA>) →4
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 3 ['c1', 'c2', 'c3']; total 3; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 1}]; scope violations []

#### T13 — empty token-sparse query (weighted_sum fallback): question of stop characters only

- request: `{"dataset_ids": ["KB1"], "question": "? ? ?"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · S14(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27 < pool<-rag/nlp/search.py:1544; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T2 — text, two KBs in two tenants (KB2 team-shared), same embedding

- request: `{"dataset_ids": ["KB1", "KB2"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420` ×2; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578` ×2; `TenantService.get_joined_tenants_by_user_id [fixture] @api/db/services/knowledgebase_service.py:591`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.permission, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TB>) · exists(ragflow_<TA>) · info(ragflow_<TB>) · S1(ragflow_<TB>) · S2(ragflow_<TB>) →1 · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 5 ['b1', 'c1', 'c2', 'c3', 'ccomp']; total 5; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}, {"doc_name": "doc-c00003.pdf", "doc_id": "d0c00003d0c00003d0c00003d0c00003", "count": 1}]; scope violations []

#### T3 — document_ids given

- request: `{"dataset_ids": ["KB1"], "document_ids": ["d0c00001d0c00001d0c00001d0c00001"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.list_documents_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:440`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S10(ragflow_<TA>) →2
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 2 ['c1', 'c2']; total 2; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}]; scope violations []

#### T4 — rerank_id given (text KB)

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction", "rerank_id": "jina-reranker-m0@default@Jina"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `tenant_model_service.resolve_model_config [fixture] @api/apps/restful_apis/chunk_api.py:541`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `model_instance` {"type": "rerank", "llm_name": "jina-reranker-m0", "factory": "Jina", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:542; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `rerank.supports_multimodal` {} — api/db/services/llm_service.py:292 < rag/nlp/search.py:2054 < rag/nlp/search.py:2675; `rerank.score_multimodal` {"n": 4, "with_image": 0} — api/db/services/llm_service.py:309 < pool<-rag/nlp/search.py:2097
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:542
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['ccomp', 'c2', 'c3', 'c1']; total 4; doc_aggs list [{"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}, {"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}]; scope violations []

#### T5 — highlight true

- request: `{"dataset_ids": ["KB1"], "highlight": true, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['c1', 'c2', 'c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T6 — page 2 with page_size 2

- request: `{"dataset_ids": ["KB1"], "page": 2, "page_size": 2, "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →5
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 2 ['c3', 'ccomp']; total 4; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T7 — zero-hit (fake answers every text query empty), no doc filter

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →0 · exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S15(ragflow_<TA>) →0
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 0 []; total 0; doc_aggs list []; scope violations []

#### T7d — zero-hit with document_ids (filter-only retry)

- request: `{"dataset_ids": ["KB1"], "document_ids": ["d0c00001d0c00001d0c00001d0c00001"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.list_documents_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:440`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S10(ragflow_<TA>) →0 · exists(ragflow_<TA>) · S16(ragflow_<TA>) →2
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 2 ['c1', 'c2']; total 2; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 2}]; scope violations []

#### T8 — children: hits carry mom_id; parent fetched by id (retrieval_by_children)

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →7 · S17(ragflow_<TA>) →1
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- handled: ValueError: badly formed hexadecimal UUID string — stopped in rag/utils/qdrant_conn.py:178 (_to_qdrant_point_id)
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 5 ['c1', 'c2', 'c3', 'ccomp', 'p1']; total 6; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 4}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### T9 — artifact GROUP members in hits; KB artifact_enrichment_enabled (group display annotation)

- request: `{"dataset_ids": ["KB1"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716`; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:1077`
- row columns read: knowledgebase.embd_id, knowledgebase.id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →6 · exists(ragflow_<TA>) · exists(ragflow_<TA>) · S18(ragflow_<TA>) →1
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: WARNING `root` rag/nlp/search.py:1302: Pruned 1 stale chunks whose documents no longer exist.
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 5 ['c1', 'c2', 'c3', 'ccomp', 'cg1']; total 5; doc_aggs list [{"doc_name": "doc-c00001.pdf", "doc_id": "d0c00001d0c00001d0c00001d0c00001", "count": 3}, {"doc_name": "doc-c00002.pdf", "doc_id": "d0c00002d0c00002d0c00002d0c00002", "count": 2}]; scope violations []

#### U1 — V2 with model configs carrying an `id` (usage accounting)

- request: `{"dataset_ids": ["KBV"], "question": "cold herb decoction", "rerank_id": "jina-reranker-m0@default@Jina"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×3; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×3; `tenant_model_service.resolve_model_config [fixture] @api/apps/restful_apis/chunk_api.py:541`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_vision_model_config_by_name [fixture] @rag/nlp/search.py:475`; `vision_sparse.get_vision_sparse_model [fixture] @rag/nlp/search.py:458`; `TenantLLMService.increase_usage_by_id [fixture] @api/db/services/llm_service.py:235`; `TenantLLMService.increase_usage_by_id [fixture] @api/db/services/llm_service.py:313`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:1077`
- row columns read: knowledgebase.embd_id, knowledgebase.id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · S19(ragflow_<TA>_KBV_vision) →3 · S19(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · info(ragflow_<TA>_KBV_vision) · S20(ragflow_<TA>_KBV_vision) →3 · info(ragflow_<TA>_vision) · S20(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>) · S21(ragflow_<TA>) →3 · exists(ragflow_<TA>) · exists(ragflow_<TA>) · S18(ragflow_<TA>) →0 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_KBV_vision) · S22(ragflow_<TA>_KBV_vision) →1
- storage: `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "page-1-pk.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668; `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "page-2-pk.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668; `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "region-1-pk.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668; `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "region-1-lg.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": true} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `model_instance` {"type": "rerank", "llm_name": "jina-reranker-m0", "factory": "Jina", "has_id": true} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:542; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "vision_retrieval", "llm_name": "jinaai/jina-embeddings-v4", "factory": "HuggingFace", "has_id": true} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447; `get_vision_sparse_model` {"mode": "sentence_transformers", "model": "naver/splade-v3-distilbert"} — rag/nlp/search.py:458 < rag/nlp/search.py:2504 < api/apps/restful_apis/chunk_api.py:550; `vision_retrieval.encode_visual_query` {"n": 1} — api/db/services/llm_service.py:233 < pool<-rag/nlp/search.py:507; `splade.encode_queries` {"n": 1} — pool<-rag/nlp/search.py:595; `rerank.supports_multimodal` {} — api/db/services/llm_service.py:292 < rag/nlp/search.py:2054 < rag/nlp/search.py:2668; `rerank.score_multimodal` {"n": 4, "with_image": 4} — api/db/services/llm_service.py:309 < pool<-rag/nlp/search.py:2097
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:542; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447; `usage.increase_usage_by_id` {"id": 4242, "tokens": 7} — api/db/services/llm_service.py:235 < pool<-rag/nlp/search.py:507; `usage.increase_usage_by_id` {"id": 4242, "tokens": 13} — api/db/services/llm_service.py:313 < pool<-rag/nlp/search.py:2097
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['vc1', 'vc3', 'vc2', 'vc2']; total 4; doc_aggs list [{"doc_name": "doc-c0000a.pdf", "doc_id": "d0c0000ad0c0000ad0c0000ad0c0000a", "count": 4}]; scope violations []

#### V1 — vision KB (TCM settings), no rerank

- request: `{"dataset_ids": ["KBV"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_vision_model_config_by_name [fixture] @rag/nlp/search.py:475`; `vision_sparse.get_vision_sparse_model [fixture] @rag/nlp/search.py:458`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:1077`
- row columns read: knowledgebase.embd_id, knowledgebase.id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · S19(ragflow_<TA>_KBV_vision) →3 · S19(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · info(ragflow_<TA>_KBV_vision) · S20(ragflow_<TA>_KBV_vision) →3 · info(ragflow_<TA>_vision) · S20(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>) · S21(ragflow_<TA>) →3 · exists(ragflow_<TA>) · exists(ragflow_<TA>) · S18(ragflow_<TA>) →0 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_KBV_vision) · S22(ragflow_<TA>_KBV_vision) →1
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "vision_retrieval", "llm_name": "jinaai/jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447; `get_vision_sparse_model` {"mode": "sentence_transformers", "model": "naver/splade-v3-distilbert"} — rag/nlp/search.py:458 < rag/nlp/search.py:2504 < api/apps/restful_apis/chunk_api.py:550; `vision_retrieval.encode_visual_query` {"n": 1} — api/db/services/llm_service.py:233 < pool<-rag/nlp/search.py:507; `splade.encode_queries` {"n": 1} — pool<-rag/nlp/search.py:595
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['vc1', 'vc3', 'vc2', 'vc2']; total 4; doc_aggs list [{"doc_name": "doc-c0000a.pdf", "doc_id": "d0c0000ad0c0000ad0c0000ad0c0000a", "count": 4}]; scope violations []

#### V2 — vision KB with rerank (multimodal stub: image reads)

- request: `{"dataset_ids": ["KBV"], "question": "cold herb decoction", "rerank_id": "jina-reranker-m0@default@Jina"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×3; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×3; `tenant_model_service.resolve_model_config [fixture] @api/apps/restful_apis/chunk_api.py:541`; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_vision_model_config_by_name [fixture] @rag/nlp/search.py:475`; `vision_sparse.get_vision_sparse_model [fixture] @rag/nlp/search.py:458`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:1077`
- row columns read: knowledgebase.embd_id, knowledgebase.id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · S19(ragflow_<TA>_KBV_vision) →3 · S19(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · info(ragflow_<TA>_KBV_vision) · S20(ragflow_<TA>_KBV_vision) →3 · info(ragflow_<TA>_vision) · S20(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>) · S21(ragflow_<TA>) →3 · exists(ragflow_<TA>) · exists(ragflow_<TA>) · S18(ragflow_<TA>) →0 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_KBV_vision) · S22(ragflow_<TA>_KBV_vision) →1
- storage: `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "page-1-pk.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668; `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "page-2-pk.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668; `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "region-1-pk.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668; `get` {"args": [], "kwargs": {"bucket": "KBV", "fnm": "region-1-lg.png"}} — rag/utils/base64_image.py:179 < rag/nlp/search.py:2080 < rag/nlp/search.py:2668
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `model_instance` {"type": "rerank", "llm_name": "jina-reranker-m0", "factory": "Jina", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:542; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "vision_retrieval", "llm_name": "jinaai/jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447; `get_vision_sparse_model` {"mode": "sentence_transformers", "model": "naver/splade-v3-distilbert"} — rag/nlp/search.py:458 < rag/nlp/search.py:2504 < api/apps/restful_apis/chunk_api.py:550; `vision_retrieval.encode_visual_query` {"n": 1} — api/db/services/llm_service.py:233 < pool<-rag/nlp/search.py:507; `splade.encode_queries` {"n": 1} — pool<-rag/nlp/search.py:595; `rerank.supports_multimodal` {} — api/db/services/llm_service.py:292 < rag/nlp/search.py:2054 < rag/nlp/search.py:2668; `rerank.score_multimodal` {"n": 4, "with_image": 4} — api/db/services/llm_service.py:309 < pool<-rag/nlp/search.py:2097
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:542; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['vc1', 'vc3', 'vc2', 'vc2']; total 4; doc_aggs list [{"doc_name": "doc-c0000a.pdf", "doc_id": "d0c0000ad0c0000ad0c0000ad0c0000a", "count": 4}]; scope violations []

#### V3 — vision KB with vision_search_stages 3 (toolkit gate)

- request: `{"dataset_ids": ["KBV"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_vision_model_config_by_name [fixture] @rag/nlp/search.py:475`; `vision_sparse.get_vision_sparse_model [fixture] @rag/nlp/search.py:458`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:1077`
- row columns read: knowledgebase.embd_id, knowledgebase.id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · S23(ragflow_<TA>_KBV_vision) →3 · S23(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · info(ragflow_<TA>_KBV_vision) · S20(ragflow_<TA>_KBV_vision) →3 · info(ragflow_<TA>_vision) · S20(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>) · S21(ragflow_<TA>) →3 · exists(ragflow_<TA>) · exists(ragflow_<TA>) · S18(ragflow_<TA>) →0 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_KBV_vision) · S22(ragflow_<TA>_KBV_vision) →1
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "vision_retrieval", "llm_name": "jinaai/jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447; `get_vision_sparse_model` {"mode": "sentence_transformers", "model": "naver/splade-v3-distilbert"} — rag/nlp/search.py:458 < rag/nlp/search.py:2504 < api/apps/restful_apis/chunk_api.py:550; `vision_retrieval.encode_visual_query` {"n": 1} — api/db/services/llm_service.py:233 < pool<-rag/nlp/search.py:507; `vision_retrieval.pool_multivector` {"rows": 12} — api/db/services/llm_service.py:239 < rag/nlp/search.py:522 < rag/nlp/search.py:2289; `splade.encode_queries` {"n": 1} — pool<-rag/nlp/search.py:595
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- response: code 0; data keys ['aggregation_scope', 'chunks', 'doc_aggs', 'total', 'total_relation', 'total_scope']; chunks 4 ['vc1', 'vc3', 'vc2', 'vc2']; total 4; doc_aggs list [{"doc_name": "doc-c0000a.pdf", "doc_id": "d0c0000ad0c0000ad0c0000ad0c0000a", "count": 4}]; scope violations []

#### V4 — V1 with image_width/height on page points (grounding gate; no stored point has them)

- request: `{"dataset_ids": ["KBV"], "question": "cold herb decoction"}`
- ORM/service: `KnowledgebaseService.accessible [passthrough] @api/apps/restful_apis/chunk_api.py:420`; `KnowledgebaseService.get_by_id [fixture] @api/db/services/knowledgebase_service.py:578`; `KnowledgebaseService.get_by_ids [fixture] @api/apps/restful_apis/chunk_api.py:422`; `tenant_model_service.get_composite_model_name_by_ids [fixture] @api/db/services/knowledgebase_service.py:88`; `KnowledgebaseService.get_by_id [fixture] @api/apps/restful_apis/chunk_api.py:533`; `tenant_model_service.get_model_config_by_id [fixture] @api/apps/restful_apis/chunk_api.py:225`; `TenantLLMService.model_instance [fixture] @api/db/services/tenant_llm_service.py:716` ×2; `TenantLangfuseService.filter_by_tenant [fixture] @api/db/services/tenant_llm_service.py:723` ×2; `DocumentService.get_by_ids [fixture] @rag/nlp/search.py:1259`; `KnowledgebaseService.get_by_ids [fixture] @rag/nlp/search.py:430`; `tenant_model_service.get_vision_model_config_by_name [fixture] @rag/nlp/search.py:475`; `vision_sparse.get_vision_sparse_model [fixture] @rag/nlp/search.py:458`
- row columns read: knowledgebase.embd_id, knowledgebase.parser_config, knowledgebase.status, knowledgebase.tenant_embd_id, knowledgebase.tenant_id
- Qdrant: exists(ragflow_<TA>) · info(ragflow_<TA>) · S1(ragflow_<TA>) · S2(ragflow_<TA>) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · S19(ragflow_<TA>_KBV_vision) →3 · S19(ragflow_<TA>_vision) →3 · exists(ragflow_<TA>_KBV_vision) · exists(ragflow_<TA>_vision) · info(ragflow_<TA>_KBV_vision) · S20(ragflow_<TA>_KBV_vision) →3 · info(ragflow_<TA>_vision) · S20(ragflow_<TA>_vision) →3
- models: `model_instance` {"type": "embedding", "llm_name": "jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `embedding.encode_queries` {"n": 1} — api/db/services/llm_service.py:212 < pool<-rag/nlp/search.py:1219; `model_instance` {"type": "vision_retrieval", "llm_name": "jinaai/jina-embeddings-v4", "factory": "HuggingFace", "has_id": false} — api/db/services/tenant_llm_service.py:716 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447; `get_vision_sparse_model` {"mode": "sentence_transformers", "model": "naver/splade-v3-distilbert"} — rag/nlp/search.py:458 < rag/nlp/search.py:2504 < api/apps/restful_apis/chunk_api.py:550; `vision_retrieval.encode_visual_query` {"n": 1} — api/db/services/llm_service.py:233 < pool<-rag/nlp/search.py:507; `splade.encode_queries` {"n": 1} — pool<-rag/nlp/search.py:595
- Langfuse/usage: `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < api/apps/restful_apis/chunk_api.py:537; `langfuse.filter_by_tenant` {"tenant_id": "<TA>"} — api/db/services/tenant_llm_service.py:723 < api/db/services/llm_service.py:66 < rag/nlp/search.py:447
- env reads: `NLTK_DATA` — rag/nlp/rag_tokenizer.py:27; `PYDANTIC_DISABLE_PLUGINS` — rag/utils/qdrant_conn.py:952 < pool<-rag/nlp/search.py:1563
- log: ERROR `root` api/utils/api_utils.py:140: Unhandled exception during request [exc TypeError: '>' not supported between instances of 'str' and 'int']
- handled: TypeError: '>' not supported between instances of 'str' and 'int' — stopped in api/apps/restful_apis/chunk_api.py:550 (retrieval_test) (raised/propagated via rag/nlp/search.py:812 (_ground_page_candidates) → rag/nlp/search.py:2319 (_apply_vision_branch) → rag/nlp/search.py:2604 (retrieval))
- response: code 100 message `TypeError("'>' not supported between instances of 'str' and 'int'")`; data keys None; chunks None None; total None; doc_aggs None ; scope violations None

#### Fault injection (one boundary refused per run; the fake answers HTTP 500 where a gateway would refuse)

| run | refused boundary | baseline code / chunks / total | observed code / chunks / total | silent loss | message | where the exception stopped (last vendored frame) |
|---|---|---|---|---|---|---|
| R5 | `http:scroll@text` | 0 / 4 / 4 | 100 / None / None | — | UnexpectedResponse() | api/apps/restful_apis/chunk_api.py:564 (retrieval_test) |
| R6 | `fx:tenant_model_service.get_tenant_default_model_by_type` | 0 / 4 / 4 | None / None / None | — | route body raised (Quart error handler): RuntimeError: probe-injected: tenant_model_servic | api/apps/restful_apis/chunk_api.py:453 (retrieval_test) |
| T10 | `fx:DocMetadataService.filter_doc_ids_by_meta_pushdown` | 0 / 2 / 2 | None / None / None | — | route body raised (Quart error handler): RuntimeError: probe-injected: DocMetadataService. | api/apps/restful_apis/chunk_api.py:468 (retrieval_test) |
| T10 | `fx:peewee:Knowledgebase.get_by_id` | 0 / 2 / 2 | 0 / 0 / 0 | chunks 2→0 |  | api/db/services/doc_metadata_service.py:1025 (filter_doc_ids_by_meta_pushdown); api/db/services/doc_metadata_service.py:923 (get_flatted_meta_by_kbs) |
| T10 | `http:exists@doc_meta` | 0 / 2 / 2 | 0 / 0 / 0 | chunks 2→0 |  | rag/utils/qdrant_conn.py:1161 (index_exist) |
| T10 | `http:scroll@doc_meta` | 0 / 2 / 2 | 0 / 0 / 0 | chunks 2→0 |  | api/db/services/doc_metadata_service.py:940 (get_flatted_meta_by_kbs) |
| T11 | `fx:peewee:Knowledgebase.get_by_id` | 0 / 4 / 4 | 0 / 4 / 4 | document_metadata 4→0 |  | api/db/services/doc_metadata_service.py:1253 (get_metadata_for_documents) |
| T11 | `http:exists@doc_meta` | 0 / 4 / 4 | 0 / 4 / 4 | document_metadata 4→0 |  | rag/utils/qdrant_conn.py:1161 (index_exist) |
| T11 | `http:scroll@doc_meta` | 0 / 4 / 4 | 0 / 4 / 4 | document_metadata 4→0 |  | api/db/services/doc_metadata_service.py:1253 (get_metadata_for_documents) |
| T1 | `fx:DocumentService.get_by_ids` | 0 / 4 / 4 | 100 / None / None | — | RuntimeError('probe-injected: DocumentService.get_by_ids') | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| T1 | `fx:TenantLangfuseService.filter_by_tenant` | 0 / 4 / 4 | 100 / None / None | — | RuntimeError('probe-injected: TenantLangfuseService.filter_by_tenant') | api/apps/restful_apis/chunk_api.py:537 (retrieval_test) |
| T1 | `fx:tenant_model_service.get_composite_model_name_by_ids` | 0 / 4 / 4 | 0 / 4 / 4 | none visible |  | api/db/services/knowledgebase_service.py:88 (validate_dataset_embedding_models) |
| T1 | `http:WRITE:create-payload-index@text` | 0 / 4 / 4 | 0 / 4 / 4 | none visible |  | rag/utils/qdrant_conn.py:837 (_ensure_text_indexes) |
| T1 | `http:exists@text` | 0 / 4 / 4 | 0 / 0 / 0 | chunks 4→0 |  | rag/utils/qdrant_conn.py:1161 (index_exist) |
| T1 | `http:info@text` | 0 / 4 / 4 | 100 / None / None | — | UnexpectedResponse() | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| T1 | `http:query@text` | 0 / 4 / 4 | 100 / None / None | — | UnexpectedResponse() | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| T1 | `model:embedding.encode_queries` | 0 / 4 / 4 | 100 / None / None | — | RuntimeError('probe-injected model failure') | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| T2 | `http:exists@text` | 0 / 5 / 5 | 0 / 0 / 0 | chunks 5→0 |  | rag/utils/qdrant_conn.py:1161 (index_exist) |
| T3 | `fx:KnowledgebaseService.list_documents_by_ids` | 0 / 2 / 2 | None / None / None | — | route body raised (Quart error handler): RuntimeError: probe-injected: KnowledgebaseServic | api/apps/restful_apis/chunk_api.py:440 (retrieval_test) |
| T4 | `model:rerank.score_multimodal` | 0 / 4 / 4 | 0 / 4 / 4 | none visible |  | rag/nlp/search.py:2097 (_rerank_candidates_post_fusion) |
| T8 | `http:retrieve@text` | 0 / 5 / 6 | 100 / None / None | — | UnexpectedResponse() | api/apps/restful_apis/chunk_api.py:574 (retrieval_test) |
| T9 | `http:scroll@text` | 0 / 5 / 5 | 0 / 5 / 5 | group panel 1→0 |  | rag/nlp/search.py:1101 (annotate_group_displays) |
| V1 | `fx:tenant_model_service.get_vision_model_config_by_name` | 0 / 4 / 4 | 0 / 2 / 3 | group panel 2→0, chunks 4→2 |  | rag/nlp/search.py:446 (_resolve_vision_context) |
| V1 | `fx:vision_sparse.get_vision_sparse_model` | 0 / 4 / 4 | 100 / None / None | — | RuntimeError('probe-injected: vision_sparse.get_vision_sparse_model') | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| V1 | `http:exists@vision` | 0 / 4 / 4 | 0 / 2 / 3 | group panel 2→0, chunks 4→2 |  | rag/utils/qdrant_conn.py:1161 (index_exist) |
| V1 | `http:info@vision` | 0 / 4 / 4 | 100 / None / None | — | UnexpectedResponse() | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| V1 | `http:query@vision` | 0 / 4 / 4 | 100 / None / None | — | RuntimeError('Vision late-interaction branch failed: Unexpected Response: 500 (Internal Se | rag/nlp/search.py:538 (_vision_branch_candidates); api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| V1 | `http:scroll@text` | 0 / 4 / 4 | 100 / None / None | — | UnexpectedResponse() | api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| V1 | `http:scroll@vision` | 0 / 4 / 4 | 0 / 4 / 4 | group panel 2→0 |  | rag/nlp/search.py:1101 (annotate_group_displays) |
| V1 | `model:vision_retrieval.encode_visual_query` | 0 / 4 / 4 | 100 / None / None | — | RuntimeError('Vision late-interaction branch failed: probe-injected model failure') | rag/nlp/search.py:507 (_vision_branch_candidates); api/apps/restful_apis/chunk_api.py:550 (retrieval_test) |
| V2 | `model:rerank.score_multimodal` | 0 / 4 / 4 | 0 / 4 / 4 | none visible |  | rag/nlp/search.py:2097 (_rerank_candidates_post_fusion) |
| V2 | `storage:get` | 0 / 4 / 4 | 0 / 4 / 4 | none visible |  | rag/utils/base64_image.py:179 (id2image) |

