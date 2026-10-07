# Review: Gate T plan v1 (TOC extraction)

Reviewer: codex gpt-6.1-sol (profile: default)

Read-only plan review, 2026-10-07. Scope: `gate_t_plan_v1.md`, checked against `toc_map.md`, the
vendored fork (`vision_sidecar/vendor`), P1 (read only), the lab seam code, L1-L27, the Gate V oracle
record and AGENTS.md. No LLM, Jina runtime or network service was called. The tree was left unchanged
(`git status --short` shows only the pre-existing `.codegraph/` and `.serena/`).

Codex returned findings 1-11. The orchestrating reviewer opened each cited `file:line` and confirmed
it. Findings 12-19 come from the orchestrator's own pass over the same sources, and were verified the
same way. Anchors without a prefix are relative to `/home/jo/rf/ragflow_go`. `vendor:` means
`vision_sidecar/vendor/`, and `P1:` means `/home/jo/rf/ragflow_p1/`.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | gate_t_plan_v1.md:26-29 (T1) | "TOC forces exactly one range covering the document" is wrong. `vendor:api/db/services/task_service.py:635-650` sets only `page_size = MAXIMUM_TASK_PAGE_NUMBER` and still loops over `parser_config.pages`; only `resume` collapses the ranges. With `pages` [[1,10],[20,30]] the fork queues two tasks, and each builds its own TOC chunk. `pages` [[1,1024]] on a longer PDF covers only 1024 pages. Plan mode already runs `queue_tasks` unchanged (`canonical_plan.py:392`, L20). | Pin "ranges = queue_tasks output" (one task per `pages` entry) and run TOC per eligible task. Either admit N TOC points per document (one per attempt) or refuse multi-range TOC by name before any write. Apply `MaxVisionRangePages` to each range. Fix the Outcome's "exactly one TOC chunk". | VERIFIED |
| 2 | Medium | gate_t_plan_v1.md:18 (Scope) | The scope says "naive/general", but the fork builds a TOC only when `ctx.parser_id.lower() == "naive"` (`vendor:rag/svr/task_executor_refactor/task_handler.py:1001`). A `general` PDF with `toc_extraction` gets the one-task split but no TOC chunk. | Use the fork's exact predicate in plan and index mode (index mode re-decides, as `vision_decision` does). Pin `general` + TOC as one range with no TOC chunk, or refuse it by name. | VERIFIED |
| 3 | High | gate_t_plan_v1.md:32-42 (T2) | The adapter list omits the document-count write. `vendor:.../post_processor.py:149-154` calls `DocumentService.increment_chunk_num(doc, kb, 0, 1, 0)` after the TOC insert (`@DB.connection_context`, `vendor:api/db/services/document_service.py:1081-1083`). `install_adapters` (`canonical_index.py:386-426`) replaces only `get_by_id`, and the ORM is denied in index mode. If T2 calls `insert_toc_chunk` unchanged, the attempt fails after the TOC upsert. | Name and pin an adapter that records the (+1 chunk, 0 tokens) contribution and returns it in the index result. Go applies the counts, as it does for the main insert. Also name `has_canceled_func` (`post_processor.py:139`). | VERIFIED |
| 4 | High | gate_t_plan_v1.md:61-64 (T5) | Neither checkpoint option is ready. Refreshing two files is not enough: P1 `insert_chunks(..., append_task_chunk_ids=True)` reads `TaskService.get_by_id` (`P1:rag/svr/task_executor_refactor/chunk_service.py:343-350`, not adapted) and P1 `credit_task_chunks` needs `Task.chunk_credit` plus SQL (`P1:api/db/services/document_service.py:1230-1253`). The P1 `task_handler.py` diff also changes the main-path credit (`credit_task_chunks(..., "chunking", ...)`). The gateway-append option makes the lab differ from the unadapted vendored oracle, which overwrites `chunk_ids` with the TOC id (`vendor:.../chunk_service.py:466-470,508-519`). | Choose one option before implementation. Option A: re-vendor the dependency closure under L1/L13 (task_handler, post_processor, chunk_service, document_service), add adapters for the checkpoint read and the credit, then re-prove Gates D/V. Option B: record the checkpoint deviation as a named fork defect, with an oracle comparison rule for the task row. | VERIFIED |
| 5 | High | gate_t_plan_v1.md:55-57 (T4) | "Inherited fields equal the canonical rows'" and "vectors as the text collection's" do not identify which row, and Go cannot check either today. The source row is `docs[-1]` after a stable sort by `(page_num_int[0], top_int[0])` (`task_handler.py:1288-1294,1329`). The gateway's `Chunk` holds only id, availability and vision keys (`internal/ingestion/forkindex/gateway.go:68-88`). `checkUpsert` checks only id, kb, doc and availability (`gateway.go:667-687`). Canonical rows are pre-embedding (`runner.go:353`). Payload and vectors are deep copies of `docs[-1]` (`qdrant_conn.py:858-905`). `content_with_weight` is not a `TEXT_LEXICAL_SOURCE_FIELDS` entry (`vendor:rag/utils/text_lexical.py:27-35`), so even the `text_lexical` vector equals `docs[-1]`'s. `toc_map.md:49` ("sparse built from the TOC JSON text") is wrong. | Port the stable sort (with the fork's missing/empty-list behaviour) to pick the source point. Keep the admitted payload and vectors of each canonical point in the gateway. Require TOC == source point except `id`, `content_with_weight`, `toc_kwd`, `available_int`, `page_num_int`, and the vision key from #12. Require dense, `text_lexical` and `sparse` byte-equal to the source point. Allow TOC entries without `ids` (`task_handler.py:1300-1305,1312-1313`), and accept a `level` of any JSON type. | VERIFIED |
| 6 | Medium | gate_t_plan_v1.md:65-67 (T5) | "`chunk_num`/`token_num` include the TOC chunk" is wrong for tokens. The fork credits +1 chunk and 0 tokens (`vendor:.../post_processor.py:154`, P1 `credit_task_chunks(..., "toc", 1, 0)`), and the TOC is never embedded. `prod-oracle-config.md` records `chunk_num` 44 but no `token_num`. The index result's `chunk_count = len({c["id"] for c in chunks})` (`canonical_index.py:521`) does not include the TOC. | Specify chunk_count = main unique ids + 1 only when the TOC insert succeeded, and token_count unchanged. Pin both. Verify the Go doc/KB counters live: the Gate V replay skips completion bookkeeping (`slice5_notes.md`). | VERIFIED |
| 7 | High | gate_t_plan_v1.md:91-92 (Acc. 3) | The acceptance asserts the wrong fork failure semantics. `gen_toc_from_text` catches every `Exception` per batch and logs it (`vendor:rag/prompts/generator.py:1954-1967`), so `gather` never sees a batch error. A failed batch is dropped. If every batch fails, the result is `[]`: no TOC chunk, and the task succeeds. Only the level-assignment call (`assign_toc_levels` -> `gen_json`, `:2037`) raises and fails the task. Two unparsable answers make `gen_json` return `None` (`:1467-1478`), which is also a silent drop. P1 is identical. `toc_map.md:39` carries the same error. | Rewrite acceptance 3 and its pins: (a) one batch errors -> partial TOC, success; (b) all batches error or are empty -> no TOC, success; (c) levels-call error -> task fails, Go compensates; (d) JSON retry path; (e) adapter denials (`SideEffectDenied` is a `BaseException`, `canonical.py:35`) still fail loudly. Correct `toc_map.md`. | VERIFIED |
| 8 | High | gate_t_plan_v1.md:74-76 (T7) | "Toggle leaves its `available_int` 0 as the fork does" is wrong. The fork's toggle updates every row of the document except `compile_kwd` rows (`vendor:api/apps/services/document_api_service.py:198-206`; `document_api.py:2192-2198` filters by `doc_id` only). Go's `loadAvailabilityToggleChunkIDs` (`internal/service/document/wiki_refresh.go:62-78`) also selects every non-compiled row. A disable->enable cycle therefore sets the TOC row to 1, and the TOC JSON becomes a retrievable chunk carrying the last chunk's vectors and tokens. `toc_map.md:63-64` is wrong. | Pin the fork's behaviour: created 0, disabled 0, re-enabled 1. Record it as a fork defect (`fork_defects_for_production.md`). Hiding TOC rows from the toggle would be a deliberate, recorded deviation. | VERIFIED |
| 9 | High | gate_t_plan_v1.md:85-90 (Acc. 2) | The oracle cannot reach the stub as designed. The Gate V seed leaves the tenant model columns empty (`vision_sidecar/harness/make_spec.py:53-54`). The unadapted `_build_toc` resolves `Tenant.llm_id` through `resolve_model_config` (UUID, then provider-instance with chat->image2text fallback, then legacy; `vendor:api/db/joint_services/tenant_model_service.py:515-560`). `docker/compose.gate-v-oracle.yml` has no stub service or route. Prompt-hash fixtures cannot come from production's TOC chunk alone: the prompts are built from the lab's canonical chunk texts, the `split_chunks` batching (which depends on `max_tokens`), `message_fit_in`, and the retry-suffixed prompts. | Seed throwaway chat provider, instance and model rows plus `Tenant.llm_id` for the stub, with identical `max_tokens`/factory/`is_tools` on both sides. Add the stub to the oracle and lab networks. Generate the fixtures from the recorded canonical chunks: derive titles, levels and chunk indices from production's TOC, then render the exact batch and levels prompts. Order is not an issue: `gather` keeps result order and the stub keys by hash. | VERIFIED |
| 10 | High | gate_t_plan_v1.md:68-71 (T6) | The cloud route through a raw TCP forwarder is undefined. The staged model is `https://openrouter.ai` (`docker/config_go/tcm-models.staged.json`), `_model_endpoint` accepts `http` only (`canonical_index.py:47-51`), and `golabegress` pipes raw bytes (`tools/golabegress/main.go`). Plain http to :443 fails. https to the forwarder's name fails SNI and certificate checks. Keeping the original hostname needs name resolution to the forwarder, which is not specified. | Specify the transport (keep the upstream hostname, SNI and certificate verification, for example a forwarder alias resolved only inside the lab network), the scheme-rule change, and the destination restriction. Do not verify it with a TOC call. | VERIFIED |
| 11 | High | gate_t_plan_v1.md:95-96 (Acc. 6) | "Forwarder logs show zero connections" proves nothing. `golabegress` logs startup, accept errors and dial errors only (`tools/golabegress/main.go:46,55,70`), so a successful forwarded connection leaves no line. The unadapted oracle has no endpoint audit hook. | Make the cloud route unreachable during acceptance: forwarder stopped or detached (L14 already says "stop the forwarder between runs"), with probe evidence. Require stub request transcripts. Add a connection counter only if the count is used as evidence. | VERIFIED |
| 12 | High | gate_t_plan_v1.md:18,31-34 (vision interplay) | With vision on, the TOC payload is non-deterministic in the fork itself. `build_vision_points` writes `chunk["source_region_provenance"]` into every text chunk after the text insert (`vendor:rag/svr/task_executor.py:1239-1240`). The TOC thread deep-copies `docs[-1]` (`sorted` is shallow, so these are the same dicts) whenever its LLM calls finish (`task_handler.py:1329`). The TOC point therefore carries `source_region_provenance` if and only if the LLM finished after the vision step stamped the chunks. The inserted source point never carries it. A strict T4 "equal inherited fields" refuses fork-valid output, and the "exactly equal" lab-vs-fork oracle is racy. O1 has no vision, so acceptance never exercises TOC with vision. | Either refuse TOC+vision by name in this gate, or admit `source_region_provenance` as the one allowed extra key (value checked against the vision step's own derivation) and record the race as a fork defect. Add a TOC+vision acceptance case if it is admitted. | VERIFIED |
| 13 | Medium | gate_t_plan_v1.md:39-40 (T2 cache) | The premise "Redis is denied" is wrong, and the dict changes fork semantics. `RedisDB.get`/`set` swallow failures and return None/False (`vendor:rag/utils/redis_conn.py:182-217`), so index mode today already silently runs with a cold cache. `rag.graphrag.utils` holds its own `REDIS_CONN`; only `executor.REDIS_CONN` is `Closed()` (`canonical_bootstrap.py:264,348`). The fork's cache lasts 24 h (`rag/graphrag/utils.py:201-218`): a rerun within a day replays the same responses and gets the same TOC id. A request-scoped dict calls the model again. With `decode_responses=True`, `get` returns `str`. | Patch `rag.graphrag.utils.get_llm_cache`/`set_llm_cache` by name, store and return `str`, and pin the patch. Record the request-scoped cache as a deviation (rerun = new LLM calls and a new TOC id), or provide a Go-side cache route with the fork's key and TTL. Make the unadapted oracle start with a flushed Redis for each recording. | VERIFIED |
| 14 | Medium | gate_t_plan_v1.md:85-92 (Acc. 2/3) | A prompt-hash stub can pass vacuously. A miss returns an HTTP error, which `gen_toc_from_text` swallows (#7). Both sides then drop the same batches, and "lab equals fork" holds with a partial or absent TOC. | Acceptance requires stub transcripts on both sides: every scripted key hit the same number of times, zero misses, the levels call present, and the TOC point present with the expected entry count. | VERIFIED (code path); acceptance design |
| 15 | Medium | gate_t_plan_v1.md:36-38 (T2 key) | "Key from a lab secret file (as the vision adapter does)": the only key file is `MODEL_KEY_FILE = /run/secrets/model-api-key` (`canonical_index.py:25,446-456`). The embedding model (`:487`) and the vision model (`:331`) read the same file. Mounting a chat key there sends it as a bearer token to the Jina runtime. | Use a separate chat secret path read only by the chat adapter, and pin that the embedding and vision configs never receive it. | VERIFIED |
| 16 | Medium | gate_t_plan_v1.md:44-47, 99-101 (T3, operator rule) | "Never used for tests" has no structural guard. The runner passes `Tenant.LLMID` (`runner.go:403,419`), and the lab tenant's model columns are empty today (`make_spec.py:53`), so the plan must set the lab tenant's default chat model. Whatever it points to is what every lab TOC ingest calls: the stub during acceptance, the cloud otherwise. T3 also does not say how legacy refs (fewer than two `@`) and the chat->image2text fallback (`tenant_model_service.py:549-555`) are handled. The staged Qwen3-VL may be registered as image2text. | Gate the chat config in Go (refuse unless `api_base` is the stub's, or an explicit lab setting enables the cloud route). Record how `llm_id` is set during acceptance. Mirror the resolver's chat->image2text fallback and `_resolve_factory_max_tokens`, and refuse legacy refs by name as the vision resolver does. | VERIFIED |
| 17 | Low | gate_t_plan_v1.md:36 (T2 patch target) | `resolve_model_config` and `LLMBundle` are bound by name into `task_handler`'s namespace (`task_handler.py:43-48`). Patching `tenant_model_service`/`llm_service` alone leaves `_build_toc` on the real resolver. That path fails loudly through the denied ORM, not silently. | Patch the `task_handler` module attributes (or the class attributes `_build_toc` reads), and pin with a test that fails when only the source module is patched. | VERIFIED |
| 18 | Low | gate_t_plan_v1.md:33-34 (T2 await) | The TOC thread cannot be cancelled (`_process_toc_thread` cancels only the asyncio wrapper, `task_handler.py:1116-1126`). `asyncio.run(index(...))` (`canonical.py:366`) joins the default executor on shutdown, so a failed insert or vision step is reported only after every outstanding chat call ends. With a cloud model, that means cost after the failure. | Record the behaviour. Bound the chat client timeout, and check that the Go budget and lease cover it. Pin with a stub that delays a batch while the insert fails. | SUSPECTED (shutdown behaviour of the sidecar's Python version not exercised) |
| 19 | Low | gate_t_plan_v1.md:99-101 (operator decision) | AGENTS.md scopes the sidecar exception to "the fork's vision extraction, retrieval/fusion, reranking, grounding, citations and settings semantics" and its required dependencies and tests. The TOC step is new non-vision Python glue in `canonical_index.py` (`toc_map.md:76`). The plan does not record an operator authorization extending the exception to TOC. | Cite or obtain the operator decision that TOC (and later RAPTOR and other LLM stages) may run as sidecar glue, and update AGENTS.md or the RFC in the same change. | VERIFIED |

## Verified clean

- TOC id: `xxh64((content_with_weight + str(doc_id)).encode("utf-8","surrogatepass"))` (`task_handler.py:1336`, identical in P1). The plan's formula is right. A Go port must hash WTF-8 bytes. Go's JSON decoding turns a lone surrogate into U+FFFD, so a title containing one would be a false refusal (edge case; pin it or document it).
- The TOC override fields are exactly `content_with_weight`, `toc_kwd="toc"`, `available_int=0`, `page_num_int=[100000000]` and `id` (`task_handler.py:1329-1337`). Entry keys are `{level,title}` plus `ids` when `chunk_id` maps (`generator.py:2070-2077`; `chunk_id` popped at `task_handler.py:1300`). Every `ids` entry is a `docs[...]["id"]`, so "every ids entry is a canonical id of this attempt" holds, including the `int(0 or -1)` and negative-index quirks.
- Compensation: an admitted upsert id is journalled before forwarding (`gateway.go:601,746-760`), so a TOC point admitted through `checkUpsert` is compensated. `_rollback_insertion` deletes only journalled ids.
- `LLMBundle`'s constructor DB wrapper and Langfuse lookup are already adapted (`canonical_index.py:419-422`). `async_chat` (`llm_service.py:577-616`) does no SQL usage accounting (only `record_run_token_usage`, an in-process contextvar sink, `vendor:common/token_utils.py:84-96`).
- Tokenizer resources: `num_tokens_from_string`/`message_fit_in` use the same tiktoken encoder that index mode already exercises through `truncate` (`vendor:.../embedding_service.py:97`; `common/token_utils.py:144-150` fails loudly if the BPE table is missing). `rag_tokenizer` is imported through `rag.nlp` by `task_handler`. `rag_tokenizer.tokenize` (the title filter, `generator.py:2021`) is not yet exercised in index mode, so a pin should cover it.
- The text insert does not mutate chunk dicts beyond `_apply_document_availability` and `mom_id`; `_make_point` deep-copies (`qdrant_conn.py:861`). Without vision, the only inherited-field race is availability on a disabled document, which the TOC override sets to 0 anyway.
- `gather` preserves batch result order, so a hash-keyed stub is order-independent. Retries change the prompt (the error is appended), so each retry needs its own key.

## Tests touched

None; this is a plan review, not a code change. Pins the plan must add are listed in the Fix column: T1 range shape, `general` predicate, count adapter, cache adapter, failure-mode matrix, toggle 0/0/1, TOC+vision decision, stub transcripts, key isolation, patch target.

## Verdict

DO NOT SHIP (plan). Findings 1, 3, 4, 5, 7, 8, 9, 10, 11 and 12 must be resolved in a v2: range shape, count and checkpoint adapters, a precise T4 inheritance rule, correct failure and toggle semantics, a working oracle, the egress transport, and a structural no-cloud proof. Correct `toc_map.md` lines 39, 49 and 63-64 in the same change.

---

# Round 2 (plan v2)

Reviewer: codex gpt-6.1-sol (profile: default)

Read-only review, 2026-10-07, of `gate_t_plan_v2.md` against the vendored fork, P1 (read only), the
lab seam code, `toc_map.md` (with its Corrections section), L1-L27 and AGENTS.md. No LLM, Jina runtime
or network service was called. Codex left the tree unchanged (`git status --short`: only `.codegraph/`
and `.serena/`). Codex returned the status table and findings 20-27; the orchestrator opened every
cited anchor and confirmed it, adjusted severities where noted, and added findings 28-36 from its own
pass. `plan:` means `gate_t_plan_v2.md`.

Correction to round 1: finding 7 (c) said a levels-call error fails the task. That holds only for an
exception that escapes `assign_toc_levels`. An HTTP error does not escape: the chat client turns it into
`**ERROR**` text (finding 24). v2 and the `toc_map.md` Corrections section (lines 160-162) carried that
error forward.

## Round-1 status against v2

| # | Status | Evidence |
|---|---|---|
| 1 | RESOLVED | plan:28-32. Plan mode already runs the vendored `queue_tasks` through recording adapters (`canonical_plan.py:393-399`), one task per `pages` entry (`vendor:api/db/services/task_service.py:635-650`). |
| 2 | RESOLVED | plan:19-21 uses `parser_id.lower() == "naive"` (`task_handler.py:1001`). Index mode should also re-decide it (finding 34). |
| 3 | RESOLVED | plan:45-47. `has_canceled` is already `lambda *a: False` in index mode (`canonical_bootstrap.py:351`), and `write_interceptor` is unset, so `insert_toc_chunk` calls the patched `DocumentService` directly. |
| 4 | PARTIAL | plan:72-76 chooses the vendored overwrite. No comparison rule for the task row is given, and the parity gap stays open (finding 27). |
| 5 | PARTIAL | The inheritance rule is now precise (plan:60-69). Admission details remain: findings 20, 29 and 30. |
| 6 | PARTIAL | +1 chunk/0 tokens is right, but the Go result validator rejects it and there is no live counter acceptance (finding 23). |
| 7 | PARTIAL | Batch-exception handling is right. HTTP failures and escaping exceptions are conflated (finding 24). |
| 8 | RESOLVED | plan:87-91, 0 -> 0 -> 1, F-T-1. |
| 9 | PARTIAL | Model rows, `llm_id` and `max_tokens` are seeded (plan:105-107). Request equality and retry-environment equality are unspecified (finding 25). |
| 10 | PARTIAL | Hostname resolution to the forwarder keeps SNI and the certificate valid, but the endpoint rule still refuses https (finding 21). The forwarder needs a static address (finding 31). |
| 11 | PARTIAL | The forwarder is stopped, but there are no probes of the acceptance topology and no allowlist evidence (finding 26). |
| 12 | PARTIAL | The presence race is admitted, but the value is unchecked and the fork's deepcopy race is not recorded (findings 20 and 32). |
| 13 | RESOLVED as a recorded deviation | plan:42-44. Patching `rag.graphrag.utils` by name works because `gen_json` imports both functions inside its body (`vendor:rag/prompts/generator.py:1460`). The parity gap remains (finding 27). |
| 14 | PARTIAL | Zero misses is specified. Equal request multisets, mandatory levels calls and expected TOC contents are not (finding 25). |
| 15 | PARTIAL | A separate key path is specified, but the audit hook denies reading it (finding 22). |
| 16 | RESOLVED | plan:52-56. Finding 33 (unresolvable model) is a gap next to it. |
| 17 | RESOLVED | plan:38. |
| 18 | OPEN | v2 has no chat timeout or retry bound, and no pin for a slow TOC thread during an insert failure (finding 35). |
| 19 | RESOLVED | L11 (`go_lab_rebase_prompt.md:234-235`) and the Gate D operator decision (`go_migration_execution.md:18-22`: content-bearing inserts run fork code in the sidecar) cover the TOC glue. |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 20 | Medium | plan:66-68, 111 | Any `source_region_provenance` value is admitted, and the oracle comparison excludes it. The fork stamps a deterministic value: `region_provenance(source_pages, _region_position_int(chunk))` (`vendor:rag/svr/task_executor.py:1240-1241`, `rag/utils/vision_provenance.py:74`). A sidecar fault could plant arbitrary content under that key without being detected. | Allow absence, or a value of the `region_provenance` shape. Cross-check it against the attempt's region vision point for the same chunk when one exists (`task_executor.py:1336` derives the same function from the unit's positions). In the oracle comparison, compare the value whenever both sides carry it. | VERIFIED |
| 21 | Medium | plan:78-84; `vision_sidecar/canonical_index.py:47-51` | `_model_endpoint` accepts only `http`, and its default port is 80. `https://openrouter.ai/...` raises `model_endpoint`, and an https URL without a port would be allowlisted as :80 while the client dials :443. Only the cloud path is affected, and it fails loudly. | Add https admission for the chat config only, with default port 443 and certificate verification kept. Leave the embedding and vision rules unchanged. Pin scheme, port and host without calling the provider. | VERIFIED |
| 22 | Low | plan:39-40; `vision_sidecar/canonical_bootstrap.py:109-113` | The audit hook admits only `/run/secrets/model-api-key`, so opening `/run/secrets/chat-model-api-key` raises `file_read_denied`. The failure is loud and limited to the cloud path: with no mount, `os.path.exists` does not open the file. | Add that exact path. Pin that neighbouring paths stay denied and that the embedding and vision models never receive the chat key. | VERIFIED |
| 23 | Medium | plan:45-47, 100; `internal/visioncanonical/index.go:204-209` | `CallIndex` requires `chunk_count == distinct input ids` and `accounting` equal to it, so an N+1 result is rejected with `ErrResult` and every successful TOC attempt is compensated. The failure is loud, but the contract change is missing from the plan. | Add a separate field, for example `toc: {inserted, id}`. Validate it against the TOC id the gateway admitted. Keep `chunk_count` as the main path's count. Go adds +1 per successful TOC. Update `CANONICAL.md`. Add live doc/KB counter checks (O1 `chunk_num` 44) for success, empty TOC, failure, rerun and delete. | VERIFIED |
| 24 | High | plan:93-96, 112-113, 121; `toc_map.md:160-162` | After its retries, the chat client returns `**ERROR**: ...` text instead of raising (`vendor:rag/llm/chat_model.py:950-971` Base, `:2266-2289`/`:2400-2417` LiteLLM). `gen_json` parses that text and caches it (`generator.py:1470-1475`). A batch therefore yields `[]`, and the levels call ends at `return []` (`:2037-2056`): no TOC, task succeeds. "Level call failing -> task fails" cannot be produced by a stub HTTP error. The task fails only on an exception that escapes, such as an unresolvable model (finding 33), an empty `page_num_int` list in the sort (finding 30), a `SideEffectDenied`, or the deepcopy race (finding 32). | Rewrite the failure matrix: (a) one batch HTTP-fails -> TOC without it, success; (b) all batches fail -> no TOC, success; (c) the levels call HTTP-fails -> no TOC, success; (d) an escaping exception (unresolvable chat model, denial) -> task fails, Go compensates. Pin the retry count of the selected client class. Correct the plan and `toc_map.md` Corrections. Record that the fork caches error answers for 24 h (a rerun within a day reuses the failure) as fork defect F-T-3. | VERIFIED (code path; `json_repair` output on the error string not executed. Every non-list result gives `[]`.) |
| 25 | Medium | plan:105-111 | The stub key and request equality are undefined. The request body depends on the model name, through `_apply_model_family_policies` (`chat_model.py:932-939`, `:2840-2850`), and on `_clean_conf`. Request counts depend on `LLM_MAX_RETRIES`/`LLM_BASE_DELAY`/`LLM_TIMEOUT_SECONDS` (`chat_model.py:316-326`). Batches arrive concurrently. Zero misses alone can pass with missing headings. | Key the stub on the canonicalised actual request body. Record full bodies, and require equal request-hash multisets on both sides, with expected multiplicities, zero misses and a mandatory levels call. Assert the TOC point's expected entries, levels and `ids` from the fixtures. Pin identical factory, model name, `max_tokens`, `is_tools` and LLM retry/timeout environment on lab and oracle. Render fixtures through `split_chunks`, the Jinja prompt builders and `message_fit_in`, from the stably sorted canonical texts. Flush the oracle's LLM cache before each recording, including between failure-mode runs (F-T-3). | VERIFIED |
| 26 | Medium | plan:81-84, 117; L14 (`go_lab_rebase_prompt.md:273-284`) | L14 says "single-destination" and requires probes after every topology change. The stub, reachable from the lab ingestor and the oracle runner, and the `extra_hosts` mapping are topology changes made during acceptance. Transcripts show which calls reached the stub, but not that no other destination was reachable. | Amend L14 together with L28 in `go_lab_rebase_prompt.md`. Probe the acceptance topology with the cloud forwarder stopped. Record each attempt's endpoint allowlist (`endpoints()`) as evidence that `stub` mode admits only gateway, embedding, vision and stub. | VERIFIED |
| 27 | High (for a 100 % parity claim) | plan:42-44, 72-76 | Two parity gaps are deliberately left open. (1) Cold cache per attempt, against the fork's 24 h key `xxh64(model+system+user+gen_conf)` (`vendor:rag/graphrag/utils.py:201-218`). (2) TOC-only `chunk_ids`, against P1 invariant 170 (`P1:rag/svr/task_executor_refactor/chunk_service.py` `append_task_chunk_ids`; `P1:docs/develop/vision_rag_rebase_prompt.md:3495-3500`). Keeping the vendored bytes satisfies L1. L13 ("if the fork changes these files, re-vendor them") already applies to the `chunk_service.py` drift that predates Gate T. Nothing in Go reads `chunk_ids` beyond gateway compensation and the fresh-document guard (`forkindex/sql.go:56`, `state.go:132-139`), so there is no purge leak. | Operator decision: accept Gate T as bounded, with both gaps in the parity inventory and the vendor-refresh gate named in the ledger. Or close (1) now with a Go-side cache route (fork key, 24 h TTL, Kvrocks) and schedule (2). | VERIFIED |
| 28 | Medium | plan:63, 114; `vendor:rag/utils/qdrant_conn.py:54,1573-1583` | `insert` retries `upsert` with the same points (`ATTEMPT_TIME = 2`), and the gateway journals and forwards both copies. Under "exactly one TOC point per attempt", a resend after a transport error is refused as a second TOC point, so a fork-valid attempt fails. | Admit one distinct TOC id per attempt. Accept a byte-identical re-upsert of that id. Refuse a different second id. Pin both cases. | VERIFIED |
| 29 | Low | plan:62-63; `internal/ingestion/forkindex/gateway.go:68-88` | Keeping every admitted point's payload and vectors is linear in memory (up to `MAX_CHUNKS` 10,000 points of 2048-d JSON numbers as decoded `any`). `Chunk` has no `page_num_int`/`top_int`, so the sort cannot be ported without new fields. | Compute the source chunk id before the attempt from the canonical rows' sort keys (stable, canonical order, missing value -> 0). Retain only that point's admitted payload and vectors (last admitted copy). Vision points never take part. | VERIFIED (cost estimated, not measured) |
| 30 | Low | plan:60-63; `task_handler.py:1288-1294` | The fork's sort raises `IndexError` on an empty `page_num_int`/`top_int` list, which fails the task after insert and vision. The port must expect no TOC point and a failure there, not pick a row. | Port the Python key exactly (list -> `[0]`, missing -> 0, empty list -> failure) and pin it with an empty-list row. | VERIFIED |
| 31 | Low | plan:79-81; L22 (`go_lab_rebase_prompt.md:501-505`) | The sidecar is a child process of the Go ingestor (L22), so `extra_hosts` applies to the whole ingestor container, including Go's own resolution of that hostname. It also needs a fixed forwarder IP on a fixed-subnet network. The CA-bundle path must be readable under the audit hook. | Specify the static address and network. Record that Go's own resolution of the cloud host is redirected too. Pin a TLS handshake against a local test certificate, not the provider. | SUSPECTED (CA path not traced) |
| 32 | Low | plan:67-68 | Fork race beyond F-T-2: the TOC thread's `copy.deepcopy(docs[-1])` (`task_handler.py:1329`) iterates the dict in pure Python while the event-loop thread may be adding `source_region_provenance` to the same dict (`task_executor.py:1241`). That can raise `RuntimeError: dictionary changed size during iteration`, which fails the task. | Add it to F-T-2 in `fork_defects_for_production.md`. Do not try to reproduce it. | SUSPECTED (reasoned from CPython `_deepcopy_dict`, not exercised) |
| 33 | Medium | plan:52-56 | v2 does not say what happens when TOC is on but `Tenant.llm_id` is empty or does not resolve. The fork's `resolve_model_config` raises inside the TOC thread, so the task fails after insert and vision (`task_handler.py:1286`, `tenant_model_service.py:515-521`). | Mirror it. Go sends `chat_model_config: null` with the reason, the patched resolver raises the fork's `LookupError`, and Go compensates. Or refuse before any work, recorded as a timing deviation with the same end state. Pin either. | VERIFIED |
| 34 | Low | plan:31, 35-37 | Index mode should re-decide TOC from its own task (`parser_id.lower() == "naive"` and truthy `toc_extraction`), as `vision_decision` does, and refuse when the result disagrees with whether `chat_model_config` is present (`canonical_index.py:299` pattern). Index mode imports neither `task_handler` nor `post_processor` today (`canonical_bootstrap.py:332-380`). Importing them adds import-time surface. | Add the re-decision and refusal. Load both modules in `load_index_modules`, and pin that the process record shows no new side effect at import. | VERIFIED |
| 35 | Low | plan (absent); `vendor:rag/llm/chat_model.py:316-326`; `internal/ingestion/forkrun/sidecar.go:43` | Round-1 #18 is still open. One call can take up to 6 x 600 s plus up to about 62 s of backoff, and the levels call runs after the batches, against a 3 h index budget. A failed insert waits for outstanding chat calls. | Set `LLM_TIMEOUT_SECONDS`/`LLM_MAX_RETRIES` for the sidecar explicitly (equal on the oracle). Pin a delayed stub batch together with an insert failure. Record that the cloud path can keep calling after a failure until the calls end. | VERIFIED (code), shutdown wait SUSPECTED |
| 36 | Low | `toc_map.md:43,86` | The map still says `async_chat` does SQL usage accounting (line 43) and that the cache call "raises unless adapted" (line 86). Round 1 (#13, clean list) showed both are wrong, and the Corrections section does not fix them. | Add both to the Corrections section. | VERIFIED |

## Verified clean (round 2)

- T1: plan mode already calls the vendored `queue_tasks` without a DB. The inputs are the doc dict, the
  chunking config, the source bytes for `total_page_number`, the kb parser config and the composite
  model names. Inserts, Redis counters and `queue_product` are recorded (`canonical_plan.py:115-233`).
  `get_tasks` returns None, so reuse is unreachable. The TOC page-size rule fires on truthy
  `toc_extraction` regardless of parser, so `general` gets one task per entry.
- T2 adapter closure: `_build_toc` reads `ctx.tenant_id/llm_id/language` (`task_context.py:301-370`;
  the Go task dict carries `llm_id` and `language`, `runner.go:415-421`).
  `insert_toc_chunk -> insert_chunks` reuses the adapted `DocumentService.get_by_id`,
  `TaskService.update_chunk_ids` (vendored overwrite), Qdrant via the gateway and `has_canceled`.
  `LLMBundle` construction and Langfuse are already adapted. `progress_cb` from the thread goes to the
  locked `ProgressRecorder`. `_create_mother_chunks` is inert: `mom` is refused at request read.
- T4: between the main insert and the TOC copy, the only mutations of the chunk dicts are availability
  (before insert) and `source_region_provenance` (vision step). `_make_point` deep-copies before
  popping vectors (`qdrant_conn.py:858-905`). `text_lexical` sources exclude `content_with_weight`,
  `toc_kwd` and `page_num_int` (`text_lexical.py:26-34`). The TOC goes through the same `_make_point`
  (same `kb_id`, `text_lexical_generation_kwd`), so equality with the source point's admitted upsert
  is the right rule.
- `_build_toc`, `generator.py` and `chat_model.py` are byte-identical in P1 and the vendor (checked
  2026-10-07). Only `chunk_service.py`, `post_processor.py` and the task-handler credit differ
  (invariant 170).
- T7 toggle and the T4 id formula are as in round 1.

## Tests touched

None (plan review). Pins the fixes add: the TOC result field and its validator (Go + sidecar), the
failure matrix (a)-(d), idempotent TOC re-upsert, the source-row sort including an empty list,
provenance value checks, https/443 chat endpoint rule, chat key path in the audit hook, request-body
stub transcripts with retry environment parity, the index-mode TOC re-decision, and L14 probes of the
acceptance topology.

## Verdict

SHIP WITH FIXES as a bounded gate, if the operator accepts finding 27's two recorded parity gaps.
DO NOT SHIP if Gate T is to claim 100 % TOC parity: that needs finding 27 closed first (Go-side
fork-keyed TTL cache, and the invariant-170 re-vendor gate).

Can be applied during implementation without another plan round: 20, 21, 22, 23, 24 (including
the Corrections fix and F-T-3), 25, 26, 28, 29, 30, 31, 32, 34, 35, 36, and 33 if it is mirrored
(the pre-work refusal variant needs the deviation recorded). Needs an operator decision before
implementation: 27.

---

# Round 3 (plan v3)

Reviewer: codex gpt-6.1-sol (profile: default)

Read-only review, 2026-10-07, of `gate_t_plan_v3.md` (`v3:` below; the "Amendments (v3)" section,
lines 135-185, supersedes the v2 body) against the vendored fork, P1 at `2d3c63ea4` (read with
`git --no-optional-locks show`), the lab seam code, `toc_map.md`, `revendor_inv170_map.md`, L1-L27,
AGENTS.md and `.claude/CLAUDE.md`. No LLM, Jina runtime or network service was called. Codex left the
tree unchanged (`git status --short`: only `.codegraph/`, `.serena/`). Codex returned the status table
and findings 37-39; the orchestrator opened every cited anchor, confirmed them, and added 40-46.

## Round-2 status against v3

| # | Status | Evidence |
|---|---|---|
| 20 | PARTIAL | v3:167-168 requires equality with "the source row's vision-step value", which the gateway never observes for every valid row (finding 39). |
| 21 | PARTIAL | v3:170 adds https/443, but `_model_endpoint` is shared by embedding and vision (`canonical_index.py:47-51`, `endpoints()` :541-552). Limit the https rule to the chat config and pin that embedding/vision stay http-only. |
| 22 | RESOLVED | v3:170-171. |
| 23 | RESOLVED | v3:163-165 (separate `toc` field, `chunk_count` unchanged, live doc/KB counters). |
| 24 | PARTIAL | Escaping exceptions are now separated, but A3 says any chat failure gives no TOC, which is wrong for one failed batch (finding 38). |
| 25 | PARTIAL | v3:172-174 adds request-hash multisets, levels call, retry env. Still name identical factory, bare `llm_name`, `is_tools`, expected multiplicities and expected levels/`ids` (`chat_model.py:932-939`, `:2840-2850`). |
| 26 | RESOLVED | v3:175-177. |
| 27 | PARTIAL | A1 closes the source lag (verified below); A2 closes the cold cache in concept, but its route is unscoped (finding 37). Checkpoint and TOC redelivery need their own acceptance: the Gate V comparator compares points/objects/vectors, not task bookkeeping. |
| 28 | RESOLVED | v3:166. |
| 29 | RESOLVED | v3:169. |
| 30 | PARTIAL | v3:160 names the `IndexError`, but the exact key port (missing -> 0, scalar, list -> `[0]`, empty list -> failure) for both `page_num_int` and `top_int` is not restated (`task_handler.py:1288-1294`). |
| 31 | PARTIAL | Static forwarder IP and ingestor-wide resolution covered (v3:175-177). The local TLS/SNI/cert-verification pin and a readable CA path under the audit hook are still unspecified. |
| 32 | RESOLVED as a recorded risk | v3:160; it stays SUSPECTED, not a demonstrated fork failure. |
| 33 | RESOLVED | v3:161-162. |
| 34 | PARTIAL | v3:178 adds the re-decision. Loading `task_handler`/`post_processor` in `load_index_modules` (`canonical_bootstrap.py:332-380`) with an import-side-effect pin, and the refusal when the decision disagrees with `chat_model_config` presence, are not stated. |
| 35 | PARTIAL | v3:178-179 pins equality only. Defaults stay 600 s x up to 5 retries (`chat_model.py:316-326`) against the 3 h index budget; no chosen bound and no "insert fails while a batch is outstanding" pin. |
| 36 | OPEN | v3:180 claims the correction, but `toc_map.md` Corrections (:170-172) speak about cached failures and do not correct :43 (SQL usage accounting) or :86 ("the cache call raises unless adapted"). Corrections bullet 1 (:160-162) still says "only the level-assignment call fails the task", contradicting :170-172; the v3 body (Failure semantics, Map corrections) repeats it. |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 37 | High | v3:151-153 | `GET`/`PUT /llm_cache?key=` lets the sidecar read and overwrite any 16-hex key in a store shared by every tenant and document, with no binding to this attempt's TOC work. Every other gateway mutation is attempt-scoped (`forkindex/state.go:113-148` pattern). A faulty sidecar can store an error string or forged headings under another document's digest; that document's next TOC within 24 h uses it without calling its model. Answer to the operator's question: the fork's executor has the same unrestricted Redis access, so poisoning by faulty code is also the fork's exposure, and cross-tenant sharing is fork behaviour (key has no tenant, `rag/graphrag/utils.py:201-218`). In the lab it is a gateway-contract gap, not a parity gap. Exploitability is bounded: a victim key needs the victim's exact prompt bytes and bare model name. | Specify an admission rule before implementing the route. A lighter option that keeps fork semantics: the sidecar sends `(llm_name, system, user, str(gen_conf))`; Go recomputes `xxh64` (seed 0, lowercase hex) over the UTF-8 concatenation (byte-exact, no dict interpretation); require `llm_name` == the attempt's resolved chat model; admit only attempts with `chat_model_config`; admit a PUT only for a key that missed on GET in the same attempt; mutation fence on PUT. Residual risk then equals the fork's. Tenant scoping would change parity and needs a separate operator decision. | VERIFIED |
| 38 | Medium | v3:158-162; `toc_map.md:160-162,170-172` | A3 says any chat failure gives no TOC, and acceptance 3 expects "stub HTTP 500 on a batch -> no TOC". With several batches, `gen_toc_from_text` drops only the failed batch (`generator.py:1954-1967`) and `run_toc_from_text` keeps the others (`:2013-2037`): a partial TOC is written. Implementing or asserting A3 literally contradicts the fork. | Restore the four-case matrix: one batch fails -> TOC from surviving batches, success; all batches fail -> no TOC, success; levels call HTTP-fails -> no TOC, success; escaping exception -> task fails, Go compensates. Pin a mixed success/failure run. Fix the toc_map Corrections bullet 1 and the v3 body. | VERIFIED |
| 39 | Medium | v3:167-168 | Unconditional equality with "the source row's vision-step value" is not checkable. The fork stamps `source_region_provenance` on chunk dicts only after the text upsert (`task_executor.py:1234-1241`), and never re-upserts text points; region units skip native-prose chunks (`_region_chunk_candidates`, :603-620); structural units classify block positions, not the chunk's (:1334-1336). A native-prose last row has provenance but no matching point. | Keep finding 20's conditional rule: exact shape always; compare against an ordinary region unit only when one exists with the same source positions; never against page or structural provenance; compare the value in the oracle when both sides carry it. Pin native-prose and structural cases. | VERIFIED |
| 40 | Medium | v3:151-153 (adapters); `vendor:rag/prompts/generator.py:1461,1470-1475`; `vendor:rag/utils/redis_conn.py:182-217` | Adapter error semantics are unspecified. `get_llm_cache` is called outside `gen_json`'s try, `set_llm_cache` inside it; the fork's `RedisDB.get/set` swallow every error. If the adapter raises on a gateway 409 (stopping), 5xx or the planned size-cap refusal: a failed `set` is caught as "Loading json failure", triggers a second model call with the error-feedback prompt, then returns `None`; a failed `get` drops a batch, and on the levels call escapes `run_toc_from_text` and fails the task where the fork succeeds. | Adapters mirror `RedisDB`: log, return `None`/`False`, never raise; record a cache-error count in the index result (no hidden failures). Over-cap value = silent non-write, recorded; choose the cap above the largest answer `max_tokens` allows. Prefer patching `rag.graphrag.utils.REDIS_CONN` with a gateway-backed `get`/`set` so the vendored key derivation runs unchanged. Pin 409/5xx/over-cap. | VERIFIED |
| 41 | Medium | v3:151-155; `vendor:rag/graphrag/utils.py:201-218` | Stub and cloud answers share one store. The key has no endpoint, factory or base URL, and the stub serves the tenant's real model name; stub fixtures cached under `forkllm:*` would answer a later `cloud` run with identical prompts for 24 h. The plan flushes only before recordings. | Go namespaces the store by `fork_sidecar.chat_model` mode (`forkllm:stub:` / `forkllm:cloud:`), set by Go, never by the sidecar; or flush on every mode change. Pin. | VERIFIED |
| 42 | Low | v3:138-148; `vendor:...` vs P1 `document_service.py:1230-1253` | The `credit_task_chunks` adapter is described as recording "deltas". The fork returns new minus stored phase total (0 on an unchanged repeat). A stateless adapter returning its arguments differs on a repeated call within an attempt. No persistent Go `chunk_credit` column is needed: Go purges and rebuilds per run and `ApplyDocCounts` (`internal/service/document/document_crud.go:164-200`) applies absolute document totals and only the difference to the KB. | Adapter keeps per-phase totals for the attempt, returns fork-equal deltas, refuses phases other than `toc` and foreign ids, and the result carries the final phase totals. Extend `fork_redelivery_test.go` with a TOC range, including an unrelated document's KB baseline. | VERIFIED |
| 43 | Low | v3:138-141; `go_lab_rebase_prompt.md:18-27`; `.claude/CLAUDE.md` Boundary; `go_migration_execution.md` | The exception is "recorded" only in the plan. L1 still names `3ce39fb67` and says "Never re-copy"; the CLAUDE.md boundary and the ledger are unchanged. The exception itself is justified and narrow (one commit, the 14 allowlisted files, committed blobs). | Before any copy: amend L1 and add a ledger entry naming `2d3c63ea4`, the 14 paths, the committed-blob method, and that later P1 commits need a new decision and that it grants no runtime import/mount or production write. The CLAUDE.md line is operator-owned: the operator edits it. | VERIFIED |
| 44 | Low | `vision_sidecar/vendor_tool.py:59-60,123-127,173,181`; v3:138-141 | The tool cannot do A1: `audit` reads working-tree bytes and writes the manifest with mode `x`, `copy` refuses an existing vendor root, `verify` does not prove `source_head` owns the bytes. Its `git()` calls lack `--no-optional-locks`, so `audit`'s `git diff HEAD` on P1 can refresh P1's index (write effect SUSPECTED). | Add a verified `update` action (check current vendor against the old manifest, write exactly the 14 blobs from `git --no-optional-locks show 2d3c63ea4:<path>`, re-hash unchanged files against the new commit, recompute dependencies, write the new manifest); add `--no-optional-locks` to every git call. | VERIFIED (tool), SUSPECTED (index write) |
| 45 | Low | `internal/ingestion/forkrun/runner.go:203-207`; `internal/ingestion/service/fork_document.go:101` | After the re-vendor the fork FAILs a zero-range document with "Nothing to parse: ..." (P1 `task_service.py` zero-range branch, after `reset_chunk_counts(doc, 0, 0)`); Go's comment says the fork leaves it RUNNING and its error text differs. Go also derives provenance from the manifest at runtime, so the lab app image must be rebuilt before the Gate D trial. | Mirror the fork's FAIL state and message, update the comment, pin with a zero-range plan through the strict plan contract (no ledger rows, no counter seed). Rebuild the app image before the regression runs and record its build. | VERIFIED |
| 46 | Low | v3:145-148; `revendor_inv170_map.md:322-323` | The regression set omits the five vendored inv-170 tests (`test_lifecycle_inv170.py`, `test_chunk_checkpoint_inv170.py`, `test_post_processor.py`, `test_task_executor.py`, `test_document_service_purge.py`; SQLite-based, runnable offline in the lab runtime) and a duplicate-id fixture for the `dict.fromkeys` checkpoint change. The map says "the oracle side (production) must have its Redis flushed": the oracle is the throwaway `compose.gate-v-oracle.yml` Redis (`harness/oracle.sh:40`, `down -v`); production `rf-redis-1` must never be touched. | Add the tests and the fixture; reword the map line. | VERIFIED |

## A1 verification (re-vendor)

- P1 `git log 3ce39fb67..HEAD` lists only `2d3c63ea4`. All 1231 manifest entries re-hashed against
  `2d3c63ea4` blobs: exactly the 12 modified files differ; none missing. Of the 18 changed files, 14
  pass `vendor_tool.safe_name` (9 code, 5 tests incl. 2 new); docs and `scripts/verify_vision_rebase.sh`
  do not.
- A scratch copy of the vendor tree with the 14 blobs replaced has 1233 files, and
  `vendor_tool.dependencies` over it equals the current manifest's `dependencies` block (the 3
  pre-existing `missing_local_imports` unchanged). The 14 files are the full static closure.
- Index mode reaches the new code only through `insert_toc_chunk` (`append_task_chunk_ids=True` ->
  `TaskService.get_by_id`, then `credit_task_chunks`). The main insert writes the deduplicated list
  only. Index mode never calls `credit_task_chunks("chunking")` (it computes accounting itself,
  `canonical_index.py:524-529`). `TaskService.get_by_id` has no other reachable caller in index mode
  (`task_executor.py:326,341` and `document_service.py:1671` are executor/settle paths). The vision step
  does not write `chunk_ids`.
- The oracle builds its schema with `init_database_tables()` (`harness/oracle_run.py:240-241`), so the
  re-vendored `Task.chunk_credit` column exists there; no lab MySQL column is needed.

## Verified clean (round 3)

- A2 key: `xxh64()` seed 0 over UTF-8 `str(llm_name)+str(system)+str(user)+str(gen_conf)`, 16 lowercase
  hex; read and write keys use the same tuple (`generator.py:1462,1472`). TOC `gen_conf` is
  `{"temperature": 0.0, "top_p": 0.9}` with no `max_tokens`, so `_clean_conf`'s in-place `del`
  (`chat_model.py:359-364`) never mutates it between get and set; `str()` is the insertion-ordered repr.
  Value is the post-regex answer; empty is a miss; TTL 86400 s reset on every set, not on get; error
  answers cached (F-T-3). A `forkllm:` prefix is safe: the stores never meet production.
- Poisoned cache content cannot add foreign `ids`: `ids` are attached from the current document's
  chunk indices after the model answer (`toc_map.md` post-processing), so finding 37's harm is forged
  titles or a suppressed TOC, not cross-document ids.
- Gateway `GET /task/chunk_ids` + replace `PUT` is consistent with `serveCheckpoint`
  (`state.go:113-148`): the fork writes the merged string itself; compensation keeps the first prior
  value.
- A4 order is sound once 37-46 are folded in.

## Tests touched

None (plan review). Pins the fixes add: four-case failure matrix incl. a mixed batch run; conditional
provenance (native-prose, structural); cache adapter 409/5xx/over-cap non-fatal; stub/cloud namespace;
cache admission (key recompute, model binding, GET-miss binding); credit adapter deltas and TOC
redelivery; zero-range plan and Go FAIL text; vendored inv-170 tests; duplicate-id checkpoint fixture;
https only for chat.

## Verdict

DO NOT SHIP as written: finding 37 needs a reviewed cache-admission design before the A2 route is
built. A1 is correct in scope and may proceed.

May go into implementation without another plan round: A1 with 43 (record first), 44, 45, 46 and 42;
38; 39 (conditional rule); 40; 41; and the PARTIAL mechanical items 21, 25, 30, 31, 34, 35, 36. Needs
a plan amendment and review first: 37 (A4 step 3 is blocked until then; steps 1-2 are not).

---

# Round 4 (plan v3.1)

Reviewer: codex gpt-6.1-sol (profile: default), verified and extended in-model against committed
HEAD `7680e68e8` (vendor tree and sidecar read at HEAD; the concurrent A1 edits under
`vision_sidecar/` and `internal/` were not relied on). Scope: `gate_t_plan_v3.md:187-218`
(Amendments v3.1) against round-3 findings 37-41. No LLM/Jina calls; production untouched; the only
probe was `json_repair`/`xxhash` from the lab runtime backup (`/mnt/backup/ragflow-go-lab/python-runtime-20261002`).

## Round-3 status against v3.1

| # | Status | Evidence |
|---|---|---|
| 37 | PARTIAL | The admission rule (v3:190-199: Go recomputes the key from the inputs, binds `llm_name` to the attempt's chat config, PUT only after an own miss, mutation fence) is the right design, but the mechanism named at v3:204-205 cannot carry the inputs (finding 47). Empty-value misses are undefined (finding 48). |
| 38 | RESOLVED | v3:210-213 restores the four-case matrix with a mixed-run pin; `toc_map.md` Corrections bullet 1 (:160-163) now matches. The A3 body (v3:158-162) still reads "any chat failure -> no TOC"; A3' supersedes it. Static read: batch exceptions caught at `generator.py:1965`; `**ERROR**` text parses to `''` (json_repair 0.60.1, probed) and gives `[]` at :1964; the gather at :2005 re-raises only an escaping exception; an empty levels answer returns `[]` at :2038. |
| 39 | RESOLVED | v3:214-216: shape always, value only against an ordinary region unit with the same positions. Carry the native-prose and structural pins and the oracle comparison as checklist items (not restated in A3'). |
| 40 | PARTIAL | v3:202-203 states non-raising, logged, counted failures and silent over-cap non-writes. Open: the "never raise" scope is wider than the fork's (finding 49), the cap value is unnamed (finding 50), and the `REDIS_CONN` mechanism it names is infeasible (finding 47). |
| 41 | RESOLVED | v3:200-201: Go-set `forkllm:stub:` / `forkllm:cloud:` namespaces, TTL 86400 s on every write. |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 47 | High | v3:202-205 vs v3:190-194; `vendor:rag/graphrag/utils.py:201-218` | A2' contradicts itself: a patched `REDIS_CONN` only ever receives the digest (`REDIS_CONN.get(k)` :207; `REDIS_CONN.set(k, v.encode("utf-8"), 24 * 3600)` :218), never `(llm_name, system, user, gen_conf)`, so Go cannot recompute the key or bind the model; implemented literally the route falls back to finding 37's unscoped digest admission or cannot work at all. The `REDIS_CONN` wording came from round 3's own finding-40 fix and conflicts with finding 37's fix; this round corrects it. Patching `REDIS_CONN` is also the wider blast radius: the same `rag.graphrag.utils` binding serves the embed and tag caches (:228, :242, :259 `mget`, :278, :290), and mutating the shared `RedisDB` instance instead of rebinding the name would reach `RedisDistributedLock` (`task_handler.py:58,703`). | Patch at the function boundary: install adapters as `rag.graphrag.utils.get_llm_cache(llmnm, txt, history, genconf)` and `set_llm_cache(llmnm, txt, v, history, genconf)` in `load_index_modules` (`canonical_bootstrap.py:332`). This needs no vendored edit because `gen_json` imports both names at call time (`generator.py:1460`), covering every batch (:1958) and the levels call (:1946). The module-level bindings at `task_executor.py:64` and `chunk_post_processor.py:40` are off the TOC path and keep the originals, whose Redis stays guarded (connect -> `SideEffectDenied`, a `BaseException`, `canonical.py:35`). Do not touch `REDIS_CONN`. The derivation moves to Go and is pinned against fork-computed keys (already v3:192, 206). Add pins that `gen_json` resolves the adapter and that the graphrag `REDIS_CONN` stays guarded. Adapters return `None` (the fork's `set_llm_cache` discards the bool, :218); v3:203's "set failures return False" goes. | VERIFIED |
| 48 | Medium | v3:195; `vendor:rag/graphrag/utils.py:208`; `generator.py:1462-1475` | "Missed on GET" is undefined for a stored empty value. The fork caches `""`: an empty answer parses without raising (`json_repair.loads('') == ''`, probed) and `gen_json` sets it; `if not bin` treats `""` as a miss, so the next call regenerates and overwrites. If Go reports a stored `""` as a hit, it refuses the PUT, the lab keeps `""` and calls the model on every rerun, while the fork's second run hits. The rerun acceptance ("second run makes no stub calls") then fails. | Miss = absent or empty; Go returns a miss and records it for PUT admission. Pin. No other rule change is needed: the fork's TOC path never sets without a prior falsy get (`gen_json` :1462 -> :1475; `gen_json_validated`'s set after a schema-rejected hit, :1596-1631, is not on the TOC path); within one TOC run every key is distinct (each batch's user prompt embeds global chunk indices, :1960, :1983), and concurrent attempts each hold their own miss (last writer wins, as in the fork). | VERIFIED |
| 49 | Low | v3:190-192, 202-203; `utils.py:204,216,218`; `generator.py:1460-1477` | Strict UTF-8 encoding is fork behaviour, not a transport detail. A lone surrogate in a chunk or the levels titles makes `get_llm_cache` raise `UnicodeEncodeError` before Redis, outside `gen_json`'s try: the batch is dropped (`:1965`) or the levels call escapes and fails the task. On set, the key or value encode raises inside the try and counts as a parse failure (second model call). The batch text is built with `ensure_ascii=False` (:1960); `task_handler.py:1322` uses `surrogatepass` for the TOC id. An adapter that ships Python `str` over JSON changes this: Go's decoder maps the escape to U+FFFD, caches under a different key and proceeds. "Never raise" (v3:202) would also swallow the encode error. | The adapter first does the fork's strict `.encode("utf-8")` of `str(llmnm)+str(txt)+str(history)+str(genconf)` (and of `v` on set) and lets the error propagate; only transport/gateway failures return `None`. Send the four `str()` values as UTF-8 bytes in the request body, not a query string (the levels prompt is `str(all titles)`, bounded only by `message_fit_in`). Pin with a lone surrogate in each position. | VERIFIED |
| 50 | Low | v3:196 | The size cap is unnamed. TOC `gen_conf` carries no `max_tokens` (:1961, :2037), so the bound is the chat model's output limit. A cap below it is a silent non-write recorded only as a counter, and the rerun acceptance fails with no error. | Name the cap from the configured chat `max_tokens` (bytes, with UTF-8 headroom) and assert a zero cache-error count in acceptance runs. | VERIFIED |
| 51 | Low | v3:193; `tenant_llm_service.py:714`; `tenant_model_service.py:515-539`; `task_handler.py:1288` | The model binding holds only if the TOC bundle is built from Go's `chat_model_config` (`chat_mdl.llm_name = model_config["llm_name"]`). The fork's `_build_toc` calls `resolve_model_config` (DB-backed, denied in index mode), whose `llm_name` depends on the branch: by id, provider instance (bare name after `split_model_name`), or by type and name. If Go's `llm_name` differs from what the fork resolves for the same `llm_id`, lab keys and request bodies differ from the oracle's (finding 25), even though the binding check passes. | The seam patches `resolve_model_config` for CHAT to return Go's config. Pin the bound `llm_name` through that patched path, not against a constant, and pin Go's name equal to the fork's resolution for the oracle tenant. | VERIFIED (code), SUSPECTED (whether Go's resolver differs today) |

## Verified clean (round 4)

- Key inputs are exactly as the fork passes them: get `(chat_mdl.llm_name, system_prompt, user_prompt, gen_conf)` (`generator.py:1462`), set `(chat_mdl.llm_name, system_prompt, ans, user_prompt, gen_conf)` (:1475); the hash is `str(llmnm)+str(txt)+str(history)+str(genconf)` with seed-0 xxh64 and a 16-hex digest. `RedisDB` uses `decode_responses=True` (`redis_conn.py:131`): get returns `str` or `None`; get/set swallow `Exception` (:182-217).
- Before A2' the TOC cache call raises: `graphrag.utils.REDIS_CONN` is the real `RedisDB`; a connect hits the audit hook's `SideEffectDenied` (`canonical_bootstrap.py:97-101`), which `RedisDB`'s `except Exception` does not catch. `load_index_modules` closes only `executor.REDIS_CONN` (:348). `toc_map.md:86` is correct.
- No other TOC-path code uses the graphrag `REDIS_CONN` binding: `insert_toc_chunk` (`post_processor.py:121-151`) makes no cache call; locks and cancellation use other bindings (`has_canceled` is patched, `canonical_bootstrap.py:351`).
- A3' matrix matches `generator.py:1954-2038` (see 38); the escaping cases are non-`Exception` raises and errors outside `gen_toc_from_text` (levels-call cache errors, finding 40/49).
- Namespacing (41) and the shared cross-tenant store keep fork read semantics; writes are limited to the attempt's own misses.

## Tests touched

None (plan review). Pins added this round: adapter resolved by `gen_json` at call time while the graphrag `REDIS_CONN` stays guarded (47); empty stored value = miss, PUT admitted (48); lone surrogate in each key position and in the value (49); acceptance cache-error count 0 at the named cap (50); model binding through the patched resolver (51).

## Verdict

Codex verdict: DO NOT SHIP as written (finding 47). Reviewer verdict: SHIP WITH FIXES. A2' may go to
implementation without another plan round once v3:202-205 is replaced by the function-boundary
adapter (47) and the miss definition (48) is added; 49-51 are checklist items of the A2' slice. A3'
may proceed. The partial items 21, 25, 30, 31, 34, 35, 36 and the pins for 39 stay as slice checklist
items.
