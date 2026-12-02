# P-PARSERS enumeration, unit T0: parse-time model transport (2026-12-02, lead; review pending)

Package P-PARSERS (WP6, `audits/readiness_20261107/readiness_plan.md` row WP6). This document only enumerates. Its
units are designed after one sol review. Source explorer reports (scratchpad, not retained):
- fork call paths;
- Go and deployment egress;
- the production census.

The lead spot-checked the load-bearing claims against source (marked "lead").

## Hard facts (verified this session)

- **Tree:** `spike/go-qdrant-rc1` at `3f8ab8fc1`.
- **Runtime:** Go `23c090b5` (api, ingestor, admin), web `dist-da41bb363`.
- **`vision_sidecar/` is bind-mounted live** into the lab app containers. Implementation goes into a hand-made
  worktree `/home/jo/rf/ragflow_go-<topic>` with `codegraph init`, never `isolation: worktree`.
- **WP1 (the engine write layer) is open** (`readiness_20261107/recheck_20261123.md:14`). The `pipeline_id` slice and
  the upstream-Go-chunker slices depend on it and are out of T0.
- **Upstream exposure:** the fork-lane slices are upstream-quiet (`upstream_delta_20261201/REPORT.md:65-71`). Only
  `pipeline/builtin_registry.go` changed upstream, and it belongs to the upstream-chunker slices.
- **Model-call testing:** no paid model call for tests, per memory `feedback_no_live_llm_testing`. Figure
  descriptions and LLM extras are ingestion products, so they are tested against the chat stub only.
- **The chat stub** (`vision_sidecar/harness/chat_stub.py`):
  - serves OpenAI-compatible `POST /v1/chat/completions` only (`:453-455`);
  - scripts its responses per request (`contains` match, default, miss; `:34-37`, `:134`, `:321`);
  - reads only text parts (`:114-131`). Image parts are skipped (INFERRED; the file has no image handling).

## Census (production, read-only SELECTs under `timeout 60`, 2026-12-02)

Population: 11,241 document rows in 21 datasets. 9,965 are active (`status` 1). `status` is the enable toggle; a delete
removes the row.

| Refusal (`canonical_plan.py` `admission`) | Docs (all) | Docs (active) | Datasets |
|---|---|---|---|
| `figure_description` | 7,960 | 7,771 | 14 |
| `parser:<id>/<layout>` | 2,882 | 1,619 | 14 |
| `parent_chunks` | 13 | 13 | 2 |
| `llm_extras` | 5 | 5 | 2 |
| `raptor` | 0 | 0 | 0 |
| any of the five | 10,259 | 8,987 | |

Not computed: `structure_compile`, `artifact_enrichment_vlm_model`, `artifact_heading_prefix`, and the `vision:*`
refusals.

- **`figure_description`** is the go-live blocker. Its gate is: non-EPUB, DeepDOC layout (absent means DeepDOC), and
  the tenant's `img2txt_id` non-empty. The value is a tenant setting: the fork's `get_chunking_config` reads
  `Tenant.img2txt_id` (`ragflow_p1 api/db/services/document_service.py:1498-1518`), and Go passes the tenant default
  as `chunking_config.img2txt_id` (`internal/ingestion/forkrun/runner.go:900`, lead).
  - Tenant `18ae692a`: `xiaomi/mimo-v2.6-pro@openrouter@OpenRouter`, 13 datasets, 7,915 docs.
  - Tenant `3d85f46a`: `qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`, 1 dataset, 45 docs.
  - Both models are served from `https://openrouter.ai`.
- **`parser:` (active counts in brackets):**
  - book/pdf 1,202 [1,201]; book/html 183 [183]; book/doc 13; book/txt 3; book/json 1;
  - picture: jpg 1,295 [47], png 83 [76], svg 13 [9], avif 3 [3];
  - naive: doc 38 [37], docx 19 [17], md 5, js 5, htm 2, rtf 1, php 1;
  - csv 0 and xlsx 0;
  - non-local layouts on naive/pdf: 11 active (VLM Qwen3-VL-8B 7, MinerU 4);
  - paper/pdf with the `grok-2-vision` layout: 1.
