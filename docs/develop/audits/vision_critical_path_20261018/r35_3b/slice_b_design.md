# D24 slice B: document dialogs and chat vision panel (design r4, 2026-10-30)

Enumeration `slice_b_enumeration.md` (reviews r1 in-model, r2 Grok incomplete; amendments applied). Slice A design
`ui_settings_design.md` and its implementation (`web/src/pages/dataset/setting/fork-profile/`) are the base. TIER
complex. Fork reference: `/home/jo/rf/ragflow_p1` web/api (read-only). Reviewer: Grok (operator, until 2026-10-31).
r2 applies design review r1 (`review_slice_b_design_r1.md`, Grok `grok-4.7`, BLOCK, 14 findings, all verified by
the main agent); dispositions at the end.

## Hard facts (verified this session, 2026-10-29)

Inherited from the enumeration (its hard facts hold; not repeated): list projection of the fork document config,
document PATCH path and validator order, reset on `pipeline_id` presence, enrichment reset allowlist, ingest toggle,
chat PUT replace / PATCH merge (lab and fork), sidecar reads the stored `dialog` row, turn refusal on a truthy
`vision_rerank_id`/`tenant_vision_rerank_id` (`chat_fork.go:351-353`).

New this session:
- **Document PATCH merges.** `planDocumentPatch` (`internal/forksettings/document.go:429-516`) folds the submitted
  `parser_config` (and its validated `ext`) over the stored config (`mergeDocumentParserConfig`) and removes a stored
  legacy `ext` (F-SET-6/12, fork parity); a reset follows only on a `pipeline_id` key, a method change, the same
  method on a document with a stored `pipeline_id` (`chunkMethodSteps`, `:530-549`, clears the pipeline), or an
  OCR-override or template-group change (`:500-502` with the same method, `:505-507` without a method). `documentOCROverrideChanged`
  (`normalise.go:157-171`) treats an absent override as `{inherit, [], auto}`, so the dialog's default override is
  no change.
- **Fork dialog form keeps 23 keys** (`graphrag` commented out). `useFillDefaultValueOnMount` (fork `chunk-method-dialog/use-default-parser-
  values.ts`) builds the form from the default key set only (stored value when the key is present, default
  otherwise); every other stored key (vision ids, artifact keys, `enable_vision_rag`, `ext`, …) is not in the body and
  survives through the merge. zod strips unknown sub-keys (`raptor.clustering_threshold`, `built_in_metadata` extras).
- **Open check closed (emulated):** a replay of the fork dialog's transform (fill-if-absent → zod strip/coerce →
  `onSubmit` → `extractParserConfigExt` → `{chunk_method, parser_config}`) over all 116 lab `fork_document_config`
  rows, validated with the vendored `UpdateDocumentReq` in the lab api container (`python -B -I`): **116 admitted,
  0 refused by the form, 0 by the validator** (script `dialog_body_probe.py` in the session scratchpad; the validator
  refuses a `:`-keyed key and a non-numeric `vision_page_dpi` in the same harness, so it bites). Stored methods:
  `general` ×110 (answered as `naive`), `naive` ×6. An emulation, not the TS code: the Jest goldens below pin the
  real transform. r4: the same replay over all 11,229 production `document.parser_config` rows (read-only SELECT on
  `rf-mysql-1`, 2026-10-30): **11,229 admitted**, 0 refused.
- **Production check (r4, 2026-10-30).** `ragflow_test` runs the `ragflow_p1` working tree (bind mount `/ragflow-src`,
  HEAD `e49651dc2`) and the web build `ragflow_p1/web/dist` (10-27; no `web/src` commit since); fork commits since r1
  touch only the inv-208 backfill, so every fork citation here is what production runs. Stored chats: the
  "psychology" chat keeps a tenant-model id in `vision_grounding_id` (`2c389cc2…`); the fork accepts it by the
  strict id lookup first (`chat_api.py:571-576`), keeps the name and copies it to the tenant id (row V1c). No
  production chat stores `vision_grounding_budget_mode`; the production TCM rows have no tenant ids (no PUT since the
  normalisation landed, fork `48239dc4d`, 09-04), so production data cannot show what a fork form save adds; the B5
  shape stays the form-code reading and the live r34 stub save settles it.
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
  used by the chat settings schema (`use-chat-setting-schema.tsx:77`), agent forms (agent, categorize, extractor,
  compilation), search settings, `llm-select-form.tsx` and the chat multi-box (`next-multiple-chat-box.tsx`, which
  applies through `patchChat` = merge, so it keeps stored keys).
