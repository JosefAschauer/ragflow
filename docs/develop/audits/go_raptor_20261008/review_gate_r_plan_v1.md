# Review — Gate R plan v1 (2026-10-08)

Reviewer: codex gpt-6.1-sol (profile: default), read-only, every finding re-verified against the code by
the Claude reviewer agent, which added findings 12, 15, 16 and 19–25 and extended 1, 3, 4, 5, 6, 13, 14 and 18.
Target: `gate_r_plan_v1.md` at `101561d0c`. Anchors: `vendor:` = `vision_sidecar/vendor`, `P1:` =
`git -C /home/jo/rf/ragflow_p1 show HEAD:<path>`. No file other than this one was written. No model was called.

## Findings

### 1. High — R3 admission checks the pre-conversion row shape. The gateway sees Qdrant points.
- Claim (plan:86-88): `available_int` absent; field set exactly the row builder's.
- Evidence: `vendor:rag/utils/qdrant_conn.py:858-907` (`_make_point`): `payload["kb_id"] = dataset_id` (a string,
  not the row's list), `payload.setdefault("available_int", 1)`, vectors moved out of `q_<dim>_vec` into named
  vectors, `text_lexical` added and the lexical generation marker field added to the payload, and the point id mapped
  through `_to_qdrant_point_id`. The gateway validates REST envelopes (`internal/ingestion/forkindex/gateway.go:711-735`).
  The row may also carry `pagerank_fea` (`vendor:rag/svr/task_executor_refactor/raptor_service.py:425-426`, `ctx.pagerank`).
- Failure: every real summary is refused (`available_int=1` is present).
- L15 interplay: L15 requires `available_int` 0 on ordinary rows of a disabled document. The fork's KB-level insert never stamps
  summaries, because `ctx.doc_id` stays `graph_raptor_x` (`vendor:rag/svr/task_executor.py:333-339`;
  `chunk_service.py:352-362` returns early for the fake id). A document disabled after queueing still gets
  `available_int=1` summaries.
- Fix: pin admission against recorded fork REST bodies, as in Gate T: `available_int == 1` always, `kb_id` a string,
  the lexical marker, optional `pagerank_fea` equal to the KB's pagerank, storage-id mapping. State the disabled-document
  exception to L15 explicitly.
- Status: VERIFIED.

### 2. High — The answer-digest rule is attested by the sidecar. It does not prove where the content came from.
- Claim (plan:89-91): the content must equal "a chat answer this attempt obtained through the Go cache route".
- Evidence: the cache route checks only the model name and a prior miss of this attempt. It stores whatever value the
  sidecar PUTs (`forkindex/llmcache.go:172-214`). The model answer itself travels over the raw TCP egress, which Go
  does not read (L14).
- Failure: the sidecar GETs (miss), PUTs invented text, then upserts that text with a correct id and any vector of the
  right dimension. Every R3 check passes, and the invented answer also poisons the shared 24 h cache.
- Fix: either take answer evidence from a Go-observed boundary (a stub that Go itself runs, or parsing of the forwarder stream; today
  `chat_stub.py` is reached through the L14 raw forwarder, which Go does not parse), or
  record honestly that the rule is a consistency check and not provenance. In both cases, say what binds the vector to
  the content (acceptance 3 checks this only in tests).
- Status: VERIFIED.

### 3. High — "Content minus the fork's cleaning equals a recorded answer" is underspecified and fails on legitimate runs.
- Evidence: `vendor:rag/advanced_rag/knowlege_compile/raptor.py:395-399` cleans after the cache write with a regex,
  not a literal strip. In `For the content length reason, it stopped, continue?` the `?` makes the `e` optional, so the
  regex removes `...continue` (or `...continu`) and leaves the `?` behind. `</think>` stripping happens before the cache
  write (`raptor.py:218-222`), so the cached value is already stripped. Cache failures are swallowed
  (`vision_sidecar/canonical_index.py:678-688`, `LLMCacheAdapters.set`), and so are Go refusals for an oversized value
  (`llmcache.go:201-204`, `cacheValueLimit`) or for stopping. The summary is still produced
  (`raptor.py:224-225`), so Go has no digest for it.
- Failure: a fork-successful summary is refused, which turns a run the fork completes into a failed lab run.
- Fix: Go applies the fork regex verbatim (RE2 accepts it) to each recorded answer. Record digests on GET hits as well
  as PUTs. Define the outcome when the PUT failed (refuse, which is a recorded deviation, or admit on a separate rule).
  Pin the `?` residue.
- Status: VERIFIED (Codex ran a regex probe; the reviewer re-read the pattern).

### 4. High — The upper bound "summaries ≤ leaves − 1 + 1" refuses valid fork output.
- Evidence: each layer only has to shrink by one (`raptor.py:891-899` collapses only when clusters ≥ inputs), and
  singleton clusters are summarized. Measured: 30 leaves gave 19 clusters (`clustering_churn.md:29`). 19 → 12 → 1 is
  then possible, and 32 > 30. Codex ran the unchanged loop with a scripted clusterer: 10 leaves gave layers
  `[10, 9, 8, 1]`, which is 18 summaries. Go also has no defined source for "leaves": the count of rows `chunk_list`
  returned with a vector, at most 1024.
- Fix: bound by the recurrence: Σ over layers of (n_i − 1) until n ≤ 8, then 1; or n(n−1)/2 as a coarse cap. Count
  generated rows, not distinct ids. Define how Go learns the leaf count (from the scroll responses it served).
- Status: VERIFIED.

### 5. High — R4 misstates the fork's counting. The fork credits the whole task to `doc_ids[0]`, additively per task.
- Claim (plan:96-99): per document, "set not added", "Redelivery replaces the phase".
- Evidence: `vendor:.../task_handler.py:479` sets `task_doc_id = doc_ids[0]`, and `:522` credits the aggregate
  `len(chunks)` and tokens of all documents in that file-scope task to it. `credit_task_chunks`
  (`vendor:api/db/services/document_service.py:1230-1253`) sets per (task_id, phase) and adds the delta to the document
  and KB counters. A new `run_index` task id therefore adds again. `delete_index` (`P1:dataset_api_service.py:1515-1543`)
  never subtracts the counts, and a reparse of `doc_ids[0]` resets that document and drops all the credit while the other
  documents' summaries remain.
- Fix: mirror (aggregate onto `doc_ids[0]`, additive across tasks, no decrement on delete_index) or record a deviation
  plus a fork defect (F-R-4 candidate). Either way, correct R4's factual claim and pin it. If you deviate, reconcile with
  L16 (absolute counts per document run).
- Status: VERIFIED.

### 6. High — Committing per document changes the fork's failure boundary and its timeout.
- Evidence: `raptor_service.py:162-212` accumulates every document's rows into `res`. `task_handler.py:465-483` inserts
  only after `run_raptor_for_kb` returns. `run_raptor_for_kb` is `@timeout(3600)` for the whole KB
  (`raptor_service.py:100`). The plan calls `_run_file_level_raptor` per document and so bypasses that timeout.
- Failure: if A succeeds and B hits `RAPTOR_MAX_ERRORS` or the 1 h limit, the fork keeps no new summaries and a rerun
  rebuilds A. The lab keeps A, and a rerun skips A (rerun rule, `raptor_service.py:181-189`). A KB the fork times out at
  1 h completes in the lab.
- Fix: keep compute-all-then-insert with the task-wide 3600 s timeout, or get an operator decision and record the
  deviation with a test. State the budget for the new mode (L28 states one for index mode).
- Status: VERIFIED.

### 7. High — Crash and reclaim leave orphan summaries that permanently suppress regeneration and counts.
- Evidence: the compensation journal is in-process (L15: `Compensate` after `Gateway.Stop`). A Go crash after Qdrant
  commits leaves points behind. On reclaim, `_get_raptor_chunk_methods` finds the builder and the document is skipped
  (`raptor_service.py:181-189`), so no credit is ever applied. The current sweep covers only document-ingestion ledgers
  (`forkPurgeCandidates`/`purgeForkDocument`, `internal/ingestion/service/fork_document.go:293-347`).
- Fix: durable attempt state (generated ids journalled in SQL before forwarding, intended and committed credit),
  recovered before skip evaluation: purge uncommitted ids, then rerun.
- Status: VERIFIED.

### 8. High — Per-document leases do not give one owner for the dataset task.
- Evidence: `claimTask` is process-local (`ingestion_service.go:1182-1192`). The lease is per document
  (`fork_document.go:249-260`, `forkrun/lease.go`). One durable consumer filters `tasks.>` with redelivery back-off from
  5 s and MaxDeliver 16 (`internal/engine/nats/nats.go:264-285`).
- Failure: after a redelivery, two workers advance the same task (progress, settlement, credit) on different documents.
- Fix: a task-wide Kvrocks lease with fenced settlement held across all document steps. Add dataset-task dispatch ahead
  of the existing handling of unknown messages. State what MaxDeliver exhaustion leaves behind (a task stuck in
  (0,1) blocks `run_index` until `delete_index`, as in the fork).
- Status: VERIFIED.

### 9. High — The default-config side effect and the RAPTOR config are read from or written to the wrong table.
- Claim (plan:52-54, 58-61): "Go writes the same JSON through its own KB update"; "effective KB raptor config"; the KB `llm_id`.
- Evidence: L18 (`docs/develop/go_lab_rebase_prompt.md:438-452`) keeps fork configuration in
  `fork_dataset_profile.parser_config`, apart from `knowledgebase.parser_config`, which upstream rebuilds. The runner
  reads `profile.ParserConfig` (`forkrun/runner.go:233`).
- Fix: read `raptor` and `llm_id` from `fork_dataset_profile.parser_config`, and write the default there by replacing
  the whole `raptor` key, as `task_handler.py:436-450` does with `dict.update`, which drops `ext`, `tree_builder` and
  similar keys.
- Status: VERIFIED.

### 10. High — A read-only lookup is mapped to a delete route.
- Claim (plan:76-78): "Stale-summary deletes and `_get_raptor_chunk_methods` → a gateway route `raptor/delete`".
- Evidence: `_get_raptor_chunk_methods` (`raptor_service.py:610-639`) performs two searches. The second is a fallback over
  all rows of the document, ordered by `create_timestamp_flt` with limit 10000. It is also called for `graph_raptor_x`
  (`:168-170`) before any real document.
- Fix: route the lookup through the existing scroll (read) path, and keep `raptor/delete` for
  `delete_raptor_chunks` (`vendor:rag/svr/task_executor_refactor/raptor_utils.py:42-106`) and for
  `_persist_raptor_graph_to_es`'s filter delete (finding 14).
- Status: VERIFIED.

### 11. High — The seam names the wrong unit. `_run_file_level_raptor` only returns rows, and most of the run lives in `_run_raptor`.
- Evidence: insert (`ChunkService.insert_chunks` and its `TaskService.update_chunk_ids` checkpoint,
  `chunk_service.py:306-344,478-536`), cancel rollback (`:495-519`), cleanup deletes, graph persist and credit all live in
  `task_handler.py:474-522`. The plan does not say whether the sidecar runs that code with adapters or Go reimplements
  it. `RaptorService` also needs a `TaskContext`: `progress_cb` (per-document progress is `(x+1)/len(doc_ids)` over the
  full list), `id`, `tenant_id`, `kb_id`, `name` (the doc-name fallback), `pagerank` (→ `pagerank_fea`), `write_interceptor`,
  `language` (`LLMBundle(..., lang=ctx.language)`, `task_handler.py:460`), `kg_limiter` (`:465`), `has_canceled_func` (insert path),
  and `raw_task.type`, `parser_id` and `parser_config` (the `_should_skip_raptor` fallbacks when a document field is
  empty, `raptor_service.py:280-294`). The request lists only "the document row fields".
- Fix: decide which code runs where. The preferred option is to run `_run_raptor`'s body with a named `ChunkService`
  checkpoint adapter. Add a `TaskContext` adapter with each field pinned, plus progress remapping in Go.
- Status: VERIFIED.

### 12. Medium — Import-time binding also covers `has_canceled` and the embed cache.
- Evidence: `raptor.py:25,29-35` bind `has_canceled` (from `task_service`), `get_embed_cache` and `set_embed_cache` at
  import. The plan states the pre-import patch only for `get_llm_cache` and `set_llm_cache` (plan:68-70). Any embed-cache
  error is swallowed inside `_summarize_texts` and counts toward `RAPTOR_MAX_ERRORS` (`raptor.py:406-414`), so a missed
  patch aborts after 3 clusters, not visibly at import.
- Fix: patch all five names before the first import and pin each name in `raptor.py`'s namespace.
- Status: VERIFIED.

### 13. High — `delete_index` is underspecified.
- Evidence: `P1:dataset_api_service.py:1377-1543` and `P1:dataset_api.py:1403-1430`. Behaviour: a second route
  `DELETE /datasets/<id>/<index_type>`. `wipe` defaults to true. If a task exists, Redis `{task_id}-cancel` is set, and a
  failure returns "Failed to pause indexing task". With wipe, the task row is deleted. With `wipe=false`, progress becomes
  -1 with a "paused" message and the summaries are kept. A wipe runs the KB-wide filter delete of `raptor_kwd=raptor`
  only. Both branches clear `raptor_task_id` and `raptor_task_finish_at`. Counts are not touched (finding 5).
- Gaps: the pause branch, the cancel of an in-flight lab attempt, and its ordering against gateway writes (no upsert may
  commit after the wipe), and task-row deletion.
- Fix: specify both branches and the cancel-before-delete ordering through `Gateway.Stop`, and test pause separately.
- Status: VERIFIED.

### 14. Medium — The `raptor_graph` question is settleable now: on Qdrant the fork never persists the row.
- Evidence: `_persist_raptor_graph_to_es` (`raptor_service.py:739-825`) builds a row with no vector. `insert` returns
  `[...:missing_dense_vector]` as a value (`qdrant_conn.py:1565-1570,883-899`), not as an exception. The caller ignores
  the return value and logs "stored". The preceding filter delete `{compile_kwd: raptor_graph, doc_id}` still runs.
- Fix: mirror it. No row is admitted, and the filter delete is answered by Go (a no-op, or a by-id delete of an absent
  id). Record a fork defect candidate (graph row silently lost on Qdrant, false success log). Admitting the row would
  add output the fork never produces.
- Status: VERIFIED.

### 15. Medium — The completion side effects are missing: the operation-log row and `raptor_task_finish_at`.
- Evidence: in the executor's `finally`, `PipelineOperationLogService.record_pipeline_operation(document_id="graph_raptor_x",
  task_type=raptor, referred_document_id=doc_ids[0])` runs (`vendor:rag/svr/task_executor.py:3309-3321`). On a final state
  this stamps `raptor_task_finish_at = begin_at + process_duration` and inserts a dataset `pipeline_operation_log` row
  (`vendor:api/db/services/pipeline_operation_log_service.py:140-230`). The plan says only "written as the fork writes them".
- Fix: name both writes (DONE and FAIL), the anchor document, and the consumer (the dataset logs API). Pin them.
- Status: VERIFIED.

### 16. Medium — The new `fork_dataset_task` table cannot answer `trace_index` in the fork's shape.
- Evidence: `trace_index` returns `task.to_dict()` (`P1:dataset_api_service.py:1101-1135`). Fork `Task` columns: id, doc_id,
  from_page, to_page, task_type, priority, begin_at, process_duration, progress, progress_msg, retry_count, digest,
  chunk_ids, chunk_credit and timestamps (`vendor:api/db/db_models.py`, `class Task`). The fork has no `finish_at` or
  `doc_ids` column (`doc_ids` travels in the queue message). The lab already has the fork's `task` table as
  `entity.Task` (`internal/entity/task.go`). Its purge deletes only `task_type = ''` rows (`forkrun/purge.go:129`), so a
  `raptor` row would survive a document purge.
- Fix: store the task as a `task` row the way the fork writes it (`doc_id=graph_raptor_x`, `from_page=to_page=100000000`,
  `task_type=raptor`, `priority=0`), with `doc_ids` in a side table or the NATS message. Otherwise define the exact mapping
  to `to_dict()`.
- Status: VERIFIED.

### 17. High — Acceptance 3 cannot show parity for clustered documents.
- Evidence: the classic row builder drops provenance (`raptor_service.py:454`, `(content, vctr, _, _)`), so "source
  cover ⊆ leaves" cannot be checked on stored rows. "Top layer one row" is false when a layer produces zero summaries
  (`raptor.py:925-927`, break with a multi-row top). Wrong memberships satisfy every listed invariant.
- Fix: capture clustering inputs and outputs and completion order at the sidecar boundary (a trace, not a code change),
  and replay them to compare prompts, layers and rows. State plainly that clustered parity is unproven until F-R-1 and
  F-R-2 are fixed and re-vendored. Keep the invariant checker as supporting evidence only.
- Status: VERIFIED.

### 18. Medium — "Wait for a running ingestion" is an unrecorded deviation, and the lease API does not wait.
- Evidence: `run_index` lists documents with `run_status=[]` and filters only disabled ones
  (`P1:dataset_api_service.py:1072-1086`). `_run_file_level_raptor` reads whatever is stored. `HoldRunLease` waits at most about 1 s
  (`AcquireWithin`, lock built with `time.Second`, `forkrun/lease.go:33-50`) and then returns `ErrLeaseUnavailable`; it does not
  wait for the run to finish. The plan leaves this as
  "verify the fork", and the code settles it.
- Fix: decide (mirror the read-what-is-stored behaviour, or wait as a recorded deviation with a bounded retry) and pin it.
- Status: VERIFIED.

### 19. Medium — Standing invariants that the plan contradicts are not amended.
- Evidence: L4 "Fork rows reach Qdrant only through the sidecar's index mode"; L15 "point ids within the attempt's
  canonical ids" and "Deletes only of points this attempt wrote"; L16 absolute counts per document run (a RAPTOR block
  credited by a different task); L21 one ledger row per range. The plan adds L29 only (plan:117-119).
- Fix: list the amendments to L4, L15, L16 and L21 in the plan and in the rebase prompt in the same commit.
- Status: VERIFIED.

### 20. Medium — No preflight that UMAP and numba run under the sidecar's isolation.
- Evidence: the map (`raptor_map.md:127`) says importing `umap`/`numba` under the audit hook is unverified. The churn
  measurement imported through `write_inert_config` and `lab_imports.activate` in a `--network none` container
  (`clustering_churn.md:7-12`), not under the audit hook, RLIMIT_CPU and thread caps (`canonical_bootstrap.py:161-203`).
  numba JIT cache writes and parallel threads are the likely trip points.
- Fix: add an acceptance item: the raptor mode imports and runs `clustering()` once inside the real sidecar bootstrap
  with the hook on. Pin the result.
- Status: VERIFIED that it is not covered. SUSPECTED that it will fail.

### 21. Medium — The lab frontend cannot trigger the route.
- Evidence: in Go mode the hook throws `compileNotSupported` before `runIndex` (`web/src/hooks/use-dataset-generate.ts:208-210`;
  P1 carries the same guard). The plan's "operator-reachable" claim (plan:11-15) holds only for direct API calls.
- Fix: scope a web change for fork-profile datasets (trace polling included), or state that Gate R is API-only.
- Status: VERIFIED.

### 22. Low — The id rule cites the TOC encoding, but RAPTOR uses strict UTF-8.
- Evidence: `make_raptor_summary_chunk_id` uses `(content + str(doc_id)).encode("utf-8")`
  (`vendor:rag/utils/raptor_utils.py:136-138`). The plan says `surrogatepass` (plan:84-85). A lone surrogate makes the
  fork raise, and `surrogatepass` would accept it.
- Fix: cite the RAPTOR helper, not `TOCChunkID`, and pin a lone-surrogate case (expected outcome: the fork fails).
- Status: VERIFIED.

### 23. Low — Dataset delete and admin user delete do not cover the new rows.
- Evidence: R5 names document purge, reparse and delete only. L18 and L27 require dataset and user delete to cover
  fork-owned rows. `user_delete.go:694-697` deletes tasks by memory ids and document ids only, which misses `graph_raptor_x`.
- Fix: add the dataset-task rows, the KB raptor fields, and KB-wide `raptor_kwd` rows (a filter by `kb_id` already
  covers the points) to both delete paths, and pin them.
- Status: VERIFIED.

### 24. Low — The toggle is settleable now.
- Evidence: the fork's single-document toggle updates `{doc_id, must_not exists compile_kwd}`
  (`vendor:api/apps/services/document_api_service.py:198-206`). The batch toggle updates every row of the document when
  `chunk_num > 0` (`vendor:api/apps/restful_apis/document_api.py:2192-2199`). Both toggle summaries. Go's
  `loadAvailabilityToggleChunkIDs` (`internal/service/document/wiki_refresh.go:68-105`) toggles rows without
  `compile_kwd` and the non-wiki compiled final products. The plan's description ("every non-compiled row") is imprecise.
- Fix: record summary parity and pin it. No code change is needed for summaries.
- Status: VERIFIED.

### 25. Low — "Registered only for fork-profile datasets; other datasets keep the current refusal" cannot be done as written.
- Evidence: Gin routes are static, and no `/index` route exists today (`internal/router/router.go:345-347`), so the
  current answer is 404, not a refusal.
- Fix: one route with dispatch on the profile inside the handler, and a defined refusal text for non-fork datasets.
- Status: VERIFIED.

## Verified clean
- Production never ran RAPTOR, and only the KB-level trigger is operator-reachable. The fake doc id is `graph_raptor_x`.
  Documents are enabled ones, ordered by creation time (`P1:dataset_api_service.py:1062-1098`).
- `small_layer_collapse=8` (`raptor.py:176,853`). The `llm_id` fallback is at `task_handler.py:427`, the default-config
  write at `:435-457`, and the rerun skip at `raptor_service.py:181-189`. `chunk_list` caps at 1024 with no TOC or
  availability filter (`search.py:2728-2775`).
- `router.go` comment on the retired `/index` routes (lines 345-347; the plan says 346-348).
- The scope refusals (dataset scope, psi, tree, inline `do_raptor`) are reasonable. Production shows no use of any of them.
- A separate sidecar mode is the right seam: index mode is per range and cannot see a document's stored chunks.

## Tests touched
None. This is a plan review and no code changed. No chat model was called by either reviewer.

## Verdict
DO NOT SHIP. The plan needs v2 to fix: the gateway shape (1), the meaning of the digest rule (2, 3), the bound (4),
counting (5), the commit and timeout boundary (6), crash recovery (7), task ownership (8), the config table (9), the
lookup/delete split (10), the seam unit and its adapters (11, 12), the `delete_index` branches (13), what acceptance claims (17),
and the invariant amendments (19). Findings 14–16, 18 and 20–25 are smaller corrections for the same revision.
