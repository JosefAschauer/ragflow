# P-PARSERS enumeration, unit T0: parse-time model transport (2026-12-02, lead; sol r1 REVISE and r2 APPROVE WITH CHANGES, both applied; review cap reached)

Package P-PARSERS (WP6, `audits/readiness_20261107/readiness_plan.md` row WP6). This document enumerates only; units
are designed after review.
- Source explorer reports (scratchpad, not retained): fork call paths, Go and deployment egress, production census.
- Review r1 (sol): `review_r1.md`, REVISE, 12 findings. The lead checked F1, F3, F4 and F7 against source and applied
  all twelve. F7 became register entry RC-383. Lead-verified claims are marked "lead".
- Review r2 (sol): `review_r2.md`. Codex said REVISE; the reviewer recommended APPROVE WITH CHANGES after verifying
  each finding. All ten findings (R2-1 to R2-10) were applied without a third round; the lead re-checked R2-4 and
  R2-5.
- **Residuals, binding on the T1 design:**
  - the Docling version in the lab image, now settled: the lab ingestor and the production venv both run Docling
    2.107.0;
  - the unmeasured rate at which Docling rejects PDFs;
  - the figure-worker hang, whose chain is verified but was not executed.

## Hard facts (verified this session)

- **Tree and runtime:** branch `spike/go-qdrant-rc1`; runtime Go `23c090b5` (api, ingestor, admin); web
  `dist-da41bb363`.
- **Worktree:** `vision_sidecar/` is bind-mounted live into the lab app containers. Implementation goes in a hand-made
  worktree `/home/jo/rf/ragflow_go-<topic>` with `codegraph init`, never `isolation: worktree`.
- **WP1 (the engine write layer) is open** (`readiness_20261107/recheck_20261123.md:14`). The `pipeline_id` slice and
  the upstream-Go-chunker slices depend on it and are out of scope here.
- **Upstream exposure:** the fork-lane slices are upstream-quiet (`upstream_delta_20261201/REPORT.md:65-71`).
- **No paid model calls for tests** (memory `feedback_no_live_llm_testing`). Figure descriptions and LLM extras are
  ingestion products, so they are tested against the chat stub only.
- **The chat stub** (`vision_sidecar/harness/chat_stub.py`):
  - serves OpenAI-compatible `POST /v1/chat/completions` only (`:453-455`);
  - scripts responses per request (`contains` match, then default, else miss; `:34-37`, `:134`, `:321`);
  - reads only text parts, so image parts are skipped (`:114-131`, verified by r1);
  - has a body limit of 64 MiB (`:82`, `:449`), so base64 images fit; it hashes the whole body (`:95-100`).
- **Where the model calls run: parse mode, not index mode** (r1 F1, lead).
  - The figure descriptions and keyword/question/metadata extras run inside `build_chunks`. That is parse mode
    (`fork-canonical.v2`, `canonical.py` `compute` `:400-407`, dispatched at `:524-526`), where `chunk_service.py:186-218`
    runs the extras.
  - Index mode runs only TOC.
  - Go runs `canonicalRange` before `indexRange` (`runner.go:413`, `:453`), and parse calls run ahead concurrently.
- **Parse mode re-checks part of admission.** `read_request` repeats the parser, layout and model-capability guards
  (`canonical.py:163-171`: `unsupported_parser`, `unsupported_parser_model`, `unsupported_model_capability`, lead).
  - A lift of `parser:`, a layout or `llm_extras` changes both guards.
  - `read_request` has no `figure_description` check: only the model-lookup denial keeps that path closed in parse mode
    today (r2 R2-2). T1 therefore adds a parse-side consistency check: the image slot is present exactly when the
    verdict says the document describes figures.
- **`admission()` has two callers:** the plan (`canonical_plan.py:486`) and the admit worker (`canonical_admit.py:95`,
  which feeds Go `admit.go:333`; r1 impact check).

## Census (production, read-only SELECTs under `timeout 60`, 2026-12-02)

11,241 document rows in 21 datasets, 9,965 of them active (`status` 1). `status` is the enable toggle; deleting a
document removes its row.

