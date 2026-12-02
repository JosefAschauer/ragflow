# P-PARSERS T1 design: an image-model slot in canonical parse mode (2026-12-02; design only; sol r1 and r2 APPROVE WITH CHANGES, both applied; review cap reached)

Lifts the `figure_description` refusal (7,771 active documents, `ENUMERATION.md` census). No source, test or
config was edited for this document.

- Input: `ENUMERATION.md` (T0, r1 and r2 applied), `review_r1.md`, `review_r2.md`.
- Tree: `spike/go-qdrant-rc1` at `2f1b901be`; lab runtime Go `23c090b5`.
- Markers: every statement is verified in source or by a recorded query unless it is marked INFERRED.
  Production was read only (source, and SELECT through `vision_sidecar/harness/q1e_prod_ro.sh`, which runs one
  read-only statement under `timeout`).
- Binding residuals from T0 and where this design answers them:
  - Docling 2.107.0 in lab and prod: settled, nothing to do here.
  - Docling rejection rate: bounded in section 8 (0 traces in the 106 parsed documents; no rate over all 873).
  - The figure-worker hang: never executed. Section 7 designs it out; pins L2-hang and L4-hang execute it
    under a hard kill (section 9).

## 1. Impact checked

`codegraph callers`, `impact` (depth 2) and `callees` were run for each symbol; plain `grep` closed the gaps
named in the last column. Counts are complete unless a row says otherwise.

| Symbol | Callers and readers | Consequence for T1 |
|---|---|---|
| `PlanResult` (`visioncanonical/plan.go:86`) | 29 references, 128 affected symbols. Non-test: `CallPlan` `:117`, `validatePlanResult` `:154`, `Sidecar.Plan` (`forkrun/runner.go:49`, `sidecar.go:168`). Struct literals in 8 test files. | Struct literals keep compiling (zero value false); only tests that build the result as JSON need the new key. |
| `planEnvelope` (`plan.go:228`) | 1 caller: `validatePlanResult` `:158`. Tests: `TestValidatePlanResult`, `TestPlanEnrichmentGolden`. | `len(m) != 11` becomes 12; the new key joins the non-null list. |
| `AdmitVerdict` (`admit.go:88`) | 9 references, 18 affected symbols: `AdmitResult` `:103`, `admitResources` (`forkrun/admit.go:331`), struct literals in 4 test files. | New field read at `admit.go:333`. |
| `checkVerdict` (`admit.go:227`) | 1 caller: `CheckAdmitAnswer` `:220`, which is the pool's answer check (`NewAdmitPool` `:48`) and `CheckAdmitResult` `:174`. An unrelated struct of the same name lives in `forkquery/route/embedding_check.go:94`. | `verdictKeys` `:199` and the typed decode gain the key; a worker that omits it is ended by the pool. |
| `admitModels` (`runner.go:653`) | 4 callers: `run` `:359`, `admitResources` (`admit.go:332`), `PrepareEnrich` (`enrich.go:134`), `VisualGraphInput` (`visualgraph.go:115`). Callees: `VisionConfig`, `ChatConfig`, `ChatEndpoint`, `EmbeddingConfig`. | Signature gains the tenant's image default; the two callers that never describe figures pass the zero value. |
| `modelNeeds` (`runner.go:634`) | Instantiated by the same four callers; read only by `admitModels`. | Gains one boolean. |
| `planRecords` (`runner.go:895`) | 2 callers: `planRequest` `:910`, `admitDocument` (`admit.go:316`). | **Not changed** (decision D3: the fork's `chunking_config` has no such field and its fields feed the range digest). |
| `forkTask` (`runner.go:918`) | 4 callers: `run` `:452` (index request), `checkAdmission` `:497` (size estimate), `canonicalRange` `:522` (parse request), `PrepareEnrich` (`enrich.go:179`). | **Not changed** (decision D3). A new task key would also move three goldens that embed the task. |
| `Image2TextConfig` | 12 definitions. The resolver is `ChatModelResolver.Image2TextConfig` (`chatmodel.go:97`); `forkrun.Models` (`runner.go:165`) has 8 implementers: `forkModels` (`service/fork_document.go:188`) and 7 test fakes (`runner_test.go:302`, `record_manual_test.go:163`, `vision_replay_manual_test.go:226`, `service/fork_admission_test.go:216`, `service/fork_redelivery_test.go:133`, `service/chunk/chunk_reparse_test.go:54`, `service/document/document_reparse_test.go:192`). `forkeval/abstain` has its own `Models` interface (`command.go:58`). | **Not changed.** T1 adds a sibling method to `forkrun.Models`, so all 8 implementers gain it; the abstain interface is untouched. |
| `ChatEndpoint` (`chatmodel.go:378`) | 3 non-test callers: `admitModels` `:678`, `PrepareEnrich` `:156`, abstain `resolveModel` (`command.go:405`). | Called once more from `admitModels`; body unchanged. |
| `read_request` (`canonical.py:121`) | 2 callers: `main` `:525` and the `read` helper of `test_canonical.py:86` (plus two direct test calls). Same-named functions in `canonical_query.py` and `canonical_validate.py` are unrelated. | Field set and the new guard. |
| `admission` (`canonical_plan.py:380`) | 2 callers: `plan` `:486`, `judge` (`canonical_admit.py:95`). | Returns the verdict to both. Its return shape changes, so both callers change in the same unit. |
| `check_verdict` (`canonical_admit.py:105`) | 1 caller: `Worker.handle` `:135`; tested in `test_canonical_admit.py`. | New key in `VERDICT_FIELDS`, `not_judged` and the invalid rule. |
| `ChunkService.build_chunks` (`chunk_service.py:140`) | Lab caller: `build` (`canonical_bootstrap.py:511`). Vendored, **not changed**. `oracle_run.py:98` wraps it as an observer. | The adapters are installed in `load_chunk_service` before `build` runs. |

Symbols the brief did not name, found by following the parse request:

| Symbol | Callers and readers | Consequence |
|---|---|---|
| `visioncanonical.Request` (`transport.go:38`) | Instantiated once outside tests: `canonicalRange` (`runner.go:526`). | Two new fields. |
| `ValidateRequest` (`validate.go:114`) | `Call` (`caller.go:57`); tests `runner_test.go:93`, `validate_test.go` (6 sites), `source_name_test.go:61`. Its `exactObject` at `:127` fixes the six request keys. | The Go-side strict reader of the parse request; `ENUMERATION.md` does not list it (section 14). |
| `load_chunk_service` (`canonical_bootstrap.py:417`) | `compute` (`canonical.py:404`) and `test_canonical_index_language.py:318`, which passes its own request dict. | That test's fixture is a parse-request producer (section 6). |
| `progress` (`canonical.py:341`) | Passed as `TaskCallbacks.progress` (`canonical_bootstrap.py:506`); the fork calls it through `ctx.progress_cb`. | Reads the failure latch (section 7). |
| `TenantRow` (`canonical_bootstrap.py:387`) | Built once, `:470`. | Unchanged. |

Serena `find_referencing_symbols`:
- `forkrun.Models`: held by `Runner.Models` (`runner.go:179`) and `Admissions.Models` (`admit.go:82`), built by
  `NewForkModels` (`service/fork_document.go:164`), passed to `forkAdmissions`
  (`server/api/fork_admission.go:90`), and embedded by one test stub (`fork_admission_test.go:25`, which keeps
  compiling when the interface grows).
- `forkTask`: the same four callers; no method-value use.

Limit of this check: the `progress` callback is passed as a value through the vendored fork, which neither
tool follows. Its chain was read in source: `chunk_builder.py:115` → `naive.by_deepdoc` (`naive.py:273-279`)
→ `figure_parser.py:158` → `picture.py:203`.

## 2. Facts found for this design

Production, read-only, 2026-12-02. The statements are in section 8 (Q1 to Q11).

- **Three tenants have an image default, and all three also have `tenant_img2txt_id` set** (Q1). The fork
  therefore resolves by id first in production; the composite name is the fallback
  (`tenant_model_service.py:461-466`).

  | Tenant | `img2txt_id` | `tenant_img2txt_id` row (Q3) | Chat default row |
  |---|---|---|---|
  | `18ae692a` | `xiaomi/mimo-v2.6-pro@openrouter@OpenRouter` | `d04c6b8c`, type bits 13, provider OpenRouter, `https://openrouter.ai/api/v1` | the same row `d04c6b8c` |
  | `3d85f46a` | `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible` | `2c387eae`, bits 9, provider OpenAI-API-Compatible, instance `def`, `https://openrouter.ai/api/v1` | `2c387f6c`, same provider, instance `LLM`, `http://192.168.178.70:4000/v1` |
  | `23371364` | as `3d85f46a` | `2c387a26`, as above | `2c387ada`, as above |

  Tenant `23371364` has no document rows (Q12 returned no row), so the census is unaffected.
- **Stored keys are plain strings** for all five rows (`JSON_VALID(api_key) = 0`, Q3). No key content was read.
- **Provider name does not separate chat from image** for `3d85f46a`: both are `OpenAI-API-Compatible`; they
  differ by instance and `base_url`.
- **CV class per tenant** (`cv_model.py`): `18ae692a` gets `OpenRouterCV` (`:808`, default host when `base_url`
  is empty); `3d85f46a` gets `OpenAI_APICV` (`:766`, raises `ValueError("url cannot be None")` on an empty one).
- **`ENABLE_TIMEOUT_ASSERTION` is not set in production** (`ragflow_test` environment names, listed under
  `timeout 20`). Production's `@timeout` therefore waits without a bound too, so setting the variable in the lab
  would be a deviation, and it would turn a stuck figure job into a layer-3 silent skip (`TimeoutError` is an
  `Exception`).

Source, lab tree:

- **The figure path asks for `LLMType.VISION`**, whose value is `"vision"` (`common/constants.py:96`). The
  fork's config carries the requested type, `model_type: "vision"` (`tenant_model_service.py:595`, `:666`). The
  enrich lane's constants (`VLMModelType`, `image2TextLane`, `VLM_MODEL_TYPE`) are `"image2text"`. Both names
  map to bit 8 (`chatmodel.go:23`).
- **The fork's name step for VISION has no chat fallback**: `get_model_config_from_provider_instance` falls back
  to image2text only for a CHAT request (`tenant_model_service.py:552-558`). Go's `fromProviderInstance`
  (`chatmodel.go:187-247`) is chat-specific (chat bit, then that fallback).
- **The fork's `chunking_config` has no `tenant_img2txt_id`** (`document_service.py:1371-1394`: twelve fields,
  `Tenant.img2txt_id` among them). `canonical_plan.check_chunking` requires exactly `CHUNKING_FIELDS`
  (`canonical_plan.py:25`, `:106`), and the fork's range digest hashes `str(value)` of every field
  (`oracle_run.py:206-213`, the copy of `queue_tasks`).
- **The fork's task dict has no `tenant_img2txt_id` either**: both task selects take `Tenant.img2txt_id`,
  `asr_id`, `llm_id` and `tenant_llm_id` (`task_service.py:250-253`, `:312-315`), and the file never names
  `Tenant.tenant_img2txt_id`. In production the fork reads the tenant row, not the task.
- **`model_instance` is wrapped in `@DB.connection_context()`** (`tenant_llm_service.py:272-273`) and
  `LLM4Tenant.__init__` calls `TenantLangfuseService.filter_by_tenant` (`:723`). Both reach the ORM, which
  parse mode denies. `canonical_index.install_model_construction` (`canonical_index.py:525-529`) already removes
  exactly these two.
- **`figure_parser` resolves three names at call time from its own module globals**: `LLMBundle`,
  `get_tenant_default_model_by_type` (`figure_parser.py:24-25`) and `picture_vision_llm_chunk` (`:27`, called
  inside `process`, `:309`). A module attribute set on `deepdoc.parser.figure_parser` reaches them.
  `get_tenant_default_model_by_type` in turn reads `TenantService`, `get_model_config_by_id` and
  `resolve_model_config` from `tenant_model_service`'s globals (`:422-466`).
- **Where the figure loop runs.** `chunk_builder.run_chunking` runs `chunker.chunk` in a one-worker pool
  (`chunk_builder.py:108`, `misc_utils.thread_pool_exec` `:245-278`). The figure wait loop
  (`figure_parser.py:317-328`) runs in that chunk thread and calls `callback(0.75, "")` once a second. Each
  figure job runs in a `shared_executor` worker (`:234`), which starts one more daemon thread per job
  (`connection_utils.py:36-61`). `concurrent.futures` carries a `BaseException` from a pool worker to the
  waiter (`_WorkItem.run` catches `BaseException`; read with `inspect.getsource` in the lab ingestor's Python
  3.13.11). The `@timeout` target does not: it catches `Exception` only (`connection_utils.py:43`) and its
  waiter blocks on `result_queue.get()` without a bound (`:55`).
