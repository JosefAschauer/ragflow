# D24 slice A: implementation record (2026-10-28)

Design: `ui_settings_design.md` r2 (`31625b01c`). Worktree `/home/jo/rf/ragflow_go-d24a`, branch `lab/d24a`. Fork
reference: `ragflow_p1` `292e19978` (read-only). Not deployed yet; deploy prerequisites at the end.

## Impact checked

CodeGraph (`codegraph_explore`, callers) and Serena (`find_referencing_symbols`) before the first edit, on
`forkDatasetKeys` (callers `GetDataset`, `forkDatasetResponse`), `ModelType.HumanReadable` (`setModelInfoTypes`,
`ListTenantAddedModels`, `ListInstanceModels`), `ModelTypeFromString` (`finalizeGoogleModelList`,
`ModelTypeFromStrings`, `addModelToInstance`, `ListTenantAddedModels` x2, `AlterProviderInstance`, `AddModel`,
`resolveModelType`). Same reach as the design's table; one extra reader the design did not list:
`finalizeGoogleModelList` keeps type names `ModelTypeFromString` knows, so it now keeps the two vision names (the
Google catalogue has none). `typeBits` / `visionRetrievalBit` readers by grep, including the two test references in
`forkrun/vision_test.go`. Web reach by grep: `useUpdateKnowledge` (rename, upstream settings page),
`normalizeParserConfig` (upstream page through the hook, `use-document-request.ts:680` unchanged).

## What changed

Go:
- `entity.ModelType`: `ModelTypeVisionRetrieval` (128), `ModelTypeVisionRerank` (256); `String`, `HumanReadable`
  and `ModelTypeFromString` know `vision_retrieval` / `vision_rerank`. `forkquery/route` `typeBits` and
  `forkrun.visionRetrievalBit` removed; their readers use the entity constants.
- `ForkProfileDAO.ProfileConfigs` (one `IN` query, decoded as `ProfileConfig`; one undecodable config fails the call,
  as the detail does). `ListDatasets` adds the fork keys to fork-profile items when `ForkSettingsMode()`, reading the
  profiles of the listed (already permitted) rows. `forkDatasetKeys` takes the parser id.
- `GET /api/v1/symbol_maps` (`handler/symbol_maps.go`, login required): sorted union of `*.json` stems over
  `fork_sidecar.symbol_map_dirs` (new config key, absolute paths) then each `RAGFLOW_SYMBOL_MAP_PATHS` entry that is a
  directory; the fork's envelope.

Web (`web/src/pages/dataset/setting/fork-profile/`, provenance below):
- The setting route's default export picks the fork form when the detail answers `fork_profile`
  (`settingPageOf`), the upstream page otherwise (upstream body unchanged, now `UpstreamDatasetSetting`).
- The fork form loads `fork_parser_config` / `chunk_method`, offers fork chunk methods (`chunk-methods.ts`: tenant
  `parser_ids`, else the static list), saves through `forkSettingsSaveBody` = the fork's save transform +
  `buildDatasetUpdateRequestBody` (`request-body.ts`). `useUpdateKnowledge` sends the caller's body.
- Run-refusal notes (`run-refusals.ts`, `components/run-refusal-note.tsx`) under method / layout (`parser`), the
  RAPTOR row (`raptor`), artifact enrichment, the visual graph switch, auto keywords/questions, metadata, tag sets
  (`llm_extras`) and the child delimiter (`parent_chunks`). Slice C controls named in place: GraphRAG/RAPTOR
  generate, visual graph Build now, the Tag method.