| Refusal (`canonical_plan.py` `admission`) | Docs (all) | Docs (active) | Datasets |
|---|---|---|---|
| `figure_description` | 7,960 | 7,771 | 14 |
| `parser:<id>/<layout>` | 2,882 | 1,619 | 14 |
| `parent_chunks` | 13 | 13 | 2 |
| `llm_extras` | 5 | 5 | 2 |
| `raptor` | 0 | 0 | 0 |
| any of the five | 10,259 | 8,987 | |

Not computed: `structure_compile`, `artifact_enrichment_vlm_model`, `artifact_heading_prefix`, `vision:*`.

- **`figure_description` is the go-live blocker.**
  - The gate: non-EPUB, layout DeepDOC (absent means DeepDOC), and the tenant's `img2txt_id` set.
  - The value is a tenant setting. The fork reads `Tenant.img2txt_id` in `get_chunking_config` (ragflow_p1
    `api/db/services/document_service.py:1498-1518`), and Go passes the tenant default as `chunking_config.img2txt_id`
    (`runner.go:900`, lead).
  - The count is documents that pass the gate, not model calls. A document without figures makes none
    (`figure_parser.py:125-126`; r1 F12).
  - Tenant `18ae692a`: `xiaomi/mimo-v2.6-pro@openrouter@OpenRouter`, 13 datasets, 7,915 docs.
  - Tenant `3d85f46a`: `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`, 1 dataset, 45 docs.
  - Both are served from `https://openrouter.ai`. Both defaults are composite names, not `tenant_model` ids (r1 F3).
- **`parser:` refusals.** Active counts are in brackets; where none is given, the active count was not split out.
  - book: pdf 1,202 [1,201], html 183 [183], doc 13, txt 3, json 1.
  - picture: jpg 1,295 [47], png 83 [76], svg 13 [9], avif 3 [3].
  - naive: doc 38 [37], docx 19 [17], md 5, js 5, htm 2, rtf 1, php 1. csv 0, xlsx 0.
  - Non-local layouts on naive/pdf: 11 active (VLM Qwen3-VL-8B 7, MinerU 4).
  - paper/pdf with the `grok-2-vision` layout: 1.
- **`llm_extras`:** 5 docs, in datasets `cf42e596` and `46640130` (tenant `18ae692a`).
  - `auto_keywords` > 0: 5. `auto_questions` > 0: 2.
  - metadata extraction with fields: 0.
  - `tag_kb_ids`: 0 datasets.
- **`parent_chunks`:** 13 docs, in datasets `bacba444` (12) and `46640130` (1).
- **Tenant chat models:**
  - `18ae692a`: mimo on OpenRouter.
  - `3d85f46a`: `deepseek-V4-Pro`, instance `LLM`, `http://192.168.178.70:4000` (LAN LiteLLM; the host is INFERRED
    from the instance name).
- **Approximations:**
  - The layout is taken from the document snapshot.
  - `llm_extras` uses the lab gate's flags, not a runtime merge.
  - `parent_chunks` applies the grouping clear only. The table and OCR merges do not touch `children_delimiter`.

## How the sidecar reaches a model today

- **Parse mode reaches no model at all.**
  - Model lookups: `TenantModelService.get_by_id` is replaced by `builtin_lookup`, which raises `SideEffectDenied` for
    any id other than a local layout label (`canonical_bootstrap.py:458-464`, lead).
  - Tenant defaults: `TenantService` answers from the task's model columns (`:466-476`).
    - With no default set, the fork reaches its own "No default model" path.
    - With a default set, the name path goes `resolve_model_config` → `TenantModelService.get_by_id` =
      `builtin_lookup`, which raises `SideEffectDenied`. That is a `BaseException`, so it passes layer 1's
      `except Exception` and fails the document (r2 R2-3).
    - T1 therefore needs the lookup adapter as well as the slot.
  - Network: the socket audit hook (`canonical_bootstrap.py:167-207`) admits only host:port pairs added with
    `allow_endpoint` (`:104-112`). Parse mode adds none today.
  - Missing from parse mode altogether: model-construction adapters and the `/llm_cache` transport.
