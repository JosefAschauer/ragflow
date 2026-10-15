# Fork defects found by the Go lab, for the production fork

The lab never changes `/home/jo/rf/ragflow_p1` (repository boundary). Defects found in the
vendored fork code are listed here for a production session to fix in the fork. Each entry names
the vendored file at fork commit `3ce39fb67`, the mechanism, the lab evidence and what the lab
does at its own boundary.

**Frozen 2026-10-15** (state handed to a production session). The central bug register is
`docs/develop/production_bug_register.md`; every new production defect goes there, not here.

## F-L-1..F-L-8 — Parse-lifecycle findings of the Gate D map (2026-10-04)

Source: `go_applier_20261003/fork_lifecycle_map.md` §6 (a subagent reading the vendored code; paths relative to
`vision_sidecar/vendor/`). None was reproduced on a running system; F-L-5 and F-L-7 follow from the code paths only.
They were first called "seven" and handed to a production session in conversation on 2026-10-04 (session
`ec147f0b`); they are recorded here so the list is not lost. A production session should reproduce each one with a
test before fixing it and drop any that does not reproduce. Line numbers cite the vendored copy and may have drifted
in production.

- **F-L-1 — Stale parent chunks after a rerun with reuse.** `insert_chunks` writes parent ("mother") chunks without
  recording them in `task.chunk_ids`; the reuse cleanup in `queue_tasks` deletes by those ids only, so old parent
  chunks can stay in the index. Only a `doc_id`-wide delete removes them (`api/db/services/chunk_service.py` ~396;
  `api/db/services/task_service.py:705-710`). Lab (Gate D draft, 2026-10-04; not re-checked against the current code): the Go coordinator always deletes the whole document on a rerun
  and has no per-task reuse, so the case does not arise.
- **F-L-2 — TOC insertion overwrites the task's chunk-id checkpoint.** With `toc_extraction` on,
  `insert_toc_chunk` → `insert_chunks` → `update_chunk_ids` replaces `task.chunk_ids` with the single TOC chunk id;
  the task's real ids are lost for reuse and delete-by-id (`rag/svr/task_executor_refactor/post_processor.py:121-155`).
  Lab (Gate D draft, 2026-10-04; not re-checked against the current code): as F-L-1.
- **F-L-3 — Knowledge-base counters drift upward after failed parses.** The settle purge on FAIL or CANCEL
  (`_purge_document_chunks`) zeroes the document's `chunk_num`/`token_num` but never subtracts them from the
  knowledge base's counters; only the stop path (`release_reparse_counters`), a rerun of a DONE document and delete
  do (`api/db/services/document_service.py:1406-1470`, `1494-1636`). Lab (Gate D draft, 2026-10-04; not re-checked against the current code): the Gate D coordinator purges with
  knowledge-base deltas.
- **F-L-4 — Deleting a document does not stop its running workers.** `FileService.delete_docs` deletes the task rows
  before `remove_document`, so `cancel_all_task_of` finds none, sets no cancel flag, and running workers continue;
  they can leave orphan chunks or fail on the counter update (`api/db/services/file_service.py:752-790`;
  `document_service.py:733-775`). Lab (Gate D draft, 2026-10-04; not re-checked against the current code): deletes cancel running work first.
- **F-L-5 — Redelivered tasks double-count, and the finalizers can be skipped (not verified).**
  `increment_chunk_num` adds instead of setting, so a redelivered task counts its chunks twice
  (`document_service.py:1083-1123`). The last-task credit is a one-time `SETNX`: a last task that dies after being
  credited and is redelivered never runs structure compile or RAPTOR
  (`rag/svr/task_executor_refactor/chunk_post_processor.py:1200-1290`; `task_service.py:125-141`). Lab (Gate D draft, 2026-10-04; not re-checked against the current code): absolute
  counts in the coordinator.
- **F-L-6 — Cancel lasts one hour in Redis (behaviour, kept).** The `{task_id}-cancel` flag expires after 3,600 s;
  afterwards only the task row's progress -1 records the stop (`task_service.py:780-786`). The map lists it as a trap,
  not a bug; the lab keeps it as fork behaviour.
- **F-L-7 — A document with zero tasks stays RUNNING forever (not verified).** A 0-page PDF or an empty table yields
  no tasks, but `begin2parse` still sets the document RUNNING, and `_sync_progress` skips documents without task rows
  (`if not tsks: continue`) (`task_service.py:642-650`, `714`; `document_service.py:1494`). Lab (Gate D draft, 2026-10-04; not re-checked against the current code): the coordinator
  settles zero-task documents.
- **F-L-8 — A queue failure leaves a half-started document.** If `queue_tasks` fails after its database writes (for
  example, Redis down), the task rows and the RUNNING state stay; only the chunking counter is aborted
  (`task_service.py:720-729`). Lab (Gate D draft, 2026-10-04; not re-checked against the current code): does not arise; enqueueing is upstream Go's.

Production status of F-L-1..F-L-8: not known from this repository. No transcript shows the production session
receiving them.

## F-D6-1 — Docling `PARTIAL_SUCCESS` is indexed as a complete parse (2026-10-06)

- **Where:** `deepdoc/parser/docling_parser.py`.
  - `_convert_local_with_retries` (~537–575) and the convert call (~1489) return the
    `ConversionResult`.
  - ~1499 takes `conv_res.document` without reading `conv_res.status` or `conv_res.errors`.
- **Effect:** when Docling cannot convert some pages, it returns `PARTIAL_SUCCESS` with only the
  converted pages. The cause can be memory pressure (`std::bad_alloc` in preprocess) or "pipeline
  terminated early". The fork chunks and indexes that partial document, and the task ends
  COMPLETED with the rest of the document silently missing.
- **Lab evidence:** see the Gate D6 record `go_applier_20261003/d6-real-server-evidence.md`.
  - Dividing the Sky, 38 pages: pages 1–5 indexed, 33 lost, status COMPLETED.
  - The lab's trigger was its own address-space limit, now removed. Production has no such
    limit, so the trigger there is real memory pressure, which is rarer but possible.
- **Fix in the fork:** after the convert, fail the task on any status other than SUCCESS, naming
  the failed pages from `conv_res.errors`. A retry with a smaller page range is an option, but
  never a silent partial index.
- **Lab boundary:** canonical mode turns a non-SUCCESS conversion into a failed range
  (`docling_partial`).

## F-D6-2 — DeepDOC parsing uses unseeded randomness (2026-10-06)

- **Where:** `deepdoc/parser/pdf_parser.py`.
  - ~1692: a per-page `is_english` comes from `random.choices` over the page's characters.
  - ~1762: when no page has characters, `is_english` comes from `random.choices` over 30 boxes.
  - Also `rag/nlp/__init__.py` `random_choices` (~363), which `rag/app/book.py` uses for the
    contents-table language check.
  - `_assign_column` (~928, ~956) clusters boxes into columns with `KMeans` without
    `random_state`, so it draws from NumPy's global RNG; the column labels gate horizontal
    merges in `_text_merge` (~992).
