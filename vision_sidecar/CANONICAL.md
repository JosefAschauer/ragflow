# Fork canonical computation v2

Status: implementation gate approved October 2, 2026; not an exposed product API.

INTENT: the lab compares two different canonical parsers; the approved task requires the copied fork to compute canonical chunks; the RFC now assigns computation to Python and all durable writes and authorization to Go.

## Modes

One-shot modes of `canonical.py`, selected by the request's `schema`, one request per subprocess:
- canonical `fork-canonical.v2` (this document, below);
- index `fork-index.v1`, plan `fork-plan.v1`, enrich `fork-enrich.v1`, visual graph `fork-vg.v1` (sections below);
- abstain `fork-abstain.v1` (`ABSTAIN.md`): the abstain export and A/B of `ragflow_server --fork-abstain`.

Long-lived workers, each with its own entrypoint and frame protocol (`canonical_bootstrap.LONG_LIVED_MODES`):
- query `fork-query.v1` (`QUERY.md`, `canonical_query.py`);
- validate `fork-validate.v1` (`VALIDATE.md`, `canonical_validate.py`);
- admit `fork-admit.v1` (`ADMIT.md`, `canonical_admit.py`);
- answer `fork-answer.v1` (`ANSWER.md`, `canonical_answer.py`);
- probe `fork-probe.v1` (`PROBE.md`, `canonical_probe.py`): query mode for the fork's coverage and evaluation jobs.

## Frozen initial transport