- **`llm_extras`:** 5 docs in datasets `cf42e596` and `46640130` (tenant `18ae692a`).
  - `auto_keywords` > 0: 5 docs. `auto_questions` > 0: 2.
  - Metadata extraction with fields: 0.
  - `tag_kb_ids`: 0 datasets.
- **`parent_chunks`:** 13 docs, in datasets `bacba444` (12) and `46640130` (1).
- **Chat models of the affected tenants:**
  - `18ae692a`: mimo on OpenRouter.
  - `3d85f46a`: `deepseek-V4-Pro`, instance `LLM`, at `http://192.168.178.70:4000` (LAN LiteLLM; INFERRED from the
    instance name).
- **Approximations:** the layout is the document snapshot. The `llm_extras` count uses the lab gate's flags, not a
  re-derived runtime merge. The `parent_chunks` count applies the grouping clear but not the table or OCR merges, which
  do not touch `children_delimiter`.

## How index mode reaches a model today (the precedent to extend)

- **Canonical mode admits no model.**
  - `TenantModelService.get_by_id` is replaced by `builtin_lookup`, which raises `SideEffectDenied` for any id other
    than a local layout label (`canonical_bootstrap.py:458-464`, lead).
  - The socket audit hook (`canonical_bootstrap.py:167-207`) allows only the host:port pairs from the request.
  - The plan refusals are the only thing that keeps the model paths closed at admission time.
- **`executor.LLMBundle = deny` (`canonical_bootstrap.py:453`) does not reach the parse-time callers.**
  `chunk_post_processor.py:36`, `naive.py:36`, `figure_parser.py:24` and `picture.py:27` bind `LLMBundle` at import. A
  design must not rely on that patch.
- **The one index-mode model call today is the TOC chat step.** It is the precedent, with these parts:
  - Go admits chat only when `needs.toc` is set (`runner.go:670-681`, lead):
    1. `ChatConfig(tenant, llm_id)` resolves the model;
    2. the model ref and type are checked;
    3. `ChatEndpoint(model, chatMode, chatStubURL)` points stub mode at the stub (`chatmodel.go:378-396`).
  - The request field is `chat_model_config` (`internal/visioncanonical/index.go:105`; `canonical_index.py:49-58`,
    `:86-123`).
  - The allow-list entry is added by `endpoints()` (`canonical_index.py:904-917`, lead).
  - `task_handler.resolve_model_config` is overridden (`canonical_index.py:723-726`, `:635-651`), and
    `TenantLLMService.model_instance` is unwrapped (`:525-529`).
  - The fork's Redis LLM cache is replaced by Go's `/llm_cache` route, backed by Kvrocks
    (`internal/ingestion/forkindex/llmcache.go:78-79`; `canonical_index.py:710-720`).
- **The enrich-mode VLM is a second precedent, for an image model:**
  - Go: `Image2TextConfig` (`chatmodel.go:97`), called at `forkrun/enrich.go:143`, then `ChatEndpoint` at `:156`.
  - Sidecar:
    - the request field is `vlm_model_config` (`canonical_enrich.py:24-27`, `:208-250`);
    - the lookup is patched at `canonical_enrich.py:579-600` and `:899`;
    - the allow-list is built at `:1047-1062`.
  - The `/enrichment/resource` boundary (`forkindex/resource.go:114`) serves enrich attempts only (`resource.go:110-113`).
    Index mode has no resource accounting, TOC chat included.
- **Keys:** the sidecar reads `/run/secrets/model-api-key`, plus `/run/secrets/chat-model-api-key` in cloud mode only
  (CANONICAL.md:91, `:112-117`). Go checks the key with `requireChatKey` (`runner.go:695`, `:702`).

## Parse-time model calls, by call path (from `canonical_bootstrap.py` `build_chunks`)

