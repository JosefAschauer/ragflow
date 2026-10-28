# D24 slice A: the fork dataset settings in the lab web (design r2, 2026-10-28)

Enumeration `ui_settings_enumeration.md` with review amendments (`review_ui_settings_enum_r1.md`). Operator D24
(`decisions.md:86`): the lab web gets the fork's whole vision settings section. TIER complex. Fork reference: web at
`ragflow_p1` `292e19978` (read-only). r2 applies design review r1 (`review_ui_settings_design_r1.md`, gpt-6-astra,
SHIP WITH FIXES, 13 findings, all verified); dispositions at the end.

## Hard facts (verified this session)

Backend and data:
- Routing is by engine: `ForkSettingsMode()` is true on the qdrant engine (`fork_routes.go:35-37`), so every create and
  update takes the fork routes (L18, L31). Lab DB: 27 knowledgebase rows, 27 `fork_dataset_profile` rows, 0 without one.
  The lab deploys only the qdrant engine; the lab web proxies the lab Go API.
- The upstream `knowledgebase.parser_config` of a fork dataset is component-keyed (`["File", "Parser:…", …]`) and holds
  no fork key: `enable_vision_rag` is NULL there on all 27, and the profile row holds it (9 true, 18 false). Profile
  configs are 1.7-3.3 KB.
- Fork keys are answered in one place only: `forkDatasetKeys` (`fork_routes.go:180-183`, takes a `*entity.Knowledgebase`;
  callers `GetDataset` `crud.go:315` and `forkDatasetResponse` `fork_routes.go:354`) adds `fork_profile`,
  `fork_parser_config` and `chunk_method` (fork vocabulary). The list route (`ListDatasets` → `datasetListItemToMap`,
  `utils.go:18`) answers none; nor does any document response.
- `ListDatasets` callers: `DatasetsHandler.ListDatasets` and the MCP handlers (`handler/mcp_server.go:120`,
  `mcp_retrieval.go:52`). The lab web's by-ids fetch (`listDatasetByIds`, `knowledge-service.ts:357`) is the list route
  with `ids=…`.
- `entity.ModelType` (`entity/types.go:28-41`) has bits 1-64 only. The fork has `VISION_RETRIEVAL=128`,
  `VISION_RERANK=256` (`common/constants.py:102-111`), labels by lowercased member name (`model_utils.py:21-22`), and
  parses both names in `calculate_model_type`. Lab `GET /models?type=vision_retrieval`: `ModelTypeFromString` → 0 →
  unfiltered list (`model_service.go:1403-1405, :1494-1504`); labels from `HumanReadable` drop bits 128/256. The fork
  also lists unfiltered for an unknown type (`models_api_service.py:336-357`).
- The same vocabulary has three more copies: `forkquery/route/models.go:23` `typeBits` (readers `models.go:204, :337`,
  `embedding.go:77`) and `ingestion/forkrun/visionmodel.go:20` `visionRetrievalBit`.
- Lab defect (lab-only; the fork parses the names): the model edit writers `AlterModel` (`model_service.go:2350-2354`)
  and `AlterProviderInstance` (`:1988-1997`) rebuild `model_type` through `resolveModelType`, so an edit of row 130 or
  272 drops bits 128/256 and the vision run then refuses the model.
- Lab `tenant_model` rows: type 1 ×2, 9 ×1, 130 ×2 (`jinaai/jina-embeddings-v4`, two active duplicate rows; the vision
  select will list two; pre-existing, not fixed here), 272 ×1 (`jina-reranker-m0`).
- The update route refuses component-keyed `parser_config` before validation (`errForkSettingsPage`) and the fork's
  `UpdateDatasetReq` forbids `parser_id`; it admits the fork body's split (`flattenParserConfigExt`,
  `forksettings/parser_config.go:248-283`; pin `fork_vision_settings_test.go:347`) and compares methods in fork
  vocabulary (`LegacyParserID`, `fork_routes.go:664`). The create route takes `chunk_method`; the upstream create on a
  non-qdrant engine refuses it (`handler/dataset.go:411-414`).
