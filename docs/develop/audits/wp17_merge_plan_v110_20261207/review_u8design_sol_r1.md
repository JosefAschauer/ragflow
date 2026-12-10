# U8 design review r1 (sol): Timeline compile kind kept (D7)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.176.0, `exec -s read-only`, brief inline. Exit 0; tree unchanged after the run (`git status --short`: ` M AGENTS.md`, `?? .codegraph/`, `?? .serena/`, same as before; `.serena/project.yml` md5 `26876eb1…` unchanged).
Subject: `inputs/u8/design_u8.md` at `6edbb8fbe3` (code = U7 `a21c3efdb0`). Source commits `18a0b0b4f` (Go), `998096ce38` (web).
Codex raw verdict: **REJECT**. Verdict after verification by the agent: **APPROVE WITH CHANGES** (reason under "Verdict").

## Impact checked

Codex (as it reported):
- CodeGraph initialised. `codegraph explore` / `callers` / `node` on `additionalKindTaskTypes`, `KindToVariant`, `KindToTaskType`, `KwdToVariant`, `isChainKind`, `validateAndCorrectChain`, `postprocessAdditionalKind`, `structure.Run`, `dropIsolatedTimelineEntities` (at `18a0b0b4f^`), `additionalStructureTaskTypes`, `allDatasetTaskTypes`, `structureTaskTypes`, `normalizeTaskType`, `additionalStructureCompilationKinds`, `compilationStatusEntryMatches`, `normalizeCompilationKind`, `additionalDatasetStructureKinds`, `resolveDatasetStructureKind`, `additionalBuiltinTemplates`, `loadBuiltinTemplates`.
- Package vars return zero CodeGraph callers, so their reads were checked with `git grep -n -F` (literal identifiers): every §1 read confirmed, including `dataset_log_test.go:96` and `compilation_template_service.go:306`.
- Entry points: `KnowledgeCompilerComponent.Invoke`, `applyVariantColumns`, `GetCompilationStatus`, `GetDatasetCompilationStatus`, `ListStructures`, `GetDatasetStructure`, `GetDocumentGraph`, `graphRowSearch`, `datasetStructureSupported`, `WriteMergedStructure`, `processClaim`, `runServer`, `DocumentSink`, `NewSyncer`, `insertSyncDocument`, `updateSyncDocument`, `StartParseDocuments` (API reads; ingestor compiles and merges; admin separate; syncer can enqueue ingestion).
- Web: `CompilationTemplateKind`, `StructureTemplateKind`, base processing/generate/trace/view enums and maps, `useTraceRunData`, `useTraceQuery`, `getDatasetCompilationStatus`, `StructureKinds`, `VisibleViewModes`, `ViewModeNav`, `DatasetStructureView`, `CompilationEmptyState`, `RepresentationRenderer`, `renderRepresentation`, `CompilationTranslations`, `loadLanguageAsync`; deleted X6 files at `998096ce38^`.
- Literal sweeps: `timeline`, the seven seam identifiers, Go `PageIndex` spellings, web MindMap/KnowledgeGraph siblings; `git log -S imeline`.

Agent (verification pass):
- `git grep -n` for the seven seam identifiers under `internal web`: 13 hits, matching §1's table exactly (stubs + `types.go:331,355`, `chain.go:309`, `structure.go:281,290`, `dataset_log.go:41,45,130`, `dataset_log_test.go:96`, `compilation_status.go:136,156`, `structure_graph.go:717`, `compilation_template_service.go:306`).
- `git show 18a0b0b4f` for `component.go`, `storage_test.go`, `dataset_log.go`, `compilation_template_service.go`, `dataset_structure_graph.go`, `types.go`, `structure.go`, `chain.go`, `stub.go`, both `kinds_oss_test.go`, `compilation_templates_stub_test.go`, `chain_test.go`, `structure_test.go`, `compilation_status_test.go`, `structure_merge_test.go`, `types_test.go`.
- `git show 998096ce38` for `constants/knowledge.ts`, `interfaces/database/document-structure.ts`, `locales/config.ts`, `ee-stub/*`.
- Read `consumer.go:880-895,1698-1792`, `writer.go:360-386,698-708`, `compilation_status.go:120-157`, `structure_graph.go:700-717`, `dataset_log_test.go:94-110`, `wp17run.sh`, `docker/go-lab-test.sh:30-45`, `PLAN.md:55-62`, `locale-keys.test.ts` scan roots.

## Findings

Each finding: UNIT, VERDICT, REASON, EVIDENCE, SCOPE. Severity is the agent's after verification (Codex's in brackets where different).

