# Fork dataset settings UI in the lab web (enumeration, 2026-10-28)

Operator D24: the lab web gets the fork's whole vision settings section. Explorer sweep (read-only, file:line
evidence) of the fork `/home/jo/rf/ragflow_p1/web` against the lab `web/`; facts marked INFERRED were not read
directly. Enumeration only; reviewed before a design.

## Hard facts

- Fork `web/src/pages/dataset/setting/index.tsx` picks a `go/` or `python/` variant (`BackendVariant`). The vision
  settings live in `python/` only: `VisionRagSettings` (`python/configuration/common-item.tsx:272`), mounted by
  Naive (`configuration/naive.tsx:63`) and Picture (`configuration/picture.tsx:20`); everything below
  `{enabled && (` (`:341`) shows only when `parser_config.enable_vision_rag` is on.
- The lab `web/src/pages/dataset/setting/` is a single upstream variant (pipeline-operator forms, `parser_config` as
  a loose record). It has no vision field. Its save path (`hooks.ts:83-116`) keeps only `:`-keyed operator configs
  and `normalizeParserConfig` (`hooks/parser-config-utils.ts:62-140`) drops every flat key, so a flat fork config
  is sent as `parser_config: {}` (INFERRED from code).
- The lab Go fork update route refuses a `:`-keyed parser_config before anything else (`errForkSettingsPage`,
  `fork_routes.go:368-370`), and the dataset GET answers `fork_profile` and `fork_parser_config`
  (`fork_routes.go:149-150`); no lab web code reads either key. **So the lab UI cannot save settings of a
  fork-profile dataset today**; the port is the fork's `python/` settings variant for fork-profile datasets, not
  only its vision section.

## 1. Vision section (`python/configuration/common-item.tsx`; defaults `python/index.tsx:82-165`; schema `python/form-schema.ts`)

| key | widget | default | schema | UI line |
|---|---|---|---|---|
| enable_vision_rag | Switch (disabled with chunks) | false | :39 | :307 |
| vision_retrieval_id | SelectWithSearch (VisionRetrieval models), required when enabled | '' | :225, superRefine :295-301 | :345 |
| tenant_vision_retrieval_id | none | — | :226 | — |
| vision_sparse_mode | Select off/bm25/sentence_transformers/miniCOIL | off | :240 | :380 |
| vision_sparse_model_id | Combobox presets + free text, shown for sentence_transformers/minicoil | '' | :241 | :715 |
| vision_quantization | Select none/int8/binary | none | :242 | :423 |
| vision_token_pool | Select none/mean_2/mean_4 | none | :243 | :459 |
| visual_graph_enabled | Switch + "Build now" (`runIndex(id,'visual_graph')`) | false | :231 | :495 |
| visual_graph_scope | Select dataset/file | — | :239 | :552 |
| visual_graph_align_k / neighbor_k / text_k / text_vision_budget / cluster_size | numbers | — | :232-238 | :580-617 |
| visual_graph_clusters / visual_graph_harvest | Switches | — | :235-236 | :666-695 |
| vision_batch_size | number | 8 | :244 | :776 |
| vision_page_dpi | number | 144 | :245 | :816 |
| vision_pool_strategy | Select auto/row_mean/gaussian/conv1d/tile_mean | auto | :253 | :858 |
| vision_pool_max_rows | number (disabled with chunks) | 32 | :254 | :893 |
| vision_autocrop / vision_autocrop_threshold | Switch / number | true / 0.95 | :255-256 | :930, :958 |
| vision_use_toolkit | Switch | true | :252 | :996 |
| vision_search_stages | Select 2/3 | 2 | :257 | :1023 |
| vision_global_prefetch_k | number | 512 | :258 | :1055 |
| vision_candidate_k / topk / sparse_topk / rrf_k | numbers | 128 / 20 / 24 / 60 | :246-249 | :1091-1199 |
| vision_rrf_weights | text | 0.25,0.10,0.65 | :250 | :1235 |
| vision_answer_expansion | Switch | false | :251 | :1262 |
| vision_score_threshold / vision_iou_threshold | numbers | 0 / 0.3 | :259-260 | :1289, :1326 |
| vision_patch_snap | Switch | false | :262 | :1364 |
| vision_patch_percentile | number 50-99 | 90 | :261 | :1391 |

Labels are hard-coded English (only `common.pleaseSelect` is translated). Fields disabled with chunks:
`:328, :365, :882, :919, :947, :985, :1044`.

Artifact toggles (naive form): `artifact_enrichment_enabled` (`:1469`), `artifact_enrichment_vlm_model` (`:1610`,
only when enrichment on), `artifact_heading_prefix_enabled` (`:1509`), element grouping (`:1553`; patches
`configuration/element-grouping.ts:21-35`). i18n keys in `locales/en.ts:659-675` only.

## 2. Other fork-only settings in `python/` the lab lacks

`symbol_domain` (`:228`, `useSymbolMaps` from `hooks/use-corpus-gaps.ts`, missing in the lab), `enable_metadata` /
`built_in_metadata` / `metadata` (`:1744-1830`), `toc_extraction` (`:1432`), `image_table_context_window`
(`:1697`), `overlapped_percent` (`:1729`), `table_column_mode/names/roles` (`configuration/table.tsx:32-42`),
`llm_id`, mineru options, and the per-chunk-method forms (`python/chunk-method-form.tsx:22-31`: Naive, Qa, Resume,
Manual, Table, Paper, Book, Laws, Presentation, Picture, …) with ocr, raptor, graphrag, chunking, keywords,
questions, tags and layout fields.

