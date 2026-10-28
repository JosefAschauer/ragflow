# Review r1: fork dataset settings UI enumeration (D24)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended in-model.
Scope: `ui_settings_enumeration.md` at ff686f52c. Read-only; Codex left the tree unchanged.
Line drift: the main checkout moved to 73002f919 (merge slice/fset4a) during the review. Lines below are cited at
ff686f52c. At 73002f919 `fork_routes.go` shifted: `forkDatasetKeys` is now :180-182, the `componentScopedSettings`
refusal :407.

## Impact checked

CodeGraph is initialized (lab and fork). Serena covers Go only: its project config ignores `web/`, so frontend
reachability rests on CodeGraph plus reading the callback bodies.

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `DatasetService.UpdateForkDataset` (fork_routes.go:367) | codegraph callers, Serena | `DatasetsHandler.UpdateDataset` (handler/dataset.go:442-447). The handler takes it whenever `ForkSettingsMode()` is true, i.e. when the doc engine is `qdrant` (fork_routes.go:35-37). That is the whole engine, not one dataset. Next: `validateForkRequest` (raw body to the sidecar, no key renaming, :90-100), `updateForkDatasetPass`, `ForkProfileDAO.UpdateConfig` (errors with no profile row). |
| `CreateForkDataset` | codegraph callers | `DatasetsHandler.CreateDataset` (handler/dataset.go:249-255), same engine switch. Writes `ForkProfileV1` server-side (:262-263). Upstream column = `UpstreamParserConfig` (component-keyed, crud.go:213-257). |
| `forkDatasetKeys` | codegraph callers | `GetDataset` (crud.go:315) and `forkDatasetResponse` (create/update responses). **Not** the list route (`datasetListItemToMap`, utils.go:18). |
| `useSaveDatasetSetting` (web hooks.ts:83) | codegraph, read | settings page `index.tsx:149` → `useUpdateKnowledge`. |
| `useUpdateKnowledge` (use-knowledge-request.ts:342) | codegraph, read | settings save; dataset rename (`use-rename-dataset.ts:13-19`, body `{name}`). |
| `normalizeParserConfig` (parser-config-utils.ts:62) | codegraph, read | `useUpdateKnowledge`; `useSetDocumentPipelineParser` (document change-parser). |
| `ListTenantAddedModels` (GET /models) | codegraph callees, read | `model_service.go` → `ModelType.HumanReadable()` (types.go). No `vision_retrieval` bit. `ModelTypeFromString("vision_retrieval")` = 0 (types.go:112-130). |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | enumeration:81-84; internal/entity/types.go:15-130; internal/service/model_service.go (`"model_type": …HumanReadable()`) | Section 4 lists only the missing frontend hook and enum. The backend cannot supply a VisionRetrieval list at all: GET `/api/v1/models` emits `HumanReadable()` names and `entity.ModelType` has no `vision_retrieval` (128) bit. `?type=vision_retrieval` maps to 0 and matches nothing. The fork hook filters on `model_type.includes('vision_retrieval')` (fork use-llm-request.tsx:714-760). The lab `model-tree-select.tsx` also lacks the fork's `vision_retrieval_id`/`vision_rerank_id` entries (fork :43, :47). | Add the model-type gap (Go enum and listing, or a fork-profile model route) to the enumeration as a backend dependency. Add `model-tree-select` to the shared pieces. | VERIFIED (code). Live rows not probed. |
| 2 | High | enumeration (no section); web/src/pages/datasets/dataset-creating-dialog.tsx:78-107; validation_utils.py:349-352, 763-780 | The create writer is missing. On the qdrant engine every create goes to `CreateForkDataset`. The lab dialog sends `parse_type` + `parser_id: 'general'`. `CreateDatasetReq` takes `chunk_method` as input (`parser_id` is a serialization alias only) under `extra="forbid"`, so the request is refused. `general` is also not a fork chunk method. The ledger records this (go_migration_execution.md:543-544). The profile is assigned server-side, so no client profile switch is needed. | Enumerate the create dialog (fork `pages/datasets/dataset-creating-dialog.tsx`, `chunk_method`). | VERIFIED |
| 3 | High | enumeration:13-21; web hooks.ts:50-73, 83-116; web/src/hooks/use-knowledge-request.ts:366-390; validation_utils.py:1070-1077 | The lab settings save hits two refusals, not one. (a) The page loads the upstream `parser_config`, not `fork_parser_config`. For a fork dataset that column is component-keyed (`UpstreamParserConfig`), so the `:` keys survive the save filter and `isPipelineParserConfig` sends them unchanged → `errForkSettingsPage`. The enumeration says "sent as `parser_config: {}`", which is the wrong mechanism. (b) Independently, the body carries `parser_id` (form pick :59-68, spread via `additionalFields`), which `UpdateDatasetReq` forbids. Stripping component keys alone would still be refused. | Correct the INFERRED line. Record both blockers. The port must send `chunk_method` (the fork's `buildDatasetUpdateRequestBody`, fork use-knowledge-request.ts:144-190, does). | VERIFIED |
| 4 | Medium | enumeration:19 | "The lab UI cannot save settings of a fork-profile dataset today" is too broad. Dataset rename sends `{name}` only. It passes the component-key guard and the validator and reaches the name update. Only the settings form and document parser changes are blocked. | Distinguish the blocked writers from the partial writer that works. | VERIFIED (code) |
| 5 | Medium | enumeration:71-73; fork hooks/parser-config-utils.ts:88-197 | The top-level/`ext` split is wrong. `visual_graph_*` does go to `ext` (inference confirmed). So do `vision_quantization`, `vision_token_pool`, `symbol_domain`, metadata keys, `toc_extraction`, `overlapped_percent`, `llm_id`, `mineru_*` and `table_column_*`. `raptor`, `graphrag` and the base parser keys stay top-level. The body is admitted: sidecar `ParserConfig.validate_typed_ext_fields` type-checks typed keys inside `ext` (validation_utils.py:662-670), and Go flattens `parser_config.ext` (`flattenParserConfigExt`/`mergeParserConfig`, forksettings/parser_config.go:248-283). The fork sends no top-level `ext` key (its `...ext` is a rest spread). The request-level `ext` (`DatasetExtFields`, forksettings/dataset.go:34-52) is a different, restricted envelope. | Replace the split with the actual one. Answer the open item "does UpdateForkDataset admit it": yes, via that chain. Existing pin: fork_vision_settings_test.go:347 ("null quantization through ext"). | VERIFIED |
| 6 | Medium | enumeration:84, :92; internal/router/router.go:365-367 | "Present: `runIndex`" is only the client helper. The Go route `POST /datasets/:id/index` was retired ("replaces the retired RunIndex/TraceIndex/DeleteIndex /index routes"), so "Build now" (`runIndex(id,'visual_graph')`, fork common-item.tsx:292) gets a 404. The fork's `/symbol_maps` and corpus-coverage routes (fork utils/api.ts:275, knowledge-service.ts:581-592; `useSymbolMaps` common-item.tsx:231) are not registered in the lab either. The metadata routes are present (router.go:394-405, 429-434). | List these as missing Go endpoints. Metadata needs none. | VERIFIED |
| 7 | Medium | enumeration (no section); fork components/chunk-method-dialog/index.tsx:92-138, 261-353; fork pages/dataset/dataset/enrichment-override-dialog.tsx:47-84; fork hooks/use-document-request.ts:610; lab use-document-request.ts:656-686 | Document-level writers are missing. The fork's chunk-method dialog carries `vision_batch_size`/`vision_page_dpi` and a vision notice. The enrichment override dialog writes the artifact toggles plus `parser_config_reset_keys`. The fork reparse dialog sends `enable_vision_rag` (reparse-dialog.tsx:19-116, use-run-document.ts:16), which the Go run route already accepts (document.go:236). In the lab, the change-parser dialog sends `parser_id`+`parse_type`, which `UpdateDocumentReq` (validation_utils.py:706-720, `chunk_method` only, extra forbidden) refuses. The lab reparse dialog has no vision toggle. | Add a document-surface section (dialogs, reset keys, run option). | VERIFIED |
| 8 | Medium | enumeration (no section); fork components/knowledge-base-item.tsx:91-163; fork pages/next-chats/chat/app-settings/chat-prompt-engine.tsx:5-51, chat-settings.tsx:85-92; internal/service/dataset/utils.go:18 | Readers are missing. The fork's dataset picker badges and `useSelectedDatasetsHaveVision` (which gates the chat `VisionChatRetrievalSettings` panel and `llm_setting.vision_*`) read `parser_config.enable_vision_rag` from list items. The lab list route never carries fork keys, and detail answers the fork config under `fork_parser_config`. A straight port reads the wrong key and hides the vision panel. | Enumerate list/detail readers and the chat/search vision settings. Decide where fork keys are read (detail-only today). | VERIFIED (code) |
| 9 | Low | enumeration:62 | `symbol_domain` is form-schema.ts:230 (`:228` is inside `tenant_vision_retrieval_id`). Widget is common-item.tsx:231-236. | Fix the citation. | VERIFIED |
| 10 | Low | enumeration:88 | "Variant selection by the dataset's `fork_profile`": the backend routes by engine (`ForkSettingsMode`, qdrant), not by profile. A qdrant dataset without a profile row still goes to `UpdateForkDataset`, and `UpdateConfig` fails with `errNoForkProfile` (dao/fork_profile.go:210-211). | Name the non-profile-on-qdrant case in the design's variant rule. | VERIFIED (code) |

## Verified clean

- fork_routes.go:149-150 (`fork_profile`/`fork_parser_config` on GET) and :368-370 (`errForkSettingsPage` before validation) at ff686f52c. No lab web code reads either key.
- Fork `index.tsx` variant pick; `VisionRagSettings` common-item.tsx:272, `{enabled && (` :341, naive.tsx:63, picture.tsx:20.
- form-schema.ts vision lines :39, :225-262 and superRefine :295-301. Every field in section 1 exists in the sidecar `ParserConfig` with matching defaults (validation_utils.py:542-640).
- `extractParserConfigExt` span :88-197. `normalizeParserConfig` drops flat keys but re-homes `chunk_token_num`/`metadata`/children onto component keys (lab parser-config-utils.ts:62-140). "Drops every flat key" is close but not exact.
- Lab has `SelectWithSearch`, `Switch`, `Spin`, `SliderInputFormField`, `ModelTreeSelect` (without the vision entries). It lacks `hooks/use-corpus-gaps.ts` and `DataSetContext`.
- No AGENTS.md conflict: the port is frontend + Go. No runtime import of ragflow_p1 is implied.

## Tests touched

None (document review). Pins relevant to the design: fork_vision_settings_test.go:347-351 (vision keys through `parser_config.ext`), fork_routes_integration_test.go:60-83 (ext flattening on create/update), handler/fork_settings_test.go (engine dispatch).

## Verdict

SHIP WITH FIXES. The enumeration is right that the fork settings page cannot be saved today. Its INFERRED mechanism, the
`ext` split and "runIndex present" are wrong, and it leaves out the create flow, document dialogs, list/chat readers and
three backend gaps (VisionRetrieval model type in /models, the retired /index route, symbol maps/coverage). Correct it
before the design.