- **Effect:** the same PDF parsed twice can produce different chunks. The language decision
  drives word spacing; the column labels decide which boxes merge. Text gains or loses spaces,
  text moves between neighbouring chunks, and chunk ids, image ids and `source_blocks_json`
  change. Re-parsing a document changes its chunk ids even when nothing else changed.
- **Lab evidence:** Gate D6 record `go_applier_20261003/d6-real-server-evidence.md`.
  - Two recordings of the same DeepDOC run differed: every content difference was one to five
    whitespace characters (`d6_evidence/deepdoc-variance.md`).
  - With `PYTHONHASHSEED=0` they still differed. With `random.seed(0)` 1 of 5 pairs was
    identical. With `random` and NumPy's global RNG both seeded, three pairs and all three
    cross-pair comparisons were identical (`d6_evidence/deepdoc-variance-experiments.md` §7):
    the variance comes from global-RNG draws, which on this path are the sites above (other
    in-process consumers are not excluded); their shares are not separated.
- **Fix in the fork:** decide the language from a deterministic sample (for example every n-th
  character), and pass a fixed `random_state` to `KMeans`. Seeding the global RNGs is not a fix:
  it selects one outcome of the randomized heuristics.
- **Lab boundary:** the sidecar runs the fork's heuristics unchanged and seeds nothing; the lab
  tried both seeds as an experiment only. Lab DeepDOC output varies until the fork fix is
  vendored.
  Exact lab-versus-production DeepDOC comparisons stay limited by production's own variance.

## F-V-1 — Vision points are stamped available 1 regardless of the document's status (2026-10-07)

- **Where:** `rag/svr/task_executor.py`. The vision units carry `"available_int": 1` (~821, ~864,
  ~1318, copied into the point payload at ~1432), and the vision insert (`_iter_vision_insert_batches`
  and its upsert, ~1560-1580) never calls `ChunkService._apply_document_availability`
  (`task_executor_refactor/chunk_service.py:328,340`), which the text insert runs and which stamps
  `available_int` from the document's status read when the insert starts.
- **Effect:** a document that is disabled when its range is inserted gets text chunks with
  `available_int` 0 and vision points with 1. Retrieval over the vision collection returns the
  disabled document until its next status toggle rewrites the vision points
  (`document_service.py:120-150`).
- **Lab evidence:** the Gate V gateway admits only `available_int` 1 on vision points
  (`forkindex/visiongateway.go`, `TestVisionUpsertChecks`), mirroring the fork on purpose; the
  index-mode status read (`GET /document/status`) feeds the text path only.
- **Fix in the fork:** stamp vision points from the same status read as the text chunks (apply
  `_apply_document_availability` to the vision units before the upsert), or skip the upsert's
  availability field and let the status toggle own it.
- **Lab boundary:** recorded deviation of parity, not fixed in the lab: the lab mirrors the fork.
  The lab's status toggle (slice 4b, `SetVisionDocAvailability`) rewrites the vision points'
  `available_int` in both directions, so the window lasts until the next toggle, as in the fork.

## F-V-2 — A failed vision availability update leaves stale points and the retry is a no-op (2026-10-07)

- **Where:** `api/apps/restful_apis/document_api.py` (batch status, ~2184-2222) and
  `api/apps/services/document_api_service.py` (single document, ~196-210); `DocumentService.update_vision_doc_availability`
  (`document_service.py:122-150`).
- **Effect:** `update_vision_doc_availability` catches every exception and returns `False`; the single path
  ignores the return value, and the batch path only catches exceptions the function never raises. The SQL status
  and the text `available_int` have already changed. A retry of the same request meets the equal-status early return
  (`current_status == status`, ~2184-2186) and reports success, so the vision points keep the old `available_int`
  until a toggle in the other direction. A disabled document stays retrievable through vision (or an enabled one
  stays hidden) with no error shown.
- **Lab evidence:** `internal/service/document/document_vision_status_test.go`
  (`TestDocumentStatusToggleReportsVisionFailure`, `TestDocumentStatusToggleRetryAfterVisionRecovery`,
  `TestUpdateDocumentStatusOnly`).
- **Fix in the fork:** treat a `False` return as a failure, revert the status and the text availability (as the
  text-store failure branch does) or reconcile the vision points on equal-status requests.
- **Lab boundary:** the lab reports the failure and reverts the status and the written availability, so the retry
  re-applies every store; this is a deliberate deviation from the fork (rebase prompt L27).

## F-T-1 — A disable and re-enable of a document makes its TOC chunk retrievable (2026-10-07)

- **Where:** `api/apps/services/document_api_service.py` (single document, ~198-206) and
  `api/apps/restful_apis/document_api.py` (batch status, ~2192-2198), vendored at fork commit
  `2d3c63ea4`. The toggle writes `available_int` on every row of the document except `compile_kwd`
  rows (it filters by `doc_id` alone). The TOC chunk (`task_handler.py:1329-1337`) is created with
  `available_int` 0 and has no `compile_kwd`.
- **Effect:** disable leaves the TOC row at 0, the following enable sets it to 1. The TOC JSON then
  competes as an ordinary chunk, carrying the vectors and tokens of the document's last chunk (it is
  a copy of that chunk), until the document is reparsed.
- **Lab evidence:** `internal/service/document/document_toc_status_test.go`
  (`TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable`: 0, 0, 1); Go's
  `loadAvailabilityToggleChunkIDs` selects the same rows.
- **Fix in the fork:** leave rows with `toc_kwd == "toc"` out of the toggle (as compiled rows are),
  or write 0 on them whatever the status.
- **Lab boundary:** recorded deviation of parity, not fixed in the lab: the lab mirrors the fork
  (rebase prompt L28).

## F-T-2 — The TOC chunk copies a source row that the vision step may or may not have stamped yet (2026-10-07)

- **Where:** `rag/svr/task_executor_refactor/task_handler.py:1329` (`copy.deepcopy(docs[-1])` in the TOC
  thread, whenever its model calls end) against `rag/svr/task_executor.py:1239-1241`
  (`chunk["source_region_provenance"] = region_provenance(...)` on every text chunk dict, on the event
  loop thread, after the text insert). `docs[-1]` is the same dict object as one of `chunks`.
- **Effect:** the TOC point carries `source_region_provenance` if and only if the model calls ended
  after the vision step stamped the chunks; the inserted source point never carries it. Two runs of the
  same document can therefore write different TOC payloads. Suspected, not reproduced: the thread's
  deepcopy iterates the dict in Python while the event loop adds the key, which can raise
  `RuntimeError: dictionary changed size during iteration` and fail the task.
