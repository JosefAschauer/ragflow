# RC-650 X1a implementer brief: review r1 (Codex gpt-6.1-terra, verified by the reviewer agent, 2026-12-13)

Reviewer: codex gpt-6.1-terra (profile: default). The invoker chose this model (operator 12-11: Terra for routine
reviews) instead of the agent file's regular-tier model.

Scope: the four uncommitted files `rc650_x1a_implementer_brief.md`, `rc650_x1_pin_table.tsv`,
`scripted_steps_20261212/x1_gate.sh` and `rc650x1_anchors.txt`, at HEAD `1d9d22631e`. Codex ran read-only; `git status`
and the md5 of `.serena/project.yml` were unchanged after the run.

Verdict: Codex said DO NOT SHIP. After verification it is SHIP WITH FIXES: one Codex MAJOR is downgraded and one is
killed.

## Impact checked

**Codex: `codegraph status`, then `codegraph impact`** on each of the five named symbols (log lines 47 and 98-106 of the
run). The index was up to date. It found:

- `InitKnowledgeCompilerDeps`: called by `NewAgentServices` (bootstrap/agent.go:80) and the reconcile test.
- `loadActiveSourceChunks`: called by `compileDirtyWikiDocument`.
- `graphRowSearch`: the compiled-row readers buildBucket, GetDocumentGraph, GetDatasetStructure, keywordSubgraph and
  ListDocumentStructureClaims, plus the source reader structureSourceOrder.
- `compiledSearchEngine`: the compiled readers.
- `NavService.docEngine`: nav search, scan, write and cleanup.

**Reviewer agent: grep for literals, plus reads of the code:**

- `graphRowSearch` has 12 call sites, all in datasetartifact: service.go:1981 and structure_graph.go:512, 519, 606, 746,
  965, 974, 1342, 1377, 1441, 1489, 1526. It has no other callers.
- `kcWiringDeps.Engine` is read at knowledge_compiler_wiring.go:362, :468 (compiled wiki rows), :871 and :878.
- Tests that set the struct are wiki_products_vectorless_test.go:76 and knowledge_compiler_wiki_reconcile_test.go:154.
  The reconcile test goes through Init with a non-router fake.
- The injected engines are test-only:
  - `DatasetArtifactService.docEngine` is set only by `NewWithEngine` (service.go:71), which has no production caller.
  - `NavService.engine` has no production writer; `NewNavService` (datasetnav.go:139) leaves it nil.
- The other `deps.Engine` consumers in ingestion are fork_visual_graph.go:98, ingestion_service.go:265 (docState) and
  pipeline_executor.go:286-292, :520, :888 and :945. They are outside the four sites, and the inventory already covers
  them (R7, unreachable-on-fork).
- `engine.RefuseDatasetFeature` is reached through E8 and E11 at datasetnav.go:293 and service.go:1285 (finding 4).
- `engine.VisitChunkGroups` and `engine.WalkRows` type-assert `ChunkGrouper` and `RowWalker`. Only the ES and Infinity
  engines implement these, so the view, which does not embed the router, takes the same fallback path the router takes.

## Findings

**F1. UNIT X1a pins P2 and P4.** VERDICT: MAJOR. VERIFIED: pins, keys and fixtures read; mutants not run.

REASON:
- The pins check that a `CompileStore` call exists. They do not check which handle receives its result.
- A wrong E5 that swaps the handles passes every pin: `SourceEngine = engine.CompileStore(eng)`, `Engine = eng`.
  - The P2 key `InitKnowledgeCompilerDeps::engine.CompileStore::1` is unchanged.
  - P4's Init cell uses a non-router fake, and for a non-router `CompileStore` returns its argument.
- So does a discarded result, which Codex found: `de := engine.Get(); engine.CompileStore(de); return de` in
  `compileEngine` or `docEngine`.
- In production this sends the dirty-compile source read through the view and every compile read through the router.
- The task package cannot build a `*forkQdrantRouter`: only the unexported `newForkQdrantRouter`
  (fork_qdrant_router.go:53) exists. A P4 unit cell therefore cannot bite.

EVIDENCE: brief:73-76, :124, :145-153, :205-209, :257-260; fork_qdrant_router.go:53-61.

SCOPE, one of:
- (a) The brief states that the injection behaviour (swap and discard) is X1b's, binding. X1b's P1.3 list gains the
  mutants `e5-swap` and `inj-discard`.
- (b) P2 additionally requires each `CompileStore` call to be the assigned or returned expression at its site. That
  means the `kcWiringDeps.Engine =` right-hand side, the `return` operand, and the `WithStorage` first argument. Add a
  self-test cell and an `en-e5-swap` mutant.

**F2. UNIT x1_gate.sh mutants.** VERDICT: MINOR (Codex rated it MAJOR). VERIFIED.

REASON:
- Restore runs only after the pin command returns, and there is no `trap`. An interrupt leaves the mutant applied.
- A later `x1_gate.sh go` then tests mutated code without saying so. A step-9 amend that stages a mutated file by name
  would commit it.
- Downgraded because the next `mutants` run stops at the `mutants-clean` check (x1_gate.sh:77), and edits during a gate
  run are already forbidden. The patches come from `git diff`, so they carry no untracked files.