| Refusal | Model type | Call path | Resolution | Extra need |
|---|---|---|---|---|
| `figure_description` | VISION (IMAGE2TEXT) | `naive.py:174` by_deepdoc → `figure_parser.py:123-166` → `VisionFigureParser.__call__` (`:288-330`) → `picture_vision_llm_chunk` (`:309`) → `picture.py:198` `describe_with_prompt` → `cv_model.py:428-460` `GptV4` (OpenAI SDK, `base_url` from `api_base`) | `get_tenant_default_model_by_type` (`joint_services/tenant_model_service.py:422-466`) | none found |
| `llm_extras`: auto_keywords | CHAT | `chunk_post_processor.py:91-103` | `resolve_model_config(tenant, CHAT, llm_id)` (`tenant_model_service.py:518-525`) → `LLMBundle` → `TenantLLMService.model_instance` (`tenant_llm_service.py:273-347`) | fork LLM cache, Redis 24 h (`graphrag/utils.py:215-246`) |
| `llm_extras`: auto_questions | CHAT | `chunk_post_processor.py:133-170` | as above | as above |
| `llm_extras`: metadata | CHAT | `chunk_post_processor.py:213-250` (`gen_metadata` body not read) | as above | UNKNOWN |
| `llm_extras`: tag_kb | CHAT, plus a doc-store search | `apply_tags` (`chunk_post_processor.py:312-380`) → `settings.retriever.all_tags_in_portion` / `tag_content` (`rag/nlp/search.py:3051-3060`) over the listed kb ids | as above; the retriever is `Closed()` in canonical mode (`canonical_bootstrap.py:441`) | cross-dataset tag search |

Model calls that are refused today by the `parser:` refusal or by non-local layouts, and that reach VISION once the
parser is admitted:
- picture (`picture.py:68-71`, `:103-108`);
- book (`book.py:92`);
- md (`naive.py:1484-1513`);
- docx (`naive.py:1331-1344`);
- xlsx images (`table.py:93` → `figure_parser.py:82-120`);
- manual, paper and one (`manual.py:285`, `:308`; `paper.py:205`; `one.py:95`);
- non-local layouts: VisionParser by model id (`naive.py:684-696`), plus the MinerU, PaddleOCR, OpenDataLoader, SoMark
  and Mistral OCR branches (`naive.py:359-657`).

No model call was found in html, txt/code, json or EPUB (`naive.py:1526-1553`, `:154-230`). Docling has no model call;
its `ocr_config` is UNKNOWN. The sweep covered `rag/app` and `deepdoc/parser` only.

So **one image-model slot in index mode serves figure descriptions and the picture, book, md and docx branches**. One
chat slot serves keywords, questions and metadata, and it already exists for TOC.

## Network: what the ingestor can reach

- **Networks:** the ingestor joins `lab`, `model-egress` (`jina-egress` only) and `chat-stub`, and has no
  `extra_hosts` (`docker/compose.go-app.yml:135-170`, `:150`).
- **The api** joins the openrouter (`answer-chat`), x.ai, HF, DashScope and LiteLLM forwarder networks
  (`compose.go-app.yml:91-108`).
- **The cloud-chat forwarder for parse** (`chat-cloud-egress`, `compose.go-egress.yml:140`, profile `cloud-chat`,
  `172.31.250.2`) exists but is not started.
- **`l14_probes.sh`** (`audits/vision_critical_path_20261018/w1/l14_probes.sh`) only blocks for the ingestor (`:21`,
  `:118-120`; block set `:101-103`). It has no expect targets for the ingestor, and `openrouter.ai` is not among its
  ingestor block targets.
- **`fork_sidecar.answer.endpoints`** feeds only the answer, query and probe pools
  (`internal/server/api/fork_answer.go:59-67`). Index and enrich take their allow-list from the resolved model rows'
  `api_base`. No config key is needed for the host set; a network path is.
- **The git template** `docker/config_go/service_conf.go-lab.yaml.tmpl` has no `answer` block, while the live conf has
  one (U3). It is UNKNOWN which of the two renders the live file; this has to be settled in the network unit.

