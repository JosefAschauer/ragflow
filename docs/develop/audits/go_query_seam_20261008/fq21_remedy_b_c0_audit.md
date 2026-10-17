# F-Q-21 / PB-3 remedy B: step C0, the insert-site audit (2026-10-15)

Plan: `fq21_remedy_b_plan.md` (v3 + O9), §1 F8, §2 Q1 ("other F8 sites") and Q3. Code read only, in the worktree
`/home/jo/rf/ragflow_go-fq21b-py` at d4bb03af3; nothing here was run against a store. Paths are under
`vision_sidecar/vendor/`. Line numbers are those of d4bb03af3.

## C0 audit

### The rule the audit checks against

- `_make_point` (text collections only; vision and `ragflow_doc_meta_*` unchanged) treats a row as a **chunk row**
  when `content_with_weight` and `content_ltks` are both strings (`common/string_utils.is_chunk_row`).
- A chunk row **without evidence text** (`has_evidence_text(question_kwd, content_with_weight, artifact_label)` false)
  is written with `vector = {}` (plus the lexical marker). If it carries a dense (`q_<n>_vec`) or sparse
  (`q_sparse_vec`) key, `unexpected_text_vector` fails the **whole batch** (R4).
- Every other row without a dense vector keeps today's `missing_dense_vector` (GraphRAG subgraph/graph checkpoints
  with `available_int=0` keep their zero vector).
- So a site can newly fail only if it writes a chunk row whose stored questions/content/label have no evidence text
  while it attaches a vector computed by some other route. Rows passing through `task_executor.embedding()`,
  `EmbeddingService.embed_chunks` or `EmbeddingUtils.attach_sparse_vectors` are partitioned at the source (C2).

Classes: **(a)** partition needed; **(b)** chunk row whose content has evidence text by construction (pinned by
construction kind); **(c)** not a chunk row, content-less meta, vision/metadata collection, or vector-less: unchanged.

### Table