One JSON request and one JSON result over stdin/stdout per subprocess. JSON field names below are the transport envelope, never replacements for canonical chunk field names. No server route, credentials, Docker socket or production source mount is implied. The parent supplies executable/arguments as trusted configuration, never from request data. Logs must not pollute stdout or leak input/credentials. Failures return nonzero without a success envelope; a canonical or index failure may write one `fork-failure.v1` document (the fork's last negative-progress text, at most 2000 characters, cut at the source with `…`). Input/output/resource limits are explicit fail-closed limits, never truncation; the one exemption is that document's marked source cut of a diagnostic text.

Request required fields:

- `schema`: exact `fork-canonical.v2` (v1 removed 2026-10-03).
- `request_id`: nonempty bounded identifier.
- `scope`: `tenant_id`, `kb_id`, `doc_id`, `generation` (nonempty strings).
- `profile`: exact `fork-python-v1`; persisted parser selection, not a chat toggle.
- `source`: `name` (plain filename), `sha256`, `bytes_b64` (original binary).
- `task`: original fork task/settings object; its document, tenant, dataset and name must agree with the envelope. Keep original parser configuration, not a reduced vision-only settings projection. Any unsupported dependency/model capability must fail explicitly.
- `image_model_config` (2026-12-02, P-PARSERS T1): `null`, or the tenant's image model for figure description as Go resolved it in the fork's order (`get_tenant_default_model_by_type(tenant, VISION)`): the chat slot's shape, `ref` (the task's `img2txt_id`, 1-512 characters; `image_model_ref` otherwise), `llm_factory`, `llm_name` (non-empty strings), `model_type` exactly `vision` (`image_model_type`), `api_base` (non-empty, http or https, a host the endpoint pattern admits; the stub URL in stub mode), `max_tokens` (an integer, at least 0), `mode` (`stub` or `cloud`, `image_model_mode`), and optionally `profile`, `runtime_model_name` (at most 512 characters or null) and `is_tools` (boolean or null). Never `api_key`, `api_key_payload` or `id` (`image_model_credential`, `image_model_payload`, `image_model_id`); any other key or shape is `image_model_config`.
- `image_model_unresolvable` (2026-12-02): the literal `true` or `false`; `true` when the tenant has a default the fork's resolver raises on (the fork then parses without figure descriptions).
- The guard `figure_inputs`: exactly the tasks the fork describes figures for (`canonical.describes_figures` on the task: not an EPUB, layout `DeepDOC` by default, a truthy `img2txt_id`, never stripped) carry Go's decision, a config or `image_model_unresolvable: true`, never both; every other task carries `null` and `false`. A task with a truthy `tenant_img2txt_id` is refused (`task_tenant_img2txt_id`): Go resolves the id step and sends none. Go's `ValidateRequest` checks the same keys and shapes on the raw JSON before it decodes them.
- `chat_model_config` (2026-12-03, P-PARSERS T2 U2): `null`, or the chat model of the LLM chunk extras (keywords, questions, metadata extraction) as Go resolved the document's effective id: exactly the index request's chat-slot fields (`ref`, `llm_factory`, `llm_name`, `model_type` `chat`, `api_base`, `max_tokens`, `mode`; optional `profile`, `runtime_model_name`, `is_tools`; never a key or an id; `canonical_index.check_chat_config`, shared with the TOC slot). Its endpoint is admitted like the image model's; cloud mode needs the chat key file before any work (`chat_model_key`).
- The guard `extras_inputs`: tag sets (`kb_parser_config.tag_kb_ids`) are refused first (`unsupported_model_capability`); exactly the tasks that run a chat extra (the fork's gates, `canonical.llm_extras`) carry a config, and its `ref` is the fork's effective id (`canonical.chat_llm_id`: the document's `parser_config.llm_id`, else the task's `llm_id`, by Python's `or`; `chat_model_ref` otherwise). `build` gives the fork's context that id as the task's `llm_id` (`task_handler.py:1032-1033`); the tenant row keeps the request's own. The extras run the fork's code unchanged: the lookup answers exactly the slot, a model the child cannot build is `chat_model_construction`, and the LLM cache is off in parse mode (both cache functions answer a miss and store nothing; deviation X1). A provider error is the fork's: keywords and questions skip the chunk, metadata parses the error text like an answer (an open schema can keep its JSON body). A denial of the async client's connect leaves the parse as `runtime_failure:BaseExceptionGroup:...`.

Result required fields:

- Same `schema`, `request_id`, `scope`, `profile`.
- `source_sha256`: original source digest.
- `provenance`: `fork_commit`, `manifest_sha256` identifying the actually verified vendored source.
- `chunks`: original complete fork-produced JSON objects, requiring original `id`, `doc_id`, `kb_id` and string `content_with_weight` (including empty strings), preserving all present fields, absence, IDs, numeric values, content bytes, geometry, source blocks and display companions. Do not use JSON float64 conversion in Go; use raw JSON/number-preserving decoding. Fork-produced wall-clock fields remain data, not evidence of repeat-run nondeterminism in canonical IDs.
- `objects`: original object intents, each with `bucket`, `key`, `bytes_b64`, `sha256`, `size`. Preserve original canonical/display keys and actual encoded bytes. No synthetic backing objects. Object duplicates may be identical, never conflicting. Every returned image reference must resolve against returned objects or an explicitly authorized read snapshot; initial fresh-document mode has no pre-existing snapshot.

Optional result field:

- `extras_failures` (2026-12-03, P-PARSERS T2 U12, a lab addition): present exactly when the request carries a `chat_model_config`: `{"keywords": n, "questions": n, "metadata": n}`, per chat extra the chunks whose model call ended in the chat client's error text (each 0 to the chunk count). The fork skips those chunks silently and the lab keeps the chunks as the fork produced them; Go names the counts in the range's canonical step message.
- `executed`: present when the processor ran external programs; an array of `{program, count}` with distinct nonempty programs and positive counts. Audit data, never an instruction to Go.
- `document_metadata_writes` (2026-12-03, P-PARSERS T2 U3): present only when the fork wrote document metadata during chunking. An array of 1 to 3 writes in the order the fork calls its writers, each writer at most once: `{"writer": "outline", "meta": ...}` (the PDF outline, `chunk_builder.extract_outline`), `{"writer": "extracted", "meta": ..., "schema": ...}` (the model-extracted metadata, `chunk_post_processor.generate_metadata` through `merge_extracted_metadata`, with the JSON schema the fork passed) and `{"writer": "built_in", "meta": ...}` (`apply_built_in_metadata`: `update_time`, `file_name`). Each `meta` is the writer's fresh input (the capture answers each read with an empty record). Go replays the writes of all ranges, in range order, onto the stored record under the Kvrocks lock with each writer's own rule (`forkrun.ReplayMetadata`); they are not interpreted at this boundary. Any other shape is `document_metadata_writes`; a second write by one writer is `metadata_conflict`.

Computation path: the fork worker's default `TE_RUN_MODE` "0" refactored `ChunkService(TaskContext).build_chunks`, which applies the dataset Element-grouping config before parsing. Chunks carrying `mom` or `mom_with_weight` (a non-empty effective `children_delimiter`) reject on both sides; their parent rows are not ported.

Go validates the complete result against independently trusted request scope and expected provenance before making it available to a mutation applier. Unknown envelope fields/schema, duplicate JSON keys, duplicate/conflicting IDs or objects, foreign scope, missing image objects, malformed/nonfinite numbers, invalid hashes/base64/lengths and cancellation fail closed. Geometry/image/source-block fields are conditional; never require them on every text chunk or synthesize them from neighboring data. A digest is integrity, not authentication. The process boundary and trusted coordinator own authorization; this initial contract does not claim a complete authentication system.

Python may compute and capture object puts in memory; it must not contact SQL, Qdrant, Redis, object storage or external model endpoints, with one exception: the image model's endpoint, only when the request's `image_model_config` is a config, admitted by host and port (`canonical_index.image_endpoint`, `allow_endpoint`; https defaults to 443, http to 80). Since 2026-10-03 (operator decision) process creation is allowed and recorded rather than denied: the fork's own tools (Tesseract under Docling, native capability probes) run unchanged. The audit-hook denials govern the Python process only; children are bounded by the container (network none, read-only root/sources/resources, no capabilities, PID limit; writable tmpfs `/tmp`, plus the trial directory in the Go-caller acceptance runner). The optional `executed` inventory lists programs the Python process starts directly, as named in their arguments. No production/test fake parser or imported unit-test bootstrap may be used to claim a deployed processor. If direct source imports need unavailable optional dependencies, fail honestly and isolate the missing prerequisite; do not replace an algorithm with a stub. Single-job subprocess execution prevents global adapter state leaking between concurrent jobs. Vendored algorithms and lockfiles remain byte-identical.

Ownership and image-reference checks apply to known top-level task/chunk fields, not arbitrary metadata keys that happen to share their names. Preserve nested open dictionaries unchanged. Resolve an image name against complete authorized `(bucket, key)` identities, never split on the first hyphen; reject ambiguous concatenations. Actual authorization still belongs to the trusted coordinator.

Process creation is recorded, not denied (see above); the former import-phase `PermissionError` denial and eager threadpoolctl initialization are removed.

**Figure description (2026-12-02, P-PARSERS T1).** For a config or the unresolvable flag, `canonical_bootstrap.install_figure_adapters` replaces, by name and before `build` runs: `tenant_model_service.resolve_model_config` (only the call for this tenant, the VISION type or its legacy name `image2text`, and the task's `img2txt_id` is answered: the slot's config with the image key and `model_type` `vision`, or the fork's `LookupError` when Go found the default unresolvable; every other call goes to the original); for a config also `figure_parser.LLMBundle` (the fork's bundle, a construction failure ends the parse as `image_model_construction`), model construction without its ORM and Langfuse side effects (`install_model_construction`), and `figure_parser.picture_vision_llm_chunk` (the figure-job wrapper, below). The CV class is the fork's own, chosen by `llm_factory`. The image key is its own secret, `/run/secrets/image-model-api-key`, readable only in canonical mode (`CANONICAL_READS`) and read only in cloud mode, before any work (`image_model_key`); stub mode sends the chat placeholder and never opens it. The error layers:

1. The default cannot be resolved: no default, or rows the fork raises on: the fork's silent parse without descriptions; Go logs the reason and the range's canonical step message ends with `figure descriptions skipped: image model not resolvable`. A resolved model the sidecar cannot build (no CV class): `image_model_construction` (a recorded deviation from the fork's silent skip, T1 design D4).
2. A provider error on one figure (`callback(-1, …)`): `parser_failure` with the fork's message in the failure document.
3. Any other `Exception` out of the figure step: the fork's own `Visual model error: … Skipping figure parsing enhancement.` progress; the figures keep their text without a description.
4. A `BaseException` inside a figure job (a denial): the document fails with the denial's own code (for example `side_effect_denied`).

Layers 2 and 4 cannot hang: the figure-job wrapper records a `BaseException` that is not an `Exception` in the failure latch with its boundary code and raises the fork's `TaskCanceledException`, which the `@timeout` thread queues and the fork's wait loop answers by cancelling the queued jobs; `compute` then raises the recorded code. **Failure latch:** `canonical.record_failure(code, message)` keeps the first failure of the parse as one record of code and message (thread-safe, later calls change nothing); `compute` reads it when `build` raises an `Exception` and again after `build` returns, so a recorded failure whose carrier a handler swallowed still ends the parse; `progress` writes the record but never reads it.

**Docling fallback (2026-12-02).** The fork's OCR fallback for a PDF Docling rejects (`rag.app.naive.by_mineru`, `by_paddleocr`, read from the module's globals by the fallback loop) is replaced by a function that raises `SideEffectDenied("docling_fallback")`: such a document fails by that name. The fix, an OCR model slot in parse mode, is the follow-on unit T-OCR (register RC-383).

**Failure document.** A negative progress (`progress(prog < 0, msg)`) records `msg` (`str(msg)`; `None` or empty records nothing; recording never raises) in the failure latch, with the code `parser_failure`, and then ends the run as `parser_failure`, as before; a figure job's negative progress is recorded the same way, and only the first failure's code and message are kept. `main` writes the message only when the code it reports is the recorded code. On that failure `main` writes the stderr code line first, then, in its own guard and only when no result byte reached stdout, one line to stdout: `{"schema":"fork-failure.v1","progress_msg":"<text>"}`, ASCII JSON (`json.dumps` default escaping). The text is the fork's own, unformatted; longer than 2000 code points, it keeps the first 1999 and ends with `…`. The code stays `failure_code`'s and comes from stderr only; Go reads the message only from this document, only beside a matched code, and refuses anything but this exact shape (duplicate, unknown or case-variant keys, trailing data, an invalid escape including a lone surrogate, a non-string, an empty or over-2000-rune message, a document over 32 KiB): the message is dropped, the code kept. The shared golden is `testdata/fork_failure_document.json`.

## Acceptance checklist

- [x] Real copied-fork parser entrypoint with deny-by-default side-effect adapters; initial DeepDOC PDF path observed, not all parser modes.
- [x] Go request/result validation and bounded cancellable subprocess caller, independently race-tested offline; actual parser round-trip gate remains separate.
- [x] Actual mixed-PDF Go→Python round trip, 41.61s: original canonical fields and actual encoded image bytes match the recorded fork fixture; natural creation timestamps remain present and differ between runs. No test bootstrap or diagnostic observer in the accepted run.
- [x] Negative scope/provenance/schema/object/cancellation tests, including required content, hyphenated image identities and open metadata preservation.
- [x] Independent Astra reviews and main-agent verification, with failures and evidence retained in the [dated audit](../docs/develop/audits/go_canonical_transport_2026-10-02.md).
- [x] 2026-10-03 v2: the Oct 2 run used the original `task_executor.build_chunks`, not the live worker's default refactored path. The sidecar now runs `ChunkService.build_chunks`; the retained fixture reproduces Oct 2 canonical fields and object bytes exactly (timestamps aside). Entry-path pin L9 (grouping clears the delimiter; without grouping `delimiter_child`) passes and fails when the old entry is restored. See the [Oct 3 audit](../docs/develop/audits/go_applier_2026-10-03.md).
- [x] Outline → `document_metadata` through a real Docling parse (lab weights byte-identical to production's cached revisions): three-entry outline delta, 6 atomic chunks, through the actual Go caller (L10 pin).

Following gates remain required: durable single-writer application, real persistence/readback, document lifecycle and restart fencing, all parser modes and structural child/GROUP corpus, models/fusion/grounding/citations, full settings/frontend/rf-chat parity, dependency/resource reconstruction and production migration approval. A passing initial transport test does not close these gates.

## Index mode `fork-index.v1` (2026-10-03)

Same entrypoint; the request's `schema` selects the mode. Index mode runs the fork worker's live
order after chunking: `EmbeddingService.embed_chunks`, then `QdrantConnection.create_idx`, then
`ChunkService.insert_chunks` (`task_handler._run_standard_chunking_impl`). The fork code is
unchanged. Before embedding, `set_task_language` sets the tokenizer language to the task's
`language` (Gate SV-a, L13). The fork's process holds that language after chunking, so the text sparse
vector, `text_lexical`, the TOC step and the vision step's unit `content_ltks` (vendored
`task_executor.py:908, 981, 1563`) tokenise in it. A language without a stemmer keeps the fresh
process's English.

**Request** (all fields required, strict).
- Identity and scope: `schema`, `request_id`, `profile`, `scope` (`tenant_id`, `kb_id`,
  `doc_id`, `generation`) and the original `task`. The task carries `vision_generation`, the run's snapshot
  (P-RC267 U4): the stamp `task_vision_generation` reads and the fork's vision writers name their collection from
  (`ragflow_{t}_{kb}_vision` at 0, `ragflow_{t}_{kb}_g{N}_vision` above). A non-bool int in `0..2147483647`,
  else `task_vision_generation` before any side effect; never defaulted.
- `chunks`: the Go-validated canonical rows. Rows carrying `mom`/`mom_with_weight` are rejected.
- `collection`: must be `ragflow_<tenant_id>`.
- `model_config`:
  - required: `llm_factory`, `llm_name`, `model_type`, `api_base` (plain `http` host) and
    `max_tokens`;
  - optional: `profile`, `runtime_model_name`, `is_tools`;
  - never a credential. An optional key file is mounted at `/run/secrets/model-api-key`; the
    lab's local Jina runtime takes no key.
- `embedding_batch_size` and `doc_bulk_size`: production's `EMBEDDING_BATCH_SIZE=16` and
  `DOC_BULK_SIZE=4`.
- `gateway_url`.
- `settings` (Gate SV-c): exactly `{"qdrant": {"sparse_model": "token", "sparse_vocab_size": 4294967296,
  "text_index_tokenizer": "multilingual"}}`, production's text sparse triple, which Go sends from
  `fork_sidecar.qdrant_text_sparse` (defaults = those values; Go refuses any other at start-up). Any other value is `qdrant_settings` (a
  wrong envelope `envelope_fields`), checked by the one validator query mode's start frame uses
  (`canonical_bootstrap.read_settings`, constant `QDRANT_TEXT_SPARSE`). `index()` sets
  `settings.DOC_ENGINE_QDRANT = True` and `settings.QDRANT` to a copy of the triple once, before embedding,
  for the whole call (`set_engine_settings`), as production's executor holds them after `init_settings()`.
- `chat_model_config` (Gate T): `null`, or exactly for the ranges the fork builds a TOC chunk for
  (`task_handler.py:1089`, decided again from the task: `parser_id.lower() == "naive"` and a
  truthy `parser_config.toc_extraction`; a mismatch is `toc_inputs`). Required keys `ref` (equal to
  the document's effective chat id, `canonical.chat_llm_id` of the task: its `parser_config.llm_id`, else its
  `llm_id`, since P-PARSERS T2 U9; index mode sets that id on the task in place before the fork's steps, as
  `task_handler.py:1033` does, `effective_llm_id`), `llm_factory`, `llm_name` (the bare model name the LLM cache key binds),
  `model_type` `"chat"`, `api_base` (`http` or `https`; `https` defaults to port 443, and only the
  chat model may be `https`), `max_tokens` and `mode` (`"stub"` or `"cloud"`, the lab's chat mode;
  anything else is `chat_model_mode`); optional `profile`, `runtime_model_name`, `is_tools`.
  `profile` and `runtime_model_name` are any string of at most 512 characters, the empty string
  included; the names are non-empty strings of any content. Never an `id`, a key or a key payload
  (each refused by its own name). The chat key is a separate secret
  `/run/secrets/chat-model-api-key`, read only for the chat model and only in cloud mode: a stub
  request never reads the file and always sends the placeholder (the fork's OpenAI-compatible
  client refuses an empty key, the stub takes none), so a mounted real key is never sent to the
  stub; a cloud request requires the file to be present and non-empty, and is refused with
  `chat_model_key` before any work otherwise (the placeholder is never sent to a real endpoint).
  The chat `api_base` host:port joins the endpoint allowlist only when the field is present.

**Side effects.**
- Every Qdrant request goes through the Go fork-index gateway (`internal/ingestion/forkindex`).
  The fork's real `QdrantClient` is built over REST with `__new__`, so the constructor's health
  checks are skipped. Go validates, executes and journals each mutation.
- `SqlMigrationStateStore`'s four `_database_*` seams call the gateway's `/state` endpoint.
- `TaskService.update_chunk_ids` calls `PUT /task/chunk_ids` (a replace: the fork writes the
  merged string itself), `TaskService.get_by_id` calls `GET /task/chunk_ids?task_id=` (the ids
  the attempt's task has recorded, for the append path; this attempt's task only, a read that
  changes nothing), and the rollback image delete calls `/objects/delete`.
- `DocumentService.credit_task_chunks` (invariant 170) is a per-attempt ledger: the phase's new
  total minus its stored total, as the fork returns it. Only the `toc` phase is admitted; other
  phases, foreign task, document or dataset ids, and non-integer or negative values are refused.
  The result's optional `credit` field carries the final totals per phase. Go does not store
  them: it applies absolute counts per run and has no `chunk_credit` column.
- With a `chat_model_config`, `rag.graphrag.utils.get_llm_cache`/`set_llm_cache` are replaced by
  adapters of the same signatures (`gen_json` imports both names at call time; `REDIS_CONN` is
  never touched). They send the inputs (`llm_name`, `system`, `user`, `str(gen_conf)`) as
  length-prefixed UTF-8 in the body of `GET`/`PUT /llm_cache` (never in the URL; a `PUT` adds the
  value); Go derives the fork's key `xxh64(llm_name + system + user + gen_conf)`, binds `llm_name`
  to the attempt's chat model, admits a `PUT` only for a key that missed on a `GET` of the same
  attempt (absent or empty value) under the mutation fence, bounds the four inputs together by the
  index request cap (the fork hashes the raw prompts, which come from the document) and the answer
  by the gateway's transport limit (64 MiB) only, so it never declines a write the fork would make;
  a larger body is a `413`, counted and logged, never a silent non-write. It sets a 24 hour TTL and
  namespaces by the lab's chat mode (`forkllm:stub:` / `forkllm:cloud:`). Every cache refusal is
  counted by reason apart from the attempt's first refusal, which a later refusal of another route
  must still be able to claim. The inputs are encoded strictly first and an encode error propagates (the
  fork's own `encode` fails before Redis); transport and gateway errors, and a `PUT` answer
  that is not `{"stored": true}`, are swallowed, logged by type and counted.
  `resolve_model_config` for the chat model is answered from the request
  (`install_chat_resolver`, applied by `index()` for a request with a chat model, in
  `task_handler`'s namespace); every other lookup denies.
- **TOC step** (a request with a `chat_model_config`; `task_handler.py:1088-1093` and
  — Go admits a TOC point that copies any admitted canonical row except for its `sparse` vector, which
  must have the encoder's shape (Gate SV-d, L28; not compared with that row's: a correct re-encoding may equal
  it); only the oracle replay
  (Gate T acceptance 2) proves it is the fork's sorted-last row —
  `1150-1155`). `index()` loads `task_handler` and `post_processor` with the other fork modules
  and, after embedding, starts the fork's own `TaskHandler._build_toc(ctx, chunks, progress_cb)`
  in a thread on a snapshot `[dict(c) for c in chunks]` taken before the text insert and the vision step, so the
  TOC never carries the vision step's `source_region_provenance` (F-T-2; the gateway refuses a stamped TOC) (the fork's predicate
  `ctx.parser_id.lower() == "naive" and ctx.parser_config.get("toc_extraction")`, decided again
  from the task). After the text insert and the vision step it awaits the thread through the
  fork's `_process_toc_thread`, and a chunk it returns is inserted by the fork's
  `PostProcessor.insert_toc_chunk` (checkpoint appended, credit `toc` +1 chunk and 0 tokens).
  Any exception of the thread (the empty `page_num_int` sort `IndexError`, an unresolvable or
  denied chat model, a denied side effect) fails the range after the insert and the vision step;
  a model failure does not: one failed batch gives a partial TOC, all failed batches, a failed
  level assignment (`**ERROR**` text) or an empty answer give no TOC and a successful range. A
  failed insert or vision step does not await the thread, which cannot be cancelled and which
  `asyncio.run` joins: the failed range is reported only after the whole TOC build has finished (all
  batches, then the levels call), and those chat calls and cache writes go out after the failure.
  The fork's `process_table_parser_metadata` between the vision step and the await is omitted on
  purpose (it acts only for `parser_id == "table"`; the TOC is built only for `naive`). The model answers are cached (including error
  answers, fork defect F-T-3).
- `DocumentService.get_by_id` asks the gateway's `/document/status` when the fork's insert reads
  it; Go answers with the document's live status and validates the inserts against that value.
- Model construction runs the body of `model_instance` without its `@DB.connection_context()`
  wrapper; the Langfuse lookup is None.
- Every other SQL, Redis or storage call stays denied.
- The audit hook admits name resolution and connections only for the gateway and model
  host:ports and the IPs they resolve to.
- Budget: the fork's own task bound, 3 hours wall clock (`task_handler.py:248`); CPU time is
  never tighter than the wall clock on every core. Canonical mode uses the fork's `build_chunks`
  bound, 80 minutes.

**Result.**
- `token_count`, `vector_size` and `chunk_count`;
- `accounting` (`token_count`, `chunk_count = len(set(ids))`, `duration: 0`), which the fork
  applies in its handler tail. Go sums the ranges' accounting and applies it as the document's
  absolute counts through `ApplyDocCounts` (rebase invariants L16, L19);
- `embedding_events`, recording each encode call;
- `executed`;
- `cache_errors` (a request with a `chat_model_config` only): the swallowed LLM cache errors. Go
  logs it with the task and document ids when it is above 0 and writes it, with the gateway's own
  cache-refusal counts by reason, into the range's progress event text.
- `toc` (only when the fork inserted and credited a TOC chunk): `{id, chunk_num, token_num}`,
  the chunk's 16-hex id and the credited deltas, always `1` and `0`, with the same totals in
  `credit` (neither without the other; a request without a chat model has neither). `chunk_count`
  and `accounting` stay the canonical rows': the TOC chunk is not in them. Go requires `toc.id` to
  be the one TOC point its gateway admitted (both absent, or the same id; else the attempt fails
  and is compensated), then counts the chunk: +1 chunk, +0 tokens, in the document's absolute
  counts.
- `vision_region_skips` (present exactly when `vision_model_config` is set and `chunk_count > 0`,
  i.e. the vision step ran; zeros included): `{candidates, skipped, skipped_without_text}`, the
  report `run_vision_sidecar` returns. `candidates` counts the range's stored region images,
  `skipped` those whose image `id2image` could not read (a zero-length or undecodable object; a
  missing one makes the gateway refuse and fails the range), `skipped_without_text` the skipped
  chunks with empty text, which no index then reaches. Non-negative ints with
  `skipped_without_text <= skipped <= candidates`; the sidecar refuses a missing report there
  (`vision_region_skips`) and Go refuses the field where it must be absent. When `skipped > 0`
  Go appends `, region images skipped: N (K without text)` to the range's index progress text
  and logs a WARN with the task and document ids; the fork reports the same count through its
  progress callback and a WARNING naming at most 20 `img_id`s.

The text sparse vector (`q_sparse_vec`, Qdrant's `sparse`) is the fork's own: `embed_chunks` attaches it
(invariant 171) under the request's triple, and the TOC row's is re-encoded from its own content
(`task_handler.py:1457`); `text_lexical` is computed by `_make_point`. The settings' other readers on this
path: `_text_index_tokenizer` (create_idx's text index; `multilingual`, also its default when unset, so the
collection schema is unchanged) and the vision step's `resolve_vision_runtime` (the engine flag); the
other `settings.QDRANT` reader, `QdrantConnection.__init__`, never runs (the connection is built with
`__new__`). Zero chunks means no embedding and no insert, as in the fork. The fork's
create-before-chunking order and its `encode(["ok"])` vector-size probe are a known difference:
the collection is created after embedding, with the observed vector size.

**Failure document.** `ProgressRecorder` records the latest negative-progress `msg` under its lock into the
same holder as canonical mode (`canonical.record_failure_message`; one module through the
`sys.modules["canonical"]` alias), so a failed range writes the canonical section's `fork-failure.v1` document.
When the fork's vision chain reported a negative text of its own (it carries the region-skip count), that text is
kept; the wrapper writes `Vision indexing failed: <error>` only when the vision step recorded none. The code stays
the original exception's. Go puts the message into the range error (`fork profile: range N-M: <message>: index: …`).

## Plan mode `fork-plan.v1` (2026-10-05)

Same entrypoint; the request's `schema` selects the mode. Plan mode runs the fork's own
`queue_tasks` (`api/db/services/task_service.py:674-895`) unchanged, so Go learns the fork's
exact parse-task split for a document, plus an admission verdict. It parses nothing. The same
admission predicates (`admission()`, `toc_requested()`) and the shared request checks (`check_doc`,
`check_chunking`, `check_source_name`) are served by the long-lived admit worker `fork-admit.v1`
(`canonical_admit.py`, contract `ADMIT.md`), which Go asks before a re-parse purges anything
(rebase invariant L32).

**Request** (all fields required, strict; duplicate JSON keys reject).
- Identity and scope: `schema`, `request_id`, `profile`, `scope` (`tenant_id`, `kb_id`,
  `doc_id`, `generation`).
- `vision_generation` (P-RC267 U4): the caller's `ProfileSnapshot` read (the run's, or the enrichment backfill's,
  the value its verdict carries). A non-bool int in `0..2147483647`; absent (checked before the field set) or any
  other value is `vision_generation`. `queue_tasks` stamps every row it inserts with it.
- `source`: validated exactly as in canonical mode.
- `doc`: the fork `doc` dict `queue_tasks` receives: `id`, `kb_id`, `name` (equals the source
  name), `type` (the fork `FileType` value string), `parser_id`, `parser_config`, `size` (the
  source length) and `location`.
- `kb_parser_config`.
- `chunking_config`: the dict `DocumentService.get_chunking_config` returns
  (`document_service.py:1509-1532`): `id`, `kb_id`, `parser_id`, `parser_config`, `size`,
  `content_hash`, `language`, `embd_id`, `tenant_id`, `img2txt_id`, `asr_id`, `llm_id`. Scalars
  are strings or `null` and are never coerced. `id`, `kb_id` and `tenant_id` must match the scope.
  `parser_id`, `parser_config` and `size` must match `doc`.
- `composite_models`: maps a 32-character `layout_recognize` id to its composite model name.
  A missing id raises `LookupError`, as in the fork. `null` means empty.

**Adapters.** They are bound on the `task_service` module globals, and every other call stays
denied. There is no network: the audit hook admits no endpoint.
- `settings.STORAGE_IMPL.get` returns the source bytes for the plan's own address.
- `DocumentService.get_chunking_config` returns a deep copy of the Go value, because
  `queue_tasks` deletes `raptor`/`graphrag` while hashing.
- `update_by_id` and `begin2parse` are captured.
- `bulk_insert_into_db(Task, …)` is captured; its rows are the plan.
- `REDIS_CONN` `delete`/`set` run the fork's own seed/abort counter code on the document's two
  counter keys only, and `queue_product` is captured.
- `TaskService.get_tasks` returns `None`. Reuse is unreachable under the upstream lifecycle: a
  rerun deletes task rows first (`fork_lifecycle_map.md` 4.1 step 4). The reuse branch's
  `filter_delete` and `docStoreConn.delete` stay denied.
- `KnowledgebaseService.get_vision_state` returns `(a copy of kb_parser_config, vision_generation)` for the scope's
  dataset (`task_service.py:807`); another id is `kb_scope`. No other `KnowledgebaseService` call is admitted.
- `DocumentService.reset_chunk_counts` is captured (scoped to the document).
- Before a result is produced, the recording is checked. The counts are reset exactly once, to
  zero and zero (invariant 170), then either:
  - one insert whose every row carries the request's `vision_generation`, no other document update, one
    `begin2parse`, one queued message per row, in order, on the expected queue, and a counter seeded with the row
    count; or
  - for a document with no parse task: no insert, no `begin2parse`, no counter, no message, and
    exactly one update failing the document (`run` "4", `progress` -1, `progress_msg` the
    fork's `HH:MM:SS Nothing to parse: …`). The plan is empty (`ranges: []`).
- Budget: 150 s wall clock; CPU time is never tighter than the wall clock on every core.

**Result.**
- `schema`, `request_id`, `scope` and `profile`.
- `ranges`: `[{from_page, to_page, digest}]` in `queue_tasks` order. `digest` is the 16-hex
  xxh64 the fork computed. Zero ranges is valid (a 0-page or unreadable PDF, an empty range or
  table): the fork fails such a document with "Nothing to parse", and Go fails the run the same way.
- `refused`: the stages below, in a fixed order.
- `queue_suffix`: `"common"` or `"resume"` (the fork expression at `task_service.py:793`),
  present even with zero ranges.
- `toc`: whether the fork builds a TOC chunk in each range, the predicate of `task_handler.py:1089`
  on the document's raw `parser_id` and `parser_config`. TOC is admitted (no refusal): `toc_extraction`
  maximises the task page size, `queue_tasks` still queues one task per `parser_config.pages`
  entry, and each range builds its own TOC chunk; `general` with `toc_extraction` gets the page size
  and `toc: false`.
- `llm_extras` and `chat_llm_id` (2026-12-03, P-PARSERS T2): whether the document runs a chunk extra that calls the
  chat model (keywords, questions, metadata extraction: `canonical.llm_extras`), and the chat model those extras
  resolve (`canonical.chat_llm_id`: the document's `parser_config.llm_id`, else `chunking_config.llm_id`), a string
  of at most 512 characters, else `""` (refused as `chat_llm_id` for an extras document). Both always present, never
  null; beside `invalid` (admit mode) `false` and `""`. Golden: `testdata/extras_verdict_cases.json`
  (`harness/gen_extras_verdict.py`), read by both sides.
- `figure_description` (2026-12-02, P-PARSERS T1): whether the fork asks for the tenant's VISION default on this
  document (`canonical.describes_figures`: not an EPUB, `layout_recognize` `DeepDOC` by default, a truthy
  `chunking_config.img2txt_id`, never stripped). A boolean, never null; no refusal: parse mode carries the tenant's
  image model (`image_model_config`, above). Golden: `testdata/figure_verdict_cases.json`
  (`harness/gen_figure_verdict.py`), read by both sides.
- `enrichment` (2026-10-31): the fork's artifact-enrichment verdict for the document, from its own
  functions on the RAW document and dataset configs (`vision_rag.py`): `enabled`
  (`is_artifact_enrichment_enabled_for_doc`), `expected_version`
  (`expected_artifact_enrichment_version`, `^[0-9A-Za-z.]{1,32}$`, the stamp a finished enrichment
  writes), `vlm_model` (`artifact_enrichment_vlm_model_for_doc`: the dataset's pick as stored, `""`
  while the residual-VLM lane is off; bounded text without control characters; when `enabled` and
  non-empty it is a 32-hex `tenant_model` id or the result carries the `artifact_enrichment_vlm_model`
  refusal, else the result is invalid) and
  `vision_for_doc` (the raw `is_vision_enabled_for_doc` the fork's vision group writer gates on,
  which stays true for a vision dataset's EPUB while `vision` is false). Go records it on the
  enrichment follow-up row, which enrich mode runs after the parse (below); an enabled verdict is
  no refusal (2026-11-01, S5). Golden: `testdata/plan_enrichment_golden.json`, read by
  `test_canonical_plan.py` and `internal/visioncanonical/plan_test.go`.

**Digests are informational.** The fork hashes `str(value)` of every chunking-config field, so a
digest depends on the `parser_config` key order and number spelling (`1` against `1.0`) as Go
decodes them from MySQL JSON. It also depends on `null` against `""`. Reuse is unreachable, so
no decision reads a digest. Lab deviation: for a connector-synced document Go may send
`chunking_config.content_hash` as `""` (the sync commits its hash after the enqueue, rebase
invariant L32); the range digest then differs from the fork's. No lab reader uses the digest.

**Admission** (`refused`). Each entry is a stable string that Go records in the FAILED reason. Go accepts entries
of up to 584 bytes in plan and admit results alike (`visioncanonical` `maxRefusalLabelBytes`: the parser label with a
64-byte parser id and a 128-character layout label).
Each check is the fork's own predicate or its exact inline expression:

| Refusal | Fork predicate |
|---|---|
| `parser:<parser_id>/<layout>` | Anything other than the observed pairs: `naive`/`general`, `layout_recognize` (default `DeepDOC`) in `DeepDOC`/`Docling`, and a PDF source (`type == FileType.PDF` and a `.pdf` name); or `naive`/`general`, `type == "doc"` and an `.epub` name in any case, with any layout (`naive.py:1432`; `canonical.is_epub`, shared by the parse and index readers). |
| `vision:<reason>` | Only when the vision step runs: `is_vision_enabled` on the effective config and `_supports_vision_sidecar_indexing` (`task_executor.py:1168-1185`: a PDF or VISUAL type, else the effective `vision_adaptive_scope`). Otherwise the document runs text-only with no vision refusal. |
| `raptor` | `parser_config.raptor.do_raptor` (`chunk_post_processor.py:1264-1265`). `use_raptor` is not a parse-time gate. |
| `artifact_enrichment_vlm_model` | `is_artifact_enrichment_enabled_for_doc` and a non-empty `artifact_enrichment_vlm_model_for_doc` that is not a 32-hex `tenant_model` id (the fork stores any string; the lab resolves the lane's model by id, design Q6). A document whose enrichment is off plans, as in the fork. |
| `artifact_heading_prefix` | `is_artifact_enrichment_enabled_for_doc` and `is_artifact_heading_prefix_enabled_for_doc`: the P3 re-embed (`task_handler.py:944-949`, `reembed_heading_prefixes_for_doc`) upserts existing canonical ids with changed vectors, which the gateway does not admit; it runs only inside the enrichment task, which the fork queues only while enrichment is enabled (`document_service.py:2228`), so the flag alone refuses nothing. The fork's default is off; the lab TCM copy has it unset everywhere. |
| `tag_kb` | The dataset's `tag_kb_ids` (`chunk_service.py:217`): tagging searches other datasets (`settings.retriever`) and draws its prompt with `random.choices`. Keywords, questions and metadata extraction are admitted since 2026-12-03 (P-PARSERS T2): the result carries `llm_extras` and `chat_llm_id`. |
| `chat_llm_id` | A document that runs a chat extra and whose effective chat id (`canonical.chat_llm_id`) is no string of at most 512 characters (a list, a dict, a number; no model row can be named by a longer one). |
| `parent_chunks` | A non-empty effective `children_delimiter` after the table, OCR and Element-grouping merges (`chunk_builder.py:91-99`, `naive.py:1166`). |

KB `visual_graph_enabled` is no refusal (since 2026-11-06, `canonical_plan.py:430-431`). In the fork it gates no
document's parse: it queues the dataset's settle-time build (`DocumentService._maybe_queue_visual_graph`,
`document_service.py:2155`, called from the settle at `:1995-1999`). The lab runs that build per dataset in
visual-graph mode (below), started by Go's sweep (rebase invariant L40).

A configured knowledge-compilation template group (`_parser_config_compilation_template_group_ids`, as a list, a scalar
or in `ext`) is admitted since 2026-12-13 (RC-650 X3, the operator's shape-X decision of 2026-12-11): no lab mode reaches
the fork's post-chunking compile, so the sidecar runs none; Go compiles the document after its run from the same
configuration.

## Enrich mode `fork-enrich.v1` (2026-10-31)

Same entrypoint; the request's `schema` selects the mode (`canonical_enrich.py`; design
`docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/design.md` Q2, Q6, Q7). Enrich mode runs the
fork's `TaskHandler._run_artifact_enrichment` (`task_handler.py:707-1001`) unmodified for one document whose parse is
COMPLETED: load the tier0 chunks in reading order, discover artifact groups, the residual-VLM lane, the ordinary or
vision GROUP writer, the remint GC, the heading-prefix re-embed (refused by the gateway, Q10) and the version stamp.
Every side effect is replaced by name at the boundaries index mode already uses; every durable write goes through the
Go gateway's `Enrichment` attempt, which admits exactly the fork's enrichment writes (Q3). Budget: 3 h wall clock
(`BUDGETS["enrich"]`, the index budget).

**Request** (all fields required, strict; duplicate JSON keys reject): index mode's request minus `chunks` and
`source`, plus the lane fields.
- `schema`, `request_id`, `profile`, `scope` (`tenant_id`, `kb_id`, `doc_id`, `generation`), `task` (the fork task
  dict Go builds for a range, `forkTask`; `parser_config` and `kb_parser_config` dicts, `name`, `language`,
  `generation` equal to the scope's when present, and `vision_generation`, the verdict's vision generation (P-RC267
  U4): a non-bool int in `0..2147483647`, else `task_vision_generation` before any side effect), `collection` (`ragflow_<tenant_id>`), `model_config` (the embedding
  slot, index mode's shape), `gateway_url`, `settings` (Gate SV-c, the same validator), `embedding_batch_size`,
  `doc_bulk_size`.
- `object_keys`: the document's `fork_object_inventory` pairs `[kb_id, key]` (identifiers, unique; no count bound,
  the request's byte bound `MAX_INPUT` bounds the list, since a document's inventory is the sum of its ranges'): the member crops the lane and the display panel read, and the set `EnrichStorage` admits. It stays
  because `install_adapters` is called unchanged and index `Storage.__init__` reads it.
- `vision_model_config`: `null`, or index mode's credential-free vision config. Present exactly when the handler's
  branch runs the vision writer (`is_vision_enabled_for_doc` on the raw document and dataset configs,
  `task_handler.py:860`); a mismatch is `vision_inputs`, the ref must be the effective `vision_retrieval_id`
  (`vision_model_ref`), and the sparse mode must be off or the provisioned SPLADE (`vision_sparse_refused`). These
  checks need the fork's predicates and run inside `enrich` before any installer.
- `vlm_model_config`: `null`, or the chat slot's credential-free shape (`ref`, `llm_factory`, `llm_name`,
  `model_type` `"image2text"`, `api_base` http or https, `max_tokens`, `mode` `"stub"` or `"cloud"`; optional
  `profile`, `runtime_model_name`, `is_tools`; never `api_key`, `api_key_payload` or `id`, refused as
  `vlm_model_credential`, `vlm_model_payload`, `vlm_model_id`). `ref` is the dataset's
  `kb_parser_config.artifact_enrichment_vlm_model` verbatim (the `tenant_model` id the fork resolves at
  `artifact_enrichment.py:1044`; `vlm_model_ref` otherwise). Present exactly when the handler's lane gate is open
  (`artifact_enrichment_vlm_model_for_doc` non-empty and `is_artifact_enrichment_enabled_for_doc`,
  `task_handler.py:827-830`) and Go resolved the model; slot or `vlm_unresolvable` stand for the open gate
  (`vlm_inputs` otherwise, checked inside `enrich` before any installer). Cloud mode requires the
  chat key secret before any work (`chat_model_key`), stub mode sends the placeholder.
- `vlm_call_cap`: an integer `>= 0`, the per-run cap on real VLM calls (Q6); a positive cap without a lane is
  `vlm_call_cap`.
- `vlm_unresolvable` (review r1 F1): a boolean; `true` when the lane's gate is open but Go refused the dataset's model
  from its rows (no `tenant_model` row, disabled or unsupported, no image2text bit, another tenant's provider, an
  `api_key_payload` key, a missing provider or instance row: what makes the fork's `get_model_config_by_id` raise).
  It requires `vlm_model_config` null and `vlm_call_cap` 0 (`vlm_unresolvable` otherwise). The exact lookup
  (this tenant, IMAGE2TEXT, the picker's id) then raises a `LookupError` inside the fork, so
  `_resolve_adjudication_bundle` returns None and the fork's own code fails the lane only when the document has
  abstain candidates (`artifact_enrichment.py:1169-1176`; the deterministic groups are still written, no stamp);
  a document without candidates stamps. Golden: `testdata/go_enrich_request_lane_unresolvable.json`, read by
  `test_canonical_enrich.py` and `internal/visioncanonical/enrich_test.go`.
- `vlm_dry_run`: a boolean. `parse_generation`: an identifier, the parse generation the gateway serves as the
  document's `process_begin_at`; a served value that differs ends the process (`generation_scope`).

**Order inside `enrich`.** `load_index_modules()`; the two predicate checks above; `install_adapters(request, gateway)`
unchanged (migration state seams, `TaskService`, `credit_task_chunks`, `install_model_construction`, index
`Storage`, the batch sizes); `set_engine_settings` (`DOC_ENGINE_QDRANT` true and the text sparse triple: the vision
runtime resolver returns nothing while the flag is false, and the loader reads the store next);
`settings.docStoreConn = qdrant_connection(gateway_url)` (no `create_idx`); `install_vision_adapters` when the vision
slot is set; then this mode's overrides; then `TaskContext`, `set_task_language`, and either the dry run or the handler.

**Side effects replaced** (after `install_adapters`, which sets `get_by_id` and `STORAGE_IMPL` itself):
- `task_handler.RedisDistributedLock` → a factory with the constructor's call signature
  `(key, timeout=1800, blocking_timeout=0)`, admitting the document's own `artifact_enrichment_lock_key` only. Its
  `GatewayLease`: `acquire()` true, `renew()` → `GET /enrichment/lease` (200 true; 409 false, the lease is lost and the
  fork raises `_EnrichmentLeaseLost`; anything else a refusal), `release()` nothing. Every instance is recorded on a
  per-call holder; the result's `lease_lost` comes from the holder after the handler returned, never from the -1 text.
  A holder without an instance (the handler returned before `:749`) is not a lost lease.
- `DocumentService.get_by_id` → `GET /enrichment/document` (`run` `"3"` while the document is current, else `"1"`;
  `process_begin_at`; the stored `artifact_enrichment_version`, which the fork's rows-changed-0 stamp path compares).
  `DocumentService.update_by_id(doc, {"artifact_enrichment_version": v})` → `PUT /enrichment/version` (the only
  document write); the rows changed are returned (0 when the column already held the value). Go answers a document that is no
  longer the attempt's generation with 409 and the JSON body `{"stale": true}`: `document_stale`. Any other 409 (Go's
  plain-text answer for a cancelled or stopping attempt, which no refusal records and S4 retries) and a 403 are
  `gateway_refused`; all end the process.
- `task_handler.get_model_config_by_id` / `resolve_model_config` / `get_tenant_default_model_by_type` (the names
  `_bind_embedding_model` resolves in its own namespace): the request's `model_config` with `api_key = model_key()` for
  (this tenant, embedding, `task.tenant_embd_id` by id or `task.embd_id` by ref); the tenant default and anything else
  are denied. `LLMBundle` builds from it (`install_model_construction`), and the fork's `encode(["ok"])` probe is one
  embedding request before each ordinary writer.
- `task_handler.KnowledgebaseService.get_vision_generation` (the handler's `vision_generation_check`,
  `task_handler.py:769`) → the task's `vision_generation` for the scope's dataset; another id is `kb_scope`
  (P-RC267 U4, D3). The check then passes inside the child: the live re-check is Go's fence under the tenant lock,
  and the gateway refuses another generation's collection. Installed with the other overrides, so a dry run has it
  too.
- `api.db.joint_services.tenant_model_service.get_model_config_by_id` (imported by
  `_resolve_adjudication_bundle` at call time): (this tenant, image2text, `vlm_model_config.ref`) → the
  credential-free config with `chat_model_key(mode)`; anything else denied; with the lane off every call is.
- `artifact_enrichment._DecisionStore` → `GatewayDecisionStore(kb_id, doc_id)`: `get(field)` →
  `GET /enrichment/decisions/{field}` (`{found, decision, ids}`; a miss or a 502 is `None`, a re-ask, as the fork's
  Redis failure); `put(field, decision, ids)` → `PUT` (a 502 is logged); a 403 ends the process. Hits count as
  `stats.vlm.reused`.
- `artifact_enrichment._adjudicate_candidate` → the bounded adjudicator (Q6, S6 §4): the cap counts real model calls
  only. Each candidate runs the fork's function with a fresh proxy of its `bundle`, whose `async_chat` counts the
  call or, once `calls == vlm_call_cap`, sets `stopped_at_cap` and answers an `**ERROR**` reply
  (`rag.llm.chat_model.ERROR_PREFIX`) without a call. A decision taken before the chat call (`abstain` for fewer
  than two members, `no_crop`, `error` for an existing crop that cannot be read) spends nothing. An `error` counts in
  `errors` and stops the lane only when the proxy did not block it, so a capped lane reports `errors == 0`; after a
  stop every further candidate is `("error", None)` without a call. `error` is never stored, so the fork raises
  `ResidualVlmLaneError` and does not stamp; `no_crop`, `split` and `abstain` are not errors. Cap 0 refuses the
  first uncached candidate that reaches its chat call. Lab-side wrapper, no vendored change; when the fork's
  call-cap fix (`4bc50dfe7`, invariant 212, RC-46) is re-vendored, the wrapper collapses into the fork's
  `take_call` path.
- `settings.STORAGE_IMPL` → `EnrichStorage`: `get(bucket, fnm)` for `object_keys` only (`object_read`);
  `obj_exist(bucket, filename)` → `GET /objects/exists` for `object_keys`, `False` without a call outside it
  (`img_id_exists` expects `False`, the gateway would refuse); `put(*, bucket, fnm, binary, tenant_id)` for the
  dataset bucket, the scope tenant and a key `^[0-9a-f]{16}\.display\.v3$` (the group's display panel) →
  `POST /objects/put`, returns `True`; `delete` denied. A refusal is a `SideEffectDenied`, so the panel's best-effort
  handler cannot swallow it.
- The progress callback records every `(prog, msg)` and never raises: a -1 is an outcome, not a parser failure.
- Observation-only recorders on the from-imported step names in `task_handler` (`load_ordered_chunks_for_enrichment`,
  `discover_artifact_groups`, `discover_abstain_candidates`, `build_groups_from_merges`, `merge_vlm_groups`,
  `build_and_index_ordinary_groups`, `build_and_index_vision_groups`, `gc_stale_group_points`,
  `gc_stale_member_stamps`) call through and record the return value for the result's counts, which the fork keeps
  as handler locals. Nothing replaces `adjudicate_abstain_candidates`.
- `has_canceled` is false (Go cancels by ending the process; the gateway refuses the mutations of a cancelled attempt).
- Resource boundary (unit 4, `rc154_155_lab_20261117/design.md` §4.2; golden `testdata/enrich_resource_wire.json`):
  `LLMBundle` in `task_handler` and the executor is a subclass whose network methods (encode, encode_queries,
  encode_visual_*, encode_sparse*, similarity, score_*) post `POST /enrichment/resource {resource, event, bind}` with
  `begin`, `ok` after an answer and `end` in a finally, for the embedding (`embedding`) and vision_retrieval (`vision`)
  bundles; the bind's `encode(["ok"])` posts `bind: true`. A failed call ends the process with
  `resource_unavailable_<r>` or `resource_rejected_<r>` (HTTP 4xx other than 408/429 on the exception chain) as a
  `SideEffectDenied`. The bounded adjudicator arms the vendored `cv_model.CHAT_ERROR_NOTES` list (lab change, RC-154)
  and the parser's unusable-reply cell per candidate, posts `vlm` begin/ok/end around a granted call, and splits the
  error decisions into `errors_unavailable`, `errors_rejected`, `errors_unusable`.

**Dry run** (`vlm_dry_run` true): after the installers the mode itself runs `load_ordered_chunks_for_enrichment`,
`discover_artifact_groups` and `discover_abstain_candidates` (the handler's three calls at `task_handler.py:805-834`)
and answers `outcome: "dry_run"` with `stats.chunks/unplaced/groups` and `stats.vlm.candidates`. No lock, no
`get_by_id`, no model, no writer; the endpoint allow-list is the gateway alone, and the gateway's `DryRun` attempt
refuses every write (design Q2, pin P63).

**Egress.** The gateway, the embedding endpoint, the vision endpoint when the slot is set, the VLM endpoint (http or
https) when the slot is set; a dry run the gateway only.

**Result.** `schema`, `request_id`, `scope`, `profile`, `outcome`, `progress_msg`, `stamp_version`, `stats`,
optional `executed`.
- `outcome`, decided from the adapters' flags after the handler returned (never from the fork's text), in this
  precedence: `lease_lost` (a lease on the holder is lost); `abandoned` (a served `run` was not `"3"`: the fork's
  re-checks at `:731`, `:758`, `:903`, `:963`); `done` (the version was written and the fork reported `1.0`);
  `lane_failed` (the lane is on and nothing was stamped: cap, model error, unresolvable model); `dry_run`. Any other
  end is `outcome` (a boundary failure). An exception the fork raises out of the handler (a failed insert, a failed
  stamp) ends the process with its code, which Go classifies (unit 4 design §4.3); a failed resource call ends it with
  its resource code.
- `progress_msg`: the fork's last progress text verbatim (at most 4096 characters). `stamp_version`: the version the
  gateway accepted, present exactly for `done` (`^[0-9A-Za-z.]{1,32}$`); Go cross-checks it against the stamp it wrote.
- `stats`: `chunks`, `unplaced`, `groups` (after the VLM merge), `vlm_groups`, `vision_written`, `ordinary_written`,
  `gc_removed`, `stamps_cleared`, and `vlm: {calls, reused, errors, stopped_at_cap, candidates, errors_unavailable,
  errors_rejected, errors_unusable}` (calls, errors, the error facts and the cap flag from the bounded adjudicator;
  reused from the decision store; candidates from discovery). The three error facts sum to at most `errors`.

**Failure codes.** `SideEffectDenied` codes of this mode: `lock_scope`, `document_scope`, `generation_scope`,
`document_write`, `document_stale`, `tenant_scope`, `embedding_model_type`, `embedding_model_ref`,
`tenant_default_model`, `vlm_model_type`, `vlm_model_ref`, `kb_scope`, `decision_scope`, `object_read`, `object_scope`,
`object_key`, `object_bytes`, `object_limit`, `object_write`, `gateway_refused`, and the resource codes
`resource_unavailable_<r>` / `resource_rejected_<r>`. Go reads `gateway.Refusal()` before the
exit code: a refused write that ended the process is the refusal row, not a sidecar failure (design Q3).

## Visual-graph mode `fork-vg.v1` (2026-11-06)

Same entrypoint; the request's `schema` selects the mode (`canonical_vg.py`; design
`docs/develop/audits/vision_critical_path_20261018/artifact_enrichment/p5/vg_followup_design.md` V3, V8, V9, R2-4;
unit plan `vg_unit_plan.md` D-e, U9). Visual-graph mode runs the fork's `TaskHandler._run_visual_graph`
(`task_handler.py:644`) → `run_visual_graph_for_kb` (`rag/visual_graph.py:1976`) unmodified for one dataset: scroll
the dataset's vision points, the kNN and text rails, `_build_rows` (embedding outside the lease), then, under the
build lease, delete the dataset's `vg1` rows, insert in batches of 64 and verify the count. Every side effect is
replaced by name at the boundaries index mode uses; every durable write goes through the Go gateway's `VisualGraph`
attempt (unit U8). Budget: 24 h wall clock (`BUDGETS["visual_graph"]`), which includes the wait for the tenant
`CollectionLock` inside the lease acquire; Go's `VisualGraphBudget` is 24 h + 1 min.

**Request** (all fields required, strict; duplicate JSON keys reject):
- `schema`, `request_id`, `profile`, `scope` (`tenant_id`, `kb_id`: dataset-scoped, no document; `vision_generation`,
  the build's `ProfileSnapshot` read, a non-bool int in `0..2147483647`: absent, checked before the field set, or any
  other value is `vision_generation`, P-RC267 U4), `collection`
  (`ragflow_<tenant_id>`), `model_config` (the embedding slot, index mode's shape), `gateway_url`, `settings` (Gate
  SV-c, the same validator).
- `task`: exactly `id` (the build row's id), `tenant_id`, `kb_id` (equal to the scope's), `task_type`
  (`"visual_graph"`), `language` (the tokenizer language the fork's handler sets), `kb_parser_config` (the dataset's
  parser_config, which the handler reads through `KnowledgebaseService.get_by_id`); `task_scope`, `task_language`,
  `task_config` otherwise.
- `vision_model_config`: `null`, or index mode's credential-free vision config. Present exactly when the handler
  resolves a vision model: `visual_graph_align_k > 0` or `visual_graph_text_vision_budget > 0`, each parsed as the
  handler parses it (`max(0, int(v or 0))`, 0 when unparsable; `task_handler.py:661-669`); a mismatch is
  `vision_inputs`. The ref must be `kb_parser_config.vision_retrieval_id` (`vision_model_ref`); a dataset with only the
  legacy `tenant_vision_retrieval_id` is `vision_legacy_model`.

**Order inside `build`.** `load_index_modules()`; the migration-state seams over `/state/*` (as index mode wires
them; `QdrantConnection.insert` and `delete` read the text-lexical fence); `install_model_construction`;
`TenantLLMService.increase_usage_by_id` denied; `set_engine_settings`; `settings.STORAGE_IMPL` closed;
`settings.docStoreConn = qdrant_connection(gateway_url)`; `settings.retriever = search.Dealer(docStoreConn)` (the
leftover check after the delete, `rag/visual_graph.py:2229`); the overrides below; `TaskContext` from `task`,
`set_task_language`; the embedding `LLMBundle` from `model_config` with `model_key()`, as index mode builds it (the
handler's `_bind_embedding_model` and `_init_kb` do not run: Go owns the collection); then
`TaskHandler(ctx)._run_visual_graph(embedding_model)` inside `with embedding_model`.

**Side effects replaced:**
- `rag.utils.redis_conn.RedisDistributedLock` (imported by `_kb_build_lock` at call time) → a factory with the
  constructor's call signature `(lock_key, lock_value=None, timeout=10, blocking_timeout=1)`, admitting only
  `visual_graph_build:{scope.kb_id}`; any other key is `lock_scope` before any route. Its lease answers from Go's
  lease context over the gateway's non-Qdrant routes, on its own HTTP client with a timeout of Go's `IndexBudget`
  (3 h 1 min, `forkrun/sidecar.go:43`) + 5 min (R2-4); every other gateway call keeps index mode's 60 s client:
  - `acquire()` → `POST /vg-lease/acquire`: 200 `{"acquired": true}` is `True`; 409 `{"reason": "contended"}` or
    `{"reason": "settings"}` is `False`, and the fork raises its own `RuntimeError` ("another build already holds
    the lease"), before any delete.
  - `.lock.extend(ttl, replace_ttl=True)` → `POST /vg-lease/extend`: 200 (`{"extended": true}`) is `True`; 409
    (`{"extended": false}`) marks the lease lost and
    raises `LeaseLost`, an ordinary `Exception` (valkey's `LockNotOwnedError` stand-in), which the fork's renewer
    catches; every later `extend` raises without a call.
  - `.lock.owned()` → `False` without a call once lost; else `GET /vg-lease/owned` (200 `{"owned": bool}`), and
    `false` for an acquired lease marks it lost. The fork's `_assert_still_owned` before the delete, before each
    insert batch and before the verify then aborts with its own `RuntimeError`.
  - `release()` → `POST /vg-lease/release` (200 `{"released": true}`, idempotent; Go answers 502 when the release
    fails).
  - The stand-in reads only the status of `extend` and `release`; their bodies must still be JSON objects. Any other
    status or body on these routes is `gateway_refused` and ends the process. Go serves these routes in
    `forkindex/visualgraph.go` `serveVisualGraphLease` (answering from `forkrun/visualgraph.go` `vgLease`).
- `rag.utils.redis_conn.REDIS_CONN` closed; `rag.visual_graph_harvest.read_harvest` / `clear_harvest` denied
  (`visual_graph_harvest`): the grounding-anchor harvest lives in Redis, which the lab does not admit.
- `KnowledgebaseService.get_by_id` → the request's dataset (`id`, `tenant_id`, a copy of `kb_parser_config`);
  another id is `dataset_scope`.
- `KnowledgebaseService.get_vision_generation` (`_load_vision_points`, `rag/visual_graph.py:1924`) → the scope's
  `vision_generation` for the scope's dataset, so the build reads that generation's collection; another id is
  `dataset_scope`.
- `api.db.joint_services.tenant_model_service.get_vision_model_config_by_name` / `get_model_config_by_id`
  (imported by the handler at call time) → index mode's vision lookup (this tenant, vision_retrieval,
  `vision_model_config.ref` by name; the legacy id path denied); both denied without the slot.
- The progress callback records every `(prog, msg)` and never raises.
- Observation only: the connection's `insert` counts the rows of every insert that returned no error, by family;
  `LLMBundle.encode_visual_pages` counts the images it is handed.

**Families.** `entity:<entity_type_kwd>` or `relation:<important_kwd[0]>` (`point_family`): `entity:figure`,
`entity:text_chunk`, `entity:figure_cluster`, `relation:adjacent` (figure-figure and the structural figure-text
edge), `relation:visually_similar`, `relation:depicted_in` (shared-space and grounding), `relation:in_visual_cluster`,
`relation:textually_similar`, `relation:cross_modal_similar`. Golden:
`internal/ingestion/forkindex/testdata/vg_point_fields.json` (schema `vg-point-fields.v1`): per family the payload
field set and the named vectors of the point `QdrantConnection._make_point` builds from the `_build_rows` row (as
`insert` calls it, text-lexical collection), with the discriminators (`knowledge_graph_kwd`, `visual_graph_kwd`
`"vg1"`, `available_int` 0, `entity_type_kwd` or `important_kwd`). The variants of one family share one field set
(the capture refuses otherwise); all entity families share one set and all relation families another, so a gateway
check names the family by its discriminators. No family carries `doc_id`. Captured in the lab image by
`test_canonical_vg.py --regenerate`; compared there by `LabGoldenTests` and read by the Go half (unit U8).

**Gateway routes this mode reaches.** The Qdrant reads of the build (collection exists for the per-KB
`ragflow_<tenant>_<kb>_vision`, then the legacy `ragflow_<tenant>_vision`; scrolls; `points/query/batch`; counts),
the text collection's scroll, delete by id list (`points/delete` with `{"points": ids}`: `QdrantConnection.delete`
scrolls the matching ids first) and upsert; `/state/*` `GET` (the build only reads the migration state; Go refuses
`POST`, `PUT` and `DELETE` there with 403); `/vg-lease/*`.

**Egress.** The gateway, the embedding endpoint, and the vision endpoint when the slot is set.

**Result** (unit plan D-e; read by unit U10): exactly `schema`, `status` (`"ok"` or `"error"`), `error` (present
exactly for `"error"`, at most 4096 characters), `rows_by_family` (`{family: n}`, the rows the store accepted),
`lease_lost` (a lease that was acquired and later saw a 409 extend or `owned: false`; an acquire 409 is not a lost
lease), `image_encodes` (images handed to `encode_visual_pages`; the build encodes only text into the shared space,
`encode_visual_query`, so the acceptance expects 0).
- `status` is `"ok"` exactly when the handler returned after its final progress 1.0 with no negative progress.
  An ordinary exception out of the handler is `"error"` with `"<ExceptionType>: <text>"`; a negative progress
  without an exception (no dataset, no vision model) is `"error"` with that progress text; a return without the final
  progress is `"error"`. The mode never retries; `rows_by_family` is reported with an error too, since rows may have
  landed before it.
- A boundary refusal (`SideEffectDenied`) is not a result: it ends the process with its code, as in the other modes.
  The acquire's `contended` and `settings` refusals reach the result only as the fork's one `RuntimeError` text; Go
  answered them and records which (unit U10).

**Failure codes.** `SideEffectDenied` codes of this mode: `lock_scope`, `dataset_scope`, `visual_graph_harvest`,
`tenant_scope`, `vision_model_type`, `vision_model_ref`, `vision_legacy_model`, `side_effect_denied`,
`gateway_refused`. Boundary codes of the request: `envelope_fields`, `vision_generation`, `schema_profile`, `task_scope`,
`task_language`, `task_config`, `collection`, `model_config`, `gateway_url`, `qdrant_settings`, `vision_inputs`,
`vision_model_ref`, `vision_legacy_model`, and the result's `vg_result`, `vg_error`, `rows_by_family`, `lease_lost`,
`image_encodes`, `output_limit`.
