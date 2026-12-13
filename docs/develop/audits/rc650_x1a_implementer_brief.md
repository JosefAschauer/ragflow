# RC-650 X1a implementer brief (lead, 2026-12-13, session 13p): the compile-store view, its four injections, the site inventory pin

X1a builds the X1 page of `rc650_fix_design_20261213.md` (`### X1. Selector view`), **minus P1.3 and P1.6**, as
corrected below. Where this brief and the page differ, the brief wins: the lead re-read the router, the injection sites
and the wiring this session. Class: RC-650 is A. X1b, a separate unit after X1a merges, adds the Qdrant pins P1.3
(planted-row state cells) and P1.6.

The work runs under the scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise
stop and report it. An empty section is a valid answer.

## Hard facts (verified by the lead this session at `1d9d22631e`; production Go identical except X2/X4 files)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x1`, branch `rc650/x1`, at spike (the commit that adds this brief),
  CodeGraph index built. Step 1 checks the anchors (`rc650x1_anchors.txt`, 31 lines, all matched by the lead).
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest):
  - Never raw `go test`/`go build`: the gate calls `wp17run.sh`, which calls `build.sh` under the shared lock.
  - CodeGraph first for symbols and callers (`codegraph callers|impact` in the worktree). Do not activate Serena.
  - Never stage `.codegraph/` or `.serena/`. Never push or merge.
  - No `t.Parallel()` in a pin that swaps a package global (`kcWiringDeps`, the global engine).