- **`executor.LLMBundle = deny` (`canonical_bootstrap.py:453`) does not reach the parse-time callers.**
  `chunk_post_processor.py:34-41`, `naive.py:36`, `figure_parser.py:24` and `picture.py:27` bind `LLMBundle`, the
  resolvers and the cache functions at import time (r1 F6).
- **Index mode (TOC only) is the transport pattern, not the place to change.**
  - Go admits a chat model when `needs.toc` is set (`runner.go:670-681`, lead): it resolves with `ChatConfig`, checks
    the ref and type, then calls `ChatEndpoint`, which points stub mode at the stub (`chatmodel.go:378-396`).
  - Request field: `chat_model_config` (`internal/visioncanonical/index.go:105`; `canonical_index.py:49-58`, `:86-123`).
    It is tied to the TOC check (`:86-93`).
  - Allow-list: `endpoints()` (`canonical_index.py:904-917`, lead), applied at `canonical.py:452`.
  - Model calls: a `resolve_model_config` override (`canonical_index.py:723-726`, `:635-651`) and an unwrapped
    `TenantLLMService.model_instance` (`:525-529`).
  - Cache: Go `/llm_cache` on Kvrocks (`internal/ingestion/forkindex/llmcache.go:78-79`; `canonical_index.py:710-720`).
- **The enrich-mode VLM is the image-model pattern.**
  - Go: `Image2TextConfig` (`chatmodel.go:97`), called at `forkrun/enrich.go:143`, then `ChatEndpoint` at `:156`.
  - Sidecar: request field `vlm_model_config` (`canonical_enrich.py:24-27`, `:208-250`), lookup patch at `:579-600`
    and `:899`, allow-list at `:1047-1062`.
  - Its key is the chat key (`canonical_enrich.py:250`, `:613`; r1 F9).
  - `/enrichment/resource` (`forkindex/resource.go:114`) serves enrich attempts only (`:110-113`).
- **`Image2TextConfig` resolves a `tenant_model` id only** (`chatmodel.go:90-114`, lead). The fork's tenant-default
  path tries the id and then the composite name (`joint_services/tenant_model_service.py:438-466`). `forkTask` sends
  `img2txt_id` but not `tenant_img2txt_id` (`runner.go:917-927`; r1 F3).
- **Keys:** `/run/secrets/model-api-key`, and `/run/secrets/chat-model-api-key` in cloud mode only (CANONICAL.md:91,
  `:112-117`; `requireChatKey`, `runner.go:695`, `:702`). One chat key cannot serve two providers. Tenant `3d85f46a`
  has chat on the LAN LiteLLM and its image model on OpenRouter (r1 F9).

## Parse-time model calls, by call path (from `canonical_bootstrap.py` `build_chunks`)

| Refusal | Model type | Call path (vendored lines) | Resolution | Cache |
|---|---|---|---|---|
| `figure_description` | VISION (IMAGE2TEXT) | naive DeepDOC → `vision_figure_parser_pdf_wrapper` (`figure_parser.py:123-166`) → `VisionFigureParser.__call__` (`:288-330`, a `shared_executor` with 10 workers, `:234`, `:317`) → `picture.py:182-205` `describe_with_prompt` → `llm_service.py:394-407` → the provider's CV class (`cv_model.py`; e.g. `GptV4` `:428-460`, `OpenRouterCV`: key as JSON, default host when `api_base` is empty) | `get_tenant_default_model_by_type(tenant, VISION)` (`tenant_model_service.py:422-466`: id, then name) | none (r1 Q3) |
| `llm_extras`: auto_keywords | CHAT | `chunk_post_processor.py:91-103` | `resolve_model_config(tenant, CHAT, llm_id)` (`tenant_model_service.py:518-525`) → `LLMBundle` → `TenantLLMService.model_instance` (`tenant_llm_service.py:273-347`) | fork Redis cache, 24 h (`graphrag/utils.py:215-246`) |
| `llm_extras`: auto_questions | CHAT | `chunk_post_processor.py:133-170` | as above | as above |
| `llm_extras`: metadata | CHAT | `chunk_post_processor.py:213-250`; it is a second metadata writer (`:279`, `:301-307`) through `DocMetadataService`, which is bound at import (`:35`); the bootstrap patches only `chunk_builder`'s binding (`canonical_bootstrap.py:496`) | as above | fork LLM cache (`:229`, `:236`) |
| `llm_extras`: tag_kb | CHAT + doc-store search | `apply_tags` (`chunk_post_processor.py:312-380`) → `settings.retriever` (`rag/nlp/search.py:3051-3060`), which is `Closed()` in canonical mode (`canonical_bootstrap.py:441`) | as above | cross-dataset tag search |