### F1 — Medium [Codex: High] — §1 "Pre-existing, not U8" and §6 UNVERIFIED
- VERDICT: gap (records honesty), VERIFIED.
- REASON: On the lab's Qdrant engine a nonempty structure compile fails on the **write** side, not only on the read: `WriteMergedStructure` returns "dataset structure graph unsupported on doc engine \"qdrant\"" and the batch error propagates, so a timeline-bound dataset would fail and retry, while every §6 probe (palette, idle status, kind resolution) still passes. §1 and §6 describe only the read-side 500.
- EVIDENCE: `internal/ingestion/knowledge_compile/writer.go:364-376` (`datasetStructureSupported` accepts only infinity/elasticsearch/opensearch/""), `:698-706` (`WriteMergedStructure` gate); `consumer.go:884-891` (merge error returned), `:1789` (`return c.writer.WriteMergedStructure(...)`).
- Why downgraded: the same gate already applies to `knowledge_graph` and `mind_map`, which are in the lab palette today; U8 adds a kind to an existing failure class, and no lab dataset is timeline-bound (0 templates/queue rows/points). Pre-existing, not a U8 regression.
- SCOPE: design text only (§1 pre-existing bullet, §6 UNVERIFIED): state that a timeline compile on Qdrant fails at the dataset-structure write like other structure kinds, and that a successful compile, persisted rows and readback are unverified in the lab. Qdrant structure support is out of U8.

### F2 — Low [Codex: Medium] — §2 intro, §7 seams bullet (palette seam `additionalBuiltinTemplates`)
- VERDICT: defect (records consistency), VERIFIED.
- REASON: §2 says "Each seam read in §1 changes by one identifier" and §7 says each §1 seam's "stub stays byte-identical, now unread", but §2 deliberately leaves `compilation_template_service.go:306` calling the `!ee` stub `additionalBuiltinTemplates()` (which stays read). The behavioural choice is sound (timeline.yaml is in the shared template dir and the palette filter follows `KindToVariant`, so the nil extra list is correct); the records overclaim. Production swaps are 11 one-line sites (types.go x2, chain.go, structure.go x2, dataset_log.go x3, compilation_status.go x2, structure_graph.go), not "eight" as §7 says.
- EVIDENCE: `design_u8.md:29,93-94,112-113,204,210-211`; `internal/service/compilation_template_service.go:306`; `internal/service/stub.go:448`; `PLAN.md:55-62`.
- SCOPE: design §2/§7 wording and the L-text: name the palette seam as the one stub that stays read (justified: no lab capability to supply), and correct the swap count to 11. No code change.

### F3 — Medium — §6 Go verification command
- VERDICT: defect, VERIFIED.
- REASON: `wp17run.sh test` already runs `build.sh --test "$@"` (via `docker/go-lab-test.sh`), so `wp17run.sh test --test <pkgs>` passes `--test` twice; and "the five changed packages" omits `internal/service`, where `compilation_templates_stub_test.go` is edited and P6 is added (six packages: knowledge_compiler/common, …/structure, ingestion/knowledge_compile, service/dataset, service/datasetartifact, service).
- EVIDENCE: `docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh:19`; `docker/go-lab-test.sh` last line (`bash build.sh --test "$@"`); `design_u8.md:132,149,183-185`.
- SCOPE: §6 text: `WT=<tree> bash …/wp17run.sh test <six package paths>`, then `wp17run.sh test` with no package args for the unit tier.

### F4 — Medium — §4 P2 post-processing mutant
- VERDICT: defect (mutant overclaim), VERIFIED.
- REASON: "`labPostprocessKind` no-op → both red" is wrong: the restored `TestDropIsolatedTimelineEntities` calls `dropIsolatedTimelineEntities` directly, so it stays green; only `TestStructureRunTimelineKind` goes red (Gamma survives). Also the extra direct `validateAndCorrectChain(…, Type("timeline"))` pin for `chain.go:309` must use a fan-out fixture and assert the offending relation is dropped, otherwise a reverted gate (returns rows unchanged) can still pass.
- EVIDENCE: `git show 18a0b0b4f -- …/structure/chain_test.go` (deleted `TestDropIsolatedTimelineEntities` calls the helper directly; `TestStructureRunTimelineKind` asserts 2 entities + 1 relation, no Gamma); `structure.go:290`; `chain.go:309`.
- SCOPE: §4 P2 row text and the P2 test file only.

### F5 — Low [Codex: Medium] — §3 / §4 displaced timeline assertions
- VERDICT: gap, VERIFIED.
- REASON: §3 keeps the tag's replacements, which also removed two still-valid timeline assertions that no proposed pin re-covers: the `{"timeline", VariantStructure, "timeline"}` row of `TestProductsToChunkDocsCanonicalKinds` (stored `compile_kwd` for a timeline product) and the populated-queue `TaskTypes: ["Timeline"]` count in `compilation_status_test.go` (count path via `normalizeCompilationKind("Timeline")` on the TaskTypes branch). P4 checks `normalizeCompilationKind("timeline")` and the legacy Variants branch, which covers most of the latter; the storage row is not covered by any P pin.
- EVIDENCE: `git show 18a0b0b4f -- …/knowledge_compiler/storage_test.go …/service/dataset/compilation_status_test.go`; `compilation_status.go:117-122`.
- SCOPE: add the timeline storage case (and optionally a TaskTypes-branch Timeline count) in lab test files (P1/P4 files or a new `storage_lab_test.go`); leave the tag's sibling cases as they are.