- **Gate** `$S/x1_gate.sh` (subcommands `go`, `mutants`). Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x1-evidence/`,
  mutant patches in `.../mutants/`. The `go` subcommand runs the unit tier of six packages, one at a time:
  `engine`, `ingestion/task`, `ingestion/service`, `ingestion` (the arch test), `service/nlp` and
  `service/datasetartifact`. Then it runs the pins with `-v`. Pin names: `TestRC650X1<id>_<Words>`; ids `P1`, `P2`, `P5`
  live in `internal/engine`, `P4` in `internal/ingestion/task`.
- **The router** (`internal/engine/fork_qdrant_router.go`, read whole):
  - The dataset verbs (`:153-217`) route by `surfaceOf` (`:100`). An empty dataset id, or an index that is not a tenant
    text collection (`qdrant.TextCollection`), stays on `r.bounded`; otherwise the fork profile decides.
  - `GetChunk` (`:240`) and `Search` (`:257`) route by `surfaceOfScope`, which refuses a mix
    (`dao.ErrForkMixedRetrieval`). `Search` refuses a dataset index without `KbIDs` (`ErrSearchWithoutDatasets`). A
    request on no tenant text collection stays on `r.bounded`.
  - `KNNScores` goes to `r.store`. The metadata methods, pure helpers and engine facts go to `r.bounded`.
  - Five optional interfaces sit at `:377-413`: `DocumentChunksIndexed`, `ScrollAvailableIDs`, `DetachDocumentOwner`,
    `WipeVisualGraph`, `VisionStore`. The feature gate `RefuseDatasetFeature` is at `:417`, and the package helper
    `RefuseDatasetFeature` (`:469`) type-asserts `datasetFeatureGate`.
- **The process engine is the bare router.** `newDocEngine`'s qdrant branch returns `newQdrantEngine(...)`
  (`backends_default.go:84`), and `InitDocEngine` stores it unwrapped in `globalEngine` (`global.go:40-58`;
  `registerChunkHistory` and `registerMetadataHistory` are no-op stubs that do not reassign it). The ingestor's
  `deps.Engine` is `engine.Get()` (`ingestion/ingestor/server.go:119`). So a type switch on `*forkQdrantRouter` sees
  the router at every injection site.
- **The router test fixture** `newRouterFixture` (`fork_qdrant_router_test.go:179`) has a recording upstream store fake
  (`fakeChunkStore`) and a fake Qdrant server behind the bounded engine (`boundedServer.recorded()`), with a sqlite DB
  holding profiles. P1 and P5 use it.
- **E5 wiring** (`ingestion/task/knowledge_compiler_wiring.go`):
  - `kcWiringDeps` (`:67`) has `DB` and `Engine`. `InitKnowledgeCompilerDeps(db, eng)` (`:78`) has one production
    caller, `bootstrap/agent.go:80`, and one test caller, `knowledge_compiler_wiki_reconcile_test.go:154`.
  - The `Engine` readers are `loadActiveSourceChunks` (`:361`, the only source read), `:468`, and the map store and
    page store at `:871` and `:878` (compile).
  - `wiki_products_vectorless_test.go:76` assigns `kcWiringDeps.Engine` directly.
  - The arch test (`internal/ingestion/arch_test.go:151`) forbids `engine.Get*` selectors in ingestion code. It does
    **not** forbid `engine.CompileStore`.
- **E11 and `graphRowSearch`.** `graphRowSearch` (`structure_graph.go:68`) reads `engine.Get()` at `:69`.
  - Eleven callers read compiled graph rows: `service.go:1981`, `structure_graph.go:512`, `:519`, `:746`, `:965`, `:974`,
    `:1342`, `:1377`, `:1441`, `:1489`, `:1526`.
  - One caller reads source chunks: `structureSourceOrder` at `:606`.
  - Binding ruling: `structureSourceOrder` stays on the router until X9, which gives it its own fork read.
- **Inventory.** The reviewed site inventory is `audits/rc650_x1_site_inventory_20261213.md` (r2, Terra SHIP). The lead
  ran its AST scanner (`audits/rc650_x1_astscan/main.go`) over the scope at HEAD and got 164 keys:
  - every one of its 163 rows matches by key and line;
  - plus one row from X4: `ingestion/task/fork_compile.go::readForkSourcePages::Search::1`, class `source`. This is
    R10, corrected: the planned key `loadForkSourceChunks` was wrong, because the `Search` call sits in
    `readForkSourcePages`.

  The pin table after X1a is `audits/rc650_x1_pin_table.tsv` (163 rows, generated by the lead): the 164 HEAD keys, minus
  the 7 datasetartifact `engine.Get` rows the helper replaces, plus 6 new rows (delta below).

## Corrections to the X1 page

1. **E5:** the view is built **inside** `InitKnowledgeCompilerDeps`, whose signature stays `(db, eng)`. It sets
   `SourceEngine = eng` and `Engine = engine.CompileStore(eng)`. Reason: there is one place, no caller can swap the two
   handles, and `bootstrap/agent.go` stays untouched, so its keys stay stable. The page's `(db, source, compile)` is
   dropped.
2. **E11:** a package function `compileEngine()` in `service.go` returns `engine.CompileStore(engine.Get())`.
   - `compiledSearchEngine` returns it when no engine is injected; the injected test engine still wins, unwrapped.
   - The five direct sites (`service.go:461`, `:772`, `:1676`, `:1837`, `structure_graph.go:108`) call
     `compileEngine()`.
   - `graphRowSearch` takes the engine as its second parameter (after `ctx`) and keeps its nil check. The eleven compile
     callers pass `compileEngine()`; `structureSourceOrder` passes `engine.Get()`, so it stays on the router (the X9
     ruling).
3. **Keyword searches on fork datasets are refused after X1a** (design P1.5, Terra r1 F4). `refuseKeywordSearch`
   (`datasetnav.go:293`) and `GetWikiGraph` with keywords (`service.go:1285`) ask the gate through the view, which
   refuses every dataset; the router refused only upstream datasets. So nav keyword search and wiki-graph keyword search
   are refused by name for a fork-profile dataset too, since the compile store does not serve their field set. L110
   names it.
4. **Binding on X1b** (Terra r1 F1): a swap of the two E5 handles (`SourceEngine = CompileStore(eng)`, `Engine = eng`)
   passes every X1a pin, because only a real router tells them apart. X1b's P1.3 cell B4 carries the mutant `e5-swap`.
5. **P1.3 and P1.6 move to X1b.** X1a proves the injections at the unit tier through P2: removing or adding a
   `CompileStore` call changes a `view-injection` row. X1b proves the behaviour on qdrant-go.

## Prescribed code shape

**New file `internal/engine/compile_store.go`**, with a file comment: the compile store of a dataset is its own upstream
`ChunkStore` collection, for every dataset kind; the view is how compile-side code reaches it on the lab router.

```go
// CompileStore returns the engine compile-side code uses: on the lab's qdrant router, a view whose dataset chunk
// verbs address the dataset's own ChunkStore collection whatever its profile; any other engine (and nil) as is.
func CompileStore(e DocEngine) DocEngine
type compileStoreView struct{ r *forkQdrantRouter }
var _ DocEngine = (*compileStoreView)(nil)
```

- `CompileStore`: for a `*forkQdrantRouter`, return `&compileStoreView{r}`; a `*compileStoreView` comes back as itself;
  anything else, `nil` included, as is.
- `CreateChunkStore`, `InsertChunks`, `UpdateChunks`, `DeleteChunks`, `DropChunkStore`, `ChunkStoreExists`: when
  `strings.TrimSpace(datasetID) != ""` and `qdrant.TextCollection(baseName)`, call `v.r.store`'s method; otherwise
  call the router's method (`v.r.X`). There is no profile read on the store path.
- `Search`:
  - `req == nil` or `!searchesDatasetIndex(req.IndexNames)`: `v.r.Search(ctx, req)`;
  - `len(req.KbIDs) == 0`: `ErrSearchWithoutDatasets`;
  - otherwise `v.r.store.Search`, with no `surfaceOfScope`, so a fork, upstream or mixed scope all read the store.
- `GetChunk`: `len(datasetIDs) == 0` or not a text collection: `v.r.GetChunk`; otherwise `v.r.store.GetChunk`.
- `KNNScores`: `v.r.store.KNNScores`.
- `RefuseDatasetFeature`: the first non-blank id gets `&DatasetFeatureRefusal{Feature, DatasetID: id, Engine:
  v.r.GetType()}`, with no profile read. Blank ids are skipped, and no id gives nil.
- Every other `DocEngine` method delegates to the router, written out one by one. Do not embed: the view must
  implement none of the five optional interfaces.

**Injections** (each one statement, so its key is as in the table):

- E2, `ingestion_service.go:572`: `knowledge_compile.WithStorage(engine.CompileStore(e.deps.Engine), e.deps.DB)`. The
  file gains the `ragflow/internal/engine` import. Check the import name: the file must not already have an
  identifier `engine` in scope.
- E5, `knowledge_compiler_wiring.go`:
  - `kcWiringDeps` gains `SourceEngine engine.DocEngine`, documented as the store the dirty compile reads sources from
    (the router).
  - `InitKnowledgeCompilerDeps` sets `DB`, `SourceEngine = eng` and `Engine = engine.CompileStore(eng)`. Update its doc
    comment and the `kcWiringDeps` comment (the source and compile handles).
  - `loadActiveSourceChunks` reads `kcWiringDeps.SourceEngine`, with the same nil error.
- E8, `datasetnav.go:164`: `de := engine.Get()`, the nil check, then `return engine.CompileStore(de), nil`. The
  injected `s.engine` stays as is.
- E11: as in correction 2.

**Tests that set `kcWiringDeps` by hand**: `wiki_products_vectorless_test.go:76` and every other test that assigns
`kcWiringDeps.Engine` or the whole struct (list them with `rtk proxy grep -rn "kcWiringDeps" internal/ingestion/task/*_test.go`).
A test whose path reaches `loadActiveSourceChunks` sets `SourceEngine` to the same engine; it gets no other change.

**Pin table**: copy `docs/develop/audits/rc650_x1_pin_table.tsv` to `internal/engine/testdata/compile_sites.tsv`
unchanged.

## The delta against HEAD (binding: P2 must end green on exactly this table)

Removed (each was class `compile`):
- `service/datasetartifact/service.go::DatasetArtifactService.{compiledSearchEngine,GetWikiPage,DeleteWikiPages,DeleteDocumentGraph,DeleteSkills}::engine.Get::1`
- `service/datasetartifact/structure_graph.go::graphRowSearch::engine.Get::1`
- `service/datasetartifact/structure_graph.go::visitGraphTemplateGroups::engine.Get::1`

Added:
| KEY | CLASS |
|---|---|
| `service/datasetartifact/service.go::compileEngine::engine.Get::1` | compile |
| `service/datasetartifact/service.go::compileEngine::engine.CompileStore::1` | view-injection |
| `service/datasetartifact/structure_graph.go::DatasetArtifactService.structureSourceOrder::engine.Get::1` | source |
| `service/nlp/datasetnav.go::NavService.docEngine::engine.CompileStore::1` | view-injection |
| `ingestion/task/knowledge_compiler_wiring.go::InitKnowledgeCompilerDeps::engine.CompileStore::1` | view-injection |
| `ingestion/service/ingestion_service.go::Ingestor.newKnowledgeCompileConsumer::engine.CompileStore::1` | view-injection |

If P2 reports any other difference, you changed a site the brief did not name: undo that, do not edit the table. If
the difference is real (a brief error), stop and report it.

## Pins

- **P1 [unit, engine] `TestRC650X1P1_ViewRouting`**, on the router fixture with a fork-profile dataset F and an
  upstream dataset U:
  - one cell per verb (8): through `CompileStore(router)` the call for F reaches the store fake, and the bounded fake
    records nothing;
  - the same 8 verbs for U also reach the store;
  - a memory or skill index (not a text collection) and an empty dataset id stay on the router path: the bounded fake
    records, the store fake does not;
  - `Search` on a text index with no `KbIDs` returns `ErrSearchWithoutDatasets` (`errors.Is`);
  - `Search` and `GetChunk` with the scope `[F, U]` reach the store, with no mixed refusal;
  - `KNNScores` reaches the store;
  - one delegated method (`SearchMetadata` or `GetType`) gives the router's answer;
  - **no predicate**: with the profile table unreadable (drop it, or a `db` func that returns nil with fork mode on),
    the 8 store-path verbs for F still reach the store with no error, while the router itself errors on the same call.
- **P2 [unit, engine] `TestRC650X1P2_SiteInventory`**: parse with `go/parser`, no type checking, every non-`_test.go`
  file, build tags ignored, of the scope below. Compare the parsed sites with `testdata/compile_sites.tsv`.
  - **Scope** (relative to `internal/`):
    - recursively: `ingestion/knowledge_compile`, `ingestion/task`, `service/document`, `service/dataset`,
      `service/datasetartifact`, `service/wikisearch`, `agentic_rag`;
    - single files: `service/nlp/datasetnav.go`, `service/user_delete.go`, `ingestion/service/fork_document.go`,
      `ingestion/service/ingestion_service.go`, `server/bootstrap/agent.go`, `ingestion/forkrun/purge.go`.
    - A scope path that does not exist fails the pin.
  - **Forms**:
    - (a) a call whose function is a selector named one of the eight verbs (`CreateChunkStore`, `InsertChunks`,
      `UpdateChunks`, `DeleteChunks`, `DropChunkStore`, `ChunkStoreExists`, `Search`, `GetChunk`), with any receiver;
    - (b) a call `engine.Get`, `engine.WalkRows`, `engine.VisitChunkGroups` or `engine.CompileStore`, where `engine` is
      the local name of the import `ragflow/internal/engine` (honour an alias).
  - **Method values**: a selector named one of the eight verbs that is not the function of a call, and whose
    qualifier is not an imported package name, fails the pin as a method value. `entity.Search{}` is a type, not a
    site.
  - **KEY**: `<path>::<func>::<form>::<n>`.
    - `<func>` is `Recv.Name` (receiver type name, pointer and type parameters stripped) or `Name`. For a site inside
      a package-level `var` value, it is the variable's name.
    - `<form>` is the verb or `engine.<X>`.
    - `<n>` counts per (file, func, form) in source order across the whole file.
  - **Fails on**, with every difference listed in one message: a site with no row (`SITE-UNCLASSIFIED`); a row with no
    site; a duplicate key in the table; an unknown class; an `engine.CompileStore` site whose class is not
    `view-injection`, or a `view-injection` row whose form is not `engine.CompileStore`.
  - **Classes**: `compile`, `source`, `both`, `view-injection`, `router-on-purpose`, `unreachable-on-fork`,
    `not-engine`. Table lines starting with `#` and blank lines are skipped.
  - **Discarded view**: an `engine.CompileStore` call that is a bare expression statement (its result unused) fails
    the pin (Terra r1 F1: `engine.CompileStore(de); return de` would otherwise keep the key).
  - **Detector self-tests** as `t.Run` cells on in-memory sources, like `arch_test.go`'s `parseSource`:
    - an aliased engine import is seen;
    - a method value fails;
    - `entity.Search{}` is not a site;
    - two `init` functions in one file count `<n>` across both;
    - a site in a package-level `var f = func(){...}` takes the variable's name;
    - a bare `engine.CompileStore(x)` statement fails.
- **P4 [unit, task] `TestRC650X1P4_DirtyCompileReadsTheSourceEngine`**:
  - with `kcWiringDeps.SourceEngine` = recording fake A and `kcWiringDeps.Engine` = recording fake B,
    `loadActiveSourceChunks` searches A only (B records nothing) and returns A's rows;
  - with `SourceEngine` nil, it returns the "engine is unavailable" error, even when `Engine` is set;
  - `InitKnowledgeCompilerDeps(db, e)` with a non-router fake leaves `SourceEngine == e` and `Engine == e`.

  Restore `kcWiringDeps` in `t.Cleanup`.
- **P5 [unit, engine] `TestRC650X1P5_ViewSurface`**:
  - `CompileStore(router)` is a `*compileStoreView`, not the router; `CompileStore(view)` is the same view;
    `CompileStore` of a non-router fake is that fake; `CompileStore(nil)` is nil;
  - the view satisfies none of the five optional interfaces (assert against interfaces declared in the test with the
    router's method signatures);
  - `RefuseDatasetFeature` through the package helper refuses F and U alike (`errors.As` `*DatasetFeatureRefusal`,
    `DatasetID` the id), skips blank ids, and returns nil for none.

RED evidence: P1, P4 and P5 fail to build on base (`CompileStore` and `SourceEngine` are missing): copy that error. P2 on
base, with the table copied in, fails: it lists the 7 datasetartifact rows as unclassified sites and the 6 added rows
as rows with no site. Copy those lines.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x1`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x1-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x1_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers InitKnowledgeCompilerDeps`, `codegraph callers graphRowSearch`, `codegraph callers compiledSearchEngine`, `codegraph impact loadActiveSourceChunks` | a fact above is wrong: report it in the fixed shape and stop |
| 3 | Copy the table to `internal/engine/testdata/compile_sites.tsv`; write P2 (pin and self-tests); write P1, P4, P5. `bash $S/x1_gate.sh go`: expect a STOP on a build error naming `CompileStore` / `SourceEngine`. Then, with P1/P4/P5 moved aside, rerun once to see P2's RED lines; restore them. Copy both to the report | P2 is green on base, or its RED lists other keys than the delta: stop and report |
| 4 | Write `compile_store.go` and the four injections (shape above); fix the tests that set `kcWiringDeps` | none |
| 5 | `bash $S/x1_gate.sh go` | any STOP: fix, rerun 5 |
| 6 | Rebase entry: append `## L110 — The compile store is the dataset's own ChunkStore collection, reached through engine.CompileStore (register RC-650 X1; 2026-12-13)` to `docs/develop/go_lab_rebase_prompt.md`, in L109's shape. It names the four injected upstream files and lines, the two handles in `kcWiringDeps`, the `graphRowSearch` parameter with `structureSourceOrder` on the router until X9, that nav and wiki-graph keyword searches are refused for every dataset through the view, and that a rebase must keep the view off every retrieval route (E9/E13 stay on the router). Pins: P1, P2, P4, P5. Design: `audits/rc650_fix_design_20261213.md` X1 and this brief | none |
| 7 | Commit, staged by name: "fix(engine): RC-650 X1a compile-store view and its four injections, with the site inventory pin", body: the view's rule, the four injections, the two handles, the table source; trailers `Co-Authored-By: <your model> <noreply@anthropic.com>` (your actual model) and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 8 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 9 | `bash $S/x1_gate.sh mutants` | SURVIVED, or KILLED without its pin failing: strengthen the pin, amend the commit, rerun 5-9. INVALID: fix the patch |
| 10 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts or the pin table. If a
gate step itself is wrong, as opposed to your change, report it and stop.

**Mutants** (id = file name; the prefix picks the pins: `en-` the engine pins P1, P2, P5; `tk-` the task pin P4).

| id | Mutation | Must fail |
|---|---|---|
| `en-create-router` … `en-getchunk-router` (8 patches: `create`, `insert`, `update`, `delete`, `drop`, `exists`, `search`, `getchunk`) | that one view verb delegates to the router | P1 |
| `en-index-check-dropped` | the dataset verbs skip the text-collection check (a memory index goes to the store) | P1 |
| `en-search-scope-check` | the view's `Search` calls `v.r.Search` when the scope is mixed | P1 |
| `en-predicate` | the view's `InsertChunks` asks `surfaceOf` first and routes like the router | P1 (no-predicate cell) |
| `en-refuse-delegates` | the view's `RefuseDatasetFeature` delegates to the router | P5 |
| `en-optional-promoted` | the view gains `ScrollAvailableIDs` delegating to the router | P5 |
| `en-identity` | `CompileStore` returns `e` always | P1, P5 |
| `en-inj-e2-off` | E2 back to `WithStorage(e.deps.Engine, …)` | P2 |
| `en-inj-e5-off` | `InitKnowledgeCompilerDeps` sets `Engine = eng` | P2 |
| `en-inj-e8-off` | `docEngine` returns `de` | P2 |
| `en-inj-e11-off` | `compileEngine` returns `engine.Get()` | P2 |
| `en-inj-discard` | `docEngine` does `engine.CompileStore(de)` as a statement, then `return de, nil` | P2 |
| `en-e11-source-on-view` | `structureSourceOrder` passes `compileEngine()` | P2 |
| `en-new-site` | an extra `docEngine.Search` call in a scope file (for example a second read in `wiki_refresh.go`) | P2 |
| `tk-loader-reads-compile` | `loadActiveSourceChunks` reads `kcWiringDeps.Engine` | P4 |

## Scope

- New: `internal/engine/compile_store.go`, the P1/P2/P5 test files and `testdata/compile_sites.tsv` in `internal/engine/`,
  and the P4 test file in `internal/ingestion/task/`.
- Edited: `internal/ingestion/service/ingestion_service.go`, `internal/ingestion/task/knowledge_compiler_wiring.go`,
  `internal/service/nlp/datasetnav.go`, `internal/service/datasetartifact/service.go`,
  `internal/service/datasetartifact/structure_graph.go`, the `kcWiringDeps` tests, and
  `docs/develop/go_lab_rebase_prompt.md`.

Nothing else: no router change, no bounded-engine change, no X9 guard. A needed change elsewhere is a design change:
stop and report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise:
- the commit id;
- the `ok` lines of steps 5 and 9, verbatim;
- the RED lines of step 3;
- the mutant table;
- the list of `kcWiringDeps` tests changed;
- "Brief challenges";
- the trial numbers you can see (tool calls, wall time, pins and cells, mutants, STOPs).