## Proposed units (for review; designs follow review)

Each unit lists its input, its output and its failure state. A unit depends on another only where it reads that unit's
output.

- **T1 (image-model slot in index mode; lifts `figure_description`).**
  - Input: the tenant default `img2txt_id`, the enrich `Image2TextConfig` and `ChatEndpoint` precedent, the TOC slot
    precedent.
  - Output:
    - Go resolves the image model when the plan says the document describes figures, and passes it as a new index
      request slot;
    - the sidecar answers `get_tenant_default_model_by_type` from the slot, adds it to `endpoints()`, and routes the
      call through the fork's own `cv_model` client;
    - the `figure_description` refusal is removed; the CANONICAL.md index-mode egress line is updated; there is a
      golden on both sides of the new field (memory `feedback_cross_boundary_golden`);
    - a stub-scripted index run of a DeepDOC PDF with figures, compared with the fork run on the same stub replies.
  - Failure state: an unresolvable or wrong-type model fails the attempt by name, as `ChatConfig` does today. A model
    call error ends the attempt with the fork's own error path, never silently without descriptions (to be checked
    against what the fork does on a VLM error: does it skip the figure or fail the document?).
  - Open for design:
    - Is the fork's LLM cache used on this path? If so, it goes through the Kvrocks route.
    - Does `VisionFigureParser` run concurrently (a thread pool)? If so, the socket hook and any accounting must
      tolerate that.
    - Does stub mode pass image inputs through without error?
- **T2 (chat for keywords, questions and metadata; narrows `llm_extras`).**
  - Input: the T0 table and the TOC chat slot.
  - Output:
    - Go admits the chat slot when the plan's verdict needs keywords, questions or metadata, not only for TOC;
    - the sidecar covers the `resolve_model_config` path these callers use;
    - the fork cache goes through `/llm_cache`.
  - `tag_kb` stays refused by name: 0 datasets in the census, and it needs a cross-dataset doc-store search that is
    closed in canonical mode. It is recorded with the trigger "a dataset sets `tag_kb_ids`".
  - Failure state: same as T1.
  - Independent of T1 in code (different call sites), but both touch `canonical_index.py` and `runner.go`, so they run
    in series in one worktree.
- **T3 (cloud egress for parse; P-DEPLOY overlap).**
  - Input: the U3 forwarder pattern and `l14_probes.sh`.
  - Output: the ingestor joins the openrouter forwarder (and the LAN LiteLLM one if tenant `3d85f46a`'s chat is used at
    parse time), `chat_model: cloud` for the ingestor, the chat key secret mounted, and the ingestor expect targets
    added to `l14_probes.sh`.
  - Not started: the lab exercises T1 and T2 in stub mode. T3 is needed for go-live (Phase 8 re-ingest), not for lab
    acceptance. It gets one narrow astra pass on the compose diff.
- **After T1 and T2: the parser branches, ordered by the census.**
  1. book: pdf 1,202, html 183, doc 13, txt 3, json 1. Book PDFs reach VISION, so they need T1.
  2. picture: 1,394 rows, 135 of them active. Needs T1.
  3. naive `.doc`, through Tika: 38. naive docx: 19, needs T1.
  4. md, js, htm, rtf, php (14) and the text family.
  5. `parent_chunks`: 13.
  6. Non-local layouts: 12 docs; the VLM layout uses T1's slot.

  Each branch gets its own fork-vs-Go oracle (WP6). `pipeline_id` and the upstream-chunker ids wait for WP1.

## Operator questions (not blocking T1 and T2 in the lab)

1. **Phase 8 re-ingest cost.** A fresh re-ingest re-describes the figures of about 7,800 active documents with mimo on
   OpenRouter. That is production behaviour, not a test, but it is a large paid run. Re-describe, or carry the stored
   descriptions over? The second needs a design; production chunks hold the descriptions inline.
2. **T3 timing:** with P-DEPLOY, or as its own unit right after T1 and T2.