| site | rows | class | evidence | notes |
|---|---|---|---|---|
| `rag/svr/task_executor_refactor/chunk_service.py:441` (main chunks) | parsed chunks | (a) | vectors from `embed_chunks` (`task_handler.py:988`) | partitioned in `embed_chunks` / `prepare_texts_for_embedding` (C2) |
| `chunk_service.py:408-421` (mothers via :441) | mother chunks | (c) | whitelist `chunk_service.py:397-400` drops `content_ltks` and every vector | vector-less: `missing_dense_vector` today, result discarded. **Register candidate** (parent-child mode loses every mother chunk on Qdrant; lab reach not verified) |
| `rag/svr/task_executor.py:2779` (mothers, legacy) | mother chunks | (c) | whitelist :2771-2774 | same as above; `ret` only recorded (:2784) |
| `task_executor.py:2792` (main chunks, legacy) | parsed chunks | (a) | vectors from legacy `embedding()` | partitioned in `embedding()` (C2) |
| `task_executor.py:1583` | vision points | (c) | vision collection | unchanged |
| TOC row (`task_handler.py:1329-1342`, inserted with the chunks) | deep copy of `docs[-1]` with TOC JSON | (a) | JSON content has evidence; the copied dense came from `docs[-1]` | forward rule (Q3/O5): copy the last chunk carrying a dense vector, else no TOC row (logged) |
| legacy TOC row (`task_executor.py:2094-2101` `build_TOC`, inserted at :3222-3227 `_maybe_insert_chunks([d])`) | deep copy of `docs[-1]` with TOC JSON | (a) | as the refactored TOC; the legacy `embedding()` leaves a chunk without evidence text vector-less, so a copy of it has no dense vector and fails the task (Codex review #1, added 2026-10-16) | the same rule through the same helper, `embedding_utils.toc_source_row`; none: no TOC row (logged). Live path is TE_RUN_MODE=0 (F2), so lab reach is low |
| `rag/svr/task_executor_refactor/chunk_post_processor.py:915` (rechunk) | merged cluster rows | (a) | `embedding_model.encode(contents)` :893 on raw `content_with_weight` | partition by `has_evidence_text` before encode (C2) |
| `api/db/services/document_service.py:2363` (`doc_upload_and_parse`) | parsed chunks + mind map | (a) | `embd_mdl.encode` of raw content :2306-2316 | partition before encode; mind map is `json.dumps` (b). RC-c (insert result ignored) unchanged |
| `api/apps/restful_apis/chunk_api.py:1221` (add) and the `update()` of `update_chunk` | user chunk | (a) | `_encode_chunk_dense` on `_chunk_embedding_text` | no encode and no vector keys when the text is `""` (C2) |
| `artifact_enrichment.py:939` (heading prefix) | re-embedded tier0 child | (a) | `_recompute` uses legacy `embedding()`; target selection `_clean` (tags only) | target selection adds `has_evidence_text` (C2); a rollback re-embeds through the partitioned `embedding()` |
| `artifact_enrichment.py:1591` (ordinary GROUP) | GROUP point | (b) | `joined` = `strip_markup(...).strip()` parts, `if not joined: continue` (:1323-1335, :1565) | also through `embedding()` |
| `artifact_enrichment.py:1757` | vision GROUP | (c) | vision collection | unchanged |
| `raptor_service.py:815` | `raptor_graph` row | (c)/(b) | not inspected beyond the insert: JSON graph row | unchanged |
| `raptor_service.py:455-468, 590-607` (summaries, inserted with the chunks) | RAPTOR summaries | (a) | summary text from the LLM (`knowlege_compile/raptor.py:385-405`, no emptiness guard) embedded and attached as `d[vctr_nm]` | partitioned at the source (operator O10, 2026-10-16): `_summarize_texts` returns no summary when `has_evidence_text(None, cnt)` is false (logged, not an error), so every summary row has evidence text and these insert sites need no change. Pin B16, mutant M46 |
| `raptor_service.py:312-318` (input skip counting, B10) | — | (counting) | rows without evidence text have no vector by design | `raptor_source_rows` (raptor_service.py) is the one rule of both executors: they are counted apart from "missing vector field"; `_load_doc_chunks` reads `question_kwd`/`artifact_label` (operator O10, 2026-10-16). Pins B10, B16; mutants M18, M47 |
| `dataset_structure_merger.py:175` (`_index_insert`, :850) | dataset entity/relation rows | (b) | `json.dumps(payload_out)` :392; relation `json.dumps({...})` :480 | an empty `best_desc` can still carry a vector (`_embed_rows`), harmless: JSON content has evidence |
| `dataset_structure_merger.py:266` | deletion meta | (c) | no content | RC-b; no production caller |
| `dataset_structure_merger.py:314` | `kg_build_meta` | (c) | no content | RC-a |
| `rag/graphrag/general/index.py:1853` | subgraph checkpoint | (c) | zero-vector exemption | result checked |
| `rag/graphrag/utils.py:112` (`set_graph`) | graph blobs; entity/relation rows | (b) | `json.dumps(meta)` utils.py:456, :509 | result checked |
| `rag/graphrag/utils.py:112` via `_replace_community_reports` (index.py:1977) | community reports | (c) | content `json.dumps(obj)` index.py:2087, **no vector built** | `missing_dense_vector` today and raises (utils.py:118). **Register candidate** |
| `rag/visual_graph.py:2228, 2703` | figure/text/cluster entities, relations, depicted_in rails | (b) | `json.dumps(meta)` (:1314, :1396, …) | result checked |
| `knowlege_compile/structure.py:2130, 2216, 2220, 2229, 2712` | structure entity/relation docs | (b) | `json.dumps(payload)` :983, :1403, :2207 | embed text may be empty; content is JSON |
| `structure.py:2653` | per-doc graph blob | (c) | zero-vector exemption | |
| `structure.py:2802` | `dataset_graph` meta | (c) | no content | RC-b |
| `structure.py:2877` | dataset entities + relations | (b) | `json.dumps(payload)` :2817, :2858 | relations never get a vector: the mixed batch fails with `missing_dense_vector` today. **Register candidate** |
| `knowlege_compile/_common.py:320` | — | (c) | only caller `doc_storage_upsert_one` (:361) has no caller | unreachable |
| `knowlege_compile/dataset_nav.py:359` | nav rows | (b) | `json.dumps(payload)` :467, :508 | without an embedder: no vector, fails today |
| `wiki_incremental.py:403, 571, 1897, 3725, 3745, 4752` | markers, canonical entities, page sources, plan groups | (c) | no `content_with_weight` or no `content_ltks` | several fail with `missing_dense_vector` today, results ignored. **Register candidates** (:403, :1897, :3745, :4752) |
| `wiki_incremental.py:2293` | wiki pages | (c) | text in `md_with_weight`, no `content_with_weight` | **Rule gap, recorded:** not a chunk row, so an empty LLM page with a vector from its summary/title is not seen by the guard. Out of PB-3's predicate (chunk rows); reported |
| `wiki.py:824, 1074, 1085, 1736, 2643` | MAP resume, map state, marker, reduce result, plan | (c) | no `content_ltks` | fail today (RC-b for :1085; the others are new **register candidates**) |
| `wiki.py:3753` | wiki page draft | (b) | `json.dumps(page)` :3699 | without an embedder not a chunk row (fails today) |
| `dataset_wiki_generator.py:632, 864` | mode meta; wiki entity/relation graph | (c) | no content / no vector ("BM25-only") | fail today, ignored. **Register candidates** |
| `dataset_skill_generator.py:648` | skill rows | (c) | `md_with_weight`/`skill_with_weight` only | fail today, ignored. **Register candidate** |
| `api/apps/services/dataset_api_service.py:3825, 3836` | skill rows re-inserted | (c) | no content, no vector | fail today; the API reports success. **Register candidate** |
| `api/db/services/file_commit_service.py:124` | wiki ES storage row | (c) | `WIKI_CONTENT_STORAGE = "minio"` (:56) | unreachable; RC-b |
| `api/db/services/doc_metadata_service.py:469, 615` | document metadata | (c) | metadata index | unchanged |
| `rag/benchmark.py:117-206` | benchmark passages | (a) | `encode([d["content_with_weight"]])` :71-80, no guard | left unchanged (operator: only if reachable and needed): a CLI tool (`argparse`, `__main__` at :266), imported by nothing at runtime (the only reference is a smoke test listing entrypoints) |

Spot checks of the delegated rows (by the main agent): `structure.py:983`, `graphrag/utils.py:456/:509`,
`visual_graph.py:1314/:1396`, `dataset_nav.py:467`, `wiki.py:707/:1712/:2621/:3699`, `wiki_incremental.py:2242-2264`,
the mother-chunk whitelist at `chunk_service.py:397`.

### Construction kinds pinned for class (b)

- `json.dumps(...)` of any value (dict, list, string) is non-empty and keeps text after `strip_markup` (even `"{}"`,
  `"\"\""`, or a dict whose values are only markup). Pin: `test_prodbug_index_writers.ClassBTests`.
- A string built from `strip_markup(...).strip()` parts and skipped when empty (`_join_member_ocr`). Pin: same class.

### Dataflow writers (Codex review #2; operator decision 2026-10-16: partitioned)

Partitioned by the store's own vector rule applied to the chunk as it will be stored: `embedding_utils.dataflow_chunk_takes_vectors` is false only for a chunk that will be a chunk row (`is_chunk_row`: string `content_with_weight` and `content_ltks`, where processing tokenizes a `summary` into `content_ltks`) without evidence text (`row_has_evidence_text`), over `dataflow_stored_view` (`dataflow_chunk_content`, `dataflow_chunk_questions`, which both executors' dataflow processing now store from). A row that will not be a chunk row (no `content_ltks`: full_text-skipped or embedding-only Tokenizer output, empty-text rows without a summary, json rows with empty text) is encoded by the two executors as before (final review #1). Exception, pre-existing in the fork (review of 9d6d8696f #1, register RC-13): the flow tokenizer still skips a row whose text field is empty or table tags only, and the executors' all-or-nothing vector fill does not cover it, so such a row can still fail its batch with `missing_dense_vector`; the legacy path raises TypeError on a row with no text, questions or summary (#2). Not fixed here (three fix-verify cycles; operator decision pending). One function for all three writers; the legacy embedding is the shared `embed_dataflow_chunks`. Pins B15 (incl. rows without `content_ltks` through insert, and the legacy path at runtime); mutants M42-M45, M48, M48b.

| site (d4bb03af3 lines) | rows | class | evidence | reach |
|---|---|---|---|---|
| `rag/svr/task_executor_refactor/dataflow_service.py:258-305` (`_embed_chunks`, texts from `EmbeddingUtils.prepare_texts_for_dataflow_embedding`, `embedding_utils.py:90-109`) and the attach at :157 | dataflow output chunks | (a), partitioned | `questions`/`summary`/`text`/`content_with_weight` were encoded with no evidence-text partition; a whitespace- or markup-only chunk with a string `content_ltks` and a vector would have failed its batch with `unexpected_text_vector` | not reached in the lab, see below |
| `rag/svr/task_executor.py:2296-2320` (legacy dataflow embedding) | dataflow output chunks | (a), partitioned | the same: `batch_encode` over every text, sparse over every text; its stored content now comes from `dataflow_chunk_content` (final review #2): a chunk without `text` stores its summary or questions (it raised KeyError); a chunk with `text == ""` and a summary stores the summary (it stored `""`); non-string text is stored as `str()` (it was stored raw) | not reached in the lab |
| `rag/flow/tokenizer/tokenizer.py:74-91` (flow tokenizer) | dataflow output chunks | (a), partitioned | skipped blank text but cleaned only table tags, so a `<br>`- or entity-only text was embedded; now also skips a chunk without evidence text as stored | not reached in the lab |

Reach in the lab: none through the Python sidecar.
- Go refuses a custom (canvas) pipeline for every fork-profile document before any work: `refuseCustomPipeline` (`internal/ingestion/forkrun/admit.go:142-150`), called in admission (:251) and in the runner (`internal/ingestion/forkrun/runner.go:206`); `runForkDocument` (`internal/ingestion/service/fork_document.go:199-204`).
- The sidecar runs only `ChunkService.build_chunks` (canonical mode, `canonical_bootstrap.py:288-377`) and the index-mode order `embed_chunks` → `create_idx` → `insert_chunks` (`CANONICAL.md` "Index mode", `canonical_index.py`), never `run_dataflow`. Its admission table (`CANONICAL.md` "Admission") admits only `naive`/`general` with DeepDOC/Docling on PDF.
- A non-fork dataset's pipeline is the Go pipeline, which skips blank text (F10, `internal/ingestion/component/tokenizer.go:470-475`).

So these sites were a production-parity defect of the same class as the legacy TOC (#1), not a lab break.

### Sites outside the Q10 file list (O10; operator decision 2026-10-16)

| file | line | decision |
|---|---|---|
| `rag/advanced_rag/knowlege_compile/raptor.py` | 385-405 (`_summarize_texts`) | lab_change: a summary without evidence text is not embedded and writes no row. `_summarize_texts` is also the skill generator's summarizer (`dataset_skill_generator.py:206`, `:545`): an empty or markup-only reply there now drops the skill node (both callers handle None; final review #4) |
| `rag/svr/task_executor_refactor/raptor_service.py` | 312-318 (`_load_doc_chunks`) | lab_change: `raptor_source_rows`, the one input rule of both executors |
| `rag/svr/task_executor_refactor/raptor_service.py` | 455-468, 590-607 | unchanged: covered by the partition in `raptor.py` |
| `rag/benchmark.py` | 71-80 | unchanged: not reachable (CLI tool) |

### Lab task-table identity query (N10, step D)

`SELECT MAX(update_time) FROM task;` on the lab MySQL (`ragflow-go-stack-mysql-go-1`), read-only.