**Error layers of the figure path** (r1 F4, lead `figure_parser.py:130-165`):
1. The default cannot be resolved (`get_tenant_default_model_by_type` or `LLMBundle` raises `Exception`): the fork
   silently parses without descriptions (`:130-135`).
2. A per-figure provider error: `callback(-1)` (`picture.py:203`) fails the document. Production then cascade-cancels
   the task (ragflow_p1 `task_executor.py:270-305`).
   - The call runs inside the `@timeout` worker. In the lab, `callback(-1)` raises a `BaseException`, so this layer
     hangs the same way as layer 4 (r2 R2-4; the chain is verified, not executed).
3. Any other `Exception` from `VisionFigureParser`: progress 0.8 "Skipping figure parsing enhancement", and the
   document keeps no descriptions (`:160-165`).
4. Lab only (r1 F5; the chain was verified, an end-to-end run was not): the fork's `@timeout` worker catches only
   `Exception` (`connection_utils.py:36-61`), and the lab clears `ENABLE_TIMEOUT_ASSERTION`. A `SideEffectDenied`
   (a `BaseException`) inside a figure job therefore leaves the result queue empty, and the job blocks until the
   wall-clock deadline instead of failing as `parser_failure`.

**Model calls on paths admitted today** (r1 F7; r2 R2-5 corrected it; lead re-checked):
- When Docling rejects a naive/general PDF as invalid, the Docling layout falls back to `by_mineru`
  (vendored `naive.py:424-478`).
- PaddleOCR is tried only when MinerU returns `None` sections. With no MinerU configured, `by_mineru` raises
  `RuntimeError` (`:395`), which ends the loop.
- `by_mineru` first discovers the tenant's MinerU provider: `get_first_provider_model_name` (`:359`), which reads
  `TenantModelProviderService` (`tenant_model_service.py:256-258`). It then builds the OCR model (`:365-367`) and,
  optionally, the VISION default (`:375-376`).
- In the lab the provider read hits the ORM deny (`canonical_bootstrap.py:424-426`). That raises `SideEffectDenied`, a
  `BaseException`, which passes the fork's `except Exception` (`:360`) and fails the document with
  `side_effect_denied`.
- This is **RC-383** (class B, P-PARSERS). The fix needs OCR provider discovery and OCR model construction, not only
  the VISION slot. The fallback is reached only when Docling raises a matching invalid-input error inside `convert`.
  The lab and the production venv run the same Docling, 2.107.0.

**Model calls behind `parser:` or layout refusals**, reached once they are admitted:
- VISION:
  - picture (`picture.py:68-71`, `:103-108`), book (`book.py:92`), md (`naive.py:1484-1513`), docx
    (`naive.py:1331-1344`);
  - xlsx images (`table.py:93` → `figure_parser.py:82-120`), manual, paper, one (`manual.py:285`, `:308`;
    `paper.py:205`; `one.py:95`);
  - the Mistral OCR branch's VISION default (`naive.py:657`).
- CHAT: resume (`resume.py:1058`).
- ASR: audio (`audio.py:48`).
- Non-local layouts:
  - VisionParser by model id (`naive.py:689-696`). It resolves the layout's own model, not the tenant default, so it
    needs a slot keyed by model id, not the T1 slot (r1 F8).
  - MinerU, PaddleOCR, OpenDataLoader, SoMark, Mistral OCR (`naive.py:359-657`; `mistral_parser.py`; see also RC-140).