- **Lab evidence:** `vision_sidecar/test_canonical_index_toc.py`
  (`test_the_toc_carries_the_vision_stamp_only_if_the_step_finished_first`) shows both outcomes on the
  real fork step; `forkindex` `TestGatewayAdmitsTheForksOwnTOCUpserts` replays both recorded bodies.
- **Fix in the fork:** take the source row's copy before the thread starts (right after embedding, as a
  snapshot of the row the sort will pick), or take it under the stamp's ordering, so the payload does
  not depend on timing.
- **Lab boundary:** the gateway admits the stamp present or absent; present, it must have the fork's
  shape and equal every admitted ordinary region unit with the same positions. Not fixed in the lab.

## F-T-3 — A failed chat answer is cached for 24 hours and a rerun reuses the failure (2026-10-07)

- **Where:** `rag/prompts/generator.py:1459-1485` (`gen_json` stores every answer it parsed, including
  the `**ERROR**: ...` text the chat client returns after its retries, `rag/llm/chat_model.py:950-971`)
  and `rag/graphrag/utils.py:201-218` (`set_llm_cache`, TTL 86400 s, key without any status).
- **Effect:** a model outage during a TOC build gives no TOC and a successful task, and every rerun of
  the same document within a day (same prompts, same model name) reads the cached failure, calls no
  model and again writes no TOC, although the model is back.
- **Lab evidence:** `test_canonical_index_toc.py` (`test_a_cached_chat_failure_is_reused_for_the_next_run`)
  on the real fork step; Go's cache route stores answers as the fork does.
- **Fix in the fork:** do not cache answers that are error text or that failed to parse into the
  requested shape.
- **Lab boundary:** mirrored (the lab's cache keeps the key, the value and the TTL of the fork's) and
  recorded; acceptance runs flush the lab's `forkllm:*` keys before each recording.

## F-R-1 — RAPTOR's UMAP reduction is unseeded, so cluster membership changes on every run (2026-10-08)

- **Where:** `rag/advanced_rag/knowlege_compile/raptor.py:329-333` (`umap.UMAP(...)` without
  `random_state`); GMM next to it is seeded with the KB's `random_seed`.
- **Effect:** for a document with more than 9 leaves, every RAPTOR run builds different clusters (ARI
  between runs 0.25–0.87, cluster count e.g. 36–56 for 1024 leaves), so different summaries, prompts and
  LLM calls. The KB's `random_seed` setting promises a reproducibility it does not give. The fork's own
  comparator already treats RAPTOR output as non-deterministic (`api/db/services/chunk_service.py:437`).
- **Lab evidence:** `docs/develop/audits/go_raptor_20261008/clustering_churn.md` (vendored
  `clustering()` on production embeddings, 4 runs each; seeded UMAP gives identical labels 6/6).
- **Fix in the fork:** pass `random_state=random_state` to `umap.UMAP` (umap-learn then runs
  single-threaded for that call).
- **Lab boundary:** not pinned or seeded in the lab (F-D6-2 rule). An exact clustered oracle waits for
  the fix in production and a re-vendor.

## F-R-2 — RAPTOR layers are composed in LLM completion order (2026-10-08)

- **Where:** `raptor.py:813-842` (`summarize` appends its summary to `chunks` when its own LLM call
  returns) under `asyncio.gather` of all clusters of a layer (`raptor.py:904-909`).
- **Effect:** with fixed clusters, the order of the next layer's nodes (and so its embeddings matrix,
  UMAP input order and clustering, and the stored row order) depends on which model call finished first.
- **Fix in the fork:** collect `(cluster index, result)` from `gather` and append in cluster order.
- **Lab boundary:** not fixed in the lab; part of the same re-vendor as F-R-1.

## F-R-3 — RAPTOR leaves: a silent 1024-chunk cap that includes the TOC row and disabled rows (2026-10-08)

- **Where:** `rag/svr/task_executor_refactor/raptor_service.py:312,339` calls
  `settings.retriever.chunk_list(doc_id, ..., sort_by_position=True)` with the default `max_count=1024`
  (`rag/nlp/search.py:2729-2775`); the condition excludes only `artifact_group_kind`.
- **Effect:** a document with more than 1024 chunks gets a tree over its first 1024 positions only, with
  no warning (production's largest document has 32,384 chunks: about 3% covered). The TOC row (a JSON
  title list, `available_int` 0) and rows of a disabled state become leaves and are summarized.
- **Fix in the fork:** page through all chunks (`retrieve_all=True`) or log the truncation, and exclude
  `toc_kwd` rows; decide whether unavailable rows are leaves.
- **Lab boundary:** mirrored exactly (same leaf rule) and recorded.

## F-Q-3 — The refactored task executor writes no text sparse vector; new documents lose the sparse retrieval leg (2026-10-08)

- **Where:** production runs the refactored executor by default (`rag/svr/task_executor.py:3268`,
  `TE_RUN_MODE` default `"0"`; unset in `ragflow_test`). Its embedding step
  (`rag/svr/task_executor_refactor/embedding_service.py:61-117`, `EmbeddingUtils.attach_vectors`) attaches
  only the dense `q_<dim>_vec`. Only the legacy `embedding()` attaches `q_sparse_vec` from
  `encode_sparse` (`rag/svr/task_executor.py:2176-2191`, also `:2305`), and chunk edits do
  (`api/apps/restful_apis/chunk_api.py:107-113`). Invariant 169 (`3ce39fb67`, 2026-10-01) changed the legacy
  path and recreated stored vectors with `scripts/migrate_text_sparse_space.py`; its doc says the recreated
  vectors "agree with ordinary ingestion" (`docs/develop/text_sparse_space_migration.md:16`), which holds
  only for the legacy executor.
- **Effect:** with `qdrant.sparse_model: token` (production `service_conf.yaml:51`), retrieval fuses dense
  and token-sparse legs (`rag/nlp/search.py:1540-1544`). Points of documents parsed by the refactored
  executor carry an empty sparse vector, so they never score in the sparse leg; the same query ranks old
  and new documents differently, and a reparse silently removes a document's sparse vectors. Production's
  executors were restarted on 2026-10-01 after the migration. Read-only check (2026-10-08, 2,000 points of
  the main collection): every point of a document (76 documents, all `run=3`) carries a non-empty sparse
  vector in the 2**32 space (max index 4,294,945,381), i.e. the migration ran; empty sparse vectors occur
  only on points without `doc_id` (1,511 of 2,000, non-document rows). No production document is affected
  yet — the next parse or reparse will be.
