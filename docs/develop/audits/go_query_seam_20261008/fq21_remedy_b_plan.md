# F-Q-21 / PB-3 remedy B: no text similarity vectors for rows without evidence text (index time). Plan v3, 2026-10-15

Status: plan only. Nothing is implemented. Production (`/home/jo/rf/ragflow_p1`) is read-only and is not changed here.
- **Decision.** Operator, 2026-10-15 (`production_bug_register.md:115-122`): replace the query-time clause (c1c88e247) with an index-time rule decided from `chunk_embedding_text` alone.
- **Inputs:**
  - v1 review `review_fq21b_plan.md`;
  - v2 review `review_fq21b_plan_v2.md` (Q8 and section 3 REWORK; step M SHIP WITH FIXES);
  - operator answers O1, O3, O5 and O7.
- **v2** was committed as 995aba586. **Change log:** section 8.

## 0. Summary

- **Single source.** `chunk_embedding_text` returns `""` instead of `"None"` when nothing is left. `has_evidence_text(...) = bool(chunk_embedding_text(...))`. Blank question strings are dropped before the choice between questions and content (working decision, N7).
- **Writers.** The duplicate rule in `EmbeddingUtils` (the live index path) is deleted. Every writer of text vectors partitions its rows by `has_evidence_text` or is shown unreachable (Q1, C0 audit).
- **What a chunk row without evidence text carries.** No `dense`, no `sparse`, no `text_lexical` (`vector: {}`). Its payload is untouched, and it keeps the lexical generation marker.
- **Admission.** `_make_point` admits such a point only when the row is a tokenized chunk (`content_with_weight` and `content_ltks` both strings). `missing_dense_vector` stays for everything else. The reverse guard `unexpected_text_vector` is added. The Go gateway adds a shape check: all three vectors or none.
- **Isolation.** The lab app containers bind-mount this working tree's `vision_sidecar`, so vendored edits go live at the next worker start (N1). All code is therefore written in a separate git worktree. The main tree changes only at step B, after the migration, when the app containers are recreated.
- **Migration.** A scoped Go admin runner (`points/vectors/delete`) works from a selection file. A snapshot is copied out first, with a mandatory restore drill.
- **Step M runs first.** It has an approximate latency run, an exact correctness run, IDF probes after an observed sparse-index rebuild, a separate `{}` upsert probe, the delete-body check, and memory and identity checks.
- **Gate (b).** It gates only `text_dense` leaves (`STAGE_GATES`). Production receives `must_not has_id [selection ids]` inside each text_dense leaf's filter, added by the read-only proxy after request keying. `text_sparse` stays drift. No new outcome string.

## 1. Facts (file:line, unless marked otherwise)

Python paths are under `vision_sidecar/vendor/`. "Measured" means a read-only query on lab qdrant-go (172.20.0.2:6333) on 2026-10-15.

### 1.1 The rule and the embedding paths

- **F1.** `chunk_embedding_text` (`common/string_utils.py:134-145`): `"\n".join(questions or []) or content` (:139), label first, `strip_markup`, `"None"` when blank.
  - A list of blank questions (e.g. `["", ""]`) joins to `"\n"`. That is truthy, so the content is ignored and the row embeds as `"None"` today (v2 review N7).
  - `chunk_api.update_chunk` already drops blank questions (`chunk_api.py:1347`). Lab count of such rows: 0 (`question_kwd` is absent everywhere, fix plan :78-101).
- **F2.** The live path is `TE_RUN_MODE="0"` (`rag/svr/task_executor.py:3269-3282`; sidecar index mode `CANONICAL.md:57-58`).
  - It runs `EmbeddingService.embed_chunks` (`rag/svr/task_executor_refactor/embedding_service.py:61-118`), which calls `EmbeddingUtils.prepare_texts_for_embedding` (:81).
  - That function duplicates the rule (`embedding_utils.py:50-87, 211-242`), including `CONTENT_PLACEHOLDER_FOR_WHITESPACE = "None"`.
  - The upstream tests pin `"None"` (`vendor/test/unit_test/rag/svr/task_executor_refactor/test_embedding_utils.py:321-344`).
  - The legacy `embedding()` is at `task_executor.py:2113-2193`.
- **F3.** `sparse_source_text` builds `build_sparse_text(docnm_kwd, chunk_embedding_text(...))` (`rag/utils/sparse_vector.py:149-158`).
  - `EmbeddingUtils.attach_sparse_vectors` (`embedding_utils.py:165-183`) is used by `embed_chunks`, the TOC row (`task_handler.py:1341`), `dataflow_service.py:157` and rechunk (`chunk_post_processor.py:911`).
- **F4.** Chunk routes:
  - helpers at `api/apps/restful_apis/chunk_api.py:82-113`;
  - `add_chunk` encodes at :1216-1220; `update_chunk` at :1386-1390;
  - `is_content_empty` rejects empty or whitespace content (:1161, :1333); markup-only content passes;
  - `update_chunk` without `content` keeps the stored content (:1335-1336).
- **F5.** Sparse migration: `_reencode_batch` deletes the vector when the re-encoding is empty (`rag/utils/text_sparse_migration.py:157-174`). `verify` (:120-155) skips points without a sparse vector unless `recreate_missing`.
- **F6.** Lexical backfill: `_backfill_point` writes `text_lexical` whenever the vector has indices, and always stamps the marker (`rag/utils/text_lexical_migration.py:555-578`). Title fields carry weight (`text_lexical.py:27-35`).
- **F7.** Dense writers that do not go through `chunk_embedding_text`:
  - `doc_upload_and_parse` (`api/db/services/document_service.py:2300-2365`; the insert result at :2363 is ignored);
  - rechunk (`chunk_post_processor.py:880-920`);
  - legacy dataflow (`task_executor.py:2290`) and `prepare_texts_for_dataflow_embedding` (`embedding_utils.py:90-109`; `dataflow_service.py:276`);
  - the flow tokenizer, which already skips blank text (`rag/flow/tokenizer/tokenizer.py:74-91`);
  - visual graph (`rag/visual_graph.py:1635-1659`); GraphRAG (`rag/graphrag/utils.py:476,529`);
  - heading prefix (`artifact_enrichment.py:859-860, 866-955`; `_MARKUP_RE` :250, `_clean` :308);
  - RAPTOR summaries (`raptor_service.py:455-468, 590-607`).
