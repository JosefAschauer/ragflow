# P-PARSERS T0 enumeration: review round 1

Reviewer: codex gpt-6.2-sol (profile: default). The 0.173.0 app binary was used, read-only, and the tree was left clean. Every Codex finding below was checked against the code by the reviewing agent, and further findings come from that agent's own check.
Scope: `docs/develop/audits/p_parsers_20261202/ENUMERATION.md`, committed as `3c65ae944`; the source tree is identical to `3f8ab8fc1`.

## Impact checked

| Symbol | Tool | Callers / readers |
|---|---|---|
| `canonical_plan.admission` | codegraph callers | `plan()` canonical_plan.py:486; `canonical_admit.judge()` canonical_admit.py:95 (the admit worker, which runs before a re-parse purge) |
| `requests_model_capability` | codegraph callers | `admission` canonical_plan.py:442; **parse boundary** `canonical.read_request` canonical.py:170 |
| `canonical.read_request` (fork-canonical.v2 parse) | codegraph callers | `main` canonical.py:525; test_canonical.py |
| `canonical_index.endpoints` | codegraph callers, source | `run_index_mode` canonical.py:451; separate `endpoints` in enrich/abstain/vg modes |
| `canonical_index.read_index_request` | codegraph callers | `run_index_mode` canonical.py:450; index chat/vision tests and goldens |
| `builtin_lookup` | codegraph callers | installed only as `TenantModelService.get_by_id` (canonical_bootstrap.py:464) |
| `admitModels` / `modelNeeds` | codegraph callers | `Runner.run` runner.go:359; `admitResources` admit.go:332; `PrepareEnrich` enrich.go:134; `VisualGraphInput` visualgraph.go:115 |
| `ChatEndpoint` | codegraph callers | `admitModels` runner.go:678; `PrepareEnrich` enrich.go:156; abstain `resolveModel` command.go:405; toc_test |
| `ChatModelResolver.Image2TextConfig` / `ChatConfig` | codegraph callers + Codex/Serena | enrich `PrepareEnrich`, abstain adapter; `ChatConfig` through `Models` in `admitModels` |
| `visioncanonical.PlanResult` / `IndexRequest` | source | PlanResult plan.go:85-97 (validated :187-211); IndexRequest written by `Runner.indexRange` runner.go:781 |

## Findings

**F1. UNIT** T1+T2 · **SEVERITY** High · **VERDICT** wrong boundary · VERIFIED
- **REASON:** Figure description and keyword, question and metadata extraction run inside `ChunkService.build_chunks`. That runs in **parse mode** (`fork-canonical.v2`), not in index mode.
  - Parse mode has no endpoint allow-list, no model-construction adapters, and no gateway or `/llm_cache` transport.
  - The index-mode TOC slot is therefore the wrong precedent. An index request slot arrives after these calls.
  - The index chat slot is also tied to the TOC predicate (`toc_inputs`).
- **EVIDENCE:**
  - The parse path: canonical.py:400-407 (`compute` → `load_chunk_service` → `build_chunks`); canonical_bootstrap.py:498-511; chunk_service.py:186-218. The extras gates are at chunk_service.py:199-215.
  - Parse mode isolates with no `allow_endpoint` call. Compare canonical.py:446-452 (index mode) with canonical.py:524-526 (`isolate()`, `read_request`, `compute`; no `allow_endpoint`).
  - The parse boundary rejects extras at canonical.py:169-170 (`unsupported_model_capability`).
  - The index chat slot requires TOC at canonical_index.py:86-93.
  - Go runs `canonicalRange` (runner.go:413, :518) before `indexRange` (runner.go:453). Parse calls run ahead concurrently (runner.go:416, lookahead).