## 3. Fork submit path and pins

`python/saving-button.tsx:63-98` → `useUpdateKnowledge` → `buildDatasetUpdateRequestBody` →
`extractParserConfigExt` (`hooks/parser-config-utils.ts:88-199`): vision and artifact keys at the top level of
`parser_config`, everything else under `ext` (INFERRED: `visual_graph_*` lands in `ext`, no test covers it).
Pins: `python/__tests__/form-schema.test.ts`, `artifact-enrichment-toggle.test.ts`, `element-grouping.test.ts`,
`saving-button.test.tsx`, `graph-rag-form-fields.test.ts`, `python/hooks.test.ts`,
`hooks/use-knowledge-request.test.ts`, `hooks/tests/parser-config-utils.test.ts`. No fork test renders the vision
controls.

## 4. Missing shared pieces in the lab web

`useSelectLlmOptionsByModelType` (fork `hooks/use-llm-request.tsx:714`), `LlmModelType.VisionRetrieval` (fork
`constants/knowledge.ts:109`), `DataSetContext` (fork `python/index.tsx:45`), `hooks/use-corpus-gaps.ts`, the fork
versions of `use-knowledge-request.ts` / `parser-config-utils.ts` (same file names, different content). Present:
the UI components, `runIndex`, `useTranslate`.

## Open for the design

- Variant selection: by the dataset's `fork_profile` (the lab has no backend variant), not by build.
- The update route expects the fork's request model (validated by the sidecar); confirm the fork variant's body
  (`extractParserConfigExt` output with `ext`) is what `UpdateForkDataset` admits, and that `visual_graph_*` under
  `ext` is what the fork does (INFERRED above).
- `runIndex(…, 'visual_graph')` against the Go API; the VisionRetrieval model list endpoint in Go.
- Frontend tests (`npm run test`, type-check, lint) and the wiring suite (memory: frontend↔backend wire suite).

## Amendments after review r1 (`review_ui_settings_enum_r1.md`, gpt-6-astra, SHIP WITH FIXES)

Corrections:
- (F3) The settings save is refused twice, not sent as `{}`: the page loads the upstream `parser_config` whose keys
  carry `:` (`UpstreamParserConfig`), which the fork update route refuses (`errForkSettingsPage`); and the body
  carries `parser_id`, which the fork's `UpdateDatasetReq` forbids. The port must send `chunk_method` as the fork's
  `buildDatasetUpdateRequestBody` does. (F4) A rename (`{name}`) does go through.
- (F5) The fork body's split: vision/artifact keys at the top level of `parser_config`; `visual_graph_*`,
  `vision_quantization`, `vision_token_pool`, `symbol_domain`, the metadata keys, `toc_extraction`,
  `overlapped_percent`, `llm_id`, `mineru_*`, `table_column_*` under `parser_config.ext`; no top-level request `ext`.
  The lab admits it (the sidecar validates typed keys in `ext`; Go flattens `parser_config.ext`,
  `forksettings/parser_config.go:248-283`; pin `fork_vision_settings_test.go:347`). Open item closed.
- The detail GET (`GetDataset`, `crud.go:315`) answers `fork_profile`/`fork_parser_config` (`forkDatasetKeys`); the
  dataset **list** does not (my earlier note was wrong about the detail GET).
- (F9) `symbol_domain`: schema `form-schema.ts:230`, widget `common-item.tsx:231-236`.
- (F10) The backend picks the fork routes by engine (qdrant), not by profile: a qdrant dataset without a profile row
  reaches `UpdateForkDataset` and fails with `errNoForkProfile` (`dao/fork_profile.go:210`); the variant rule must
  cover it.

Missing pieces the design must include:
- (F1, backend) GET `/models` cannot list a VisionRetrieval model: `entity.ModelType` has no vision_retrieval bit
  (128) in `HumanReadable()` / `ModelTypeFromString` (`internal/entity/types.go:15-130`); the lab
  `model-tree-select` lacks `vision_retrieval_id` / `vision_rerank_id`.
- (F2) The create dialog: the lab's `dataset-creating-dialog.tsx:78-107` sends `parser_id: 'general'`, which the
  fork's `CreateDatasetReq` refuses (extra field; `general` is not a fork method; ledger `:543`). Port the fork's
  create dialog.
- (F6, backend) "Build now" (`runIndex(…, 'visual_graph')`) hits a retired route (`router.go:365-367`); no
  `/symbol_maps` or corpus-coverage routes; the metadata routes exist (`router.go:394-405, 429-434`).
- (F7) Document-level writers: the fork's chunk-method dialog (vision batch size/DPI per document), the enrichment
  override dialog (`parser_config_reset_keys`), the reparse dialog's `enable_vision_rag`; the lab's change-parser
  dialog sends `parser_id`/`parse_type`, which `UpdateDocumentReq` refuses.
- (F8, backend + web) Readers: dataset badges and `useSelectedDatasetsHaveVision` (gates the chat vision panel) read
  `parser_config.enable_vision_rag` from list items; the lab list answers no fork keys.