- **Lab document `onOk` path:** `dataset-table.tsx:192-198` passes `onChangeParserOk` (`use-change-document-parser.ts`)
  to `ChangeParserDialog`; it calls `useSetDocumentPipelineParser`, which always sends `pipeline_id`
  (`use-document-request.ts:668-670`) — a reset on every fork document. Swapping the rendered dialog alone keeps it.
- **Fork chat PATCH order:** merge stored + submitted `llm_setting` (`chat_api.py:1031-1036`), then normalize the
  merged map (`:1045`); PUT normalizes the submitted map with no merge (`:950`). Fork composite name:
  `model_name@instance_name@provider_name` (`api/db/joint_services/tenant_model_service.py:870-887`); lab `ResolveInfo` answers `Name`,
  `InstanceName`, `ProviderName` (`model_factory.go:204-209`).
- **Chat test seed:** `chat_rest_update_test.go:32-78` seeds one chat model (`model-a`, type chat) only.

## Impact checked

| Symbol | Tool | Reach | Change |
|---|---|---|---|
| `ChatService.updateChatREST` | codegraph callers | `UpdateChat` (PUT), `PatchChat` | vision pair normalization of the submitted `llm_setting` before replace/merge |
| `ChatService.Create` | codegraph callers, grep | `handler/chat.go:170`; 9 tests in `chat_rest_update_test.go` (incl. `PromptDefaultsContract`) | same normalization |
| `ModelFactory.ResolveInfo` | codegraph node | 16 callers | used, not changed |
| `ChangeParserDialog`, `useChangeDocumentParser` | grep (TS) | `dataset-table.tsx`, `change-parser-dialog.test.tsx` | dialog and save writer both selected by `fork_profile` |
| `useSetDocumentPipelineParser` | grep | `use-change-document-parser.ts`, test | unchanged (upstream path) |
| `normalizeParserConfig` | grep | `use-document-request.ts:680`, `parser-config-utils` | unchanged |
| `ReparseDialog`, `useHandleRunDocumentByIds`, `useRunDocument`, `buildDocumentIngestPayload` | grep | `parsing-status-cell.tsx` (+test), `use-run-document.ts:26`, `use-document-request.ts:466`, adapter test | carry `enable_vision_rag` (inline option types widen) |
| `useFetchDatasetsByIds` | grep | `knowledge-base-item.tsx`, `retrieval-node.tsx`, `link-to-dataset-dialog.tsx`, `use-knowledge-request.ts` | used, not changed (no backend projection) |
| `LlmSettingFieldSchema` | grep, codegraph impact | chat settings schema, agent forms, search, `llm-select-form.tsx`, multi-box | **not changed**; `use-chat-setting-schema.tsx:77` switches to the chat-only schema |
| chat `onSubmit`/reset (`chat-settings.tsx`), `chat-prompt-engine.tsx` | read | chat settings only | panel, defaults, save body |

The implementer repeats this with Serena `find_referencing_symbols` (Go method values: `updateChatREST`, `Create`)
and codegraph before the first edit.

## Decisions

### B1. Document chunk-method dialog (Open 1)