No model call: html, txt/code, json, EPUB (`naive.py:1526-1553`, `:154-230`). The vendored by_deepdoc figure call is
at `naive.py:269-280`; `canonical_plan.py:445` cites the production line `:174` (r1 F11). The comment is fixed in T1.

## Network: what the ingestor can reach

- **Ingestor networks:** `lab`, `model-egress` (jina only) and `chat-stub`. No `extra_hosts`
  (`docker/compose.go-app.yml:135-170`, `:150`).
- **The api** reaches its forwarders through networks plus `extra_hosts` (`compose.go-app.yml:91-108`, `:102-108`). The
  ingestor would need both (r1 F10).
- **LiteLLM** is mapped by the name `litellm-gateway`. Tenant `3d85f46a`'s instance stores the literal IP
  `192.168.178.70:4000`, so it either needs the U3-D style rewrite or an IP route.
- **`chat-cloud-egress`** (`compose.go-egress.yml:140`, profile `cloud-chat`, `172.31.250.2`) exists but is not
  started.
- **`l14_probes.sh`** (`audits/vision_critical_path_20261018/w1/l14_probes.sh`): the api run has expect and block
  targets; the ingestor run has block targets only (`:21`, `:101-103`, `:118-120`).
- **The live config** is the host file `/home/jo/rf/config_go/service_conf.go-lab.yaml`, bind-mounted into all three
  services (r1 F10). It is still UNKNOWN whether it is rendered from `docker/config_go/service_conf.go-lab.yaml.tmpl`,
  which has no `answer` block.
- **Allow-lists** come from the resolved model rows' `api_base`, not from a config key, in both index and enrich
  modes.

## Proposed units (designs follow review)

Every unit changes both admission sites (the plan or admit verdict and parse-mode `read_request`). Every new request
field gets a golden on both sides (memory `feedback_cross_boundary_golden`) and a CANONICAL.md parse-section entry.

- **T1: an image-model slot in parse mode; lifts `figure_description`.**
  - **Verdict (r1 F2).** The plan/admit result gains an explicit verdict that the document describes figures. The
    sites:
    - `PlanResult` (`internal/visioncanonical/plan.go:96`) and `planEnvelope` (`plan.go:228`); `canonical_plan.py:489`
      and `:506-511`;
    - the admit verdict and its strict validators (r2 R2-1):
      - Python: `VERDICT_FIELDS` (`canonical_admit.py:30`), `not_judged` (`:80`), `check_verdict` (`:105`), and the
        result at `:95-99`;
      - Go: `AdmitVerdict` (`admit.go:88`), `verdictKeys` (`:199`) and `checkVerdict` (`:227`);
      - `ADMIT.md`, and the plan and admit result goldens.
    - `modelNeeds` (built at `runner.go:360`, `enrich.go:122`, `visualgraph.go:110`, `admit.go:333`) and all four
      `admitModels` callers: `run` (`runner.go:359`), `admitResources` (`admit.go:332`), `PrepareEnrich`
      (`enrich.go:134`) and `VisualGraphInput` (`visualgraph.go:115`).
    - Admit must fail before a re-parse purges.
  - **Go resolution (r1 F3, r2 R2-8).** Resolve the tenant default as the fork's `get_tenant_default_model_by_type`
    does (`tenant_model_service.py:438-466`):
    1. require a non-empty name;
    2. try the `tenant_model` id;
    3. on `LookupError` only, fall back to the composite name, including its provider-instance step.

    `planRecords` (`runner.go:900`) and `forkTask` (`:917-927`) gain `tenant_img2txt_id`. `ChatEndpoint` applies stub
    or cloud mode.
  - **Sidecar.**
    - The parse request gains an image-model slot, validated in `read_request` and admitted with `allow_endpoint`.
    - `TenantService` already answers the default. Parse mode adds the model-construction adapter that
      `LLMBundle` → `model_instance` needs; the import-time bindings mean the patch goes at the class, not the
      executor name (r1 F6).
    - The provider's CV class is kept (OpenRouterCV, GptV4).
  - **Key (r1 F9):** state the key source for the image slot (a separate image key secret, or the chat key with a
    refusal when the two providers differ).
  - **Failure state:** each of the four error layers above is either followed exactly or deviated from on purpose and
    recorded:
    1. Layer 1: follow the fork (a silent skip), or refuse when Go resolved a default the sidecar then cannot build.
    2. Layer 2: the document fails as in the fork, and it must not hang (r2 R2-4).
    3. Layer 3: follow the fork.
    4. Layer 4: must not hang. A `BaseException` in a worker is surfaced as a boundary failure.

    One pin per layer.
  - **Oracle:** a stub-scripted parse of a DeepDOC PDF with figures, compared with the fork's output on the same stub
    replies.
  - **RC-383** rides along. Either T1 (or a named follow-on) adds OCR provider discovery and MinerU OCR model
    construction to parse mode, or the fallback is refused by name. Without one of these, RC-383 becomes class C with
    the trigger "a lab Docling parse fails with a Docling invalid-input error" (r2 R2-5).
