# U8: Timeline compile kind kept (D7) — enumeration and design r2 (2026-12-10)

r2 folds sol r1 (`../../review_u8design_sol_r1.md`, APPROVE WITH CHANGES; Codex's raw REJECT rested on F1, which
the review agent re-rated Medium after reading the code). Every finding is applied:
- F1: §1 and §6 now state the Qdrant write gate. It is pre-existing and registered as **RC-644** (C).
- F2: wording only. One seam call is kept, and the call-site count is 11.
- F3: the §6 test command.
- F4: P2's mutant claims, and a fan-out fixture for the direct chain pin.
- F5: P7 and P8 restore the two dropped timeline assertions.
- F6: the web pin covers the trace kind literal, a surviving edge, the `en` keys, the W2 maps and the W5 key.
- F7: `--syncer` is counted as reach and gets a help check.

Q1 (web half in scope): yes.

Base: `spike/go-qdrant-rc1` at `ad283959ff`; code unchanged since U7 `a21c3efdb0`. Ruling: PLAN §1 D7 ("Keep"
Timeline compile kind), the rule "How kept capabilities are carried" (lab code in untagged lab files; one line per
call site; upstream `!ee` stubs stay byte-identical). Decision B: U8 runs after U15 and the first measurement, amends
its own L-sections and re-runs the verifier scoped to its diff.

## 0. Scope: two source commits (PLAN row amendment)