EVIDENCE: x1_gate.sh:77, :83, :89.

SCOPE: x1_gate.sh only. Add a trap that restores the tree (`git -C "$WT" checkout -q -- .`) on EXIT, INT and TERM while
a patch is applied, and clear it after the restore.

**F3. UNIT brief hard facts (E11).** VERDICT: MINOR. VERIFIED.

REASON:
- The brief says "Ten callers read compiled graph rows" but lists 11 locations. 11 is correct: 12 sites minus
  `structureSourceOrder`.
- No key is affected, because `compileEngine()` is not a pinned form. An implementer who counts ten may still look for
  a site to exclude.

EVIDENCE: brief:50-52; the grep of the 12 sites above.

SCOPE: brief text ("Eleven").

**F4. UNIT E8 and E11 behaviour.** VERDICT: MINOR (lead decision). VERIFIED: code read. The design intent is INFERRED.

REASON:
- After E8 and E11, `refuseKeywordSearch` (datasetnav.go:289-293) and `GetWikiGraph` with keywords (service.go:1285)
  pass the view to `engine.RefuseDatasetFeature`.
- The view refuses every non-blank id. Today the router refuses only upstream datasets (fork_qdrant_router.go:417-430).
- So nav keyword search and wiki-graph keyword search become refused for fork-profile datasets on the lab router.
- The design sanctions this (P1.5: "refuses a fork and an upstream dataset alike"). It follows from the compiled rows
  moving to the ChunkStore.
- The brief does not name this user-visible change, no pin goes through either caller, and the step-6 rebase entry
  (L110) does not mention it.

EVIDENCE: datasetnav.go:289-293; datasetartifact/service.go:1283-1287; fork_qdrant_router.go:417-430; brief:111-112.

SCOPE: brief and L110 text, or confirmation from the design owner.

### Killed

Codex MAJOR: "the unit-tier verdict ignores the runner's exit status and truncates at the package's ok line"
(x1_gate.sh:31, :45, :62). The truncation is deliberate and documented at x1_gate.sh:31. A missing package block
gives `st=missing` and a STOP. This is not a defect of this brief.

## Verified clean

**Q1, routing.** The reviewer agent read router :95-160 and :236-280.

- The view's rules mirror the router's preconditions:
  - the six dataset verbs go to the store for a non-blank id on a text collection;
  - `Search` uses `searchesDatasetIndex`, then `ErrSearchWithoutDatasets`, without `surfaceOfScope`;
  - `GetChunk` goes to the store when it has ids and a text index.
- The no-predicate P1 cell can be written as specified: `surfaceOfDataset` returns the `r.database()` or profile read
  error, and the router call fails (router :107-114).
- Correction 1 is sound. bootstrap/agent.go stays untouched, and the reconcile test needs no edit.
- Correction 2 is sound:
  - the injected engines are test-only (Impact checked), so leaving them unwrapped bypasses nothing in production;
  - `structureSourceOrder` keeps `engine.Get()`, per the X9 ruling;
  - `graphRowSearch` has no callers outside its package.

**Q2, the delta.** It is exact for the prescribed code.

- The 7 removed `engine.Get` rows are service.go:125, :461, :772, :1676, :1837 and structure_graph.go:69, :108.
- The 6 added rows check out:
  - `structureSourceOrder` (structure_graph.go:590) holds no other `engine.Get`, so its key has ordinal 1.
  - `compileEngine` holds both of its keys.
  - Callers of `compileEngine()` add no key.
  - ingestion_service.go has no `engine` identifier in code, so the import is safe.
- The table has 163 rows, no duplicate keys, two fields on every row, and only known classes: compile 85,
  router-on-purpose 26, unreachable-on-fork 16, both 15, source 15, view-injection 4, not-engine 2.
- The brief's P2 differs from the lead's scanner (rc650_x1_astscan/main.go) in three ways. None changes a result on
  HEAD across the 148 scope files, all of which exist:
  - The ordinal is counted per declaration, not per file. No scope file has two declarations with the same name.
  - The import is matched by the literal name, not an alias. No scope file aliases `ragflow/internal/engine`, and every
    file with an `engine.<helper>(` call imports it.
  - The scanner ignores method values; the brief's P2 fails on them. The only verb selector not used as a call is
    `entity.Search{}` (user_delete.go:1305, :1337), which the brief exempts.
  - P2 on base should therefore be red with only the delta lines.

**Q3, readers.** No production `kcWiringDeps.Engine` reader is misclassified:

- :468 reads compiled wiki rows (`compile_kwd` and similar), so it is compile;
- :871 and :878 are compile;
- no compile or source handle at the four sites is missed.

**Q4, pins.** The 8 per-verb mutants are killed by the F cells. The U cells cannot tell the view from the router,
because the router also sends U to the store, but the F cells cover that. The remaining wrong implementation is F1.

**Q5, gate.** The six packages each run once in the unit tier. The pin `-run` regex anchors only the top-level names,
so subtests run.

## Tests touched

None. This was a plan review; nothing was run.

## Verdict

SHIP WITH FIXES. F1 must be fixed, either by the binding X1b carry or by widening P2. F2 and F3 are cheap. F4 is the
lead's decision. Round 1.