- **T2: a chat model in parse mode for keywords, questions and metadata; narrows `llm_extras`.**
  - The shared capability guard (`requests_model_capability`, used at `canonical.py:170` and `canonical_plan.py:442`)
    splits into per-extra checks. `tag_kb` stays refused by name: 0 datasets, and it needs a cross-dataset search.
    Re-check trigger: a dataset sets `tag_kb_ids`.
  - Parse mode needs:
    - a chat slot, admitted on the verdict (not only on `needs.toc`);
    - the `resolve_model_config` and `LLMBundle` patches at the import-time binding sites
      (`chunk_post_processor.py:34-41`);
    - the cache through `/llm_cache` (a new parse-mode transport, or the fork's own no-cache path if the design says
      so).
  - **Metadata.** `MetadataCapture` accepts one delta and refuses a second (`metadata_conflict`,
    `canonical.py:296-299`). The extras' metadata writer needs a merge rule that follows the fork's order (r1 F6).
    - `chunk_post_processor.py:35` binds `DocMetadataService` at import, but the bootstrap patches only
      `chunk_builder`'s binding (`canonical_bootstrap.py:496`).
    - `MetadataCapture` has no `merge_extracted_metadata`.
    - Metadata uses the fork's LLM cache (`:229`, `:236`).
  - **Verdict sites:** T2's "needs extras" verdict touches the same plan and admit sites as T1's (r2 R2-1).
  - Failure state: as in T1, from the fork's error handling in `chunk_post_processor.py`, to be enumerated in the
    design.
  - Runs after T1 in the same worktree, because both touch `canonical.py`, `canonical_bootstrap.py`, `runner.go` and
    the parse goldens.
- **T3: cloud egress for parse (P-DEPLOY overlap).**
  - The ingestor joins the openrouter forwarder: network plus `extra_hosts`.
  - It joins the LiteLLM forwarder only if a parse-time chat model is served there; the literal-IP `base_url` needs a
    rewrite.
  - `chat_model: cloud` for the ingestor; the key secrets from T1 and T2; ingestor expect targets in `l14_probes.sh`;
    and settling the live config's template source.
  - Not started: the lab runs T1 and T2 in stub mode. T3 is needed for go-live (Phase 8 re-ingest). One narrow astra
    pass on the compose diff.
- **After T1 and T2: the parser branches, in census order.** Each has its own fork-vs-Go oracle and lifts both guards.
  1. book: pdf 1,202, html 183, doc 13, txt 3, json 1. Book PDFs reach VISION, so this needs T1.
  2. picture: 1,394 rows, 135 of them active. Needs T1.
  3. naive `.doc` through Tika (38); naive docx (19, needs T1).
  4. md, js, htm, rtf, php (14), and the text family.
  5. `parent_chunks` (13).
  6. Non-local layouts (12 docs): the VLM layout needs a by-id slot (r1 F8); MinerU follows RC-383's transport.

  `pipeline_id` and the upstream-chunker ids wait for WP1.