The PLAN U8 row names `18a0b0b4f` (Go, 29 files). The web half of the same capability left in **`998096ce38`**
("fix(compilation): fix unecessary frontend", #22575): the timeline X6 view, its adapter, the renderer case, the
`Timeline` members of `CompilationTemplateKind`, `ProcessingType`, `GenerateType`, `TraceType`, `ViewMode`, and six
locale files. Production has the view (`ragflow_p1/web/src/components/structure-graph/timeline-x6-graph/`). D7 keeps
the capability, and U7 restored its web card the same way, so U8 restores both commits. The PLAN U8 row is amended in
U8's records commit to name `998096ce38`. **Reviewer question Q1:** is the web half in U8's scope?

## 1. Hard facts (lead-verified this session)

- **Seam symbols at HEAD** (`git grep`). Every read of an upstream `!ee` seam:

  | Stub (byte-identical, stays) | Reads at HEAD |
  |---|---|
  | `common/stub.go:5` `additionalKindTaskTypes = map{}` | `common/types.go:331` (KindToVariant), `:355` (KindToTaskType) |
  | `structure/stub.go:7` `isChainKind` (list only) | `structure/chain.go:309`, `structure/structure.go:281` |
  | `structure/stub.go:11` `postprocessAdditionalKind` (no-op) | `structure/structure.go:290` |
  | `knowledge_compile/dataset_log_kinds_stub.go:5` `additionalStructureTaskTypes` (nil) | `dataset_log.go:41`, `:45` (package-var initialisers), `:130` (normalizeTaskType); test `dataset_log_test.go:96` |
  | `service/dataset/compilation_kinds_stub.go:5` `additionalStructureCompilationKinds` (nil) | `compilation_status.go:136`, `:156` |
  | `service/datasetartifact/stub.go:20` `additionalDatasetStructureKinds` (nil; moved here from `service/dataset_structure_kinds_stub.go` after `18a0b0b4f`) | `datasetartifact/structure_graph.go:717` |
  | `service/stub.go:448` `additionalBuiltinTemplates` (nil; moved from `compilation_templates_stub.go`) | `compilation_template_service.go:306` |

  (`common/`, `structure/` = `internal/ingestion/component/knowledge_compiler/…`; `knowledge_compile/` =
  `internal/ingestion/knowledge_compile/`.)
- **Template.** `internal/ingestion/knowledge_compile/templates/timeline.yaml` is still in the tree (last change
  `fb2699f9b3`). `loadBuiltinTemplates` (`compilation_template_service.go:300-314`) drops every template whose kind
  `KindToVariant` rejects, so timeline disappears from the palette through the kind map alone. Once G1 maps
  `timeline`, the palette lists it with no edit in the service (pin P6).
- **Readers already timeline-aware at HEAD (no change):** `engine/types/compilation.go:43` (canonical compile kinds),
  `agentic_rag/tool_navigate_structure.go:75,265` (catalog kinds), `KwdToVariant` (`writer.go:1536-1554`, delegates to
  `KindToVariant`, so G1 fixes its 11 callers: reader, pipeline executor, document status, wiki refresh).
- **Sibling sweep, Go** (`TaskTypePageIndex|"PageIndex"|"page_index"`, non-test, 36 lines): the other hits are
  tree/page_index-only hierarchy checks (`structure/graph.go:155`, `consumer.go:1617,1645`,
  `structure_graph.go:652,724,1374,1418,1481`, `nlp/datasetnav.go:929,1479,1788`, `engine/types/compilation.go`).
  None of them had a timeline arm at `18a0b0b4f^`. No post-removal list lacks one.
- **Sibling sweep, web** (`ViewMode.MindMap|GenerateType.MindMap|ProcessingType.mindmap|TraceType.MindMap|
  CompilationTemplateKind.{MindMap,KnowledgeGraph}`, non-test): seven files. Five are in `998096ce38`'s list. The other
  two, `chunk/representation/hooks/use-graph-entity-search.ts` and `utils/compilation-template-util.ts`, had no
  timeline arm at `998096ce38^`, and production has none either.
- **Pickaxe** (`git log 18a0b0b4f^..HEAD -S imeline`): the other commits are `fc356f03d6`, `a56c359eb7`, `d531538aad`,
  `215ba0d44b`, `f7050f258d`, `35b616ea8c`, `7697b394ec`, `72ea8b06dd` and `753c8f94e4`. Their timeline lines are the
  agent log, dataflow and wiki-version timelines, a home-page test fixture that already lists `Timeline`
  (`home/templates/compilation-view.test.tsx:60`), and comments. None is a compile-kind removal.
- **Restore source against production:**
  - Go: `chain.go` at `18a0b0b4f^` differs from `ragflow_p1`'s only in comment wording and in
    `common.MetaStringSlice` vs prod's `metaStrings` (a later upstream move). `ChainKinds`,
    `dropIsolatedTimelineEntities` and the `Run` post-processing are the same logic. `types.go` and `structure.go`
    in prod carry the same `timeline` arms.
  - Web: `timeline-x6-graph/index.tsx` and `types.ts` at `998096ce38^` are identical to prod. `hooks/use-x6-graph.ts`
    differs by a later upstream layout fix (`nodeSize`, `ranksep 80`, `nodesep 120`), and the adapter uses `fontSize`
    24 where prod has 12. Both are later upstream changes, so `998096ce38^` is the restore source.
- **Reach (by call path):** the lab compiles through the Go `KnowledgeCompilerComponent`
  (`knowledge_compiler/component.go`) → `structure.Run`, under `--ingestor`. The kind maps G1-G5 are shared code,
  read by every server mode that links them (`--api` serves the palette, status and structure routes; `--syncer`
  re-parses connector documents through the same document service). Every mode counts as reach (r2, sol F7). No
  dataset-kind gate exists in
  `knowledge_compile`, `knowledge_compiler` or `knowledge_compiler_wiring.go`, so fork and `?dataset_kind=upstream`
  datasets take the same path. The vendored Python `knowlege_compile/structure.py`
  (`cleanup_timeline_isolated_entities`) is reached only from vendor-internal callers (`rag/svr/task_executor*.py`,
  `rag/flow/compiler`) and sidecar tests. No canonical mode imports it, so nothing in `vision_sidecar/` changes.
- **Wire (web → Go):** `use-dataset-generate.ts:145-147` sends `TraceType` as the `kind` of
  `GET /datasets/:id/compilation/status` (`router.go:395`), and `normalizeCompilationKind` resolves it
  (`compilation_status.go:143-157`). Generation is scheduler-driven (`runGenerate` throws `compileNotSupported`), so a
  timeline compile starts when a dataset is bound to a template group that contains the timeline template. The
  structure view reads `GET /datasets/:id/artifacts/structure?kind=` (`router.go:405`) →
  `resolveDatasetStructureKind`.
- **Lab stored state (read-only, 22:05Z):**
  - `compilation_template`: 3 rows, all `wiki`.
  - `knowledge_compile_docs`: 3 rows. `knowledge_compile_docs_backlog` and `knowledge_compile_docs_inflight`: 0 rows.
  - `compile_kwd=timeline` points: 0 in every qdrant-go collection (172.20.0.2).

  No stored read fails today, and U8 changes no stored row.
- **Pre-existing, not U8 (RC-644, C; r2, sol F1):** the lab engine (qdrant) fails structure kinds in two places:
  - **Read:** `artifacts/structure` answers 500 "dataset structure graph unsupported on doc engine \"qdrant\"", for
    `kind=mindmap` too (control below).
  - **Write:** a non-empty structure compile, timeline included, fails at `WriteMergedStructure`'s engine gate
    (`writer.go:364-376`, `:698-706`). `consumer.go:884-891` returns that error, so the batch fails and is left for
    retry. The same gate already hits `knowledge_graph` and `mind_map`, which the palette offers today.

  No lab dataset is bound to a structure template, and the prod census shows 0 use. U8 makes timeline selectable
  under the same gate as its siblings and does not change the gate. The timeline view cannot render in the lab, and a
  timeline compile cannot complete there. The jest and Go unit pins cover the code; the runtime probe shows only kind
  resolution.
- **Controls on the live U7 binary `ac3469b5`** (`res/probes_pre.txt`, script `res/u8_probe.sh`, dataset
  Psychology):

  | Probe | Answer |
  |---|---|
  | builtins | kinds `knowledge_graph, mind_map, page_index, session_essence, session_graph, tree, wiki` (no `timeline`) |
  | `compilation/status?kind=timeline` | `102` "unsupported compilation kind" (control `kind=mindmap`: `0`, idle) |
  | `artifacts/structure?kind=timeline` | `101` "invalid structure kind: \"timeline\"" (control `kind=mindmap`: the 500 above) |

## 2. Go sites (enumeration)

Lab files are untagged, with lab names. Each seam read in §1 except one changes by one identifier at its call site,
11 production call sites in all. The exception is `compilation_template_service.go:306` (`additionalBuiltinTemplates`,
§1). It keeps calling the `!ee` stub on purpose: `timeline.yaml` is in the shared directory, so the stub's empty extra
list is correct (r2, sol F2). Stub files are untouched.

| # | File | Change |
|---|---|---|
| G1 | new `common/kinds_lab.go` | `const TaskTypeTimeline = "Timeline"` (restored constant) and `var labKindTaskTypes = map[string]string{"timeline": TaskTypeTimeline}` |
| G1a | `common/types.go:331`, `:355` | `additionalKindTaskTypes` → `labKindTaskTypes` (2 one-line swaps) |
| G2 | new `structure/timeline_lab.go` | `labIsChainKind(kind) = kind == TypeList \|\| kind == Type("timeline")` (the `ChainKinds` set at `18a0b0b4f^`); `labPostprocessKind(kind, rows)` runs `dropIsolatedTimelineEntities` for `timeline`, otherwise returns rows; `dropIsolatedTimelineEntities` restored verbatim from `18a0b0b4f^:…/structure/chain.go` |
| G2a | `structure/chain.go:309`, `structure/structure.go:281` | `isChainKind` → `labIsChainKind` |
| G2b | `structure/structure.go:290` | `postprocessAdditionalKind` → `labPostprocessKind` |
| G3 | new `knowledge_compile/dataset_log_lab.go` | `var labStructureTaskTypes = []string{kccommon.TaskTypeTimeline}` |
| G3a | `dataset_log.go:41`, `:45`, `:130` | `additionalStructureTaskTypes` → `labStructureTaskTypes`. Go orders package-var initialisation by dependency, so `allDatasetTaskTypes` sees the lab slice whichever file declares it. The result equals the `18a0b0b4f^` order (Wiki, Tree, Graph, Mindmap, Timeline, PageIndex; structure: Graph, Timeline, PageIndex) |
| G4 | new `service/dataset/compilation_kinds_lab.go` | `var labStructureCompilationKinds = map[string]string{"timeline": "Timeline"}` |
| G4a | `compilation_status.go:136`, `:156` | `additionalStructureCompilationKinds` → `labStructureCompilationKinds` |
| G5 | new `service/datasetartifact/structure_kinds_lab.go` | `var labDatasetStructureKinds = map[string]string{"timeline": "timeline"}` |
| G5a | `datasetartifact/structure_graph.go:717` | `additionalDatasetStructureKinds` → `labDatasetStructureKinds` |

Untouched on purpose:
- `structure.go` `Run`'s kind guard (`:96-103` area). It calls `KindToVariant`, which accepts timeline through G1.
- `compilation_template_service.go`'s `additionalBuiltinTemplates()` call. The yaml lives in the shared dir, and the
  stub's nil extra list is correct.
- The upstream comment rewordings in `component.go`, `mindmap.go`, `prompt.go`, `dataset_log.go:81` and
  `structure_graph.go:701`. Comments only; the tag's wording stays.

**ee-build note** (for the L-text, like U7's F7): an `ee` build defines the same capability in enterprise files.
`TaskTypeTimeline` may collide with an enterprise constant of the same name. The lab maps are read at the call sites
instead of the enterprise vars, so an `ee` build uses the lab's timeline entries. Check the enterprise files on the
next merge.

## 3. Upstream tests (ruling) and restored tests

No U3 precedent was found: `grep` of PLAN and `inputs/u3/*.md` for `_oss_test`, `stub_test` and "absence" found
nothing relevant. The ruling follows the AGENTS.md test rule: drop a test that only protects obsolete behaviour, and
keep the still-valid part.

| Upstream test | Asserts | U8 |
|---|---|---|
| `common/kinds_oss_test.go` `TestUnsupportedTimelineKind` | timeline rejected | **delete the file.** It asserts only absence. The unknown-kind half is covered by `types_test.go` `TestKindToVariant_*` / `TestKnowledgeCompilerDSL_KindToVariant` (unknown → `ErrUnknownVariant`) |
| `structure/kinds_oss_test.go` `TestUnsupportedTemplateKind` | `Run` rejects `timeline` and `unknown` | **edit:** drop `"timeline"` from the list, keep `"unknown"` |
| `service/compilation_templates_stub_test.go` `TestCommunityBuiltinTemplates` | palette non-empty, every kind maps, no timeline | **edit:** drop the timeline `Fatal`, keep the rest |
| `knowledge_compile/dataset_log_test.go:96` | legacy structure fallback = Graph, PageIndex + stub var | **edit:** `additionalStructureTaskTypes` → `labStructureTaskTypes` (it fails otherwise) |

Restored verbatim from `18a0b0b4f^` into a lab test file (`structure/timeline_lab_test.go`):
`TestDropIsolatedTimelineEntities` and `TestStructureRunTimelineKind` (scripted `graphChat`, no live LLM). Every other
upstream test edit in `18a0b0b4f` (timeline → `other_graph`, `page_index`, `Mindmap` fixtures) stays as the tag has
it. Those tests still hold, and the lab pins below carry the timeline cases.

## 4. Pins and mutants (one row per site; mutant named up front)

| Pin | File (lab, new) | Asserts | Mutant → expected red |
|---|---|---|---|
| P1 | `common/kinds_lab_test.go` | `KindToVariant("timeline")`, `(" Timeline ")` → `VariantStructure`; `KindToTaskType("timeline")` → `"Timeline"` | revert G1a `:331` → red; revert G1a `:355` → red; drop the map entry → red |
| P2 | `structure/timeline_lab_test.go` | the two restored tests; `labIsChainKind(timeline)`/`(list)` true, `(set)` false; `labPostprocessKind(timeline, rows)` drops an orphan entity and `labPostprocessKind(list, rows)` keeps it; a direct `validateAndCorrectChain(…, Type("timeline"))` on the `TestValidateAndCorrectChainFanOut` fixture (`keepFirstChainChat`, rows A→B and A→G) asserts that the fan-out relation is dropped (r2, sol F4) | `labIsChainKind` without timeline → `TestStructureRunTimelineKind` and the direct chain pin red; `labPostprocessKind` no-op → `TestStructureRunTimelineKind` and the `labPostprocessKind` assert red (`TestDropIsolatedTimelineEntities` calls the helper directly and stays green, r2 F4); revert G2a `structure.go:281` → Run test red; revert G2a `chain.go:309` → direct chain pin red; revert G2b → Run test red |
| P3 | `knowledge_compile/dataset_log_lab_test.go` | `normalizeTaskType("timeline")` and `("TIMELINE")` → `"Timeline"`; `allDatasetTaskTypes` = the six in `18a0b0b4f^` order; `structureTaskTypes` = Graph, Timeline, PageIndex; `KwdToVariant("timeline")` → structure | revert `:41` → order assert red; revert `:45` → red; revert `:130` → normalize red |
| P4 | `service/dataset/compilation_kinds_lab_test.go` | `normalizeCompilationKind("timeline")` → `"Timeline"`; `compilationStatusEntryMatches` of an entry with **empty `TaskTypes`** and `variants:["structure"]`, kind `Timeline` → true (the `:136` arm is reached only then, r2 sol Q5) | revert `:156` → red; revert `:136` → red |
| P5 | `service/datasetartifact/structure_kinds_lab_test.go` | `resolveDatasetStructureKind("timeline")`/`("Timeline")` → `"timeline"`; `("bogus")` → `""` | revert G5a → red |
| P6 | `service/compilation_templates_lab_test.go` | `loadBuiltinTemplates()` (with `t.Chdir("../..")`, as the tag's test) lists a template of kind `timeline` | revert G1a `:331` → red (the palette filter); delete `timeline.yaml` → red |
| P7 | `knowledge_compiler/storage_lab_test.go` (r2, sol F5) | the dropped `TestProductsToChunkDocsCanonicalKinds` row: a structure product of kind `timeline` converts to a chunk doc with `compile_kwd` `timeline` | revert G1a `:331` → red if the converter reads the kind through `KindToVariant`; otherwise the pin guards the converter only (stated in the evidence) |
| P8 | in P4's file (r2, sol F5) | the dropped `compilation_status_test.go` count: a `TaskTypes:["Timeline"]` queue entry counts under kind `Timeline` (`countCompilationStatusEntries`, the same SQLite fixture as the tag's test) | revert `:156` → red |

Each mutant is applied, run and reverted in the worktree, and the output is kept in `res/`.

## 5. Web sites (from `998096ce38^`; ee-stub files untouched)

| # | File | Change |
|---|---|---|
| W1 | `web/src/constants/compilation.ts` | `Timeline = 'timeline'` back in `CompilationTemplateKind` (before `PageIndex`) |
| W2 | `web/src/constants/knowledge.ts` | `timeline = 'Timeline'` in `BaseProcessingType`; `[ProcessingType.timeline]: 'Timeline'` in `ProcessingTypeMap`; `Timeline = 'Timeline'` in `BaseGenerateType`; `Timeline = 'timeline'` in `BaseTraceType`; `[GenerateType.Timeline]: ProcessingType.timeline` in `GenerateTypeMap`. Each lab entry sits beside the `...Private*` spread, which stays |
| W3 | `web/src/hooks/use-dataset-generate.ts` | `[GenerateType.Timeline]: TraceType.Timeline` in `TraceTypeMap` |
| W4 | `web/src/pages/dataset/compilation/constants.ts` | `Timeline = 'timeline'` in `BaseViewMode`; `ViewMode.Timeline` in `StructureKinds`; the label key `knowledgeCompilation.structureTimeline`, icon `CalendarRange`, `ProcessingTypeViewModeMap` and `ViewModeGenerateTypeMap` entries |
| W5 | `web/src/pages/dataset/compilation/empty-state.tsx` | `[ViewMode.Timeline]: 'knowledgeCompilation.noStructureTimeline'` |
| W6 | `web/src/components/structure-graph/` | restore `timeline-x6-graph/{index.tsx,types.ts,hooks/use-x6-graph.ts}`; `TimelineX6NodeData`, `TimelineX6EdgeData` and `adaptTimelineToX6Data` in `adapters.tsx`; the renderer import, `handleTimelineNodeClick` and the `CompilationTemplateKind.Timeline` case in `representation-renderer.tsx` (the `default` keeps `renderRepresentation(...) ?? <UnsupportedPlaceholder/>`) |
| W7 | `web/src/locales/{az,en,ja,tr,uz,zh}.ts` | restore the deleted keys at their old neighbours: `timeline` in the kind labels (6 files), plus `structureTimeline` and `noStructureTimeline` (5 files; `ja` had only the first) |
| W8 | `…/structure-graph/__tests__/representation-renderer.test.tsx` | add back the `../timeline-x6-graph` mock beside the tag's `@/ee/...` mock |

W pin, new `web/src/components/structure-graph/__tests__/timeline-kind.test.tsx` (r2, sol F6):
- **Adapter:** `adaptTimelineToX6Data` maps a `timestamp` entity to a circle and others to a rect, keeps the valid
  edge (source and target asserted), and drops an edge with an unknown endpoint.
- **Renderer:** `RepresentationRenderer` with `kind: 'timeline'` renders the (mocked) `TimelineX6Graph`, not the
  placeholder.
- **Compilation constants:**
  - `ViewMode.Timeline` is in `StructureKinds`;
  - `ViewModeGenerateTypeMap[timeline]` is `GenerateType.Timeline`;
  - `ProcessingTypeViewModeMap['Timeline']` is `ViewMode.Timeline`;
  - `ViewModeLabelKeyMap` and `ViewModeIconMap` have the timeline entries.
- **Knowledge constants (W2):** `ProcessingTypeMap['Timeline']` is `'Timeline'`, and `GenerateTypeMap.Timeline` is
  `'Timeline'`.
- **Empty state (W5):** `CompilationEmptyState` for `ViewMode.Timeline` shows the key
  `knowledgeCompilation.noStructureTimeline` (with the `t` mock).
- **Locale keys:** the `en` resources hold `knowledgeCompilation.structureTimeline`,
  `knowledgeCompilation.noStructureTimeline` and the kind label `timeline`. This is required:
  `locale-keys.test.ts` scans only the fork trees.
- **Trace kind (W3):** a hook test for `useTraceRunData(GenerateType.Timeline)` asserts that
  `getDatasetCompilationStatus` was called with the literal `'timeline'`. tsc's total `Record` cannot catch a wrong
  value. It goes in the existing hook test file if there is one, otherwise in the W pin.

Mutants (each red):
- drop the renderer case;
- drop W1 (tsc red too);
- drop the `StructureKinds` entry;
- point the W3 entry at `TraceType.MindMap`;
- make the adapter drop every edge;
- drop the W5 entry;
- drop the `en` `structureTimeline` key.

## 6. Verification

- Worktree `/home/jo/rf/ragflow_go-u8` (branch `lab/u8-timeline`); run `codegraph init` once it exists. Go (r2,
  sol F3): `WT=<tree> bash …/inputs/u3/wp17run.sh test <pkg>`. The runner already passes `--test` to `build.sh`, as in
  U7's `res/summary.txt`. Run it on the seven changed packages:
  - `knowledge_compiler/common`;
  - `knowledge_compiler/structure`;
  - `knowledge_compiler` (P7);
  - `ingestion/knowledge_compile`;
  - `service/dataset`;
  - `service/datasetartifact`;
  - `internal/service` (P6 and the edited stub test).

  Then `wp17run.sh test ./...`, `build --go`, `ld.lld` 20, and the help of `--api`, `--admin`, `--ingestor` and
  `--syncer`.
- Web: jest on `components/structure-graph`, `pages/dataset/compilation` and `locales`, then the full suite against
  the 32-line known-red list (`inputs/u3/web_known_red_tag_v110.txt`), `tsc` against base, and lint on the changed
  files.
- Runtime after the lab deploy (`res/u8_probe.sh post-u8`, same dataset):
  - builtins lists `timeline`;
  - `compilation/status?kind=timeline` answers `0` idle (control `102`);
  - `artifacts/structure?kind=timeline` answers the engine-unsupported 500, the same answer as `mindmap` (control
    `101` invalid kind);
  - the dataset compilation page shows a Timeline tab (browser, read-only);
  - retrieval 3-dataset smoke and a log scan.

  **UNVERIFIED in the lab:**
  - a timeline compile: it cannot complete on qdrant (RC-644), the lab does no live LLM testing, and no dataset is
    bound to timeline;
  - the rendered X6 view: the qdrant engine has no structure graph.

  Both are covered by the unit pins only, and the record says so.

## 7. Rebase-prompt amendment (same commit)

- D7 bullet (`go_lab_rebase_prompt.md` ~5022, after DingTalk): add a "D7 Timeline compile kind (U8)" line covering:
  - both upstream commits;
  - the lab files G1-G5 and the 11 call-site swaps, with the one kept stub call (`additionalBuiltinTemplates`);
  - the RC-644 gate (structure kinds cannot compile on qdrant);
  - the template filter fact (the yaml stays; the palette follows `KindToVariant`);
  - the test ruling (§3);
  - web W1-W7;
  - the pins;
  - the ee-build note.
- Seams list (~5185): one bullet per seam in §1's table, naming the lab symbol read at each call site. Each stub
  stays byte-identical. Six are now unread; `additionalBuiltinTemplates` is still called and returns none.
- L-text to give the verifier: every L-section that names by path a file U8 changes (cite grep at implementation),
  plus §1's behavioural claims.

## 8. Failure states

- Compile drift restoring `dropIsolatedTimelineEntities` (helper renames since `18a0b0b4f^`): fix in the lab file
  only. If it needs a shared-helper change, stop and report.
- A non-U8 upstream test goes red: stop and report; no fixture edits beyond §3.
- The web full suite has a red outside the 32-line list: stop and report.
- Deploy: as in U7 (binary and web bundle; rollback to `ac3469b5` = `ragflow-go-lab/backups/…pre-u8…`, and `current`
  back to `dist-a21c3efdb`).