- **Lab evidence:** `docs/develop/audits/go_query_seam_20261008/sparse_ingest_probe.py` runs the vendored
  `EmbeddingService.embed_chunks` (identical to P1 HEAD) offline with `sparse_model: token` active and a model
  whose `supports_sparse()` is true: the chunk gets `q_4_vec` only, no `q_sparse_vec`. Production read-only:
  recent points (2026-09-24/27) carry non-empty sparse vectors (recreated or legacy-written).
- **Fix in the fork:** attach `encode_sparse(build_sparse_text(title, content))` in the refactored
  `EmbeddingService.embed_chunks` exactly as the legacy `embedding()` does, with a test on the refactored
  path; then re-run the migration's `--recreate-missing` for documents parsed since the switch.
- **Lab boundary (until 2026-10-11):** the lab's index mode kept `settings.QDRANT.sparse_model` empty and so
  wrote no text sparse vector — the same rows the refactored executor wrote. The query seam ran with
  `sparse_model: token` to rank like production.
- **Status: fixed.** In the fork by `d0cfeec38` (invariant 171: every refactored-executor writer attaches the
  text sparse vector; production runs it since the 2026-10-08 08:32 executor restart, review N5 of
  `go_sparse_revendor_20261008/review_gate_sv_plan_v2.md`). In the lab by Gate SV: re-vendored in SV-b
  (`0c32b2550`), and since SV-c+SV-d (`go_sparse_revendor_20261008/sv_cd_report.md`) index mode runs with
  production's triple for the whole call, so lab ingestion writes the fork's text sparse vectors (the TOC
  row's re-encoded, admitted by the gateway's shape rule, L28). Datasets ingested before the deploy keep empty
  vectors until re-parsed (SV-e).

## F-OCR-1 — English books are OCR'd as Arabic by the image-script override (2026-10-08)

- **Where:** `deepdoc/parser/ocr_language.py:632-676`: when Tesseract OSD on the sampled page images names a
  script other than the native text's, a single-candidate script (Arabic → `ar`) resolves with confidence
  1.0 and forces full-page OCR with `ara+eng` (`force_full_page_ocr=True`), discarding the native text layer.
- **Effect:** production executor logs (2026-09-03..10-05, `/ragflow-src/logs`) record about 175 ranges as
  `ar via image_script_override` against 219 `en via native_text` — all KBs are English; e.g. task
  `0895d388b5f811f186c4650caf3b71d3`, "Chinese Herbal Medicines" (`eb0351a4…`), pages 13-24, 2026-09-21. The
  cost is full-page OCR instead of the native text on those ranges (slower; text quality depends on OCR).
  Harm checked read-only on the stored parse of that document (2026-09-24, refactored executor): the sampled
  chunk text on the affected pages is clean English, no Arabic-script characters, and no page block of the
  document holds Han characters either, so no text loss was observed in this sample.
- **Fix in the fork:** do not let an image-script detection override a confident native-text language
  without a second signal (e.g. require the OSD script on several samples, or a minimum share of non-Latin
  glyphs), and log the OSD evidence that triggered it.
- **Lab boundary:** the vendored detection is byte-identical and runs unchanged; mirrored.

## F-SET-8 — Dataset create/update write unvalidated top-level `ext` keys into the dataset row (2026-10-08, security)

- **Where:** `CreateDatasetReq.ext` / `UpdateDatasetReq.ext` accept any dict (`api/utils/validation_utils.py:768`);
  the services merge it into the request after validation (`api/apps/services/dataset_api_service.py:326,348` create,
  `:585,607` update) and pass the request to `KnowledgebaseService.create_with_name(**req)` — where the extra keys are
  spread after the server-set fields (`api/db/services/knowledgebase_service.py:490-497`) — and to
  `KnowledgebaseService.update_by_id(kb.id, req)` (`dataset_api_service.py:794`).
- **Effect:** an authenticated API client can set dataset columns that the server is meant to own (ownership and
  creator fields, counters such as `chunk_num`, status) and can replace `parser_config` without the typed validation.
  Consequences include bypassing the vision-change guards (they read the counters) and attributing a dataset to a
  different owner. The fork UI does not send a top-level `ext` (it uses `parser_config.ext`), so ordinary UI use does
  not trigger it; any API key can. Found by code reading in the lab's Gate F review (round 1, F1); not exercised.
- **Fix in the fork:** accept only a closed set of keys from top-level `ext` (or drop it), and re-validate after the
  merge; never spread request keys after server-set fields.
- **Lab boundary:** not mirrored — the lab's settings gate accepts only a closed key set (recorded deviation).

## F-Q-4 — Multi-dataset retrieval silently drops the vision branch when the datasets' vision settings differ (2026-10-08)

- **Where:** `rag/nlp/search.py:439-441` (`_resolve_vision_context`): if the selected datasets disagree on
  `vision_retrieval_id`, sparse mode or sparse model id, it logs a warning and returns "no vision".
- **Effect:** a chat or retrieval over two vision datasets on different models answers text-only with code 0 —
  contrary to the fork's own invariant 2 ("retrieval never silently drops the vision branch").
- **Fix in the fork:** retrieve each vision group with its own model and fuse, or refuse with a named error.
- **Lab boundary:** mirrored in Gate Q1 with a golden (code read; not exercised in production).

## F-Q-8 — The grounding vision-vector read requires a field no stored point has, and crashes when it is present (2026-10-08)

- **Where:** `rag/nlp/search.py` around `:812`: the read needs `image_width`; 0 of 8 production and 0 of 6 lab vision
  collections carry it. When present, `get_fields` returns it as a string and the arithmetic raises `TypeError`, failing
  the whole request (code 100).
- **Effect:** unreachable on current data; the first deployment that stores `image_width` breaks retrieval.
- **Evidence:** Gate Q1 inventory (`go_query_seam_20261008/q1a/inventory.md`, branch V4).
- **Fix in the fork:** keep numeric payload types in `get_fields` (or cast), and store the field at ingest if grounding
  needs it.

## F-Q-9 — `use_kg` path catches a non-existent exception class (2026-10-08)

- **Where:** the knowledge-graph retrieval path catches `json_repair.JSONDecodeError`, which exists in neither
  production's json_repair 0.35.0 nor the lab's 0.60.1; the `except` clause itself raises `AttributeError` when reached.
- **Evidence:** Gate Q1 inventory, branch R2. `use_kg` is off on every production dialog.

## F-Q-10 — Team retrieval orders tenants by Python set hash (2026-10-08)

- **Where:** `api/apps/restful_apis/chunk_api.py:532` (`tenant_ids = list(set(...))`), used by
  `retrieval_by_children` (`rag/nlp/search.py:2889,2908`, `idx_nms[0]`) and the collection order.
- **Effect:** with datasets of several tenants, parent chunks are looked up in an arbitrary tenant's collection and
  the collection order varies per process (no `PYTHONHASHSEED` in production).