- **`TaskCanceledException` is an `Exception`** (`common/exceptions.py:17`), and three handlers pass it on
  unchanged: `figure_parser.py:162-163`, `chunk_builder.py:123-124`, and the `@timeout` target
  (`connection_utils.py:43-44`, which queues any `Exception`). Production's `set_progress(-1)` raises it after
  the cascade cancel (`task_executor.py:306`).
- **Parse budgets:** the sidecar's wall clock for canonical mode is 80 minutes (`canonical_bootstrap.py:223`); Go
  kills the child at `CanonicalBudget`, 81 minutes (`sidecar.go:43`, `:68`).
- **The chat key check is a run-only check on purpose**: `runOnlyChecks` (`runner.go:610-630`) holds it because
  "the API never mounts" the key file, and the admission worker's Go caller runs in the API process.

## 3. Decisions

Each decision names what was chosen, why, and what was rejected.

**D1. The verdict is a separate predicate, named `figure_description`.**
- A new function `describes_figures(parser_id, doc_type, name, parser_config, img2txt_id)` in `canonical.py`
  holds today's expression (`canonical_plan.py:449`) with one change: not EPUB, `layout_recognize` (default
  `"DeepDOC"`) equal to `"DeepDOC"`, and `img2txt_id` truthy.
- The change: today's expression strips the name; the fork tests `if not model_name`
  (`tenant_model_service.py:458`). With a default of spaces only, the fork goes on to its lookup, fails with a
  `LookupError` and skips. A stripped verdict would be `false`, no adapter would answer, and the lookup would
  end in `unsupported_model_lookup`, failing a document that production parses. With the fork's test the
  case is "unresolvable" and skipped (D4).
- `plan()` and `judge()` call it next to `toc_requested` and put the boolean in their results; `read_request`
  calls it on the task (section 6). `admission()` stops appending the refusal and keeps its signature and its
  two callers' unpacking.
- Why: `toc` is carried the same way (`canonical_plan.py:489`, `canonical_admit.py:96`), and one function
  shared by three sites cannot drift. `requests_model_capability` already lives in `canonical.py` for the same
  reason.
- The verdict means "the fork will ask for the tenant's VISION default on this document". It is meaningful only
  for an admitted document, like `vision_settings`.
- Rejected: returning the verdict from `admission()` (changes its return shape for both callers for no gain).

**D2. Go resolves the tenant default in the fork's order, in one new resolver method.**
- `ChatModelResolver.ImageDefaultConfig(ctx, tenantID string, tenantModelID *string, name string)`; a sibling
  method on `forkrun.Models`. `Image2TextConfig` is untouched (enrich and abstain keep their by-id lane).