- `visual_graph_enabled` is read at query time too: `DelegationFlags` (`forkquery/route/datasets.go:67-89`) turns on
  visual-graph neighbour expansion for a vision turn over a dataset with the flag true. The run refuses it
  (`canonical_plan.py:404-405`). Stored: true on 1 dataset (TCM copy, `symbol_domain` `tcm`), false on 16, absent on 10.
  The plan's other run refusals (`canonical_plan.py:371-428`, `admission`): parser/layout pairs, RAPTOR, structure
  compile, artifact enrichment, LLM extras, figure description, parent chunks; none is checked at settings time. TOC is
  admitted (`:383-385`).
- No Go route for: `POST /datasets/:id/index` (retired, `router.go:365-367`; "Build now" and the GraphRAG/RAPTOR
  generate buttons), corpus coverage (`coverage_api.py:213, :263`, process-local `_COVERAGE_JOBS`), per-dataset tag
  list/rename/remove, `GET /symbol_maps`. The fork's `/symbol_maps` (`coverage_api.py:63-79, 204-211`) answers
  `sorted(names)` over bundled `rag/res/symbol_maps`, `/config/symbol_maps` and `RAGFLOW_SYMBOL_MAP_PATHS`. In the lab
  the sidecar loads the bundled maps from `/lab-assets/rag/res/symbol_maps` (`canonical_bootstrap.py:378`, from
  `.runtime/vision/rag-res`), the api mounts `/config/symbol_maps` read-only (D13), and `RAGFLOW_SYMBOL_MAP_PATHS` is
  unset in the Go api process.

Web:
- `web/AGENTS.md`: no runtime backend detection, no `<BackendVariant>`/`pickByBackend`/`useIsGoBackend`, no
  `go/`-vs-`python/` dirs; `src/components/ui/` is locked (wrap outside it); colour tokens only; tests under
  `__tests__/`; `en.ts` sentence case; query-key factories mandatory.
- The fork's `setting/python/` has 60+ imports outside its folder (explorer notes `web_closure.md`). Missing in the lab:
  `useSelectLlmOptionsByModelType`, `RAGFlowSelect`, `LlmModelType.VisionRetrieval`, the vision keys in
  `interfaces/database/dataset.ts`, `hooks/use-corpus-gaps.ts`, `parse-configuration/{graph-rag,raptor}-form-fields`,
  `parse-type-form-field`, `data-pipeline-select`, `ocr-options-form-field`, `generate-button/`. `graph-rag-form-fields
  .tsx:23` imports back into `setting/python/configuration/common-item` (cycle).
- The fork's method picker (`python/chunk-method-form.tsx:51-56`, no fallback for an unknown method) took the static
  fork-vocabulary list of `useSelectParserList` through `useIsGoBackend`; the lab's `useSelectParserList`
  (`use-user-setting-request.tsx:154-171`) answers the builtin pipeline ids (`general`, …) whenever the catalogue answers.
- Lab `useUpdateKnowledge` (`use-knowledge-request.ts:342`) callers: the settings page (`setting/hooks.ts:81`) and rename
  (`use-rename-dataset.ts:13`). It rebuilds the body; its `name` (`:378`) is unbound in the destructure and resolves to
  the DOM global `window.name` (pre-existing lab defect, masked by the trailing spread when `name` is passed).
  `normalizeParserConfig` callers: `use-knowledge-request.ts:388` and `use-document-request.ts:680` (slice B).
- The lab has no wiring suite (`web/src/wiring`, `docs/develop/wiring_contracts*` absent).
- Fork vision labels are hard-coded English; the artifact keys are i18n (`locales/en.ts:659-675`). The fork's V badge
  uses palette classes (`knowledge-base-item.tsx:103-106`).