- **Fix in the fork:** keep the request order (or sort), and look parents up in the child's own collection.

## F-Q-11 — A `meta_data_filter` with an unknown or missing method returns an empty answer (2026-10-08)

- **Where:** `common/metadata_utils.py` `apply_meta_data_filter` falls through to `return doc_ids` (`[]`) for a truthy
  filter whose method is none of disabled/auto/semi_auto/manual; the retrieval route then filters by `doc_id` match-any
  `[]`, which matches nothing.
- **Effect:** a typo in the method silently yields no results instead of an error. (`disabled` itself is correct: it
  keeps the caller's scope.)
- **Fix in the fork:** validate the method (refuse unknown values).
- **Lab boundary:** refused by name in Gate Q1.

## F-SET-9 — Dataset update applies vision side effects before checks that can still refuse (2026-10-08)

- **Where:** `api/apps/services/dataset_api_service.py:652-731` (sparse-vector wipe, quantization change) run before
  `:735-794` (chunk-method change, model re-verify, name uniqueness, embedding check, write).
- **Effect:** a request refused later (e.g. duplicate name, unavailable model) has already wiped the dataset's sparse
  vectors or changed its quantization, while the stored config is unchanged.
- **Fix in the fork:** run every check first, then the store steps, then the write.
- **Lab boundary:** refusals first (Gate F); recorded deviation.

## F-SET-10 — Document PATCH writes the config before the reparse can refuse (2026-10-08)

- **Where:** `api/apps/restful_apis/document_api.py:349` writes the parser config; the reset afterwards refuses while the
  prior parse is active (`api/apps/services/document_api_service.py:124-131`).
- **Effect:** the refused request still changed the stored config (e.g. a new `ocr_override`); a retry sees no change and
  never triggers the reparse the user asked for.
- **Fix in the fork:** check the reparse precondition before writing.
- **Lab boundary:** precondition first (Gate F); recorded deviation.

## F-Q-12 — Retrieval highlight markup depends on the process hash seed and can nest (2026-10-08)

- **Where:** the `highlight` path of `rag/nlp/search.py` orders query terms through a set; the `<em>` markup follows that
  order.
- **Effect:** the same request highlights differently per process; under some seeds the markup nests `<em>` inside
  `<em>`. Equal-score ties between datasets of different tenants are likewise ordered by the tenants' `set()` order
  (extends F-Q-10).
- **Evidence:** Gate Q1 goldens (`vision_sidecar/testdata/q1_retrieval_goldens.json`, cases marked `exact: false`), runs
  under `PYTHONHASHSEED` 1–14.
- **Fix in the fork:** order highlight terms deterministically (e.g. by length, then text) and merge overlapping spans.
- **Lab boundary:** the same mechanism is PB-2 (F-Q-20) in `production_bug_register.md`, fixed in the lab by
  `c1c88e247` (ordered highlight keywords; the highlight goldens are now exact).

## F-Q-13 — Any error text containing "401" becomes an HTTP 401 Unauthorized (2026-10-08)

- **Where:** `api/utils/api_utils.py` `server_error_response`: an exception whose `repr` contains `"401"` or
  `"unauthorized"` is answered as HTTP 401 `{code: 401, message: "Unauthorized"}`.
- **Effect:** a "model not found" error for a model id that happens to contain the digits `401` (hex ids do, about 0.7%
  of 32-character ids) is reported to the client as an authentication failure, and the real cause is lost.
- **Evidence:** Gate Q1 goldens (`vision_sidecar/testdata/q1_retrieval_goldens.json`, model-resolution cases).
- **Fix in the fork:** map 401 only from an explicit status/code attribute, never from message text.

## F-SET-1 — A document chunk-method change without settings resets the document's settings to method defaults (2026-10-08)

- **Where:** `api/apps/restful_apis/document_api.py` (PATCH with `chunk_method`, no `parser_config`) →
  `api/apps/services/document_api_service.py:75-105` (`update_chunk_method`) → `DocumentService.update_parser_config`
  merges `get_parser_config(method)` over the stored config (`api/db/services/document_service.py:1409-1429`).
- **Effect:** the method defaults overwrite the stored keys: `enable_vision_rag` becomes `false` (an explicit opt-out
  the executor honours), Docling returns to DeepDOC, chunk size and RAPTOR/GraphRAG flags reset. Fires even when the
  method is unchanged. The fork UI always sends the full form, so only API/SDK callers hit it; the dataset-level path
  preserves the vision keys for this reason.
- **Fix in the fork:** keep the stored keys; add only defaults the stored config lacks.
- **Lab boundary:** fixed in the lab in Gate F (the stored keys are kept on a chunk-method-only document PATCH;
  `go_migration_execution.md`, Gate F), recorded deviation.

## F-SET-11 — `audio` passes dataset validation but has no default config (2026-10-08)

- **Where:** `api/utils/validation_utils.py` accepts `chunk_method: audio`; `api/utils/api_utils.py` `get_parser_config`
  has no `audio` entry and raises `KeyError`.
- **Effect:** creating an `audio` dataset, or switching one to `audio` without a `parser_config`, fails with a server
  error instead of a validation message. A switch that carries a non-empty `parser_config` skips `get_parser_config`
  and is saved (`dataset_api_service.py:735, 794`).
- **Fix in the fork:** add the method's defaults or reject it in the validator.

## F-Q-14 — Non-English datasets are stemmed in their language at ingest but in English at query time (2026-10-08, dormant)

- **Where:** ingestion sets the tokenizer language from the parser (`chunk_builder.py:111` → `rag/nlp/__init__.py:427,
  1123`); the query path never calls `set_language` (`rag/nlp/query.py`, `rag/nlp/search.py`, `api/`), so queries
  tokenise and stem in English.
- **Effect:** for a German or Dutch dataset, stored lexical/sparse terms and query terms use different stems; the
  lexical and sparse legs lose matches. Dormant: all production datasets are English.
- **Fix in the fork:** set the query tokenizer language from the dataset(s) being searched.

## F-Q-15 — Tokenizer language is process-global state: wrong language for titles, migrations and concurrent tasks (2026-10-08)

- **Where:** `rag/app/naive.py:1182` tokenises `title_tks` before the first `set_language` of the task (it inherits the
  previous task's language); `migrate_text_sparse_space.py` (`--recreate-missing`, `--verify`) and the `text_lexical`
  migration never set it (always English); the executor runs `MAX_CONCURRENT_TASKS` (2 in production) tasks on one
  shared tokenizer (suspected interference). Added 2026-10-11 (Gate SV-a): `set_language` changes nothing for a
  language without a Snowball stemmer (infinity `rag_tokenizer.py` `set_language`: Chinese, Japanese, Korean and every
  language outside `_SNOWBALL_LANGUAGE_MAP`), and `naive.chunk` maps an empty language to "Chinese" (`naive.py:1162`),
  so such a task stems its ASCII words in the previous task's language.
- **Effect:** non-English documents can get title tokens, migrated vectors and (under concurrency) chunk tokens in the
  wrong language. A Chinese task after a German task stems its ASCII words in German (sparse, `text_lexical` and
  full-text terms). Dormant while all datasets are English.
- **Fix in the fork:** pass the language explicitly to tokenisation instead of mutating a process-global tokenizer.

## F-SET-12 — Resetting a document's enrichment override to "inherit" is never saved (2026-10-08)

- **Where:** document PATCH with `parser_config_reset_keys`: `apply_enrichment_override_reset` removes the keys from the
  merged dict only (`api/apps/services/document_api_service.py`); `DocumentService.update_parser_config` re-reads the row
  and only adds or overwrites keys (`api/db/services/document_service.py:1409-1429`), so the stored overrides survive;
  the backfill trigger then decides on the stale value.
- **Effect:** "reset to inherit" in the enrichment override dialog reports success and changes nothing.
- **Evidence:** Gate F golden (`vision_sidecar/testdata/fork_settings_golden.json`, enrichment reset cases), code reading
  confirmed by the F-a review; not exercised live.
- **Fix in the fork:** delete the reset keys from the stored row.
- **Lab boundary:** fixed in the lab in Gate F (the reset is persisted), recorded deviation.

## F-SET-13 — Writing a document config without RAPTOR settings deletes the stored RAPTOR settings (2026-10-08)

- **Where:** `DocumentService.update_parser_config` drops the stored `raptor` whenever the written config has no truthy
  `raptor` (`api/db/services/document_service.py:1427-1428`). Reached from the vision-settings propagation to unparsed
  documents (`api/apps/services/dataset_api_service.py:216-220`), the document metadata-config PUT
  (`api/apps/restful_apis/document_api.py:1365`) and `update_chunk_method` defaults.
- **Effect:** a dataset vision-settings change, or a metadata-config save, silently removes per-document RAPTOR
  settings.
- **Fix in the fork:** delete `raptor` only when the caller explicitly clears it.
- **Lab boundary:** fixed in the lab in Gate F (the merge never deletes `raptor` implicitly), recorded deviation.

## F-SET-15 — A dataset created with any `parser_config` gets sparse vision retrieval turned off (2026-10-10)

- **Where:** `api/apps/restful_apis/dataset_api.py:148` dumps the create request with `exclude_unset=False`, so a body
  with any `parser_config` carries the model's defaults `vision_sparse_mode: "off"` and `vision_sparse_model_id: null`;
  in `create_with_name` (`knowledgebase_service.py:499`) these win over `get_parser_config`'s environment defaults
  (`VISION_SPARSE_MODE=sentence_transformers`, `VISION_SPARSE_MODEL=naver/splade-v3-distilbert`). A body without
  `parser_config` gets the environment defaults.
- **Mechanism:** `validation_utils.py:115` dumps with `model_dump(by_alias=True, exclude_unset=False)`, which emits the
  `ParserConfig` defaults `vision_sparse_mode="off"` and `vision_sparse_model_id=None` (`validation_utils.py:595-596`);
  `get_parser_config` deep-merges them over the environment defaults (`api_utils.py:454-455`), and `deep_merge` lets
  `None` override (`api_utils.py:735-743`); `create_with_name` stores the result (`knowledgebase_service.py:499`).
- **Effect:** two datasets created through the same route get different sparse vision settings depending on whether the
  client sent any `parser_config` key; such a dataset has hybrid sparse vision retrieval off unless someone turns it
  on. The fork UI's create dialog sends no `parser_config`: it submits `name`, `parseType`, `embedding_model` and the
  chunk method (or `pipeline_id`) (`web/src/pages/datasets/dataset-creating-dialog.tsx:104-109`), passed unchanged
  through `pages/datasets/hooks.ts:34` and `hooks/use-knowledge-request.ts:355` to `kbService.createKb`. UI-created
  datasets therefore get the environment defaults; only API clients that send a `parser_config` (or a caller not
  identified) are affected.
- **Evidence:** Gate F-e real-worker integration run (`f_e_report.md` lines 48-50; the lab reproduces both outcomes).
  Production, read-only (2026-10-10, active datasets): 13 with `sentence_transformers`/`naver/splade-v3-distilbert`,
  2 with mode `off` and no model (vision off), 1 with mode `off` but a model and vision on, 9 without the keys. Which
  route created the three `off` datasets was not established.
- **Fix in the fork:** dump the create request with `exclude_unset=True` for `parser_config` (or apply the environment
  sparse defaults after the dump), and decide whether the three `off` datasets should be switched.
- **Lab boundary:** the lab mirrors the fork (both outcomes pinned in F-e); not changed in the lab.

## F-SET-14 — A dataset update's `auto_metadata_config` maps fields the validated model never has (2026-10-08)

- **Where:** `api/apps/services/dataset_api_service.py:584-600` (update) and `:328-343` (create) read `fields` and
  `enabled` from `auto_metadata_config`; the validated `AutoMetadataConfig` dump only carries `metadata` and
  `built_in_metadata`.
- **Effect:** any non-empty validated `auto_metadata_config` on a dataset update writes `parser_config.metadata = []`
  and `enable_metadata = true`, discarding the requested schema. On create the request is dumped with
  `exclude_unset=False` (`dataset_api.py:148`), so even `auto_metadata_config: {}` dumps to
  `{"metadata": [], "built_in_metadata": []}`, which is truthy and has the same effect.
- **Evidence:** Gate F golden (`vision_sidecar/testdata/fork_settings_golden.json`, "update_dataset ext +
  auto_metadata_config block" cases); not exercised live.
- **Fix in the fork:** map the model's actual fields (`metadata`, `built_in_metadata`).
- **Lab boundary:** `ext.auto_metadata_config` is refused in Gate F; the body's `auto_metadata_config` path belongs to the
  metadata gate (decided there).

## F-Q-16 — Visual-graph neighbour expansion ignores `document_ids` (2026-10-09)

Numbered F-Q-13 until 2026-10-10 (that number is the 401 defect above); records written before then call it F-Q-13.

- **Where:** `rag/nlp/search.py` `Dealer._expand_visual_neighbors` (the relation search carries no `doc_id`, and
  `dataStore.get_points_payloads(neighbor_ids, …)` fetches by id without a filter; the function never receives the
  request's `doc_ids`).
- **Effect:** with `visual_graph_enabled` and `visual_graph_neighbor_k > 0`, a retrieval restricted to `document_ids`
  appends `visually_similar` neighbours from other documents of the same dataset, and their source chunks are hydrated
  into the answer: the answer carries chunks of documents the request excluded.
- **Evidence:** production TCM: 11,178 of 41,237 `visually_similar` relations join figures of two documents
  (read-only probe, 2026-10-09; 195 of them list only one document in `source_id`, a second small gap); lab golden "VG2 visual-graph neighbours with document_ids [DV]" records the fork appending the
  cross-document neighbour (`vision_sidecar/testdata/q1_retrieval_goldens.json`).
- **Fix in the fork:** pass `doc_ids` into `_expand_visual_neighbors` and drop neighbours outside them before choosing
  (`neighbor_point_ids`) and before fetching.
- **Lab vs this fix:** the lab drops cross-document neighbours after they were chosen (their slot stays empty);
  the fix above filters before choosing and refills the slot, so the two answers diverge until the lab takes
  production's fix by a re-vendor.
- **Lab:** fixed at the read gateway (S25 answers drop points of other documents under a document restriction;
  `internal/forkquery/gateway.go` `serveNeighbours`, `q1vg_plan.md`); pinned by `TestNeighbourFetchIsCheckedAfterTheRead`
  and the sidecar worker test `test_vg2_cross_document_neighbour_under_document_ids_is_dropped`.

## F-Q-17 — Session delete with a `null` id deletes nothing and reports success (2026-10-10, corrected the same day)

- **Where:** `api/apps/restful_apis/chat_api.py` `delete_sessions` (`DELETE /chats/<chat_id>/sessions`, `:1229-1278`,
  ragflow_p1 `84dca6173`): each element of the request's `ids` reaches peewee as sent. The ownership check is
  `ConversationService.query(id=sid, dialog_id=chat_id)` (`:1252`), then `get_by_id(sid)` (`:1255`), the upload
  blobs of the found session are removed (`:1263`), and `ConversationService.delete_by_id(sid)` (`:1266`;
  `common_service.py:337-343`: `delete().where(id == pid)`).
- **Effect:** for a `null` id, `DataBaseModel.query` drops the `None` filter (`db_models.py:281-282`), so the
  ownership query matches every session of the chat; `get_by_id(None)` finds nothing and `delete_by_id(None)`
  deletes no row (`id IS NULL`), yet the id counts as deleted and the route answers success (code 0 `True`, or
  `Partially deleted …` beside other errors). Nothing is deleted. This needs at least one session in the chat:
  in an empty chat the ownership query returns `[]` (`db_models.py:303-314`), the check takes its not-owned
  branch (`chat_api.py:1251-1254`) and the route answers `The chat doesn't own the session None`, as the lab does.
- **Fix in the fork:** refuse a `null` element of `ids` (answer it as not owned) before the lookup.
- **Lab boundary:** recorded deviation. The lab looks a `null` id up as `None` among this chat's sessions and
  answers `The chat doesn't own the session None` (`internal/service/chat_session.go` `sessionIDsFromValue`);
  pinned by `TestDeleteSessionsNonStrIDDeviations` (review_round9.md "Fix round 10").
- **Correction (review_round9 finding 1):** the first version of this entry also said that an int or bool id is
  compared numerically by MySQL (`'7abc…' = 7`) and deleted without the chat filter, possibly across chats or
  with error 1292 under strict `sql_mode`, and proposed a `dialog_id` filter on the delete. That was wrong and is
  removed. Peewee converts the value by the field's type before MySQL sees it: `Conversation.id` is a
  `CharField` (`db_models.py:1512`); `Node._coerce = True` (fork venv peewee 3.19.0, the `uv.lock` pin,
  `peewee.py:755`), so `Expression.__sql__` uses the left field's `db_value` as the converter (`:1563-1565`);
  `Field.db_value` calls `adapt` (`:4845-4846`) and `_StringField.adapt` returns `str(value)` (`:4996-5002`;
  `CharField` subclasses it, `:5008`). `id == 7` is sent as `WHERE id = '7'`, a string comparison: `'7abc…'`
  does not match, and `delete_by_id` deletes only the id the chat-scoped query has just found (`True` is sent as
  `'True'`, `1.5` as `'1.5'`). The constant query `SELECT '7e2b'=7, '7abc'=7, '7'=7` (`0 1 1`, rf-mysql-1) is
  true of MySQL, but the ORM never issues such a comparison.

## F-Q-18 — `migrate_text_sparse_space.py --verify` fails on every document parsed after the migration (2026-10-11)

- **Where:** `rag/utils/text_sparse_migration.py` `TextSparseSpaceMigrator.verify` refuses while any point in scope
  lacks the migration stamp `sparse_space_int`; inv-171 ingestion never writes that stamp (production's own
  2026-10-11 Feinberg points carry none). The script scopes through fork SQL (`successful_document_ids` reads
  `document.run`).
- **Effect:** after the migration, `--verify` fails with "N points remain pending" as soon as one new document is
  parsed, although its vectors are correct (lab, Gate SV acceptance: the O1 document's 45 points are pending 45 and
  equal to the encoder 45/45). The check cannot tell a correct new point from an unmigrated one.
- **Evidence:** `docs/develop/audits/go_sparse_revendor_20261008/sv_acceptance_report.md` step 2,
  `sv_acceptance_evidence/step2-o1/forkverify-o1.json`.
- **Fix in the fork:** stamp `sparse_space_int` at ingest, or have `verify` re-encode and compare unstamped points
  instead of refusing them.
- **Lab boundary:** the lab does not run the script; Gate SV's vector oracle (`vision_sidecar/harness/sv_vector_oracle.py`)
  is the check.

## F-ADM-1 — The admin bootstrap password file is written through a symlink and keeps an existing file's mode (2026-10-10)

- **Where:** `admin/server/auth.py:189` (`_write_bootstrap_password_file`, ragflow_p1 `84dca6173`, last changed in
  `706e87af9`; the admin server is not vendored): `os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)` on
  `<project base>/logs/admin_bootstrap_password.txt`.
- **Effect:** the open follows a symlink at the target and applies 0600 only when it creates the file. Whoever can
  write the logs directory (a host user owning the stock `./ragflow-logs` bind mount, or any in-container writer of
  `/ragflow/logs`) can plant a symlink to a file they can read (the generated admin password lands there) or to
  another file (the root-run admin server truncates it), or pre-create a 0644 file that then holds the password,
  while the log says "(mode 0600)".
- **Evidence:** lab review `go_query_seam_20261008/review_admin_bootstrap.md` #1; the lab's old port with the same
  flags fails `TestBootstrapPasswordFileReplacesWhatThePathNames` (all three cases).
- **Fix in the fork:** write a new file in the same directory with `O_WRONLY | O_CREAT | O_EXCL`, 0600, fsync it
  and `os.replace` it over the target; remove the temporary file on failure.
- **Lab boundary:** fixed in the lab (`replaceWithPrivateFile`, `internal/admin/bootstrap.go`), recorded deviation in
  L33.

## F-ADM-2 — A failed tenant step at admin bootstrap leaves a superuser whose generated password is lost (2026-10-10)

- **Where:** `admin/server/auth.py:217-219,284-301` (`init_default_admin`, `add_tenant_for_admin`, ragflow_p1
  `84dca6173`): `UserService.save`, then `TenantService.insert` and `UserTenantService.insert`, with no transaction;
  the password file is written only after both.
- **Effect:** if the tenant or membership insert fails, the superuser row stays, the generated password is never
  written, and the next start finds the superuser, backfills the tenant and says nothing about the lost password.
  A failed membership insert also leaves a tenant without its owner membership, and a later start does not repair
  it (the backfill checks only the tenant row).
- **Evidence:** lab review `go_query_seam_20261008/review_admin_bootstrap.md` #2; code reading, not exercised in
  production.
- **Fix in the fork:** create user, tenant and membership in one `DB.atomic()` block (and the backfilled tenant and
  membership in another).
- **Lab boundary:** fixed in the lab (two `dao.DB.Transaction` blocks in `internal/admin/bootstrap.go`), pinned by
  `TestBootstrapTenantFailureLeavesNoSuperuser` and `TestBootstrapBackfillFailureLeavesNoTenant`, recorded deviation
  in L33.

## F-SET-16 — A failed vision store step on dataset update is logged and the new settings are saved anyway (2026-10-11)

- **Where:** `api/apps/services/dataset_api_service.py:666-680` (sparse-vector wipe: each collection's
  `delete_sparse_vectors_by_kb` in its own `try/except` that only logs) and `:705-716` (`set_vision_quantization` in a
  `try/except` that only logs); the update is stored afterwards (`:792`).
- **Effect:** when Qdrant refuses or is unreachable, the dataset's stored vision settings no longer describe its vision
  collection: after a failed wipe the old sparse model's vectors stay beside the new model's, after a failed
  quantization change the collection keeps the old mode while the settings report the new one. Nothing tells the user;
  a retry with the same settings is no change and never repeats the step.
- **Fix in the fork:** treat a store-step failure on an existing collection as a failed update (answer an error, store
  nothing), as the steps are idempotent; keep "collection absent" as done.
- **Lab boundary:** Gate F-f refuses the update by name (`fork_vision_store`) and stores nothing; recorded deviation
  (`gate_f_plan_v2_3.md` F5/V22-6).

## F-SET-17 — A vision-setting change is not applied to an existing collection when the dataset has no chunks or vision is off (2026-10-11)

- **Where:** `api/apps/services/dataset_api_service.py:652-731`: the sparse wipe and the quantization change run only
  when the stored config has vision on (`if old_vision:`), and a model change on a dataset without chunks has no store
  step at all; `rag/utils/qdrant_conn.py:1032-1071` (`create_vision_idx`) then reuses an existing vision collection
  when both multivectors exist, without comparing vector sizes or quantization.
- **Effect:** a dataset whose documents were all deleted (chunk count 0) but whose per-dataset vision collection
  remains, or whose settings were changed while vision was off, keeps a collection built for the old model or
  quantization; the next vision ingest writes into it as if it matched the new settings (a vector of another size is
  refused by Qdrant mid-ingest; a quantization mismatch is silent). Mechanism VERIFIED in source; no production
  dataset was probed for this state.
- **Fix in the fork:** on a change of model, sparse settings or quantization, drop an existing collection that holds no
  chunk of the dataset (or compare the collection's schema with the settings at `create_vision_idx` and refuse a
  mismatch).
- **Lab boundary:** Gate F-f drops an existing per-dataset collection when the dataset has no chunks and its recorded
  settings differ from the new ones (or vision is turned off), and reconciles `fork_dataset_profile.vision_settings`
  with every change; the gateway refuses a range whose settings differ from the record (L26).

## Further candidates from the Gate F and OCR maps (report only; not fixed in the lab unless stated)

Recorded in the maps below and not repeated in full there; listed here so this file is the complete list. Each is
from reading the code unless a production count is given.

From `go_fork_settings_20261008/fork_settings_map.md` §6.3:
- **F-SET-2:** the typed dataset validation is bypassed by the UI's `ext` envelope: a value an API client is refused
  (e.g. `overlapped_percent` 0.05, stored on production's two largest datasets) is accepted from the UI; `ocr` and
  `ocr_override` are validated only when sent top-level.
- **F-SET-3:** `UpdateDatasetReq` validates the partial request, so `{"parser_config": {"enable_vision_rag": true}}`
  is refused with the model-selection error although the stored config has a model (`validation_utils.py:660-664`).
- **F-SET-4:** `update_dataset` has no chunk-count guard on an embedding-model change (`dataset_api_service.py:769-778`;
  only the separate `embedding/check` route, which the UI calls). Not verified against the UI flow.
- **F-SET-5:** a dataset update whose request lacks a truthy `parent_child.use_parent_child` writes
  `children_delimiter = ""` and `enable_children = False`, which the deep merge stores over the saved values
  (`dataset_api_service.py:617-626`); an API update of `chunk_token_num` alone clears parent-child settings.
- **F-SET-6:** `ParserConfig.ext` is stored as a literal key on documents (121 production documents, 51 non-empty)
  while its content is also merged top-level, so one key can hold two diverging values.
- **F-SET-7:** `layout_recognize: false` stored on 2 production documents (origin unknown).

From `go_ocr_multilang_20261008/ocr_multilang_map.md` ("Fork-defect candidates"):
- **F-OCR-2:** `document_api.py:349` saves the OCR override before the reset, and the reset refuses FAIL/CANCEL
  documents that still have task rows (`document_api_service.py:126-131`) — exactly the `OCR_REVIEW_REQUIRED` state:
  the override is saved, an error is returned, and the document is not reset.
- **F-OCR-3:** the dataset language is passed as the OCR language hint (`chunk_builder.py:111`,
  `docling_parser.py:1380`); a "Chinese" dataset becomes `zh-Hans` and resolves every Han document as simplified
  without review (`ocr_language.py:298-300`, `644-645`, `709-710`). Latent: all production datasets are English.
- **F-OCR-4:** `normalize_ocr_config` turns unknown modes and policies into `auto` silently (`ocr_config.py:42-44`,
  `57-59`); only the REST validator guards typos.
- **F-OCR-5:** `docling_parser.py:1396` stores `ocr_provenance` that nothing reads; `scan_policy=never` also disables
  OCR for an explicit language (`ocr_language.py:570-579`); dataset `ocr.mode` accepts `inherit`, which the resolver
  downgrades (`validation_utils.py:519`, `ocr_config.py:93-94`). Minor; partly by design.

