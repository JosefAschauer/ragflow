# P-PARSERS T2 design: a chat model in canonical parse mode for keywords, questions and metadata (2026-12-03; design only; sol r1 REVISE applied, round 2 pending)

Narrows the `llm_extras` refusal to `tag_kb`. No source, test or config was edited for this document.

## Round 1 disposition (`review_t2_r1.md`, `380a1ad4f`)

Each finding was checked against source before it was applied. "Lab probe" is a read-only run of
`/lab-python/bin/python3 -B` (3.13.11) in `ragflow-go-app-ingestor-1`.

| # | Disposition | Where |
|---|---|---|
| F1 | Applied. An id over 512 characters is `""` in the verdict; refused by name only when the document asks for the extras. Verified: `check_verdict` runs outside the per-document handling (`canonical_admit.py:137-140`) | D1, D3, 4.1, V6 |
| F2 | Applied. Layer 2 for metadata is restated as the fork's real outcome and followed. Lab probe: `json_repair.loads` of the 500 error text returns the body's dict; of a text without a JSON body it returns `''` | 2.5, section 7, L2b, L2c, O4b |
| F3 | Applied, with one limit reported below. The comparison and the dedupe key are specified; pins added | D4, M10, M13 |
| F4 | Applied as its own unit U10. Lab probe: `urlsplit("http://a[@h:80/v1")` and `urlsplit("http://u]@h/")` raise `ValueError` | D8, 4.5, U10, section 6, EP pins |
| F5 | Applied as its own unit U11: the fork's joined-tenant rule in the shared `byID` | D1, 4.6, U11, section 6, R pins |
| F6 | Applied. The grep was re-run; it finds 21 files, 16 more than the first list (10 configuration panels among them) | section 6 guard 2, U7w |
| F7 | Applied. Also corrects a wrong statement of the first version: the fork export does carry the doc-meta collection; only the lab export drops it | 10.4, 10.6 |
| F8 | Applied. The fixture rule and a fitness check | 10.3 |
| F9 | Recorded as deviation X5 (the TOC lane has it already). T3 decides; the lead registers | section 8 |
| F10 | Applied. Every listed cell and mutant | 9.1, 9.2, 9.5 |
| F11 | Recorded as deviation X6 | section 7, section 8 |
| F12 | Applied | section 1, 4.3 |

**Not fully applicable as ruled (F3).** The replay can dedupe as Python does. The store write after it cannot yet:
`SetDocumentMetadata` passes every record through `SplitCombinedMetadataValues`
(`internal/service/document/document_metadata.go:64`), whose dedupe key sorts dict keys
(`internal/common/python_str.go:70-80`). That is the pre-existing difference the lead registers. Pin M13 therefore
holds on the replay's output, not on the stored record, until that entry is fixed. A stored value also reaches Go
as a Go map (`GetDocumentMetadataByID`), which has no key order; D4 states what the replay does with it.

- Scope: `ENUMERATION.md`, "Proposed units", bullet T2, and "Operator decisions".
- Tree: worktree `/home/jo/rf/ragflow_go-p-parsers`, branch `p-parsers/t2` at `0ea9c920a` (T1 merged). Lab runtime Go
  `340d86369ac71faf`.
- Markers: every statement was read in source or produced by a recorded command unless it is marked INFERRED or
  "read, not executed".
- Production was read only: source, and five SELECTs through `vision_sidecar/harness/q1e_prod_ro.sh` (section 2.1).
- Paths below are relative to the worktree. "fork" is the vendored tree `vision_sidecar/vendor/`; the short names are
  `cpp.py` = `vendor/rag/svr/task_executor_refactor/chunk_post_processor.py`, `th.py` = `.../task_handler.py`,
  `cs.py` = `.../chunk_service.py`, `dms.py` = `vendor/api/db/services/doc_metadata_service.py`,
  `mu.py` = `vendor/common/metadata_utils.py`.

**Four findings change the unit as `ENUMERATION.md` and the brief describe it.** Each is evidenced in section 2.

1. **The extras do not use the tenant's chat default.** The fork overwrites the task's `llm_id` with the document's
   `parser_config.llm_id` before it builds chunks (`th.py:995-996`). 10,768 of 11,241 production documents set one.
   The lab's TOC slot ignores this today (a parity gap that exists before T2).
2. **One metadata delta cannot carry three writers.** The three writers merge in different directions and one of
   them prunes stored values. A probe over the vendored functions differs from today's fold in 8 of 10 cases.
3. **The error layers are not T1's.** Model construction fails the document. A provider error never fails it: for
   keywords and questions it is a silent per-chunk skip, and for metadata the error text is parsed like an answer
   (section 2.5). Nothing runs in a worker thread.
4. **The fork has no usable no-cache path in parse mode as it stands.** An unpatched cache read ends the parse with
   `side_effect_denied`. Either choice needs adapters.

Also: all five census documents are unparsed in production (`run` 0, `chunk_num` 0), so production holds no extras
output to compare with.

## 1. Impact checked

Commands, run from the worktree: `codegraph callers <symbol>` and `codegraph impact <symbol> --depth 2` for each
symbol; Serena `find_referencing_symbols` for the Go interface method and the Go field (Serena indexes Go only here:
a Python path answers "the path is ignored"). `grep` closed the gaps named in the last column.

| Symbol | Callers and readers (tool result) | Consequence for T2 |
|---|---|---|
| `requests_model_capability` (`canonical.py:238`) | callers: 3 (`read_request` `canonical.py:189`, `admission` `canonical_plan.py:442`, the import `canonical_plan.py:16`); impact: 12 symbols. `grep` over tests: `test_canonical.py:132-187`, `test_canonical_plan.py:528-572`, `:727`, `:747`, `test_canonical_admit.py:187`. No Go file names `llm_extras` or `unsupported_model_capability` | Replaced by a per-extra function; both callers change in the same unit. The tests that pin the refusal are rewritten, not kept |
| `read_request` (`canonical.py:139`) | callers: 5 (`main` `:594`, `read` `test_canonical.py:87`, three direct test calls); impact: 28 symbols | Field set (9 keys) and the new guard |
| `MetadataCapture` (`canonical.py:295`) | callers: 2 (`compute` `:462`, `test_canonical.py:300`, `:317`); impact: 10 symbols | Records ordered writes; one test rewritten |
| `serialize_result` (`canonical.py:408`) | callers: 6 (`compute` `:473`, five tests in `test_canonical.py:258-484`) | One parameter changes meaning (`document_metadata` → the writes) |
| `load_chunk_service` (`canonical_bootstrap.py:498`) | callers: 1 by the tool (`compute` `canonical.py:463`). `grep` adds the direct calls `test_canonical_index_language.py:318`, `test_canonical_figure.py:233`, `test_canonical.py:1125`, `:1173` | Installs the chat adapters; each direct caller's request dict gains the key |
| `install_model_construction` (`canonical_index.py:533`) | callers: 5 (`install_figure_adapters` `canonical_bootstrap.py:474`, index, query, abstain, VG) | **Not changed.** It is not idempotent (section 5.1); parse mode must call it once for both slots |
| `admission` (`canonical_plan.py:380`) | callers: 3 (`plan` `:490`, `judge` `canonical_admit.py:97`, the import) | Appends `tag_kb` in place of `llm_extras`; return shape unchanged |
| `serialize_plan_result` (`canonical_plan.py:508`) | callers: 5 (`run_plan_mode` `canonical.py:531`, four tests in `test_canonical_plan.py`) | Two new keys |
| `judge` / `check_verdict` (`canonical_admit.py:86`, `:108`) | `check_verdict`: 2 callers (`Worker.handle` `:139`, `test_canonical_admit.py:148-168`) | Two new keys in `VERDICT_FIELDS` (`:31`), `not_judged` (`:81`) and the invalid rule (`:119`) |
| `PlanResult` (`visioncanonical/plan.go:88`), `planEnvelope` (`:231`) | `planEnvelope`: 1 caller (`validatePlanResult` `:161`) | `len(m) != 12` becomes 14; two keys join the non-null list |
| `AdmitVerdict` (`visioncanonical/admit.go:89`), `verdictKeys` (`:201`), `checkVerdict` (`:229`) | `checkVerdict`: 1 caller (`CheckAdmitAnswer` `:222`). A struct of the same name in `forkquery/route/embedding_check.go:94` is unrelated | Two keys |
| `admitModels` (`forkrun/runner.go:722`) | callers: 4 (`run` `:374`, `admitResources` `admit.go:332`, `PrepareEnrich` `enrich.go:134`, `VisualGraphInput` `visualgraph.go:115`); impact: 15 symbols | `modelNeeds` (`:663`) gains the extras need and its chat id. The two callers that never parse pass the zero value |
| `Models.ChatConfig` (`forkrun/runner.go:158`) | Serena: 1 reference, `admitModels` (`runner.go:740`) | **Not changed.** Called once more, with the document's effective id |
| `canonicalRange` (`forkrun/runner.go:546`) | callers: 3 (`run` `:440`, `figure_test.go:317`, `admission_entries_test.go:1352`, `:1356`) | Signature gains the chat slot |
| `visioncanonical.Request` (`transport.go:43`), `ValidateRequest` (`validate.go:116`) | `ValidateRequest`: 10 callers (`Call` `caller.go:57`, `figure_test.go:404`, `runner_test.go:95`, seven in `validate_test.go` / `source_name_test.go`) | One new request key |
| `Result.DocumentMetadata` (`transport.go:86`), result reader (`validate.go:245-249`) | `grep`: `runner.go:608-609`, `validate_test.go:195-243`. The recorded outline result `forkrun/testdata/fork_canonical_docling_outline.json` is also read through `ValidateResult` by `recordedDocling` (`forkrun/runner_test.go:28-42`) and `recordedForkResult` (`service/fork_redelivery_test.go:163-178`) (review F12) | Key replaced by the writes; both readers take the re-recorded golden |
| `ModelEndpoint` (`visioncanonical/endpoint.go:21`) | callers: 4 (`ChatEndpoint` `chatmodel.go:499`, `:504`; `buildConfig` `forkquery/route/models.go:159`; `EndpointAllowed` `forkquery/route/route.go:910`; `endpoint_test.go:39`, `:59`) | U10: refuses a bracket in the netloc. Shared by every lane |
| `ChatEndpoint` (`chatmodel.go:496`), `slotBase` (`:482`) | `ChatEndpoint`: 5 callers (`admitModels` `runner.go:747`, `:770`; `PrepareEnrich` `enrich.go:156`; abstain `resolveModel` `forkeval/abstain/command.go:405`; `toc_test.go:436-459`, `figure_test.go:436-441`). `slotBase`: 3 (`admitModels` `runner.go:750`, `:773`; `PrepareEnrich` `enrich.go:159`; `figure_test.go:447`) | U10: the slot check also bounds `profile` and `runtime_model_name`, on the three callers that apply `slotBase` and on the new extras branch |
| `ChatModelResolver.byID` (`chatmodel.go:243`) | callers: 3 (`ChatConfig` `:104`, `imageByID` `:153`, `Image2TextConfig` `:187`). A method of the same name in `forkquery/route/models.go:195` is unrelated | U11: accepts a provider of a joined tenant. Reaches the chat/TOC lane, the image default's id step and the enrichment lane |
| `foldMetadata` (`forkrun/metadata.go:22`) | callers: 2 (`run` `runner.go:504`, `runner_test.go:543`); impact: 4 symbols | Deleted; replaced by the replay (D4) |
| `canonicalFunc` (`forkrun/lookahead.go:26`) | `grep`: the look-ahead carries each range's metadata as `map[string]any` (`lookahead.go:71`, `take` `:115`; the closure at `runner.go:438-441`, read at `:474`) | The type becomes the range's ordered writes; the look-ahead's field and both returns change with it |
| `Output.Metadata` | Serena: `run` (`runner.go:504`), `forkPipelineResult` (`service/fork_document.go:298`), `runner_test.go:440-442`, `fork_document_test.go:54` | Field replaced by the ordered writes |
| `forkPipelineResult` (`service/fork_document.go:289`) | callers: 2 (`runForkDocument` `:280`, `fork_document_test.go:55`) | Stops passing `Metadata`; the fork run applies its writes itself |
| `runOnlyChecks` (`forkrun/runner.go:639`) | callers: 1 (`run` `:368`) | The cloud chat-key check also runs for extras |
| `forkTask` (`runner.go:1031`), `planRecords` (`:1008`) | as T1 section 1 | **Not changed** (D1) |
| `_resolve_ingestion_chat_llm_id` (`cpp.py:494`) | callers: 1 (`run_document_structure_compile` `cpp.py:1144`) | Out of reach: compilation is refused as `structure_compile` (`canonical_plan.py:417-418`) |

Limits of this check:
- The extras are passed as coroutine functions imported by name into `cs.py` and called at `cs.py:200-221`. They read
  `resolve_model_config`, `LLMBundle`, `DocMetadataService`, `get_llm_cache` and `set_llm_cache` from `cpp.py`'s own
  module globals (bound at import, `cpp.py:33-42`). Neither tool follows a module-attribute patch; the chain was read
  in source.
- `codegraph callers load_chunk_service` misses four direct test calls; `grep` found them.

## 2. Facts found for this design

### 2.1 Production, read only, 2026-12-03

Five statements through `q1e_prod_ro.sh` (one read-only statement each, under `timeout 120`); Q3 is two of them
(the configs, then the run state).

- **Q1. Document-level chat ids.** `SELECT COUNT(*), SUM(parser_config.llm_id set and non-empty), SUM(... AND status='1')
  FROM document` → 11,241 documents; 10,768 with a document-level `llm_id`; 9,497 of those active.
- **Q2. Distribution** (tenant, document `llm_id`, tenant `llm_id`, documents, active, active with TOC):

  | Tenant | Document `parser_config.llm_id` | Tenant `llm_id` | Docs | Active | Active naive + `toc_extraction` |
  |---|---|---|---|---|---|
  | `18ae692a` | `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM` | mimo@openrouter@OpenRouter | 10,158 | 9,004 | 13 |
  | `18ae692a` | NULL | the same | 427 | 426 | 5 |
  | `18ae692a` | `Qwen/Qwen3-14B-AWQ___VLLM@default@VLLM` | the same | 356 | 247 | 0 |
  | `18ae692a` | `qwen3.7-max@default@Tongyi-Qianwen` | the same | 95 | 88 | 0 |
  | `18ae692a` | `QuantTrio/Qwen3.5-9B-AWQ@qwen-vl-8000@VLLM` | the same | 58 | 58 | 0 |
  | `18ae692a` | `openbmb/MiniCPM-V-4_5-AWQ___VLLM@default@VLLM` | the same | 52 | 52 | 0 |
  | `3d85f46a` | NULL | `deepseek-V4-Pro@LLM@OpenAI-API-Compatible` | 46 | 42 | 0 |
  | `18ae692a` | `deepseek-V4-Pro@LLM@OpenAI-API-Compatible` | mimo | 19 | 19 | 0 |
  | `18ae692a` | `2c389cc2a7a111f19b903bcfa63b3c9b` (a `tenant_model` id) | mimo | 18 | 18 | 0 |
  | `18ae692a` | three further values | mimo | 12 | 11 | 0 |

  Only one row (1 document) names the tenant default itself.
- **Q3. The five `llm_extras` documents** (`auto_keywords > 0 OR auto_questions > 0`):

  | Doc | Dataset | `auto_keywords` | `auto_questions` | Document `llm_id` | `toc_extraction` | Layout | `run` | `chunk_num` | Size |
  |---|---|---|---|---|---|---|---|---|---|
  | `16384fe6` | `cf42e596` | 10 | 1 | NULL | true | DeepDOC | 0 | 0 | 170 MB |
  | `f9853a3a` | `cf42e596` | 14 | 0 | NULL | true | DeepDOC | 0 | 0 | 3.1 MB |
  | `fa0fb408` | `cf42e596` | 14 | 0 | NULL | true | DeepDOC | 0 | 0 | 2.7 MB |
  | `fb56af06` | `cf42e596` | 18 | 0 | NULL | true | DeepDOC | 0 | 0 | 5.3 MB |
  | `2522c93e` | `46640130` | 5 | 2 | `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM` | NULL | DeepDOC | 0 | 0 | 0.35 MB |

  - All five are naive PDFs, all unparsed (`run` 0, `progress` 0, last update 2026-10-09).
  - Four use the tenant default (mimo) and also build a TOC. One uses a local VLLM model.
  - `2522c93e` has `enable_metadata: true` and no `metadata` and no `built_in_metadata`: the metadata gate is closed
    for it (`cs.py:211`).
  - All five are DeepDOC with an image default, so each also needs T1's image slot.