- Order (`tenant_model_service.py:458-466`, `:518-525`):
  1. `name` empty (the fork's `if not model_name`, no trimming): the fork raises "No default vision model is
     set." The caller never asks in that case; the method returns the unresolvable outcome.
  2. `tenantModelID` non-empty: the by-id lane with the vision bit and `model_type` `"vision"`. A result that is
     a `LookupError` in the fork continues at step 3; any other fork exception ends as unresolvable without
     trying the name (the golden pins which is which, e.g. a non-JSON `extra` is `JSONDecodeError`).
  3. `name`: by id with the name as the id; on `LookupError` the provider-instance step with the **vision bit
     only** (no chat fallback, section 2); on `LookupError` the fork's legacy `tenant_llm` step, which Go does
     not run.
- Four outcomes, kept apart as `ErrVLMModelRefused` and `storeReadError` are today (`chatmodel.go:110-113`):

  | Outcome | When | Effect |
  |---|---|---|
  | resolved | a step returned a config | the slot carries it |
  | unresolvable (`ErrImageModelUnresolvable`) | the fork raises an `Exception` on the same rows: no row, disabled, unsupported, wrong capability, missing provider or instance, a broken `extra`, no legacy row | layer 1, D4 |
  | refused by name | the one Go limit of this lane, and only where the fork would return a config: `ErrChatKeyPayload` (`chatmodel.go:39`) | the document is not admitted |
  | store read failed | any read error other than a missing row | the resolver returns an error that is neither "unresolvable" nor a refusal by name. What the caller does with it differs: the run fails with it; the API admission reports it as that request's refusal reason (the F4 bullet below) |
- **Check order (review r1 F3, r2 N3).** A Go limit applies only after every check on which the fork would
  raise. The fork never raises on the key. What it does with a non-JSON `extra` depends on the step:

  | Step | Non-JSON instance `extra` | Non-JSON model `extra` |
  |---|---|---|
  | id step (`tenant_model_service.py:657-659`) | `JSONDecodeError`: unresolvable | `JSONDecodeError`: unresolvable |
  | provider-instance step (`:562`, `:582-585`) | `JSONDecodeError`: unresolvable | replaced by `{}`; the fork returns a config |

  Go's `byID` tests the key payload before it decodes either `extra` (`chatmodel.go:169-179`), so with a
  payload key it would refuse where the fork skips. The image lane decodes first what the fork raises on (both
  `extra` values in the id step, the instance `extra` in the provider-instance step) and tests the key payload
  after. In the provider-instance step a non-JSON model `extra` is the empty one, as Go already has it
  (`chatmodel.go:240-246`), so a payload key there is a refusal by name. If the implementer reorders the
  shared `byID`, which also serves `ChatConfig` and `Image2TextConfig`, their goldens must stay unchanged;
  otherwise the lane gets its own order.
- `ErrCatalogMaxTokens` is not on this lane: only `visionmodel.go:121` raises it. The provider-instance step
  takes the catalog's `max_tokens` as it is, as the chat lane does (`chatmodel.go:251-260`).
- **Store read errors on the API admission path (review r1 F4): a recorded deviation shared with the existing
  lanes.** `admitResources` turns every `admitModels` error except a cancel or a deadline into that
  document's refusal reason (`admit.go:332-338`). An image-lane read error therefore refuses the re-parse
  request with the read error's text; nothing is purged and a retry works. It is never turned into
  "unresolvable" and never sends a skip. On the run path it stays an error. Changing `admitResources` would
  change the vision, chat and embedding lanes too, so T1 does not; the behaviour is pinned (A11) and listed
  as open question 10, now register entry RC-388 (class C).
- A provider that belongs to another tenant (`ErrChatForeignProvider`, `:42`) counts as a `LookupError`, as in
  the fork (`tenant_model_service.py:648-653`; the existing image2text golden has the case "provider of
  another tenant" with `LookupError`). Named gap: the fork also admits a provider of a joined tenant, which the
  lab does not; such a default is unresolvable in the lab.
- Assumption A1: the lab holds no legacy `tenant_llm` rows, so the fork's legacy step always ends in
  `LookupError` there. The enrich lane makes the same assumption (`ErrVLMLegacyModel`, `chatmodel.go:45`).
  If a legacy row existed, the fork would describe figures and the lab would skip them.
- Why one method: the order is implemented once and pinned against the fork's own function by a golden
  (section 4). Rejected: reusing `Image2TextConfig` (id only, wrong `model_type`) or `ChatConfig` (chat bit and
  the chat fallback).

**D3. `tenant_img2txt_id` goes on no wire. This departs from the brief and from `ENUMERATION.md`.**
- Not in `planRecords`: the fork's `chunking_config` has no such field. Adding it would break
  `CHUNKING_FIELDS` and change every range digest away from the fork's (section 2). The verdict needs only
  `img2txt_id`, which is already there.
- Not in `forkTask`: the fork's task has no such field, and the sidecar does not need it. With
  `TenantRow.tenant_img2txt_id` absent, the fork's `get_tenant_default_model_by_type` goes straight to
  `resolve_model_config(tenant, VISION, img2txt_id)` (`tenant_model_service.py:461-466`), which is the one
  call the sidecar adapter answers with the config Go resolved in the fork's order.
- Go reads `Defaults.TenantImg2TxtID` (`entity/user_tenant.go:43`) directly for D2.
- The sidecar enforces the absence (review r1 F9): `read_image_slot` refuses a task with a truthy
  `tenant_img2txt_id` (`task_tenant_img2txt_id`). `TenantRow` would hand such a value to the fork
  (`canonical_bootstrap.py:393-397`), which would then take its id step into the denied lookup.
- Why: one adapter call shape instead of two with a "which step won" flag; no change to the index and enrich
  requests (`forkTask` has four callers) or to their three goldens.
- Cost, stated: inside the sidecar the fork's id step does not run. Its result is reproduced in Go and pinned by
  the resolution golden; the dict the fork's function returns is the same.

**D4. Layer 1: follow the fork for what the fork decides from the rows; fail by name for what only the lab
can break.** Decided by the operator 2026-12-02: fail by name (`image_model_construction`), as built; pin L1c.
- No default: unchanged. The slot is absent and the fork's own "No default" path skips the descriptions.
- Unresolvable (D2): follow the fork's silent skip. Go sends `image_model_unresolvable: true` and no config;
  the adapter raises `LookupError`, which the fork's `except Exception` (`figure_parser.py:134-135`) turns
  into a parse without descriptions. Go logs a warning with the reason and appends "figure descriptions
  skipped: image model not resolvable" to the range's canonical step message, so the skip is visible.
  Precedent: `vlm_unresolvable` (`canonical_enrich.py:579-600`).
- Resolved, but the sidecar cannot build the model (`LLMBundle` raises, e.g. the provider has no CV class and
  `assert self.mdl` fails, `tenant_llm_service.py:717`): **deviation**. The fork skips; the lab fails the
  document with `image_model_construction`.
  - Why: Go resolved a row that claims the image capability. A failure to build it in the lab is either a
    lab defect (adapter, key, endpoint) or a provider without a CV class. A silent skip would hide the first
    kind and silently drop every figure description of a tenant.
  - Reach of the deviation in production data: none today. Both live defaults use providers with a CV class
    (`OpenRouterCV`, `OpenAI_APICV`).
  - Re-check trigger: a tenant sets an image default at a provider that is not in `CvModel`.
- Rejected: refusing every unresolvable default at admission. A tenant with a dangling default would then lose
  all its DeepDOC PDFs in the lab, where production parses them.

**D5. Key source: a separate image-key secret, `/run/secrets/image-model-api-key`.**
- Stub mode never reads it and sends the placeholder (`CHAT_KEY_PLACEHOLDER`), as the chat slot does
  (`canonical_index.py:620-632`). Cloud mode requires the file, non-empty, before any work
  (`image_model_key`).
- Why not the chat key: tenant `3d85f46a` has chat on the LAN LiteLLM and its image model on OpenRouter, so
  one key cannot serve both. A "refuse when the providers differ" rule would refuse that tenant for good, and
  provider names cannot even express the rule (both rows are `OpenAI-API-Compatible`); it would have to
  compare endpoints. For tenant `18ae692a`, whose chat and image rows are the same row, the operator puts the
  same key in both files.
- The file holds the instance's plain key. An instance that stores its key as a JSON payload is refused by
  name in Go (D2, `ErrChatKeyPayload`), so the payload form (`OpenRouterCV`'s `provider_order`,
  `cv_model.py:808-818`) never reaches the CV class. All live image rows store a plain key (section 2).
- T1 adds the read path, the audit-hook read permission and the Go check. Mounting the secret is T3 (cloud
  egress). The lab runs T1 in stub mode.
- Named limit: the secret is process-wide. Two tenants whose image models need different keys cannot both run
  in cloud mode. The chat key has the same limit today. Open question Q2.

**D6. Layers 2 and 4 cannot hang: a failure inside a figure job is recorded, then carried by the fork's own
exception.** Details in section 7.
- A lab wrapper around the one function a figure job calls (`figure_parser.picture_vision_llm_chunk`)
  catches a `BaseException` that is not an `Exception`, records its code in a process-wide latch and raises
  `TaskCanceledException`, which the `@timeout` target queues and the fork's three handlers pass up. The
  parse then ends with the recorded boundary code. One branch serves both layers: in layer 2 the
  `BaseException` is the `SideEffectDenied("parser_failure")` that the lab's `progress` raises.
- The carrier is the only way out of the fork's wait loop. `progress` does not read the latch (review r1 F1):
  a `BaseException` raised from the loop's `callback(0.75, "")` would skip the fork's cancel of the queued
  jobs.
- Why this exception: it is what production raises on the same path, it is an `Exception`, so no thread is
  left blocked, and no vendored file changes.
- Rejected: setting `ENABLE_TIMEOUT_ASSERTION` (a deviation from production that turns the failure into a
  silent layer-3 skip after 90 s); `threading.excepthook` alone (records the failure but leaves the pool
  worker blocked on the empty queue); editing `connection_utils.py` (vendored, byte-identical).

**D7. RC-383: refused by name in T1; the fix is the named follow-on T-OCR.** Evidence in section 8.
- T1 replaces `rag.app.naive.by_mineru` and `by_paddleocr` (read from module globals by the fallback loop,
  `naive.py:453-456`) with a function that raises `SideEffectDenied("docling_fallback")`. A Docling parse
  whose input Docling rejects then fails with that code, not with the incidental `side_effect_denied` of the
  ORM guard.
- Other readers of the two names: the `PARSERS` table (`naive.py:704`, `:708`) holds the original functions
  from import time and is not affected; it serves the MinerU and PaddleOCR layouts, which `read_request`
  refuses (`unsupported_parser_model`, `canonical.py:168-169`). `_dispatch_pdf_parser` reads `by_mineru` from
  the globals at `naive.py:336`, only for a layout name that is no known parser; the same refusal closes it.
- This is a runtime failure of the document, not an admission refusal: whether Docling rejects a PDF is known
  only by parsing it. It cannot meet "admit fails before purge", and the design does not claim it does.
- Why not fix it in T1: the fallback needs OCR provider discovery, the `mineru-from-env` provider rows (a JSON
  key payload of five `MINERU_*` settings), a MinerU OCR model, a route to the MinerU server and its own
  oracle. None of that is the image slot. The same transport is what the MinerU layout needs
  (`ENUMERATION.md` parser branch 6), so one unit, T-OCR, builds both.
- Why refuse by name now: the Docling path would otherwise be a second consumer of the VISION default
  (`naive.py:376-377`) that the image slot's guard does not cover.
- RC-383 stays class B. Its text changes to "refused by name `docling_fallback` since T1; fix in T-OCR".

**D8. "Admit fails before a re-parse purges" is enforced in `admitModels`. One check cannot be.**
- `admitModels` is the shared function of the run (`runner.go:359`, before the run's purge at `:383`) and of
  the re-parse request. The API admits through `admitForkReparse` and `admitForkReparseAs`
  (`service/document/document_parse.go:377-392`, called at `:447` and from
  `fork_document_update.go:329`, `:374`) → `AdmitDocuments` or `AdmitDocumentAs` → `admitDocuments` →
  `admitResources` (`admit.go:330-333`), before the API's purge (`forkGuard.Purge()`,
  `document_parse.go:459`).
- With `needs.figures` it checks: a non-empty default name, the resolution outcome (a refusal by name or a
  store error ends it), and the endpoint through `ChatEndpoint` (a valid stub URL, or a non-empty http(s)
  `api_base` in cloud mode).
- **Gap, named:** the cloud key file. The API process does not mount the key files, so the check can only be
  a run-only check, made in `run` directly after `admitModels`. That is before the run's own purge, but after
  the API has already cleared a re-parsed document. A missing image key in cloud mode therefore fails a
  re-parse after its purge. The chat key has the same gap today (`runOnlyChecks`, `runner.go:610-630`). It
  does not arise in stub mode. Closing it needs the API to know the ingestor's key state, which is T3's
  (deployment) to decide.
- Further entries into the same admission (review r1 F8): `PrepareForkReparseWith`
  (`document_reparse.go:33`, called from `document_ingest.go:158`) and `PrepareForkReparse` (`:25`), which the
  review found passed as a method value at `chunk.go:846-849` (not re-opened here). Both end in
  `admitDocuments`.
- **T3 item (review r1 F10), no design change here:** `ChatEndpoint`'s cloud check (`chatmodel.go:385-394`)
  accepts hosts that the sidecar's `_model_endpoint` refuses (`canonical_index.py:68-74`, a host pattern). Such
  an `api_base` passes admission and fails in the sidecar after the purge. Both modes have the mismatch
  (review r2 N8): the stub branch accepts any http URL with a host (`chatmodel.go:381-383`), which the
  sidecar's host pattern (`canonical_index.py:72`) can still refuse, for example an IPv6 literal. In stub mode
  the URL is the operator's `chat_stub_url`, not tenant data. The chat slot has the same gap. T3 gives both
  one shared rule.
- Also not decidable before the purge, and so parse-time failures: model construction (D4), a provider error
  (layer 2) and the Docling fallback (D7).

**D9. The schema name stays `fork-canonical.v2`; both new request fields are required.**
- Why: both readers are strict and change together; index mode gained `chat_model_config` the same way. A
  rename would only move every golden.
- Consequence for deployment: section 12.

**D10. The stub oracle tells figures apart by context text.** Section 10.

## 4. Wire changes

Three wires change. Every field is required on both sides; no field is optional or defaulted.

### 4.1 Plan result (`fork-plan.v1`) and admit verdict (`fork-admit.v1`)

| Wire | New key | JSON type | Go | Python |
|---|---|---|---|---|
| plan result | `figure_description` | boolean, never null | `PlanResult.FigureDescription bool` (`plan.go:86-98`); `planEnvelope` requires 12 keys and lists the new one as non-null (`:228-239`) | `plan()` (`canonical_plan.py:486-491`) sets it; `serialize_plan_result` (`:500-511`) copies it and requires `type(...) is bool` |
| admit verdict | `figure_description` | boolean, never null | `AdmitVerdict.FigureDescription bool` (`admit.go:88-95`); `verdictKeys` (`:199`); `checkVerdict` decodes it as `*bool`, requires it, and adds it to the "an invalid document carries a judgement" rule (`:273`) | `VERDICT_FIELDS` (`canonical_admit.py:30`); `not_judged` sets `False` (`:80`); `judge` sets it (`:98-99`); `check_verdict` requires a bool and adds it to the invalid rule (`:105-116`) |

Goldens:

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/plan_enrichment_golden.json` (existing; every case's result gains the key) | its existing regeneration procedure in the lab runtime (not opened for this design; the implementer reads the file's `header`) | `internal/visioncanonical/plan_test.go:28` (`TestPlanEnrichmentGolden`), `vision_sidecar/test_canonical_plan.py:25` |
| `vision_sidecar/testdata/figure_verdict_cases.json` (new): one case per document row of section 9, each with the records, the expected plan result and the expected admit verdict | `vision_sidecar/harness/gen_figure_verdict.py` (new), which runs `plan()` and `judge()` in the lab runtime | Go: `plan_test.go` and `admit_test.go` validate every stored result and verdict with `validatePlanResult` and `CheckAdmitAnswer` and compare the decoded flag. Python: `test_canonical_plan.py` and `test_canonical_admit.py` recompute each case and compare |

Hand-written results and verdicts in existing tests that gain the key (review r1 F8; each fails loudly
without it): the `goodPlan` JSON constant of `internal/visioncanonical/plan_test.go:17-19` (review r2 N9),
the raw verdict map of the fake admit worker (`forkrun/admit_test.go:244-245`), the plan result
bases at `test_canonical_plan.py:146` and `:174`, and the verdicts of `test_canonical_admit.py:143-148`. The Go
integration tests that decode real results are `admit_integration_test.go:91` and `supervisor_test.go:300`
(named by the review, not re-opened).

There is no admit result golden today (`grep` over both test trees found none); `figure_verdict_cases.json` is
the first. `vision_sidecar/ADMIT.md` (`:101-116`) gains the key in the result example, the key list and the
invalid rule.

### 4.2 Parse request (`fork-canonical.v2`)

Two new top-level keys beside `schema`, `request_id`, `scope`, `profile`, `source`, `task`:

| Key | JSON type | Meaning |
|---|---|---|
| `image_model_config` | object or `null` | The tenant's default image model as Go resolved it, without a credential. |
| `image_model_unresolvable` | boolean | `true` when the tenant has a default that the fork's resolver would raise on (D2, D4). |

`image_model_config`, when an object, has the chat slot's shape (`canonical_index.py:53-58`):

| Key | Type | Rule |
|---|---|---|
| `ref` | string, 1 to 512 characters | equals the task's `img2txt_id` (`image_model_ref` otherwise) |
| `llm_factory`, `llm_name` | non-empty string | as resolved |
| `model_type` | string | exactly `"vision"` (`image_model_type` otherwise) |
| `api_base` | non-empty string | http or https; the stub URL in stub mode. Never empty, so no CV class falls back to a built-in host |
| `max_tokens` | integer, at least 0 | as resolved |
| `mode` | string | `"stub"` or `"cloud"` (`image_model_mode` otherwise) |
| `profile`, `runtime_model_name` | optional; string of at most 512 characters or null | as resolved |
| `is_tools` | optional; boolean or null | as resolved |

Never `api_key`, `api_key_payload` or `id`; each is refused by its own code (`image_model_credential`,
`image_model_payload`, `image_model_id`), as the VLM slot does (`canonical_enrich.py:27`).

- Go: `visioncanonical.Request` (`transport.go:38-45`) gains `ImageModelConfig *ChatModelConfig`
  (`json:"image_model_config"`, no `omitempty`) and `ImageModelUnresolvable bool`
  (`json:"image_model_unresolvable"`). A new constant `ImageModelType = "vision"` sits beside `VLMModelType`
  (`enrich.go:20`). `ValidateRequest` (`validate.go:127`) requires the eight keys and refuses a config together
  with `image_model_unresolvable: true`. It checks the raw JSON before decoding (review r1 F7), because the
  struct decode behind `validChatField` (`index.go:247-261`) turns a `null` boolean into `false` and drops
  unknown nested keys:
  - `image_model_unresolvable` must be the literal `true` or `false`;
  - a non-null `image_model_config` must hold every required key and no key outside the required and
    optional sets of the table above;
  - its `max_tokens` must be a JSON integer, not `null` (review r2 N10): a `null` decodes to 0 in Go
    (`index.go:63`), while Python refuses it (`canonical_index.py:119`). The other required keys are strings,
    and a `null` there decodes to the empty string, which the chat-field check already refuses;
  - then the decoded config passes the chat-field check with `ImageModelType`, as `enrich.go:186-190` does
    for the VLM slot.
  Only bytes Go itself marshalled reach this check today, so the gap could not be hit; the check keeps the
  two readers equally strict.
- Python: `read_request` (`canonical.py:134`) requires the eight keys and calls a new
  `read_image_slot(request)`, which holds the table's checks, the guard of section 6 and the refusal of a
  truthy `tenant_img2txt_id` on the task (D3, `task_tenant_img2txt_id`).

Goldens:

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/go_parse_request_image.json` (new): three requests built by `canonicalRange` for one fixture document: resolved (stub mode), unresolvable, and no default | a Go test in `internal/ingestion/forkrun` (new `figure_test.go`), with the regenerate switch `FORKRUN_UPDATE_GOLDEN=1` that `toc_test.go:116` uses for `go_toc_index_request.json` | Go: the same test compares byte for byte and passes each through `ValidateRequest`. Python: `vision_sidecar/test_canonical.py` passes each through `read_request` and checks the slot state it yields |

The parse result is unchanged: the descriptions are part of the fork's chunk content.

### 4.3 Resolution golden (not a wire, but the cross-boundary pin of D2)

| File | Written by | Read by |
|---|---|---|
| `vision_sidecar/testdata/image_default_resolution_cases.json` (new): per case the three model tables, the tenant's `tenant_img2txt_id` and `img2txt_id`, and the fork's outcome (`fork` config, or `fork_error` with the exception class) | `vision_sidecar/harness/gen_chat_resolution.py` with a new argument `image_default`, which runs the vendored `get_tenant_default_model_by_type(tenant, LLMType.VISION)` unchanged over its in-memory tables, as it does today for `image2text` (`:253`) | Go: `internal/ingestion/forkrun/chatmodel_test.go`, a new `TestImageDefaultConfigMatchesTheFork` beside `TestImage2TextConfigMatchesTheFork`. Python: a regeneration test that runs the generator and compares its output with the file, as `test_canonical_index_chat.py:769` does for the chat cases |

Go maps a case to its outcome from two fields the generator writes, as the image2text file has them today:
- `fork_error` set (any exception class): unresolvable, whatever the key looks like;
- `fork` set and `fork_payload: true`: refused by name (`ErrChatKeyPayload`);
- `fork` set and `fork_payload: false`: resolved with an equal config.

The second rule is what makes the check order of D2 testable: a case with a payload key and a broken `extra`
has `fork_error`, so Go must answer unresolvable, not the refusal.

## 5. Units

Each unit has one job. A dependency is drawn only where a unit reads another's output.

```
U1 verdict wire ──────────────┐
U2 Go resolver ───────────────┼──> U5 Go wiring ──> U8 oracle
U3 sidecar slot ──┬───────────┘
                  └──> U4 layers ─────────────────> U8 oracle
U6 RC-383 refusal (independent)
U7 documents (describes U1, U3, U4, U6 as built; no code dependency)
```

U5 reads U3 because the request golden it writes is checked by U3's `read_request` (pin S1).

U1, U2, U3 and U6 have no dependency on each other and can be built in parallel. They share no file except
`canonical.py` (U1 adds one function, U3 changes `read_request`) and `canonical_bootstrap.py` (U3 and U6 add
separate functions); the implementer builds them in one worktree in the order U1, U2, U3, U4, U6, U5, U7, U8.

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| **U1 verdict wire** | Carry `figure_description` from the fork's predicate to Go on both verdict wires, and stop refusing. | The records plan and admit already receive. | The key on the plan result and the admit verdict (4.1); `describes_figures` in `canonical.py`; `figure_verdict_cases.json`. | A side that does not send or accept the key fails its strict check: `plan_result` or `admit_result` (`BoundaryError`) in Python, `ErrResult` or a worker ended by `CheckAdmitAnswer` in Go. Nothing is defaulted. A partial deploy therefore fails every plan loudly (section 12). |
| **U2 Go resolver** | Resolve the tenant's image default in the fork's order (D2). | Tenant id, `TenantImg2TxtID`, `Img2TxtID`, the three model tables. | `ImageDefaultConfig` on `ChatModelResolver` and on `forkrun.Models` (8 implementers), with the four outcomes of D2; `image_default_resolution_cases.json`. | A store read error is returned as an error, never as unresolvable. A row shape the method does not know is a refusal by name, never a guess. |
| **U3 sidecar slot** | Read the slot, check it against the task, and make the fork's lookup, model construction and endpoint work from it. | The parse request (4.2), as hand-written fixtures in its own tests. | `read_image_slot` and the guard; `image_model_key`; `install_figure_adapters` in `canonical_bootstrap.py`; the endpoint admitted with `allow_endpoint`. | Any slot defect is a `BoundaryError` with a named code before isolation ends and before any parse work. A cloud request without its key file is `image_model_key` before any work. |
| **U4 error layers** | Give each of the four layers its decided behaviour (section 7). | U3's adapters. | The failure latch in `canonical.py`; the figure-job wrapper; the construction wrapper. | A failure inside a figure job is recorded and leaves the wait loop as the fork's own exception, so the queued jobs are cancelled and no worker stays blocked. If the carrier is swallowed anywhere, the latch is still read after `build` returns, so a recorded failure cannot end as a success. |
| **U5 Go wiring** | Ask for the model when the verdict says so, before any purge, and send the slot. | U1's verdict; U2's resolver. | `modelNeeds.figures`; `admittedModels.image` and `.imageUnresolvable`; `admitModels` and its four callers; `Request` fields set in `canonicalRange`; the run-only key check; the step-message note of D4; `go_parse_request_image.json` and both of its readers (the Go test and pin S1, which reads U3's `read_request`). | A verdict without a default name, a refusal by name, a bad stub URL or a missing cloud key ends the run or the admission before the purge. A verdict of `false` sends `null` and `false`. |
| **U6 RC-383 refusal** | Make the Docling fallback fail by its own name. | none | The two replaced functions (D7). | The replacement raises unconditionally; it has no partial state. |
| **U7 documents** | Record the contract. | U1, U3, U4, U6 as built. | The `CANONICAL.md` parse entry, `ADMIT.md`, the corrected comment, the register entry text for RC-383 (section 11). | none (prose) |
| **U8 oracle** | Compare a lab parse with the fork's on the same stub replies (section 10). | U5 deployed in the lab; the fork-side oracle. | An evidence directory under `docs/develop/audits/p_parsers_20261202/t1_oracle/`. | A stub miss, a differing chunk or a differing request-body digest fails the comparison; a partial run is kept as evidence and reported as failed, not retried silently. |

### 5.1 U3 in detail: where each adapter goes

`main` (`canonical.py:524-526`) becomes: `isolate()`, `read_request`, then `allow_endpoint` for the slot's
endpoint when a config is present, then `compute`. `load_chunk_service` calls
`install_figure_adapters(request)` after the existing `TenantService` patch (`canonical_bootstrap.py:476`):

| Fork call | Bound where | Adapter | Installed when |
|---|---|---|---|
| `resolve_model_config(tenant, VISION, name)` at `tenant_model_service.py:466` | read from `tenant_model_service`'s globals at call time | `tenant_model_service.resolve_model_config` is replaced by `image_lookup`. For exactly (this tenant, `vision` or `image2text`, the task's `img2txt_id`) it returns the slot's config plus `api_key` (from `image_model_key`) and `model_type: "vision"`, or raises `LookupError` when `image_model_unresolvable` is true. Every other call goes to the original function, so today's behaviour (`builtin_lookup`) is unchanged | config present or unresolvable |
| `LLMBundle(tenant, config, lang)` at `figure_parser.py:132` | `figure_parser`'s module global | `figure_parser.LLMBundle` is replaced by a wrapper that builds the real bundle and turns an `Exception` into `SideEffectDenied("image_model_construction")` (D4) | config present |
| `TenantLLMService.model_instance` and `TenantLangfuseService.filter_by_tenant` | class attributes, so every import-time binding sees them (r1 F6) | `canonical_index.install_model_construction` (`canonical_index.py:525-529`), unchanged | config present |
| `picture_vision_llm_chunk(...)` at `figure_parser.py:309` | `figure_parser`'s module global | the figure-job wrapper (section 7) | config present |
| the socket connect of the CV client | audit hook | `allow_endpoint(host, port)` from `api_base`; https defaults to 443, http to 80 (`canonical_index._model_endpoint`) | config present |
| `open("/run/secrets/image-model-api-key")` | audit hook (`canonical_bootstrap.py:201-206`) | the path joins canonical mode's own read set (`_MODE_READS`, the pattern of `QUERY_READS`, `:74`), so no other mode can read it | canonical mode (read only in cloud mode) |

Without a config and without the unresolvable flag nothing is replaced, as `install_chat_adapters` does
(`canonical_index.py:710-721`). The provider's CV class is the fork's own, chosen by `llm_factory`.

**Every reader of a replaced name.** A module attribute is seen by every function of that module, so each
other reader is listed with what keeps it out of reach. `read_request` admits only a naive or general PDF and
an EPUB (`canonical.py:163-164`, `unsupported_parser`).

| Replaced name | Readers | In scope? |
|---|---|---|
| `tenant_model_service.resolve_model_config` (module global) | One in-module reader: `get_tenant_default_model_by_type` (`:466`). Its callers on any type other than VISION, and every lookup that does not match the triple, fall through to the original. Other modules (`naive.py`, `picture.py`, `chunk_post_processor.py`) bound the original function at import and are not affected | The VISION default call from `figure_parser.py:131`: in scope. From `naive.py:376` (MinerU branch): unreachable after D7. From `naive.py:656` (Mistral OCR layout): refused, `unsupported_parser_model` |
| `figure_parser.LLMBundle` | Four wrappers: docx (`:60`), xlsx (`:89`), PDF (`:132`), docx-naive (`:175`) | PDF wrapper, called from `naive.py:273`: in scope. The others are called from `book.py:92`, `manual.py:285`, `:308`, `paper.py:205`, `one.py:95`, `table.py:93` and the docx branch `naive.py:1338`: all refused by `unsupported_parser`. **Binding on later units:** when a parser branch that uses one of them is admitted, the construction wrapper applies D4's deviation there too; that unit must confirm or narrow it |
| `figure_parser.picture_vision_llm_chunk` | `VisionFigureParser.process` (`:309`) and the docx-naive wrapper's own worker (`:201`) | `:309`: in scope. `:201`: refused as above; the wrapper would give that path the same no-hang behaviour when it is admitted |
| `naive.by_mineru`, `naive.by_paddleocr` | D7 lists them | fallback loop in scope; the rest refused |
| `TenantLLMService.model_instance`, `TenantLangfuseService.filter_by_tenant` | every `LLMBundle` construction in the process | In parse mode the only construction that can be reached is the image model's; `executor.LLMBundle` stays `deny` (`canonical_bootstrap.py:453`) |

The figure path uses no LLM cache (`ENUMERATION.md`, r1 Q3), so T1 adds no cache transport.

## 6. The new guard and every producer it reaches

**The guard** (`read_image_slot`, code `figure_inputs`): with `d = describes_figures(task)`,

- a config and `image_model_unresolvable: true` together are refused;
- `d` must equal "a config is present or `image_model_unresolvable` is true". A flag of `true` on a task that
  does not describe figures is refused like a config on one.

`read_image_slot` also refuses a truthy `tenant_img2txt_id` on the task (D3). Its only producer is `forkTask`,
which does not send the key.

So a document that describes figures always arrives with a decision from Go, and a document that does not
never carries a model. This is the parse-side check r2 R2-2 asked for; it replaces the incidental
`builtin_lookup` denial as the thing that keeps the path closed. `_read_chat_config` checks TOC the same way
(`canonical_index.py:86-93`, `toc_inputs`).

The guard can fail a parse, so every producer of a parse request is listed. `grep` for the schema literal, for
`visioncanonical.Request{`, for `bytes_b64` and for `read_request` / `load_chunk_service` callers found these:

| Producer | Reach | In scope? |
|---|---|---|
| `Runner.canonicalRange` (`runner.go:526`), the only non-test producer. Reached from `run` directly and through the look-ahead (`lookahead.go`), and its `build` closure rebuilds the request after an admission release (`runner.go:522-527`, `:548`) | all lab parses | **In scope (U5).** The slot is set inside `build`, so the rebuilt request carries it too |
| The four `admitModels` callers | they produce the model decision, not the request | `run`: in scope. `admitResources`: in scope (decision only; it sends no parse request). `PrepareEnrich` and `VisualGraphInput`: pass `figures: false`; they build enrich and visual-graph requests, which `read_request` never reads |
| `validate_test.go` `testRequest()` (`:27-33`), also used by `roundtrip_manual_test.go:100` and `source_name_test.go` | Go `ValidateRequest`; the manual round trip also reaches `read_request` | **In scope.** It marshals the `Request` struct, so it gains `null` and `false` with the struct; its task has no `img2txt_id`, so the guard holds |
| `vision_sidecar/test_canonical.py` `read` helper (`:85-86`) and its request fixture | `read_request` | **In scope (U3).** The fixture gains the two keys; this is where the guard pins live |
| `vision_sidecar/test_canonical_index_language.py:318` | calls `load_chunk_service` with its own request dict, not `read_request` | **In scope (U3).** `install_figure_adapters` reads the two keys, so the fixture gains them |
| `EPUB_PARSE`, a script string in `test_canonical.py:984` run at `:1012` and imported by `test_canonical_index_vision.py:27` (run at `:1206`, `:1284`); neither index tool sees it (review r1 F8) | builds a parse request and reads it through `read_request` | **In scope (U3).** Its request gains `null` and `false` (an EPUB never describes figures) |
| `test_canonical.py:770-797` (`canonical_main`, the failure-document tests) | pipes a fixture request into `main` | **In scope (U3).** The fixture gains the two keys |
| `test_canonical_index_vision.py:219-221` | pads a `fork-canonical.v2` body to test the input caps and expects `envelope_fields` or `input_limit` | In scope only as a check: the padded body has neither key set and must keep failing with the same codes |
| Go fakes that decode a parse request: `runner_test.go:93` (calls `ValidateRequest`), `lookahead_test.go:143-145`, `admission_entries_test.go:185-197`, `large_source_test.go:53`, `record_manual_test.go:63`, `vision_replay_manual_test.go:153` | readers, not producers; they receive `canonicalRange`'s request | Covered by U5. `runner_test.go:93` validates strictly; the others decode into their own structs and ignore extra keys |
| `internal/ingestion/forkrun/testdata/fork_canonical_docling_outline.json` | a parse **result** (its keys are `schema` … `chunks`, `objects`, `document_metadata`, `executed`) | Excluded: not a request; the result shape does not change |
| `vision_sidecar/test_canonical_plan.py:919`, `:928` | run `canonical.py` with a plan request | Excluded: plan schema, dispatched to plan mode (`canonical.py:515`) |
| `vision_sidecar/test_canonical.py:716-860` | run `canonical.py` as `__main__` in index mode | Excluded: index schema |
| `vision_sidecar/harness/` | no file there builds a `source.bytes_b64` request (`grep -l bytes_b64` matches none) | Excluded |
| `harness/oracle_run.py` | runs the fork's `TaskHandler` against real stores; never calls `read_request` or `load_chunk_service` | Excluded |
| `.runtime/q1e/oracle/<id>/vision_sidecar/` (two directories) | frozen copies of the sidecar tree with their own `canonical.py` | Excluded: they never run this tree's reader |

Goldens the guard reaches: only the new `go_parse_request_image.json`. No existing golden holds a parse
request.

A second, smaller guard is new on the Go side: `admitModels` fails when the verdict is `true` and the default
name is empty. Its producers are the two callers that set `figures` (`run`, `admitResources`);
both take the name from the same `Defaults` row that fed the verdict's `chunking_config.img2txt_id`
(`runner.go:900`), so it can fail only if the row changed between the two reads of one request.

## 7. The four error layers

| Layer | Fork behaviour | Lab behaviour in T1 | Followed or deviated |
|---|---|---|---|
| 1. The default cannot be resolved or built (`figure_parser.py:130-135`) | Silent parse without descriptions | No default, or unresolvable rows: the same silent skip, made visible in Go's log and step message. Resolved but not buildable: the document fails with `image_model_construction` | Followed for the first two; deviated for the third (D4) |
| 2. A provider error on one figure (`picture.py:202-203`, `callback(-1, str(e))`) | The document fails; production cancels the task | The document fails with `parser_failure` and the fork's message in the failure document. No hang | Followed |
| 3. Any other `Exception` out of `VisionFigureParser` (`figure_parser.py:164-165`) | `callback(0.8, "Visual model error: … Skipping figure parsing enhancement.")`; the document keeps its figures without descriptions | The same; the lab's `progress` ignores a non-negative progress | Followed |
| 4. A `BaseException` inside a figure job (lab only: a denial from the audit hook, or any `SideEffectDenied`) | Does not exist in production | The document fails with the denial's own code (for example `side_effect_denied`). No hang | New, lab only |

### 7.1 Why layers 2 and 4 hang today (chain verified in source, not executed)

1. A figure job runs as `process` inside the `@timeout` thread (`figure_parser.py:291`, `connection_utils.py:36-49`).
2. Layer 2: `picture.vision_llm_chunk` catches the provider's `Exception` and calls `callback(-1, …)`. The lab's
   `progress` raises `SideEffectDenied("parser_failure")` (`canonical.py:341-346`), a `BaseException`. Layer 4:
   the audit hook raises `SideEffectDenied` inside the same thread.
3. The thread's `except Exception` (`connection_utils.py:43`) does not catch it. The thread ends and puts
   nothing on its queue.
4. The pool worker waits on `result_queue.get()` without a bound (`:55`). Its future never completes.
5. The chunk thread loops in `wait(pending, timeout=1.0)` (`figure_parser.py:320-325`), calling
   `callback(0.75, "")` each second; the lab's `progress` ignores it.
6. Nothing ends the parse before the 80-minute alarm. INFERRED: the alarm does not end the process either,
   because the chunk thread is still inside the one-worker pool that `thread_pool_exec` waits for, so the Go
   parent's kill at 81 minutes is what ends it. This last step is the part only an execution can settle.

**A second hang point: the interpreter exit (review r1 F2).** Even if the chunk thread left the loop some
other way, the pool worker of step 4 is still blocked. `canonical.py` ends with `raise SystemExit(main())`
(`:554`), and the interpreter then joins the `shared_executor` workers (INFERRED from CPython's
`concurrent.futures` exit handler; not executed). `main` would already have written its code line, but the
process would not exit, and Go waits for the exit (`caller.go:84-104`) until its own timeout. A fix that only
gets the chunk thread out of the loop is therefore not enough: no worker may stay blocked. A test child must
exit normally, never through `os._exit`.

No pin of this design observes the exit join by itself (review r2 N5). Under the hang pins' mutation the
loop spins and `main` never returns, so the child never reaches the exit. The join stays INFERRED. The design
does not rely on it either way: with the wrapper, no worker is left blocked.

### 7.2 The mechanism (U4)

**A failure latch in `canonical.py`**, replacing the separate `FAILURE_MESSAGE` global (`:313-338`):
- `record_failure(code, message=None)`: thread-safe. The first call wins and stores the code and its
  message together as one record; a later call changes neither (review r2 N4). Today a negative `progress`
  overwrites `FAILURE_MESSAGE` every time (`canonical.py:316-328`), so with several figure jobs failing, the
  code of one failure could leave with the message of another. The message keeps its present treatment
  (`str`, cut at 2,000 characters, never raises).
- `raise_recorded_failure()`: raises `SideEffectDenied(code)` when a failure is recorded.
- `compute` (`canonical.py:400-407`) calls `raise_recorded_failure()` when `build` raises an `Exception` and
  again after `build` returns. These two calls are the only places where the latch decides control flow.
- `failure_document(code)` returns the recorded message only when the recorded code is the code `main` is
  about to report (`canonical.py:531-545`); otherwise there is no document. Code and message on the wire
  therefore always come from one failure. Go reads the message only beside a code (`caller.go:119-121`).
- `progress`: a negative progress calls `record_failure("parser_failure", msg)` and raises
  `SideEffectDenied("parser_failure")`, as today. It writes the latch but does **not** read it: what it
  raises never depends on an earlier record (review r1 F1). The fork's
  wait loop calls `callback(0.75, "")` each second and guards its cancel of the queued jobs with
  `except Exception` (`figure_parser.py:326-329`). A `BaseException` raised from that callback would leave
  the loop without the cancel: the queued jobs would still run, each a provider call, and the exit join
  would wait for them.

**The figure-job wrapper**, installed as `figure_parser.picture_vision_llm_chunk`. It runs inside the
`@timeout` thread and calls the fork's function with the arguments it was given, the fork's callback
included:
- a `BaseException` that is not an `Exception` out of the fork's function: `record_failure(<its boundary
  code>)`, then raise `TaskCanceledException`. Layer 2 arrives here as the `SideEffectDenied("parser_failure")`
  that the lab's `progress` raised from `callback(-1, …)`, with the message already recorded; layer 4 arrives
  as the denial itself;
- everything else is the fork's: the wrapper has no other branch. An ordinary `Exception` does not normally
  leave the fork's function at all, which catches it and calls `callback(-1, …)` (`picture.py:202-203`).

**What then happens**, each step being the fork's own code:
1. The `@timeout` target queues the `TaskCanceledException`; the pool worker re-raises it; no thread stays
   blocked.
2. `future.result()` raises it in the wait loop; the fork cancels the jobs that have not started
   (`figure_parser.py:326-329`) and re-raises.
3. `vision_figure_parser_pdf_wrapper` and `run_chunking` pass it on unchanged (`figure_parser.py:162-163`,
   `chunk_builder.py:123-124`).
4. `compute` sees an `Exception` with a recorded failure and raises `SideEffectDenied(code)`. `main` writes
   the code and, for `parser_failure`, the failure document, as today.
5. If any handler on the way swallowed the carrier, the check after `build` still ends the parse with the
   recorded code. The parse then runs to its end first; no known handler does this.

The carrier is the only exit from the wait loop, and it goes through the fork's own `except Exception`, so
the queued jobs are cancelled on every interleaving: whichever future the loop looks at first, the failed
job's future is in `pending` or `done` until its `result()` raises. Pin L-cancel (section 9.5) executes one
interleaving where another job completes first.

Figure jobs already running when the first one fails finish their own request; they are not interrupted (the
same in production, where the cancelled task's other threads also run on). The exit join waits for them: at
most ten provider calls, each bounded by the client's own timeout.

**Named residual.** A `BaseException` raised in `process` outside the wrapped function (prompt rendering,
logging) would still leave a worker blocked. No call there is known to raise one: the prompt templates are
read from under `/sidecar`, which the audit hook admits. The Go parent's 81-minute kill remains the bound for
that case.

### 7.3 Pins that execute the hang

The T0 residual says the hang was never executed. Two pins execute it, and the implementer runs both **before**
adding the wrapper, to record the hang as observed (the pin must fail by timeout on the unadapted tree):

The first version of these pins called the vendored wrapper directly with the lab's `progress`. That cannot
work (review r1 F2): the fork's callback is `partial(progress, task_id, from_page, to_page)`
(`task_context.py:283-289`; `test_canonical.py:319`), so a raw `progress(-1, msg)` binds -1 to `task_id`, and
the `canonical: <code>` line and the failure document are written by `compute` and `main`
(`canonical.py:400-407`, `:531-545`), which a direct call never reaches.

- **The child is the real entry.** A launcher script in the test module runs `canonical.py`'s `main` on a real
  `fork-canonical.v2` request from stdin (a DeepDOC task with a resolved slot in stub mode) and ends with
  `raise SystemExit(main())`, never `os._exit`. `test_canonical.py:770-797` runs `main` the same way. So the
  request reader, `load_chunk_service`, `TaskContext`'s callback binding, `run_chunking`, the figure chain,
  the latch, `compute`, `main` and the interpreter exit are all the real ones.
- **Two stand-ins, both outside the code under test**, installed by the launcher after `load_chunk_service`
  returns:
  - the layout parser: `rag.app.naive.Pdf` (read from the module globals by `by_deepdoc` when no `pdf_cls` is passed, `naive.py:269-270`)
    is replaced by a class that returns one text section and the figure items of the pin, so the pin does
    not depend on layout detection or its models. `naive.chunk` passes no `pdf_cls` (`naive.py:1384-1398`;
    `chunk_builder.py:108-119` passes none either), so `Pdf()` is what `by_deepdoc` builds. The stand-in
    is returned as `pdf_parser` and used after parsing, so it must also offer `crop(text, need_position=True)`
    and `remove_tag(text)` (`rag/nlp/__init__.py:970-972`, reached from `naive.py:1661`; review r2 N6);
  - the provider. L2: a local HTTP server in the parent that answers 500 to `/v1/chat/completions`; the
    slot's `api_base` is its loopback URL, so the fork's own CV class and client raise. L4: the CV class's
    `describe_with_prompt` raises `SideEffectDenied("side_effect_denied")`, as the audit hook does for an
    unlisted host.
- **Bound.** The parent waits with `communicate(timeout=120)`. On expiry it kills the child and fails with
  "figure job hung". The bound must be a hard kill by the parent, because a hung child cannot report its own
  hang.
- **Expected.** The child exits by itself with status 1; stderr is `canonical: parser_failure` (L2) or
  `canonical: side_effect_denied` (L4); for L2, stdout is the failure document with the provider error's text.
- **Mutation, the same for both pins:** remove the wrapper's `BaseException` branch. The exception then
  leaves the `@timeout` thread, the wait loop spins (`progress` no longer offers another way out) and the
  child is killed at the bound.
- **L-cancel, the interleaving pin (review r1 F1, r2 N1).** Same launcher, 30 figures, a local server that
  counts requests and gates its replies:
  - The first request to arrive (A) is answered 200 at once.
  - The second to arrive (B) is answered **400**, and only after A's reply has been written. The SDK does not
    retry a 400: its retry rule covers 408, 409, 429 and 500 and above (`BaseClient._should_retry`, read in
    the lab ingestor's `/lab-python`, where `openai.__version__` is 2.41.0), and the fork builds its client
    with the SDK's default retry count (`cv_model.py:770-778`). A 500 here would be retried and the retry
    could succeed, so no failure would be raised at all.
  - Every other request is held. The server releases them 3 s after it wrote B's reply and answers 200. The
    order is fixed by the server's gate, not by arrival times.
  - Expected: the child exits within the bound with `parser_failure` and B's error text in the failure
    document, and the server saw fewer than 30 requests. The ten workers start ten jobs; the workers freed by
    A and B can each pick up one more before the cancel; so the assertion is "at most 14 requests".
  - Unobserved until run: whether 3 s is enough for the loop to cancel before the release. The implementer
    confirms it by the count and widens the gate if not; the count must stay well under 30 either way.
  Mutation: put the first design back, that is, the wrapper records
  the failure and returns `""`, and `progress` raises on a recorded failure. The loop then leaves through
  `callback(0.75, "")` without the cancel and the server sees all 30.
- The full-pipeline counterpart is oracle run O4 (section 10): a stub `http500` rule on a lab ingest, with a
  bounded wait in the driver.

## 8. RC-383: reach, evidence and decision

Decision D7: refused by name (`docling_fallback`) in T1; fixed by the named follow-on T-OCR.

**Reach** (production, read-only, 2026-12-02; every statement ran through `harness/q1e_prod_ro.sh`):

| # | Statement (abbreviated; `D` = `JSON_UNQUOTE(JSON_EXTRACT(d.parser_config, '$.layout_recognize')) = 'Docling' AND LOWER(d.name) LIKE '%.pdf'`) | Result |
|---|---|---|
| Q1 | `SELECT id, img2txt_id, tenant_img2txt_id, llm_id, tenant_llm_id FROM tenant WHERE img2txt_id <> ''` | 3 tenants (section 2) |
| Q2 | `SELECT tenant_id, provider_name, COUNT(*) FROM tenant_model_provider WHERE LOWER(provider_name) IN ('mineru','paddleocr') GROUP BY …` | MinerU: 4 tenants (`18ae692a`, `23371364`, `3d85f46a`, `70fa9bbd`). PaddleOCR: none |
| Q3 | model, provider and instance rows of the five default ids, with `JSON_VALID(i.api_key)`, `JSON_KEYS` and `extra.base_url` only | section 2; all keys plain |
| Q4 | `… FROM tenant_model_provider p JOIN tenant_model_instance i … LEFT JOIN tenant_model m … WHERE p.provider_name = 'MinerU'` | each tenant: instance `mineru-from-env`, active, with two active OCR models (type bit 64) |
| Q5 | `SELECT k.tenant_id, d.parser_id, COUNT(*), SUM(d.status='1'), COUNT(DISTINCT d.kb_id) FROM document d JOIN knowledgebase k … WHERE D GROUP BY …` | `18ae692a`: naive 873 (869 active, 9 datasets); book 1,095 (1,094 active, 3 datasets). No other tenant |
| Q6 | layout distribution over naive and general PDFs | DeepDOC 7,350 (7,341 active); Docling 873 (869); absent 26; VLM layout 7; MinerU layouts 4 |
| Q7 | `JSON_KEYS(i.api_key)` of the MinerU instances | a JSON object of `MINERU_BACKEND`, `MINERU_APISERVER`, `MINERU_OUTPUT_DIR`, `MINERU_SERVER_URL`, `MINERU_DELETE_OUTPUT` |
| Q8 | `SELECT d.run, COUNT(*), SUM(progress_msg LIKE '%Fallback parser engaged%'), SUM(progress_msg LIKE '%rejected as invalid%') FROM document d WHERE d.parser_id IN ('naive','general') AND D GROUP BY d.run` | run 0 (never parsed): 766; run 3 (done): 106; run 4 (failed): 1. No trace in any |
| Q9 | `… FROM task WHERE progress_msg LIKE '%Docling%'` with the three message patterns | 1,278 tasks of 94 documents; rejected 0, fallback engaged 0, no fallback available 0 |
| Q10 | the same patterns over all tasks of the Q5 naive documents | 3,579 tasks of 106 documents; 3,340 done, 239 failed; rejected 0 |
| Q11 | failed tasks of those documents with `'%Docling%'`, with an invalid-input pattern, with `'%cancel%'`; `MAX(CHAR_LENGTH(progress_msg))` | 0, 0, 4; longest message 3,000 characters |
| Q12 | documents of tenant `23371364` | none |

What this shows:
- **Admitted-path reach: 869 active naive Docling PDFs, all in tenant `18ae692a`.** The 1,094 book documents
  are refused by `parser:` and are not on the admitted path (r2 R2-5c).
- **That tenant has MinerU configured.** In production a rejected PDF would therefore be parsed by MinerU, not
  failed. In the lab it fails. Refusing is a real loss of behaviour for a rejected document, not a no-op.
- **Rejection evidence: 0 traces in the 106 documents parsed so far** (3,579 task rows). This is not a rate for
  all 873: 766 documents have never been parsed.
  - Caveat: task messages are capped (the longest is exactly 3,000 characters), so an early "rejected as
    invalid" line of a long task can have been cut. A rejection without a working fallback ends the task with
    the "no OCR parser fallback was available" text as its last message, and none of the 239 failed tasks has
    it.
- The Docling rejection rate therefore stays unmeasured for the unparsed 766. Open question Q3.

**T-OCR (follow-on, not designed here).** One job: an OCR model slot in parse mode. It must cover provider
discovery (`get_first_provider_model_name`, an ORM read today), the `ensure_mineru_from_env` path (which writes
provider rows in the fork), MinerU model construction from a JSON key payload, the route to the MinerU server,
and the MinerU branch's own VISION default (`naive.py:376`). It lifts RC-383 and the four MinerU-layout
documents (`ENUMERATION.md`, parser branch 6) together.

## 9. Pin table

Input shapes against code paths, one pin per cell. Commands: Go unit pins run with
`bash build.sh --test ./internal/visioncanonical/... ./internal/ingestion/forkrun/...`. "host" is the named
file under the host pytest command of `vision_sidecar/README.md` ("Offline boundary checks"); "lab" is the
module in the lab-runtime suite of the same README, one module per process. No host pytest over the whole of
`vision_sidecar/`. A new lab module `test_canonical_figure.py` joins the README's module list (43 becomes 44).

Existing tests that pin the refusal are rewritten to pin the verdict, not kept:
`test_canonical_plan.py:536`, `:700-706`, `:761` and `test_canonical_admit.py:205`.

### 9.1 Verdict (U1): document shape × tenant default

| Pin | Input | Path | Expected | Tier, file | Mutation that must fail it |
|---|---|---|---|---|---|
| V1 | DeepDOC PDF, default set | `describes_figures`, `plan`, `judge` | `figure_description: true`; `refused` has no `figure_description` | lab, `test_canonical_plan.py`, `test_canonical_admit.py` | re-add the refusal in `admission`; or return `False` from the predicate |
| V2 | EPUB, default set | same | `false` | lab, same | drop `not epub` |
| V3 | Docling PDF, default set | same | `false` | lab, same | drop the layout test |
| V4 | DeepDOC PDF, default unset (`""` and `null`) | same | `false` | lab, same | drop the emptiness test |
| V4b | DeepDOC PDF, default of spaces only | same, then R7 and L1b | `true` (the fork's truthiness, D1); Go resolves it as unresolvable; the parse skips the descriptions | lab, same; unit for the Go half | strip the name in the predicate |
| V5 | DeepDOC PDF, `layout_recognize` absent, default set | same | `true` (absent means DeepDOC) | lab, same | change the default of `.get("layout_recognize", "DeepDOC")` |
| V6 | a record outside the boundary | `not_judged`, `check_verdict` | `invalid` set, `figure_description: false`; a `true` beside `invalid` is `admit_result` | lab, `test_canonical_admit.py` | drop the key from the invalid rule |
| V7 | plan result and verdict JSON | `planEnvelope`, `validatePlanResult`, `checkVerdict` | without the key, with `null`, or with a non-boolean: `ErrResult` / "verdict keys" / "verdict types" | unit, `plan_test.go`, `admit_test.go` | keep `len(m) != 11`; drop the key from `verdictKeys` or from the non-null list |
| V8 | `figure_verdict_cases.json` (V1 to V5 as cases) | both sides | Python recomputes equal; Go validates and decodes the same flag | lab + unit | change the key's spelling on one side |

### 9.2 Go resolver (U2): tenant default shape

All in `chatmodel_test.go` (unit), driven by `image_default_resolution_cases.json`.

| Pin | Input | Expected | Mutation that must fail it |
|---|---|---|---|
| R1 | default unset | unresolvable | return a config for an empty name |
| R2 | `tenant_img2txt_id` names an active row with the vision bit (bits 8, 9, 13) | resolved by id; `model_type` `"vision"`; `ref` is the name | use `image2TextLane`'s `"image2text"` |
| R3 | no id; composite name `model@instance@provider` | resolved through the provider-instance step, catalog `max_tokens` | skip the provider-instance step |
| R4 | stale id (no row, disabled, wrong bits), name resolves | resolved by name | return unresolvable on the id's `LookupError` |
| R5 | id row with a non-JSON `extra` (the fork raises `JSONDecodeError`), name would resolve | unresolvable; the name is not tried | fall back to the name on every id error |
| R6 | name whose model row has the chat bit only | unresolvable (no chat fallback for VISION) | reuse `fromProviderInstance`'s image2text/chat fallback |
| R7 | nothing resolves (unknown provider, instance or model; a name without `@`) | unresolvable | return a refusal by name |
| R8 | key stored as a payload, rows otherwise valid (`fork` set, `fork_payload: true`) | refused by name (`ErrChatKeyPayload`) | wrap it as unresolvable |
| R8c | id step: payload key and a non-JSON **instance** `extra` (`fork_error: JSONDecodeError`) | unresolvable, not the refusal (D2 check order) | test the key payload before decoding `extra` |
| R8d | id step: payload key and a non-JSON **model** `extra` (`fork_error: JSONDecodeError`) | unresolvable, not the refusal | the same |
| R8e | provider-instance step: payload key and a non-JSON **instance** `extra` (`fork_error: JSONDecodeError`) | unresolvable, not the refusal | the same |
| R8f | provider-instance step: payload key and a non-JSON **model** `extra` (the fork uses `{}` and returns a config, `fork_payload: true`; review r2 N3) | refused by name (`ErrChatKeyPayload`) | treat a non-JSON model `extra` as an error in this step |
| R8b | id row whose provider belongs to another tenant, name resolves | resolved by name (the fork's `LookupError`) | refuse by name |
| R9 | a store read fails | an error that is neither unresolvable nor a refusal | wrap read errors as unresolvable |
| R10 | default instance name with exactly one active instance | resolved (the fork's single-instance fallback, `tenant_model_service.py:495-513`) | require an exact instance name |
| R11 | `tenant_img2txt_id` unset; `img2txt_id` holds a `tenant_model` id (review r1 F11) | resolved by the name step's own by-id try (`tenant_model_service.py:518-520`); `ref` is that id | send a name without `@` straight to "unresolvable" |
| R12 | provider-instance step, catalog `max_tokens` of 0 for the model | resolved with `max_tokens` 0, as the chat lane (`chatmodel.go:251-260`); no `ErrCatalogMaxTokens` on this lane | refuse a catalog 0 |

### 9.3 Go wiring (U5): verdict × outcome × mode × provider

All unit, `internal/ingestion/forkrun` (`figure_test.go`, `admit_test.go`, `runner_test.go`).

Every run pin that says "before the purge" (A4, A5, A6) uses a fixture with a prior ledger row, as
`TestRunnerPurgesAPriorRunOnlyAfterAdmission` does: the run purges only with a prior ledger or a purge-open
row (`runner.go:370-383`), so without one the "after the purge" mutations would not bite (review r1 F5).

| Pin | Input | Expected | Mutation that must fail it |
|---|---|---|---|
| A1 | verdict `false` | the image resolver is never called; request has `null`, `false` | resolve whenever the default is set |
| A2 | verdict `true`, resolved, stub mode | slot with the stub URL and `mode: "stub"` | skip `ChatEndpoint` |
| A3 | verdict `true`, unresolvable | admitted; request has `null`, `true`; step message carries the note | treat unresolvable as a refusal |
| A4 | verdict `true`, refused by name; a prior ledger row exists | run: error, purger not called. Admit: a refusal reason for that document | call `admitModels` after the purge |
| A5 | verdict `true`, default name empty | error before the purge | drop the check |
| A6 | verdict `true`, resolved, cloud mode, no image key file | the run fails before its own purge (the API-side gap of D8 is not pinned; it is recorded) | move the key check after the run's purge; or read the chat key file |
| A7 | same provider: chat and image are one row; TOC and figures both needed | two slots from one row, each with its own `ref`; cloud mode needs both key files | reuse the chat slot for the image |
| A8 | different providers: chat on one endpoint, image on another; cloud mode with the image key only, figures needed, no TOC | admitted; the chat key file is not required | require the chat key for an image-only document |
| A9 | the admission releases and rebuilds the request (`build` closure) | the rebuilt request carries the same slot | set the slot outside `build` |
| A10 | `PrepareEnrich`, `VisualGraphInput` | no image resolution, results unchanged | pass `figures: true` |
| G1 | `go_parse_request_image.json` | byte-equal; each passes `ValidateRequest` | rename a key |
| A11 | verdict `true`; the image resolver's store read fails | run: an error that is not `ErrNotAdmitted`, purger not called. Admission (`admitResources`): that document's refusal reason carries the read error's text, as for the other lanes today (D2, recorded deviation); never an admitted document with the unresolvable flag | map a read error to unresolvable |
| G2 | request with a config and `image_model_unresolvable: true`; `model_type` `"image2text"`; a missing key | `ErrRequest` | drop the check |
| G3 | raw request bytes with `image_model_unresolvable: null`; with an unknown key inside the config; with a required config key missing; with `max_tokens: null` (review r1 F7, r2 N10) | `ErrRequest` for each | check only the decoded struct |

### 9.4 Sidecar slot and guard (U3)

Host, `vision_sidecar/test_canonical.py`.

| Pin | Input | Expected | Mutation that must fail it |
|---|---|---|---|
| S1 | the three requests of `go_parse_request_image.json` (lands with U5, which writes the file) | accepted; states resolved, unresolvable, none | rename a key |
| S2 | DeepDOC task with a default, no config, flag `false` | `figure_inputs` | drop the guard |
| S3 | a config on an EPUB task, on a Docling task, and on a task without a default | `figure_inputs` (three cases) | compute the predicate from the slot instead of the task |
| S4 | a config and flag `true` | `figure_inputs` | drop the exclusivity test |
| S5 | `ref` different from the task's `img2txt_id` | `image_model_ref` | drop the comparison |
| S6 | `model_type` `"image2text"` or `"chat"` | `image_model_type` | accept the chat types |
| S7 | `api_key`, `api_key_payload`, `id` in the config | the three named codes | drop a name |
| S8 | empty `api_base`; a scheme other than http or https | refused | accept an empty base |
| S9 | cloud mode without the key file, and with an empty file | `image_model_key` before any work | defer the read |
| S10 | stub mode with a key file present | the placeholder is used; the file is not opened | read the file in stub mode |
| S11 | each key file | the image key is read only from its own path, the chat key only from its own | point `image_model_key` at the chat file |
| S12 | a task with a truthy `tenant_img2txt_id` (review r1 F9) | `task_tenant_img2txt_id` | drop the refusal |
| S13 | `image_model_unresolvable: true`, no config, on an EPUB task and on a task without a default (review r1 F11) | `figure_inputs` | test only the config against the predicate |

### 9.5 Adapters and layers (U3, U4, U6)

Lab, new module `vision_sidecar/test_canonical_figure.py`, except where noted. The E pins call the adapters
directly. The F and L pins run the launcher of section 7.3: the real `main` on a real request, with the two
stand-ins named there (the layout parser's output and the provider), a normal child exit and a hard kill by
the parent at 120 s.

| Pin | Input | Expected | Mutation that must fail it |
|---|---|---|---|
| E1 | lookups through the adapter: the exact triple; another tenant; another type; another name; a layout label | the config; the original function's result for all others (`unsupported_model_lookup` or the fork's `LookupError`) | answer any reference |
| E2 | a connect to the slot's endpoint and to another host | admitted; `side_effect_denied` | allow every host |
| E3 | a resolved slot and a local server | the real `LLMBundle` builds (no ORM, no Langfuse call) and one `describe_with_prompt` returns the server's text | skip `install_model_construction` |
| F0 | DeepDOC range without tables or figures, slot resolved | no lookup and no model call (`figure_parser.py:125-126`); chunks as without a slot | resolve the model before the fork asks |
| F1 | two figures, slot resolved, local server that answers by the prompt's context text | each description prepended to its own figure's text | make `image_lookup` raise `LookupError` for a resolved slot (the figures then keep no description) |
| L1a | no default | figures unchanged, no model call, no failure, exit 0. The fork raises "No default" before any lookup (`tenant_model_service.py:458-459`), so the lab code on this path is `TenantRow` and `tenant_lookup` only | drop `img2txt_id` from `TenantRow.FIELDS` (the read then ends in `tenant_field`) |
| L1b | unresolvable | the same; the adapter raised `LookupError` | raise `SideEffectDenied` from the adapter |
| L1c | resolved, `llm_factory` without a CV class | `image_model_construction` | remove the `LLMBundle` wrapper |
| L2-hang | the provider answers 500 on a figure (section 7.3) | the child exits by itself within the bound, status 1, `canonical: parser_failure`, the provider error's text in the failure document | remove the wrapper's `BaseException` branch (the wait loop then spins and the child is killed) |
| L3 | the provider answers 200; one figure's description rows are strings held in a `list` subclass whose first iteration raises `RuntimeError` and whose later iterations are normal. The first iteration is the fork's join after the model call (`figure_parser.py:322-324`), in the chunk thread and outside the wrapper; the fork answers with `callback(0.8, "Visual model error: … Skipping figure parsing enhancement.")` (`:164-165`) and keeps the original tables, whose rows are still strings, so tokenisation goes on (the first version's non-string row broke it later and ended as `parser_failure`, review r2 N2) | exit 0, chunks returned, the figure keeps its text without a description, and the "Visual model error" message was seen by a pass-through recorder that the launcher puts on `canonical.progress` (it writes each call to a file under `/tmp`) | **None.** Layer 3 has no lab branch of its own: the wrapper has one branch, for a `BaseException`, and this exception never passes through it. L3 is a characterisation pin of the fork's behaviour under the lab adapters; the asserted message is what shows the layer-3 path ran. INFERRED: that `str.join` iterates a `list` subclass through its `__iter__`, and that nothing iterates the rows earlier; if the message is not seen, the trigger is wrong and the pin is reworked, not weakened |
| L4-hang | `SideEffectDenied` inside a figure job (section 7.3) | the child exits by itself within the bound, status 1, `canonical: side_effect_denied` | the same mutation as L2-hang |
| L-cancel | 30 figures; the server answers the first request 200, then the second 400 (not retried by the SDK), and holds the rest until 3 s after that (section 7.3) | exit within the bound, `parser_failure` with the 400's text, at most 14 requests at the server | put the first design back: the wrapper returns `""` after recording, and `progress` raises on a recorded failure |
| L5 | a recorded failure whose carrier is swallowed; `build` returns chunks | `compute` raises the recorded code (host, `test_canonical.py`, with the fake build) | remove the check after `build` |
| L6 | a failure is recorded, then `progress` is called with a non-negative progress through the fork's binding `partial(progress, task_id, from_page, to_page)` | no raise: `progress` does not read the latch (host, `test_canonical.py`) | add a latch check to `progress` |
| L7 | `record_failure("side_effect_denied")`, then a negative `progress` with message "B"; and the reverse order with messages "A" then "B" (review r2 N4) | first case: the record stays `side_effect_denied` without a message, and `failure_document("parser_failure")` is `None`. Second case: the record is `parser_failure` with "A", and the document carries "A" (host, `test_canonical.py`) | let a later negative `progress` overwrite the message |
| DF1 | a Docling parse whose converter raises "Input document is not valid." | `docling_fallback` | remove the replacement (the result becomes `side_effect_denied`) |

### 9.6 Full pipeline

| Pin | Input | Expected | Tier |
|---|---|---|---|
| O1 to O4 | section 10 | section 10 | e2e, run by hand through `harness/oracle.sh` and a lab ingest; evidence retained. Not a `build.sh --test-e2e` test: it needs the lab stack, the stub and the shared Jina runtime |

### 9.7 Coverage of the cells the brief names

| Cell | Pins |
|---|---|
| tenant default unset | V4, R1, A1, L1a (spaces only: V4b) |
| tenant default a `tenant_model` id | R2, O1 |
| tenant default a composite name | R3, R4, O2 |
| tenant default unresolvable | R5, R6, R7, A3, L1b |
| EPUB | V2, S3 |
| non-DeepDOC layout | V3, S3, DF1 |
| DeepDOC without figures | F0 |
| DeepDOC with figures | F1, O1, O2, O3 |
| image and chat provider the same | A7, O1 |
| image and chat provider different | A8, S11, O2 |
| error layers 1 to 4 | L1a, L1b, L1c; L2-hang, L-cancel, O4; L3; L4-hang |
| guards | S2, S3, S4, S12, S13, A5, G2, G3 |
| tenant default an id held in `img2txt_id` | R11 |

## 10. Oracle plan (U8)

The fork side exists: `harness/oracle.sh <in> <out>` runs the vendored `TaskHandler` unadapted against the
throwaway stores of `docker/compose.gate-v-oracle.yml`, brackets one chat-stub run when `seed.json` has
`chat_stub` (`oracle.sh:26-31`, `oracle_run.py:219-237`) and exports with `oracle_export.py`. The lab side is a
normal lab ingest of the same PDF in stub mode, dumped with `lab_export.py`; `oracle_compare.py` compares the
two exports.

**What the T1 oracle needs:**

| Input | Content |
|---|---|
| `source.pdf` | A text PDF with at least two figures on different pages, each with distinct text next to it. DeepDOC must detect them as figures. Fitness check: the fork run must show at least two stub requests; a fixture with none is unfit and is replaced, not accepted |
| `seed.json` | `parser_id` `naive`, `doc_parser_config` with `layout_recognize: "DeepDOC"` and `image_context_size` above 0; `tenant.img2txt_id` (and `tenant.tenant_img2txt_id` for O1); `chat_stub` with the script below; `chat_base_url` the stub's URL |
| `models.json` | The embedding rows as today, plus the image model's provider, instance and model rows. O1 uses the existing `chat` block with the model's type bits including 8 and names that row as both `llm_id` and `img2txt_id` (tenant `18ae692a`'s shape, provider `OpenRouter`): no harness change. O2 needs a second block: `oracle_run.seed` (`:151-162`) gains an `image` block: an instance (`base_url` the stub) and a model. `tenant_model_provider` is unique on `(tenant_id, provider_name)` (`db_models.py:1879`), and the chat block already creates a provider row (`oracle_run.py:155`). So when the image block's provider name equals the chat block's, it reuses that provider row and adds only its instance and model, which is tenant `3d85f46a`'s real shape (one `OpenAI-API-Compatible` provider, instances `def` and `LLM`); it creates a provider row only for a different name (review r1 F12; whether the lab's chat rows use that provider name was not checked) |
| stub script | `{"mode": "script", "replies": [{"contains": "<text beside figure A>", "text": "DESC-A"}, {"contains": "<text beside figure B>", "text": "DESC-B"}], "default": null}` |

**The lab side.** The image default is a tenant setting, so the lab ingest needs a tenant whose default is the
oracle's model:
- A dedicated throwaway lab tenant with one dataset, not a tenant that holds other data. Which tenant, and
  whether one exists, was not checked for this design; the implementer names it in the evidence.
- Rows: a provider, an instance and a model with the vision bit, with the same names as in `models.json`, and
  the tenant's `img2txt_id` (and `tenant_img2txt_id` for O1) pointing at it. In stub mode Go replaces the
  endpoint with the stub URL, so the stored `base_url` is not dialled.
- The stub script has no default reply in O1 and O2, so any other DeepDOC parse in that tenant during the run
  would be a stub miss. The window is therefore the oracle's own: no other ingestion task, which
  `oracle.sh` already requires.
- Restore: the tenant, its dataset and the rows are deleted after the run (or the previous default is
  written back if an existing tenant had to be used), and the evidence records the before and after values.

**Order independence (D10).** The ten workers send in no fixed order, and the stub reads only text parts. With
`image_context_size` above 0 the prompt of each figure contains its own context
(`figure_parser.py:293-307`), so each `contains` marker matches exactly one figure and the reply does not
depend on arrival order. A request without a marker is a miss and fails the run. This oracle can also detect
a description attached to the wrong figure, which a single default reply cannot.

| Run | Shape | Comparison |
|---|---|---|
| O1 | provider `OpenRouter`, one row as chat and image default, resolved by id; context-keyed replies | `oracle_compare.py` over both exports: text points (payloads, so the chunk text with the descriptions), objects and vectors equal, with the usual timestamp exclusions listed in the evidence. The stub's two `summary.json` digests (sorted request-hash multiset, which covers model name, prompt and image bytes) equal |
| O2 | provider `OpenAI-API-Compatible`, image row different from the chat row, resolved by composite name (no `tenant_img2txt_id`); context-keyed replies | the same |
| O3 | as O1 with `image_context_size: 0` and only a `default` reply | the same. Order-independent because every figure receives the same text; it covers the prompt without context |
| O4 | lab only: as O1 with a stub failure rule `{"kind": "batch", "action": "http500"}` | the lab document ends FAILED with the fork's message, within a bounded wait of the driver (10 minutes); the stub transcript shows the request. No fork run is needed: production's outcome on this path is the cancel of `task_executor.py:270-306` |

Each run is shown to bite once, by a mutation on the lab side with the comparison re-run:

| Run | Mutation | Must then |
|---|---|---|
| O1, O2 | swap the two reply texts in the lab run's stub script | fail `oracle_compare.py` on the text points (the descriptions sit on the other figures) |
| O1 | make the lab's `image_lookup` drop `runtime_model_name` from the config | fail the digest comparison (the request's model name differs) if the row sets one; otherwise this mutation is skipped and said so |
| O3 | change the lab run's default reply text | fail `oracle_compare.py` on the text points |
| O4 | remove the figure-job wrapper's `BaseException` branch | exceed the driver's bounded wait |

**Constraints.** The oracle refuses to start while a lab ingestion task is RUNNING (`oracle.sh:19-23`); one
vision range at a time on the shared Jina runtime. No paid call: both sides talk to the stub only. The stub's
body limit is 64 MiB; the run records the largest request body from the transcript, which settles the
"does a real request fit" point left open in `review_r2.md`.

**Failure state.** A miss, a non-zero `oracle_compare.py` exit or differing digests fails U8. The evidence
directory is kept either way.

## 11. Other scope (U7)

- **`vision_sidecar/CANONICAL.md`, canonical-mode section.**
  - "Request required fields" gains `image_model_config` and `image_model_unresolvable` with the rules of 4.2
    and the guard of section 6.
  - The sentence "it must not contact SQL, Qdrant, Redis, object storage or external model endpoints" gains
    its one exception: the image model's endpoint, only when the slot carries a config, admitted by host and
    port.
  - New paragraphs: the key (`/run/secrets/image-model-api-key`, cloud mode only, placeholder in stub mode);
    the four layers with their codes (`image_model_construction`, `parser_failure`, the denial's code); the
    failure latch; `docling_fallback`.
  - The "Failure document" paragraph notes that a figure job's negative progress is recorded the same way.
- **`vision_sidecar/CANONICAL.md`, plan-mode section:** the Result key list (`:281-306`, where `toc` is at
  `:289`) gains `figure_description` with its predicate (review r1 F13).
- **`vision_sidecar/ADMIT.md`:** the key in the verdict (4.1).
- **The stale comment.** `canonical_plan.py:445-448` cites production's `rag/app/naive.py:174` and
  `naive.py:1432-1450`. The block is removed with the refusal. Its content moves to the docstring of
  `describes_figures` with the vendored lines: `by_deepdoc`'s figure call at `naive.py:269-280`, the wrapper
  at `figure_parser.py:123-166`.
- **A second comment that becomes false:** `canonical_bootstrap.py:465-469` ends "Plan admission refuses a
  tenant with a VISION default." It is rewritten to describe the slot.
- **Register:** RC-383's entry (`docs/develop/production_bug_register.md:6261`) gets the reach of section 8 and
  the D7 outcome. The lab session is the register's only writer.
- **Not in T1:** compose files, the secret's mount, egress and probes (T3); the chat slot for extras (T2).

## 12. Deployment constraints

- `vision_sidecar/` is bind-mounted live, and U1 and U3 make both readers strict about new keys. The running Go
  `23c090b5` sends six-key parse requests and expects eleven-key plan results. The sidecar files and the Go
  binary therefore change in one window: no ingestion task RUNNING, ingestor and API stopped, files and
  binary replaced, containers recreated. Until then the work stays in its own worktree
  (`/home/jo/rf/ragflow_go-<topic>`, with `codegraph init`).
- No schema migration and no vendor manifest change: no vendored file is edited.
- After the deploy: the binary's help for the changed modes, one retrieval per test dataset, and the log scan
  the project file names.

## 13. Open questions (evidence could not settle these)

1. **Layer 1, resolved but not buildable (D4).** The design fails the document by name where the fork skips
   silently. Is that the wanted trade, or should the lab follow the fork here too and only log? **Decided by the
   operator 2026-12-02: fail by name.**
2. **One process-wide image key (D5).** Tenants `18ae692a` and `3d85f46a` both use `openrouter.ai`. Whether
   they share a key is unknown (no key was read). If they do not, cloud mode needs a key per endpoint or per
   tenant; that is a T3 decision, and the chat key has the same limit.
3. **The Docling rejection rate for the 766 unparsed documents (section 8).** Only parsing them, or running
   Docling's validity check over the stored files, can measure it. Until then `docling_fallback` has an
   unknown trigger rate in a tenant whose production fallback would have worked.
4. **Does the SIGALRM deadline end a process whose chunk thread is stuck (7.1, step 6)?** INFERRED no. The
   L2-hang pin, run on the unadapted tree with a longer bound, would show it; the design does not depend on
   the answer.
5. **Does DeepDOC detect the figures of a generated fixture PDF (section 10)?** Only the first fork oracle run
   shows it. If not, the fixture has to be a real document page.
6. **Parallel load on the image endpoint.** Each parse child runs ten figure workers, and Go's look-ahead runs
   several children at once. The fork applies no limiter on this path. The stub does not care; a cloud
   endpoint may. T3 decides whether the look-ahead depth is the right control.
7. **Assumption A1 (no legacy `tenant_llm` rows in the lab)** was not checked against the lab database.
8. **The cloud-key gap of D8.** A re-parse whose image key is missing in cloud mode is purged by the API before
   the run can refuse it, as with the chat key today. Should the API learn the ingestor's key state (T3), or
   is the gap accepted?
9. **The oracle's lab tenant (section 10).** Whether a throwaway lab tenant with its own image default exists
   or has to be created was not checked.
10. **Store read errors as refusals on the API admission path (D2, review r1 F4).** Now register entry RC-388
    (class C). `admitResources` does this for every lane today. Is it a defect for the register (a transient read error shown as a refusal), or
    accepted because nothing is purged and a retry works?
11. **Does the interpreter exit really join a blocked `shared_executor` worker (7.1)?** INFERRED yes, and no pin
    of this design shows it: under the hang pins' mutation the loop spins and `main` never returns
    (review r2 N5). The design does not depend on the answer, because the wrapper leaves no worker blocked.
12. **Remaining risk after the last review round (`review_t1_r2.md`), binding on the implementation:**
    - Unobserved until run: the cancellation timing (L-cancel's 3 s gate and its request count), the clean
      exit of the child in every launcher pin, the L3 trigger, and whether each pin's mutation bites. The
      implementer executes every pin and its mutation and records the result; a pin whose mutation does not
      bite is reworked, not kept.
    - Pre-existing, for the register or a later unit: `admitResources` turning a store read error into a
      refusal on every lane (question 10, RC-388), and the mismatch between Go's and the sidecar's endpoint rule
      (T3, D8).
13. **Which `openai` version the sidecar runs. SETTLED (lead, 2026-12-02).** The sidecar interpreter is
    `/lab-python/bin/python` (`fork_sidecar` `python:` in `/home/jo/rf/config_go/service_conf.go-lab.yaml:72`); in
    `ragflow-go-app-ingestor-1` it reports `openai` 2.41.0 with `DEFAULT_MAX_RETRIES` 2. The lead's earlier 2.29.0
    was the container's system `python3`, which the sidecar does not run. The retry rule read there (408, 409, 429,
    500 and above) is the one L-cancel relies on.

## 14. Corrections to `ENUMERATION.md`

| UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|
| T0 census, "Both defaults are composite names, not `tenant_model` ids" (`ENUMERATION.md:73`); T1 Go resolution | Incomplete, misleading | True of `img2txt_id` only. All three tenants with a default also have `tenant_img2txt_id` set to an existing active row with the vision bit, so production resolves by id and the name is only the fallback | Q1 and Q3 (section 8); `tenant_model_service.py:461-466` | That bullet; the T1 Go resolution bullet |
| T0 census, tenants with an image default (`:71-72`) | Incomplete | A third tenant, `23371364`, has the same default as `3d85f46a`. It has no documents, so no count changes | Q1, Q12 | That list |
| T1 Go resolution, "`planRecords` (`runner.go:900`) and `forkTask` (`:917-927`) gain `tenant_img2txt_id`" (`:232`) | Wrong for `planRecords`; unnecessary for `forkTask` | The fork's `chunking_config` has no such field; `CHUNKING_FIELDS` is exact and the fields feed the range digest. The fork's task has none either, and the sidecar needs none | `document_service.py:1371-1394`; `canonical_plan.py:25`, `:106`, `:113`; `task_service.py:250-253`, `:312-315`; decision D3 | The T1 Go bullet |
| T1 verdict sites (`:213-225`) | Incomplete | The parse request has a strict Go reader that the list omits: `visioncanonical.Request` and `ValidateRequest`, whose `exactObject` fixes the six request keys | `transport.go:38-45`; `validate.go:127`; `caller.go:57` | The T1 sidecar bullet ("the parse request gains an image-model slot") |
| "How the sidecar reaches a model today", enrich pattern, and T1 sidecar bullet | Incomplete | The enrich slot's type is `"image2text"`; the figure path asks for `"vision"`. The slot, the Go lane and the validators need the other string | `common/constants.py:96`; `tenant_model_service.py:595`, `:666`; `enrich.go:20` | The T1 sidecar bullet |
| Keys (`:129-131`) and T1 key bullet, "refusal when the two providers differ" | Not expressible as written | For tenant `3d85f46a` both rows have the provider `OpenAI-API-Compatible`; they differ by instance and `base_url` | Q3 | The T1 key bullet |
| Call-path table, `OpenRouterCV`: "default host when `api_base` is empty" (`:137`) | Incomplete | True for `18ae692a` only. `3d85f46a`'s class is `OpenAI_APICV`, which raises `ValueError` on an empty base (a layer-1 skip in the fork) | `cv_model.py:766-771`, `:808-811`; Q3 | That table cell |
| RC-383 paragraph (`:157-170`) | Incomplete | It gives no reach. Reach: 869 active documents in one tenant, which has MinerU configured, so production would fall back and succeed; 0 traces in 106 parsed documents | Q2, Q4, Q5, Q8 to Q11 | The RC-383 paragraph and the register entry |
| Error layer 4, "blocks until the wall-clock deadline" (`:152-155`) | Unverified end of the chain | The alarm may not end the process while the chunk thread is stuck; the parent's kill may be the only bound. INFERRED, not executed | `misc_utils.py:265-275`; `canonical_bootstrap.py:323-326`; `sidecar.go:43` | That sentence |

## 15. Review r1 applied (`review_t1_r1.md`, sol, APPROVE WITH CHANGES)

One line per finding. Each was checked against source before it was applied.

| Finding | Resolution | Sections changed |
|---|---|---|
| F1 latch raise skips the fork's cancel | Applied, first option: the escape stays inside the fork's cancel path. `progress` no longer reads the latch; the carrier is the only exit from the wait loop; `compute` is the latch's only reader. New pin L-cancel for the interleaving; L6 now pins that `progress` does not raise | D6, 5 (U4), 7.2, 7.3, 9.5, 9.7 |
| F2 hang pins cannot run as written | Applied: the pins run the real `main` through a launcher with a normal exit and the fork's callback binding; stand-ins only for the layout parser's output and the provider. The exit join is named as a second hang point | 7.1, 7.3, 9.5 |
| F3 key payload checked before `extra`; `ErrCatalogMaxTokens` | Applied: a Go limit applies only where the fork returns a config, so the lane decodes `extra` first; the golden's two existing fields carry the mapping; pins R8c and R12. `ErrCatalogMaxTokens` was wrongly listed: only `visionmodel.go:121` raises it, so it is removed from this lane | D2, 4.3, 9.2 |
| F4 store read error becomes a refusal in `admitResources` | Recorded as a deviation shared with the existing lanes, not changed; pin A11; open question 10 | D2, 9.3, 13 |
| F5 A4 does not bite without a prior ledger | Applied: the "before the purge" run pins use a fixture with a prior ledger row | 9.3 |
| F6 unreachable mutations for L3 and L1a | Applied: L3 mutates `progress`'s failure test; L1a mutates `TenantRow.FIELDS`. The wrapper's `Exception` branch is removed from the design: the wrapper has one branch | 7.2, 9.5 |
| F7 Go slot check decodes into a struct | Applied: raw-JSON checks before the decode (literal boolean, required and allowed config keys); pin G3 | 4.2, 9.3 |
| F8 inventories | Applied: the hand-written verdict and result fixtures, the `EPUB_PARSE` script and its importer, `canonical_main`, the input-cap test, and the two further admission entries. `chunk.go:846-849` and the two Go integration tests are taken from the review, not re-opened | 4.1, 6, D8 |
| F9 truthy `tenant_img2txt_id` on the task | Applied: refused as `task_tenant_img2txt_id`; pin S12 | D3, 4.2, 6, 9.4 |
| F10 `ChatEndpoint` looser than `_model_endpoint` | Recorded as a T3 item; no design change | D8 |
| F11 missing cells | Applied: pins S13 and R11 | 9.2, 9.4, 9.7 |
| F12 O2 provider row collision | Applied: the image block reuses the chat block's provider row when the names are equal and adds its own instance | 10 |
| F13 `CANONICAL.md` plan Result list | Applied | 11 |

## 16. Review r2 applied (`review_t1_r2.md`, sol, APPROVE WITH CHANGES; last round)

| Finding | Resolution | Sections changed |
|---|---|---|
| N1 L-cancel fails on the correct design | Applied: the failing reply is a 400, which the SDK does not retry, and the server gates the order (first reply 200, then the 400, the rest held for 3 s). Assertion now "at most 14 requests" | 7.3, 9.5 |
| N2 L3 unreachable, mutation breaks every parse | Applied: a trigger whose rows stay strings (a `list` subclass whose first iteration raises); the pin asserts the "Visual model error" message. L3 has no lab branch and no mutation, stated in the row | 9.5 |
| N3 R8c wrong for the provider-instance step | Applied: split into R8c to R8f by step and by which `extra`; D2 has the step table. A non-JSON model `extra` in the provider-instance step is `{}`, so a payload key there is the refusal | D2, 9.2 |
| N4 code and message from different failures | Applied: one record of code and message, first wins; `failure_document(code)` gives the message only for the recorded code; `progress` writes the record but does not read it. Pin L7 | 7.2, 9.5 |
| N5 the hang pins cannot show the exit join | Applied by rewording: no pin shows it, it stays INFERRED, and the design does not depend on it | 7.1, 13 (question 11) |
| N6 `Pdf` stand-in needs `crop` and `remove_tag` | Applied | 7.3 |
| N7 D2 table row contradicts the F4 bullet | Applied: the row now states what the resolver returns and names the two callers' handling | D2 |
| N8 F10 is not cloud-only | Applied: wording covers the stub branch | D8 |
| N9 `goodPlan` missing from the inventory | Applied | 4.1 |
| N10 `max_tokens: null` | Applied: the raw check requires a JSON integer; G3 gains the case | 4.2, 9.3 |
| N11 `SystemExit(main())` line | Applied: `canonical.py:554` | 7.1 |