- **SCOPE:**
  - The Go `fork-canonical.v2` request struct, its writer `canonicalRange`, and its Go validation.
  - Python `read_request`, including the shared `requests_model_capability` guard.
  - A parse-mode allow-list.
  - Model construction (`install_model_construction`) and cache transport in parse mode.
  - Goldens on both sides, and the parse-mode section of `CANONICAL.md`.

**F2. UNIT** T1+T2 · **SEVERITY** High · **VERDICT** verdict wiring missing · VERIFIED
- **REASON:** The units add a model "when the plan says the document describes figures or needs extras". No `PlanResult` field and no admit-verdict field carries that today; TOC has its own `toc` field. Admit mode feeds the same `admitModels` function before a re-parse purge. Without an admit-side field, a re-parse purges first and only fails at run time.
- **EVIDENCE:**
  - plan.go:96 and canonical_plan.py:489 and :506-511 (the `toc` field and its validation).
  - canonical_admit.py:95-99 (verdict fields); admit.go:333 (`modelNeeds{... toc: verdict.TOC}`).
  - runner.go:633-637 (`modelNeeds`).
- **SCOPE:**
  - `PlanResult` and its validation on both sides.
  - The admit verdict: `VERDICT_FIELDS`, Go `AdmitResult`/`CheckAdmitResult`, and `ADMIT.md`.
  - `modelNeeds` and all four `admitModels` callers.
  - Plan and admit goldens.

**F3. UNIT** T1 · **SEVERITY** High · **VERDICT** precedent resolver cannot resolve the tenant default · VERIFIED
- **REASON:** The two resolve differently:
  - The fork's `get_tenant_default_model_by_type(VISION)` tries `tenant_img2txt_id` by id. On `LookupError` it falls back to `resolve_model_config(img2txt_id)`: by id, then provider instance, then type and name.
  - Go's `Image2TextConfig` resolves a `tenant_model` primary key only. It refuses a composite name as legacy.

  Both census defaults are composite names (`...@openrouter@OpenRouter`, `...@def@OpenAI-API-Compatible`). `forkTask` also does not send `tenant_img2txt_id`. `TenantRow` reads that field as None, so the fork goes straight to the name path.
- **EVIDENCE:** tenant_model_service.py:438-442 and :458-466; chatmodel.go:90-114; runner.go:917-927; canonical_bootstrap.py:390-397.
- **SCOPE:**
  - A tenant-default resolver in Go that mirrors the fork's order: id, stale-id fallback, composite reference, wrong capability, no default.
  - `forkTask` and planRecords carrying `tenant_img2txt_id`.

**F4. UNIT** T1 · **SEVERITY** High · **VERDICT** failure state contradicts the fork in two of three layers · VERIFIED
- **REASON:** The fork handles three error layers differently:
  - **(a) Resolution or construction error:** silently no descriptions. The wrapper sets `vision_model=None`.
  - **(b) Per-figure provider error:** `callback(-1)`. In production, `set_progress` cascade-cancels the document and raises `TaskCanceledException`, so the document fails. In the lab, `progress` raises `SideEffectDenied("parser_failure")`.
  - **(c) Any other Exception out of `VisionFigureParser.__call__`:** every boosted figure of the document is dropped, with a "Skipping" callback.

  T1's rules are "an unresolvable model fails the attempt by name" and "never silently without descriptions". The first contradicts (a) and the second contradicts (c), unless they are written down as deliberate deviations.
- **EVIDENCE:**
  - figure_parser.py:130-135 and :160-165; picture.py:182-205.
  - ragflow_p1 rag/svr/task_executor.py:270-305; task_service.py:966-972.
  - canonical.py:341-346.
- **SCOPE:** T1's failure-state text. Choose per layer: follow the fork, or deviate on purpose and record it. Add a pin per layer.

