# RC-650 X1a review, Terra r1

Reviewer: codex gpt-6.1-terra (profile: default; Codex 0.177.4, `exec -s read-only`, exit 0). Lead-verified by the
codex-code-reviewer agent (Claude) against the code.

Scope: worktree /home/jo/rf/ragflow_go-rc650x1, branch rc650/x1, `git diff 9e4a5a994e d865945b64` (12 files, +1218/-33).
Spec: docs/develop/audits/rc650_x1a_implementer_brief.md (wins over the design X1 page). No build or test was run;
gate and mutant evidence (6 packages green, 22/22 KILLED) taken as given.

## Impact checked

CodeGraph CLI in the worktree (`codegraph impact` / `codegraph callers`, run by Codex; the callers of NavService.docEngine,
compileEngine and compiledSearchEngine re-run by the agent):
- `CompileStore`: InitKnowledgeCompilerDeps, compileEngine, NavService.docEngine, Ingestor.newKnowledgeCompileConsumer
  (startDatasetKnowledgeCompile hunk). No other production caller.
- `InitKnowledgeCompilerDeps`: NewAgentServices (bootstrap/agent.go); test callers knowledge_compiler_wiki_reconcile_test.go
  and rc650_x1_source_engine_test.go.
- `graphRowSearch`: 11 compile callers (service.go:1987 ListDocumentStructureClaims; structure_graph.go:511, 518
  buildBucket; 745 GetDocumentGraph; 964, 973 GetDatasetStructure; 1341, 1376, 1440, 1488, 1525 keywordSubgraph) plus
  structureSourceOrder:605 (engine.Get()).
- `compileEngine`: compiledSearchEngine, GetWikiPage, DeleteWikiPages, DeleteDocumentGraph, DeleteSkills,
  visitGraphTemplateGroups, and the 11 graphRowSearch compile callers.
- `NavService.docEngine`: navSearch, refuseKeywordSearch, UpsertDoc, cleanupEmptyCluster, maybeSplitCluster,
  deleteNavDoc, findClusterContainingDoc, removeDocFromCluster.
- `compiledSearchEngine`: searchCompiledWithMatch, walkCompiled, UpdateWikiPage, RestoreWikiPage, ListWikiTopics,
  visitReadableSourceGroups, GetWikiGraph, GetWikiAlteration, SkillSourceDocGroups (visitReadableSourceGroups and
  SkillSourceDocGroups read compiled rows; inventory rows 113/116 class compile).
- Optional-interface readers (grep for literals, reach via the four injections): forkrun/purge.go (VisionStore,
  DetachDocumentOwner), forkrun/visualgraph.go, ingestion/service/fork_visual_graph.go, dataset/crud.go,
  dataset/fork_embedding_check.go, dataset/fork_vision_settings.go, document/document_dataset_update.go. None of them
  receives a handle from the four injected sites, so losing the optional interfaces on the view changes no reader.
- engine.VisitChunkGroups / engine.WalkRows type-assert ChunkGrouper / RowWalker; the router implements neither, so the
  view takes the same fallback path as the router.

## Findings

| # | UNIT | VERDICT | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|---|
| 1 | L110 rebase entry | MINOR | docs/develop/go_lab_rebase_prompt.md:5554 | Says "the ten compile callers pass compileEngine()"; there are eleven (10 in structure_graph.go + service.go:1987). The brief's hard facts say eleven; its correction 2 says ten, and L110 copied the latter. A rebase counting to ten could miss ListDocumentStructureClaims. | "ten" -> "eleven" in L110 (doc only). | VERIFIED |
| 2 | P2 discard rule (Q3 residual) | NIT | internal/engine/compile_sites_test.go:96-115 | Faithful to the brief, which names only the bare statement. Shapes that keep the key but drop the view still pass: `de, _ = de, engine.CompileStore(de)` (not all LHS blank), `defer`/`go engine.CompileStore(de)` (DeferStmt/GoStmt, not ExprStmt), `v := engine.CompileStore(de); _ = v; return de, nil`. None exists in scope at d865945b64. | None required in X1a; record as a known limit (X1b's real-router cells catch the behaviour). | VERIFIED |

## Verified clean

- Q1: compile_store.go routes as prescribed for all eight verbs (onStore = non-blank id and qdrant.TextCollection;
  Search: nil/non-dataset index -> router, no KbIDs -> ErrSearchWithoutDatasets, else store with no surfaceOfScope;
  GetChunk; KNNScores -> store; RefuseDatasetFeature first non-blank id, no profile read). All other DocEngine methods
  delegate one by one to v.r; no embedding; none of DocumentChunksIndexed, ScrollAvailableIDs, DetachDocumentOwner,
  WipeVisualGraph, VisionStore is declared. CompileStore: router -> view, view -> itself, else (nil included) as is.
- Q2: the four injections match the brief. compiledSearchEngine returns the injected s.docEngine unwrapped; all 11
  compile graphRowSearch callers pass compileEngine(); structureSourceOrder passes engine.Get(); graphRowSearch keeps
  its nil check; the four direct sites keep their nil checks; visitGraphTemplateGroups passes compileEngine();
  CompileStore(nil) returns the nil interface, so nil handling is unchanged. E5: SourceEngine = eng,
  Engine = CompileStore(eng), loadActiveSourceChunks reads SourceEngine with the same error. E8 unchanged otherwise.
- Q3: scope lists, forms (a)/(b) with alias honoured, KEY (receiver stripping incl. type params, var name for
  package-level values, n across the file), method-value rule, duplicate/unknown-class/view-injection checks, missing
  scope path, and the six required self-tests are present. testdata/compile_sites.tsv is byte-identical to
  audits/rc650_x1_pin_table.tsv. No dot import of the engine package in scope.
- kcWiringDeps tests: only wiki_products_vectorless_test.go assigns Engine by hand and now sets SourceEngine too;
  knowledge_compiler_wiki_reconcile_test.go goes through InitKnowledgeCompilerDeps.

## Tests touched

internal/engine/compile_sites_test.go (P2), compile_store_test.go (P1, P5), testdata/compile_sites.tsv;
internal/ingestion/task/rc650_x1_source_engine_test.go (P4), wiki_products_vectorless_test.go.

## Verdict

SHIP WITH FIXES (finding 1, doc only).