## Impact checked

| Symbol | Tool | Reach | Change |
|---|---|---|---|
| `forkDatasetKeys` | codegraph callers | `GetDataset`, `forkDatasetResponse` | takes the parser id instead of the row so list items can use it |
| `datasetListItemToMap` / `ListDatasets` | codegraph + grep | web list and by-ids; MCP `list_datasets` and retrieval (`mcp_server.go:120`, `mcp_retrieval.go:52`) | fork keys for fork datasets; MCP list output gains them too (accepted: same dataset view) |
| `ModelType.String`/`HumanReadable` | codegraph callers | `setModelInfoTypes`, `ListInstanceModels`, `ListTenantAddedModels`; `String` in error texts | names for 128/256 |
| `ModelTypeFromString`/`FromStrings` | codegraph callers | `resolveModelType` (`AddModel`, `AlterModel`, `AlterProviderInstance`, `addModelToInstance`), google list, `getLLMModelConfig`, `resolveCompositeModelType`, `resolveProviderInstanceModel`, `agenticRag` | parses the two names; review r1: chat/agent check bit 8, embedding resolution `Has(2)` or `model_type & ?` (`dao/tenant_model.go:124`) — no regression |
| `typeBits`, `visionRetrievalBit` | grep (codegraph missed `embedding.go:77`) | `models.go:204, :337`, `embedding.go:77`, `visionmodel.go:93` | collapsed onto `entity` |
| `useUpdateKnowledge` | read | settings page, rename | pass-through of the caller's body |
| `useSelectParserList` | read | lab upstream settings and create dialog | not used by the fork form (own option list) |

The implementer repeats this with Serena for Go method values before the first edit.

## Slicing (reach evidence per deferral)

- **A (this design):** the settings page for fork-profile datasets, the create dialog, the vision model types (list
  and edit writers), fork keys on the dataset list and its vision badge, `GET /symbol_maps`.
- **B (own enumeration, next):** document surfaces (chunk-method dialog `vision_batch_size`/`vision_page_dpi`,
  enrichment override `parser_config_reset_keys`, reparse `enable_vision_rag`, the lab change-parser dialog's
  `parser_id`/`parse_type` refused by `UpdateDocumentReq`) and the chat vision panel (`VisionChatRetrievalSettings`,
  `useSelectedDatasetsHaveVision`, `llm_setting.vision_*`; stored opaquely, `chat.go:843-850`; `vision_rerank_id`
  refused, `chat_fork.go:351-353`). No document response carries the fork document config, so B starts with a backend
  seam.
- **C (deferred, named in the UI):** "Build now" and the GraphRAG/RAPTOR generate buttons (no index route; visual graph
  and RAPTOR are run refusals; standing rule: no paid graph building without an OK), corpus coverage (no route;
  process-local job state needs its own design), the tag table (no per-dataset tag routes; `tag` is a run refusal), the
  pipeline parse type (F20).

## Design (slice A)

### 1. Backend: vision model types (Go)