**F5. UNIT** T1 · **SEVERITY** Medium · **VERDICT** hang hazard: a BaseException inside the fork's `@timeout` thread · chain VERIFIED, end-to-end SUSPECTED (not executed)
- **REASON:**
  - Each figure job runs under `@timeout(30, 3)`. Its worker thread catches only `Exception`, and the waiter calls `result_queue.get()` with no timeout unless `ENABLE_TIMEOUT_ASSERTION` is set. The lab clears the environment, so that variable is not set.
  - A lab `SideEffectDenied` (a BaseException) leaves the queue empty: from layer (b) above, or from a socket-hook denial inside that thread.
  - The figure job then blocks until the mode's SIGALRM wall deadline. The failure surfaces as a deadline, not as `parser_failure`.
- **EVIDENCE:** connection_utils.py:36-61; figure_parser.py:291 and :317; canonical.py:42 and :341-346; canonical_bootstrap.py:325-338.
- **SCOPE:** The T1 failure states. Add a stub-error pin that expects a named failure within a bound.

**F6. UNIT** T2 · **SEVERITY** High · **VERDICT** extras need parse-side bindings, and metadata is a second writer · VERIFIED
- **REASON:**
  - `chunk_post_processor` binds `resolve_model_config`, `LLMBundle`, `get_llm_cache` and `set_llm_cache` at import time. The TOC patches touch only `task_handler` and `graphrag.utils`.
  - Metadata extraction writes through `DocMetadataService.merge_extracted_metadata` and through lock, read and update. The parse-mode `MetadataCapture` accepts exactly one delta and refuses a second with `metadata_conflict`, so the outline plus metadata would conflict. "Go is the single mutation applier" means this needs a Go apply design.
  - `requests_model_capability` is one shared gate for plan and parse. Narrowing it needs a predicate per extra, so that `tag_kb` stays refused.
- **EVIDENCE:** chunk_post_processor.py:34-41, :91-170, :213-307 (:279 and :301-307); canonical_index.py:710-726; canonical.py:273-304; canonical.py:170; canonical_plan.py:442.
- **SCOPE:**
  - The parse-mode resolver, constructor and cache bindings.
  - An enumeration of the metadata writers and their Go apply semantics.
  - The per-extra predicates in both guards, and `CANONICAL.md`.

**F7. UNIT** T0 inventory · **SEVERITY** High · **VERDICT** "Docling has no model call" is wrong · VERIFIED
- **REASON:** Docling is an admitted local layout. When Docling rejects the PDF as invalid, `by_docling` falls back to `by_mineru` and then `by_paddleocr`, both through tenant OCR-provider lookups. MinerU can also resolve the tenant's default VISION model (naive.py:376). Today the lab denies those lookups, so such a document fails.
- **EVIDENCE:** vendored naive.py:399-478 (fallback loop at about :420-476); naive.py:365-377.
- **SCOPE:** The inventory. Add an explicit scope decision (refuse by name, or follow the fork) on Docling fallback parity.

**F8. UNIT** T0 inventory / parser follow-ons · **SEVERITY** Medium · **VERDICT** one tenant-default image slot does not cover everything claimed · VERIFIED
- **REASON:**
  - The VLM layout resolves the layout's own model reference, not the tenant default. The claim "the VLM layout uses T1's slot" is wrong as written.
  - MinerU (:376) and Mistral OCR (:656) use the tenant default VISION model.
  - The sweep missed audio.py:48 (ASR), resume.py:1058 (CHAT) and deepdoc/parser/mistral_parser.py.
  - The client is chosen per factory (`OpenRouterCV`, `OpenAI_APICV`). `OpenRouterCV` reads a JSON key (`api_key` plus `provider_order`) and falls back to openrouter.ai when `api_base` is empty. The allow-list must handle the empty-base case.
- **EVIDENCE:** vendored naive.py:689-696, :376, :656; audio.py:48; resume.py:1058; cv_model.py:766-778, :808-843.
- **SCOPE:** The inventory and T1 design notes.

