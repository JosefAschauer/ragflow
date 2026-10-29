# D24 slice B: document dialogs and chat vision panel (design r1, 2026-10-29)

Enumeration `slice_b_enumeration.md` (reviews r1 in-model, r2 Grok incomplete; amendments applied). Slice A design
`ui_settings_design.md` and its implementation (`web/src/pages/dataset/setting/fork-profile/`) are the base. TIER
complex. Fork reference: `/home/jo/rf/ragflow_p1` web/api (read-only). Reviewer: Grok (operator, until 2026-10-31).

## Hard facts (verified this session, 2026-10-29)

Inherited from the enumeration (its hard facts hold; not repeated): list projection of the fork document config,
document PATCH path and validator order, reset on `pipeline_id` presence, enrichment reset allowlist, ingest toggle,
chat PUT replace / PATCH merge (lab and fork), sidecar reads the stored `dialog` row, turn refusal on a truthy
`vision_rerank_id`/`tenant_vision_rerank_id` (`chat_fork.go:351-353`).

New this session:
- **Document PATCH merges.** `planDocumentPatch` (`internal/forksettings/document.go:429-516`) folds the submitted
  `parser_config` (and its validated `ext`) over the stored config (`mergeDocumentParserConfig`) and removes a stored
  legacy `ext` (F-SET-6/12, fork parity); a reset follows only on a `pipeline_id` key, a method change
  (`chunkMethodSteps`, `:530-556`), an OCR-override change or a template-group change. `documentOCROverrideChanged`
  (`normalise.go:157-171`) treats an absent override as `{inherit, [], auto}`, so the dialog's default override is
  no change.
- **Fork dialog form keeps 25 keys.** `useFillDefaultValueOnMount` (fork `chunk-method-dialog/use-default-parser-
  values.ts`) builds the form from the default key set only (stored value when the key is present, default
  otherwise); every other stored key (vision ids, artifact keys, `enable_vision_rag`, `ext`, …) is not in the body and
  survives through the merge. zod strips unknown sub-keys (`raptor.clustering_threshold`, `built_in_metadata` extras).
- **Open check closed (emulated):** a replay of the fork dialog's transform (fill-if-absent → zod strip/coerce →
  `onSubmit` → `extractParserConfigExt` → `{chunk_method, parser_config}`) over all 116 lab `fork_document_config`
  rows, validated with the vendored `UpdateDocumentReq` in the lab api container (`python -B -I`): **116 admitted,
  0 refused by the form, 0 by the validator** (script `dialog_body_probe.py` in the session scratchpad; the validator
  refuses a `:`-keyed key and a non-numeric `vision_page_dpi` in the same harness, so it bites). Stored methods:
  `general` ×110 (answered as `naive`), `naive` ×6. An emulation, not the TS code: the Jest goldens below pin the
  real transform.
- **Vision visibility in the fork dialog** reads `knowledgeDetails.parser_config.enable_vision_rag ||
  parserConfig.enable_vision_rag`; in the lab the detail's `parser_config` is the upstream column (no fork key), so
  the port reads `fork_parser_config.enable_vision_rag`.
- **Run admission judges the document's own stored config** with the ingest overlay
  (`document_reparse.go:29-47`), so slice A's run-refusal predicates (`fork-profile/run-refusals.ts`) apply to the
  dialog's values.
- **`artifact_enrichment_version`:** no lab column (`SHOW COLUMNS FROM document LIKE 'artifact%'` empty), dropped by
  the importer (`labdata/columns.go:256`), and artifact enrichment is a lab run refusal, so nothing writes it here.
- **Chat form, fork:** the fork form's `llm_setting` schema declares the panel keys (`next.tsx:78-110`), `onSubmit`
  deletes `conversation_memory_enabled` (its reset converts it into `conversation_memory_context_size`, 1000 when it
  was false, else 8000), keeps `rerank_blend_alpha` only when dirty or stored, and PUTs the whole `llm_setting`.
  The fork fills `_DEFAULT_LLM_SETTING` on create (`chat_api.py:788`) and on every response (`_build_chat_response`
  `:308-310`), `rerank_blend_alpha: 0.7` included.
- **Production finding (new, register RC-38):** because of that fill, `rerank_blend_alpha` is 0.7 on 9 of 18 active
  production chats, including "Tarot" (`8d737d04…`), whose one dataset has no `enable_vision_rag`; the sidecar uses
  an explicit alpha as given (`dialog_service.py:1548-1549`), so this text-only chat runs on the vision blend instead
  of the modality-aware text default 1.0 (inv-36). Read-only probe of `rf-mysql-1`, 2026-10-29.