### F6 — Medium — §5 web pin and mutants
- VERDICT: gap, VERIFIED.
- REASON: (a) `TraceTypeMap`'s timeline entry is left to tsc's total-`Record` check, but mapping `GenerateType.Timeline` to the wrong value (e.g. `TraceType.MindMap`) satisfies the Record type and makes the Timeline tab poll mindmap status; pin the literal `kind=timeline` status argument through the existing `use-dataset-generate-status` hook test. (b) The adapter pin "drops edges with an unknown endpoint" also passes an adapter that drops all edges; assert a valid edge survives. (c) The locale mutant: `locale-keys.test.ts` scans only fork-profile/dataset/corpus-gaps roots, not `pages/dataset/compilation`, so dropping an `en` key stays green; the §5 fallback ("the W pin asserts `en` has them") is required, not optional. (d) `ProcessingTypeMap`/`GenerateTypeMap` entries (W2, task-log labels) and the W5 empty-state key have no pin.
- EVIDENCE: `web/src/hooks/use-dataset-generate.ts:145-147` (TraceType as status `kind`); `web/src/pages/dataset/setting/fork-profile/__tests__/locale-keys.test.ts:31-35,54-57` (scan roots); `design_u8.md:166-179`.
- SCOPE: the new `timeline-kind.test.tsx` and the existing status-hook test; no production web change.

### F7 — Low — §1 reach / §6 help check (`--syncer`)
- VERDICT: gap, VERIFIED (by Codex; agent did not re-trace the syncer path).
- REASON: The brief requires every server mode as reach; §1 names only `--ingestor` for compilation and §6 checks help for `--api`, `--admin`, `--ingestor` only. The syncer can enqueue ingestion of synced documents (which then compile through the ingestor), and the lab runs no syncer container.
- EVIDENCE: `cmd/ragflow_server.go:668-678`; `internal/syncer/server.go:56-65`; `internal/syncer/syncer.go:50-63`; `internal/service/document/sync_document.go:188-191`.
- SCOPE: §1 reach sentence and §6 help list (`--syncer` added).

## Verified clean

- **Q1 (web scope):** in scope. `998096ce38` removes the only timeline view and renderer dispatch; keeping the kind without them leaves a palette entry with no view. Matches the U7 card precedent. Amend the PLAN U8 row as §0 says.
- **Q2 (seam completeness):** §1's table lists every read of all seven seams at HEAD (13 grep hits, see Impact checked). No other Go or web site with a removed timeline arm was found: `StructureTemplateKind` (`interfaces/database/document-structure.ts`) inherits W1 through the shared enum; `locales/config.ts` merges the ee-stub `CompilationTranslations` (empty), so W7 restoring keys in the shared locale files is sufficient. Codex notes HEAD's `RequireCompilationFeature` (later commit `cee7310a8d`) returns nil in this build.
- **Q3 (call-site swap, G3 init order):** correct under PLAN.md:55-62 (except the palette record wording, F2). Go initialises package vars in dependency order across files of a package, so `labStructureTaskTypes` is initialised before `allDatasetTaskTypes`/`structureTaskTypes` regardless of file name; resulting orders equal `18a0b0b4f^` (Wiki, Tree, Graph, Mindmap, Timeline, PageIndex; Graph, Timeline, PageIndex).
- **Q4 (upstream-test ruling):** sound. `common/kinds_oss_test.go` asserts only absence; `structure/kinds_oss_test.go` keeps `unknown`; the palette test keeps non-empty and every-kind-maps; `dataset_log_test.go:96` sorts `want` (`slices.Sort`), so appending `labStructureTaskTypes` still matches. Lost-but-valid assertions listed in F5.
- **Q5:** P1, P3, P5, P6 mutants reach their asserts. P4's `:136` mutant needs an entry with empty `TaskTypes` (so the legacy Variants branch runs); with `variants:["structure"]`, `normalizeCompilationKind("structure")` is "" so only `:136` can match — red on revert. P2 and web gaps in F4/F6.
- **Q6:** the pre-U8 controls and expected post-U8 GET answers are consistent with the code (the 500 is an envelope code); gaps in F1.

## Tests touched

None run (design review). Codex did not run tests or apply mutants.

## Verdict

**APPROVE WITH CHANGES.** Codex returned REJECT, chiefly on F1 (High). After verification F1 is a records-honesty gap: the Qdrant dataset-structure write gate is pre-existing and already applies to `knowledge_graph`/`mind_map` in today's palette, so it is not a U8 regression. No finding requires a change to the call-site-swap design. Required before implementation: F1 (UNVERIFIED/§1 text), F3 (test command and six packages), F4 (P2 mutant attribution and chain pin assert), F6 (web pins: trace literal, valid-edge, direct locale assert, map entries). Recommended: F2, F5, F7.