**F9. UNIT** T1 / T3 · **SEVERITY** Medium · **VERDICT** key source of the image slot unstated · VERIFIED
- **REASON:**
  - The enrich VLM precedent uses the chat key secret for the VLM.
  - Tenant `3d85f46a` has its chat model on the LAN LiteLLM and its image model on OpenRouter. In cloud mode one process-wide chat key cannot serve both.
  - The OpenRouter key may be a JSON payload.
- **EVIDENCE:** canonical_enrich.py:250 and :613; canonical_index.py:620-632; CANONICAL.md:112-117.
- **SCOPE:** The T1 contract: the key per slot. The binding goes to T3.

**F10. UNIT** T3 · **SEVERITY** Medium · **VERDICT** joining a network does not complete the route · VERIFIED
- **REASON:**
  - The api reaches the forwarders through `extra_hosts` name mapping. Joining the network alone leaves `openrouter.ai` unmapped for the ingestor.
  - The LiteLLM forwarder is mapped as `litellm-gateway`, while the tenant's `api_base` per the census is the literal `192.168.178.70:4000`.
  - Partly settles the doc's UNKNOWN: api, ingestor and admin all bind the host file `/home/jo/rf/config_go/service_conf.go-lab.yaml`, not the repo template. Whether that file is rendered from the template is still open.
- **EVIDENCE:** compose.go-app.yml:91-108 and :31, :111, :155.
- **SCOPE:** The T3 output list: extra_hosts per endpoint the client dials, and probes against that endpoint.

**F11. UNIT** T0 citations / stub · **SEVERITY** Low · **VERDICT** fact corrections · VERIFIED
- `naive.py:174` is ragflow_p1's line. The vendored `by_deepdoc` call is naive.py:269-280. The canonical_plan.py:446 comment carries the same production line. Every other cited vendored line matched.
- The stub skips image parts: VERIFIED, not INFERRED. It keeps only `type == "text"` parts (chat_stub.py:114-131). Two points are UNVERIFIED by the reviewer: whether the body-size limit admits base64 images, and the Codex note that the request hash covers the image part.

**F12. UNIT** census / operator Q1 · **SEVERITY** Low · **VERDICT** figure_description counts eligibility, not calls · VERIFIED
- **REASON:**
  - The wrapper returns before resolving a model when a document has no table or figure items. It describes only image-like items.
  - "Re-describes the figures of about 7,800 documents" is therefore an upper bound on documents, not a call count.
  - The gate counts any non-EPUB DeepDOC record, including ones also refused by `parser:`.
- **EVIDENCE:** figure_parser.py:125-126, :138-141; canonical_plan.py:391-398, :449.
- **SCOPE:** The wording of the census and of operator question 1.

## Q3 answers (open-for-design items)

- **VLM error:** layered. See F4: (a) silent skip, (b) document fails (production cascade-cancel; lab `parser_failure`), (c) all descriptions dropped with a "Skipping" callback.
- **Thread pool:** yes. Module-level `shared_executor = ThreadPoolExecutor(max_workers=10)` (figure_parser.py:234, used :317). The docx naive wrapper has its own pool (:215). Each job is `@timeout(30, 3)` in a further daemon thread (connection_utils.py:46). The socket audit hook is process-wide. See F5 for the BaseException hazard. Go's parse lookahead (runner.go:416) adds concurrency across ranges.
- **LLM cache on the figure path:** none. figure_parser.py:291-315 → picture.py:182-205 → llm_service.py:394-407 → cv_model.py:451-460. No `get_llm_cache` call.
- **Stub with images:** text matching works (chat_stub.py:114-131). Body limit unverified (F11).

## Verdict

REVISE. F1 moves T1 and T2 from the index boundary to the parse boundary, and with it the request struct, the allow-list, the adapters, the cache transport and the goldens. F2, F3 and F6 add writers the units do not list. F4 needs an explicit per-layer choice. The unit split (T1 image, T2 chat with `tag_kb` refused, T3 deferred) remains sound.
