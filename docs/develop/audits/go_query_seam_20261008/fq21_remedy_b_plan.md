# F-Q-21 / PB-3 remedy B: no text similarity vectors for rows without evidence text (index time). Plan v2, 2026-10-15

Status: plan only. Nothing is implemented. Production (`/home/jo/rf/ragflow_p1`) is read-only and is not changed here.
- **Decision.** Operator, 2026-10-15 (`production_bug_register.md:115-122`): replace the query-time clause (c1c88e247) with an index-time rule decided from `chunk_embedding_text` alone.
- **v2 inputs:**
  - Codex review `review_fq21b_plan.md` (17 findings, REWORK);
  - operator answers O1, O3, O5 and O7;
  - coordinator instructions.
- **Change log:** section 8.

## 0. Summary

- **Single source.** `chunk_embedding_text` returns `""` instead of `"None"` when nothing is left. `has_evidence_text(...) = bool(chunk_embedding_text(...))`.
- **Duplicate rule removed.** The live index path (`EmbeddingService`) uses a duplicate of the rule in `EmbeddingUtils`; it is deleted. Every writer of text vectors partitions its rows by `has_evidence_text` or is shown unreachable: chunking, chunk routes, `doc_upload_and_parse`, rechunk, the heading prefix, sparse migration, lexical backfill, and the other insert sites (section 2, Q1).
- **What a chunk row without evidence text carries.** No `dense`, no `sparse`, no `text_lexical` (`vector: {}`). Its payload is untouched, and it keeps the lexical generation marker.
- **Admission is narrowed.** `_make_point` admits such a point only when the row is a tokenized chunk: `content_with_weight` and `content_ltks` both present as strings. So content-less meta rows keep failing exactly as today.
- **Guards.** `_make_point` raises `missing_dense_vector` for every other vector-less row. It raises `unexpected_text_vector` when a row without evidence text arrives with vectors. The Go index gateway adds a shape check: all three vectors or none.
- **Clause removal.** The query-time clause is removed in source, but no lab image is rebuilt or run until the migration is done (#15).
- **Migration.** Existing lab points lose their vectors through a scoped Go admin runner (`points/vectors/delete`), driven by a selection file that names each row's collection, kb, doc, id and evidence digest. A snapshot is copied out first, with a mandatory restore drill.
- **Step M runs first.** It splits into an approximate latency run and an exact correctness run (P3 uses `exact: true`). It adds an IDF probe, a post-optimisation check, a `{}` upsert over an existing point, and a check of which delete body is accepted.
- **Gate (b) per leaf type.**
  - Dense-only leaves stay exact against production with its rows without evidence text excluded by id.
  - Sparse, `text_lexical` and RRF leaves are exact if step M shows their scores unaffected. Otherwise they get an explicit `unverifiable_idf` outcome with mandatory structural checks, and their dense prefetch is still verified exactly.

## 1. Facts (file:line, unless marked otherwise)

Python paths are under `vision_sidecar/vendor/`. "Measured" means a read-only query on lab qdrant-go (172.20.0.2:6333) on 2026-10-15.

### 1.1 The rule and the embedding paths

- **F1.** `chunk_embedding_text` (`common/string_utils.py:134-145`) takes the questions, else the content, puts the label first, runs `strip_markup`, and returns `"None"` when the result is blank.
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
- **F6.** Lexical backfill: `TextLexicalMigrator._backfill_point` writes `text_lexical` whenever `build_text_lexical_vector(payload)` has indices, and always stamps the marker (`rag/utils/text_lexical_migration.py:555-578`).
  - Title fields carry weight (`text_lexical.py:27-35`), so a row without evidence text gets a title-only vector back on any re-backfill (review #3, verified by the main session).
- **F7.** Dense writers that do not go through `chunk_embedding_text`:
  - `doc_upload_and_parse` embeds raw `content_with_weight` and inserts in batches of 64. The insert result is ignored (`api/db/services/document_service.py:2300-2365`, insert :2363).
  - Rechunk embeds raw merged content (`chunk_post_processor.py:880-920`).
  - Legacy dataflow (`task_executor.py:2290`) and `prepare_texts_for_dataflow_embedding` (`embedding_utils.py:90-109`; `dataflow_service.py:276`).
  - The flow tokenizer already skips blank text and attaches no vector (`rag/flow/tokenizer/tokenizer.py:74-91`).
  - Visual graph (`rag/visual_graph.py:1635-1659`, JSON-meta content).
  - GraphRAG (`rag/graphrag/utils.py:476,529`).
  - Heading prefix (`artifact_enrichment.py:859-860, 866-955`). Targets need non-empty `_clean` content (`_MARKUP_RE` :250, `_clean` :308). That is a different markup rule from `strip_markup`.
  - RAPTOR summaries (`raptor_service.py:455-468, 590-607`; exposure only with an empty summary).
- **F8. Insert call sites in the text store** (`grep -rn "docStoreConn.insert"`, excluding benchmark and tests):
  - `chunk_service.py:441`; `task_executor.py:1583, 2779, 2792`;
  - `dataset_structure_merger.py:175, 266, 314`; `chunk_post_processor.py:915`; `artifact_enrichment.py:939, 1591, 1757`;
  - `raptor_service.py:815`; `dataset_wiki_generator.py:632, 864`; `dataset_skill_generator.py:648`;
  - `rag/graphrag/general/index.py:1853`; `rag/graphrag/utils.py:112`; `rag/visual_graph.py:2228, 2703`;
  - `knowlege_compile/structure.py:2130, 2216, 2220, 2229, 2653, 2712, 2802, 2877`; `_common.py:320`; `dataset_nav.py:359`;
  - `wiki_incremental.py:403, 571, 1897, 2293, 3725, 3745, 4752`; `wiki.py:824, 1074, 1085, 1736, 2643, 3753`;
  - `dataset_api_service.py:3825, 3836`; `chunk_api.py:1221`; `file_commit_service.py:124`; `document_service.py:2363`; `doc_metadata_service.py:469, 615` (metadata index).
- **F9. Vector-less, content-less rows inserted today.** All of these fail on Qdrant with `missing_dense_vector` (`qdrant_conn.py:957`, returned as an error list at :1631-1632):
  - `kg_build_meta` (`dataset_structure_merger.py:295-314`; return ignored);
  - deletion meta (`dataset_structure_merger.py:255-266`; return ignored);
  - `dataset_graph` meta row (`knowlege_compile/structure.py:2785-2802`; no content, no vector).
  - Similar rows that have content but no vector: wiki map-state marker (content `"{}"`, `wiki.py:1076-1085`) and wiki ES storage row (`file_commit_service.py:105-125`; content may be `""`; no `content_ltks`).
- **F10. No Go port on the Qdrant path.**
  - Go `AddChunk` builds its own embedding text (`internal/service/chunk/chunk.go:1492-1498`), but `InsertChunks` is unsupported on Qdrant (`internal/engine/qdrant/docengine.go:83-85`).
  - `UpdateChunks` only takes `available_int` and `pagerank_fea` patches (`docengine.go:520-561`).
  - The Go pipeline skips blank text (`internal/ingestion/component/tokenizer.go:470-475`).

### 1.2 Vectors and query legs

- **F11.** Text collection `ragflow_18ae692a25c011f0b40b0242ac140007` (measured):
  - `dense` 2048 cosine; `sparse` and `text_lexical` with `modifier: idf`;
  - 375,306 points; `has_vector` dense = sparse = text_lexical = 375,306;
  - `deleted_threshold` 0.2, `vacuum_min_vector_number` 1000; 4.1 GB.
- **F12.** On 3 sampled predicate rows (measured): `content_ltks ""`, `title_tks` present, `text_lexical` with 5-7 title dimensions and `sparse` with 7-9 dimensions, both identical within a document. Those rows therefore tie in the lexical leg too.
- **F13. Query legs.**
  - Hybrid dense + `sparse` with RRF (`rag/nlp/search.py:1540-1548`; `qdrant_conn.py:659-697`).
  - Keyword-only `text_lexical` (`search.py:1500-1515`).
  - No full-text leg on `content_with_weight` (`qdrant_conn.py:1554-1574` scroll branch only).
  - The clause applies whenever `dense_expr` or `sparse_expr` is set (:1445-1448).
- **F14.** The lexical migration counts markers, not vectors (`text_lexical_migration.py:496-531`). "An absent named vector and an empty one both match nothing" (:558-564).

### 1.3 Write path

- **F15. `_make_point`** (`qdrant_conn.py:916-965`):
  - vision branch at :928-940;
  - GraphRAG `subgraph`/`graph` checkpoint gets a zero dense (:944-955);
  - otherwise `missing_dense_vector` (:957);
  - empty sparse written when none (:344-361, :961);
  - `text_lexical` plus marker when `include_text_lexical` (:962-964).
  - `insert()` sets `include_text_lexical=False` when the collection does not exist yet (:1614-1622). A failure in the per-row loop fails the whole batch (:1627-1632).
- **F16. `update()`:**
  - fabricates `dense_vector or self._metadata_vector()` (:1775);
  - takes the payload-only branch when neither vectors nor lexical source fields changed (:1762-1764);
  - holds `old_payload` and the merged `payload` (:1719-1761).
- **F17. Go index gateway.**
  - `StrictObject` only refuses unknown or case-variant keys (`internal/ingestion/forkindex/strict.go:189-210`).
  - `upsertPoints`/`checkUpsert` do not inspect `vector` (`gateway.go:699-754`).
  - `countBlankText`/`BlankTextRows` (:756-823) have no consumer other than `gateway_test.go:612-635`.
  - Routes (:458-474) have no vector delete.
- **F18. TOC.**
  - Built by deep copy of `docs[-1]`, dense inherited, sparse recomputed (`task_handler.py:1329-1342`).
  - The Go digest drops only `sparse`, and matching any admitted canonical row is enough (`internal/ingestion/forkindex/toc.go:140-169, 418-467`).
  - TOC rows (`toc_kwd = "toc"`), measured by the main session: lab 0; production 1, outside the three imported datasets.
- **F19. Go Qdrant client.**
  - `DeleteSparseVectorsByDataset` (vision only) sends `{"filter", "vectors": [...]}` (`internal/engine/qdrant/storage.go:389-409`).
  - The qdrant-client schema names the field `vector`, with `extra="forbid"` (`qdrant_client/http/models/models.py:504-512`, host venv 1.x; not verified against the client version pinned in the lab image).
  - The integration test asserts the sparse removal (`conformance_integration_test.go:231-238`). Its live run on qdrant-go 1.19 passed, "sparse cleanup" included (`docs/develop/audits/go_migration_2026-10-01.md`, 07:22 UTC entry). So the server accepted `"vectors"` then. That this was the same `storage.go` code is not verified.
  - `GetChunk` tolerates a missing dense (`docengine.go:499-515`).

### 1.4 Readers of vectors

- **F20.** `fetch_chunk_vectors` returns a zero vector when the vector is missing or of the wrong size (`search.py:1773-1809`).
- **F21.** `retrieval_by_toc` starts `vector_size = 1024` (`search.py:2882`; also :2943) and gives a fetched chunk without a `_vec` a `[0.0]*vector_size` placeholder (`search.py:2894-2914`).
  - The dialog derives `dim` from the first non-empty vector (`api/db/services/dialog_service.py:233-264`). A 1024 placeholder can set `dim=1024`, and then every hydrated 2048-dim vector is zeroed (review #9).
- **F22.** Legacy RAPTOR skips rows without vectors with the warning "Consider re-parsing" (`task_executor.py:2633-2642, 2695-2704`; `raptor_service.py:312-318`). `load_chunks_with_vec` skips empty text (`chunk_post_processor.py:719-722`).
- **F23.** Citation text for vision-hydrated chunks comes from `vision_expansion` and explicit markers (`rag/.../query.py:177-181`; `api/db/services/reference_payload.py:167-175`; per review #10, not re-read).

### 1.5 Data, clause and harness

- **F24. Counts** (fix plan `q1e3_prodbug_fix_plan.md:78-101`):
  - lab: 5,009 rows embed as `"None"`; 5,008 match the clause, plus 1 markup-only row (`330c12bd-…`, TCM);
  - per dataset: music 722 / TCM 4,084 / Psychology 203; 722 + 4,083 + 203 = 5,008 is the lab-wide clause count;
  - production: 5,424, 415 of them outside the import.
- **F25. The clause lives in:**
  - `qdrant_conn.py`: :53, :56-105, :521-523, :616-619, :1445-1448, :1633, :1649-1687;
  - Go: `internal/forkquery/shapes.go:216-242, 455-495`; `gateway_test.go:589-621, 702-750`; `testdata/recorded_requests.json`, which has 100 more `is_empty` than `c1c88e247^` (50 clauses);
  - fixture `vision_sidecar/testdata/fq21_unembedded_clause.json`, baseline `fq21_none_unmatched_baseline.json`;
  - `test_prodbug_empty_content.py`, `test_canonical_query.py:47-52`, `test_q1e3.py:833` (`fq21={}`), `test_q1e3_prodbug.py`;
  - mutation scripts `q1e2_mutation_check.py:37`, `q1e2b_mutation_check.py:31, 493`, `q1e3_mutation_check.py:27, 259`, `q1e3_prodbug_mutation_check.py`;
  - harness `q1e_prodbug.py`, `q1e_driver.py`, `q1e_data_gates.py`.
- **F26. Latency** (`q1e3/r20261014t201529/fq21_clause_latency_ab.json`):
  - tcm-q7-r0: about 3.95 s with the clause, 1.69 s without; q1-r0: 4.5 vs 3.65 s; q8-r0: 3.47 vs 2.51 s.
  - That is approximate search. Equal filters gave different id lists at limit 1,024 (fix report, "F-Q-21 latency").
- **F27. Comparison phases.**
  - P2 runs the pre-fix oracle tree against production stores.
  - P3 records both sides with `"exact": True` (`vision_sidecar/harness/q1e_driver.py:2300-2309`). The proxy adds `exact=true` to every prefetch (`q1e_qdrant_proxy.py:71-90`, review #4).
  - Gate (b) compares exact ids and scores (`q1e_driver.py:3144-3206`).
  - Gate (c) covers vision sparse only (`gate_c_vectors.json` "method").
- **F28.** Snapshots are written to `/qdrant/snapshots` in the container overlay, not to the bind mount (`docker inspect qdrant-go`). Host free space is 515 GB (measured).
- **F29.** Provenance: `test_vendor.py:47` pins the exact `lab_change` set; the rebase prompt lists it at `go_lab_rebase_prompt.md:57-70`.

## 2. Design decisions

### Q1. Predicate, single source, and every writer

- **The function.** `chunk_embedding_text` returns `text` if `text.strip()`, else `""`. Add `has_evidence_text(questions, content, artifact_label=None) -> bool`. No caller tests blankness itself.
- **Writers:**

| writer | action |
|---|---|
| `EmbeddingUtils.prepare_texts_for_embedding` | Becomes `chunk_embedding_text` per doc. Delete `_extract_content`, `_normalize_table_html`, `_handle_whitespace` and the placeholder (`embedding_utils.py:50-53, 211-242`). Update the upstream test (accepted, O7). |
| `EmbeddingService.embed_chunks` / legacy `embedding()` | Encode only rows with evidence text. The title is encoded once. `vector_size` comes from the title vector when no row has text (`create_idx` needs a positive size, `gateway.go:516-518`). |
| `attach_sparse_vectors`, `sparse_source_text` | `sparse_source_text` returns `""` when the embedding text is `""`, never title-only. Attach only for non-empty input. |
| `chunk_api` add and update | No encode and no vector keys when `_chunk_embedding_text` is `""` (only markup-only content can reach this). `increment_chunk_num` token count is 0. |
| `doc_upload_and_parse` (`document_service.py:2300-2365`) | Partition by `has_evidence_text(question_kwd, content_with_weight, artifact_label)`. Encode and attach vectors only for rows with evidence. (Its own embedding text stays raw content; that is production behaviour, not touched.) |
| rechunk (`chunk_post_processor.py:880-920`) | Same partition before `encode`. |
| heading prefix (`artifact_enrichment.py:859-860`) | Target selection adds `has_evidence_text` on the chunk's fields, so one rule decides which rows can carry vectors. `_clean` stays for the heading comparison only. |
| `TextSparseSpaceMigrator` | An empty `sparse_source_text` goes to `emptied` (delete). `verify` expects no stored vector on such rows. `recreate_missing` never recreates one. |
| `TextLexicalMigrator._backfill_point` (`text_lexical_migration.py:555-578`) | For a chunk row without evidence text: no vector write, marker still stamped (the existing "absent equals empty" rule, :558-564). `verify` counts are unchanged. |
| dataflow paths (F7) | Out of lab scope (working decision O6; the lab parser gate refuses them). Production must decide. |
| GraphRAG, visual graph, RAPTOR, wiki/compile writers (F8) | **Step C0 audit.** For each insert site in F8, record whether the row (a) is a tokenized chunk with possibly blank evidence text and a dense vector of its own (then partition), (b) has content that is non-empty by construction (JSON meta, LLM summary; pin it), or (c) is content-less meta (F9; unchanged, keeps failing as today). Classified so far: (a) chunking, chunk_api, `doc_upload_and_parse`, rechunk, heading prefix; (b) visual graph (`visual_graph.py:1314-1497` JSON meta), GraphRAG entity/relation rows, RAPTOR summaries (empty summary → partition); (c) F9 rows. The other F8 sites are not verified and get classified in C0. |
| Go | No Go equivalent on the Qdrant path (F10). No Go port is added. |

- **Reverse guard.** `unexpected_text_vector` (Q3) fails the whole insert batch (F15). C0 must leave no reachable writer that embeds a row without evidence text. Pins check that each partitioned writer's batch succeeds when it holds a blank row.

### Q2. Named vectors kept

- None. `dense`, `sparse` and `text_lexical` are all dropped (working decision O4: F12 and F13 show the lexical tie). The payload is unchanged, and the `text_lexical_generation_kwd` marker is kept (F14).

### Q3. Write path and the gateway

- **`_make_point`, text branch.** It runs after the checkpoint branch; vision and metadata are unchanged. `chunk_row = isinstance(payload.get("content_with_weight"), str) and isinstance(payload.get("content_ltks"), str)`.
  - Why the precondition: it is a shape test ("the row was tokenized as a chunk"), not a second evidence rule.
    - The measured predicate rows carry `content_ltks ""` (F12).
    - The F9 rows lack both keys, and the wiki ES row lacks `content_ltks` (`file_commit_service.py:116-123`).
    - So their behaviour is exactly today's (`missing_dense_vector`).
  - `chunk_row` and no evidence text: the row must carry no dense or sparse, else raise `unexpected_text_vector`. Write `vector = {}`, plus the marker when `include_text_lexical`.
  - Otherwise, without dense: `missing_dense_vector` (:957), unchanged.
- **Go gateway** (`checkUpsert`, new strictness). A canonical text point's `vector` is either exactly `{dense, sparse, text_lexical}` (dense a non-empty finite list; sparse and lexical with `indices`/`values` of equal length) or exactly `{}` with the payload marker present. Anything else is refused.
  - Precondition (review #17): `text_lexical` is always present. Index mode runs `create_idx` before `insert` (`CANONICAL.md:58`), and `insert` refuses a collection without `text_lexical` (`qdrant_conn.py:1620-1622`). An insert into a missing collection (`include_text_lexical=False`) is refused by Go, which is the same outcome the fork has.
- **Counting.** Replace `countBlankText`/`noQuestions`/`noLabel`/`BlankTextRows`/`blankText` (:203-206, :752, :756-823) with one log line per attempt counting vector-less canonical points. No public accessor (#14).
- **Signal** (working decision O2). Shape only. The semantics are guarded by `_make_point` in both directions and by the data gate (predicate ⟺ vector-less). The marker and canonical-attestation alternatives stay as recorded in v1 and are not adopted.
- **TOC, forward rule only** (O5). Exercised only when `toc_extraction` runs; lab 0 TOC rows, so there is no TOC migration.
  - When `docs[-1]` carries no dense, the TOC deep-copies the last row that carries text vectors.
  - The Go digest needs no change: it drops only sparse and matches any admitted canonical row (`toc.go:140-169, 465-467`; verified clean by the review).
  - With no such row, no TOC is written and that is logged.
  - Pin G4. No work on existing TOC data.

### Q4. Update path

- **`update()`, text collections.** Evaluate `has_evidence_text` and `chunk_row` on `old_payload` and on the merged `payload`. A flip in either direction takes the vector branch (fixes the :1762-1764 gap).
  - Merged row without evidence text: upsert `vector = {}` with the marker. A patch carrying dense or sparse returns False with `unexpected_text_vector`.
  - Merged row with evidence text: dense from the patch, else the stored one, else `missing_dense_vector`.
  - Delete the `_metadata_vector()` fabrication for text collections (:1775); keep it for the metadata index.
- **Logging.** Replace `_log_cleared_content`/`_log_blank_text_rows` with one INFO line counting rows written without vectors and the transitions in each direction.
- **Step M checks this.** An upsert with `vector: {}` over an existing point must remove its vectors (#16). If it does not, `update()` uses `delete_vectors` for the three names after a payload overwrite, and step M re-tests that.
- **Lab reach.** Chunk edits on Qdrant do not reach the fork in the lab (F10). These are production and parity changes.

### Q5. Removing the clause (in source; deployed only after D, see section 3)

- **`qdrant_conn.py`:** remove F25's ranges. Diff the `search()` code against the fork blob (`fork_sha256` dcaba513…).
- **Go:**
  - remove the shapes.go fields, const and branch;
  - delete the clause tests (`gateway_test.go:589-621, 702-750`);
  - new pin G1: the clause is refused on hybrid and S14 leaves;
  - re-record `recorded_requests.json` from the worker after D (working decision O8). Check that the diff against `c1c88e247^` on common cases is exactly the 50 clauses.
- **Python:**
  - delete `test_prodbug_empty_content.py` and replace it with the new pins (section 4);
  - remove `test_canonical_query.py:47-52` `UNEMBEDDED` and `test_q1e3.py:833`'s `fq21=` (renamed to the new gate argument);
  - delete the fixture `fq21_unembedded_clause.json` and its `FILES` entries in the three mutation scripts;
  - delete `fq21_none_unmatched_baseline.json`;
  - `test_q1e3_prodbug.py` and `q1e3_prodbug_mutation_check.py` fq21 parts are rewritten (Q8).
  - No changes to `q1_fake_gateway.py` or the retrieval goldens; c1c88e247 changed those for PB-1/PB-2 only (review #13).
- **Manifest:** `qdrant_conn.py` `lab_change.reason` becomes remedy B.

### Q6. Migration of existing lab points, backup and regeneration

- **Route.** New Go method `Client.DeleteTextSimilarityVectors(ctx, collection, refs)`:
  - ordinary text collections only;
  - per batch of up to 256, `POST /collections/<c>/points/vectors/delete?wait=true` with `{"filter": scopedFilter(kb_id[, doc_id], has_id[...]), "vector": ["dense","sparse","text_lexical"]}`;
  - the body key is whichever step M records as accepted (`vector` per the client schema; `vectors` if Qdrant 1.19 also accepts it, as F19 suggests).
  - Run by a manual-tag Go runner in the labdata pattern (positive lab identification, journal), through `build.sh`.
- **Selection** (Python, read-only, the B predicate from source after C1; #11): a scroll over each imported dataset.
  - Selected: chunk rows (`chunk_row`) with `has_evidence_text` false.
  - File `fq21b_selection.json`:
    - top level: `{collection, generated_at, predicate_source: {path, sha256 of common/string_utils.py}, rows: [...], sha256}`;
    - per row (#7): `{kb_id, doc_id, id, storage_id, evidence_sha256}`, where `evidence_sha256` is the sha256 of canonical JSON `[question_kwd, content_with_weight, artifact_label, content_ltks]` as stored.
- **Runner:**
  - builds scoped refs from the selection (kb and doc from the file, never from the re-read);
  - `retrieveScoped` per batch, refusing any missing point or any `evidence_sha256` mismatch;
  - journals intent, applies, journals done;
  - `--dry-run` writes nothing and reports counts and `has_vector` counts.
- **Backup** (mandatory):
  - lab workers stopped;
  - `POST /collections/<c>/snapshots?wait=true`;
  - copy the snapshot out of the container (F28) to `/home/jo/rf/ragflow-go-lab/backups/fq21b/<run>/`, with sha256 and size;
  - also copy the SQL text-lexical state row.
- **Restore drill** (mandatory, before apply): recover the copied file into `fq21b_restore_<run>` and compare:
  - point count;
  - `has_vector` counts;
  - the dense, sparse and lexical vectors of 50 selected ids, byte for byte, against the live collection.
  - Then drop it.
- **Idempotence:**
  - the selection is a pure function of the payload;
  - re-deleting absent vectors is checked in step M; if Qdrant errors, the runner pre-filters with `has_vector`.
- **Expected counts:** TCM 4,084, music 722, Psychology 203 (5,009); whitespace-only 0; blank questions 0. Rows outside the three datasets: 0 expected (F24 arithmetic), counted anyway.
- **Verification:**
  - per kb, `has_id(selected) AND has_vector X` = 0 for each of the three names;
  - `must_not has_vector dense` = the selected count;
  - total unchanged;
  - a full scan finds no chunk row with evidence text but without dense;
  - after the optimizer is green, record segments and `indexed_vectors_count`.
- **Can the vectors be regenerated?** (O1)
  - **Exactly:** yes, from the copied snapshot (recover, or copy the three vectors per id back through `UpdateNamedVectors`-style `PUT /points/vectors`).
  - **Recomputed from the payload, which is untouched:**
    - `text_lexical` is exact: `build_text_lexical_vector(payload)` is a deterministic hash.
    - Model `sparse` is exact: the token model, with `build_sparse_text(docnm_kwd, "None")` under the old rule.
    - `dense` = `0.1·emb(docnm_kwd) + 0.9·emb("None")` under the old rule. It needs the lab embedding server. The cost is small: the vector is identical per document, so about one title encode per affected document plus one "None" encode (F24 documents, tens). Bit-identity with the stored floats depends on the server's determinism (not verified).
    - It also needs the old rule as code, which the fork blob provides.
  - The snapshot is the primary path.

### Q7. Step M: measurement (before any deployment; after C1 in source)

**M0. Disk and scratch.**
- `df` (abort below 50 GB free); `du` of the collection (4.1 GB).
- Snapshot, copy out, recover into `fq21b_scratch_<run>`; wait for green.
- Main-session admin calls on a lab scratch collection, not Go-owned data; stated in the evidence.

**M1. Bodies.**
- From `.runtime/q1e/stores/LFIX.r20261014t201529/{tcm-q7-r0,tcm-q1-r0,tcm-q8-r0}.json`: the text `points/query` entries with the clause, and their `fq21_normalise` form.
- Added probes:
  - one dense-only (S14);
  - one keyword-only `text_lexical`;
  - **one sparse probe whose terms occur in no selected row** (terms chosen by checking the selection's sparse and lexical indices; #6);
  - one sparse probe on a title term of an affected document.

**M2. Approximate latency run** (as P1). Five alternating sends with and without the clause, on scratch before the delete and on the original collection.

**M3. Exact correctness run, before the delete** (as P3). The same bodies with `exact: true` on every prefetch, on scratch: with the clause, and without the clause plus `must_not has_id [selection]`.

**M4. Delete and write-behaviour checks** on scratch:
- **(a) Delete body.** Delete the selection with body `{"points"|"filter", "vector": [...]}`; record status and response. Separately try the `"vectors"` key on one id (#8). Record which keys 1.19.0 accepts.
  - If `"vectors"` is refused, that is a defect candidate in `DeleteSparseVectorsByDataset` (Go lab code) and is reported, not registered as a production bug.
- **(b) Idempotence.** Repeat one batch.
- **(c) Reads.** By-id read with `with_vector: ["dense"]` and a scroll with `with_vector: true` return the point without vectors and without error.
- **(d) `{}` over an existing point** (#16). Pick one non-selected scratch point, upsert it with its payload and `vector: {}`, then check `has_vector` for all three names. Then restore its vectors (from M0 data) or exclude it from the later comparisons.

**M5. After the delete.**
- Immediately, and again after the optimizer is green (and after a forced optimisation if Qdrant offers one; not verified), repeat M2 (approximate, without the clause) and M3 (exact, without the clause).
- **Compare per leaf:**
  - exact dense-only: post-delete answer = pre-delete exact answer with the selection excluded, ids and scores;
  - exact sparse, `text_lexical` and RRF: ids and scores;
  - the no-shared-term sparse probe: scores unchanged ⇒ Qdrant's IDF N is not "points holding the vector";
  - the shared-term probe: the size of the score shift; before and after optimisation (whether deleted entries still count).
  - Approximate: latency and id-set overlap, reported only.
- **Acceptance** (thresholds = O9, set by the operator from these numbers):
  - approximate latency at or below the no-clause baseline within noise;
  - no selected id in any answer;
  - exact dense-only leaves equal;
  - sparse and RRF differences explained by the measured IDF behaviour.

**M6.** Drop scratch, keep the snapshot copy as the D backup if no lab writes happened since. Write the evidence to `q1e3/fq21b_measure/<run>/` (JSON plus the script).

### Q8. Harness and gates

- **Gate (a):**
  - remove `fq21_normalise`/`fq21_key_map`/`fq21_rekey` (`q1e_prodbug.py:64-131`; `q1e_driver.py:2395-2410, 2876-2896, 3070, 3473`). Bodies must be byte-equal to production's.
  - `downstream` attribution is unchanged (gated by `a_qdrant_p4`).
  - `downstream_fq21_s16` is renamed `downstream_pb3_s16`. Its condition 3 uses `has_evidence_text` on the recorded payload.
- **Gate (b), per leaf type** (O3 design, review #4/#5/#6). P3 gets a production-side read-only transform: each text similarity leaf sent to production adds `must_not {has_id: [selection ids of the leaf's kb_ids]}`, from the migration selection file (sha256 recorded). The lab body is sent unchanged.
  - **Dense-only leaves (S14), and the dense prefetch of hybrid stages:** P3 additionally sends each dense prefetch alone, exact, to both sides. Exact equality of ids and scores is required. Rationale: exact cosine is independent of other points (F27 exact mode; no HNSW explanation is admissible).
  - **Sparse, `text_lexical` and RRF leaves:**
    - If M5 shows scores unchanged (IDF unaffected), the same exact rule applies.
    - Otherwise the stage's outcome is `unverifiable_idf`, which is not `passed`. It requires all of:
      - (1) bodies equal;
      - (2) no selected id in the lab answer;
      - (3) the stage's dense prefetch passes exactly;
      - (4) every id present on both sides scores at least as high in the lab whenever its shared-term df only fell. (This holds only if M5 shows monotonicity; otherwise (4) is dropped and stated.)
    - Diagnostics (overlap, rank shifts) are reported, never called parity.
    - Recomputed expectations are rejected: they need per-term document frequency on both collections, and Qdrant exposes no df API (not verified; none found in the client schema).
  - **Scope:** every sparse-bearing stage in the tenant collection, not only stages touching affected documents (IDF is collection-wide).
- **Draft ruling for `criteria_4.json`** (to be confirmed after M):
  > "2026-10-xx operator: PB-3 is fixed in the lab at index time (remedy B, `<commit>`): chunk rows without evidence text carry no text similarity vectors; production keeps them until its fix. Gate (b) sends production each text similarity leaf with those rows excluded by id. Dense-only leaves and the dense prefetches of hybrid stages must be exactly equal. Sparse, text_lexical and RRF leaves are exactly equal when step M shows their scores unaffected; otherwise they are `unverifiable_idf`, judged by: equal bodies, no excluded row in the lab answer, an exact dense prefetch `<and the measured monotonicity check>`. They are never reported as parity."
- **Deviation row `PB-3 index-time`**, per case:
  - bodies equal;
  - no lab similarity answer holds a chunk row without evidence text;
  - the count of production answer points without evidence text;
  - gate (b) outcomes by leaf type.
- **Data gates** (replacing `q1e_data_gates.py:260-362, 700-705, 807-813`). Per dataset and side:
  - the count of chunk rows without evidence text, by scroll plus the predicate (equal on both sides);
  - lab: `has_id(selection) AND has_vector X` = 0, and `must_not has_vector dense` = count;
  - production: `has_vector dense` unchanged across phases.
- **Evidence for O9:** M's numbers.

### Q9. Tests, mutants and suites

Section 4. Where they run:
- Python pins: lab runtime (`q1e3_prodbug_mutation_check.py lab`).
- Harness pins: host (`q1e3_mutation_check.py`).
- Go: `bash docker/go-lab-test.sh ./internal/forkquery/... ./internal/ingestion/forkindex/... ./internal/engine/qdrant/...`; mutants on a temporary worktree.
- G5i is an `integration`-tag test against lab qdrant-go (CONFORMANCE.md:55 pattern), using a fresh prefix and dropped afterwards.
- Full host and lab-runtime suites, before and after.

### Q10. Rebase, provenance and documentation

- **New `lab_change` files** (accepted, O7):
  - `common/string_utils.py`, `rag/utils/sparse_vector.py`, `rag/utils/text_sparse_migration.py`, `rag/utils/text_lexical_migration.py`;
  - `rag/svr/task_executor.py`, `task_executor_refactor/{embedding_utils.py, embedding_service.py, chunk_post_processor.py, artifact_enrichment.py, task_handler.py}`;
  - `api/db/services/document_service.py`, `api/apps/restful_apis/chunk_api.py`, `rag/nlp/search.py` (F21 fix; it is already a `lab_change`);
  - `vendor/test/.../test_embedding_utils.py`;
  - plus any C0 partition sites.
- **Records:** written with `vendor_tool.record_lab_changes` (`fork_sha256` kept, register PB-3, plan this file). `test_vendor.py:47` gets the exact set; the oracle-tree file-count test is updated.
- **Rebase prompt** (`:57-70`). Add the files and this invariant: "PB-3 remedy B: a tokenized chunk row whose `chunk_embedding_text` is empty carries no dense/sparse/text_lexical vector; decided only in `string_utils`; `_make_point`/`update()` enforce both directions; every vector writer partitions by `has_evidence_text`; the Go index gateway admits all three vectors or none."
- **Register PB-3:** the main session edits it. Content to add:
  - remedy B as the lab fix and as the recommended production fix: the same code, superseding 462a10720's clause, and a scoped delete of production's 5,424 points after a snapshot;
  - the IDF note.
- **Docs:** `CANONICAL.md`, `q1e_report.md`, the fix report.

### Q11. Risks

- **R1. IDF is collection-wide.** Sparse and lexical scores move for every query sharing terms with the removed vectors. This is the correct state, but a lab-vs-production difference. Measured in M5 and handled by the Q8 rule.
- **R2. Approximate dense lists differ** after deleting vectors without vacuum (F11, F26). This affects P1/P4 only; gate (b) is exact.
- **R3. Guards.** `missing_dense_vector` still covers every non-chunk row and every row with evidence text. Content-less meta rows behave as today (precondition). New: `unexpected_text_vector` and the Go shape check. Gap: a bug in `chunk_embedding_text` itself is caught by pins B1 only.
- **R4. Whole-batch failure** from the reverse guard on any writer missed by C0 (#2). Mitigated by C0 and the batch pins. Callers that ignore insert errors (F7, F9) would lose rows silently (register candidates, section 7).
- **R5. TOC** forward rule only; lab has 0 TOC rows (O5).
- **R6. Dataflow:** out of lab scope (O6).
- **R7. Citations** (restated, #10). A chunk without vectors gets a zero vector in `fetch_chunk_vectors` (F20), so it contributes no vector similarity. It can still be cited by token similarity, by `vision_expansion` text, or by explicit markers (F23).
  - F21's placeholder must be fixed (`"vector": []` for a fetched chunk without vectors, and no default `vector_size`). Otherwise a toc-enhanced chat can zero every hydrated vector. Pin B11.
- **R8. Unaffected:** metadata and vision collections, GraphRAG checkpoints, and rows whose content is non-empty by construction (C0 class b).
- **R9. chunk_api:** markup-only manual chunks are stored without vectors.
- **R10. The imported-data write** is approved (O1). The labdata ledger gets a note that the vectors of the selection were removed, citing the selection sha256.
- **R11. Snapshot loss** on container recreate (F28): it is copied out.
- **R12. `vector_size`** for an all-blank document comes from the title vector.
- **R13. Order (#15).** A lab image built from source between clause removal and migration would run without the clause on unmigrated data. The order in section 3 forbids this.

## 3. Ordered steps

- **C1.** `string_utils` (`has_evidence_text`, `""` return) in source, pin B1. Not deployed. Step M uses it from source.
- **M.** Step M (Q7). Report to the operator, who sets O9.
- **C0.** Insert-site audit table (Q1), committed with the plan amendment.
- **C2-C4** (source and tests only, run on temporary copies):
  - embedding paths and partitions; `_make_point`/`update()`; clause removal;
  - chunk_api, migrations, RAPTOR skip counting, heading-prefix target, TOC forward rule, `retrieval_by_toc` fix;
  - manifest and docs.
  - **No lab image rebuild and no lab run from here until D is verified.** Lab workers stay stopped once D begins.
- **C5. Go:** forkquery removal, forkindex shape and log, `DeleteTextSimilarityVectors` and the runner. Unit, mutation and G5i integration.
- **D. Migration:**
  - lab workers stopped (the running image still has the clause, which is harmless on migrated data);
  - snapshot, copy-out, restore drill;
  - selection; dry run; operator go-ahead; apply; verification counts.
- **B. Build and restart** the lab image with the remedy B code. Post-deploy data gate. Re-record `recorded_requests.json` from the worker.
- **H. Harness:** gate (a) cleanup, `downstream_pb3_s16`, the P3 transform and per-leaf gate (b), the PB-3 row, data gates, mutation scripts. `criteria_4.json` after the ruling.
- **R. Re-run** the PB-3 block (fix plan §6.1 cases).

## 4. Tests and mutants

| pin | asserts | mutants it must kill |
|---|---|---|
| B0 | real HTTP capture: qdrant-client sends `"vector":{}` and the marker for a chunk row without evidence text | M0 empty sparse key kept |
| B1 | `chunk_embedding_text` returns `""` for `""`, whitespace, markup-only, `[""]` questions with empty content, and a markup-only label; non-blank corpus byte-equal to the old outputs; `has_evidence_text` = truthiness | M1 return `"None"`; M2 no `strip_markup`; M3 no `.strip()` |
| B2 | `embed_chunks`: only texts with evidence are encoded; vectors and sparse only on those rows; all-blank → title dimension; a batch with a blank row inserts | M4 placeholder back; M5 attach to all; M6 `vector_size` 0 |
| B3 | legacy `embedding()` behaves as B2 | M7 |
| B4 | `sparse_source_text` `""`; sparse attach skipped; TOC sparse kept | M8 title-only sparse |
| B5 | `_make_point`: chunk row without evidence → `{}` plus marker; with evidence but no dense → `missing_dense_vector`; no evidence but vectors → `unexpected_text_vector`; kg_build_meta, deletion-meta and dataset_graph-meta shapes, and the wiki ES row → `missing_dense_vector` as today; checkpoint, vision and metadata unchanged | M9 any vector-less row admitted; M10 silent strip; M11 `text_lexical` kept; M12 marker missing; M12b precondition drops the `content_ltks` key; M12c precondition drops the `content_with_weight` key (#1) |
| B6 | `update()`: blank edit → `{}`; un-blank with patch → three vectors; un-blank without patch → False; a `question_kwd`-only flip takes the vector branch; no 1-dim fabrication | M13 `_metadata_vector` back; M14 no flip detection |
| B7 | `search()` filters equal the fork's (golden) | M15 clause re-added |
| B8 | chunk_api add and update, markup-only: no encode, no vector keys | M16 |
| B9 | sparse migration: row without evidence text emptied; `verify` passes; no recreate | M17 |
| B9b | lexical `_backfill_point`: no `text_lexical` write for a row without evidence text, marker stamped (#3) | M17b check removed |
| B10 | RAPTOR counts rows without evidence text apart from "missing vector" | M18 |
| B11 | `retrieval_by_toc` gives a vector-less chunk `[]`; `dim` comes from real vectors (#9) | M19 `[0.0]*1024` back |
| B12 | `doc_upload_and_parse` and rechunk: a markup-only row gets no dense and the batch inserts (#2) | M20 partition removed |
| B13 | heading-prefix target selection uses `has_evidence_text` (#12) | M21 back to `_clean` only |
| G1 | forkquery refuses the retired clause on hybrid and S14 | M22 branch kept |
| G2 | forkindex: three vectors, or `{}` plus marker; refuses partial vectors, unknown names, `{}` without the marker, and a point missing `text_lexical` (#17) | M23 no shape check; M24 `{}` without marker allowed |
| G3 | forkindex logs the vector-less count (log capture) | M25 |
| G4 | TOC copied from the last row with vectors is admitted | M26 TOC from `docs[-1]` |
| G5 | `DeleteTextSimilarityVectors` refuses vision and metadata collections and unscoped refs; body has ≤256 ids and the three names | M27 vision admitted; M28 names missing `text_lexical` |
| G5i | integration on lab qdrant-go: the accepted body key removes exactly the three vectors of scoped ids (#8) | M29 wrong key |
| G6 | runner refuses an `evidence_sha256` mismatch, a changed doc_id (#7) or a missing point; the selection-file schema is validated | M30 skip digest; M31 refs built from the re-read doc |
| G7 | dry run writes nothing | M32 |
| N1 | gate (a): equal bodies pass; a lab clause fails | M33 normaliser still stripping |
| N2 | `downstream_pb3_s16` only when all of production's points lack evidence text | M34 |
| N3 | PB-3 row fails when a lab answer holds a row without evidence text | M35 |
| N4 | data gate stops on a selection row with a vector, or on unequal counts | M36 |
| N5 | gate (b) dense-only and dense-prefetch: any id or score difference fails | M37 allow dense difference |
| N6 | gate (b) sparse/RRF: `unverifiable_idf` requires all of its checks, is never reported `passed`, and becomes exact when the M-flag says "IDF unaffected" | M38 `unverifiable_idf` counted as `passed`; M39 a check dropped |
| N7 | the P3 production transform adds exactly the selection's `has_id` for the leaf's kbs, and only on production | M40 transform on the lab side |

## 5. Working decisions (operator may override)

- **O2:** shape-only gateway check.
- **O4:** drop `text_lexical`.
- **O6:** dataflow out of lab scope.
- **O8:** re-record from the worker.

## 6. Open questions for the operator

- **O9:** step M acceptance thresholds, set from M's numbers.
- **O3 ruling text:** `criteria_4.json` (draft in Q8), confirmed after M.
- **O10 (new):** the C0 audit may find further writers that need partitioning (wiki/compile/skill paths). Are their partition changes accepted as additional `lab_change` files under O7's ruling?

## 7. Register candidates found while planning (for the main session's central register)

- **RC-a.** `_save_build_time` (`dataset_structure_merger.py:295-314`) inserts a content-less, vector-less `kg_build_meta` row. On Qdrant, `_make_point` raises `missing_dense_vector` (`qdrant_conn.py:957`), `insert` returns the error list (:1631-1632), and the result is ignored (:314). `_load_build_time` therefore never finds the row. Production reach is not verified.
- **RC-b. Same class**, return ignored or not checked: deletion meta (`dataset_structure_merger.py:255-266`), the `dataset_graph` meta row (`knowlege_compile/structure.py:2785-2802`), the wiki map-state marker (content `"{}"`, `wiki.py:1076-1085`), and the wiki ES storage row (`file_commit_service.py:105-125`; the try only catches exceptions, not the returned error list). Reach is not verified.
- **RC-c.** `doc_upload_and_parse` ignores `insert`'s error list while crediting chunk counts (`document_service.py:2363` and surrounding code).
- **RC-d.** `retrieval_by_toc` dimension placeholder `vector_size = 1024` (`search.py:2882, 2943`). A placeholder that does not match the model dimension makes `dialog_service` (`:233-264`) choose a wrong `dim` and zero all hydrated vectors. It is latent before B for any chunk without a vector.
- **Not a production item:** the `vectors` vs `vector` key of the lab's Go `DeleteSparseVectorsByDataset` (F19). Step M4(a) settles it. It is a lab defect only if 1.19 refuses `vectors`.

## 8. Changes from v1

- Review #1: Q3 admission narrowed by the `chunk_row` precondition; F9 meta rows; pins B5 M12b/M12c; register candidates RC-a/b.
- Review #2: F7/F8 writer inventory; C0 audit; partitions for `doc_upload_and_parse` and rechunk; B12; R4 whole-batch failure.
- Review #3: lexical backfill guarded; B9b.
- Review #4/#5/#6: step M split into approximate and exact runs plus probes; per-leaf gate (b) with a production-side `has_id` transform and `unverifiable_idf`; scope is every sparse-bearing stage; draft ruling.
- Review #7: selection schema per row; G6 doc_id mutant.
- Review #8: `vector` key adopted; M4(a) and G5i; F19 evidence from the 2026-10-01 run.
- Review #9: F21, B11, RC-d. Review #10: R7 restated.
- Review #11: selection uses the B predicate from source (C1 before M).
- Review #12: heading-prefix target uses `has_evidence_text`; the wrong rollback claim is dropped; B13.
- Review #13: removal list corrected (test files added; goldens and fake gateway removed from it).
- Review #14: log only, no public accessor.
- Review #15: step order C1 → M → C → D → B, with no rebuild or run before D.
- Review #16: M4(d), plus a fallback in Q4.
- Review #17: precondition stated; G2 case.
- O1: approved; regeneration answered; backup and restore drill mandatory.
- O5: forward TOC rule only, no TOC migration.
- O7: accepted.
