# D24a diff review r1 (e4fd80c91..cf43e46ec, /home/jo/rf/ragflow_go-d24a)

Reviewer: codex gpt-6-astra (profile: default); findings verified in-model, plus in-model additions (marked).
Codex raw output: /tmp/codex_d24a_diff_r1_20261028.md (exit 0). Tree after Codex: only untracked .codegraph/ and a new untracked .serena/ (Serena project dir created by the run; no tracked file changed).

## Impact checked
CodeGraph initialized in the worktree (Codex: CLI explore/callers/callees/impact; Serena find_referencing_symbols for the MCP callbacks CodeGraph misses). In-model: `codegraph callers ModelType.String`, grep for literals.
- ModelType.String: resolveModelConfigByID (ingestion dispatch_model.go:201), ModelFactory.resolveModel / resolveProviderInstanceModel / modelInfoFromTarget (model_factory.go:200, 703, 775), harness GobEncode / checkGobEncodability. All stringify the REQUESTED single type, so 128/256 only appear when vision is requested. Clean.
- ModelType.HumanReadable: setModelInfoTypes, ListTenantAddedModels, ListInstanceModels. Rows 130 / 272 now also list vision_retrieval / vision_rerank (intended; web filters with includes()).
- ModelTypeFromString: AddModel, addModelToInstance, AlterProviderInstance, ListTenantAddedModels x2, finalizeGoogleModelList, ModelTypeFromStrings, resolveModelType, forkquery route byID/providerInstance. The route only resolves chat/embedding/rerank/vision_retrieval (models.go:17-20, route.go:520, vision.go:114-116), whose bits equal the deleted typeBits map (1/2/16/128). No behaviour change there.
- forkDatasetKeys: GetDataset, forkDatasetResponse, ListDatasets (new).
- ListDatasets: handler/dataset.go:215, MCP mcpListDatasets (mcp_server.go:120), mcpRetrieval → fetchAllDatasetIDs (mcp_retrieval.go:52). Profile lookup runs over the already-permitted, paginated rows (crud.go:677-691).
- ProfileConfigs: only ListDatasets.
- ListSymbolMaps: router.go:355 inside v1 (auth group; pinned by TestRouterSetupRegistersSymbolMapsBehindAuth).
- parseForkSidecarConfig: ParseDocEngineConfig → server init; absolute-path check on symbol_map_dirs.
- useUpdateKnowledge: use-rename-dataset.ts:13 (body {name}), upstream setting/hooks.ts:81 (operator-keyed parser_config or {}), fork-profile saving-button.tsx:30.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/handler/symbol_maps.go:44 (+ symbol_maps_test.go:29) | Dot-prefixed `*.json` files are dropped; the fork's `Path.glob("*.json")` (coverage_api.py:79-87) lists them. Comment "glob semantics: no dot files" describes glob.glob, not pathlib. Scenario: `/config/symbol_maps/.x.json` is selectable in the fork, absent in the lab list. | Drop the HasPrefix(".") filter; keep stem semantics (`.json` alone → stem `.json`); fix the test expectation and comment. | VERIFIED (Codex; code read) |
| 2 | Low | web/src/pages/dataset/setting/fork-profile/__tests__/artifact-enrichment-toggle.test.ts:16-19, 53, 144 | The "no default false" pins read `index.tsx`, but the defaults moved to `form-defaults.ts`; seeding `artifact_enrichment_enabled: false` / `artifact_heading_prefix_enabled: false` in the real defaults leaves the pins green (invariant 117 guard is blind). | Read `form-defaults.ts` (or assert on `buildForkSettingsFormDefaults(t)` output). | VERIFIED (Codex mutation probe; file read) |
| 3 | Low (in-model) | internal/service/dataset/crud.go:686-689 | One undecodable fork config now fails the whole list (web list, MCP list, MCP retrieval without ids → "cannot resolve accessible datasets") and the cause (dataset id, decode error) is discarded without a log line. Recorded as intended ("as the detail does"), but the detail fails one dataset while the list fails all. Only reachable by a row not written through UpdateConfig. | At least `common.Warn`/log the wrapped error before mapping to "database operation failed"; consider skipping the fork keys for that row instead of failing the list. | VERIFIED (code); severity a judgment call |

No finding on: save body, pass-through hook, refusal predicates, model bits, symbol_maps envelope/auth, colour tokens, query key factory, en.ts case.