- **F8. Insert call sites in the text store:**
  - `chunk_service.py:441`; `task_executor.py:1583, 2779, 2792`;
  - `dataset_structure_merger.py:175, 266, 314`; `chunk_post_processor.py:915`; `artifact_enrichment.py:939, 1591, 1757`;
  - `raptor_service.py:815`; `dataset_wiki_generator.py:632, 864`; `dataset_skill_generator.py:648`;
  - `rag/graphrag/general/index.py:1853`; `rag/graphrag/utils.py:112`; `rag/visual_graph.py:2228, 2703`;
  - `knowlege_compile/structure.py:2130, 2216, 2220, 2229, 2653, 2712, 2802, 2877`; `_common.py:320`; `dataset_nav.py:359`;
  - `wiki_incremental.py:403, 571, 1897, 2293, 3725, 3745, 4752`; `wiki.py:824, 1074, 1085, 1736, 2643, 3753`;
  - `dataset_api_service.py:3825, 3836`; `chunk_api.py:1221`; `file_commit_service.py:124`; `document_service.py:2363`; `doc_metadata_service.py:469, 615` (metadata index).
- **F9. Vector-less meta rows.** They fail on Qdrant today with `missing_dense_vector` (`qdrant_conn.py:957`, error list at :1631-1632):
  - `kg_build_meta` (`dataset_structure_merger.py:295-314`); deletion meta (:255-266); `dataset_graph` meta (`knowlege_compile/structure.py:2785-2802`);
  - wiki map-state marker (content `"{}"`, `wiki.py:1076-1085`); wiki ES storage row (`file_commit_service.py:105-125`).
  - None of them carry `content_ltks`.
  - Lab data: 0 points with empty `content_ltks` or `content_with_weight` keys. Production: 8 points without `content_ltks`, all GraphRAG checkpoints (v2 review §1 #1).
- **F10. No Go port on the Qdrant path.**
  - Go `AddChunk` (`internal/service/chunk/chunk.go:1492-1498`), but `InsertChunks` is unsupported (`internal/engine/qdrant/docengine.go:83-85`).
  - `UpdateChunks` takes only `available_int` and `pagerank_fea` patches (`docengine.go:520-561`).
  - The Go pipeline skips blank text (`internal/ingestion/component/tokenizer.go:470-475`).

### 1.2 Vectors and query legs

- **F11.** Text collection `ragflow_18ae692a25c011f0b40b0242ac140007` (measured):
  - `dense` 2048 cosine, not on_disk; `sparse` and `text_lexical` with `modifier: idf`;
  - 375,306 points; `has_vector` dense = sparse = text_lexical = 375,306;
  - `deleted_threshold` 0.2, `vacuum_min_vector_number` 1000; 4.1 GB on disk.
  - Production text collection: 541,890 points (v2 review N2).
- **F12.** On 3 sampled predicate rows (measured): `content_ltks ""`, `title_tks` present, title-only `text_lexical` (5-7 dimensions) and `sparse` (7-9 dimensions), identical within a document.
- **F13. Query legs.**
  - Hybrid dense + `sparse` with RRF (`rag/nlp/search.py:1540-1548`; `qdrant_conn.py:659-697`).
  - Keyword-only `text_lexical` (`search.py:1500-1515`).
  - No full-text leg on `content_with_weight` (`qdrant_conn.py:1554-1574`).
  - The clause applies whenever `dense_expr` or `sparse_expr` is set (:1445-1448).
- **F14.** The lexical migration counts markers, not vectors (`text_lexical_migration.py:496-531, 558-564`).
- **F15. Qdrant IDF**, per Codex reading upstream source at the running commit 74f3e85b; the verifier did not re-read it:
  - N = the inverted index's vector count; df = posting length;
  - a vector delete only marks storage;
  - a sparse-index rebuild excludes deleted vectors.
  - So IDF effects of the delete are visible only after a rebuild. 5,009/375,306 deletes are below `deleted_threshold`, so the optimizer will not rebuild on its own.

### 1.3 Write path

- **F16. `_make_point`** (`qdrant_conn.py:916-965`):
  - vision branch at :928-940; checkpoint zero dense (:944-955);
  - otherwise `missing_dense_vector` (:957);
  - empty sparse written when none (:344-361, :961);
  - `text_lexical` plus marker (:962-964).
  - `insert()` sets `include_text_lexical=False` when the collection does not exist (:1614-1622). A failing row fails the whole batch (:1627-1632).
- **F17. `update()`:**
  - fabricates `dense_vector or self._metadata_vector()` (:1775);
  - takes the payload-only branch (:1762-1764);
  - holds `old_payload` and the merged `payload` (:1719-1761).
- **F18. Go index gateway.**
  - `StrictObject` checks keys only (`internal/ingestion/forkindex/strict.go:189-210`).
  - `checkUpsert` does not inspect `vector` (`gateway.go:699-754`).
  - `countBlankText`/`BlankTextRows` (:756-823) are used only by `gateway_test.go:612-635`.
  - No vector-delete route (:458-474).
- **F19. TOC.**
  - Deep copy of `docs[-1]` (`task_handler.py:1329-1342`).
  - The Go digest drops only `sparse` and matches any admitted canonical row (`internal/ingestion/forkindex/toc.go:140-169, 418-467`).
  - TOC rows: lab 0; production 1, outside the imported datasets (main session, measured).
- **F20. Go Qdrant client.**
  - `DeleteSparseVectorsByDataset` sends `"vectors"` (`internal/engine/qdrant/storage.go:389-409`).
  - The qdrant-client schema field is `vector`, `extra="forbid"` (`qdrant_client/http/models/models.py:504-512`, host venv; the lab image's client version is not verified).
  - The integration run on qdrant-go 1.19 passed "sparse cleanup" (`conformance_integration_test.go:231-238`; `docs/develop/audits/go_migration_2026-10-01.md`, 07:22 UTC).
  - `GetChunk` tolerates a missing dense (`docengine.go:499-515`).

### 1.4 Readers of vectors

- **F21.** `fetch_chunk_vectors` gives a zero vector when the vector is missing or of the wrong size (`search.py:1773-1809`).
- **F22. Placeholder vectors.**
  - `retrieval_by_toc` (`search.py:2882, 2894-2914`) and `retrieval_by_children` (`search.py:2943-2976`) start `vector_size = 1024` and give chunks without a `_vec` a `[0.0]*vector_size` placeholder.
  - The dialog takes `dim` from the first non-empty vector (`api/db/services/dialog_service.py:233-264`). A placeholder can set `dim=1024` and zero every hydrated 2048-dim vector.
- **F23.** RAPTOR skips rows without vectors with the warning "Consider re-parsing" (`task_executor.py:2633-2642, 2695-2704`; `raptor_service.py:312-318`). `load_chunks_with_vec` skips empty text (`chunk_post_processor.py:719-722`).
- **F24.** Citation text of vision-hydrated chunks comes from `vision_expansion` and markers (`query.py:177-181`; `reference_payload.py:167-175`; per review, not re-read).

### 1.5 Data, clause, harness and lab runtime

- **F25. Counts** (fix plan `q1e3_prodbug_fix_plan.md:78-101`):
  - lab 5,009 rows embed as `"None"` (5,008 matched by the clause, plus 1 markup-only row `330c12bd-…`);
  - per dataset: music 722 / TCM 4,084 / Psychology 203;
  - production 5,424.
  - Storage UUIDs are shared between lab and production (3-id sample, v2 review N3).
- **F26. The clause lives in:**
  - `qdrant_conn.py`: :53, :56-105, :521-523, :616-619, :1445-1448, :1633, :1649-1687;
  - Go: `internal/forkquery/shapes.go:216-242, 455-495`; `gateway_test.go:589-621, 702-750`; `recorded_requests.json` (50 clauses);
  - fixtures `fq21_unembedded_clause.json`, `fq21_none_unmatched_baseline.json`;
  - `test_prodbug_empty_content.py`, `test_canonical_query.py:47-52`, `test_q1e3.py:833`, `test_q1e3_prodbug.py`;
  - mutation scripts `q1e2_mutation_check.py:37`, `q1e2b_mutation_check.py:31, 493`, `q1e3_mutation_check.py:27, 259`, `q1e3_prodbug_mutation_check.py:35-37`;
  - harness `q1e_prodbug.py`, `q1e_driver.py`, `q1e_data_gates.py`.
- **F27. Latency** (`q1e3/r20261014t201529/fq21_clause_latency_ab.json`): tcm-q7-r0 about 3.95 s with the clause vs 1.69 s without (approximate search).
- **F28. Gate (b) scope.**
  - `STAGE_GATES`: `text_dense` → "b"; `text_sparse` → "drift" (`q1e_driver.py:2105-2108`).
  - Hybrid extraction stages the prefetch leaves only, not the RRF result (:2156-2163). Standalone text queries are `text_single[...]` and unclassified (:2165). They go to exact drift, not gated (:3480-3487).
  - Run r20261015t082728 `compare/gate_b.json` has 82 text_dense rows and no text_sparse rows.
  - P3 runs `"exact": True` (:2300-2309).
  - The read-only proxy keys a request on its untouched body, then applies the exact transform (`q1e_qdrant_proxy.py:16, 71-90`). `stage_request_key` keys the untouched stage body (`q1e_driver.py:3113-3115`).
  - `gate_counts`/`EXERCISED_OUTCOMES` (:3296-3309) and `full_matrix_verdict` (:3863-3870) know only the existing outcomes.
- **F29. Lab runtime reads this working tree.**
  - The app containers `ragflow-go-app-{api,ingestor,admin}-1` bind-mount `/home/jo/rf/ragflow_go/vision_sidecar` at `/sidecar` (`docker/compose.go-app.yml:33`).
  - Workers are spawned as `/lab-python/bin/python -B /sidecar/canonical_*.py` (`cmd/fork_admission_test.go:44-49`).
  - `lab_imports.activate` verifies the vendor bytes against `manifest.json` (`lab_imports.py:36-58`; `vendor_tool.py:148-169`, "Byte drift" at :163).
  - So an unrecorded vendor edit makes new workers fail, and a recorded edit goes live at the next worker spawn.
- **F30. Test tooling follows its own location.**
  - `docker/go-lab-test.sh:6` sets `REPO=$(cd "$(dirname "$0")/.." && pwd)` and mounts `$REPO` at `/src` read-only, with shared caches under `$GO_LAB_BUILD` (default `/home/jo/rf/ragflow-go-lab/build`). The WordNet unzip needs `$REPO/.runtime/...` only when `$B/wordnet` is not yet unpacked.
  - `q1e3_prodbug_mutation_check.py:26-27` derives `SIDECAR` and `REPO` from its own path and mounts `{s}:/sidecar:ro` in a throwaway `docker run` (:351-352).
- **F31. Resources.**
  - qdrant-go memory limit 12 GiB, 264 MiB in use; host about 13 GB available (v2 review N9).
  - Snapshots go to `/qdrant/snapshots` in the container overlay (`docker inspect`); 515 GB free on disk.
  - No `fq21b_*` collections exist.
  - Recovering into an existing name overwrites it, so check for absence first.
- **F32.** Provenance: `test_vendor.py:47` pins the `lab_change` set; the rebase prompt lists it at `go_lab_rebase_prompt.md:57-70`.

## 2. Design decisions

### Q1. Predicate, single source, and every writer

- **The function** (C1).
  - `qs = [q for q in (questions or []) if str(q).strip()]`, then `text = "\n".join(qs) or (content or "")`, label first, `strip_markup`; return `text` if `text.strip()` else `""`.
  - Add `has_evidence_text(questions, content, artifact_label=None) -> bool`.
  - **Working decision (N7):** blank questions are dropped. This changes production behaviour for rows whose questions are all blank: they used to embed as `"None"` despite real content and now embed their content. Lab count 0. Pin B1.
- **Writers:**

| writer | action |
|---|---|
| `EmbeddingUtils.prepare_texts_for_embedding` | Becomes `chunk_embedding_text` per doc. Delete `_extract_content`, `_normalize_table_html`, `_handle_whitespace` and the placeholder. Update the upstream test (O7). |
| `EmbeddingService.embed_chunks` / legacy `embedding()` | Encode only rows with evidence text. The title is encoded once. `vector_size` comes from the title vector when no row has text. |
| `attach_sparse_vectors`, `sparse_source_text` | `""` when the embedding text is `""` (never title-only). Attach only for non-empty input. |
| `chunk_api` add and update | No encode and no vector keys when the text is `""`. Token count 0. |
| `doc_upload_and_parse`, rechunk | Partition by `has_evidence_text` before `encode`. |
| heading prefix | Target selection adds `has_evidence_text`. |
| `TextSparseSpaceMigrator` | An empty `sparse_source_text` is emptied (delete). `verify` expects none. No recreate. |
| `TextLexicalMigrator._backfill_point` | A chunk row without evidence text: no vector write, marker stamped. |
| dataflow paths | Out of lab scope (working decision O6). |
| other F8 sites | **C0 audit.** Each site is classed (a) partition, (b) content non-empty by construction (pin), or (c) content-less meta (unchanged). Done so far: (a) chunking, chunk_api, upload, rechunk, heading prefix; (b) visual graph JSON meta, GraphRAG entity/relation rows, RAPTOR (an empty summary is partitioned); (c) the F9 rows. Rest: not verified; classified in C0. |
| Go | No port (F10). |

- **Reverse guard.** `unexpected_text_vector` fails the whole batch (F16). C0 must leave no reachable writer that embeds a row without evidence text. Batch pins check this.

### Q2. Named vectors kept

- None (working decision O4, F12 and F13). The payload is unchanged and the marker is kept (F14).

### Q3. Write path and the gateway

- **`_make_point`, text branch** (after the checkpoint branch). `chunk_row = isinstance(content_with_weight, str) and isinstance(content_ltks, str)`.
  - Every in-scope chunk writer sets `content_ltks` as a string:
    - `tokenize` (`rag/nlp/__init__.py:433`), which yields `""` for markup-only rows;
    - rechunk (`chunk_post_processor.py:864-880`);
    - upload (`document_service.py:293, 2343`);
    - chunk_api (:1177, :1338);
    - heading prefix (`artifact_enrichment.py:946-949`);
    - TOC (deep copy);
    - RAPTOR (`raptor_service.py:462, 598`)
    (v2 review §3).
  - `chunk_row` and no evidence text: the row must carry no dense or sparse, else raise `unexpected_text_vector`. Write `vector = {}`, plus the marker when `include_text_lexical`.
  - Otherwise, without dense: `missing_dense_vector`, unchanged.
- **Go gateway** (new strictness). A canonical text point's `vector` is either exactly `{dense, sparse, text_lexical}` (valid shapes) or `{}` with the marker. Anything else is refused.
  - Precondition: `text_lexical` is always present, because index mode runs `create_idx` before `insert` (`CANONICAL.md:58`; `qdrant_conn.py:1620-1622`). Go refuses an insert with `include_text_lexical=False`, which the fork also does.
- **Counting.** Replace the blank counting (:203-206, :752, :756-823) with one log line per attempt. No public accessor.
- **Signal:** shape only (working decision O2).
- **TOC forward rule** (O5). Exercised only when `toc_extraction` runs; no TOC migration.
  - When `docs[-1]` has no dense, the TOC deep-copies the last row with text vectors. The Go digest is unchanged (`toc.go:140-169, 465-467`).
  - With no such row, no TOC is written and that is logged.

### Q4. Update path

- **Scope (N11).** The rules below apply only when `chunk_row` holds on the merged payload. For other rows `update()` keeps today's behaviour, minus the `_metadata_vector()` fabrication in text collections. Without a dense vector it fails with `missing_dense_vector`.
- **For chunk rows**, evaluate `has_evidence_text` on `old_payload` and on the merged payload. A flip takes the vector branch.
  - Merged row without evidence text: `vector = {}` plus the marker. A patch carrying vectors returns False with `unexpected_text_vector`.
  - Merged row with evidence text: dense from the patch, else the stored one, else `missing_dense_vector`.
- **Logging.** Replace `_log_cleared_content`/`_log_blank_text_rows` with one INFO line counting rows written without vectors and the transitions.
- **Step M checks this.** M4(d) verifies that an upsert with `{}` removes the existing vectors. If not, `update()` deletes the three names with `delete_vectors` after a payload overwrite, and that is re-tested.
- **Lab reach:** none (F10). These are production and parity changes.

- **N11 addendum (2026-10-16, review of fq21b-py #3).** For a non-chunk row, `update()` keeps today's behaviour with
  two exceptions: it never fabricates `_metadata_vector()` in a text collection, and a vector rewrite of any text row
  (chunk row or not) whose sparse vector is absent writes an empty `sparse` vector, the shape `_make_point` writes on
  insert. Retrieval-neutral; required because the Go index gateway admits a text point only with all three vectors or
  none. Pinned by B6 (chunk and non-chunk cases) and mutant M14d.

### Q5. Removing the clause (in the worktree; reaches the lab only at step B)

- **`qdrant_conn.py`:** remove F26's ranges. Diff `search()` against the fork blob (`fork_sha256` dcaba513…).
- **Go:** remove the shapes.go parts and the clause tests. Pin G1. Re-record `recorded_requests.json` from the worker after B (O8); the diff against `c1c88e247^` must be exactly the 50 clauses.
- **Python:**
  - delete `test_prodbug_empty_content.py` (replaced by section 4 pins), `test_canonical_query.py:47-52`, the `fq21=` argument at `test_q1e3.py:833`, both fixtures and their `FILES` entries;
  - rewrite the fq21 parts of `test_q1e3_prodbug.py` and `q1e3_prodbug_mutation_check.py` (:35-37 included);
  - no changes to `q1_fake_gateway.py` or the goldens.
- **Manifest:** the reason of `qdrant_conn.py`'s `lab_change` changes.

### Q6. Migration, backup and regeneration

- **Route.** `Client.DeleteTextSimilarityVectors(ctx, collection, refs)`:
  - text collections only;
  - batches of up to 256: `POST /collections/<c>/points/vectors/delete?wait=true` with `{"filter": scopedFilter(kb_id, doc_id, has_id[...]), "vector": [...three names]}`; the key is the one M4(a) records;
  - run by a manual-tag Go runner in the labdata pattern, built from the worktree.
- **Selection** (Python `-I`, the worktree's `string_utils.py`): chunk rows with no evidence text.
  - File `fq21b_selection.json`: `{collection, generated_at, predicate_source {path, sha256}, rows [{kb_id, doc_id, id, storage_id, evidence_sha256}], sha256}`.
  - `evidence_sha256` covers `[question_kwd, content_with_weight, artifact_label, content_ltks]`.
- **Runner:**
  - builds refs from the selection;
  - `retrieveScoped` per batch, refusing a missing point or a digest mismatch;
  - journals; `--dry-run` writes nothing.
- **Backup** (mandatory):
  - app containers stopped;
  - snapshot, copied out to `/home/jo/rf/ragflow-go-lab/backups/fq21b/<run>/` with sha256 and size; plus the SQL text-lexical state row.
- **Restore drill** (mandatory, before apply):
  - only when no scratch or probe collection exists (memory, N9);
  - recover into `fq21b_restore_<run>`;
  - compare counts, `has_vector` counts, and the three vectors of 50 selected ids byte for byte;
  - drop it.
- **Identity check before reusing the M snapshot (N10).** M0 records:
  - `points_count`;
  - a payload digest of the selection rows (the selection file's sha256);
  - the latest lab ingest time: `max(update_time)` of the lab task table (lab SQL, read-only; exact query in C0);
  - the snapshot's sha256.

  At D, all of them are re-read. The snapshot is reused only if:
  - `points_count` is equal;
  - a re-run selection has an equal sha256;
  - there is no task update after M0;
  - the copied file's sha256 matches.

  Otherwise a new snapshot is taken.
- **Idempotence.** The selection is a pure function of the payload. Re-deletes are checked in M4(b). Pre-filter with `has_vector` if needed.
- **Expected counts:** TCM 4,084, music 722, Psychology 203 (5,009); 0 elsewhere (counted anyway).
- **Verification:**
  - `has_id(selection) AND has_vector X` = 0 for each name;
  - `must_not has_vector dense` = the count;
  - total unchanged;
  - a full scan finds no chunk row with evidence text but without dense;
  - after the optimizer is green, record segments and `indexed_vectors_count`.
- **Regeneration (O1):**
  - **exactly** from the snapshot (recover, or `PUT /points/vectors` per id);
  - **recomputed from the untouched payload:** `text_lexical` and model `sparse` exactly (deterministic hashes; the old rule `build_sparse_text(docnm_kwd, "None")`);
  - `dense` needs the lab embedding server and the old rule from the fork blob: one title plus one `"None"` encode per affected document (tens). Bit-identity depends on the server (not verified).

### Q7. Step M (after C1 in the worktree; nothing in the main tree changes)

**M0. Preconditions.**
- Disk: abort below 50 GB free.
- Memory (N9): `docker stats qdrant-go` and `free`. Proceed only if qdrant-go usage plus 2 × 3.5 GB stays below 10 GiB of the 12 GiB limit and the host has at least 8 GB available. Never hold two extra collections at once.
- No `fq21b_*` collection exists.
- Record the N10 identity values.
- Snapshot, copy out, recover into `fq21b_scratch_<run>`; wait for green.

**M1. Bodies.**
- From `.runtime/q1e/stores/LFIX.r20261014t201529/{tcm-q7-r0,tcm-q1-r0,tcm-q8-r0}.json` (read from the main tree, read-only): text `points/query` entries with the clause, and their `fq21_normalise` form.
- Probes:
  - dense-only S14;
  - keyword-only `text_lexical`;
  - a sparse probe whose tokens occur in no selected row (checked against the selection's sparse and lexical indices);
  - a sparse probe on a title term of an affected document.

**M2. Approximate latency run** (as P1). Five alternating sends with and without the clause, on scratch before the delete and on the original collection.

**M3. Exact run before the delete** (as P3, `exact: true` on every prefetch), on scratch:
- with the clause;
- without the clause plus `must_not has_id [selection]` inside each dense leaf's filter.

**M4. Delete checks:**
- **(a) Delete body (#8).** Delete the selection with `"vector": [...]`; try `"vectors"` on one id; record which keys 1.19.0 accepts. A refused `"vectors"` is a lab Go defect candidate in `DeleteSparseVectorsByDataset`.
- **(b) Idempotence:** repeat one batch.
- **(c) Reads:** a by-id read with `with_vector: ["dense"]` and a scroll with `with_vector: true` return the point without vectors and without error.

**M5. After the delete, in two separately reported states.**
- **Tombstoned** (right after the delete; the optimizer has no reason to rebuild, F15):
  - exact dense-only leaves equal M3's has_id version (ids and scores);
  - approximate latency and id overlap.
- **Rebuilt (D5).**
  - Force a rebuild on the scratch collection only: `PATCH /collections/fq21b_scratch_<run>` with `optimizers_config {deleted_threshold: 0.001, vacuum_min_vector_number: 100}`. Observe the rebuild through collection info (`optimizer_status`, `segments_count`, `indexed_vectors_count` changing) until it is green again.
  - Whether Qdrant 1.19's vacuum counts deleted *vectors* (not only points) is not verified. If no rebuild is observed, build a fresh comparison collection instead: same config, created empty, filled by scroll from the original with the selection written as `{}`. Do this only after scratch is dropped (memory).
  - Then repeat the exact and approximate sends, and the IDF probes. The no-shared-term probe tells whether N changed; the shared-term probe gives the size of the df effect.
- **Evidence use.** The IDF results are evidence for the production fix and for explaining `text_sparse` drift. They are **not** gate input (Q8).
- **Acceptance** (thresholds = O9):
  - approximate latency at or below the no-clause baseline within noise;
  - no selected id in any answer;
  - exact dense-only leaves equal.

**M4(d). Upsert-`{}` probe (D6), after M5, in a separate collection.**
- Create `fq21b_upsertprobe_<run>` with the text collection's vector config.
- Upsert 3 points with all three vectors, then upsert one of them again with its payload and `vector: {}`.
- Check `has_vector` for each name.
- Drop the collection. No exclusion games on scratch.

**M6. Wrap-up.** Drop scratch. Write the evidence (JSON plus scripts) to `q1e3/fq21b_measure/<run>/`. The snapshot is reusable at D only under N10's criterion.

### Q8. Harness and gates

- **Gate (a):**
  - remove `fq21_normalise`/`fq21_key_map`/`fq21_rekey` (`q1e_prodbug.py:64-131`; `q1e_driver.py:2395-2410, 2876-2896, 3070, 3473`). Bodies are byte-equal to production's.
  - `downstream` attribution unchanged.
  - `downstream_fq21_s16` is renamed `downstream_pb3_s16`; condition 3 uses `has_evidence_text`.
- **Gate (b), on the leaves that are gated (F28).**
  - Only `text_dense` (the dense prefetch leaves and the dense S14 bodies, promoted by the existing extraction) is gate (b).
  - P3's read-only production proxy adds `{"has_id": [selection storage ids of the leaf's kb_ids]}` to the `must_not` of each text_dense leaf's own filter, so it applies before the leaf's limit and threshold.
    - It is added **after the request key is computed**, in the same place as the R9 exact transform (`q1e_qdrant_proxy.py:71-90`). So production's recorded key equals `stage_request_key(stage)` (`q1e_driver.py:3113-3115`), and `gate_bc` pairs as today.
    - The lab proxy is unchanged.
  - Exact equality of ids and scores is required. Exact cosine is per point, so excluding production's rows that the lab no longer indexes gives the lab state exactly (v2 review §3).
  - The selection file (sha256) is a P3 input recorded in the phase record.
  - **Precondition data gate (N3):** for all 5,009 selected rows, production has a point with the same storage id and the same payload `id`/`kb_id`/`doc_id` (read-only retrieve, batches of 256).
- **`text_sparse`** stays `exact_drift`, not gated. The RRF result and `text_single` stages stay ungated, as today. IDF differences land there and are explained by M5's evidence.
- **No new outcome string.** `unverifiable_idf` is dropped, so the v2 review's D2 (verdict wiring) is moot. The PB-3 deviation row uses the existing `asserted_deviation` (`EXERCISED_OUTCOMES`, `q1e_driver.py:3296`).
- **Deviation row `PB-3 index-time`**, per case:
  - bodies equal;
  - no lab similarity answer holds a chunk row without evidence text;
  - the count of such points in production answers;
  - the text_dense gate (b) outcomes with the has_id transform applied.
- **Data gates:**
  - per dataset and side, the count of chunk rows without evidence text (scroll plus predicate; sides equal);
  - lab: `has_id(selection) AND has_vector X` = 0 and `must_not has_vector dense` = count;
  - production: `has_vector dense` unchanged across phases;
  - the N3 storage-id check.
- **Draft ruling for `criteria_4.json`** (confirm after M):
  > "2026-10-xx operator: PB-3 is fixed in the lab at index time (remedy B, `<commit>`): chunk rows without evidence text carry no text similarity vectors; production keeps them until its fix. Gate (b) sends production each text_dense leaf with those rows (the recorded selection, sha256 `<…>`) excluded by id inside the leaf's filter, added by the read-only proxy after request keying; text_dense must be exactly equal. text_sparse stays recorded drift; its differences include the IDF effect of the removed vectors measured in step M (`<evidence path>`)."

### Q9. Where code is written and how it is tested (N1)

- **Worktree.** All of C1-C5 and H are done in a separate git worktree `W`:
  - `git worktree add /home/jo/rf/ragflow_go-fq21b -b fq21b`, outside the bind-mounted tree;
  - the main tree and the running app containers are not touched until step B.
- **Step M selection:** `python3 -I` loads `W/vision_sidecar/vendor/common/string_utils.py` by path (`importlib.util.spec_from_file_location`; the module is stdlib-only).
- **Running the tests from `W`:**
  - host and harness pins: `cd W/vision_sidecar && python3 -B -m unittest …`, and `python3 W/vision_sidecar/harness/q1e3_mutation_check.py`;
  - lab-runtime pins and mutants: `python3 W/vision_sidecar/harness/q1e3_prodbug_mutation_check.py lab`, which mounts `W/vision_sidecar` at `/sidecar:ro` in a throwaway container (F30), never the app containers;
  - Go: `bash W/docker/go-lab-test.sh <pkgs>`, where `REPO` resolves to `W` (F30). It needs `$B/wordnet` already unpacked; otherwise copy the NLTK zip path from the main tree, because `W` has no `.runtime`. Do not run it at the same time as a main-tree run, since `$B/bin` and the caches are shared;
  - G5i integration: compile the test in the builder from `W` and run it on the lab network (CONFORMANCE.md:55 pattern).
- **Full suites:** host and lab runtime, from `W`, before and after.

### Q10. Rebase, provenance and documentation

- **New `lab_change` files** (O7 accepted):
  - `common/string_utils.py`, `rag/utils/sparse_vector.py`, `rag/utils/text_sparse_migration.py`, `rag/utils/text_lexical_migration.py`;
  - `rag/svr/task_executor.py`, `task_executor_refactor/{embedding_utils.py, embedding_service.py, chunk_post_processor.py, artifact_enrichment.py, task_handler.py}`;
  - `api/db/services/document_service.py`, `api/apps/restful_apis/chunk_api.py`, `rag/nlp/search.py` (F22);
  - `vendor/test/.../test_embedding_utils.py`;
  - plus C0 sites (O10).
- **Records:** written with `record_lab_changes` in `W`. `test_vendor.py:47` gets the exact set; the oracle file count is updated.
- **Rebase prompt (:57-70):** the files, plus this invariant: "PB-3 remedy B: a tokenized chunk row whose `chunk_embedding_text` is empty carries no dense/sparse/text_lexical vector; decided only in `string_utils` (blank questions dropped); `_make_point`/`update()` enforce both directions; every vector writer partitions by `has_evidence_text`; the Go index gateway admits all three vectors or none."
- **Register PB-3** (main session):
  - remedy B as the lab fix and as the recommended production fix: code superseding 462a10720's clause, plus a scoped delete of 5,424 points after a snapshot;
  - the IDF note from M5;
  - the blank-questions behaviour change.
- **Docs:** `CANONICAL.md`, `q1e_report.md`, the fix report.

### Q11. Risks

- **R1. IDF.** Collection-wide changes after a rebuild (F15). Measured in M5. Visible only in the ungated `text_sparse` drift and the RRF results. Correct behaviour.
- **R2. Approximate dense lists differ** while vectors are tombstoned. This affects P1/P4 only; gate (b) is exact.
- **R3. Guards** as in Q3. Gap: a bug in `chunk_embedding_text` itself is caught only by B1.
- **R4. Whole-batch failure** from the reverse guard on a writer missed by C0. Callers that ignore insert errors would lose rows silently (section 7).
- **R5. TOC** forward rule only (O5). **R6. Dataflow** out of scope (O6).
- **R7. Citations.**
  - A chunk without vectors gets a zero vector (F21), so no vector similarity. It is still citable by tokens, by `vision_expansion` text, or by markers (F24). Pin B14.
  - The placeholder in both `retrieval_by_toc` and `retrieval_by_children` (F22) is fixed: `"vector": []` and no default `vector_size`. Pin B11.
- **R8. Unaffected:** metadata and vision collections, checkpoints, class (b) writers.
- **R9.** chunk_api markup-only chunks are stored without vectors.
- **R10. The imported-data write** is approved (O1). The labdata ledger gets a note with the selection sha256.
- **R11. Snapshot loss** on container recreate: it is copied out.
- **R12. `vector_size`** comes from the title vector.
- **R13. Runtime isolation (N1).** No vendor edit in the main tree before B. A stray edit causes either a worker outage ("Byte drift") or live code on unmigrated data. Guard: before D, `git status` of the main tree's `vision_sidecar/` must be clean, recorded in the D evidence.
- **R14. Memory (N9).** At most one extra collection on qdrant-go at any time.
- **R15. Blank questions (N7).** A production behaviour change for rows whose questions are all blank (lab count 0; production count not verified, counted in the data gate).

## 3. Ordered steps

- **W.** Create the worktree (Q9). The main tree stays as is, and the app containers keep running the clause.
- **C1.** In `W`: `string_utils` (blank questions dropped, `""` return, `has_evidence_text`). Pin B1, run from `W`.
- **M.** Step M (Q7). Selection uses `W`'s `string_utils` via `python3 -I`. Report to the operator, who sets O9.
- **C0.** Insert-site audit table, committed in `W`.
- **C2-C4** in `W`:
  - embedding paths and partitions; `_make_point`/`update()`; clause removal;
  - chunk_api, migrations, RAPTOR skip counting, heading-prefix target, TOC forward rule, the F22 fixes;
  - manifest records and docs.
  - Pins and mutants run from `W` (Q9).
- **C5.** In `W`: Go (forkquery removal, forkindex shape and log, `DeleteTextSimilarityVectors` and the runner). Unit, mutation and G5i from `W`.
- **H.** In `W`: harness (gate (a) cleanup, `downstream_pb3_s16`, the P3 production proxy has_id transform after keying, the PB-3 row, data gates, mutation scripts). Pins N1-N7.
- **D. Migration:**
  - stop `ragflow-go-app-*`;
  - check the main tree's `vision_sidecar/` is clean (R13);
  - N10 identity check (reuse the snapshot or take a new one); copy-out; restore drill (no other extra collection present);
  - selection from `W`; dry run; operator go-ahead; apply with the runner built from `W`; verification counts.
- **B.** Merge `fq21b` into the main branch. Rebuild the Go app binary and the lab image as the lab's build procedure requires. Recreate the app containers, which now mount the merged `vision_sidecar`. Post-deploy data gate. Re-record `recorded_requests.json` from the worker and commit it.
- **criteria_4.json** after the operator's ruling.
- **R.** Re-run the PB-3 block (fix plan §6.1 cases).

## 4. Tests and mutants

| pin | asserts | mutants it must kill |
|---|---|---|
| B0 | real HTTP capture: qdrant-client sends `"vector":{}` plus the marker | M0 |
| B1 | `""` for `""`, whitespace, markup-only, a markup-only label, and `[""]`/`["", ""]` questions with empty content; `["", ""]` questions **with real content** → the content (N7); non-blank corpus byte-equal to the old outputs; `has_evidence_text` = truthiness | M1 `"None"`; M2 no `strip_markup`; M3 no `.strip()`; M3b blank questions not dropped |
| B2 | `embed_chunks`: only texts with evidence encoded; vectors only on those rows; all-blank → title dimension; a batch with a blank row inserts | M4, M5, M6 |
| B3 | legacy `embedding()` behaves as B2 | M7 |
| B4 | `sparse_source_text` `""`; attach skipped; TOC sparse kept | M8 |
| B5 | `_make_point`: chunk row without evidence → `{}` plus marker; with evidence but no dense → `missing_dense_vector`; vectors on a row without evidence → `unexpected_text_vector`; F9 shapes and the wiki ES row → `missing_dense_vector`; checkpoint, vision and metadata unchanged | M9-M12, M12b, M12c |
| B6 | `update()` on chunk rows: blank edit → `{}`; un-blank with patch → three vectors; un-blank without patch → False; a `question_kwd`-only flip takes the vector branch; non-chunk rows: today's behaviour without fabrication (N11) | M13, M14, M14b flip logic applied to non-chunk rows |
| B7 | `search()` filters equal the fork's | M15 |
| B8 | chunk_api markup-only: no encode, no vector keys | M16 |
| B9 / B9b | sparse migration and lexical backfill rules | M17 / M17b |
| B10 | RAPTOR counts rows without evidence text separately | M18 |
| B11 | `retrieval_by_toc` **and** `retrieval_by_children` give a vector-less chunk `[]`; `dim` comes from real vectors (N8) | M19 toc placeholder back; M19b children placeholder back |
| B12 | upload and rechunk partitions; batch inserts | M20 |
| B13 | heading-prefix target uses `has_evidence_text` | M21 |
| B14 | `insert_citations` with a vision-hydrated chunk without vectors (zero vector): cited when its `vision_expansion`/token text overlaps the answer sentence, not cited without overlap, no exception (v1 #10; exact function path checked in C0) | M41 hydrated chunks dropped from the citation candidates |
| G1 | forkquery refuses the retired clause | M22 |
| G2 | forkindex: three vectors, or `{}` plus marker; refuses partial, unknown, `{}` without marker, and missing `text_lexical` | M23, M24 |
| G3 | the vector-less count is logged | M25 |
| G4 | TOC from the last row with vectors is admitted | M26 |
| G5 / G5i | `DeleteTextSimilarityVectors` scope and body; integration with the accepted key | M27-M29 |
| G6 | runner refuses a digest mismatch, a changed doc_id or a missing point; selection schema validated | M30, M31 |
| G7 | dry run writes nothing | M32 |
| N1 | gate (a): equal bodies pass; a lab clause fails | M33 |
| N2 | `downstream_pb3_s16` predicate | M34 |
| N3 | the PB-3 row fails on a lab answer holding a row without evidence text | M35 |
| N4 | data gate stops on a selection row with a vector, on unequal counts, or on a storage-id or payload mismatch with production for any of the 5,009 rows | M36; M36b storage-id check skipped |
| N5 | gate (b) text_dense with the transform: any id or score difference fails; `text_sparse` rows stay `exact_drift`, not gated | M37 allow dense difference; M37b gate text_sparse |
| N7 | the production proxy adds exactly the selection's `has_id` (the leaf's kbs) inside each text_dense leaf's own filter, **after** keying: production's recorded key equals `stage_request_key` and the lab's key; lab bodies untouched | M40 transform on the lab side; M40b transform before keying; M40c has_id at the top level instead of the leaf filter |

(N6 is dropped: there is no new outcome.)

## 5. Working decisions (operator may override)

- **O2:** shape-only gateway check.
- **O4:** drop `text_lexical`.
- **O6:** dataflow out of lab scope.
- **O8:** re-record from the worker.
- **N7:** blank questions are dropped in `chunk_embedding_text`.

## 6. Open questions for the operator

- **O9: decided (operator, 2026-10-15).** After step M run `r20261015t125812` (`q1e3/fq21b_measure/r20261015t125812/`):
  acceptance = no selected row in any answer (met: 0); exact dense equal up to exact-tie order (met; one tie swap at
  rank 801 in tcm-q1, covered by the criteria_2 tie ruling); approximate latency not worse than with the clause (met:
  10-20 % faster). The target "at the no-clause baseline" is dropped (not met: tcm-q7 3.4-3.8 s vs 1.76 s). A per-leg
  latency follow-up (operator, 2026-10-15) runs before C0. Measured IDF: tombstoned = unchanged; rebuilt = every sparse
  score shifts 2-4 %, lexical 1-3 % (collection-wide N), about 5-7 of 1,024 results change per probe.
- **Ruling:** the `criteria_4.json` text (draft in Q8), confirmed after M.
- **O10: decided (operator, 2026-10-16).** Yes: `raptor.py`, `raptor_service.py`, `dataflow_service.py` and the flow
  tokenizer become `lab_change` files and are partitioned by `has_evidence_text` (dataflow: review of fq21b-py #2 showed
  the reverse guard would otherwise fail whole production dataflow batches; the lab does not reach dataflow). The
  vendored inv-171 test pins are updated to remedy B behaviour (operator, same day).
- **Gate (b) tie membership at the limit (operator, 2026-10-17): option A.** Gate (b) passes when both sides return
  `limit` points, the last run of equal scores has equal score and equal length on both sides, only ids inside that
  last run differ, and the differing ids are recorded (extends the criteria_2 tie-order ruling; goes into
  `criteria_4.json`). RC-13 (dataflow per-row vector fill) is planned after step H (operator, same day).
  When RC-13 is fixed in the lab, its fix is documented in `production_bug_register.md` (RC-13 entry) as the
  recommended production fix (operator, 2026-10-17).
- **Wiki pages: follow-up (operator, 2026-10-16).** Wiki rows keep their text in `md_with_weight`, so `is_chunk_row`
  never applies and PB-3's rule does not reach them. Out of this change; to be planned and done as soon as easily
  possible after remedy B is merged.

## 7. Register candidates found while planning (for the main session's central register)

- **RC-a.** `_save_build_time` (`dataset_structure_merger.py:295-314`): a content-less, vector-less `kg_build_meta` row → `missing_dense_vector` on Qdrant (`qdrant_conn.py:957`, :1631-1632), with the result ignored (:314). `_load_build_time` never finds it. Production reach is not verified.
- **RC-b. Same class:**
  - deletion meta (`dataset_structure_merger.py:255-266`);
  - `dataset_graph` meta (`knowlege_compile/structure.py:2785-2802`);
  - wiki map-state marker (`wiki.py:1076-1085`);
  - wiki ES storage row (`file_commit_service.py:105-125`).
  - Reach is not verified.
- **RC-c.** `doc_upload_and_parse` ignores `insert`'s error list while crediting counts (`document_service.py:2363`).
- **RC-d.** The placeholder `vector_size = 1024` in `retrieval_by_toc` (`search.py:2882`) and `retrieval_by_children` (`search.py:2943-2976`). It can make the dialog's `dim` (`dialog_service.py:233-264`) wrong and zero the hydrated vectors. Latent before B.
- **RC-e.** Blank-only `question_kwd` makes `chunk_embedding_text` ignore real content (`string_utils.py:139`), so such rows embed as `"None"`. Fixed in the lab by C1. Production count not verified.
- **Lab only, not production:** `DeleteSparseVectorsByDataset` `"vectors"` key (F20), settled by M4(a).

## 8. Changes from v2

- **N1** (lab runtime reads the working tree): code is written in worktree `W`; the main tree changes only at B, after D; tests and mutants run from `W` (Q9; F29, F30); R13 guard; section 3 rewritten.
- **N2** (gate (b) scope): Q8 rewritten around `STAGE_GATES`. Only `text_dense` is gated, with the production has_id exclusion inside each leaf's filter. `text_sparse` stays drift. `unverifiable_idf` is dropped, so D2 is moot. Step M's IDF results become production and drift evidence. The ruling is redrafted. Pins N5 and N7 rewritten, N6 dropped.
- **N3:** the transform is added after keying (N7 asserts equal keys); storage-id equality is checked for all 5,009 rows (N4/M36b).
- **D5:** an observed sparse-index rebuild on scratch, or a fresh comparison collection; tombstoned and rebuilt states reported separately; unverified parts marked.
- **D6:** M4(d) in its own probe collection, after M5; no exclude option.
- **N7:** blank questions dropped (working decision); B1 `["", ""]` case; RC-e.
- **N8:** `retrieval_by_children` added to F22, R7 and B11.
- **N9:** memory checks in M0; at most one extra collection at a time.
- **N10:** identity record at M0 and a reuse criterion at D.
- **N11:** Q4 is limited to chunk rows.
- **v1 #10:** pin B14 for citations of vision-hydrated chunks without vectors.