## Operator decisions (2026-12-02)

- **D4 (T1 layer 1):** fail by name. A default that Go resolved but the sidecar cannot build fails the document with
  `image_model_construction`; this deliberately departs from the fork's silent skip, and pin L1c pins it.
- **Q10:** register it. This is RC-388 (class C): API admission turns a store read error into a refusal.
- **Phase 8 re-ingest:** re-describe. The Phase 8 re-ingest re-describes the figures with the tenant's image model
  (mimo on OpenRouter for `18ae692a`), a paid production run; no carry-over design. The operator answered "I assume
  yes"; confirm once more with the cost estimate before the run starts.
- **T3 timing:** the operator delegated it ("use best practices"). The lead's choice: T3 is its own unit right after
  T1 and T2, not deferred to P-DEPLOY. This puts the egress, key secrets and probe changes behind the slot code under
  review and probe early, rather than at the go-live deploy. It also brings the open endpoint and key items into
  scope: r1 F10, D8's cloud-key gap, the live config's template source, and the shared Go/sidecar endpoint rule (T1
  astra F1 covers the Go side). Its compose diff gets one narrow astra pass.
  - **Note (2026-12-04, T3 S3):** the shared Go/sidecar endpoint rule was settled in T2 U10 (commit `bcb453781`,
    golden `vision_sidecar/testdata/model_endpoint_cases.json`), not in T3 (`t3_enum/ENUMERATION.md` section 1,
    T3-3).

## Operator decisions (2026-12-03, "all yes" to the lead's list)

- **T2 scope:** U9 is built with T2, so the TOC uses the document's effective chat id. U12 is added: the step message
  counts the chunks whose extras call failed. U12 is a lab addition, not parity.
- **T2 D6:** no LLM cache in parse mode is accepted for cloud mode too.
- **T2 oracle:** the stub oracle against the fork's own code is sufficient for the five census documents, which
  production never parsed.
- **Not settled:** which chat endpoints the lab serves at go-live (T2 §13 Q4). This stays with T3.
- **Lab MinIO credential read** for `harness/lab_export.py`: allowed. The T2 oracle compares object bytes too.
- **Phase 8 re-describe:** confirmed. The lead still shows a cost estimate before starting the paid run.
  - **Scope (operator, 2026-12-04, "Just the 23"):** only the 23 gated PDFs that production has parsed (977 figures,
    about $1; `phase8_estimate/ESTIMATE.md`). The 7,857 gated documents without chunks are out of scope.
  - **Amended (operator, same day): plus the 7 DeepDOC chat documents, 30 in total** (`phase8_estimate/scope_30_docs.txt`;
    about 1,274 figures mid, $1.0 mid, $10.8 high). The 7 are a first parse. Q-C is answered "no".
  - **Reversed (operator, 2026-12-05): Q-C "yes".** The 7 stay in scope, but are parsed only after T3b serves
    their chat slot; the 2 production-VLLM documents also wait for P-DEPLOY. The paid run after the re-vendor
    covers the 23.
- **`c596fb10c`:** it had no reviewer, and is now superseded. T2 U10 replaces its endpoint rule with the reviewed
  port; its bracket and NFKC gaps were found by the T2 reviews.
- **Throwaway oracle user `t1-oracle@lab.invalid`:** delete it after the T2 oracle, which reuses it. Deleting it
  needs the admin login.
- **RC-389 W3:** folded into RC-389 (register; relayed to the prod session).

## Operator questions (not blocking T1 and T2 in the lab; answered above)

1. **Phase 8 re-ingest cost.** A fresh re-ingest re-describes the figures of up to about 7,800 active documents with
   mimo on OpenRouter. That is an upper bound, because documents without figures make no call (F12). It is production
   behaviour, not a test, but a large paid run. The options are to re-describe, or to carry the stored descriptions
   over, which needs a design because production chunks hold the descriptions inline.
2. **T3 timing:** with P-DEPLOY, or as its own unit right after T1 and T2.