- **Model resolution, lab:** `ModelFactory.ResolveInfo` → `resolveModel` (`model_factory.go:703-729`) tries a
  tenant-model id first, then a composite name, and checks the type bit — the fork's `_normalize_model_pair` order.
  TCM's `vision_grounding_id` names `qwen/qwen3-vl-235b-a22b-instruct` (lab `tenant_model` type 9 = chat|image2text).
  The lab chat save has no vision pair check; the sidecar resolves a stored name or id at turn time and on a failed
  lookup falls back silently to the chat model or the tenant default (`vision_pipeline.py:5730-5790`).
- **Shared schema reach:** `LlmSettingFieldSchema`/`LlmSettingSchema` (`components/llm-setting-items/next.tsx`) are
  used by agent forms (`agent/utils.ts`, agent, categorize, extractor, compilation), search settings and the chat
  multi-box (`next-multiple-chat-box.tsx`, which applies through `patchChat` = merge, so it keeps stored keys).

## Impact checked

| Symbol | Tool | Reach | Change |
|---|---|---|---|
| `ChatService.updateChatREST` | codegraph callers | `UpdateChat` (PUT), `PatchChat` | vision pair normalization of the submitted `llm_setting` before replace/merge |
| `ChatService.Create` | codegraph callers | REST create handler; 8 tests in `chat_rest_update_test.go` | same normalization |
| `ModelFactory.ResolveInfo` | codegraph node | 16 callers | used, not changed |
| `ChangeParserDialog`, `useChangeDocumentParser` | grep (TS) | `dataset-table.tsx`, `change-parser-dialog.test.tsx` | selects the dialog by `fork_profile` |
| `useSetDocumentPipelineParser` | grep | `use-change-document-parser.ts`, test | unchanged (upstream path) |
| `normalizeParserConfig` | grep | `use-document-request.ts:680`, `parser-config-utils` | unchanged |
| `ReparseDialog`, `useHandleRunDocumentByIds`, `buildDocumentIngestPayload` | grep | `parsing-status-cell.tsx` (+test), `use-run-document.ts`, adapter test | carry `enable_vision_rag` |
| `useFetchDatasetsByIds` | grep | `knowledge-base-item.tsx`, `retrieval-node.tsx`, `link-to-dataset-dialog.tsx`, `use-knowledge-request.ts` | used, not changed (no backend projection) |
| `LlmSettingFieldSchema` | grep | agent, search, multi-box, chat settings | **not changed**; chat gets its own schema |
| chat `onSubmit`/reset (`chat-settings.tsx`), `chat-prompt-engine.tsx` | read | chat settings only | panel, defaults, save body |

The implementer repeats this with Serena `find_referencing_symbols` (Go method values: `updateChatREST`, `Create`)
and codegraph before the first edit.

## Decisions

### B1. Document chunk-method dialog (Open 1)

- `change-parser-dialog.tsx` renders the ported fork dialog when the dataset detail (`useFetchKnowledgeBaseConfiguration`,
  already cached on the documents page) answers `fork_profile`, the lab pipeline dialog otherwise — slice A's page
  selection signal, not backend detection. On the lab engine every dataset has a profile row, so the pipeline dialog
  is reached only by a profile-less dataset, where it is today's upstream behaviour (its save on a fork dataset is
  refused for 116/116 documents; enumeration §1).
- Port location `web/src/pages/dataset/dataset/fork-profile/chunk-method-dialog/` (`index.tsx`,
  `use-default-parser-values.ts`, `hooks.ts`, `dynamic-page-range.tsx`). Lab deltas: no `ParseTypeItem` and no
  `DataFlowSelect` (built-in only, F20; `parseType` fixed to built-in, so `pipeline_id` is never a form value);
  `ChunkMethodItem`/`AutoMetadata`/`ImageContextWindow` from slice A `fork-profile/configuration/common-item`
  (fork-vocabulary methods, `chunk-methods.ts`); vision visibility from `fork_parser_config.enable_vision_rag ||
  parserConfig.enable_vision_rag`; the unused `useGraphRag` read is dropped. Labels stay the fork's literals.
- Defaults: the fork's fill-if-absent rule unchanged (`key in parserConfig`); 53/116 documents keep their non-8
  batch size.