- **Q4. The two datasets.** `cf42e596`: `auto_keywords` 17, no `llm_id`. `46640130`: `auto_keywords` 0,
  `llm_id` `Qwen/Qwen3-VL-8B-Instruct-FP8___OpenAI-API@default@OpenAI-API-Compatible`, `tag_kb_ids` NULL.

This agrees with `ENUMERATION.md:80-83` on the counts (5, 5, 2, 0, 0). It contradicts the line "tenant `18ae692a`,
whose chat model is mimo" as the model the extras use: for `2522c93e` it is not.

### 2.2 Source: where the chat model id comes from

- The task's `llm_id` is the tenant's: both task selects take `Tenant.llm_id` and `Tenant.tenant_llm_id`
  (`vendor/api/db/services/task_service.py:252-253`, `:314-315`). `ctx.llm_id` reads the task
  (`task_context.py:368-370`).
- The fork then overwrites it. `_run_standard_chunking_impl` does
  `doc_task_llm_id = ctx.parser_config.get("llm_id") or ctx.llm_id; ctx.raw_task["llm_id"] = doc_task_llm_id`
  (`th.py:995-996`), and calls `build_chunks` after it (`th.py:1008`). `raw_task` is the same dict `ctx.llm_id` reads
  (`task_context.py:453-455`). `ctx.parser_config` is the document's (`task_context.py:349-351`).
- The three extras resolve `resolve_model_config(ctx.tenant_id, LLMType.CHAT, ctx.llm_id)` (`cpp.py:102`, `:144`,
  `:224`). They never call the tenant-default function, and they never read `tenant_llm_id`.
- The TOC step resolves the same expression on the same context, later in the same handler (`th.py:1340`). In the
  fork the TOC model and the extras model are therefore the same model.
- `_resolve_ingestion_chat_llm_id` (`cpp.py:494-501`) is a second rule (it strips, and it has one caller, the
  compilation step `cpp.py:1144`). It does not serve the extras.
- **The lab skips the overwrite.** `build` constructs the context from the request's task and calls
  `ChunkService.build_chunks` directly (`canonical_bootstrap.py:584-597`). Go sends `"llm_id": in.Defaults.LLMID`
  (`runner.go:1036`).
- **The lab's TOC slot has the same gap today.** Go resolves `in.Defaults.LLMID` for a TOC (`runner.go:374`, `:740`);
  the index reader requires `task.llm_id == ref` (`canonical_index.py:117`); index mode calls `handler._build_toc`
  directly (`canonical_index.py:886`), so `th.py:995-996` never runs. For the 13 active production TOC documents
  with a document-level id (Q2), the fork builds the TOC with the Qwen3-VL-8B model and the lab would use mimo.
- `chunking_config.llm_id` is `Tenant.llm_id` in the fork (`vendor/api/db/services/document_service.py:1385`) and
  feeds the range digest (T1 section 2). It must stay the tenant's.

### 2.3 Source: how the extras run

- **Order and gates** (`cs.py:200-221`): keywords (`auto_keywords`), questions (`auto_questions`), metadata
  (`metadata_extraction_enabled(...)` and (`metadata` or `built_in_metadata`): `generate_metadata`, then
  `apply_built_in_metadata`), tags (`kb_parser_config.tag_kb_ids`).
- **Per range.** `build_chunks` runs once per task, and the fork queues one task per page range. The extras see only
  that task's `docs` (`cs.py:196-221`).
- **In the event loop, not in threads.** Each extra creates one `asyncio` task per chunk and gathers them
  (`cpp.py:119-123`, `:160-164`, `:240-244`). The limiter is `chat_limiter`, 10 per process
  (`vendor/rag/graphrag/utils.py:44`; the sidecar clears the environment, `canonical_bootstrap.py:333`).
- **Each reply is written to its own chunk** through the closure variable `d` (`cpp.py:114-116`, `:156-158`,
  `:237-238`). Arrival order does not matter.
- **Metadata is built even without model fields.** `generate_metadata` resolves and constructs the model before it
  looks at the schema (`cpp.py:224-226`). With only `built_in_metadata`, `build_metadata_config` still yields a
  schema of the built-in keys (`cpp.py:174-210`), so the model is asked for `update_time` and `file_name`.
- **New chunk keys:** `important_kwd`, `important_tks` (`cpp.py:115-116`), `question_kwd`, `question_tks`
  (`cpp.py:157-158`). `metadata_obj` is removed before the chunks leave (`cpp.py:264`).
  - `question_kwd` changes the embedding input (`embedding_utils.py:172`, `chunk_embedding_text`).
  - Every reader on the way treats a chunk as an open object. Go's parse-result reader checks only `id`,
    `content_with_weight`, scope, images and the delimiter rule (`visioncanonical/validate.go:320-331`). The index
    request's reader checks only scope, `id` and the delimiter rule (`canonical_index.py:227-234`). The gateway's
    upsert check reads only `id`, `kb_id`, `doc_id`, `available_int` and the vector shape of a canonical point
    (`forkindex/gateway.go:1105-1141`); `ChunkFromRow` reads five named fields and ignores the rest
    (`gateway.go:1364-1385`). None holds a key allow-list. Read, not executed with the four keys; pin W9 does.

### 2.4 Source: metadata writers

In fork order, per range, each under the document's Redis lock:

| # | Writer | Site | What it writes |
|---|---|---|---|
| W1 | outline | `chunk_builder.py:152-154` | `update(doc, update_metadata_to({"outline": outline}, stored))`: the fresh value is the target, the stored record is merged into it |
| W2 | extracted | `cpp.py:279` → `dms.py:552-566` | `update(doc, enforce_declared_keys(stored, fresh, schema))`: stored values under declared keys are first checked against the schema and dropped when they fail; then the fresh answer is merged into the stored record (`mu.py:665-691`) |
| W3 | built-in | `cpp.py:303-307` | `update(doc, update_metadata_to(stored, built_in))`: the stored record is the target; `update_time` is `datetime.now()` (`cpp.py:296`), `file_name` is the task's name |

- W2 runs only when the range produced any permitted value (`cpp.py:272`). W3 runs only for the keys `update_time`
  and `file_name` (`cpp.py:294-299`).
- `update_document_metadata` splits combined values on every write (`dms.py:372-414`), so a later writer reads the
  split form.
- **Bindings.** `chunk_builder.py:34` and `cpp.py:35` each bind `DocMetadataService` at import. The bootstrap
  replaces only the first (`canonical_bootstrap.py:582`); the module list at `:577-578` does not hold `cpp`. An
  unpatched W2 or W3 would reach the real service and end in the ORM guard.
- `MetadataCapture` has no `merge_extracted_metadata`; it is `Closed` (`canonical.py:295`), so the call would deny.
  Its `update_document_metadata` refuses a second call (`canonical.py:321-322`).
- **Go's side today.** `foldMetadata` folds each range's delta as `update_metadata_to(delta, earlier)`
  (`forkrun/metadata.go:22-31`); `mergeDocMetadata` applies the fold as `UpdateMetadataTo(fold, stored)`
  (`service/doc_state.go:91-103`). Both are W1's direction only. The comment says so: "The only producer today is
  the whole-file outline" (`metadata.go:21`).
- Go has its own `applyBuiltInMetadata` (`service/doc_state.go:73-76`, `:110`), gated on
  `AutoMetadataEnabled` and `BuiltInMetadataConfig`. `forkPipelineResult` sets neither
  (`service/fork_document.go:298`), so it never runs for a fork document.
- **The stored base is not always empty.** A re-parse deletes the document's metadata first, in the fork
  (`vendor/api/apps/services/document_api_service.py:198-200`) and in the lab (`forkrun/purge.go:138-145`). A first
  parse starts from whatever the API stored before it.

**Probe.** `meta_equiv.py` (scratchpad, not in the repository; path in section 12) runs the vendored
`update_metadata_to`, `enforce_declared_keys` and `turn2jsonschema` with `python3 -B`. `json_repair` is not on the
host; a stand-in serves it, and no case passes a string. It compares the fork's sequential writes with today's lab
path, where the capture is assumed relaxed to merge a second write the same way:

| Case | Fork | Lab today | |
|---|---|---|---|
| C1 empty store, two ranges, scalar + built-in | `author: Bob`, `update_time: T2` | `author: Ann`, `update_time: T1` | DIFFER |
| C2 empty store, two ranges, string lists | `topic: [x, y, z]` | `topic: [z, x, y]` | DIFFER |
| C3 stored scalar under a declared key | `author: Ann` | `author: Old` | DIFFER |
| C4 stored list with a value outside the enum | `domain: [TCM, Law]` | `domain: [Law, TCM, Junk]` | DIFFER |
| C5 stored enum violation, no fresh value | key dropped | `domain: Junk` kept | DIFFER |
| C6 stored `update_time`, one range | `T1` | `T0` | DIFFER |
| C7 stored list, fresh scalar | `topic: [a, b]` | `topic: [a]` | DIFFER |
| C8 outline only (today's producer) | equal | equal | EQUAL |
| C9 the model answers `file_name`, built-in sets it | equal | equal | EQUAL |
| C10 a combined value split between two ranges | `topic: [a, b, c]` | `topic: [a, b]` | DIFFER |

So a composed delta under today's rule equals the fork only for the outline. C1 and C2 differ with an empty store
and nothing unusual in the data.

### 2.5 Source: errors, cache, retries

- **No handler around resolution or construction.** `resolve_model_config` and `with LLMBundle(...)` stand outside
  the `try` (`cpp.py:102-103`, `:144-145`, `:224-225`). An exception goes up through `build_chunks` to
  `_run_standard_chunking` (`th.py:966-976`, which re-raises) and fails the task. `LLMBundle` raises when the
  provider has no chat class (`assert self.mdl`, `vendor/api/db/services/tenant_llm_service.py:717`).
- **A provider error is text, not an exception.** The chat client retries, then returns
  `"**ERROR**: <code> - <text>"` (`vendor/rag/llm/chat_model.py:1351-1372`, `:790`).
  - Retried: rate limit, server, timeout, connection (`chat_model.py:759-766`). Bounds: `LLM_MAX_RETRIES` 5,
    `LLM_BASE_DELAY` 2.0 with jitter, `LLM_TIMEOUT_SECONDS` 600 (`chat_model.py:573`, `:581-582`, `:592`). The
    sidecar's environment is cleared, so these defaults hold in every lab mode.
  - Keywords and questions turn the error text into `""` (`vendor/rag/prompts/generator.py:1019-1020`,
    `:1034-1035`); the chunk then gets no field (`cpp.py:114`, `:156`).
  - `gen_metadata` returns the error text as it is (`generator.py:2242`); it is not cached (`utils.py:236-242`) and
    becomes the chunk's `metadata_obj` (`cpp.py:237-238`). `enforce_metadata_schema` hands it to
    `json_repair.loads` (`mu.py:561-565`). What follows depends on the text and the schema (review F2):
    - **The text holds a JSON body.** The give-up text is `**ERROR**: <code> - <str(error)>`
      (`chat_model.py:621-622`, `:804-807`), and an HTTP status error's string ends with the response body. Lab
      probe: `json_repair.loads('**ERROR**: ERROR_MAX_RETRIES - Error code: 500 - {"error": {"message": "...",
      "type": "stub"}}')` returns `{'error': {'message': '...', 'type': 'stub'}}`. The body is then treated as the
      model's answer.
      - Closed schema (a metadata list, for which `metadata_schema` sets `additionalProperties: False`,
        `mu.py:454-476`): the body's keys are undeclared and refused (`mu.py:576-590`), unless a body key is a
        declared key. One warning lists them (`cpp.py:267-271`).
      - Open schema (an operator's JSON schema without `additionalProperties: false`): the body's keys are kept
        (`mu.py:576-590`) and written to the document's metadata, for example `error: {message, type}`.
    - **The text holds no JSON** (a connection error, a timeout). The probe returns `''`; the answer is reported as
      `<unreadable model answer>` (`mu.py:566-570`) and contributes nothing.
  - In all cases the document succeeds.
- **The cache.** `get_llm_cache` and `set_llm_cache` are bound into `cpp.py` at import (`cpp.py:39`) and use the
  module's `REDIS_CONN` (`vendor/rag/graphrag/utils.py:215-246`). The bootstrap closes only the executor's name
  (`canonical_bootstrap.py:524`). `RedisDB.get` catches `Exception` (`vendor/rag/utils/redis_conn.py:182-189`); the
  audit hook's refusal of the connect is `SideEffectDenied`, a `BaseException` (`canonical.py:42`,
  `canonical_bootstrap.py:196-197`). Read, not executed: the first cache read ends the parse with
  `side_effect_denied`.
- **Parse mode has no gateway.** `canonicalRange` calls `r.Sidecar.Canonical` with the request and a working
  directory (`runner.go:579-580`); only index, enrich, abstain and visual-graph calls start a `forkindex` gateway
  (`forkrun/sidecar.go:314-316`, `:526`, `enrich.go:337`).
- **A `BaseException` inside a chunk task.** `gather(..., return_exceptions=False)` hands it to the awaiting
  coroutine; `except Exception` (`cpp.py:124`) does not match, so the sibling tasks are not cancelled there. It
  leaves `build_chunks` through the async `@timeout` wrapper, which only awaits
  (`vendor/common/connection_utils.py:64-72`), passes `compute`'s `except Exception` (`canonical.py:467`) and is
  reported by `main` (`canonical.py:606-608`). `asyncio.run` cancels the remaining tasks when it closes the loop.
  Read, not executed (pin L4, section 9.5).
- **Cancel.** The extras call `progress_cb(-1, ...)` only when `has_canceled_func` is true (`cpp.py:108-110`). The
  lab answers `False` always (`canonical_bootstrap.py:537`), so T1's failure latch has no new producer here.

## 3. Decisions

Each decision names what was chosen, why, what was rejected, and its pins (section 9).

**D1. Chat model id: the fork's effective id, resolved by reference. Not the tenant-default resolver.**
- The id is `parser_config.get("llm_id") or task["llm_id"]`, the expression of `th.py:995`. One new function in
  `canonical.py`, `chat_llm_id(parser_config, llm_id)`, holds it. Three sites call it: the verdict (plan and
  admit), the parse guard, and `build`.
- Python's `or` decides, with no trimming: `""`, `null`, `0`, `[]` and `{}` fall through to the tenant's id; a
  string of spaces is used as it is.
- **`build` applies the overwrite.** It constructs the context from a copy of the task whose `llm_id` is the
  effective id, as `th.py:996` does. This is the pattern `build` already uses for `TaskHandler.handle`'s
  language step (`canonical_bootstrap.py:594-596`). `TenantRow` is built earlier from the request's own task
  (`canonical_bootstrap.py:553`), so the tenant's columns stay the tenant's. No other parse-time code reads
  `llm_id` (`grep` over `chunk_builder.py`, `cs.py`, `rag/app/naive.py`: no match).
- **The id is not written to any Go-built record.** `forkTask` and `planRecords` stay unchanged:
  `chunking_config.llm_id` feeds the range digest and is the tenant's in the fork (section 2.2).
- **Go resolves it with the existing `ChatConfig(ctx, tenantID, ref)`** (`forkrun/chatmodel.go:91`), the port of
  `resolve_model_config(tenant, CHAT, ref)`: by `tenant_model` id, else the provider-instance tables with the
  chat-to-image2text fallback (`chatmodel.go:316-322`). It is pinned against the fork by
  `testdata/chat_resolution_cases.json`. T1's `ImageDefaultConfig` is the wrong lane: it mirrors
  `get_tenant_default_model_by_type`, which the extras never call.
- Go takes the id from the verdict, not from its own reading of `parser_config`. So Python's truthiness is
  decided once, in Python.
- **An id the verdict cannot carry is handled per document (review F1).** Two shapes: a non-string effective id
  (a number, a list, a dict), and a string of more than 512 characters (the slot's `ref` bound,
  `canonical_index.py:122-123`).
  - The verdict's `chat_llm_id` is `""` for both.
  - When the document asks for the extras, `admission()` also appends the refusal `chat_llm_id`. In the fork such
    a document fails at its resolver too. INFERRED for the over-long string: it assumes no model row can hold an
    id or a composite name of that length; the column sizes were not checked. If one can, the refusal is a
    deviation with that reach.
  - When it does not, nothing is refused: the fork never reads the value, and the lab parses the document.
  - The function that builds the verdict never raises on the id and never emits a longer string, so
    `check_verdict` cannot fail on it. That matters in admit mode: `check_verdict` runs in `Worker.handle` outside
    the per-document handling (`canonical_admit.py:137-140`), so a failing verdict would end the whole frame.
  - The parse guard needs no extra rule: an extras task whose effective id is not a string of 1 to 512 characters
    cannot match any valid slot `ref`, so it fails `chat_model_ref`; Go never sends one, because the plan refused.
- An unresolvable id: D9, layer 1.
- **The shared resolver gains the fork's joined-tenant rule (review F5, unit U11).**
  - The fork's id step accepts a model whose provider belongs to another tenant when that tenant is in
    `TenantService.get_joined_tenants_by_user_id(tenant_id)` (`tenant_model_service.py:645-650`). The call passes
    the caller's tenant id as the user id. The query (`vendor/api/db/services/user_service.py:210-240`) returns
    the tenants `T` with a `user_tenant` row where `tenant_id = T`, `user_id = <caller's tenant id>`, `status = "1"`
    and `role = "normal"`, and with `tenant.status = "1"` (`common/constants.py:65`, `api/db/__init__.py:26`).
  - Go's `byID` refuses every foreign provider (`chatmodel.go:255-257`, `ErrChatForeignProvider`). It gains
    exactly that query: a foreign provider is accepted when such a row exists, and stays the fork's `LookupError`
    otherwise.
  - Only the id step has the rule. The provider-instance step looks the provider up by the caller's own tenant
    (`chatmodel.go:308`), as the fork does.
  - Reach: `byID` serves `ChatConfig` (TOC and extras), `imageByID` (T1's image default) and `Image2TextConfig`
    (the enrichment lane) (`chatmodel.go:104`, `:153`, `:187`). All three follow the fork after the change. T1 D2
    named this as a gap; U11 closes it. In production data: 18 documents name a `tenant_model` id (Q2); whether its
    provider is a joined tenant's was not queried.
  - The enrichment lane's outcomes are part of `enrichmentRulesVersion` (`forkrun/enrich_failure.go:130-144`). The
    implementer checks whether this change raises it, as `c596fb10c` did for the endpoint rule.
- **Slot: a new key on the parse request, `chat_model_config`.** It has the index request's chat-slot name and
  shape. The existing TOC slot cannot be reused: it lives on the index request, a different process, and it
  carries the tenant default today.
- **The TOC gap is reported, not fixed here.** In the fork the two models are the same (section 2.2). After T2 a
  lab document with a document-level id and both features would use that id for the extras and the tenant default
  for the TOC. Open question 1 proposes the fix as its own small unit (U9). T2 without U9 is correct for the extras.
- Rejected: writing the effective id into `forkTask` (it would also change the index and enrich requests and
  `TenantRow.llm_id`); reading `parser_config.llm_id` in Go (a second truthiness rule).
- Pins: V1 to V6d, G1 to G4, B1, R1 to R4.

**D2. Guard split: one function returns the fork's four gates; only `tag_kb` is refused.**
- `requests_model_capability` is removed. `llm_extras(parser_config, kb_parser_config)` in `canonical.py` returns
  four booleans in fork order: `keywords`, `questions`, `metadata`, `tags`. Each is the expression of `cs.py:201`,
  `:206`, `:211`, `:217`.
- `needs_chat` is `keywords or questions or metadata`. The metadata gate alone needs the model: the fork
  constructs it before it looks at the schema (section 2.3).
- **Plan and admit** (`canonical_plan.py:442-443`): `tags` appends the refusal `tag_kb`. The name `llm_extras`
  leaves the refusal list; it becomes the verdict key (D3). The web UI names the old code or its helpers in 21
  files (section 6, guard 2), so the rename reaches it (U7w).
- **Parse** (`canonical.py:189-190`): `tags` raises `unsupported_model_capability` as today. The other three are
  checked by the slot guard `extras_inputs` (section 6).
- `tag_kb` stays refused because it needs a cross-dataset search (`settings.retriever`, `cpp.py:328`, `:341`) and
  its prompt depends on `random.choices` (`cpp.py:352`). Reach in production: 0 datasets (`ENUMERATION.md:83`,
  Q4). Re-check trigger: a dataset sets `tag_kb_ids`.
- Every producer the changed guard reaches: section 6.
- Pins: V1, V7, G5, G6.

**D3. The verdict: two new keys on both verdict wires.**
- `llm_extras` (boolean): `needs_chat` of D2.
- `chat_llm_id` (string): the effective id of D1 when it is a string of at most 512 characters, else `""` (D1). It
  is computed for every judged document, so U9 can use it without another wire change.
- `plan()` (`canonical_plan.py:483-494`) and `judge()` (`canonical_admit.py:86-105`) set them next to `toc` and
  `figure_description`. `not_judged` sets `false` and `""`. The invalid rule gains both: neither `true` nor a
  non-empty id beside an `invalid` code.
- Go: `PlanResult` and `AdmitVerdict` gain `LLMExtras bool` and `ChatLLMID string`; `planEnvelope` requires 14
  keys; `verdictKeys` gains two; `checkVerdict` requires a boolean and a string and extends the invalid rule.
- **Admit fails before a re-parse purges.** `admitModels` is the shared check of the run (`runner.go:374`, before
  the purge at `:408`) and of the API's re-parse admission (`admit.go:332`, T1 D8 lists the entries). With
  `needs.extras` it resolves `ChatConfig` for `needs.chatLLMID`, checks the resolved `ref` and type, applies
  `ChatEndpoint` and the slot check, exactly as the TOC branch does (`runner.go:739-753`). U10 makes that check
  complete for every lane (D8).
- The cloud chat-key file is a run-only check (`runOnlyChecks`, `runner.go:647-656`): it gains `plan.LLMExtras`
  beside `plan.TOC`. The gap T1 D8 names (the API has already purged a re-parsed document when the run finds the
  key missing) applies unchanged. The `r.LLMCache == nil` check stays for a TOC only (D6: the extras use no cache).
- Sites: section 4.1 lists every reader and writer.
- Pins: V1 to V10, W1 to W9.

**D4. Metadata: ordered writes, replayed by Go with the fork's own rule per writer.**
- Section 2.4 shows that one delta under one merge rule equals the fork only for the outline. `metadata_conflict`
  is therefore not relaxed. The single delta is replaced.
- **Sidecar.** `MetadataCapture` records each write as `{writer, meta}` in call order:

  | Writer | Bound to | Call | Recorded |
  |---|---|---|---|
  | `outline` | `chunk_builder.DocMetadataService` | `update_document_metadata(doc, m)` | `meta = m` |
  | `extracted` | `cpp.DocMetadataService` | `merge_extracted_metadata(doc, fresh, schema)` | `meta = fresh`, `schema = schema` |
  | `built_in` | `cpp.DocMetadataService` | `update_document_metadata(doc, m)` | `meta = m` |

  - The two bindings are two views of one capture. Each view knows its writer names; the capture holds one list
    and one lock. Both import-time bindings land on it.
  - `get_document_metadata` keeps returning `{}`. With an empty base W1's merged value is exactly
    `{"outline": outline}` and W3's is exactly the built-in dict (`update_metadata_to` returns its target when the
    other side is empty, `mu.py:364-365`, and copies each scalar into an empty target, `mu.py:419-426`). So `meta`
    is each writer's fresh input, and Go applies the writer's rule against the real stored record.
  - Each writer may write once per parse. A second write by the same writer is `metadata_conflict`. A write by a
    writer the view does not know is denied. `meta` and `schema` must be dicts (`metadata_shape`).
  - `merge_extracted_metadata` returns `True`. The fork checks `is False` (`cpp.py:279`).
- **Wire.** The parse result's optional `document_metadata` object is replaced by an optional
  `document_metadata_writes` array (section 4.3). One name, one form; the old key is removed on both sides.
- **Go.** `canonicalRange` returns the range's writes. `run` appends them in range order to `Output.MetadataWrites`.
  After the run, one function replays them under the document's metadata lock:
  1. read the stored record once (a read error aborts, as `mergeDocMetadata` does, `doc_state.go:93-96`);
  2. for each range in order, for each write in order:
     - `outline`: `S = UpdateMetadataTo(meta, S)`;
     - `extracted`: `S = EnforceDeclaredKeys(S, meta, schema)`;
     - `built_in`: `S = UpdateMetadataTo(S, meta)`;
     - then `S = split(S)`, the fork's split of combined values, as each fork write does (`dms.py:372-414`,
       called at `:613`); the replay's own function, see the value model below;
  3. write `S` once, only when at least one write existed.
