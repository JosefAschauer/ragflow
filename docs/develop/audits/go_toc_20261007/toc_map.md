# TOC map (research for the "TOC" lab gate)

Read-only research, 2026-10-07. Anchors are `path:line` in `/home/jo/rf/ragflow_p1` (production fork, "P1", HEAD 2d3c63ea4) unless prefixed `go:` (= `/home/jo/rf/ragflow_go`) or `vendor:` (= `go:vision_sidecar/vendor`, source_head 3ce39fb). Production evidence is Qdrant read-only (count, scroll, collection info). Production MySQL was NOT read in this session (the permission classifier denied the credential lookup; see 4.5). No LLM or Jina call, no write.

## Summary
1. Fork TOC is one optional step of the naive parser: `parser_config.toc_extraction` truthy, `parser_id == naive` -> after embedding, a thread builds the TOC with the tenant's CHAT model from all of the task's chunks; the result is ONE extra chunk (`toc_kwd="toc"`, `available_int=0`, `page_num_int=[100000000]`, content = JSON list of `{level,title,ids}`), inserted after the main chunks (`task_executor.py:2058-2103`, `task_handler.py:1002-1004,1061-1066,1283-1340`).
2. LLM work (all `rag/prompts/generator.py`, vendored byte-identical): per ~1024-token batch of chunk text one `gen_json` call (`toc_from_text_system/user.md`, temperature 0.0, top_p 0.9, up to 2 attempts) run concurrently with `asyncio.gather`; then ONE `assign_toc_levels.md` call over all surviving titles. Model = `Tenant.llm_id` (the tenant default chat model, not a dataset key), resolved by `resolve_model_config` (DB). Chunk text leaves the box to that model.
3. Not an outline: PDF outline (`document_metadata` key `outline`, Gate D / L5 / L12) and Docling-index navigation stamping (`navigation_kind_kwd`, vision points only, Gate V / inv 160) are separate mechanisms that need no LLM. TOC output lives only in the text collection as the `toc_kwd` chunk; nothing is written to doc metadata.
4. Plan side effect: `toc_extraction` forces ONE task over the whole document (`task_service.py:642`), so the TOC sees every chunk. Go's `Plan` already reports this; refusal is `canonical_plan.py:346-348`, surfaced by `runner.go:199-202`.
5. Vendored: all TOC code and prompts are vendored. Drift: vendored `post_processor.insert_toc_chunk` and `chunk_service.insert_chunks` lack P1's invariant 170 (`append_task_chunk_ids`, `credit_task_chunks`), so the vendored TOC insert OVERWRITES the task's `chunk_ids` checkpoint with the TOC id alone.
6. Hard blockers in the seam: (a) index mode builds its own embed/create/insert/vision sequence and has no chat model, no `resolve_model_config`, no Redis for `gen_json`'s LLM cache (`REDIS_CONN` denied); (b) the vision model resolver and sidecar endpoint rule are credential-free plain-http only (L14), while the lab's chat model (staged Qwen) is `https://openrouter.ai` with a key; no LLM egress exists; (c) the gateway admits only point ids from the attempt's canonical rows (`gateway.go:675`), and the TOC chunk id is `xxh64(LLM content + doc_id)`.
7. Determinism: LLM output is not reproducible (and the fork's own Redis cache lasts 24 h), so an exact oracle needs recorded LLM responses replayed; the production LLM responses were not retained. What is retained: the production TOC chunk itself.
8. Production evidence: 1 TOC chunk in 572,929 text points of the only populated tenant collection; the document is the Gate D6 oracle O1 ("Dividing the Sky", doc `b30afb88...`, kb `a1da760e...`), Docling, `toc_extraction` true (stored config in `go:docs/develop/audits/go_applier_20261003/d6_evidence/prod-oracle-config.md`), 44 chunks including the TOC chunk (52 entries, levels 1/2, vector 2048-d copied from the last chunk).
9. Read side already exists in Go: `go:internal/service/toc_enhancer.go` (upstream `toc_enhance`) searches `toc_kwd=toc` and scores entries with the chat model; whether the lab's Qdrant DocEngine supports that filter is unverified.
10. Open decisions (section 5): LLM egress and credentials (operator), TOC chunk admission in the gateway, accounting (+1 chunk), oracle/replay design, drift to P1 invariant 170, read-side parity. Only this file was written.

---

## 1. Fork TOC end to end

### 1.1 Settings and gating
- `toc_extraction` is a plain doc/KB `parser_config` boolean (SDK boundary `api/utils/validation_utils.py:553`). It is NOT in `VISION_PARSER_CONFIG_KEYS`; the task's own `parser_config` is read (no KB override) - `task_executor.py:3087`, `task_handler.py:1003`.
- Condition: `parser_id.lower() == "naive"` and truthy `toc_extraction` (identical in both executors). Other parsers ignore the key at ingest.
- Queue shape: `doc["parser_config"].get("toc_extraction")` forces `page_size = MAXIMUM_TASK_PAGE_NUMBER` (one task for the whole document) - `api/db/services/task_service.py:642` (vendored copy same). Go plan mode reports the one range (`go:internal/ingestion/forkrun/plan_manual_test.go:46`).
- Chat-side keys that are NOT ingestion: `toc_enhance` (prompt_config; `api/db/services/dialog_service.py:1623`, `chunk_api.py:435,569`, `agent/tools/retrieval.py:71,202`, `chat_api.py:210`). Fork docs (`vision_rag_enrichment_rfc_DRAFT.md:110-114,798`) say the vision citation spine never runs `retrieval_by_toc`; `__outline__` is a heading lexicon instead.
- Other TOC-related code that is not wired to `toc_extraction`: `detect_table_of_contents`, `extract_table_of_contents`, `toc_transformer`, `table_of_contents_index` and prompts `toc_detection/toc_extraction(_continue)/toc_index.md` (`generator.py:1734-1940`) are an older page-index path; the live ingestion path uses only `run_toc_from_text`.

### 1.2 Where it runs
- Legacy executor: `build_TOC` (`task_executor.py:2057-2103`), started at `:3087-3088` right after embedding as `asyncio.to_thread`; awaited and inserted at `:3196-3205` after text insert, vision (`:3092-3144` region) and table metadata, then `credit_task_chunks(..., "toc", 1, 0)`.
- Refactored executor (the worker default, TE_RUN_MODE 0, the one the sidecar mirrors): thread at `task_handler.py:1002-1004`; `_build_toc` `:1283-1340` (classmethod); awaited at `:1061-1066` via `_process_toc_thread` (`:1116-1126`); insert = `post_processor.insert_toc_chunk` (`post_processor.py:121-157`).
- Dataflow (canvas) path: `rag/flow/extractor/extractor.py:41-72,102-110` builds the same chunk through `Extractor` with `field_name == "toc"`; not used by the lab (parser refused unless naive/general).
- Not in `rag/deepdoc` or `docling`: the Docling outline never feeds the TOC.
- Order in the fork: embed -> (TOC thread starts, concurrent with) text insert -> vision -> metadata -> TOC chunk insert. The thread reads the live `chunks` list that insert mutates; the TOC chunk is `copy.deepcopy(docs[-1])` taken after the LLM finishes (`task_executor.py:2096`, `task_handler.py:1329`), where `docs` is the page/top-sorted copy.

### 1.3 What it computes (LLM)
- Model: `resolve_model_config(tenant_id, LLMType.CHAT, task["llm_id"])` + `LLMBundle(..., lang=task["language"])` (`task_executor.py:2060-2061`, `task_handler.py:1286-1288`). `task["llm_id"]` is `Tenant.llm_id` (`task_service.py:263-264`); Go's task builder passes `in.Tenant.LLMID` (`go:internal/ingestion/forkrun/runner.go:419`). A `parser_config.llm_id` key (present in the O1 config) is not read by TOC.
- `run_toc_from_text` (`generator.py:1990-2080`):
  - Input budget `int(chat_mdl.max_length * INPUT_UTILIZATION(0.5)) - tokens(system+user prompt)`, capped to 1024 tokens (`generator.py:40,1991-1994`); `split_chunks` packs chunk texts `{index: text}` into batches (`:1962-1985`; a single oversize chunk is not split).
  - One `gen_toc_from_text` per batch, all created and run concurrently by `asyncio.gather` (`:1954-1967,1999-2008`): system `toc_from_text_system.md` (title or `"-1"` + `chunk_id` per heading cue), user `toc_from_text_user.md`, `gen_conf {"temperature": 0.0, "top_p": 0.9}`. Any batch exception aborts the whole TOC (raise) and so the task (`:2004-2010`).
  - Filter: drop non-dicts, empty or `"-1"` titles, titles longer than 22 tokens (12 if over 512 entries), numeric-only titles (`:2016-2029`).
  - One `assign_toc_levels` call over all titles (`assign_toc_levels.md`, temperature 0.0, `:1943-1947,2034`). Zip back with the filtered list; if more than 512 entries, drop the deepest level (`:2063-2077`). Empty at any step returns `[]` and no TOC chunk is written.
- `gen_json` (`generator.py:1459-1485`): Redis LLM cache lookup first (`rag/graphrag/utils.py:201-218`, key `xxh64(model_name+system+user+gen_conf)`, TTL 24 h), `message_fit_in` to `max_length`, `max_retry=2` with the parse error fed back, `json_repair`.
- `LLMBundle.async_chat` (`api/db/services/llm_service.py:577-616`): usage accounting through `_report_usage` (SQL `TenantLLMService.increase_usage*`) when the config carries ids; Langfuse optional.
- Post-processing: sort by `(page_num_int[0], top_int[0])`; each entry's `chunk_id` becomes `ids` = [that chunk id] + every id up to the NEXT entry's chunk index inclusive; bad or out-of-range index skips the entry's ids (the entry stays without `ids`) (`task_executor.py:2072-2093`).

### 1.4 What it writes
One chunk, no document metadata, no new store:
- `d = deepcopy(docs[-1])` then `content_with_weight = json.dumps(toc)`, `toc_kwd = "toc"`, `available_int = 0`, `page_num_int = [100000000]`, `id = xxh64(content_with_weight + doc_id)` (`task_executor.py:2095-2102`; refactor `task_handler.py:1328-1337`). It therefore inherits the last chunk's `img_id`, `position_int`, `top_int`, timestamps and its embedding vector (`q_<dim>_vec` was set by embedding, `task_executor.py:2186,2309`). Confirmed on the production point (4.2).
- Insert: `chunk_service.insert_chunks(task_id, tenant, kb, [toc_chunk], append_task_chunk_ids=True)` (P1 only; `post_processor.py:143-156`) -> same `_make_point` as other rows: dense vector, `text_lexical` sparse built from the TOC JSON text, `sparse`. `available_int = 0` keeps it out of retrieval; consumers read it by filter (`search.py:2816-2870` `retrieval_by_toc`: `{"doc_id", "toc_kwd": "toc"}`, `content_with_weight` json-loaded, `is_navigation_chunk` guard for fetched ids).
- Accounting: +1 chunk, 0 tokens (`credit_task_chunks(..., "toc", 1, 0)`; vendored: `increment_chunk_num(doc, kb, 0, 1, 0)`, `vendor:post_processor.py:151-154`). Production doc `b30afb88` has MySQL `chunk_num` 44 and 44 Qdrant points including the TOC point (`go:.../d6_evidence/prod-oracle-config.md`), so the document count includes it.
- Infinity mapping has `toc_kwd` (`conf/infinity_mapping.json:43`); Qdrant stores it as a free payload key (no payload index; only `content_with_weight` and `text_lexical_generation_kwd` are indexed, `go:forkindex/gateway.go:41-43`).
- Checkpoint: the TOC insert runs `_update_task_chunk_ids`, which replaced the task's `chunk_ids` with only the TOC id in older code (`go:docs/develop/audits/go_applier_20261003/fork_lifecycle_map.md:94,165`); P1 invariant 170 fixed it (`append_task_chunk_ids`, 3 hits in P1 `chunk_service.py`, 0 in `vendor:chunk_service.py`).

### 1.5 Relation to the outline and navigation (Gate D / Gate V)
- Outline: `chunk_builder.extract_outline` (`chunk_builder.py:131-158`, called `chunk_service.py:190`) pops `__outline__` from the first chunk and writes `{"outline": [...]}` to document metadata; the sidecar returns it as `document_metadata` (`go:vision_sidecar/CANONICAL.md` "Optional result field"; L5, L12). Production: 33 of 169 doc-metadata records of the main tenant carry `outline` (entries with `depth`, `title`; first entry keys only inspected). It needs no LLM and is independent of `toc_extraction`.
- Navigation: `navigation_kind_kwd` is stamped by `stamp_navigation_units` on VISION points only (`task_executor.py:1327-1337`, `rag/utils/vision_rag.py:58-110`, inv 160) from Docling `document_index`; `Dealer._exclude_navigation_points` / `retrieval_by_toc` guard it. The `toc_kwd` chunk is a different object (a text point, `available_int 0`) and is not a vision unit (it is inserted after vision runs on `chunks`).
- `STRUCTURAL_METADATA_KEYS = {"outline"}` (inv 161, L12, `go:internal/common/metadata_utils.go:657-661`): TOC creates no metadata key, so L12 is unaffected.
- Retrieval consumers outside ingestion: `__outline__` lexicon fallback in artifact enrichment (`artifact_enrichment.py:815`), section routing (inv 162) reads the outline directly, `toc_enhance` reads the `toc_kwd` chunk.

### 1.6 Lifecycle
- Reparse: `_delete_document_indexes_for_reparse` deletes ALL text rows by `doc_id`, so the TOC chunk goes with them (`fork_lifecycle_map.md:137`); rerun creates a new one (the id changes with the LLM text).
- Delete / failed-doc purge / cancel cleanup: `cleanup_partial_document_index` and `_purge_document_chunks` delete by doc id; the TOC chunk is covered. Go's `EnginePurger` deletes text rows by document (L23), so a purge already covers it (verify with a TOC fixture).
- Toggle: turning `toc_extraction` off does not remove an existing TOC chunk; turning it on affects only the next (re)parse. No hook exists in either direction (no inventory row names one).
- A document disable (`status`) leaves the TOC row at `available_int 0` regardless.
- Redelivery: the fork's TOC insert is credited once per task under invariant 170 only in P1; the vendored copy increments unconditionally.

## 2. What is vendored and what the lab does today

- Vendored (manifest `go:vision_sidecar/manifest.json`, lines ~3286-3566): `rag/prompts/generator.py`, `toc_from_text_system/user.md`, `assign_toc_levels.md`, `toc_relevance_*.md`, `toc_detection/extraction(_continue)/index.md`, `rag/flow/extractor/extractor.py`, `rag/nlp/search.py` are byte-identical to P1. `task_executor.py`, `task_handler.py`, `post_processor.py` differ from P1 (`task_handler._build_toc` body is identical; the diff is invariant 170 and unrelated hunks: 1635 and 1524 diff lines for the two big files).
- Gate D (outline): sidecar `document_metadata` -> `forkrun.canonicalRange` decodes number-preserving (`go:internal/ingestion/forkrun/runner.go:242-252`, `metadata.go`), `foldMetadata` folds per range (L21), then upstream `docStateUpdater.apply` -> `mergeDocMetadata` (L6 lock, L7 merge) -> `SetDocumentMetadata` -> `DocEngine.UpdateMetadata` (L5 chain pinned by `go:internal/ingestion/service/fork_canonical_chain_test.go`). L12: `AttachDocMetaToChunks` and `formatChunkEntry` strip `outline` from rendering.
- Refusal of TOC, three places:
  - sidecar plan: `go:vision_sidecar/canonical_plan.py:346-348` (`if pc.get("toc_extraction", False): refused.append("toc")`), documented at `CANONICAL.md:171`;
  - Go: `runner.go:199-202` fails the run with `ErrNotAdmitted: toc` before any ledger row is written (`plan.Refused > 0`); same stage list as `gate_v_plan_v3.md` "Scope" (`artifact_enrichment, visual_graph, toc, ...`);
  - O1 lab oracle runs with `toc_extraction` off (`gate_d6_plan_v3.1.md:70-76`) and excludes the TOC point from the comparison scope.
- Test pins that name it: `canonical_plan` tests in `go:vision_sidecar/test_canonical_plan.py`, `plan_manual_test.go:46` (plan shape for a TOC config: one range, refusal list).
- Seam facts that matter: index mode runs `embed_chunks` -> `create_idx` -> `insert_chunks` -> optional `run_vision_sidecar` directly (`go:vision_sidecar/canonical_index.py:480-530`); it does not call `_run_standard_chunking_impl`, so a TOC step is new glue (not vendored code). Canonical mode sets `executor.LLMBundle = deny` (`canonical_bootstrap.py:274`) and `TenantRow` carries `llm_id`/`tenant_llm_id` as labels only (`:214`).
- Go upstream has no TOC producer (`go:internal/ingestion/component/extractor.go:318` reserves "the future TOC branch"); it has the consumer `internal/service/toc_enhancer.go` (filter `toc_kwd=toc`, `parseTOCEntries` accepts level as string or number, LLM scoring) and `chat_pipeline.go:944`. No Go code in `internal/engine/qdrant` mentions `toc_kwd`; the generic Qdrant filter path was not traced.

## 3. External dependencies

- Chat/LLM access: none approved today. Sidecar endpoint allowlist = gateway + the embedding model host:port + (with vision) the vision model host:port (`canonical_index.py:540-548`, `canonical_bootstrap.py:69-98`); `model_config` is described as "never a credential; the Jina runtime takes no key" with an optional key mount `/run/secrets/model-api-key` (`CANONICAL.md` index-mode request; `canonical_index.py` `model_key`). L14: the only egress is one raw TCP forwarder to `jina-hf-runtime:8080`; production IPs, host gateways and published ports are blocked (64 probes).
- The staged lab chat model is remote and keyed: `go:docker/config_go/tcm-models.staged.json` registration plan model[2], provider OpenAI-API-Compatible, `https://openrouter.ai/api/v1`, `qwen/qwen3-vl-235b-a22b-instruct`, max_tokens 262144; `staged_inactive`, not consumed by a running app (`docs/develop/tcm_model_staging.md`). Plain-http, keyless is what both resolvers accept (`go:internal/ingestion/forkrun/visionmodel.go:20-33,87-92`).
- The production TOC document was built with a local vLLM chat model (`parser_config.llm_id` = `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM`; the key TOC uses, `Tenant.llm_id`, was not read); the other prod oracle uses a Tongyi (Qwen cloud) id.
- Tokens: batch input is 1024 tokens or less (cap), so per-call size is small; call count is about `ceil(total_chunk_tokens / ~1000)` plus 1 for levels, plus up to 2 attempts each. O1 (44 chunks, 512-token chunks) is on the order of 20-30 calls (estimate; chunk token total not measured). The levels call carries all titles in one message (capped by `message_fit_in`). Whole O1 task took 70.9 s including TOC (`prod-oracle-config.md` `process_duration`).
- Egress carries chunk text (document content) to the chat provider; any provider other than a lab-local one is a data-governance change.
- Redis: `gen_json` calls `get_llm_cache` before the model (`generator.py:1462`); Redis is denied in index mode, so the cache call raises unless adapted. `LLMBundle` usage accounting is SQL/Redis side effect the seam already denies for the vision path (`deny_usage_accounting`).
- Concurrency/time: index budget 3 h (`go:internal/ingestion/forkrun/sidecar.go:43`); the TOC thread is bounded by the model, no explicit timeout inside `run_toc_from_text`.

## 4. Production evidence (read-only)

All from Qdrant at `localhost:6333`, 2026-10-07.

### 4.1 Counts
- Collections (non-vision): `ragflow_18ae692a25c011f0b40b0242ac140007` (572,929 points, payload indexes `content_with_weight`, `text_lexical_generation_kwd` only), `ragflow_doc_meta_18ae692a...` (169 records), `ragflow_doc_meta_3d85f46a...` (0 records; no main collection for that tenant).
- `toc_kwd == "toc"` exact count: 1 (of 572,929). Doc-metadata records with `outline`: 33 of 169; with `domain` 128; `text_provenance` family 55.
- One TOC chunk in the whole deployment, belonging to the document that is Gate D6 oracle O1.

### 4.2 The TOC point (payload field names; no document text)
Doc `b30afb8817bd11f192c52fc662030096` (`docnm_kwd` is the Anna's Archive file name), kb `a1da760e17bd11f192c52fc662030096`, created 2026-03-09; 44 points for the doc (1 TOC + 43 others).
- Payload keys: `available_int` (0), `create_time`, `create_timestamp_flt`, `doc_id`, `docnm_kwd`, `id` (16-hex xxh64), `img_id`, `kb_id`, `page_num_int` ([100000000]), `position_int` (13 positions copied from the last chunk), `top_int` (13 values), `sparse_recreated_bool`, `sparse_space_int`, `text_lexical_generation_kwd`, `title_sm_tks`, `title_tks`, `toc_kwd` ("toc"); plus `content_with_weight` (excluded from the dump) and the lexical tokens fields.
- Vectors: `dense` 2048, `text_lexical` sparse, `sparse` sparse (so the TOC row has all three, the dense one copied from the last chunk).
- `content_with_weight`: JSON list of 52 entries, every entry keys exactly `ids, level, title`; levels `"1"` x7, `"2"` x45 (strings); `ids` per entry 1..6, 89 ids total (ranges overlap by one chunk at the boundary by construction); 5,198 characters.
- Stored config of that document (`d6_evidence/prod-oracle-config.md`): `layout_recognize` Docling, `toc_extraction` true, `task_page_size` 121, `chunk_token_num` 513, `table_context_size` / `image_context_size` / `image_table_context_window` 60, `pages` [[1,1024]], `graphrag.use_graphrag` true (light), `parent_child` unset, `children_delimiter` "", no vision, one task (0, 38), 70.9 s, chunk_num 44.
- Host source copy exists (md5 in the file name; `gate_d6_plan_v3.1.md:62-66`), so a lab replay of O1 is possible without production access.

### 4.3 Other datasets
- Fork notes: `toc_extraction` is off on TCM / TCM Test (`vision_rag_phase1_audit.md:23121`), stored heading chunks carry no level, and a flat TOC of the Yang book would cost about 30k tokens per turn (`vision_rag_catalog_gate_DESIGN.md:61`). TOC is therefore not a feature of the deployment's main use today.
- The lab's O2 oracle (vision) has `toc_extraction` false (`acceptance3_o2_docling.md:48,78`).

### 4.4 Cost evidence
- No LLM response logs are retained for O1. The fork's Redis cache lasted 24 h; the TOC was built on 2026-03-09. So raw per-batch LLM responses are gone; only the final chunk survives.

### 4.5 Not obtained
- Production MySQL `knowledgebase.parser_config` for `a1da760e` and any other dataset with `toc_extraction` on: a direct read was denied by the permission classifier in this session. Stored document-level config for O1 is already retained in `prod-oracle-config.md` (read 2026-10-06). A dataset-level sweep ("how many documents have `toc_extraction` true") remains open; the Qdrant side (1 TOC point) bounds it from below (one document ingested successfully with TOC; documents whose TOC returned `[]` leave no trace).

## 5. Gaps and open design questions (facts and options only)

### 5.1 LLM access (operator decision)
Facts: no LLM egress exists; the sidecar's model rule is plain-http, keyless, host:port allowlist; the staged chat model is keyed https OpenRouter; the TOC model is the tenant default chat model, resolved from DB in the fork; chunk text goes to it.
Options:
- A. Admit one more single-destination raw TCP forwarder (L14 pattern) to a lab-local chat server (vLLM). TLS is not possible through a raw forwarder to an https provider without the sidecar speaking https to the forwarder's name; needs a decision on certificate/hostname handling.
- B. Go-side model service: Go runs the LLM call, the sidecar calls Go's gateway (`/llm`-style route) with a strict body (system, user, gen_conf), Go decides provider, key, logging. Keeps secrets and egress in Go (L15 spirit; Go is the single applier), but adds a gateway surface that must be pinned to the TOC prompts' shape.
- C. Replay-only gate: no live LLM; TOC admitted only with a recorded response set (acceptance mode), live LLM stays refused. Smallest, proves the deterministic parts, leaves product use refused.
- D. Keep TOC refused and record the reason (operator may rank TOC low: one chunk in 573k, off on the TCM datasets).
Also needed: a chat-model resolver analogous to `VisionModelResolver` (`Tenant.llm_id`, provider-instance and legacy `tenant_llm` forms, `max_tokens` fallback 8192 per `_resolve_factory_max_tokens`), `lang`, and an adapter for the `resolve_model_config` call or an index-mode glue that passes the resolved config into `_build_toc`.

### 5.2 Seam shape
- Index mode would gain a TOC step after the text insert (the fork's order): call the vendored `TaskHandler._build_toc(ctx, chunks, progress_cb)` (classmethod, unchanged code), then `ChunkService.insert_chunks([toc_chunk], append_task_chunk_ids=...)`. Needs: chat model injection (`resolve_model_config`, `LLMBundle`), `gen_json` cache neutralized (Redis denied; options: an in-memory dict, or a recorded store, never a no-op that changes behavior silently), usage accounting denied/ignored, and a decision whether the whole-document range runs TOC inside the same index call (it must: one task, `chunks` of the whole range).
- Drift: re-vendor `task_executor.py`/`post_processor.py`/`chunk_service.py` to P1 head (invariant 170: `append_task_chunk_ids`, `credit_task_chunks`) or accept the vendored overwrite of the task checkpoint. L1 requires byte-identical vendored source, L13 says re-vendor and re-prove the seam when fork files change.
- Concurrency in the fork (TOC thread racing text insert on the live `chunks` list) is not reproduced by running TOC after insert; the TOC chunk inherits `docs[-1]` including fields the insert may have stamped (availability, ids). Order should be fixed and recorded, as L21 did for ranges.
- Interaction with vision: TOC makes the document one range; vision requires a range of at most `MaxVisionRangePages` (65,536) (`go:internal/ingestion/forkrun/runner.go` visionRun, `forkindex/visiongateway.go:25`); TOC runs after vision in the fork and the TOC chunk is not a vision unit.

### 5.3 Gateway admission
- `checkUpsert` admits only point ids from the attempt's canonical rows (`gateway.go:671-684`) and availability from `expectedAvailability` (`:692`). The TOC chunk id is new and depends on LLM text; its `available_int` is 0 (matches `expectedAvailability` for a row that carries 0 while the document is enabled; for a disabled document ordinary rows must be 0 too).
- Options: (a) extend the attempt with a declared TOC row shape Go can verify without the LLM: id = `xxh64(content_with_weight + doc_id)` recomputed by Go, `toc_kwd == "toc"`, `available_int 0`, `page_num_int == [100000000]`, `kb_id`/`doc_id` equal, content a JSON list of `{level,title,ids}` with every id in the attempt's canonical ids; (b) admit it in a separate second attempt/call after the main rows; (c) have the sidecar return the TOC chunk in the result and let Go write it (Go becomes applier of this one row; embedding/`_make_point` would then have to be Go, which L13 forbids).
- The checkpoint route (`/task/chunk_ids`, `state.go:116-150`) replaces the checkpoint without checking ids; under the vendored overwrite the ledger row's `chunk_ids` would hold only the TOC id (compensation restores the prior value).
- Compensation: a failure after the main insert but before/while the TOC insert must delete the TOC point too (journal already covers ids the attempt may have written; the TOC id would have to be journalled before the upsert, i.e. known in advance or journalled by the gateway on admission).
- Accounting: Go applies absolute counts from `accounting.chunk_count = len(set(ids))` (L16/L19); the fork adds +1 chunk for the TOC (`credit_task_chunks`, 0 tokens). The index result must include the TOC chunk in `chunk_count`, and the recomputed document chunk count must equal production (`chunk_num` 44 for O1).

### 5.4 Where TOC output lives in Go's stores
- The fork's TOC is one text-collection point (`toc_kwd`), nothing in doc metadata. Go's registered DocEngine for lab Qdrant (L17) must filter `toc_kwd` for `TOCEnhancer` (`toc_enhancer.go:278` filter map); unverified: does Qdrant DocEngine treat `toc_kwd` as a free payload match, and does `SelectFields content_with_weight` return the JSON?
- Purge (`EnginePurger`, L23) deletes text rows by document: covers it. Rerun starts with a purge (`runner.go:155-165`). No new store, no new ledger.
- `toc_enhance` parity beyond ingestion (chat flag, agent retrieval, `retrieve_by_toc` neighbour guards, inv 160 `is_navigation_chunk`) is a separate read-side gate; `TOCEnhancer` exists but the fork's guards (`search.py:2855`) may be missing.

### 5.5 Determinism and acceptance
- LLM output at temperature 0.0, top_p 0.9 is not bit-reproducible across runs or providers, and the chunk id embeds the response text. An exact oracle against production's chunk is only possible by replaying recorded LLM responses; the production responses are gone (4.4). Options:
  - R1: record the lab's own responses once (live, operator-approved) and replay them for exactness; then compare lab TOC chunk vs the production chunk structurally (entry count, level multiset, `ids` mapping rule) rather than byte-equal, and byte-equal against the lab recording on replay.
  - R2: derive a scripted response set from the production TOC chunk itself (titles, levels, mapped chunk indices) so the fork's deterministic post-processing (filter, prune, level assignment merge, `ids` expansion, sort, id hash, inherited fields) must reproduce the production chunk byte-for-byte given the same canonical chunks; proves everything except the LLM. Needs the lab canonical chunks of O1 to equal production (Gate D6 already compares them; the TOC point is excluded from that scope today).
  - R3: oracle on invariants only: one `toc_kwd` point per document, `available_int 0`, `page_num_int [100000000]`, entries have `ids` subset of the document's chunk ids, level values, no `-1` titles, size caps, accounting +1.
- Likely acceptance set (to be settled by the gate plan): (1) plan: TOC config -> one range, no refusal; (2) positive: O1 (host copy, Docling, `toc_extraction` true, production config incl. 513/60/121) -> 44 points incl. exactly one TOC point with the production field set (4.2) through the real Go gateway; (3) deterministic post-processing equals production under R2; (4) negative: gateway refuses a forged TOC id, a second TOC row, an `available_int` 1 row, ids outside the attempt; (5) lifecycle: rerun/delete/purge remove the TOC point and counts equal; (6) failure: LLM error / empty response -> fork behaviour (exception aborts the task for a batch error; `[]` -> no chunk, still success) with Go cleaning up; (7) egress probe repeated if a new destination is added (L14); (8) `toc_enhance` read-side smoke only if that is in scope.
- Evidence still needed before planning: dataset-level production config (4.5), the O1 chunk token total (to size the call count), the chat model the lab will use and its `max_tokens`, whether `Tenant.llm_id` of the lab tenant exists.

### 5.6 Smaller facts to carry into the plan
- Plan refusal string `toc` is the Gate V "Scope" stage list entry; remove it only together with the admission above.
- `toc_extraction` strings: stored as boolean; `pc.get("toc_extraction", False)` truthiness is the fork's own expression (`"false"` string would be truthy in both).
- Only parser `naive` builds TOC; the lab admits `naive`/`general` PDFs (`general` is not matched by `parser_id.lower() == "naive"`, so a `general` document with `toc_extraction` plans one task but builds no TOC chunk in the fork; the sidecar currently refuses it either way). Verify before admitting `general`.
- Fork latent issues seen (report only): the TOC chunk carries the last chunk's `img_id`/positions/vector; `ids` range bound `min(next_idx+1, len(docs))` double-assigns the boundary chunk; an entry with unparsable `chunk_id` is kept without `ids`; `split_chunks` can append an empty first batch when the first chunk alone exceeds the budget (harmless, skipped).

## Corrections (gate_t_plan_v2.md, review_gate_t_plan_v1.md)
- §1.3 / line 39: `gen_toc_from_text` catches every batch exception (`generator.py:1954-1967`):
  a failed batch is dropped (partial TOC); all failing gives no TOC chunk and a successful task. A
  failed levels call returns `**ERROR**` text, parsed without raising: no TOC, success. Only an
  escaping exception fails the task.
- §1.4 / line 49: the TOC row is a copy of the last row after a stable (page, top) sort, vectors
  included; `content_with_weight` is not a text-lexical source, so its `text_lexical` equals the
  copied row's.
- §1.6 / lines 63-64: the status toggle sets `available_int` on every non-compiled row, so disable
  then enable leaves the TOC row at 1 (fork defect F-T-1).
- §1.1: `toc_extraction` maximises the page size but the fork still queues one task per `pages`
  entry, each with its own TOC chunk; the TOC predicate is `parser_id.lower() == "naive"`.
- line 43 / line 86 (round-2 finding 36): chat failures come back as `**ERROR**` text after the
  client's retries (`rag/llm/chat_model.py:950-971, 2266-2289`), are parsed without raising and
  cached 24 h; no TOC results and the task succeeds.