- Submit: a port of the fork's `useSetDocumentParser` as `useSetForkDocumentParser` in
  `fork-profile/use-set-fork-document-parser.ts` (not in `hooks/use-document-request.ts`, which stays upstream):
  body `chunk_method` (when non-empty) + `parser_config = extractParserConfigExt(...)` (slice A `request-body.ts`) +
  `parser_config_reset_keys` when non-empty; never `pipeline_id`, `parser_id`, `parse_type`. PATCH
  through the lab's existing `changeDocumentParser` (`services/knowledge-service.ts:439`, the route the pipeline save
  uses); its `data` type widens to the fork body.
- Run-refusal notes: the dialog shows slice A's notes for its own values (`parser` on method/layout, `raptor`,
  `llm_extras` on auto keywords/questions/metadata, `parent_chunks` on children delimiter), using
  `run-refusals.ts`. Nothing is blocked.
- Same method + config edit: no reset (merge only). Method change: reset and purge, as the fork (the dialog says
  nothing new about it; the fork does not either).

### B2. Enrichment override and reparse toggle (Open 2)

- Enrichment override: port `enrichment-override-dialog.tsx` and `use-enrichment-override.ts` into
  `fork-profile/`; the action-cell entry is shown when the detail answers `fork_profile` (replaces the fork's
  `isGoBackend` gate). It submits through `useSetForkDocumentParser` with `parserId ''`: body `{parser_config,
  parser_config_reset_keys}`, no `chunk_method`, no `pipeline_id`. The dialog shows the `artifact_enrichment` note
  when the effective state is on (explicit ON, or INHERIT and the dataset's `fork_parser_config.
  artifact_enrichment_enabled` is truthy).
- Reparse: port the `enable_vision_rag` checkbox and its send rule (default `prop ?? true`; sent when the prop is
  defined or the value is false); `parsing-status-cell.tsx` passes `record.parser_config.enable_vision_rag` (the
  list answers the fork config). `DocumentIngestOption`/`DocumentIngestPayload` gain `enable_vision_rag?: boolean`;
  `useHandleRunDocumentByIds` passes it through. The backend admits it (`ingestVisionToggle`).
- Bulk run sends no toggle in the fork either; unchanged.

### B3. Read side (Open 3)

No backend read change: the list answers the fork document config. The `artifact_enrichment_version` stamp
(`parsing-card.tsx:47`, `parsing-status-cell.tsx:113`) is **not ported** (slice C): no lab column, no lab writer,
enrichment refused at run time. Recorded in the deferred list.

### B4. Chat gate source (Open 4)

`useSelectedDatasetsHaveVision` (new, `components/knowledge-base-item.tsx`, next to the lab V badge) reads
`fork_parser_config?.enable_vision_rag` from `useFetchDatasetsByIds` items (slice A list keys), form `kb_ids` falling
back to `dataset_ids` as the fork. No by-ids projection of `parser_config`, so the agent retrieval node and the file
link dialog are unaffected.

### B5. Chat save keeps undeclared keys; defaults on the web side (Open 5, 7)

- Chat-only schema: `ChatLlmSettingFieldSchema = {...LlmSettingFieldSchema, <fork vision keys>}` in
  `pages/next-chats/chat/app-settings/chat-llm-setting-schema.ts`; key list and types copied from fork
  `next.tsx:84-108` (incl. `tenant_vision_*_id` nullish, `rerank_blend_alpha`, `conversation_memory_enabled`,
  `conversation_memory_context_size`, `answer_faithfulness_check`, `structured_citation_attribution`). The shared
  `LlmSettingFieldSchema` stays as is (reach above). Deviation from the fork, recorded in provenance.
- Reset: `llm_setting = {...CHAT_LLM_SETTING_DEFAULTS, ...data.llm_setting, conversation_memory_context_size: <fork
  rule>}` where the defaults are the fork form defaults (`chat-settings.tsx:84-110`, no `rerank_blend_alpha`). No Go
  GET or create fill: the lab answers `llm_setting` as stored, so `alphaWasStored` sees the stored value and the
  modality-aware default survives (the RC-38 defect does not arise in the lab).
- Submit, in order: `removeUselessFieldsFromValues`; delete `conversation_memory_enabled`; the fork's
  `rerank_blend_alpha` rule; `model_type`; then **keep undeclared stored keys**: `llm_setting =
  {...omit(data.llm_setting, Object.keys(ChatLlmSettingFieldSchema)), ...nextValues.llm_setting}`. Declared keys
  follow the form (a disabled temperature is removed, as today); `rerank_window`, `citation_fallback_max`,
  `answer_revision_enabled`, `vision_grounding_request_timeout_seconds`, `model_type` and any other undeclared stored
  key survive. The Go PUT stays a replace (fork parity; the fix is the body).
- Consequence: the first lab save of a chat with absent panel keys stores the form defaults (= the fork's create
  fill minus alpha). Lab rows: TCM and the r34 stub hold every panel key except `vision_grounding_budget_mode`
  (default `fixed` = sidecar default, `vision_rag.py:533`); the throwaway `{}` row gets the defaults.
- The TCM save embargo (handover r42) lifts only after the S-pins below pass and one live save of the r34 stub
  shows its 24 keys unchanged except `vision_grounding_budget_mode` added.

### B6. Vision panel and `vision_rerank_id` (Open 6, first half)

Port `VisionChatRetrievalSettings` into `pages/next-chats/chat/app-settings/vision-chat-retrieval-settings.tsx`,
mounted in `chat-prompt-engine.tsx` under `useSelectedDatasetsHaveVision()`. The vision reranker select stays
writable (slice A rule: store, refuse at run) and shows a note while a value is set: the lab refuses chat turns that
name a vision reranker (`vision_rerank`). Selecting a model clears the paired `tenant_vision_*_id` as the fork does.

### B7. Vision model pairs at save time (Open 6, second half) — Go

`normalizeVisionModelPairs(ctx, llmSetting, tenantID)` in `internal/service/chat.go`, a port of fork
`_normalize_vision_model_pairs`/`_normalize_model_pair` (`chat_api.py:542-612`) over the **submitted**
`llm_setting`, called in `Create` and `updateChatREST` (PUT and PATCH) before replace/merge; refusal texts as the
fork. Pairs: (`vision_rerank_id`, `tenant_vision_rerank_id`, `ModelTypeVisionRerank`), (`vision_grounding_id`,
`tenant_vision_grounding_id`, `ModelTypeImage2Text`). Rules (fork): neither key → untouched; name not a string or id
not string/int (bool excluded) → refuse; name present and empty → name `""`, id `null`; name present → `ResolveInfo`
(id first, then composite name), refuse "`<name_field>` <name> doesn't exist" on failure, id = resolved id; id only →
resolve by id, refuse "`<id_field>` must be a valid tenant model id", name = the model's composite name (the lab
helper for the composite name is located by the implementer; if none exists the id-only branch keeps the name as
sent and this is recorded). The `_DEFAULT_RERANK_MODELS` skip applies only to type `rerank` in the fork, so not
here. No null rule is added to `llm_setting` (the fork writes `None`). Lab-only gap (the fork has the check), so no
register entry.

## Shape table

| # | input | path | expected |
|---|---|---|---|
| D1 | fork dataset, stored doc with batch 1, dpi 144, vision on | dialog open | form batch 1, dpi 144, vision fields shown |
| D2 | stored doc without `task_page_size` | dialog open | 12 (fill-if-absent) |
| D3 | save, same method | PATCH body | golden `doc_same_method`: `{chunk_method:"naive", parser_config}`; no `pipeline_id`/`parser_id`/`parse_type` key |
| D4 | save, method `book` | PATCH body | golden `doc_book` |
| D5 | goldens D3/D4 through `UpdateForkDocument` (fake validator), stored config with artifact keys and legacy `ext` | Go | artifact keys kept, `ext` removed, no reset for D3, reset for D4 |
| D6 | goldens D3/D4 with the real validator | integration | admitted |
| D7 | dataset vision off, doc vision off | dialog | vision fields hidden |
| D8 | dataset detail without `fork_profile` | change parser | lab pipeline dialog (today's test passes) |
| D9 | auto keywords 3 / children delimiter / method `book` / layout MinerU | dialog | `llm_extras` / `parent_chunks` / `parser` notes |
| D10 | stored `ocr_override` absent, save | Go | no reset |
| E1 | override ON / OFF / INHERIT for both keys | PATCH body | golden `enrichment_override`: `{parser_config:{…true/false}, parser_config_reset_keys:[…, "artifact_enrichment_vlm_model"]}`; no `chunk_method`, no `pipeline_id` |
| E2 | INHERIT with dataset enrichment on | dialog | `artifact_enrichment` note |
| E3 | dataset without `fork_profile` | action cell | no override entry |
| P1 | reparse, stored vision true, unchecked | ingest body | `enable_vision_rag:false` |
| P2 | reparse, stored vision false, checked | ingest body | `enable_vision_rag:true` |
| P3 | reparse, prop undefined, checked | ingest body | no key |
| G1 | by-ids items `fork_parser_config.enable_vision_rag` true / false / absent | gate | panel shown / hidden / hidden |
| G2 | form `kb_ids` empty, `dataset_ids` set | gate | reads `dataset_ids` |
| S1 | TCM-shaped stored `llm_setting` (24 keys + `rerank_window` etc.), save unchanged | PUT body | every stored key present with its value; `vision_grounding_budget_mode` added |
| S2 | stored `{}` | PUT body | form defaults, no `rerank_blend_alpha` |
| S3 | stored alpha 0.5, untouched / absent alpha, untouched / absent, dragged to 0.6 | PUT body | 0.5 / no key / 0.6 |
| S4 | stored `conversation_memory_enabled:false`, no size | PUT body | no `conversation_memory_enabled`; size 1000 |
| S5 | temperature disabled, stored temperature 0.3 | PUT body | no `temperature` |
| S6 | stored undeclared `rerank_window: 40` | PUT body | `rerank_window: 40` |
| S7 | agent/search forms | schema | unchanged (shared schema untouched) |
| S8 | `vision_rerank_id` selected | panel | `vision_rerank` note; saved |
| V1 | `vision_grounding_id` TCM composite name | Go PUT | admitted; `tenant_vision_grounding_id` = row `2c389cc2…` |
| V2 | `vision_grounding_id` unknown name | Go PUT / PATCH / create | refused, fork text; row unchanged |
| V3 | `vision_grounding_id: ""` | Go | stored `""`, tenant id `null` |
| V4 | only `tenant_vision_grounding_id` valid | Go | name filled (or kept, per B7) |
| V5 | `vision_rerank_id` naming a type-16-only rerank row | Go | refused (needs bit 256) |
| V6 | `vision_grounding_id: 5` / `tenant_vision_grounding_id: true` | Go | refused, type texts |
| V7 | PATCH without the pair keys | Go | stored pair untouched |
| V8 | `llm_setting` absent | Go | no lookup |

Mutants: dialog sends `pipeline_id: ''` (D3), fill overwrites present keys (D1), visibility on `parser_config` (D7),
override body with `chunk_method` (E1), toggle dropped by the adapter (P1), gate on `parser_config` (G1), merge step
removed (S1/S6), merge over declared keys (S5), alpha rule removed (S3), normalizer after the merge on PATCH (V7),
type bit not checked (V5), empty name not nulling the id (V3).

## Verification

- Shared goldens (cross-boundary rule) under `internal/service/document/testdata/fork_document_patch_{same_method,
  book,enrichment_override}.json`: Jest renders the dialogs with a mocked request and asserts the body equals the
  golden; Go unit pins run them through `UpdateForkDocument` with the fake validator (D5, D10); the integration tier
  admits them with the real validator (D6). Chat: Jest pins S1-S8 at the `updateChat` call; Go unit pins V1-V8 on
  the SQLite tenant-model rows `chat_rest_update_test.go` already seeds (`:32-70`).
- Ported fork tests: `chunk-method-dialog/index.test.tsx` (fs-reads its own source; adapt the path), fork
  `llm-setting-items/__tests__/next.test.ts` vision keys against `ChatLlmSettingFieldSchema`.
- Go: `bash build.sh --test ./internal/service/... ./internal/forksettings/...`, integration tier for D6, help per
  mode after the build. Web: `npm run test`, `type-check`, `lint`, `npx oxfmt --check` on changed files, `build`.
- Live (lab, after deploy, no LLM turn): open the dialog on a throwaway-dataset document and save unchanged (admitted,
  `fork_document_config` unchanged except dropped legacy `ext`), toggle reparse vision off on a throwaway document
  (row false), override INHERIT (keys absent), save the r34 stub chat unchanged (24 keys kept), then an unknown
  grounding name (refused). TCM chat: no save until those pass (B5).

## Deferred (reach evidence)

- `artifact_enrichment_version` stamp: no lab column/writer; enrichment is a run refusal (B3).
- Pipeline parse type in the document dialog (F20), as slice A.
- Go GET/create fill of `_DEFAULT_LLM_SETTING`: not ported on purpose (B5; RC-38).
- RC-38 production fix (fork: stop filling `rerank_blend_alpha` on create/GET, repair stored 0.7 on text-only chats):
  register entry only; operator applies production changes.