- `EnforceDeclaredKeys` is new in Go: the port of `mu.py:665-691` and of the dict path of
  `enforce_metadata_schema` (`mu.py:572-616`): declared keys, `enum` or `items.enum`, list items filtered, scalars
  kept when in the enum. `UpdateMetadataTo` (`internal/utility/metadata.go:34`) exists.
- **The replay's value model (review F3).** Values keep the form Go's decoders give them: `json.Number` for a
  number (so the stored spelling survives, rebase invariant L2), `string`, `bool`, `nil`, `[]any`, and an ordered
  object for a dict inside a write (below). Two functions give Python's semantics over that form. Neither converts
  the stored value.
  - **`pyEqual(a, b)`, for enum membership** (Python's `item in allowed` and `value in allowed`, `mu.py:601-614`). It maps each side
    on the fly to the model `pyvalue.Equal` takes (`internal/pyvalue/equal.go:8-18`, `:60-66`) and calls it:
    - a `json.Number` whose text is an integer literal becomes a `*big.Int`; any other becomes a `float64`;
    - `bool`, `string` and `nil` stay; `[]string` becomes `[]any`; a list maps element by element;
    - an object becomes a `*pyvalue.Dict` (dict equality does not depend on key order).

    So `1`, `1.0` and `true` are equal to each other and none equals `"1"`, as in Python. Calling `pyvalue.Equal`
    on a raw `json.Number` or `map[string]any` returns `false` for everything (`equal.go:20-58`); pin M10 fails
    that.
  - **`pyStr(item)`, the dedupe key** (`dedupe_list`, `mu.py:343-352`: `str(item)`, first occurrence kept, order
    kept). A string is itself. Anything else is Python's `repr`: `None`, `True`, `False`; an integer's digits; a
    float's `repr` (`pyvalue.FloatRepr`); a list as `[a, b]`; a dict as `{'k': v}` **in the dict's own key order**.
    Lab probe: `str({"a":1,"b":2})` and `str({"b":2,"a":1})` differ, so Python keeps both items of
    `[{"a":1,"b":2},{"b":2,"a":1}]`.
  - **Key order needs an ordered decode.** A write's `meta` is decoded from the parse result's raw JSON with an
    order-preserving decoder (the token stream of `encoding/json` with `UseNumber`), so a dict inside a list keeps
    its key order. Top-level keys of the record need no order.
  - **The split after each write is the replay's own**, with the vendored regex (`dms.py:398`) and `pyStr` as the
    dedupe key. The replay does not call `SplitCombinedMetadataValues` (`internal/common/metadata_utils.go:571`):
    its key sorts dict keys (`internal/common/python_str.go:70-80`), so it collapses the pair above to one item.
    That difference exists today for every Go metadata write; the lead registers it, and T2 does not change that
    function.
  - **Two limits, both from code T2 does not own:**
    1. The stored record reaches Go through `GetDocumentMetadataByID` as Go maps, so a dict that was already
       stored has no key order. The replay renders such a dict with sorted keys, which is today's behaviour.
    2. The final write goes through `SetDocumentMetadata`, which calls `SplitCombinedMetadataValues`
       (`internal/service/document/document_metadata.go:64`). The pair survives the replay and is collapsed at
       that write until the registered difference is fixed. Pin M13 is therefore on the replay's output.
  - Reach of both limits: a list of dicts under one metadata key. The outline is the only such value the fork
    writes itself (`chunk_builder.py:154`); two outline entries that differ only in key order do not occur
    (INFERRED: one function builds them all).
- `foldMetadata` and `Output.Metadata` are removed. `forkPipelineResult` passes no `Metadata`; the fork run calls
  the replay itself, before `docState.apply` (`service/fork_document.go:281-282`). Upstream's `mergeDocMetadata`
  is untouched and no longer reached by a fork run.
- **Built-in metadata has one owner: the sidecar's fork code** (writer `built_in`). Go's `applyBuiltInMetadata`
  stays unreached for fork documents (section 2.4); pin M9 holds that.
- **Equivalence, stated exactly.** For one run, the replay equals the fork's writes applied in range order: the
  same three rules, the same split after each write, the same per-range order W1, W2, W3. The golden of
  section 4.4 pins it against the vendored functions.
  - Assumption A2: each fork writer reads back exactly what the previous one stored. The fork reads through its
    store (`dms.py:906-910`, `_extract_metadata`), which was not traced; the replay keeps the record in memory.
    Oracle run O3 is the pin: it compares the stored records of a two-range run.

  Three differences remain, all recorded:
  1. **Order across ranges.** The fork's ranges finish in any order; the lab uses range order. This is rebase
     invariant L21's existing rule, now also for W2 and W3. Its text and the "one recorded exception" of
     `metadata.go:18-20` change: the replay has no such exception.
  2. **Time of the write.** The fork writes while each range runs; the lab writes once, after the last range. A
     metadata edit through the API during the run meets a different base. A failed run writes nothing; the fork
     keeps the finished ranges' writes until its failure cleanup deletes them
     (`vendor/api/db/services/document_service.py:1617`).
  3. **`update_time`.** The value is the parse child's clock at that range's extras, not a worker's.
- Rejected: keeping one delta and adding a direction flag per key (three rules, not two, and W2 needs the schema);
  sending the stored record into the parse (the look-ahead parses a range before the earlier range's writes
  exist); computing the built-in fields in Go (a second owner).
- Pins: M1 to M13.

**D5. Range concurrency: the extras run per range, in each range's own child.**
- Fork: one task per range, each with its own extras over its own chunks (section 2.3).
- Lab: one parse child per range. The look-ahead may run several children at once (`forkrun/lookahead.go:81-86`).
  Each child has its own capture, its own event loop and its own 10-slot limiter.
- **Two ranges that each produce metadata:** each child returns its writes; nothing is shared between children.
  Go replays them in range order (D4). No lock is needed between children.
- **Two ranges that each call the model:** the calls are independent. A document sends up to 10 calls per running
  child. The fork sends up to 10 per worker process. The stub does not care; the cloud bound is T3's (section 11).
- A range that the look-ahead parsed and then discarded has already sent its calls. In stub mode that is free; see
  D6 for cloud mode.
- Pins: M6, M7, E2.

**D6. Cache: no cache in parse mode. A recorded deviation.**
- `cpp.get_llm_cache` is replaced by a function that returns `None`, and `cpp.set_llm_cache` by one that does
  nothing. Every extras call asks the model. Both names are `cpp.py`'s own import-time bindings; a patch on
  `rag.graphrag.utils` would not reach them (section 2.5).
- This is the behaviour of the fork's cache functions when Redis is down: its wrapper swallows the error and
  answers a miss (`vendor/rag/utils/redis_conn.py:182-189`). It is not what production does with Redis up, so
  it is a deviation.
- Why not `/llm_cache`:
  - Parse mode has no gateway (section 2.5). The route would need a listener per parse child, including the
    look-ahead's concurrent children, a gateway attempt, the write-after-miss rule and the model-name binding
    of `forkindex/llmcache.go:15-20`, a second endpoint in the parse child, and a cache-error count on the parse
    result. That is three more wire changes for five documents.
  - What the cache buys is cost on a repeat: a re-parse or a redelivered run within 24 hours
    (`utils.py:246`). In stub mode a repeat costs nothing.
  - In cloud mode a redelivered run repeats every extras call. The figure descriptions of T1 have the same
    property with no cache in the fork either (T1 section 5.1), on 7,771 documents against 5 here.
- What differs from production with a warm cache: the answer. A repeat within 24 hours gets a fresh model answer
  where production would reuse the first one.
- Re-check trigger: T3's cost review of a cloud re-ingest finds repeated extras calls material, or an oracle must
  compare a warm-cache run.
- **Effect on the oracle's request multiset.** The fork side must start with an empty LLM cache; then both sides
  send one request per chunk and extra.
  - Within one range the fork's cache cannot remove a request: every chunk task reads the cache before any task
    awaits (`cpp.py:106-111`), so all reads miss. INFERRED from the task start order; the oracle's equal
    multisets confirm or refute it.
  - Across ranges and across runs it can. The oracle therefore uses distinct chunk texts and a fresh store
    (section 10).
- Rejected: leaving the names unpatched (the first read ends the parse with `side_effect_denied`).
- Pins: C1, C2.

**D7. Determinism: no model input depends on randomness or time in the non-tag paths.**
- Inputs per call: the prompt template (a file), the chunk's `content_with_weight`, `topn` from the config
  (keywords, questions) or the schema from the config (metadata), the model name, and `temperature: 0.2` for
  keywords and questions (`generator.py:1009-1015`, `:1024-1030`, `:2214-2241`).
- `message_fit_in` trims by `chat_mdl.max_length`, which is the slot's `max_tokens` (`tenant_llm_service.py:718`).
  Go's resolved `max_tokens` must therefore equal the fork's; `chat_resolution_cases.json` pins it.
- Randomness: only the retry delay's jitter (`chat_model.py:592`), which changes timing, not requests; and
  `random.choices` in `apply_tags` (`cpp.py:352`), which stays refused.
- Time: only in outputs. `update_time` (`cpp.py:296`) and the chunks' `create_time` (`cs.py`, existing).
- Order: requests arrive in any order (10 at a time). Each reply goes to its own chunk (section 2.3). Metadata is
  aggregated in chunk order after all replies are in (`cpp.py:255-265`), so a scalar's last chunk wins
  deterministically.
- Consequence for tests: a stub must answer by content, never by arrival order.
- Pins: E1, O1.

**D8. Key source and mode: the chat key, as the index chat slot.**
- The slot's `mode` is `stub` or `cloud`. `chat_model_key(mode)` (`canonical_index.py:628-640`) is reused: stub
  mode never reads a file and sends the placeholder; cloud mode needs `/run/secrets/chat-model-api-key`,
  non-empty, before any work.
- The audit hook already admits that path in every mode (`canonical_bootstrap.py:208-209`). No read set changes.
- Go applies the mode with `ChatEndpoint` (`chatmodel.go:496`): in stub mode the `api_base` becomes the stub URL
  and the model name stays the resolved one.
- **The endpoint rule is in T2's scope, as unit U10 (review F4).** `ChatEndpoint` calls
  `visioncanonical.ModelEndpoint` (`internal/visioncanonical/endpoint.go:21`), and `slotBase` (`chatmodel.go:482`)
  bounds the base; both came with commit `c596fb10c`. T2 depends on one property: every slot Go admits is one the
  sidecar's reader admits. If Go admits more, a document passes admission and fails in the child after the purge.
  The review found two cases where the property does not hold, and T2 adds a lane that relies on it:
  1. **Brackets in the netloc.** Go checks only the host after the last `@` (`endpoint.go:41-52`). Python 3.13's
     `urlsplit` raises `ValueError: Invalid IPv6 URL` for `http://a[@h:80/v1` and `http://u]@h/` (lab probe). The
     sidecar does not catch it (`canonical_index.py:76-82`), so the child ends with `runtime_failure`, not a
     boundary code. Fix: `ModelEndpoint` refuses a `[` or a `]` anywhere in the netloc. A well-formed bracketed
     host is refused by both sides already: `urlsplit("http://[::1]:80/v1").hostname` is `::1` (lab probe), which
     fails the host pattern on both sides (`canonical_index.py:80`, `endpoint.go:12`, `:47-50`).
  2. **`profile` and `runtime_model_name`.** Both readers bound them at 512 characters
     (`canonical_index.py:124-126`; `validChatField`, `visioncanonical/index.go:247-262`, `maxChatOptionalRunes` `:79`). Admission
     does not. Fix: the slot check that runs after `ChatEndpoint` bounds both, beside the base.
  - The rule is shared, so the fix reaches every lane: section 6 lists every caller.
  - In stub mode the base is the operator's stub URL, so tenant data reaches case 1 only in cloud mode (T3).
    Case 2 is tenant data in both modes.
  - Golden: section 4.5.
- **T3 hand-off:**
  1. `chat_model: cloud` for the ingestor and the chat key mount in the parse child's container.
  2. One process-wide chat key cannot serve one tenant's documents any more: tenant `18ae692a`'s documents name
     at least six chat endpoints' models (Q2: OpenRouter, three VLLM models, Tongyi-Qianwen, a LiteLLM instance).
     T3 needs a key per endpoint, or a rule for which endpoints the lab serves.
  3. Egress to those endpoints from the ingestor. `2522c93e`'s model is a local VLLM instance.
  4. The call rate: 10 calls per parse child times the look-ahead depth.
  5. The request's `user` field (deviation X5) and the 80-minute bound (X6), section 8.
- Pins: S5, S6, W4, W6, EP1 to EP6.

**D9. The four error layers: follow the fork in all four; one of them earlier, by name.** Section 7.

**D10. The schema names stay; every new request and verdict key is required.** As T1 D9. The parse result's
metadata key stays optional, as it is today (`canonical.py:438-441`).

## 4. Wire changes

Four wires change. Each has a golden that both sides read.

### 4.1 Plan result (`fork-plan.v1`) and admit verdict (`fork-admit.v1`)

| Wire | New keys | JSON type | Go | Python |
|---|---|---|---|---|
| plan result | `llm_extras`, `chat_llm_id` | boolean; string of at most 512 characters; never null | `PlanResult.LLMExtras`, `.ChatLLMID` (`plan.go:88-101`); `planEnvelope` requires 14 keys and lists both as non-null (`plan.go:231-245`) | `plan()` sets them (`canonical_plan.py:491-494`); `serialize_plan_result` copies them and requires the exact types (`canonical_plan.py:508-520`) |
| admit verdict | the same | the same | `AdmitVerdict` (`admit.go:89-97`); `verdictKeys` (`:201`); `checkVerdict` (`:229`) requires both and extends the invalid rule | `VERDICT_FIELDS` (`canonical_admit.py:31`); `not_judged` (`:81-83`); `judge` (`:86-105`); `check_verdict` (`:108-121`) |

Rules both sides check: `llm_extras` is a boolean; `chat_llm_id` is a string of at most 512 characters; beside
`invalid`, `llm_extras` is `false` and `chat_llm_id` is `""`.

- The producer guarantees the bound: an effective id that is no string, or a longer one, is emitted as `""` (D1).
  So the length check on either side can fail only on a producer defect, never on a document's data.
- `llm_extras: true` with `chat_llm_id: ""` is a valid verdict. It has two causes. The tenant and the document both
  have no id: Go refuses the document ("no chat model"), as it does for a TOC without one (`chatmodel.go:93-95`).
  Or the id was unusable: `refused` then holds `chat_llm_id`, and Go never reaches the resolver.

Goldens:

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/extras_verdict_cases.json` (new): one case per row of section 9.1, each with the records, the expected plan result and the expected admit verdict | `vision_sidecar/harness/gen_extras_verdict.py` (new), which runs `plan()` and `judge()` in the lab runtime, as the generator of `figure_verdict_cases.json` does | Go: `plan_test.go` and `admit_test.go` validate each stored result and verdict with `validatePlanResult` and `CheckAdmitAnswer` and compare the decoded keys. Python: `test_canonical_plan.py` and `test_canonical_admit.py` recompute each case |
| `testdata/figure_verdict_cases.json`, `testdata/plan_enrichment_golden.json` (existing) | regenerated by their own generators; every stored result and verdict gains the two keys | their existing readers on both sides |

Hand-written results and verdicts that gain the keys (each fails loudly without them): the sites T1 section 4.1
lists (`plan_test.go` `goodPlan`, the fake admit worker in `forkrun/admit_test.go`, the plan result bases and the
verdicts in `test_canonical_plan.py` and `test_canonical_admit.py`). Their line numbers moved with T1; the
implementer finds them by the failing tests.

### 4.2 Parse request (`fork-canonical.v2`)

One new top-level key, the ninth: `chat_model_config`, an object or `null`.

- The object has exactly the index request's chat-slot fields (`canonical_index.py:53-58`): `ref`, `llm_factory`,
  `llm_name`, `model_type` (`"chat"`), `api_base`, `max_tokens`, `mode`, and the optional `profile`,
  `runtime_model_name`, `is_tools`. Never `api_key`, `api_key_payload` or `id`.
- `ref` must equal `chat_llm_id(task.parser_config, task.llm_id)` (`chat_model_ref` otherwise).
- Go: `visioncanonical.Request` (`transport.go:43`) gains `ChatModelConfig *ChatModelConfig`
  (`json:"chat_model_config"`, no `omitempty`). `ValidateRequest` (`validate.go:116`) requires nine keys and checks
  a non-null config as it checks the image slot (the raw-JSON key and `max_tokens` checks of T1 4.2), with
  `ChatModelType`.
- Python: `read_request` (`canonical.py:149-150`) requires nine keys and calls `read_chat_slot(request)`. The field
  checks are the body of `_read_chat_config` after its guard (`canonical_index.py:99-131`), moved into one function
  that both readers call. The index reader keeps its own guard (`toc_inputs`) and its own `ref` rule; its behaviour
  does not change.

Goldens:

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/go_parse_request_extras.json` (new): requests built by `canonicalRange` for one fixture document: keywords with the tenant's id; questions with a document-level id; metadata only; no extras | a Go test in `internal/ingestion/forkrun` (new `extras_test.go`), with the switch `FORKRUN_UPDATE_GOLDEN=1` that `figure_test.go` uses | Go: the same test compares byte for byte and passes each through `ValidateRequest`. Python: `test_canonical.py` passes each through `read_request` and checks the slot it yields |
| `testdata/go_parse_request_image.json` (existing) | regenerated by `figure_test.go`; each request gains `"chat_model_config":null` | `figure_test.go:404`, `test_canonical.py:1091` |

### 4.3 Parse result: `document_metadata_writes`

Replaces `document_metadata`. Optional: absent when the parse made no write. When present: an array of 1 to 3
objects, in this order when present, each writer at most once.

| Key | Type | Rule |
|---|---|---|
| `writer` | string | `"outline"`, `"extracted"` or `"built_in"` |
| `meta` | object | the writer's fresh input (D4) |
| `schema` | object | present exactly for `"extracted"`: the JSON schema the fork passed (`cpp.py:252`, `:279`) |

- Python: `serialize_result` (`canonical.py:438-441`) writes the key from the capture and checks the shape
  (`document_metadata_writes` otherwise).
- Go: the result reader (`validate.go:245-249`) accepts the new key in place of the old and checks: an array, 1 to
  3 elements, known writers in order without repeats, `meta` an object, `schema` an object exactly for
  `extracted`, no other key. `Result.DocumentMetadata` (`transport.go:86`) becomes `DocumentMetadataWrites`.
  Numbers stay `json.Number` (`decodeNumberPreserving`, `metadata.go:35-46`).

Goldens:

| File | Written by | Read by |
|---|---|---|
| `internal/ingestion/forkrun/testdata/fork_canonical_docling_outline.json` (existing parse result) | re-recorded by its existing procedure; `document_metadata` becomes one `outline` write | `recordedDocling` (`forkrun/runner_test.go:28-42`) and `recordedForkResult` (`service/fork_redelivery_test.go:163-178`), which both pass it through `ValidateResult` (review F12); `fork_document_test.go:45-75` |
| `vision_sidecar/testdata/go_parse_result_metadata.json` (new): three results (outline only; all three writers; extracted only) | a lab-runtime test that runs `compute` with a stub build over the real capture and `serialize_result` | Python: the same test. Go: `validate_test.go` reads each with the real result reader and compares the decoded writes |

### 4.4 Merge golden (not a wire; the cross-boundary pin of D4)

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/metadata_writes_cases.json` (new): per case a stored record, the ranges' writes, and the fork's final record | `vision_sidecar/harness/gen_metadata_writes.py` (new), which applies the vendored `update_metadata_to`, `enforce_declared_keys` and `DocMetadataService._split_combined_values` in the fork's order. The probe of section 2.4 is its draft; the generator uses the vendored split, not a copy | Go: a test of the replay function compares its record with the stored one (keys, values and the order inside each list; not key order, which a Go map does not have). Python: a regeneration test compares the generator's output with the file |

The file also holds the value-model cases of D4 (review F3): the list `[{"a":1,"b":2},{"b":2,"a":1}]` (both kept),
`[{"a":1,"b":2},{"a":1,"b":2}]` (one kept), `[1, "1", 1.0, true]` (Python keeps `1`, `"1"` is the same key as `1`
and is dropped, `1.0` and `True` are kept: the keys are `1`, `1`, `1.0`, `True`), and enum membership of `1`
against `[1.0]`, `true` against `[1]` and `"1"` against `[1]`. The generator computes every expected value with
the vendored functions; none is written by hand.

### 4.5 Endpoint golden (not a wire; the cross-boundary pin of U10)

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/model_endpoint_cases.json` (new): per case a base, the scheme set, and the sidecar's outcome: `host` and `port`, or `refused` | `vision_sidecar/harness/gen_model_endpoint.py` (new), which calls `canonical_index._model_endpoint` in the lab runtime. It must run on the lab's Python (3.13.11): `urlsplit`'s bracket check differs between versions, and the host has 3.10. `refused` covers both a `BoundaryError("model_endpoint")` and the `ValueError` `urlsplit` raises | Go: `internal/visioncanonical/endpoint_test.go` runs `ModelEndpoint` over every case and compares host, port and `ok`. Python: a lab-runtime regeneration test compares the generator's output with the file |

Cases, at least: a plain http and https base with and without a port; the two bracket cases of the review; a
well-formed bracketed IPv6 host; userinfo with `@`; port `0`, an empty port, a port over 65535; a Kelvin-sign host
(`c596fb10c`'s case); a leading space and an embedded tab; a scheme outside the set; and the cases
`endpoint_test.go:39-59` holds today, which move into the file. The direction that matters is "Go accepts,
Python refuses": the Go test fails on it for any case.

### 4.6 Resolution golden (the cross-boundary pin of U11)

| File | Written by | Read by |
|---|---|---|
| `testdata/chat_resolution_cases.json`, `image2text_resolution_cases.json`, `image_default_resolution_cases.json` (existing) | `vision_sidecar/harness/gen_chat_resolution.py`, which runs the vendored resolver over in-memory tables and already stands in for `TenantService.get_joined_tenants_by_user_id` (`gen_chat_resolution.py:306-308`). Each file gains the cases of pins R1 to R4; the stand-in gains the `user_tenant` rows they need and applies the fork query's four conditions | Go: `TestImage2TextConfigMatchesTheFork`, `TestImageDefaultConfigMatchesTheFork` and the chat lane's test in `forkrun/chatmodel_test.go`, whose in-memory tables gain `user_tenant`. Python: the existing regeneration tests (`test_canonical_index_chat.py:769` for the chat file) |

The existing cases "by id, provider of another tenant" (`gen_chat_resolution.py:132`, `:163`, `:240`) stay as they
are: no membership row, so the fork's `LookupError`.

## 5. Units

Each unit has one job. A dependency is drawn only where a unit reads another's output.

```
U1 verdict wire ───────────────┐
U2 sidecar chat slot ──────────┼──> U5 Go wiring ──┐
U3 metadata writes (sidecar) ──┼──> U4 Go replay ──┼──> U8 oracle
U6 stub: all-of matching ──────┼───────────────────┘
U7 documents (describes U1 to U5 as built; no code dependency)
U7w web: the refusal code `tag_kb` (reads U1's refusal name only)
U9 TOC uses the effective id (only if the operator approves; independent of U2 to U8, reads U1)
U10 endpoint rule and slot bounds (shared by every lane) ──> U5 (its extras branch calls the slot check)
U11 joined-tenant rule in the shared resolver (independent; U5 calls the resolver unchanged)
```

- U5 reads U1 (the verdict keys), U2 (the request golden it writes is checked by U2's `read_request`) and U10
  (the slot check its new branch calls).
- U4 reads U3 (the result golden U3 writes is decoded by U4's reader).
- U10 and U11 change code that the TOC, image, enrichment, query and abstain lanes already use. Each has its own
  golden and its own pins, so each can be reviewed and reverted alone.
- **Parallel:** U1, U2, U3, U6, U10 and U11 have no dependency on each other. U2 and U3 both edit `canonical.py`
  and `canonical_bootstrap.py` (different functions); U5, U10 and U11 all edit `forkrun/chatmodel.go` (different
  functions). One implementer builds them in one worktree in the order U10, U11, U1, U2, U3, U4, U5, U6, U7, U7w,
  U8. U10 and U11 come first because they change shared behaviour that every later pin runs on.

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| **U1 verdict wire** | Carry `llm_extras` and `chat_llm_id` on both verdict wires; refuse only `tag_kb`. | The records plan and admit already receive. | `llm_extras()` and `chat_llm_id()` in `canonical.py`; the two keys (4.1); `extras_verdict_cases.json`. | A side that does not send or accept a key fails its strict check: `plan_result` or `admit_result` in Python, `ErrResult` or an ended worker in Go. Nothing is defaulted. A partial deploy fails every plan loudly (section 11). |
| **U2 sidecar chat slot** | Read the slot, check it against the task, and make the fork's lookup, construction and cache calls work from it. | The parse request (4.2), as hand-written fixtures in its own tests. | `read_chat_slot`; the guard `extras_inputs`; `install_extras_adapters` in `canonical_bootstrap.py` (5.1); the effective id in `build`; the endpoint admitted with `allow_endpoint`. | A slot defect is a `BoundaryError` with a named code before any parse work. A cloud request without its key file is `chat_model_key` before any work. A model the child cannot build is `chat_model_construction`. |
| **U3 metadata writes** | Record every metadata write with its writer, in order, on one capture. | The fork's three writers. | The two bindings; `document_metadata_writes` on the result (4.3); `go_parse_result_metadata.json`. | A second write by one writer is `metadata_conflict`; a wrong shape is `metadata_shape`; a foreign document is `metadata_scope`. Each ends the parse; no partial list is returned. |
| **U4 Go replay** | Apply the writes to the stored record with the fork's rule per writer. | The parse results' writes, in range order; the stored record. | `EnforceDeclaredKeys`; the replay function; `Output.MetadataWrites`; `foldMetadata` removed; `metadata_writes_cases.json`. | A read error aborts the replay and writes nothing. A write error is logged and the run's counts are still applied, as today (`doc_state.go:63-66`). A result whose writes fail the reader is `ErrResult` for that range. |
| **U5 Go wiring** | Ask for the chat model when the verdict says so, before any purge, and send the slot. | U1's verdict; `ChatConfig`. | `modelNeeds.extras` and `.chatLLMID`; `admittedModels.extrasChat`; `admitModels` and its four callers; `Request.ChatModelConfig` set in `canonicalRange`'s `build`; the run-only key check; `go_parse_request_extras.json` and both readers. | An unresolvable id, a refusal by name, a bad stub URL or a missing cloud key ends the run or the admission before the purge. A verdict of `false` sends `null`. |
| **U6 stub matching** | Let one scripted reply require several substrings. | `harness/chat_stub.py` script mode. | `contains` may be a list of non-empty strings, all of which must occur (10.2). | An invalid script is refused at `PUT /_run` (400), as today. A request no reply matches is a miss, as today. |
| **U7 documents** | Record the contract. | U1 to U5 as built. | `CANONICAL.md`, `ADMIT.md`, the rebase prompt's L21, the stale comments (section 11). | none (prose) |
| **U7w web** | Show the refusal that is left under its new code. | U1's refusal name `tag_kb`. | Every site of section 6, guard 2: the code type, the message map, the predicate narrowed to tag sets, the tag note, the locale texts; the auto-extras note and its 11 uses removed; the metadata control's note removed; three tests rewritten. | A missed site is a TypeScript error (the code is a union type, `run-refusals.ts:13`, and the removed component and helper are imports); the web tier's own Jest and `tsc` runs gate it. |
| **U10 endpoint rule** | Make admission refuse every slot the sidecar's reader refuses. | A resolved slot after `ChatEndpoint`. | `ModelEndpoint` refuses a bracket in the netloc; the slot check bounds `profile` and `runtime_model_name` at 512 characters; `model_endpoint_cases.json` (4.5). | A slot that fails either check ends the admission or the run before the purge, with the lane's existing error text. A case where Go accepts and the sidecar refuses fails the golden test; no such case is waived. |
| **U11 joined tenant** | Accept a model whose provider belongs to a tenant the caller has joined, as the fork does. | The model, provider and `user_tenant` rows. | The membership query in `byID`; the new golden cases (4.6). | A read error on the membership query is a store read error (not "foreign"), as every other read in `byID` (`chatmodel.go:251-254`). No membership row keeps today's `LookupError`. |
| **U8 oracle** | Compare a lab parse with the fork's on the same scripted replies (section 10). | U1 to U6 deployed in the lab; the fork-side oracle. | An evidence directory under `docs/develop/audits/p_parsers_20261202/oracle_t2/`. | A stub miss, a differing chunk, a differing metadata record or a differing request multiset fails the comparison. A partial run is kept as evidence and reported as failed. |
| **U9 TOC id** (optional) | Make the TOC use the effective id too. | U1's `chat_llm_id`. | `admitModels` resolves the TOC model by `chat_llm_id`; `_read_chat_config` compares `ref` with the effective id; index mode's context gets the overwrite. | As the TOC slot today: a mismatch is `chat_model_ref` before any work. |

### 5.1 U2 in detail: where each adapter goes

`main` (`canonical.py:594-601`) admits the chat slot's endpoint next to the image slot's, when a config is present.
`load_chunk_service` calls `install_extras_adapters(request)` after `install_figure_adapters`
(`canonical_bootstrap.py:559`). All four names are `cpp.py` module globals read at call time.

| Fork call | Adapter | Installed when |
|---|---|---|
| `resolve_model_config(tenant, CHAT, ctx.llm_id)` (`cpp.py:102`, `:144`, `:224`) | `cpp.resolve_model_config` becomes `canonical_index.chat_model_lookup(request)` (`canonical_index.py:643-659`), unchanged: it answers exactly (this tenant, `chat`, the slot's `ref`) with the config and the key, and denies every other call | config present |
| `LLMBundle(tenant, config, lang=...)` (`cpp.py:103`, `:145`, `:225`) | `cpp.LLMBundle` becomes a wrapper that builds the real bundle and turns an `Exception` into `SideEffectDenied("chat_model_construction")` (D9 layer 1) | config present |
| `TenantLLMService.model_instance`, `TenantLangfuseService.filter_by_tenant` | `install_model_construction`, **once per process** | config present for either slot |
| `get_llm_cache`, `set_llm_cache` (`cpp.py:106`, `:113`, ...) | `cpp.get_llm_cache` returns `None`; `cpp.set_llm_cache` returns `None` (D6) | config present |
| `DocMetadataService` (`cpp.py:279`, `:303-307`) | the capture's extras view (D4) | always, beside `chunk_builder`'s (`canonical_bootstrap.py:582`) |
| the socket connect of the chat client | `allow_endpoint(host, port)` from `api_base` (`_model_endpoint` with http and https) | config present |

- **`install_model_construction` is not idempotent.** It reads `model_instance.__func__.__wrapped__`
  (`canonical_index.py:536`); after one call the class holds the unwrapped function, which has no `__wrapped__`.
  A second call raises `AttributeError`. A document with figures and extras carries both slots (all five census
  documents do), so `install_figure_adapters` (`canonical_bootstrap.py:474`) and the new installer must share one
  call. Read, not executed; pin A4 executes it.
- `cpp` joins the origin check's module list (`canonical_bootstrap.py:577-580`).
- Without a config nothing in `cpp` is replaced except the metadata binding. The guard guarantees that such a
  task runs no extra, so the unpatched names are never called.

**Every other reader of a replaced name.** A module attribute is seen by every function of `cpp.py`.

| Replaced name | Other readers in `cpp.py` | In reach? |
|---|---|---|
| `resolve_model_config`, `LLMBundle` | `apply_tags` (`:334-335`); `run_document_structure_compile` (`:1146`); the RAPTOR helpers below `:597` | No. `tag_kb` is refused (D2); `structure_compile` and `raptor` are refused (`canonical_plan.py:412`, `:418`); and parse mode calls only `build_chunks`, which calls none of the post-chunking functions (`cs.py:140-227`) |
| `get_llm_cache`, `set_llm_cache` | `apply_tags` (`:347`, `:366`) | No, as above |
| `DocMetadataService` | none beyond `:279` and `:303-307` (`grep`, section 2.4) | — |

## 6. The changed guards and every producer they reach

**Guard 1, parse side (`read_chat_slot`, code `extras_inputs`).** With `e = llm_extras(task.parser_config,
task.kb_parser_config)`:
- `e.tags` is refused first, `unsupported_model_capability`, with or without a config;
- `(e.keywords or e.questions or e.metadata)` must equal "a config is present";
- a config's `ref` must equal `chat_llm_id(task.parser_config, task.llm_id)`.

So a task that runs an extra always arrives with Go's model, and a task that runs none never carries one. This
replaces the blanket refusal at `canonical.py:189-190`.

The guard can fail a parse, so every producer of a parse request is listed. `grep` for the schema literal, for
`load_chunk_service`, for `read_request` and for `bytes_b64` in `vision_sidecar/harness` found these (T1 section 6
is the base list; lines re-verified):

| Producer | Reach | In scope? |
|---|---|---|
| `Runner.canonicalRange` (`runner.go:546`), the only non-test producer; its `build` closure also rebuilds the request after an admission release (`runner.go:548-557`) | all lab parses | **In scope (U5).** The slot is set inside `build` |
| The four `admitModels` callers (`runner.go:374`, `admit.go:332`, `enrich.go:134`, `visualgraph.go:115`) | they produce the model decision, not the request | `run` and `admitResources`: in scope. `PrepareEnrich` and `VisualGraphInput` pass `extras: false` |
| `validate_test.go` `testRequest()` and its users | Go `ValidateRequest`; the manual round trip also reaches `read_request` | **In scope.** It marshals the struct, so it gains `null`; its task has no extras |
| `test_canonical.py` `read` helper (`:86-87`) and its fixture | `read_request` | **In scope (U2).** The fixture gains the key; the guard pins live here. `test_llm_extras_follow_the_forks_gates` (`:132-187`) is rewritten |
| `test_canonical.py:1125`, `:1173`; `test_canonical_index_language.py:318`; `test_canonical_figure.py:233` | call `load_chunk_service` with their own request dict | **In scope (U2).** Each dict gains the key; `install_extras_adapters` reads it |
| `EPUB_PARSE` (a script string in `test_canonical.py`, imported by `test_canonical_index_vision.py`) and the `canonical_main` failure-document tests | build a parse request and read it | **In scope (U2).** Each gains `null` |
| `test_canonical_index_vision.py:219-221` | a padded `fork-canonical.v2` body, expected to fail the envelope or the size cap | Check only: it must keep failing with the same codes |
| `testdata/go_parse_request_image.json` | read by `figure_test.go:404` and `test_canonical.py:1091` | **In scope (U5).** Regenerated with `null` |
| Go fakes that decode a parse request (`runner_test.go:95` validates strictly; the others decode their own structs) | readers | Covered by U5 |
| `vision_sidecar/harness/` | no file there holds `bytes_b64` | Excluded |
| `harness/oracle_run.py` | runs the fork's `TaskHandler`; never calls `read_request` | Excluded |

**Guard 2, plan side.** `admission()` appends `tag_kb` where it appended `llm_extras`. Producers of the old name,
by `grep` over Python, Go, the web tree and the live documents:

| Site | In scope? |
|---|---|
| `test_canonical_plan.py:528-572`, `:727`, `:747`; `test_canonical_admit.py:187` | **In scope (U1).** Rewritten to pin the verdict and `tag_kb` |
| Web, `grep -rn "llm_extras\|refusesLlmExtras\|AutoExtrasNote\|auto-extras-note" web/src` (re-run for round 1; 21 files). Paths below are under `web/src/pages/dataset/setting/fork-profile/` unless they start with `web/` | **In scope (U7w)**, each as stated: |
| `run-refusals.ts:13` (the code union), `:53-56` (`refusesLlmExtras` and its comment) | The code becomes `tag_kb`. The predicate is narrowed to tag sets and renamed; its keyword, question and metadata branches are removed |
| `components/run-refusal-note.tsx:10` (the message map) | The entry's key and message key are renamed |
| `components/tag-item.tsx:18`, `:127-128` | `code="tag_kb"` with the narrowed predicate. This note stays: tag sets are still refused |
| `components/auto-extras-note.tsx` (whole file) | Removed: keywords and questions are no longer refused |
| the 10 parser panels that render it: `configuration/naive.tsx:32`, `:82`; `picture.tsx:13`, `:29`; `paper.tsx:13`, `:34`; `audio.tsx:8`, `:22`; `presentation.tsx:13`, `:34`; `one.tsx:10`, `:28`; `laws.tsx:13`, `:34`; `manual.tsx:13`, `:34`; `book.tsx:13`, `:34`; `email.tsx:8`, `:22` | Import and element removed |
| `web/src/pages/dataset/dataset/fork-profile/chunk-method-dialog/index.tsx:60`, `:490` | Import and element removed |
| `configuration/common-item.tsx:53`, `:1818-1825` (the metadata control) | **New behaviour:** the note under the auto-metadata field is removed. Metadata extraction is admitted, so the control shows no refusal |
| `web/src/locales/en.ts:833-834`, `:842`; `zh.ts:1114`, `:1120` | The first text (keywords, questions, metadata and tag sets refused) is removed with its key; the tag text names `tag_kb` |
| `__tests__/save-body.test.tsx:115` | The test id `ds-settings-run-refusal-llm_extras` becomes the `tag_kb` one, or the assertion goes with the removed note; the implementer reads which note the test renders |
| `__tests__/run-refusals.test.ts:3`, `:41-70` | Rewritten: keywords, questions and metadata are not refused; tag sets are |
| `web/src/pages/dataset/dataset/fork-profile/__tests__/document-dialogs.test.tsx:318-322` | The test "auto keywords: llm_extras" is rewritten to assert that no refusal note is shown |
| `vision_sidecar/CANONICAL.md:347` | **In scope (U7)** |
| `docs/develop/go_lab_rebase_prompt.md`, `docs/develop/go_migration_execution.md` | **In scope (U7)** where they state the current refusal; dated audit files under `docs/develop/audits/` are history and stay |
| Go | no file names `llm_extras` or `unsupported_model_capability` |

**Guard 3, the capture.** `metadata_conflict` narrows from "a second write" to "a second write by the same
writer". Its writers: `extract_outline` (once per `build_chunks`, `cs.py:192`), `generate_metadata` (once,
`cs.py:212`), `apply_built_in_metadata` (once, `cs.py:213`). Each is in scope (U3). No other code reaches the two
bindings (section 5.1).

**Guard 4, Go.** `admitModels` fails when the verdict asks for the extras and the id does not resolve. Its
producers are the two callers that set `extras` (`run`, `admitResources`). Both take the id from the verdict of the
same request.

**Guard 5, the endpoint rule (U10).** `ModelEndpoint` refuses a base with `[` or `]` in its netloc. The slot check
refuses a `profile` or `runtime_model_name` over 512 characters. Both can fail an admission that passes today, so
every caller is listed (`codegraph callers`, section 1):

| Caller | Lane | What reaches it | In scope? |
|---|---|---|---|
| `ChatEndpoint` from `admitModels` (`runner.go:747`), then `slotBase` (`:750`) | TOC chat slot | cloud: the tenant's `base_url`; stub: the operator's stub URL. `profile` and the runtime name: tenant data in both modes | **In scope.** Bracket rule and both bounds |
| `ChatEndpoint` from `admitModels` (`runner.go:770`), then `slotBase` (`:773`) | T1's image slot | the same | **In scope.** The same |
| the new extras branch of `admitModels` | extras chat slot | the same | **In scope (U5 calls U10's check)** |
| `ChatEndpoint` from `PrepareEnrich` (`enrich.go:156`), then `slotBase` (`:159`) | enrichment lane | the same | **In scope.** The same. A base or name that now fails is a setup failure of the lane; the implementer checks `enrichmentRulesVersion` (`enrich_failure.go:130-144`) |
| `ChatEndpoint` from abstain `resolveModel` (`forkeval/abstain/command.go:405`) | abstain lane | the same base rule; it applies no `slotBase`, because its reader has no identifier bound (`chatmodel.go:477-481`) | **In scope for the bracket rule** (its sidecar reader calls the same `_model_endpoint`, `canonical_abstain.py:85`). The 512 bounds are added only if its reader has them; the implementer reads `visioncanonical/abstain.go:280-297` and says so |
| `buildConfig` (`forkquery/route/models.go:159`), `EndpointAllowed` (`forkquery/route/route.go:910`) | the query worker's embedding, vision and rerank endpoints (`http` only) | the model rows' `base_url` | **In scope for the bracket rule**: the query worker's sidecar reader is the same function (`canonical_query.py:204`) |
| `visualgraph.go:115` (`admitModels` without `toc`, `figures` or `extras`) | none | never reaches `ChatEndpoint` | Excluded, with that reach evidence |

The sidecar's `_model_endpoint` is not changed. Its callers (`grep`): `canonical_index.py:129`, `:159`, `:706`,
`:727`, `:1005-1011`; `canonical_enrich.py:249`, `:1058`; `canonical_abstain.py:85`, `:402`;
`canonical_answer.py:218`; `canonical_query.py:204`; `canonical_vg.py:101`, `:493`. Every one already refuses or
raises on the inputs Go newly refuses, so no request Go sends today changes its outcome in the sidecar.

Not followed up: `urlsplit`'s `ValueError` leaves the sidecar as `runtime_failure`, not as `model_endpoint`. After
U10 no Go-built request can carry such a base, so the code is unreachable from Go. Turning it into the boundary
code would be a one-line change in a function every mode shares; it is not part of the ruling.

**Guard 6, the resolver (U11).** `byID` accepts more than today; it refuses nothing new. A wider acceptance cannot
fail a write, but it changes which model three lanes resolve:

| Caller | Lane | Change |
|---|---|---|
| `ChatConfig` (`chatmodel.go:104`) | TOC, and the extras | a bare `tenant_model` id whose provider is a joined tenant's now resolves; before, `ErrChatForeignProvider` refused the document |
| `imageByID` (`chatmodel.go:153`) | T1's image default, id step and name-as-id step | such an id now resolves by id; before, the fork's `LookupError` sent it on to the name step or to "unresolvable" (figure descriptions skipped) |
| `Image2TextConfig` (`chatmodel.go:187`) | enrichment lane | such an id now resolves; before, the lane was refused |

`forkquery/route/models.go:195` has its own `byID`; it is a different resolver and is not changed. Whether it has
the same gap was not examined.

## 7. The four error layers

| Layer | Fork behaviour | Lab behaviour in T2 | Followed or deviated |
|---|---|---|---|
| 1. The model cannot be resolved or built (`cpp.py:102-103`, `:144-145`, `:224-225`) | The exception leaves `build_chunks`; the task fails (section 2.5) | **Unresolvable:** Go refuses at admission, before any purge, with the resolver's text. **Resolved but not buildable in the child:** the document fails with `chat_model_construction` | Followed in outcome (the document is not parsed). Deviated in time for the first case: earlier, and nothing is purged. Recorded |
| 2. A provider error on one chunk | The client retries (5 retries by default), then returns error text. Keywords and questions: that chunk gets no field. Metadata: the error text is parsed like an answer (section 2.5). With no JSON in it, the chunk contributes nothing. With a JSON body, the body's keys are refused under a closed schema and **written to the document's metadata under an open one**. The document succeeds in every case | The same code runs unchanged, with the same bounds (the cleared environment gives the defaults, section 2.5). The lab writes what the fork writes, the error body included | Followed (lead ruling on review F2). This is fork behaviour, not a lab deviation |
| 3. An empty or unparseable reply | Keywords, questions: an empty reply leaves the chunk without the field; any other text is split and stored (`cpp.py:114-116`, `:156-158`). Metadata: an answer that is no JSON object is reported as unreadable and skipped; `{}` adds nothing (`mu.py:559-570`) | The same | Followed |
| 4. A `BaseException` in a chunk task (lab only: a denial from the audit hook or from an adapter) | Does not exist in production | The denial leaves the gather, `build_chunks` and `compute`; `main` reports its code; the loop cancels the other tasks when it closes (section 2.5) | New, lab only. No mechanism is added |

Notes per layer:

- **Layer 1.** Unlike T1 there is no "unresolvable, skip" outcome: the fork has no handler here. Go therefore needs
  no unresolvable flag on the wire. `ChatConfig`'s errors (no row, disabled, wrong capability, a payload key, a
  store read error) all end the admission, as they do for a TOC (`runner.go:740-743`). On the API admission path a
  store read error becomes the request's refusal reason (`admit.go:332-338`); that is register entry RC-388,
  unchanged.
- **Layer 1, legacy rows.** The fork's last step reads the legacy `tenant_llm` table; Go refuses a bare id with no
  `tenant_model` row as `ErrChatLegacyModel` (`chatmodel.go:98-100`). Assumption A1 of T1 (no legacy rows in the
  lab) carries over.
- **Layer 2 is silent in the fork and stays silent.** A document whose every keyword call fails ends DONE with no
  keywords. The lab's `progress` ignores the fork's non-negative messages (`canonical.py:399-405`). T2 adds no
  report; open question 3 asks whether one is wanted.
- **Layer 2, metadata: the contract.** The `extracted` write carries whatever the fork's `enforce_metadata_schema`
  permits, and the lab adds no filter. So under an open schema a provider's error body can become document
  metadata (for the stub's 500: the key `error` with `message` and `type`). Go's replay applies it like any
  other structured value. The fork does this in production today; the lead decides whether it is a register
  entry. A lab-side filter would be a parity deviation and is not designed here.
- **Layer 2 duration: a recorded deviation (X6, review F11).** A failing endpoint costs up to 6 attempts per
  chunk with back-off (2 s doubling, at most 60 s, `chat_model.py:592`) and up to 600 s per attempt.
  - Fork: `build_chunks` carries `@timeout(60 * 80, 1)` (`cs.py:139`), but the async wrapper applies the bound only
    when `ENABLE_TIMEOUT_ASSERTION` is set (`connection_utils.py:64-72`), and production does not set it (T1
    section 2; the review re-read the container's environment). A slow endpoint therefore ends DONE in the fork,
    however long it takes.
  - Lab: the child's alarm at 80 minutes raises `deadline` (`canonical_bootstrap.py:327-330`), and Go kills the
    child at 81 (T1 section 2). The same range fails.
  - The budget is T1's and is not changed. T2 adds a new producer of long parses: one call per chunk and extra.
    So "followed" holds for the outcome of each call, not for a range whose calls together pass 80 minutes.
- **Layer 4 and the hang question.** T1's hang came from a thread blocked on an empty queue
  (`connection_utils.py:37-55`). The extras use no thread and no queue: `build_chunks` is a coroutine, so the
  decorator's async wrapper applies (`connection_utils.py:64-72`), and the model client is the async one
  (`chat_model.py:578`, `:1363`). The claim "no hang" is read, not executed; pin L4 executes it under a hard kill.
  If L4 shows a hang, T2 gains a mechanism and this section is revised before the build goes on.
- **The async client is new to parse mode.** T1's image client is the synchronous one, run in worker threads. The
  extras use `AsyncOpenAI` on the event loop. The audit hook already has a rule for asyncio's transport
  (`canonical_bootstrap.py:187-193`), written for another mode. Pin A3 is the first execution of an async model
  call under parse-mode isolation; it runs before any other U2 pin is trusted.
- **An ordinary `Exception` in a chunk task** (not a provider error): the fork cancels the sibling tasks and
  re-raises (`cpp.py:124-129`); the task fails. The lab reports `runtime_failure:<class>:<module>`
  (`canonical.py:476-502`). Followed.

## 8. Recorded deviations

| # | Deviation | Decision | Reach | Re-check trigger |
|---|---|---|---|---|
| X1 | No LLM cache for the extras | D6 | every extras document; changes cost and repeat answers, not a cold run's output | T3's cost review, or an oracle that needs a warm cache |
| X2 | An unresolvable chat id is refused at admission, where the fork fails the task during the parse | D9 layer 1 | a document whose effective id has no usable row | none; the outcome is the same and earlier |
| X3 | Metadata writes are applied once, after the last range, in range order | D4 | documents that extract metadata (0 in production today) or have an outline | a metadata edit through the API during a run becomes a supported workflow |
| X4 | `tag_kb` refused | D2 | 0 datasets | a dataset sets `tag_kb_ids` |
| X5 | The request's `user` field is never sent (review F9). The fork's LiteLLM chat path adds `user` from `current_llm_user()` when the caller set none (`chat_model.py:3305-3313`); the executor fills it from the task's Redis-only `user_id` (`task_executor.py:428-431`, `:3566`; `task_service.py:841-849`, the review's reading, not re-opened). The lab's task carries no such value | none in T2: the TOC lane has the same deviation today | every chat call through a LiteLLM-served provider, which includes the OpenRouter default of four of the five census documents. The stub cannot observe it: the oracle's fork side reads the task without a `user_id` too, so equal digests hide it | T3 decides (cloud mode): carry the value on the wire with a golden, or accept. The lead registers it |
| X6 | A range whose extras calls together pass 80 minutes fails with `deadline`; the fork has no effective bound in production (review F11) | section 7, layer 2 | an extras document on a slow or failing endpoint. In stub mode: none | T3's first cloud run of a large extras document (`16384fe6` is 170 MB), or a decision to set the fork's variable in production |

Not a deviation of T2, but reported: the TOC model id (open question 1).

Closed by T2, where T1 recorded gaps: the joined-tenant provider (T1 D2's "named gap", U11) and the endpoint
mismatch T1 D8 handed to T3 (U10).

Fork behaviour that the lab follows and that may surprise: a provider's error body written as metadata under an
open schema (section 7, layer 2).

## 9. Pin table

Input shapes against code paths, one pin per cell. Go unit pins run with
`bash build.sh --test ./internal/visioncanonical/... ./internal/ingestion/forkrun/... ./internal/ingestion/service/...`;
U10 and U11 add `./internal/forkquery/route/...` and `./internal/forkeval/abstain/...`, whose callers they reach.
"host" and "lab" are the two Python tiers of `vision_sidecar/README.md`, named files only, one module per process
in the lab runtime. A new lab module `test_canonical_extras.py` joins the README's module list. Each pin names
the mutant that must fail it; a pin that survives its mutant is not done.

### 9.1 Verdict (U1): document config × tenant id

| Pin | Input | Path | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|---|
| V1 | `auto_keywords: 3`, no document `llm_id` | `llm_extras`, `plan`, `judge` | `llm_extras: true`, `chat_llm_id` the tenant's; `refused` empty | lab, `test_canonical_plan.py`, `test_canonical_admit.py` | re-append the refusal in `admission`; return `False` |
| V2 | `auto_questions: 2` only | same | `true` | lab, same | drop the questions gate |
| V3 | `enable_metadata` true with `metadata` fields; with `built_in_metadata` only | same | `true` in both | lab, same | test only `metadata` |
| V3b | `enable_metadata` true, no fields (document `2522c93e`'s shape); a schema with the toggle off | same | `false` in both | lab, same | drop the `and (metadata or built_in_metadata)` clause; drop the toggle |
| V3c | fields set; the document's toggle true and the dataset's `enable_metadata` false; document true and the dataset without the key; document false and the dataset true | same | `false`; `true`; `false` (the dataset's value overrides a true document value, `canonical.py:226-235`) | lab, same | read only the document's toggle (the first cell turns `true`); let the dataset's `true` override a document `false` (the third turns `true`) |
| V4 | document `llm_id` set | `chat_llm_id` | the document's id | lab, same | always return the tenant's id |
| V5 | document `llm_id` `""`, `null`, `0`, `[]`, `{}`; a string of spaces | `chat_llm_id` | the tenant's id for the first five; the spaces as they are | lab, same | test `is not None` (fails `""`, `0`, `[]`, `{}`); test `isinstance(str)` only (fails `[]`, `{}`: they would be "unusable" where the fork falls through); strip |
| V6 | document `llm_id` a non-empty list, a non-empty dict, the number `7`, `true`; each with and without extras | `admission`, verdict | with extras: `refused` holds `chat_llm_id`, the key is `""`; without: not refused, the key is `""` | lab, same | `str()` the value (the key becomes `"7"`); refuse always |
| V6b | a document `llm_id` of exactly 512 characters, with extras | same | the key is the 512 characters; not refused | lab, same | bound at `>= 512` |
| V6c | 513 characters, with extras | same | the key is `""`; `refused` holds `chat_llm_id`; `check_verdict` and `serialize_plan_result` pass | lab, same | emit the long string (the strict check then raises `admit_result` or `plan_result`) |
| V6d | 513 characters, no extras; and an admit frame of three documents whose second has it | verdict; `Worker.handle` | the key is `""`, nothing refused; the frame returns three verdicts, the first and third unchanged | lab, `test_canonical_admit.py` | raise in `chat_llm_id` or in `check_verdict` for the long id (the frame then ends) |
| V7 | `tag_kb_ids` set, alone and beside `auto_keywords` | `admission`, verdict | `refused == ["tag_kb"]` in both; `llm_extras` `false` alone, `true` beside keywords | lab, same | keep the name `llm_extras`; count tags in `needs_chat` |
| V8 | a record outside the boundary | `not_judged`, `check_verdict` | `invalid` set, `false` and `""`; `true` or a non-empty id beside `invalid` is `admit_result` | lab, `test_canonical_admit.py` | drop either key from the invalid rule |
| V9 | plan result and verdict JSON without a key, with `null`, with a wrong type; a `chat_llm_id` of 513 characters | `planEnvelope`, `validatePlanResult`, `checkVerdict` | `ErrResult` / "verdict keys" / "verdict types" | unit, `plan_test.go`, `admit_test.go` | drop a key from `verdictKeys` or from the non-null list; drop the length check |
| V9b | a valid plan result with all 14 keys and a valid verdict with all 9; the 12-key result and the 7-key verdict of today | same | the first two are accepted and decode both values; the last two are `ErrResult` / "verdict keys" | unit, same | keep `len(m) != 12` (the valid 14-key result is then refused, which only this cell shows) |
| V10 | `extras_verdict_cases.json` (V1 to V7 as cases) | both sides | Python recomputes equal; Go validates and decodes the same values | lab + unit | change a key's spelling on one side |

### 9.2 Parse guard and slot (U2): task shape × slot

| Pin | Input | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|
| G1 | extras task (each of the three gates in turn), config with the effective `ref` | accepted | host, `test_canonical.py` | drop one gate from `needs_chat` (the metadata-only case then fails as `extras_inputs`) |
| G2 | extras task, `null` | `extras_inputs` | host, same | drop the guard |
| G3 | task without extras, a config | `extras_inputs` | host, same | make the guard one-sided |
| G4 | document `llm_id` set, config `ref` the tenant's id | `chat_model_ref` | host, same | compare `ref` with `task.llm_id` |
| G5 | `tag_kb_ids` on the task, with and without a config | `unsupported_model_capability` | host, same | remove the tag check |
| G5b | `tag_kb_ids` and `auto_keywords` on the task, with a valid slot whose `ref` is the effective id | `unsupported_model_capability` (the slot guard alone would accept this request) | host, same | remove the tag check; check tags after the slot guard returns |
| G6 | a config with `api_key`, `api_key_payload`, `id`; `model_type` not `chat`; a bad `mode`; `max_tokens` `null` | the chat slot's codes (`chat_model_credential`, `chat_model_payload`, `chat_model_id`, `chat_model_type`, `chat_model_mode`, `chat_model_config`) | host, same | skip the shared field check in `read_chat_slot` |
| S1 | each request of `go_parse_request_extras.json` | `read_request` admits it and yields the stored slot state | host, same | change a key's spelling in Go |
| S2 | the same file | Go: byte-equal regeneration; `ValidateRequest` admits each | unit, `extras_test.go` | drop the key from `requestEnvelope` |
| S3 | a request with `chat_model_config` missing, or with an unknown nested key | `ErrRequest` | unit, `validate_test.go` | decode without the raw-key check |
| S4 | the index request tests of `test_canonical_index_chat.py` and `go_toc_index_request.json` | unchanged results after the field check moved | lab, existing files | let the index reader call the extras guard |
| S5 | stub mode, a key file present | the placeholder is sent; the file is not opened | lab, `test_canonical_extras.py` | read the key in stub mode |
| S6 | cloud mode, no key file or an empty one | `chat_model_key` before `load_chunk_service` | host, `test_canonical.py` | fall back to the placeholder |

### 9.3 Adapters and the effective id (U2)

| Pin | Input | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|
| A1 | the fork's call `(tenant, CHAT, ref)`; another tenant, type or ref | the config with the key and `model_type: "chat"`; a denial otherwise | lab, `test_canonical_extras.py` | answer every ref |
| A2 | a config whose factory has no chat class | the parse ends with `chat_model_construction` | lab, same | remove the wrapper (the code becomes `runtime_failure:AssertionError:...`) |
| A3 | a keywords parse against a local stub; the same with the endpoint not admitted | the first completes; the second ends with `side_effect_denied` | lab, same | admit no endpoint; admit any |
| A4 | a task with figures and extras (both slots) | `load_chunk_service` returns; both models build | lab, same | call `install_model_construction` from both installers |
| A5 | `cpp` loaded from outside the vendor tree (a stand-in module) | `executor_origin` | lab, same | leave `cpp` out of the origin list |
| B1 | document `llm_id` set; the stub records the request's `model` | the request names the document-level model; the request's task and `TenantRow.llm_id` still hold the tenant's id | lab, same | drop the overwrite in `build` (the lookup then denies `chat_model_ref`) |
| C1 | a keywords parse with no Redis reachable | completes; no `side_effect_denied` | lab, same | leave `cpp.get_llm_cache` unpatched |
| C2 | two chunks with identical text in one range | two stub requests with equal hashes | lab, same | memoise in the adapter |
| E1 | four chunks, replies scripted per chunk and per extra | each chunk holds its own `important_kwd`, `important_tks`, `question_kwd`, `question_tks` | lab, same | (script mutation) swap two replies: the assertion must fail |

### 9.4 Metadata (U3, U4): writer × stored base × ranges

| Pin | Input | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|
| M1 | the outline writer alone | one write, `outline`, `meta == {"outline": [...]}` | host, `test_canonical.py` | record through the extras view |
| M2 | `merge_extracted_metadata(doc, fresh, schema)` | one write, `extracted`, with `meta` and `schema`; returns `True` | host, same | leave the method out (the call denies) |
| M3 | all three writers in fork order | three writes in the order outline, extracted, built_in | lab, `test_canonical_extras.py` (the fork's real `build_chunks` with a stub model) | bind `cpp.DocMetadataService` to the real service |
| M4 | the same writer twice | `metadata_conflict` | host, `test_canonical.py` | append without the check |
| M5 | a foreign document id; a non-dict `meta`; a non-dict `schema`; any other service method | `metadata_scope`; `metadata_shape`; `metadata_shape`; a denial | host, same | drop a check |
| M6 | result JSON: not an array; empty; 4 elements; a repeated writer; `built_in` before `outline`; `schema` on `outline`; no `schema` on `extracted`; an unknown key; the old key `document_metadata` | `ErrResult` for each | unit, `validate_test.go` | accept any array; keep reading the old key |
| M7 | `metadata_writes_cases.json`: the ten cases of section 2.4 | Go's replay equals the fork's record: the same keys, the same values, the same order inside every list. Key order is not compared (a Go map has none) | unit, `forkrun` (or `service`) test | apply `extracted` with the outline rule; drop the split between writes; skip the enum check; replay ranges in reverse |
| M8 | no writes; a store read error | no `SetDocumentMetadata` call in both; the read error is logged | unit, `service` test with the existing stub (`doc_state_test.go:41-65`) | write on a read error; write an unchanged record |
| M9 | a fork run with `built_in_metadata` configured | the stored `update_time` is the write's value; `applyBuiltInMetadata` is not called | unit, `fork_document_test.go` | set `AutoMetadataEnabled` in `forkPipelineResult` |
| M10 | enum membership over the decoded forms: a stored `json.Number` `1` against enum `[1.0]`; stored `true` against `[1]`; stored `"1"` against `[1]`; a stored list `[1, "x", 2.0]` against `[1.0, 2]`; a stored object against an enum holding an equal object with the other key order | kept; kept; dropped; `[1, 2.0]` kept with its spellings; kept (Python's `==`) | unit, with cases in the merge golden (4.4) | compare with Go's `==`; pass `json.Number` or `map[string]any` to `pyvalue.Equal` unconverted (everything is then dropped); convert the stored value itself (the spelling `2.0` is lost) |
| M13 | the dedupe key, on the replay's output: a write whose `meta` holds `[{"a":1,"b":2},{"b":2,"a":1}]`; one holding `[{"a":1,"b":2},{"a":1,"b":2}]`; one holding `[1, "1", 1.0, true]` | both items kept, in order; one item; `[1, 1.0, true]` (the keys are `1`, `1`, `1.0`, `True`) | unit, with cases in the merge golden (4.4) | render dicts with sorted keys, or call `SplitCombinedMetadataValues` in the replay (the first case collapses to one item); decode `meta` into `map[string]any` (the same); dedupe with Go equality (`1` and `"1"` both stay) |
| M11 | a write whose `meta` holds `1.0` and a large integer | the stored record keeps both spellings | unit, same | decode without `UseNumber` |
| M12 | `go_parse_result_metadata.json`; the re-recorded outline result golden | Python writes them byte-equal; Go reads each and decodes the stored writes. The outline golden passes `ValidateResult` in both of its readers, `recordedDocling` (`forkrun/runner_test.go:28-42`) and `recordedForkResult` (`service/fork_redelivery_test.go:163-178`), and the tests built on them still pass | lab + unit | change the key's spelling on one side; leave the golden with the old key (both readers then fail `ErrResult`) |

### 9.5 Error layers (U2, U5)

| Pin | Layer | Input | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|---|
| L1a | 1 | verdict `llm_extras: true`; the id has no row; is disabled; lacks the chat capability | `admitModels` returns the error; the run has purged nothing; the admission reports it as the refusal reason | unit, `extras_test.go` | resolve after the purge; send `null` and go on |
| L1b | 1 | as A2 | `chat_model_construction` | lab | as A2 |
| L2a | 2 | keywords; the stub answers 500 for one chunk, always (`LLM_MAX_RETRIES=1`, `LLM_BASE_DELAY=0.01` set in the test process, as `test_canonical_index_toc.py:171-208` does) | that chunk has no `important_kwd`; the others have theirs; the parse succeeds; the stub saw 2 requests for it | lab, `test_canonical_extras.py` | (script mutation) fail a different chunk |
| L2b | 2 | metadata, **closed schema** (a metadata list); the stub answers 500 with its JSON body (`chat_stub.py:477`) for every chunk | no `extracted` write (the body's key `error` is undeclared and refused); the `built_in` write is present; the parse succeeds | lab, same | record an `extracted` write with an empty `meta`; open the schema in an adapter |
| L2c | 2 | metadata, **open schema** (a JSON schema object without `additionalProperties: false`); the same 500 for every chunk | one `extracted` write whose `meta` equals what the vendored `enforce_metadata_schema` returns for the client's actual error text, computed in the test; it is asserted non-empty and to hold the key `error`. The parse succeeds | lab, same | drop an `**ERROR**` answer in a lab adapter or in the capture (the write disappears); drop structured values from `meta` |
| L2d | 2 | metadata, open schema; the provider error has no JSON body (the test's own server closes the connection) | no `extracted` write; the parse succeeds | lab, same | record an `extracted` write with an empty `meta` |
| L3a | 3 | keywords reply `""`; questions reply `""` | no field on that chunk | lab, same | store an empty list |
| L3b | 3 | metadata reply `not json`; reply `{}`; reply with an undeclared key and an enum violation | no contribution from the first two; the third keeps only permitted values | lab, same | make the replacement of `cpp.get_llm_cache` return a fixed JSON object (every chunk then contributes it, and the first two cells fail); make the capture record `fresh` after a filter of its own (the third cell's `meta` changes) |
| L4 | 4 | one chunk task meets a denial while a sibling is pending: a small HTTP server the test itself starts (`chat_stub.py` has no such action) answers one request with a redirect to a host that is not admitted and holds a second request open without answering | the child exits non-zero within 60 s, run as a subprocess under a hard kill. The server saw the second request arrive before the redirect was sent (a sibling was pending) and sees its connection closed. The expected code is `side_effect_denied` (INFERRED: if the async client's connect wraps the denial in an exception group, `failure_code` names the group instead; the pin then records that code and the unit decides whether `failure_code` unwraps it). The review's direct probe of the keyword coroutine saw the denial propagate and the sibling cancelled | lab, same | catch `SideEffectDenied` in `compute` and return the chunks (the child exits zero); turn the denial into an `Exception` in a lab adapter (the fork's handler then re-raises it as a `runtime_failure`); answer the redirect before the sibling arrives (the "pending" assertion fails, which shows the pin checks it) |
| L5 | — | a chunk task raises an ordinary `Exception` (a stand-in `rag_tokenizer.tokenize`) | `runtime_failure:<class>:<module>`; no stub request arrives after the failure is reported | lab, same | swallow the exception in an adapter |

### 9.6 Go wiring (U5): verdict × mode × caller

| Pin | Input | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|
| W1 | verdict `true`, `chat_llm_id` different from the tenant's `llm_id` | `ChatConfig` is called with the verdict's id; the slot's `ref` is that id | unit, `extras_test.go` | pass `in.Defaults.LLMID` |
| W2 | verdict `false` | no extras resolution; the request carries `null` | unit, same | resolve always |
| W3 | the resolver returns another `ref` or a non-chat type | an error before the purge | unit, same | drop the check |
| W4 | stub mode; cloud mode; a padded or over-long base; cloud mode with the base `http://a[@h:80/v1`; a `profile` of 513 characters; a `runtime_model_name` of 513 | the stub URL; the resolved base; the slot check's error for each of the last four, before the purge | unit, same | skip `ChatEndpoint` or the slot check on this branch |
| W5 | a parse request rebuilt after an admission release | it carries the slot (as `TestFigureRebuiltRequestCarriesTheSlot`, `figure_test.go:317`) | unit, same | set the slot outside `build` |
| W6 | cloud mode with and without the key file; stub mode | the run fails before the purge without it; stub mode never checks | unit, same | check only `plan.TOC` |
| W7 | `PrepareEnrich`, `VisualGraphInput` | they never resolve the extras model (as `figure_test.go:335` pins for the image) | unit, same | set `extras` from a stale verdict |
| W9 | a parse result whose chunks carry `important_kwd`, `important_tks`, `question_kwd`, `question_tks` | the result reader admits it; the index request built from it passes `read_index_request`; the gateway's `checkUpsert` admits a canonical point with the four payload keys | unit, `validate_test.go` and `forkindex` gateway test; host, `test_canonical_index.py` | add a payload key allow-list to any of the three readers |
| W8 | a TOC and extras with different ids on one document | the index request's slot holds the tenant's id, the parse request's slot the effective id (U9 changes the first) | unit, same | share one resolved config between the two slots |

### 9.7 Endpoint rule and slot bounds (U10): base shape × lane

| Pin | Input | Expected | Tier, file | Mutant that must fail it |
|---|---|---|---|---|
| EP1 | every case of `model_endpoint_cases.json` | Go's `ModelEndpoint` returns the stored host and port, or `ok == false` where the file says `refused` | unit, `visioncanonical/endpoint_test.go` | remove the bracket check (the two bracket cases then return a host) |
| EP2 | the same file | the generator's output equals the file: the sidecar's `_model_endpoint` on the lab's Python | lab, a regeneration test | change one stored outcome by hand |
| EP3 | `http://a[@h:80/v1`, `http://u]@h/`, `http://[h/`, `http://h]/`: a bracket in the userinfo, in the host, opening only, closing only | refused, each | unit, same as EP1 (cases of the file) | test only the host after the last `@` (today's code: the first two pass) |
| EP4 | TOC lane, image lane, enrichment lane, extras lane: a resolved slot with a `profile` of 512 and of 513 characters; the same for `runtime_model_name` | 512 admitted; 513 refused before the purge, on each lane | unit, `forkrun` tests (`toc_test.go`, `figure_test.go`, `enrich_test.go`, `extras_test.go`) | bound only the base (today's `slotBase`); bound at 511; leave one lane on the old check |
| EP5 | abstain lane and query worker: a bracket base | refused by `ChatEndpoint` and by `buildConfig` / `EndpointAllowed` | unit, `forkeval/abstain/command_test.go`, `forkquery/route` tests | give those callers a copy of the old rule |
| EP6 | each lane with a base, a profile and a runtime name that are valid today (the existing lane goldens: `go_toc_index_request.json`, `go_parse_request_image.json`, the enrichment request golden, `abstain_frames.json`) | unchanged bytes and outcomes | unit + lab, existing tests | refuse a valid shape (for example every base with a `@`) |

### 9.8 Joined-tenant rule (U11): provider owner × membership row × lane

All in `forkrun/chatmodel_test.go`, driven by the three resolution goldens (4.6). Each row is a case in each file,
so each of the three lanes gets it.

| Pin | Input | Expected | Mutant that must fail it |
|---|---|---|---|
| R1 | own: the model's provider belongs to the caller's tenant | resolved (unchanged) | require a membership row always |
| R2 | joined: the provider belongs to tenant `T`; a `user_tenant` row has `tenant_id = T`, `user_id = <caller's tenant id>`, `status "1"`, `role "normal"`; `T`'s status is `"1"` | resolved, with the config the fork returns | keep today's refusal of every foreign provider |
| R3 | foreign: the provider belongs to `T`; no such row | the fork's `LookupError` (chat lane: `ErrChatForeignProvider`; image default: on to the name step; enrichment: refused) | accept every foreign provider |
| R4 | near misses, one condition broken each: the row's `status` is `"0"`; its `role` is `owner`; `T`'s status is `"0"`; the row is the other way round (`tenant_id = <caller>`, `user_id = T`) | the fork's `LookupError` in all four | drop the status test; drop the role test; drop the tenant-status test; swap the two columns |
| R5 | the membership read fails | a store read error, neither "foreign" nor resolved | wrap the read error as "no row" |

### 9.9 Coverage of the brief's cells and of the review's findings

| Item | Decision | Pins |
|---|---|---|
| chat model id | D1 | V4, V5, V6 to V6d, G4, B1, W1 |
| guard split | D2 | V1 to V3c, V7, G1 to G5b |
| verdict | D3 | V8 to V10, W2, W3 |
| metadata writers | D4 | M1 to M13 |
| range concurrency | D5 | M7 (two-range cases), O3 |
| cache | D6 | C1, C2 |
| determinism | D7 | E1, O1 |
| key and mode | D8 | S5, S6, W4, W6 |
| layer 1 | D9 | L1a, L1b |
| layer 2 | D9 | L2a to L2d, O4, O4b |
| layer 3 | D9 | L3a, L3b |
| layer 4 | D9 | L4, L5 |
| F1 id length | D1 | V6b, V6c, V6d, V9 |
| F2 metadata provider error | section 7 | L2b, L2c, L2d, O4b |
| F3 replay values | D4 | M10, M13 |
| F4 endpoint and slot bounds | D8, U10 | EP1 to EP6, W4 |
| F5 joined tenant | D1, U11 | R1 to R5 |
| F6 web sites | section 6 | the web tier's `tsc` and Jest (U7w) |
| F7 O3 path | 10.4, 10.6 | F-O3a, F-O3b |
| F8 fixture | 10.3 | F-FIX |
| F10 pin cells | section 9 | V3c, V5, V6, V9b, G5b, L3b, L4 |
| F12 outline golden readers | 4.3 | M12 |

## 10. Oracle plan (U8)

### 10.1 Sides

- **Fork side:** `harness/oracle.sh` runs the vendored `TaskHandler` unadapted, so `th.py:995-996` runs. It brings
  its stores up fresh (`oracle.sh:42-47`), flushes the fork's Redis before the recording (`oracle_run.py:327-330`)
  and records the chat client's bounds (`oracle_run.py:240-247`, `:331`). It runs one fork task per range window
  (`oracle_run.py:316-323`).
- **Lab side:** a lab ingest of the same PDF in stub mode, exported with `lab_export.py`.
- **Comparison:** `oracle_compare.py` matches points by id and compares each payload key and the vectors
  (`oracle_compare.py:39-94`). Keywords and questions are payload keys, and `question_kwd` changes the vector, so a
  field on the wrong chunk fails on that chunk's id.

### 10.2 The stub needs an all-of match (U6)

- Script mode answers with the first reply whose `contains` occurs in the request text
  (`harness/chat_stub.py:321-332`). One substring cannot tell a keyword request from a question request for the
  same chunk: both prompts end with the same heading and the chunk text
  (`vendor/rag/prompts/keyword_prompt.md`, `question_prompt.md`).
- Change: `contains` may be a list of non-empty strings; a reply matches when every one occurs. `valid_replies`
  (`chat_stub.py:134-138`) admits both forms. A string keeps its meaning, so T1's scripts run unchanged.
- Each scripted reply then names the extra by a phrase of its template and the chunk by a sentence of its text:

  | Extra | Template phrase | Reply text |
  |---|---|---|
  | keywords | `Extract the most important keywords/phrases` | `kw-<i>-a, kw-<i>-b` |
  | questions | `questions about a given piece of text content` | `Q-<i>-1?` and `Q-<i>-2?` on two lines |
  | metadata | `Metadata extraction expert` | a JSON object, distinct per chunk |

- There is no `default`. A request that matches no reply is a miss and fails the run.
- The stub's transcript records which reply answered each request (`chat_stub.py:52-53`). The run checks that every
  reply was hit the expected number of times on each side. This is the per-item check T1 left open: it ties each
  request to its chunk, where the multiset digest only ties the two sides to each other.

### 10.3 Inputs

| Input | Content |
|---|---|
| `source.pdf` | A text PDF of at least 14 pages, so that it spans two ranges. **Each page holds one block of text longer than the run's `chunk_token_num`, and exactly one marker sentence** (review F8). A short sentence per page does not work: `naive_merge` groups paragraphs up to the token budget (`vendor/rag/nlp/__init__.py:2134-2137`), so a 12-page range would become one or two chunks with several markers each. The alternative, if long pages prove unstable under DeepDOC: a custom `delimiter` in the parser config that ends every page's block, set identically on both sides (a delimiter is always a chunk boundary, `__init__.py:2118-2132`). The seed records `chunk_token_num` and the delimiter |
| fitness check **F-FIX** | Run on the fork side's export before any comparison, and again on the lab's. It asserts: two task windows; at least 2 chunks in each range; every chunk's `content_with_weight` holds exactly one marker; no marker occurs in two chunks. It fails the run with the offending chunk ids. Shown to bite once: a fixture with two markers on one page must fail it. An unfit fixture is replaced, not accepted |
| `seed.json` | `parser_id` `naive`; `layout_recognize` `DeepDOC`; no image default on the tenant (figures are T1's); `ranges` with both windows; `chat_stub` with the script; the config of the run |
| `models.json` | The embedding rows as today; the `chat` block (`oracle_run.py:151-162`) for the tenant's model; for O2 a second chat model row with a different `llm_name` under the same provider, named by the document's `parser_config.llm_id` |
| lab tenant | A throwaway lab tenant with the same model rows and `llm_id`, created and removed as T1's oracle did (`oracle_t1/`). In stub mode the stored `base_url` is not dialled |

### 10.4 Runs

| Run | Shape | Comparison |
|---|---|---|
| O1 | `auto_keywords: 3`, `auto_questions: 2`; no document `llm_id` (four of the five census documents, without their TOC) | `oracle_compare.py` over both exports: text points equal by id (payload, so the four new keys, and vectors), with the usual timestamp exclusions listed in the evidence. The stub's two `summary.json` digests equal. Every reply hit once on each side |
| O2 | as O1 with a document-level `llm_id` naming the second model (document `2522c93e`'s shape) | the same. The request bodies name the second model, so the digest covers D1 |
| O3 | `enable_metadata: true`; `metadata` with a scalar key, a list key and an enum key (a metadata list, so a closed schema); `built_in_metadata` with `update_time` and `file_name`; replies differ per chunk and per range | points as O1. The document's point in `ragflow_doc_meta_<tenant>` equal on both sides, list order included, with the nested path `meta_fields.update_time` ignored and its format checked apart. Needs the two harness additions of 10.6 |
| O4 | as O1 with the failure rule `{"kind": "batch", "reply": <k>, "action": "http500"}` for one chunk's keyword reply, on both sides | both documents end DONE; chunk `k` has no `important_kwd` on both sides; all other fields equal; the digests equal (the retries are part of the multiset, and both sides record the same client bounds). A bounded wait of 10 minutes per side |
| O4b | as O3 with an **open** schema (`metadata` as a JSON schema object without `additionalProperties: false`) and the same failure rule for one chunk's metadata reply, on both sides (review F2) | both documents end DONE; the doc-meta point is equal on both sides and holds the provider's error body under the key `error`, beside the other chunks' values. This shows the lab follows the fork here. The digests equal |

The fork side of O3 must run its two windows in range order, which is the lab's replay order. `oracle_run.py`
runs the windows in list order (`:316-323`); the evidence records it.

### 10.5 Each run is shown to bite once

| Run | Mutation (lab side, comparison re-run) | Must then |
|---|---|---|
| O1 | swap two chunks' keyword reply texts in the lab's script | fail on `important_kwd` of those two ids |
| O1 | swap two chunks' question reply texts | fail on `question_kwd` and on the vectors of those ids |
| O2 | make the lab's verdict return the tenant's id | fail: the request bodies name the other model (digest), or the parse refuses with `chat_model_ref` |
| O3 | swap the two ranges' replies for the scalar key | fail on the stored record (the later range's scalar wins) |
| O4 | fail a different chunk on the lab side | fail on both chunks' `important_kwd` |
| O4b | drop `**ERROR**` answers in the lab's extras adapter | fail on the doc-meta point: the key `error` is missing on the lab side |

### 10.6 Constraints and failure state

- No paid call: both sides talk to the stub only. No lab ingestion task RUNNING during the window
  (`oracle.sh:19-23`).
- Harness additions, all in `vision_sidecar/harness/`: U6's all-of match; the second chat model block in
  `oracle_run.seed`; the fitness check F-FIX (10.3); and the two additions for O3 and O4b (review F7). The first
  version of this document said that neither export carries the metadata record. That was wrong for the fork side:
  1. **The lab export includes `ragflow_doc_meta_<tenant>`.** The fork export dumps every collection of its
     throwaway Qdrant, the doc-meta one included (`oracle_export.py:85-90`, no filter without `doc_filter`). The
     lab export passes `doc_filter=True` (`lab_export.py:43-44`), which keeps only `ragflow_<tenant>` and names
     that start with `ragflow_<tenant>_` (`oracle_export.py:87-88`); `ragflow_doc_meta_<tenant>` matches neither.
     The filter gains that one name, and its points are filtered to the document's id as the others are. Today
     the comparison would fail on `collections.only_a` (`oracle_compare.py:112-117`), or pass only with
     `--ignore-collections`, which then compares no metadata at all.
     - Fitness check **F-O3a**, before O3 is compared: both exports hold `ragflow_doc_meta_<tenant>` with exactly
       one point for the document, and the run does not pass that name to `--ignore-collections`. Shown to bite
       once: an export made with the old filter must fail it.
     - Not checked for this design: how the lab's Qdrant names and shapes that collection, and whether its
       point id and payload layout equal the fork's. If they differ by design, the comparator needs a mapping,
       and the implementer reports it before O3 runs.
  2. **The comparator ignores nested paths.** `compare_payloads` drops only top-level payload keys
     (`oracle_compare.py:39-48`), so `--ignore-payload` cannot drop `meta_fields.update_time` without dropping
     all of `meta_fields`. It gains dotted paths: `a.b` removes key `b` inside the dict at key `a` on both sides
     before the comparison; a plain name keeps its meaning.
     - Pin **F-O3b**, a host test of `oracle_compare.py`'s function: two payloads that differ only in
       `meta_fields.update_time` compare equal with the path ignored and differ without it; two that differ in
       `meta_fields.author` differ in both cases. Mutant: make a dotted path drop the whole top-level key (the
       second pair then compares equal).
     - `update_time`'s format (`YYYY-MM-DD HH:MM:SS`) is asserted apart on each side, so ignoring the value does
       not hide a missing key.
- Not covered by the oracle, and why: a non-empty stored base (the Go replay's cells C3 to C7 are pinned by M7
  against the vendored functions; seeding stored metadata into the fork oracle's store was not examined); cloud
  mode (T3).
- **Failure state.** A miss, a non-zero `oracle_compare.py` exit, differing digests, a reply hit count that is not
  the expected one, or a differing metadata record fails U8. The evidence directory is kept either way.

## 11. Other scope, deployment, T3

**U7 documents.**
- `vision_sidecar/CANONICAL.md`, canonical-mode section (`:33-35`, `:54`, `:60-62`): the `chat_model_config` key and
  the guard `extras_inputs`; the endpoint sentence gains the chat endpoint; a paragraph on the extras (the
  effective id, no cache, the four layers and `chat_model_construction`); the result key
  `document_metadata_writes`.
- `CANONICAL.md`, plan-mode section: the `llm_extras` refusal row (`:347`) becomes `tag_kb`; the result key list
  (`:308-311`) gains the two keys.
- `vision_sidecar/ADMIT.md` (`:101-121`): the two keys in the example, the key list and the invalid rule.
- `docs/develop/go_lab_rebase_prompt.md`, L21 (`:1144`): the fold becomes the replay; the recorded exception goes.
- Comments that become false: `MetadataCapture`'s docstring (`canonical.py:296-301`); `foldMetadata`'s
  (`metadata.go:11-21`, removed with the function); `Result.DocumentMetadata`'s (`transport.go:83-86`); the gate
  comment at `canonical_plan.py:440-441`; `Models.ChatConfig`'s "the way the fork's TOC build does"
  (`runner.go:158`).
- For U10 and U11: the comments of `ModelEndpoint` (`endpoint.go:14-20`), `slotBase` (`chatmodel.go:477-481`) and
  `ErrChatForeignProvider` (`chatmodel.go:39-41`) state the new rules; T1's "named gap" for a joined tenant's
  provider is closed in the rebase prompt where it is recorded.
- The ledger (`docs/develop/go_migration_execution.md`) gets the checkpoint. The register is the lead's to write:
  from round 1 that is the dedupe key of `SplitCombinedMetadataValues` (F3), the `user` field (F9), and, if the
  lead so decides, the provider error body as metadata (F2).

**U7w web.** The sites of section 6, guard 2. `web/AGENTS.md` applies. Failure state: a refusal code the UI does
not know falls back to its generic text; the type union makes a missed site a compile error.

**Deployment.** As T1 section 12: `vision_sidecar/` is bind-mounted live and both readers are strict about the new
keys, so the sidecar files and the Go binary change in one window (no ingestion task RUNNING, ingestor and API
stopped, files and binary replaced, containers recreated). No schema migration. No vendor manifest change: no
vendored file is edited. The chat stub is restarted for U6.

**T3 hand-off** (from D8, D6 and section 7): the chat key per endpoint; egress to each chat endpoint the extras
documents name; the call rate against a cloud endpoint; the cost of repeated extras calls without a cache; the
admission gap for a missing cloud key.

**Findings outside T2, reported and not followed up.**
- The lab's TOC model id (section 2.2). A lab divergence, not a fork defect.
- `keyword_extraction` and `question_proposal` compute a fitted message list and then send the unfitted prompt as
  the system text (`generator.py:1013-1015`, `:1028-1030`); `gen_metadata` sends the fitted one (`:2240-2241`). A
  chunk longer than the model's window is therefore not trimmed for keywords and questions. Fork behaviour; the lab
  runs it unchanged. Whether it is a defect is the register's question.

## 12. Evidence files

- The metadata probe: `/tmp/claude-1000/-home-jo-rf-ragflow-go/901a69a5-ca83-4045-af62-7ca827fd3da5/scratchpad/meta_equiv.py`
  (session scratchpad; it is cleared with the session, so its source is Appendix A). Command:
  `python3 -B meta_equiv.py /home/jo/rf/ragflow_go-p-parsers/vision_sidecar/vendor`.
- The production statements: section 2.1 gives each statement's shape; they ran through
  `vision_sidecar/harness/q1e_prod_ro.sh` on 2026-12-03.
- Round 1 probes (2026-12-03), read-only, in the lab ingestor container `ragflow-go-app-ingestor-1` with
  `/lab-python/bin/python3 -B` (3.13.11): `json_repair.loads` of an error text with a JSON body (returns the body's
  dict), of one without (returns `''`) and of `not json` (returns `''`); `urlsplit` of `http://a[@h:80/v1` and
  `http://u]@h/` (`ValueError: Invalid IPv6 URL`) and of `http://[::1]:80/v1` (hostname `::1`); `str` of two dicts
  with the same items in different key order (different strings). The error texts were written by hand, once with
  a JSON body and once with the body as a Python `repr` (single quotes), the form the OpenAI client's status error
  prints; both return the same dict. The client's real text is what pin L2c reads.
- Round 1 greps and `codegraph callers` (for `ModelEndpoint`, `ChatEndpoint`, `slotBase`, `byID`): section 1 and
  section 6.
- No test was run and no file other than this one was written in the worktree.

## 13. Open questions (evidence could not settle these)

1. **The TOC model id (U9).** The fork uses the document's effective chat id for the TOC as well as for the extras
   (`th.py:995-996`, `:1340`). The lab's TOC uses the tenant default. 13 active production TOC documents name a
   different model (Q2). Should T2 include U9, or is it registered as its own unit? Without U9, a lab document with
   a document-level id and both features uses two different models in one run. Recommendation: build U9 with T2,
   since U1 already carries the id and the deploy window is the same.
2. **The no-cache deviation (D6) in cloud mode.** A redelivered or repeated run repeats every extras call. Is that
   accepted for go-live, or must parse mode get the cache route first? The lab's stub runs do not depend on the
   answer.
3. **Silent provider errors (section 7, layer 2).** The fork ends a document DONE when every extras call failed.
   The lab follows. Should the lab's step message say how many chunks got no keywords, as it does for skipped
   figure descriptions (T1 D4)? That would be a lab addition, not parity.
4. **Which chat endpoints does the lab serve at go-live (T3)?** The five extras documents need mimo on OpenRouter
   (four) and a local VLLM model (one). Across the tenant's documents at least six chat endpoints are named. One
   process-wide chat key cannot serve them.
5. **The five census documents are unparsed in production.** There is no production output to compare a lab parse
   with; the stub oracle against the fork's own code is the only comparison. Is that sufficient for these five, or
   does the operator want them parsed in production first?

## Appendix A. The metadata probe (source of section 2.4)

Kept here because the scratchpad copy is cleared with the session. Run as
`python3 -B meta_equiv.py <worktree>/vision_sidecar/vendor`. It imports the vendored `update_metadata_to`,
`enforce_declared_keys`, `turn2jsonschema` and `dedupe_list`. Two things in it are not the vendored code: the
`json_repair` stand-in (the host has no such module; no case passes a string) and `split`, a copy of the list
branch of `_split_combined_values` (`dms.py:391-410`). `lab_today` models today's Go path with the same vendored
merge function, which `utility.UpdateMetadataTo` mirrors (rebase invariant L7); it does not run Go. The generator
of section 4.4 replaces both copies with the vendored functions.

```python
import copy, json, re, sys
sys.path.insert(0, sys.argv[1])
import types
sys.modules.setdefault('json_repair', types.SimpleNamespace(loads=json.loads))
from common.metadata_utils import update_metadata_to as U, enforce_declared_keys, turn2jsonschema, dedupe_list

def split(meta):
    out = {}
    for k, v in meta.items():
        if isinstance(v, list):
            new = []
            for item in v:
                if isinstance(item, str):
                    parts = [s.strip() for s in re.split(r"[、,，;；|]+", item.strip()) if s.strip()]
                    new.extend(parts) if parts else new.append(item)
                else:
                    new.append(item)
            out[k] = dedupe_list(new)
        else:
            out[k] = v
    return out

def fork(stored, ranges, schema):
    S = copy.deepcopy(stored)
    for r in ranges:
        if "outline" in r:     # chunk_builder.py:152-154
            S = split(U({"outline": copy.deepcopy(r["outline"])}, copy.deepcopy(S)))
        if r.get("fresh"):     # doc_metadata_service.py:552-566
            S = split(enforce_declared_keys(S, copy.deepcopy(r["fresh"]), schema))
        if r.get("built_in"):  # chunk_post_processor.py:303-307
            S = split(U(copy.deepcopy(S), copy.deepcopy(r["built_in"])))
    return S

def lab_today(stored, ranges, schema):
    fold = None
    for r in ranges:
        delta = {}
        if "outline" in r:
            delta = U({"outline": copy.deepcopy(r["outline"])}, {})
        if r.get("fresh"):
            delta = enforce_declared_keys(delta, copy.deepcopy(r["fresh"]), schema)
        if r.get("built_in"):
            delta = U(delta, copy.deepcopy(r["built_in"]))
        target = dict(delta)                      # foldMetadata (forkrun/metadata.go:22-31)
        fold = target if fold is None else U(target, fold)
    return split(U(fold, copy.deepcopy(stored)))  # mergeDocMetadata (doc_state.go:91-103), then the split

conf = [{"key": "author", "description": "a"}, {"key": "topic", "description": "t"},
        {"key": "domain", "description": "d", "enum": ["TCM", "Law"]}, {"key": "file_name", "description": ""},
        {"key": "update_time", "description": ""}]
schema = turn2jsonschema(conf)
o = [{"title": "A", "depth": 1}]
cases = {
 "C1": ({}, [dict(outline=o, fresh={"author": "Ann"}, built_in={"update_time": "T1", "file_name": "f.pdf"}),
             dict(outline=o, fresh={"author": "Bob"}, built_in={"update_time": "T2", "file_name": "f.pdf"})]),
 "C2": ({}, [dict(fresh={"topic": ["x", "y"]}), dict(fresh={"topic": ["z", "x"]})]),
 "C3": ({"author": "Old", "note": "keep"}, [dict(fresh={"author": "Ann"})]),
 "C4": ({"domain": ["TCM", "Junk"]}, [dict(fresh={"domain": ["Law"]})]),
 "C5": ({"domain": "Junk"}, [dict(fresh={"author": "Ann"})]),
 "C6": ({"update_time": "T0"}, [dict(fresh={"author": "Ann"}, built_in={"update_time": "T1"})]),
 "C7": ({"topic": ["a"]}, [dict(fresh={"topic": "b"})]),
 "C8": ({"note": "keep"}, [dict(outline=o), dict(outline=o)]),
 "C9": ({}, [dict(fresh={"file_name": "guess.pdf"}, built_in={"file_name": "f.pdf"})]),
 "C10": ({}, [dict(fresh={"topic": ["a,b"]}), dict(fresh={"topic": "c"})]),
}
for name, (stored, ranges) in cases.items():
    a, b = fork(stored, ranges, schema), lab_today(stored, ranges, schema)
    print(("EQUAL " if a == b else "DIFFER") + " " + name, json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False))
```