## Verified clean
- Save body: `request-body.ts` extract*/buildDatasetUpdateRequestBody are byte-identical to fork 292e19978 (hooks/parser-config-utils.ts, use-knowledge-request.ts:144ff); `forkSettingsSaveBody` = the fork SavingButton transform; ParseType is numeric (1/2) in both trees, so the builder's `normalizedMode === 1` branch fires (chunk_method kept, pipeline_id null). Lab hooks.ts deltas vs fork hooks.ts are exactly the recorded ones (fork_parser_config source, parse_type BuiltIn, pipeline_id '', no embd_id/parser_id fallbacks); schema deltas are only the recorded nullish keys + vision_adaptive_scope. Goldens' body keys are all in updateDatasetAllowedFields (handler/dataset.go:417-422).
- Pass-through (read in-model): `normalizeParserConfig` (web/src/hooks/parser-config-utils.ts, tail) returns only `scoped`; with `{}` input chunk_token_num/metadata/enable_children are undefined, so no `GeneralChunker:SixApplesFall` / `Extractor:AutoExtractDefault` node is emitted: `{}` → `{}`. The old hook's `name` shorthand resolved to the global `window.name` (lib.dom), always overridden by the caller's `name` (rename and upstream page both send it); undefined keys vanished in JSON either way; `normalizeParserConfig` was a no-op for both callers (rename: undefined; upstream: `{}` or ':'-keyed → isPipeline passthrough). No body change.
- vision_adaptive_scope:false default matches the sidecar/forksettings absent default (forksettings/vision.go:30 `get(..., false)`).
- Run refusals vs canonical_plan.py:361-427: raptor (do_raptor, non-dict truthy), visual_graph, artifact_enrichment, llm_extras (requests_model_capability canonical.py:186-195 incl. metadata_extraction_enabled), parent_chunks all match at dataset level; structure_compile / figure_description / toc are excluded by the reviewed design (§3, lines 138-139). Residual cosmetic deltas: method 'general' (admitted by admission, flagged by refusesParser) is never offered by the fork option list; Number("0") vs Python truthy "0" for string-typed auto_keywords.
- /symbol_maps: envelope {code:0,message:"success",data:[sorted names]} matches get_json_result; env RAGFLOW_SYMBOL_MAP_PATHS split by os.PathListSeparator, dirs only; login required. Dedup of dirs by resolve() is irrelevant once names are a set.
- Colour tokens: `text-state-warning`, `bg-accent-primary-5`, `text-accent-primary` exist (tailwind.config.js:98) and are used elsewhere; no hex/palette classes in fork-profile/. Query key factory `SymbolMapKeys`; service layering via `listSymbolMaps` in knowledge-service.ts. No en.ts title-case strings added. src/components/ui untouched.
- Create dialog fork-only: design §8 explicitly rejects a non-qdrant create (upstream create would refuse `chunk_method`, handler/dataset.go:411-415) — by design, not a finding.
- Symbol domain `{label:'None', value:''}` Radix item: identical in the fork (common-item.tsx:254 at 292e19978, same @radix-ui/react-select 2.1.4) and the full-page Jest render passes; fork parity.

- List `chunk_method` (in-model): `datasetListItemToMap` (service/dataset/utils.go:34) emitted only `parser_id`; `chunk_method` is a new list key. Web list readers outside fork-profile: `knowledge-base-item.tsx:131` (`=== DocumentParserType.Tag`, 'tag' in both vocabularies) now disables tag-method datasets in chat/agent pickers — fork parity, pinned L5. Other `chunk_method` reads (dataset/index.tsx:211, parsing-status-cell.tsx, change-parser-dialog.tsx) are document/detail records, not list items.
- Item 8, ported code vs lab components (partial in-model): `common-item.tsx` diffed against fork 292e19978 — deltas are only the recorded ones (notes, Build now → UnavailableNote, symbolDomainOptions, LLMModelItem moved, useSymbolMaps factory); no `@/components` import changed. `ChunkMethodItem` (now also in the create dialog) shows the `parser` note for a non-naive pick there too (UI text only). The other ported configuration files and the shared-component prop additions (`disabled` on slider/max-token/delimiter/children-delimiter, `RAGFlowSelect` wrapper vs the fork's allowClear/group-capable one) rest on tsc (no new errors), the full-page golden render and Codex's check; not diffed line by line by the reviewer.

## Provenance of clean claims
Opened in-model: model_factory.go / dispatch_model.go String() sites, forkquery route type names, ListDatasets body + MCP callers, symbol_maps.go + fork coverage_api.py, request-body.ts / hooks.ts / form-schema.ts / index.tsx / saving-button.tsx / common-item.tsx vs fork, run-refusals.ts vs canonical_plan.py/canonical.py, normalizeParserConfig, tailwind tokens, goldens. Accepted from Codex (not reopened): HumanReadable/FromString write paths (AddModel, AlterProviderInstance, finalizeGoogleModelList, model_type==0 repair), parseForkSidecarConfig init path, Serena MCP reference sweep.

## Tests touched
Not rerun by the reviewer (read-only; invoker's runs recorded in ui_settings_impl.md). Codex ran only an in-memory mutation probe for finding 2.

## Verdict
SHIP WITH FIXES (three Low items; none blocks the save path, model resolution or permissions).