- `change-parser-dialog.tsx` renders the ported fork dialog when the dataset detail (`useFetchKnowledgeBaseConfiguration`,
  already cached on the documents page) answers `fork_profile`, the lab pipeline dialog otherwise — slice A's page
  selection signal, not backend detection. **The save writer follows the same signal** (review r1 #1):
  `useChangeDocumentParser.onChangeParserOk` calls `useSetForkDocumentParser` (below) with `parserId =
  values.parser_id`, `pipelineId ''`, `parserConfig = values.parser_config` when the detail answers `fork_profile`,
  and `useSetDocumentPipelineParser` otherwise; one hook, one branch, so the table wiring (`dataset-table.tsx:192-198`)
  is unchanged. On the lab engine every dataset has a profile row, so the pipeline dialog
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
- Run-refusal notes: the dialog shows slice A's notes for its own values (`parser` on method/layout, `llm_extras` on
  auto keywords/questions/metadata, `parent_chunks` on children delimiter), using `run-refusals.ts`. No `raptor` note:
  the run refuses on `raptor.do_raptor` (`refusesRaptor`), which this dialog never writes (it writes `use_raptor`,
  review r1 #9). Nothing is blocked.
- Same method + config edit: merge only, unless the edit changes the OCR override (reset, fork parity) or the stored
  document has a `pipeline_id` (pipeline cleared). Method change: reset and purge, as the fork (no new wording; the
  fork has none).

### B2. Enrichment override and reparse toggle (Open 2)

- Enrichment override: port `enrichment-override-dialog.tsx` and `use-enrichment-override.ts` into
  `fork-profile/`; the action-cell entry is shown when the detail answers `fork_profile` (replaces the fork's
  `isGoBackend` gate). It submits through `useSetForkDocumentParser` with `parserId ''`: body `{parser_config,
  parser_config_reset_keys}`, no `chunk_method`, no `pipeline_id`. The dialog shows the `artifact_enrichment` note
  when the effective state is on (explicit ON, or INHERIT and the dataset's `fork_parser_config.
  artifact_enrichment_enabled` is truthy).
- Reparse: port the `enable_vision_rag` checkbox and its send rule (default `prop ?? true`; sent when the prop is
  defined or the value is false); `parsing-status-cell.tsx` passes `record.parser_config.enable_vision_rag` (the
  list answers the fork config). `DocumentIngestOption`/`DocumentIngestPayload` gain `enable_vision_rag?: boolean`,
  and so does every option type on the way from the dialog to the payload (review r2 #4): the `ReparseDialog` prop
  type (`reparse-dialog.tsx:13-16`), `handleOperationIconClick` (`parsing-status-cell.tsx:141-145`),
  `handleRunDocumentByIds` (`use-run-document.ts:26`), `useRunDocument` (`use-document-request.ts:466`) and
  `runDocumentByIds` (`:569-572`); the adapter spreads `option`, so it needs no other change. The backend admits it (`ingestVisionToggle`).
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
  `LlmSettingFieldSchema` stays as is (reach above); `use-chat-setting-schema.tsx:77` becomes
  `llm_setting: z.object(ChatLlmSettingFieldSchema)` (review r1 #2: without this the resolver strips the panel keys
  before the merge). Deviation from the fork (which widened the shared schema), recorded in provenance.
- Reset (review r1 #3): `llm_setting` = the stored map, plus each fork form default (`chat-settings.tsx:84-110`; no
  `rerank_blend_alpha`) **only for a key absent from the stored map**, plus the fork's
  `conversation_memory_context_size` rule. The reset object never holds `undefined` (RHF `reset()` skips it, so a
  value from the previously open chat would survive a chat switch): the absent `tenant_vision_*_id` default is `null`
  (the schema is `nullish`), not `undefined`. The `form.reset` call is not otherwise changed. No Go GET or create
  fill: the lab answers `llm_setting` as stored, so `alphaWasStored` sees the stored value and the modality-aware
  default survives (the RC-38 defect does not arise in the lab).
- Submit, in order: `removeUselessFieldsFromValues`; delete `conversation_memory_enabled`; the fork's
  `rerank_blend_alpha` rule; `model_type`; then **keep undeclared stored keys**: `llm_setting =
  {...omit(data.llm_setting, Object.keys(ChatLlmSettingFieldSchema)), ...nextValues.llm_setting}`. Declared keys
  follow the form (a disabled temperature is removed, as today); `rerank_window`, `citation_fallback_max`,
  `answer_revision_enabled`, `vision_grounding_request_timeout_seconds`, `model_type` and any other undeclared stored
  key survive. The Go PUT stays a replace (fork parity; the fix is the body).
- Consequence: the first lab save of a chat with absent panel keys stores the **fork form defaults** — not the fork's
  `_DEFAULT_LLM_SETTING` create fill: the form set has `vision_grounding_budget_mode: 'fixed'` and no
  `vision_grounding_request_timeout_seconds` or `rerank_blend_alpha` (review r1 #6). Both differences match sidecar
  behaviour (budget default `fixed`, `vision_rag.py:533`; timeout absent = 600, `vision_rag.py:500-512`), so the
  timeout stays absent on purpose. Lab rows: TCM and the r34 stub hold every panel key except `vision_grounding_budget_mode`
  (default `fixed` = sidecar default, `vision_rag.py:533`); the throwaway `{}` row gets the defaults.
- Expected unchanged save of TCM / the r34 stub (review r2 #1): PUT body = the stored 24 keys with their values, plus
  `vision_grounding_budget_mode: "fixed"`, `tenant_vision_grounding_id: null`, `tenant_vision_rerank_id: null`; after
  B7 the stored row has the same 24 values (grounding name unchanged), `vision_grounding_budget_mode: "fixed"`,
  `tenant_vision_grounding_id` = the resolved row id (TCM: `2c389cc2…`) and `tenant_vision_rerank_id: null`.
- The TCM save embargo (handover r42) lifts only after the S-pins below pass and one live save of the r34 stub
  stores exactly that shape.

### B6. Vision panel and `vision_rerank_id` (Open 6, first half)

Port `VisionChatRetrievalSettings` into `pages/next-chats/chat/app-settings/vision-chat-retrieval-settings.tsx`,
mounted in `chat-prompt-engine.tsx` under `useSelectedDatasetsHaveVision()`. The vision reranker select stays
writable (slice A rule: store, refuse at run) and shows a note while a value is set: the lab refuses chat turns that
name a vision reranker (`vision_rerank`). Selecting a model clears the paired `tenant_vision_*_id` as the fork does.

### B7. Vision model pairs at save time (Open 6, second half) — Go

`normalizeVisionModelPairs(ctx, llmSetting, tenantID)` in `internal/service/chat.go`, a port of fork
`_normalize_vision_model_pairs`/`_normalize_model_pair` (`chat_api.py:542-612`), in the fork's order (review r1 #4):
`Create` and PUT normalize the submitted `llm_setting` (PUT then replaces); PATCH first merges stored + submitted
(`mergeJSONMap`), then normalizes the merged map (fork `:1031-1045`). So a PATCH sending only a tenant id against a
row that stores a name re-resolves the stored name (fork behaviour). Refusal texts as the fork. Pairs: (`vision_rerank_id`, `tenant_vision_rerank_id`, `ModelTypeVisionRerank`), (`vision_grounding_id`,
`tenant_vision_grounding_id`, `ModelTypeImage2Text`). Rules (fork `:558-594`): neither key → untouched; a
non-null name that is not a string, or a non-null id that is not a string or integer (bool excluded) → refuse — an
integer is a whole-number `float64` on PUT/PATCH (`ShouldBindJSON`, `handler/chat.go:432`) and a `json.Number` on
create (`UseNumber`, `:159`), converted to its decimal string for the lookup (review r2 #2); name present and empty
→ name `""`, id `null`; name present → `ResolveInfo` (id first, then composite name), refuse "`<name_field>` <name>
doesn't exist" on failure, id = resolved id; no name and a truthy id → resolve by id, refuse "`<id_field>` must be a
valid tenant model id", name = `Name@InstanceName@ProviderName` from the `ResolveInfo` answer (fork
`get_composite_model_name_by_id`, review r1 #10); no name and a falsy id (`null`, `""`, `0`) → name `""`, id `null`
without a lookup (fork `:592-594`). The `_DEFAULT_RERANK_MODELS` skip applies only to type `rerank` in the fork, so not
here. No null rule is added to `llm_setting` (the fork writes `None`). Lab-only gap (the fork has the check), so no
register entry.

## Shape table

| # | input | path | expected |
|---|---|---|---|
| D1 | fork dataset, stored doc with batch 1, dpi 144, vision on | dialog open | form batch 1, dpi 144, vision fields shown |
| D2 | stored doc without `task_page_size` | dialog open | 12 (fill-if-absent) |
| D3 | save, same method, rendered through `DatasetTable` → `ChangeParserDialog` → `onChangeParserOk` (fork dataset) | PATCH body | golden `doc_same_method`: `{chunk_method:"naive", parser_config}`; no `pipeline_id`/`parser_id`/`parse_type` key |
| D4 | save, method `book` | PATCH body | golden `doc_book` |
| D5 | goldens D3/D4 through `UpdateForkDocument` (fake validator); stored document `parser_id` `general`, body `chunk_method` `naive`; stored config with artifact keys, legacy `ext`, empty `pages`, no `task_page_size` | Go | artifact keys kept, legacy `ext` removed, `task_page_size` 12 written, `pages` `[[1,100000]]`, `image_context_size`/`table_context_size` from the window; no reset for D3 (the `LegacyParserID` alias), reset for D4 |
| D6 | goldens D3/D4 with the real validator | integration | admitted |
| D7 | detail `fork_parser_config.enable_vision_rag` true, detail `parser_config.enable_vision_rag` absent, doc flag absent | dialog | vision fields shown |
| D7b | detail flags false/absent, doc `enable_vision_rag` true | dialog | shown |
| D7c | both false | dialog | hidden |
| D8 | dataset detail without `fork_profile` | change parser | lab pipeline dialog and `useSetDocumentPipelineParser` body (today's test passes) |
| D9 | auto keywords 3 / children delimiter / method `book` / layout MinerU | dialog | `llm_extras` / `parent_chunks` / `parser` notes |
| D9b | `raptor.use_raptor` on | dialog | no note |
| D10 | stored `ocr_override` absent, save | Go | no reset |
| D11 | same method, OCR override changed to `explicit` | Go | reset |
| D12 | same method, stored document `pipeline_id` set | Go | pipeline cleared |
| E1 | override ON / OFF / INHERIT for both keys | PATCH body | golden `enrichment_override`: `{parser_config:{…true/false}, parser_config_reset_keys:[…, "artifact_enrichment_vlm_model"]}`; no `chunk_method`, no `pipeline_id` |
| E2 | INHERIT with dataset enrichment on | dialog | `artifact_enrichment` note |
| E3 | dataset without `fork_profile` | action cell | no override entry |
| P1 | reparse, stored vision true, unchecked | ingest body | `enable_vision_rag:false` |
| P2 | reparse, stored vision false, checked | ingest body | `enable_vision_rag:true` |
| P3 | reparse, prop undefined, checked | ingest body | no key |
| P4 | `buildDocumentIngestPayload` with `option.enable_vision_rag` false, run 1 | payload | `enable_vision_rag:false`, `delete:true` |
| G1 | by-ids items with `parser_config.enable_vision_rag` unset and `fork_parser_config.enable_vision_rag` true / false / absent | gate | panel shown / hidden / hidden |
| G2 | form `kb_ids` empty, `dataset_ids` set | gate | reads `dataset_ids` |
| G3 | `dataset_ids` = one vision + one text dataset | gate | shown |
| S1 | `ChatSettings` rendered with the real `zodResolver` and a TCM-shaped `useFetchChat` payload (24 keys + `rerank_window` etc.), save unchanged | PUT body | exactly the stored keys with their values plus `vision_grounding_budget_mode: "fixed"`, `tenant_vision_grounding_id: null`, `tenant_vision_rerank_id: null` (B5); no other key added |
| S1b | chat A (stored `tenant_vision_grounding_id` "x") then chat B (no tenant id), save B | PUT body | B's `tenant_vision_grounding_id` is not "x" |
| S2 | stored `{}` | PUT body | form defaults, no `rerank_blend_alpha` |
| S3 | stored alpha 0.5, untouched / absent alpha, untouched / absent, dragged to 0.6 | PUT body | 0.5 / no key / 0.6 |
| S4 | stored `conversation_memory_enabled:false`, no size | PUT body | no `conversation_memory_enabled`; size 1000 |
| S5 | temperature disabled, stored temperature 0.3 | PUT body | no `temperature` |
| S6 | stored undeclared `rerank_window: 40` | PUT body | `rerank_window: 40` |
| S7 | agent/search forms | schema | unchanged (shared schema untouched) |
| S8 | `vision_rerank_id` selected | panel | `vision_rerank` note; saved |
| V1 | `vision_grounding_id` = composite name of a seeded image2text row (`<name>@<instance>@<provider>`, TCM-shaped) | Go PUT | admitted; `tenant_vision_grounding_id` = that row's id |
| V2 | `vision_grounding_id` unknown name | Go PUT / PATCH / create | refused, fork text; row unchanged |
| V3 | `vision_grounding_id: ""` | Go | stored `""`, tenant id `null` |
| V4a | PUT with only `tenant_vision_grounding_id` (seeded image2text row) | Go | name = `<name>@<instance>@<provider>` |
| V4b | PUT with only an unknown `tenant_vision_grounding_id` | Go | refused, id text |
| V5 | `vision_rerank_id` naming a seeded type-16-only rerank row | Go | refused (needs bit 256) |
| V6 | `vision_grounding_id: 5` / `tenant_vision_grounding_id: true` | Go | refused, type texts |
| V6b | PATCH `tenant_vision_grounding_id: null` (no name) / `""` | Go | name `""`, id `null`, no lookup |
| V6c | numeric id of a seeded row: PUT (`float64`) and create (`json.Number`) | Go | admitted, name filled |
| V1c | `vision_grounding_id` = the id of a seeded image2text row (production "psychology" shape) | Go PUT | admitted; name unchanged (the id), `tenant_vision_grounding_id` = that id |
| V1b | unchanged TCM-shaped PUT from S1 | Go | grounding name unchanged, tenant grounding id = resolved row, tenant rerank id `null` |
| V7 | PATCH without the pair keys, stored pair valid | Go | stored pair unchanged |
| V8 | `llm_setting` absent | Go | no lookup |
| V9 | PATCH sending only `tenant_vision_grounding_id` = row B against a stored `vision_grounding_id` naming row A | Go | merged then normalized: stored name wins, tenant id = A (fork order) |

Mutants: table save still through the pipeline hook (D3), dialog sends `pipeline_id: ''` (D3), fill overwrites present
keys (D1), visibility on `parser_config` (D7), raptor note on `use_raptor` (D9b), override body with `chunk_method`
(E1), toggle dropped by an inline option type (P1/P4), gate on `parser_config` (G1), gate `every` instead of `some`
(G3), schema not switched (S1), merge step removed (S1/S6), merge over declared keys (S5), defaults spread with
`undefined` (S1b), alpha rule removed (S3), PATCH normalized before the merge (V9), composite name skipped in the
id-only branch (V4a), type bit not checked (V5), id-first lookup removed (V1c), empty name not nulling the id (V3).

## Verification

- Shared goldens (cross-boundary rule) under `internal/service/document/testdata/fork_document_patch_{same_method,
  book,enrichment_override}.json`: Jest renders the dialogs with a mocked request and asserts the body equals the
  golden; Go unit pins run them through `UpdateForkDocument` with the fake validator (D5, D10); the integration tier
  admits them with the real validator (D6). Chat: Jest pins S1-S8 at the `updateChat` call; Go unit pins V1-V9 (with V1c) on
  the SQLite fixture of `chat_rest_update_test.go` (`:32-78`), extended with an image2text row (TCM-shaped composite
  name), a second image2text row (V9) and a rerank-only row (type 16, V5); the existing nine `Create` tests stay green.
- Ported fork tests: `chunk-method-dialog/index.test.tsx` (fs-reads its own source; adapt the path), fork
  `llm-setting-items/__tests__/next.test.ts` vision keys against `ChatLlmSettingFieldSchema`.
- Go: `bash build.sh --test ./internal/service/... ./internal/forksettings/...`, integration tier for D6, help per
  mode after the build. Web: `npm run test`, `type-check`, `lint`, `npx oxfmt --check` on changed files, `build`.
- Live (lab, after deploy, no LLM turn): open the dialog on a throwaway-dataset document and save unchanged (admitted, no
  reset; `fork_document_config` changes only as D5: legacy `ext` removed, absent dialog defaults written, empty pages
  → `[[1,100000]]`, context sizes from the window — the fork dialog's own submit, review r2 #3), toggle reparse vision
  off on a throwaway document (row false), override INHERIT (keys absent), save the r34 stub chat unchanged (stored
  shape as B5), then an unknown grounding name (refused). TCM chat: no save until those pass (B5).

## Deferred (reach evidence)

- `artifact_enrichment_version` stamp: no lab column/writer; enrichment is a run refusal (B3).
- Pipeline parse type in the document dialog (F20), as slice A.
- Go GET/create fill of `_DEFAULT_LLM_SETTING`: not ported on purpose (B5; RC-38).
- RC-38 production fix (fork: stop filling `rerank_blend_alpha` on create/GET, repair stored 0.7 on text-only chats):
  register entry only; operator applies production changes.

## Review r1 dispositions (`review_slice_b_design_r1.md`, Grok `grok-4.7`, BLOCK; all 14 verified by the main agent)

| # | Disposition |
|---|---|
| 1 | Applied: B1 save writer branches on `fork_profile` inside `useChangeDocumentParser`; D3 through the table click path |
| 2 | Applied: B5 switches `use-chat-setting-schema.tsx:77` to the chat-only schema; S1 renders with the real resolver |
| 3 | Applied: B5 reset fills defaults only for absent keys, never `undefined`; tenant ids default `null`; S1b |
| 4 | Applied: B7 fork order (PUT/create normalize submitted; PATCH merge then normalize); V9 |
| 5 | Applied: fixture extended (image2text ×2, rerank-only); V1/V5 retargeted |
| 6 | Applied: B5 states the stored dict is the form defaults; timeout stays absent on purpose |
| 7 | Applied: hard fact and B1 list every reset trigger; D11, D12 |
| 8 | Applied: D7/D7b/D7c, G1 fixture, G3 mixed datasets |
| 9 | Applied: no raptor note in the document dialog; D9b |
| 10 | Applied: composite name from `ResolveInfo`; V4a/V4b |
| 11 | Applied: 23 keys |
| 12 | Applied: nine `Create` tests |
| 13 | Applied: reach list corrected |
| 14 | Applied: two inline option types widen; P4 |

## Review r2 dispositions (`review_slice_b_design_r2.md`, Grok `grok-4.7`, SHIP WITH FIXES; cap reached)

All six verified by the main agent (`handler/chat.go:159, :432`; fork `chat_api.py:558-594`) and applied (r3):

| # | Disposition |
|---|---|
| 1 | Applied: B5 states the exact PUT body and stored shape of an unchanged TCM/stub save (tenant ids); embargo and S1 point at it; V1b |
| 2 | Applied: B7 falsy id-only clear without lookup, JSON null as absent, whole-number `float64`/`json.Number` ids; V6b, V6c |
| 3 | Applied: live check and D5 expect the fork dialog's writes (defaults, pages, context sizes, `ext` removal) |
| 4 | Applied: B2 lists every option type from the dialog to the payload |
| 5 | Applied: D5 stores `general`, sends `naive` (pins the `LegacyParserID` alias) |
| 6 | Applied: citation path |

Remaining risk (after r2; re-review cap reached, operator decides):
- Every PATCH with `llm_setting` re-resolves a stored vision name, so a temperature-only PATCH fails once that model
  row is gone — introduced by porting the fork order (fork behaviour).
- Chat switch keeps schema keys without a reset default (`thinking`, `parameter`) — pre-existing RHF `reset`
  behaviour; S1b pins only the tenant ids. Not fixed here (bug register candidate if observed).
- The open check (116/116 admitted) is an emulation of the TS transform; the D-goldens pin the real one.
- RC-38 holds (production, fork-side fix only; operator applies production changes).