1. `entity.ModelType` gains `ModelTypeVisionRetrieval = 1 << 7` and `ModelTypeVisionRerank = 1 << 8`; `String` and
   `HumanReadable` emit `vision_retrieval`, `vision_rerank`; `ModelTypeFromString` parses both (fork parity). Unknown
   types keep listing unfiltered (the fork's behavior). The bit-list comment follows.
2. `forkquery/route/models.go` `typeBits` and `forkrun/visionmodel.go` `visionRetrievalBit` are removed; their readers
   use the `entity` constants (one vocabulary). Their pins pass unchanged (same bits).
3. Consequence, in scope: `AddModel`, `AlterModel`, `AlterProviderInstance` keep bits 128/256 (the edit-drops-bits
   defect above is fixed by 1.1; lab-only, so no register entry).

### 2. Backend: fork keys on the dataset list

`ListDatasets` reads the profiles of the page's permitted ids in one query (new `ForkProfileDAO.ProfileConfigs(ctx, db,
ids) map[id]{profile, config}`), only when `ForkSettingsMode()`; each fork item gets `forkDatasetKeys(item, parserID,
profile, config)`. List, by-ids, detail and the MCP list answer the same three keys. `parser_config` stays the upstream
column (F15). The lab picker's `chunk_method === 'tag'` gate (`knowledge-base-item.tsx:121`) becomes live with it.

### 3. Web: run-refusal notes (replaces r1's visual-graph settings refusal)

Settings stay writable as in the fork; the lab refuses at run time. Rule: a slice-A control whose value makes the plan
refuse shows that refusal under the control while the value is set (static text naming the refusal code). The list
follows `admission()` (`canonical_plan.py:371-428`) predicate by predicate:

| predicate (code) | control(s) | note shown when |
|---|---|---|
| `parser:<method>/<layout>` (:373-377) | method select, `layout_recognize` | method not `naive`; layout not DeepDOC/Docling (e.g. MinerU, Plain Text). The note says the lab parses only `naive` PDFs with DeepDOC or Docling, so other file types refuse with any method |
| `raptor` (:388-390) | RAPTOR switch (`raptor.do_raptor`) | on |
| `artifact_enrichment` (:399-400) | artifact enrichment switch | on |
| `visual_graph` (:403-404) | `visual_graph_enabled` | on |
| `llm_extras` (:407-408, `canonical.py:186-195`) | `auto_keywords`, `auto_questions`, metadata extraction with a schema (`enable_metadata` + `metadata`/`built_in_metadata`), `tag_kb_ids` | non-zero / non-empty |
| `parent_chunks` (:417-426) | child-chunk controls (`children_delimiter`) | non-empty after element grouping (the form shows it when non-empty; element grouping on a PDF clears it, so the note follows the same rule) |

Not noted: `toc_extraction` (admitted, :383-385); `structure_compile` (reads `compilation_template_group_id`, which no
dataset settings control writes); `figure_description` (the tenant's `img2txt_id` with DeepDOC, not a dataset
setting; recorded for slice B/W6 as a tenant-level note); the vision sparse/adaptive refusals (refused at write time by
`decideForkVision`, never stored). No backend guard: `visual_graph_enabled` also gates query-time expansion on stored
graph points (TCM), so a settings refusal would make switching it off one-way. The C controls render disabled with the
same kind of note.

### 4. Backend: `GET /api/v1/symbol_maps`

A Go port of the fork's `list_symbol_maps`: login required, the fork's response envelope, `sorted(names)` of the union
over the bundled maps (`/lab-assets/rag/res/symbol_maps`, the copy the sidecar loads), `/config/symbol_maps`, then
`RAGFLOW_SYMBOL_MAP_PATHS` entries when set. Names only, so the override order is not observable and not pinned. Needed
in A so the `symbol_domain` select shows and keeps the stored value; a stored value missing from the list is kept and
resent unchanged (the select renders it as its own option).

### 5. Web: page selection

`pages/dataset/setting/index.tsx` renders the fork form when the detail answer has `fork_profile`, the upstream page
otherwise. This is a per-dataset response field, not backend detection. On this engine every dataset has a profile row
(L18; 27/27); a qdrant dataset without one gets the upstream page, whose save the server refuses (`errForkSettingsPage`
/ `errNoForkProfile` shown); no extra branch.

### 6. Web: the fork form

- Location `web/src/pages/dataset/setting/fork-profile/` (named for the dataset profile, not a backend). Ported:
  `python/index.tsx`, `form-schema.ts`, `general-form.tsx`, `chunk-method-form.tsx`, `category-panel.tsx`,
  `configuration/*`, `saving-button.tsx`, `hooks.ts`, `utils.ts`, `permission-form-field.tsx`. The lab's
  `components/link-data-source*` and `added-source-card` are reused. Not ported (C): `link-data-pipeline*`,
  `tag-table/`, `tag-tabs.tsx`, `tag-word-cloud.tsx`; the Tag method form shows the run-refusal note.
- Load: defaults from the detail's `fork_parser_config` and `chunk_method`, not `parser_config`/`parser_id`.
- Method options: `fork-profile/chunk-methods.ts` is the Python arm of fork `useSelectParserList`
  (`use-user-setting-request.tsx:127-197`): the tenant's `parser_ids` (`value:label` pairs) when non-empty, else the
  static list naive … tag. The lab tenants' `parser_ids` are fork vocabulary (3 tenants: `naive:General,qa:Q&A,…`,
  two with `tag:Tag`). `general` and other pipeline ids are never offered; an unknown stored method renders the empty form.
- Shared pieces: `LlmModelType.VisionRetrieval`/`VisionRerank` (`constants/knowledge.ts`),
  `useSelectLlmOptionsByModelType` (`hooks/use-llm-request.tsx`), the vision keys of `ParserConfig` and `fork_profile?`
  / `fork_parser_config?` on the dataset type (`interfaces/database/dataset.ts`; field list from the sidecar
  `ParserConfig`), `model-tree-select.tsx` entries `vision_retrieval_id`/`vision_rerank_id`, the artifact i18n keys in
  `en.ts` only. `RAGFlowSelect` becomes a wrapper at `components/ragflow-select.tsx` composed from the lab's
  `components/ui/select.tsx` (UI lock). Fork-only components move under `fork-profile/components/`
  (`graph-rag-form-fields`, `raptor-form-fields`, `ocr-options-form-field`, `use-symbol-maps.ts`); `LLMModelItem` gets
  its own file, so the cycle is gone.
- The parse-type field is not rendered (built-in only, F20). Vision labels stay the fork's English literals (recorded
  in the provenance table).

### 7. Web: the save body

- `fork-profile/request-body.ts`: ports of the fork's `buildDatasetUpdateRequestBody` and `extractParserConfigExt`
  (fork `use-knowledge-request.ts:144-190`, `parser-config-utils.ts:88-199`): `chunk_method`, never `parser_id`;
  vision/artifact keys top level of `parser_config`; `visual_graph_*`, `vision_quantization`, `vision_token_pool`,
  `symbol_domain`, metadata, `toc_extraction`, `overlapped_percent`, `llm_id`, `mineru_*`, `table_column_*` under
  `parser_config.ext`; no request-level `ext`.
- `useUpdateKnowledge` becomes a pass-through of the caller's body (no `name` rebuild, so the `window.name` defect is
  gone; a body without `name` has no `name` key). The `normalizeParserConfig`/`isPipelineParserConfig` step moves into
  the upstream page's `useSaveDatasetSetting`. The document hook's own call (`use-document-request.ts:680`) is
  unchanged (B).
- Why the upstream page and its builder stay: rebase seam, not engines. They are upstream files the lab reaches only for
  a profile-less dataset; keeping them unmodified keeps upstream merges clean (narrowest seam), and the selection is
  one line in `index.tsx`.

### 8. Web: create dialog

Lab scope: this web build serves the lab Go API on the qdrant engine, where every create is the fork's (L18/L31) and no
reviewed contract needs a non-qdrant create. `dataset-creating-dialog.tsx` sends `{name, embedding_model?,
chunk_method}` and no `parser_id`/`parse_type`; the method select uses `chunk-methods.ts` and is required with an
empty default, as the fork's Python arm (`dataset-creating-dialog.tsx:63-77, 89-96`). Rejected: a `{name,
embedding_model}` body valid on both engines (loses the method choice).

### 9. Web: list readers

`knowledge-base-item.tsx` (V badge, `hasVisionDataset`) reads `fork_parser_config?.enable_vision_rag`; the badge uses
colour tokens from `tailwind.css`. The chat panel reader is B.

## Shape table

| # | input | path | expected |
|---|---|---|---|
| M1 | `GET /models?type=vision_retrieval`, rows 130, 272, 9 | list | only the 130 rows; labels `["embedding","vision_retrieval"]` |
| M2 | `GET /models?type=vision_rerank` | list | only 272; `["rerank","vision_rerank"]` |
| M3 | `GET /models?type=nonsense` | list | unfiltered (fork parity) |
| M4 | forkquery `byID`/`providerInstance` with `vision_retrieval` | resolver | same rows as before the collapse |
| M5 | `AlterModel`/`AlterProviderInstance` edit of row 130 with `["embedding","vision_retrieval"]` | edit | stays 130 |
| M6 | same for 272 with `["rerank","vision_rerank"]` | edit | stays 272 |
| M7 | `AddModel` with `["vision_retrieval"]` | add | type 128; `?type=embedding` excludes it |
| M8 | forkquery `EmbeddingModelID` (`embedding.go:77`), forkrun `VisionModelID` | resolver | same rows as before |
| L1 | list with two fork datasets and one without a profile row | list | fork keys on the two only; one profile query |
| L2 | `GET /datasets?ids=a,b` | by-ids | same keys as L1 |
| L3 | non-qdrant engine | list | no profile query, no fork keys |
| L4 | MCP `list_datasets` / retrieval without ids | MCP | fork keys present / ids unchanged |
| L5 | picker with a fork `tag` dataset | web | disabled |
| L6 | by-ids where one id is not readable | list | profile query for the permitted rows only |
| S1 | bundled + `/config` maps sharing one name | route | sorted union of names, fork envelope |
| S2 | no `/config` dir, env unset | route | bundled only |
| S3 | no login | route | the fork's auth answer |
| S4 | stored `symbol_domain` not among the names | form | kept and resent unchanged |
| R1 | stored `visual_graph_enabled` true (TCM) → false → true | update | each admitted; note shown while true |
| R2 | layout MinerU / method `book` | form | `parser:` note shown |
| R3 | `raptor.do_raptor` on | form | `raptor` note |
| R4 | artifact enrichment on | form | `artifact_enrichment` note |
| R5 | `auto_keywords` 3 / `tag_kb_ids` set | form | `llm_extras` note |
| R6 | `children_delimiter` non-empty | form | `parent_chunks` note |
| R7 | `toc_extraction` on, method `naive`, DeepDOC | form | no note |
| W1 | detail with `fork_profile` | page | fork form, defaults from `fork_parser_config` |
| W2 | detail without `fork_profile` | page | upstream page |
| W3 | fork form save, vision on | `updateKb` call | equals golden `vision` |
| W4 | fork form save, vision off, method `book` | `updateKb` call | golden `book`: `chunk_method: "book"`, no `parser_id` |
| W5 | rename | `updateKb` call | `{name}` only |
| W6 | upstream page save | `updateKb` call | unchanged from today (normalized pipeline config) |
| W7 | vision on, no `vision_retrieval_id` | form | zod refuses (fork pin) |
| W8 | create dialog, method picked | body | golden `create`: `{name, embedding_model?, chunk_method}` |
| W9 | list item `fork_parser_config.enable_vision_rag` true / false / absent | badge | shown / hidden / hidden |
| W10 | populated builtin catalogue | fork form + create | options in fork vocabulary; `general` never sent |
| W11 | `useUpdateKnowledge` without `name` | `updateKb` call | no `name` key |
| W12 | document change-parser | body | still normalized (B unaffected) |
| W13 | qdrant dataset without profile row | page | upstream page; server refusal text shown |
| W14 | create dialog, no method picked | form | refused by the form, no request |

Mutants: `HumanReadable` without the new bits (M1), filter on 0 bits (M3), `FromString` without the names (M5),
`typeBits` kept with a wrong bit (M4/M8), list without the batch read (L1), profile read before the permission filter
(L6), symbol listing unsorted (S1), page keyed on `parser_config` (W1), builder emitting `parser_id` (W3/W4),
`useUpdateKnowledge` normalizing again (W3) or rebuilding `name` (W11), method options from `useSelectParserList`
(W10), badge on `parser_config` (W9).

## Verification

- Shared goldens (the lab's substitute for the fork's wiring suite, cross-boundary rule):
  `internal/service/dataset/testdata/fork_settings_update_{vision,book}.json` and `fork_settings_create.json`. Jest
  renders the form/dialog with a mocked `updateKb`/`createKb` and asserts the call body equals the golden (files read
  by relative path); Go unit pins run them through `UpdateForkDataset`/`CreateForkDataset` with the fake validator and
  assert the stored config; the integration tier (`TestIntegrationForkDatasetRoutesWithTheRealValidator`) admits them
  with the real validator.
- Ported fork pins under `__tests__/`: `form-schema.test.ts`, `artifact-enrichment-toggle.test.ts`,
  `element-grouping.test.ts`, `saving-button.test.tsx`, `hooks.test.ts`, the builder part of
  `use-knowledge-request.test.ts`, `parser-config-utils.test.ts`; `graph-rag-form-fields.test.ts` keeps its field
  assertions only (it fs-reads `generate-button/`).
- Go: `bash build.sh --test ./internal/entity/... ./internal/service/... ./internal/forkquery/... ./internal/ingestion/
  forkrun/... ./internal/handler/... ./internal/router/...`, the integration tier for the real-validator goldens, help
  per mode after the build.
- Web: `npm run test`, `npm run type-check`, `npm run lint`, `npx oxfmt --check` on changed files, `npm run build`.
- Live (lab, after deploy; no paid call): the TCM copy's settings and a throwaway dataset in the dev server against the
  lab API: unchanged save (admitted, profile row unchanged), a vision field toggled on the throwaway (stored in the
  profile row), create from the dialog (profile row present), `GET /models?type=vision_retrieval` answers the jina-v4
  rows, `GET /symbol_maps` lists the seven maps plus the bundled ones.
- Provenance table in the implementation record: every ported file, fork path and commit, lab deltas.

## Review r1 dispositions

| # | Disposition |
|---|---|
| 1 | Applied: §6 method options, W10/W14 |
| 2, 3 | Applied: r1's settings refusal dropped; §3 run-refusal notes with a stated criterion; R1 |
| 4 | Applied: §1.3, M5-M7; lab-only defect, fixed here |
| 5 | Applied: `RAGFlowSelect` wrapper outside `components/ui/` |
| 6 | Applied: §7 justified by the rebase seam, §8 by lab scope |
| 7 | Applied: §1.2 collapses `typeBits` (three readers) and `visionRetrievalBit`; M8 |
| 8 | Applied: §2 signature, MCP in impact and L4 |
| 9 | Applied: §4 sorted names, `/lab-assets` path, env unset |
| 10 | Applied: §7 pass-through; W3-W5 asserted at the `updateKb` call; W11 |
| 11 | Moot with §3 (no settings guard) |
| 12 | Applied: §9 colour tokens |
| 13 | Applied: §8 required pick, empty default |

## Review r2 dispositions (`review_ui_settings_design_r2.md`, gpt-6.1-sol, SHIP WITH FIXES; cap reached)

| # | Disposition |
|---|---|
| 1 | Applied: TOC admitted, no note; structure compile has no dataset control |
| 2 | Applied: §3 table predicate by predicate; R2-R7 |
| 3 | Applied: figure description dropped from slice A (tenant-level) |

Remaining risk (review r2): the notes are UI text only (a wrong note misleads, stores nothing); run-refused settings
stay storable (pre-existing lab behavior, kept so the TCM flag stays reversible); duplicate jina-v4 rows (pre-existing).