- Create dialog: `{name, embedding_model, chunk_method}`, method required, fork vocabulary.
- List item V badge from `fork_parser_config.enable_vision_rag`, colour tokens.
- Shared pieces: `LlmModelType.VisionRetrieval/VisionRerank`, `useSelectLlmOptionsByModelType`, dataset type keys,
  `ModelTypeMap` vision entries, `components/ragflow-select.tsx` (flat-option wrapper over `ui/select`), optional
  `disabled` on `SliderInputFormField`, `MaxTokenNumberFormField`, `DelimiterFormField`, `ChildrenDelimiterForm` (the
  fork's props), `listSymbolMaps`, `en.ts` keys (52 fork keys used by the port, 9 lab note keys).

Shared goldens: `internal/service/dataset/testdata/fork_settings_update_{vision,book}.json`,
`fork_settings_create.json`. The update goldens are the `updateKb` bodies of a full page render over the fixtures
`fork-profile/__tests__/fixtures/detail-{vision,book}.json` (lab profile configs of `gv-o2-deepdoc` and
`o1-docling`, read-only SELECT); Jest asserts the page sends exactly them, Go runs them through the routes.

## Findings during the implementation

1. **The fork form's save is refused by the lab on 26/27 datasets** (design gap). The form fills absent vision keys
   with its defaults (`vision_quantization`/`vision_token_pool` `none` on the 18 vision-off datasets), which is a
   vision-key change, and the lab's coarse null rule (operator decision 2026-10-11) refuses it while a run-deciding
   key is unset on the merged config: `vision_adaptive_scope` is absent on 26/27 profiles and the fork form has no
   control for it. Fix (lab delta, in the form): `vision_adaptive_scope: false` in the form defaults (the only value
   the lab admits; a stored value wins), `nullish` in the schema. The null rule and the lab data are unchanged. Every
   save now states all four run keys; the first save of each dataset takes the vision path (tenant lock, 0 active
   ingestion), later saves change nothing.
2. **Production defect: the fork settings form cannot save a vision-off dataset** whose config stores
   `vision_retrieval_id: null` (the zod field is `z.string().optional()`; the field is hidden while vision is off, so
   the refusal is silent). Production: 5 datasets (read-only probe of `rag_flow.knowledgebase`); lab: 18/27. Fixed in
   the lab schema (`nullish` for the stored-null keys of both stores: `vision_retrieval_id`, `symbol_domain`,
   `visual_graph_*`); register entry to add (separate commit).
3. Pre-existing, unrelated: `TestIntegrationForkDatasetRoutesWithTheRealValidator` fails on its own create body
   (`"ext":{"description":…}`), refused by the inv-176 ext envelope (test 2026-10-10, refusal 2026-10-26 `d8a5ed2b9`).
4. Fork parity, recorded not changed: the form loads `raptor.use_raptor` and `graphrag.use_graphrag` as true and saves
   them; the zod schema strips GraphRAG keys it does not name (retry/timeouts), and the update merge keeps the stored
   ones (integration run). The fork form has no `raptor.do_raptor` control (the design's R3 control), so the `raptor`
   note shows under the RAPTOR row when a stored `do_raptor` is truthy.
5. The web dependency install on this host (npm 12) omits the lockfile's peer `monaco-editor`; `npm run build` needs
   `npm install --no-save monaco-editor@0.55.1` first (environment, not this change).

## Deviations from the design

| Design | Implementation | Why |
|---|---|---|
| §4 bundled maps at `/lab-assets/rag/res/symbol_maps` | `fork_sidecar.symbol_map_dirs` lists the directories (lab yaml: that path, `/config/symbol_maps`) | the Go api had no assets root; a container path stays out of Go source |
| §7 normalization moves into the upstream page's `useSaveDatasetSetting` | dropped; the upstream file is unchanged | the page keeps only operator keys, so the step is a no-op there (`normalizeParserConfig({})` is `{}`); W6 pins the unchanged body |
| §9 `hasVisionDataset` | not ported | no consumer, also in the fork |
| W1/W2/W13 page render | pure `settingPageOf` decision tested | the upstream page does not render in jsdom (two attempts hung) |
| L4 MCP | pinned at the service with MCP's argument set (no ids) | `fetchAllDatasetIDs` reads only `id` (existing pins) |
| R3 RAPTOR switch (`raptor.do_raptor`) | note keyed on the stored `do_raptor` under the RAPTOR row | the fork form has no such control (finding 4) |
| Live "unchanged save, profile row unchanged" | first save admitted (states the run keys, F13 id, `use_raptor`/`use_graphrag`), second save changes nothing | finding 1 and fork parity |
| `tag-item.tsx` (not listed) | ported (tag set selector; `llm_extras` note) | used by book/laws/paper/presentation and the general form; not in the not-ported list |
| GraphRAG generate test assertions | dropped with the generate button (C) and the non-English locale checks (`en.ts` only) | slice C, design's `en.ts`-only rule |

## Shape table: pins

| # | pin |
|---|---|
| M1-M3, M7 | `service/model_service_test.go` `TestListTenantAddedModelsFiltersAndLabelsVisionTypes`, `TestAddModelParsesVisionRetrieval` |
| M4, M8 | existing `forkquery/route` (`TestEmbeddingAvailabilityIsTheForks`, `TestEmbeddingModelIDIsTheForks`, `TestGoldens`) and `forkrun` `TestVisionModelResolver*` (unchanged, same bits) |
| M5, M6 | `TestModelEditsKeepVisionTypeBits` |
| L1, L2, L4, L6 | `service/dataset/list_test.go` `TestListDatasetsAddsTheForkKeys` (one profile query, permitted rows only) |
| L3 | `TestListDatasetsWithoutForkModeReadsNoProfile` |
| L5 | existing `knowledge-base-item.test.tsx` tag case (the list now answers `chunk_method`) |
| S1, S2 | `handler/symbol_maps_test.go` `TestSymbolMapNamesAreTheForks`; config `TestForkSidecarSymbolMapDirs` |
| S3 | `router/router_test.go` `TestRouterSetupRegistersSymbolMapsBehindAuth` |
| S4 | `fork-profile/__tests__/chunk-methods.test.ts` (symbol domain options) |
| R1-R7 | `fork-profile/__tests__/run-refusals.test.ts`; wiring in `save-body.test.tsx` |
| W1, W2, W13 | `setting/__tests__/index.test.tsx`; `fork-profile/hooks.test.ts` |
| W3, W4 | `fork-profile/__tests__/save-body.test.tsx` (page render, golden equality); Go `fork_settings_golden_test.go`, `TestIntegrationForkSettingsGoldensWithTheRealValidator` |
| W5, W11 | `hooks/__tests__/use-update-knowledge.test.tsx` |
| W6 | `setting/hooks.test.tsx` (operator-keyed and empty configs saved as before) |
| W7 | `fork-profile/__tests__/form-schema.test.ts` |
| W8, W14 | `datasets/__tests__/dataset-creating-dialog.test.tsx`; Go golden pins |
| W9 | `knowledge-base-item.test.tsx` vision badge |
| W10 | `chunk-methods.test.ts` (populated builtin catalogue never reaches the options) |
| W12 | `use-document-request.ts` unchanged |

Mutants (every one fails its pins; log `mutants.md` in the session scratchpad, reproduced here): M1 `HumanReadable`
without the vision names; M3 filter on 0 bits; M5 `FromString` without the names; M4 byID / providerInstance wrong
bit; M8 embedding.go / forkrun wrong bit; L1 no keys / per-row reads; L6 profile read over request ids; L3 no engine
gate; S1 reverse sort / env ignored; S3 route unregistered; W1 page on `parser_config` / form on `parser_config`;
W3/W4 builder emits `parser_id`; W3 hook normalizes again; W11 hook rebuilds `name`; W10 options from
`useSelectParserList`; W9 badge on `parser_config`; W8 create sends `parser_id`; W14 method optional; R3 raptor on
`use_raptor`; R2 parser note unwired; S4 stored domain dropped; N1 `vision_retrieval_id` back to `optional`; N2
adaptive-scope default dropped.

## Verification

- Go unit: `docker/go-lab-test.sh -count=1 ./internal/entity/... ./internal/service/... ./internal/forkquery/...
  ./internal/ingestion/... ./internal/handler/... ./internal/router/... ./internal/server/... ./internal/dao/...
  ./internal/mcp/... ./internal/forksettings/... ./cmd/...` → 56 packages ok, exit 0. `gofmt -l internal/` empty.
- Go integration (real validator, app image with the ingestor's mounts, no network, SQLite):
  `TestIntegrationForkSettingsGoldensWithTheRealValidator` PASS (vision, book, create).
- Web: `tsc` 210 errors = baseline 210 (none new); `npm run lint` exit 0 (one new warning: an unused destructured
  `loading` in the ported fork `saving-button.test.tsx`); `oxfmt --check` clean on the changed files; Jest 146 suites,
  12 failing / 19 tests = the baseline's failing set exactly; `npm run build` exit 0 (with finding 5).

## Provenance (fork `ragflow_p1` at `292e19978` → lab)

| Fork file | Lab file | Lab delta |
|---|---|---|
| `pages/dataset/setting/python/index.tsx` | `fork-profile/index.tsx` | built-in only (no parse type, pipeline select, generate data); defaults → `form-defaults.ts`; context → `dataset-context.ts`; onSubmit stub removed |
| same (defaults block) | `fork-profile/form-defaults.ts` | `vision_adaptive_scope: false` (finding 1) |
| `python/form-schema.ts` | `fork-profile/form-schema.ts` | `nullish` stored-null keys (finding 2), `vision_adaptive_scope` |
| `python/hooks.ts` | `fork-profile/hooks.ts` | loads `fork_parser_config`/`chunk_method`, built-in mode; one reset; fork methods; dead tag/loading hooks removed |
| `python/saving-button.tsx` | `fork-profile/saving-button.tsx` | builder applied here (`forkSettingsSaveBody`); unused `GeneralSavingButton` removed |
| `python/configuration/common-item.tsx` | `fork-profile/configuration/common-item.tsx` | Build now → slice C note; notes; symbol domain keeps a stored value; `LLMModelItem` → `components/llm-model-item.tsx` |
| `python/configuration/{naive,book,laws,manual,one,paper,presentation,audio,email,picture}.tsx` | same names | layout field with OCR options and the parser note; auto-extras note; parent-chunks note (naive) |
| `python/configuration/{qa,resume,table,tag,knowledge-graph,element-grouping}` | same names | none |
| `python/{general-form,chunk-method-form,category-panel,configuration-form-container,chunk-method-learn-more,utils}` | same names | lab permission field reused; category panel: fork methods, Tag → slice C note |
| `python/components/tag-item.tsx` | `fork-profile/components/tag-item.tsx` | `llm_extras` note |
| `components/parse-configuration/{graph-rag,raptor}-form-fields.tsx` | `fork-profile/components/` | generate → slice C note; `RAGFlowSelect` wrapper; raptor note |
| `components/ocr-options-form-field.tsx` | `fork-profile/components/` | `RAGFlowSelect` wrapper |
| `hooks/parser-config-utils.ts` (extract*) + `hooks/use-knowledge-request.ts` (builder) | `fork-profile/request-body.ts` | none in behaviour |
| `components/layout-recognize-form-field.tsx` (OCR part) | `fork-profile/components/fork-layout-recognize-form-field.tsx` | wraps the lab field |
| `hooks/use-corpus-gaps.ts` (`useSymbolMaps`) | `fork-profile/components/use-symbol-maps.ts` | query key factory |
| `hooks/use-user-setting-request.tsx` (Python arm) | `fork-profile/chunk-methods.ts` | |
| `hooks/use-llm-request.tsx` `useSelectLlmOptionsByModelType` | lab `hooks/use-llm-request.tsx` | none |
| `components/knowledge-base-item.tsx` (badge) | lab file | reads `fork_parser_config`; colour tokens |
| `pages/datasets/dataset-creating-dialog.tsx` (Python arm) | lab file | no backend variant |
| Tests: `python/__tests__/*`, `python/hooks.test.ts`, `hooks/use-knowledge-request.test.ts`, `hooks/tests/parser-config-utils.test.ts` | `fork-profile/__tests__/`, `fork-profile/hooks.test.ts` | paths; lab shapes; generate and non-English checks dropped |

Vision labels stay the fork's English literals.

## Deploy prerequisites

- Lab config `service_conf.go-lab.yaml` (back up first): `fork_sidecar.symbol_map_dirs:
  ["/lab-assets/rag/res/symbol_maps", "/config/symbol_maps"]`.
- Binary from this branch (help per mode in the app image), recreate api/admin/ingestor; web dev server against the
  lab API for the live checks: TCM and a vision-off throwaway dataset saved twice (first save admitted on the vision
  path with 0 active ingestion; second save no change), create from the dialog, `GET /models?type=vision_retrieval`,
  `GET /symbol_maps`.

## Remaining risk

The notes are UI text only. The first save of a dataset with chunks and a vision collection (TCM) takes the vision
path (adaptive scope stated, F13 id); if its record or collection state refuses, that is the live check's finding.

## Diff review r1 dispositions (`review_ui_settings_diff_r1.md`, gpt-6-astra, SHIP WITH FIXES)

| # | Disposition |
|---|---|
| 1 | Applied: `/symbol_maps` lists dot files as pathlib does (`.x.json` → `.x`, `.json` → `.json`); test and comment follow. Mutant (filter restored) killed. |
| 2 | Applied: the "no default false" pins read `form-defaults.ts`. Mutant (`artifact_enrichment_enabled: false` seeded) killed. |
| 3 | Applied in part: the list logs the dataset ids and the decode error before its generic answer; it still fails closed (one undecodable profile is a write-path defect to surface, not to drop silently). |

Rerun after the fixes: `go-lab-test.sh ./internal/handler/ ./internal/service/dataset/` ok; the artifact test 17 passed.
