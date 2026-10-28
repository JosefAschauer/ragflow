# Review r1: D24 slice A design (fork dataset settings UI)

Reviewer: codex gpt-6-astra (profile: default), findings verified and extended in-model.
Scope: `ui_settings_design.md` (untracked, working tree at ca219cd43). Read-only; Codex left the tree unchanged
(`git status --short` shows only this file and the design as new).

## Impact checked

CodeGraph is initialized (lab and fork). No Serena in this reviewer's session; Codex used Serena for Go references.
Literal greps filled two CodeGraph misses (marked).

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `ModelTypeFromString` (types.go:112) | codegraph callers | `ModelTypeFromStrings`, google `finalizeGoogleModelList` (google.go:91), `resolveModelType` (→ `AlterModel`, model_service.go:2352), `addModelToInstance` (:585), `AlterProviderInstance` (:1994), `ListTenantAddedModels` (:1405 filter, :1483 repair), `AddModel` (:2726) |
| `ModelTypeFromStrings` (types.go:135) | codegraph callers | `resolveModelType`, `getLLMModelConfig` (chat_pipeline.go:2007, tests bit 8), `resolveCompositeModelType` (model_factory.go:1067), `resolveProviderInstanceModel` (:943), `agenticRag` (agentic_pipeline.go:128/137, bit 8) |
| `ModelType.HumanReadable` (types.go:82) | codegraph callers | `setModelInfoTypes` (model_factory.go:408 → `ModelTypeMap`; only reader of a name is `doc_parse`, model_call.go:313), `ListInstanceModels` (:2262), `ListTenantAddedModels` (:1550) |
| `ModelType.String` (types.go:52) | codegraph callers, read | error texts in `resolveModel`/`resolveProviderInstanceModel`/`dispatch_model.go`; `GobEncode`/`checkGobEncodability` are false edges |
| `modelTypesFromBitmask` (model_factory.go:1078) | codegraph | `ResolveModelType` → `chat_session.go:1864`; fixed 7-type list, ignores 128/256 today and after (not touched by the design) |
| forkquery `typeBits` (route/models.go:23) | codegraph refs + grep | `byID` (:204), `providerInstance` (:337), **and `embedding.go:77`** (CodeGraph missed it). Separate bit constant `forkrun/visionmodel.go:20` (`visionRetrievalBit`) |
| `datasetListItemToMap` (utils.go:18) | codegraph callers | `ListDatasets` (crud.go:551) only |
| `ListDatasets` | grep (CodeGraph showed no callers) | `handler/dataset.go:215` (HTTP list + by-ids), `handler/mcp_server.go:120` `mcpListDatasets` (full maps to MCP clients), `handler/mcp_retrieval.go:52` (ids only) |
| `forkDatasetKeys` (fork_routes.go:180) | codegraph | `GetDataset`, `forkDatasetResponse`; signature takes `*entity.Knowledgebase` (list items are `KnowledgebaseListItem`) |
| `CreateForkDataset` / `UpdateForkDataset` | codegraph + read | handler engine switch (`ForkSettingsMode`); update: `componentScopedSettings` → validator → `updateForkDatasetPass` → `UpdateConfig` closure → `planForkDatasetConfig` (`DatasetParserConfigBlock`, `PlanVisionGuard`, `DatasetChunkMethodBlock` with `LegacyParserID`, `verifyForkVisionSelection`) → `decideForkVision` |
| Profile-config writers (guard reach, §3) | codegraph + grep | `CreateForkDataset` (fork_routes.go:301), `updateForkDatasetPass` (:464), backfill `migration.go:1372`, **labdata importer `importer.go:653`** (TCM copy), document snapshot `fork_profile.go:233` (document rows), `applyForkKB` (llm_id/metadata only), `PropagateVisionSettings` (VISION keys only) |
| `visual_graph_enabled` readers | grep (literal) | sidecar plan `canonical_plan.py:404` (KB config only); **query time** `forkquery/route/datasets.go:85` `DelegationFlags` → registry `VisualGraph` (neighbour expansion, golden VG1) |
| `useUpdateKnowledge` (web hooks/use-knowledge-request.ts:342) | codegraph + read | `useSaveDatasetSetting` (setting/hooks.ts), rename |
| `normalizeParserConfig` | codegraph | `useUpdateKnowledge` :388, `use-document-request.ts:680` |
| `useSaveDatasetSetting` | codegraph | settings page `index.tsx` |
| create dialog `onSubmit` | read | `useSaveKnowledge.onCreateOk` (pages/datasets/hooks.ts:34) → `useCreateKnowledge` → `kbService.createKb`; only create writer in the web |
| `knowledge-base-item.tsx` | grep + read | `KnowledgeBaseFormField` in chat basic settings, agent retrieval form, search settings, create-agent form; lab already gates `item.chunk_method === Tag` (:121) |
| `useSelectParserList` (web use-user-setting-request.tsx) | read (Codex) | fork `useSelectChunkMethodList` (python/hooks.ts:59) → common-item / category panel |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | High | design:147-162; web/src/hooks/use-user-setting-request.tsx:154-171; fork python/hooks.ts:59, python/chunk-method-form.tsx:51-56 | The ported method picker is fed by the lab `useSelectParserList`, which returns the builtin-pipeline catalogue ids (`general`, …) whenever `/pipelines?type=builtin` answers. The fork chose the static fork list via `useIsGoBackend` (forbidden here). The fork form dispatches `ConfigurationComponentMap[chunk_method]` with no fallback, and `general` is not a fork chunk method. | Give the fork form its own method-options source in fork vocabulary (the static list, or catalogue ids mapped through `LegacyParserID` semantics), shared by selector, category panel and dispatch. Add a shape cell with a populated catalogue. | VERIFIED (Codex, re-read) |
| 2 | Medium | design:118-126, :7 hard facts :33-37; internal/forkquery/route/datasets.go:67-89; forkquery/registry.go:53-58 | §3 treats `visual_graph_enabled` as a run-only flag. It is also the live query-time master gate: `DelegationFlags` admits visual-graph neighbour expansion when a vision dataset has it truthy. That is the TCM copy today (golden VG1). With V4 (true→false admitted) and V1 (false→true refused), switching it off on the TCM copy is a one-way door. The copied graph rows stay, the expansion stops, and only SQL or a re-import restores it. | Correct the hard fact. Then either admit false→true where the dataset holds visual-graph rows (or was imported with `visual_graph: true`), or drop the settings refusal (see #3). At minimum, add shape cell V6 (TCM true→false→true) and say in the UI that turning it off is irreversible. | VERIFIED (code) |
| 3 | Medium | design:118-126, :44-46, :163-164 | Policy inconsistency. Slice A renders RAPTOR (`raptor.do_raptor`), artifact enrichment, LLM extras (auto keywords/questions), structure-compile groups and figure description as enabled controls. These are also plan-mode refusals (`canonical_plan.py:388-412`; RAPTOR and structure compile read the document config, which the snapshot copies from the KB config; visual graph reads the KB config), yet only `visual_graph_enabled` gets a settings-time refusal. F-f refuses only vision-admission settings (ledger :722-726). The design does not state its criterion, so every other control still saves a value that refuses every later parse. | State the rule. Either (a) settings-time refusal for every plan refusal a dataset setting triggers (each with its writers and an enable-transition cell), or (b) none beyond F-f: render a refusal note next to each run-refused control, as for the C controls. Given #2, (b) is cheaper and keeps the TCM copy editable. | VERIFIED |
| 4 | Medium | design:72-73, :107-109; model_service.go:2350-2354 (`AlterModel`→`resolveModelType`), :1988-1997 (`AlterProviderInstance`) | The writer enumeration omits `AlterModel`. Both edit writers rewrite `model_type` from the names the client sends. Today an edit that echoes the listed labels of row 130/272 (`["embedding"]`, `["rerank"]`) stores 2/16 and drops bits 128/256. Sending `vision_retrieval` also maps to 0. The lab's vision run then refuses the model (`forkrun` needs bit 128). This is a pre-existing lab-only loss (the fork parses the names). It is fixed only if `HumanReadable` and `ModelTypeFromString` change together. | Answer §1.3: admit (see Open items). Add `AlterModel` to §1.3 and the impact table. Add cells M5/M6: edit round trip of 130 and 272 keeps the bits, with a mutant that drops parsing. Record the pre-existing defect in `production_bug_register.md` if it is not already there (lab-only; the fork is unaffected). | VERIFIED (backend); web edit form echoing the labels SUSPECTED |
| 5 | Medium | design:156-157; web/AGENTS.md:128-135 | Porting `RAGFlowSelect` into `components/ui/select.tsx` breaks the shared UI component lock. Changes there need explicit user approval; adaptations go into wrappers outside `components/ui/`. | Put the fork's `RAGFlowSelect` (or a wrapper over the lab `Select`) under `fork-profile/components/` or `src/components/`. Otherwise ask the operator explicitly. | VERIFIED (Codex, re-read) |
| 6 | Medium | design:180-185 vs :174-178, :114-116, :202; internal/handler/dataset.go:268-277, :411-414 | §8 and §7 contradict each other. §7 keeps two save builders "because there are two server contracts (the upstream PUT on other engines)" and L3 pins a non-qdrant list. §8 drops the upstream create body because "other engines are not served by this web build". On a non-qdrant engine the upstream create answers `Extra inputs are not permitted: chunk_method`, so the dialog cannot create there. Also, "AGENTS: Go backend only" does not imply "qdrant only". | Pick one stance and cite the lab scope, not AGENTS. Recommended: this build targets the qdrant engine (all 27 datasets are fork-profile). The upstream page stays only as the surface for a profile-less qdrant dataset (its save answers the server refusal), and L3 stays as a backend cell. Record that non-qdrant creates are refused. | VERIFIED |
| 7 | Low | design:74, :105-106; internal/forkquery/route/embedding.go:77 | `typeBits` has three readers, not two: `EmbeddingModelID`'s lookup (`typeBits[typeEmbedding]`) also reads it. A fourth vocabulary sits in `forkrun/visionmodel.go:20` (`visionRetrievalBit = 1 << 7`). | Name all three readers. Collapse `visionRetrievalBit` onto `entity.ModelTypeVisionRetrieval` in the same change (one vocabulary, AGENTS "collapse duplicates"). | VERIFIED |
| 8 | Low | design:70, :113-116; fork_routes.go:180-184; crud.go:551; handler/mcp_server.go:120, mcp_retrieval.go:52 | `forkDatasetKeys` takes `*entity.Knowledgebase`, so the list needs a signature change (parser id plus profile/config). `ListDatasets` has MCP callers the impact table omits. `mcpListDatasets` will now hand `fork_parser_config` (1.7-3.3 KB each) to MCP clients. `mcpRetrieval` pages through every dataset (100 per page) and now pays one profile query per page. | Add both MCP callers to the impact table. Change `forkDatasetKeys` to take the parser id. Add cell L4: MCP list output and retrieval id resolution unchanged apart from the added keys. | VERIFIED |
| 9 | Low | design:128-135, :208-209, :221; fork coverage_api.py:63-79, 204-208; docker/compose.go-app.yml:33, :36, :103-105; vision_sidecar/canonical_bootstrap.py:127-151, :261 | §4 details. (a) The fork answers `sorted(names)` only, so "override wins" (S1) and the "dir order reversed" mutant are unobservable in the response. (b) The api container has two bundled candidates, `/sidecar/vendor/rag/res/symbol_maps` and `/lab-assets/rag/res/symbol_maps`. The design names a host path. (c) `RAGFLOW_SYMBOL_MAP_PATHS` is not in the Go api's environment: `fork_sidecar.env: []`, and the bootstrap sets it only for answer-mode children. Reading it in Go is a no-op in the lab. | S1: assert the sorted union, deduplicated, and drop the order mutant (or pin order through a path-returning helper). Name the container path the sidecar's loader uses (`/lab-assets/rag/res`, the fork's `get_project_base_directory()/rag/res`) via config, not a literal. Keep env parity but say it is unset in the lab. | VERIFIED |
| 10 | Low | design:174-176, :212, :222, :227-230; web/src/hooks/use-knowledge-request.ts:366-389 | The lab `useUpdateKnowledge` rebuilds the body from fixed keys. `name` is not destructured, so `name` at :378 binds the DOM global `window.name` (typed `void` in lib.dom, so it compiles). A caller that omits `name` sends `name: window.name`. The spread restores it only when the caller passes `name`. A W3/W4 golden built from the ported builder cannot catch transport changes like this one or the re-normalization mutant. | Make the shared hook pass the caller's body through (fix the `name` binding; pre-existing latent bug). Assert W3/W4/W5 at the `updateKb` call (hook-level Jest with the service mocked), not at the builder output. | VERIFIED (code); runtime `window.name` value SUSPECTED |
| 11 | Low | design:118-122; internal/forkquery/labdata/importer.go:653; dao/fork_profile.go:233 | The §3 writer list omits the labdata importer (writes the TCM copy's `visual_graph_enabled: true`) and the document snapshot (copies the KB config into document rows). Neither bypasses the guard: the importer is an operator copy, not a change, and the plan reads the KB config only (`canonical_plan.py:369, :404`). | List both with the reason they are out of reach, so the guard's writer enumeration is complete (first-shot rule). | VERIFIED |
| 12 | Low | design:189; fork components/knowledge-base-item.tsx:103-106 | The fork's V badge uses palette classes (`bg-purple-100 text-purple-700 dark:…`), which web/AGENTS.md "Color Tokens" forbids. | Use project tokens in the port and record the delta in the provenance table. | VERIFIED |
| 13 | Low | design:182; fork pages/datasets/dataset-creating-dialog.tsx:89-96, :63-77 | The fork's Python arm defaults `chunk_method` to `''` and requires a pick (zod superRefine). The design defaults to `naive`. | Either keep the fork's required pick or record the default as a lab delta. Both are admitted by `CreateForkDataset`. | VERIFIED |

## Hard-fact challenges

- "visual_graph_enabled: … the run refuses it" is true but incomplete. The flag is also read at query time
  (`forkquery/route/datasets.go:85`, `DelegationFlags`) and gates visual-graph neighbour expansion (finding 2).
- "`typeBits` … its two readers": there are three (finding 7).
- The bundled symbol-map path the sidecar loads is `/lab-assets/rag/res/symbol_maps` (`activate(resource_base="/lab-assets")`,
  canonical_bootstrap.py:378). It comes from `.runtime/vision/rag-res`, not from `vision_sidecar/vendor/rag/res` (finding 9).

## Open items: recommendations

- **§1.3, admit vs list only: admit.** Fork parity (`calculate_model_type`). Listing only leaves the edit writers
  (`AlterModel`, `AlterProviderInstance`) mapping `vision_retrieval` to 0, so any edit still drops bits 128/256 (finding 4).
  No regression found. The chat and agent image checks test bit 8. Embedding resolution of row 130 uses `Has(2)`, or SQL
  `model_type & ? > 0` (dao/tenant_model.go:124). `modelTypesFromBitmask` ignores the new bits as it does today. The only
  visible change is in `String()` error texts (`"embedding,vision_retrieval"`).
- **§7, move `normalizeParserConfig`: move it** into `useSaveDatasetSetting` and keep one transport hook. Make that hook a
  pass-through (finding 10). Keep the document hook's own call (`use-document-request.ts:680`) unchanged (slice B), with a
  cell for it.
- **§8, drop the upstream create body: yes, for this build.** No reviewed contract or ledger gate needs this web build to
  create datasets on a non-qdrant engine. Every lab dataset is fork-profile, and the lab web proxies the lab Go API. Justify
  it by lab scope, not by AGENTS, and make §7/§2 consistent with it (finding 6). Rejected alternative: a `{name,
  embedding_model}` body works on both engines but loses the method choice.

## Missing shape-table cells

| # | input | expected |
|---|---|---|
| M5 | `AlterModel` / `AlterProviderInstance` edit of row 130 with `["embedding","vision_retrieval"]` | stays 130 (mutant: FromString without the names → 2) |
| M6 | same for 272 with `["rerank","vision_rerank"]` | stays 272 |
| M7 | `AddModel` with `["vision_retrieval"]` only | row type 128; `GET /models?type=embedding` excludes it |
| M8 | forkquery `EmbeddingModelID` (embedding.go:77) after the collapse | same row as before |
| V6 | TCM copy: true → false → true | decided per finding 2 (today's design: refused, one-way) |
| V7 | create with `parser_config.ext.visual_graph_enabled: true` | refused, no rows |
| V8 | absent → false; null → true; top-level and `ext` disagree | admitted; refused; the flattened winner decides (pin which) |
| V9 | stored true, method change without `parser_config` (`DatasetChunkMethodBlock` keeps VISION keys only) | key dropped, admitted (it is a true→absent change); state it |
| L4 | MCP `list_datasets` / retrieval with no ids | fork keys present / ids unchanged |
| L5 | picker with a fork `tag` dataset (lab `knowledge-base-item.tsx:121`) | disabled (gate becomes live once the list answers `chunk_method`) |
| L6 | by-ids where one id is not readable | profile query only for the permitted rows |
| S3 | `/symbol_maps` without login | the fork's auth answer |
| S4 | stored `symbol_domain` not among the listed names | form keeps and resends it unchanged |
| W10 | populated builtin catalogue | method options in fork vocabulary; `general` never sent (finding 1) |
| W11 | `useUpdateKnowledge` called without `name` | body has no `name` key (finding 10) |
| W12 | document change-parser after the §7 move | still normalized (slice B unaffected) |
| W13 | qdrant dataset without profile row | upstream page; save answers `errForkSettingsPage`/`errNoForkProfile` text |

## Verified clean

- The `ext` split (§7) matches the fork's `buildDatasetUpdateRequestBody`/`extractParserConfigExt`. `UpdateForkDataset`
  flattens `parser_config.ext` and compares chunk methods in fork vocabulary (`LegacyParserID`, fork_routes.go:664). Sending
  `chunk_method` and never `parser_id` is right. `symbol_domain` survives flattening (Codex: typed in the sidecar
  `ParserConfig`).
- The request-level `ext` envelope cannot carry `visual_graph_enabled` (`DatasetExtFields` admits two columns only).
  `apply_kb` and `PropagateVisionSettings` never write it. The plan reads the KB config only, so document-level writers are
  no bypass.
- The fork form's metadata modal in Setting mode returns values to the form and calls no route
  (`use-manage-modal.ts:440-458`). The guarded `/metadata/config` routes (`refuseForkMetadataConfig`) are not reached in
  slice A.
- Page selection keyed on the per-dataset `fork_profile` field is not backend detection (web/AGENTS.md:44-46). No `go/` or
  `python/` dirs; `fork-profile/` is named for the profile.
- Symbol maps are read at answer time only (`canonical_bootstrap.py:261`). The ingestor's missing `/config/symbol_maps`
  mount does not affect parses.
- No runtime import or mount of ragflow_p1 is implied. Go stays the mutation applier for the dataset and profile rows.

## Tests touched

None (plan review). Relevant existing pins: `fork_vision_settings_test.go:347` (ext flattening), `golden_test.go:43`
(VISION_PARSER_CONFIG_KEYS), `test_canonical_query.py:914-956` (VG1/VG0, the query-time visual-graph gate),
`components/__tests__/knowledge-base-item.test.tsx`.

## Verdict

SHIP WITH FIXES. Fix before implementation:
- the method-picker vocabulary (1);
- the visual-graph refusal's premise and its one-way door, plus the rule that decides which run refusals get a
  settings-time check (2, 3);
- `AlterModel` and the edit round trip in §1.3 (4);
- the `components/ui` lock (5);
- the engine-scope contradiction between §7 and §8 (6).

Findings 7-13 are small amendments. Pre-existing defects for the register: the edit writers drop bits 128/256 (4) and
`useUpdateKnowledge` binds `window.name` (10).
