# RC-650 X9 cell table (lead, 2026-12-13, session 13r): read routes, retrieval exclusion, P14

Source: `rc650_fix_design_20261213.md` `### X9`. This table is binding on the X9 brief and **supersedes the X9 page
where the two differ**: the page was written before X1a and RC-717, and four of its premises no longer hold at spike
`968aa94193` (section "Corrections"). Class: RC-650 is A.

## Facts (lead-read at `968aa94193`, worktree `/home/jo/rf/ragflow_go-rc650x9`)

- **P14 is red on spike since the X1a merge `7b7b8f712d`.** `TestRC644P14ForkProfileDatasetRefusedByName`
  (`service/datasetartifact/rc644_structure_qdrant_integration_test.go:372-390`) expects the bounded refusal; with the
  structure route on the view (E11) a never-compiled fork dataset now answers an empty `knowledge_graph` response with
  no error (lead run, `build-wp17/rc650x9-evidence/qdrant_da.log`, line 315). This is the behaviour P9.2 asks for, so it
  is a stale pin, not a production defect. It was missed because every X1 gate ran `-run`-limited pin names; the X9 gate
  runs whole packages.
- **The `dataset_navigation_by_tree` tool entry is already guarded**: `forkGuard: forkprofile.Guard(dao.ErrForkNavigation)`
  (`agent/tool/dataset_navigation.go:102`), checked at `:150-162` over each entry and its resolved dataset, before
  `ns.Search` (`:207`) and the `ListClusters`/`ListChildren` fallback (`:280-285`). It returns a Go error, not the
  tool's `Error` result. X9 makes **no change** there; its existing pin is cited (P9.7b).
- **`NavService.Search` (`service/nlp/datasetnav.go:687`) and `SummariesByDocIDs` (`:873`) have no fork guard** and read
  through `docEngine()`, which is the view since X1a (TSV row `NavService.docEngine::engine.CompileStore::1`). Callers
  (`codegraph callers`): `nav/nav_service_router.go:74` (`Route`, returns the error), `agent/tool/dataset_navigation.go:207`
  (behind its guard), `nav/chunk_agg_router.go:205` (`ChunkAggSummarize`, no error result), and tests. No writer reaches
  either method: the writers (`knowledge_compile/consumer.go:1062`, `:2138`) call `UpsertDoc`/`RemoveDoc`, and no
  same-package production call of `s.Search(` exists in `datasetnav.go`.
- **`readStructureDocCore` (`agentic_rag/tool_navigate_structure.go:722`) cannot carry a named refusal**: it returns
  `(string, int, int, bool)` and runs once per document (caller `navigateStructures` `:684`, called from `invokableRun`
  `:1022`). The one place per call that returns an error after the dataset scope is known is `invokableRun`, after
  `resolveDatasetScope` and its empty check (`:979-985`), before `getStructureReader()` (`:987`) and
  `routeDocIDsForQuery` (`:1012`).
- **`forkprofile.Guard(err)`** (`forkprofile/forkprofile.go:76-96`) is nil when fork mode is off, uses `dao.DB` for a nil
  db, and returns `"fork guard: no database"` when both are nil. Existing nav unit tests build `NavService` as struct
  literals with fork mode off, so a guard called from the method is a no-op for them.
- **`structureSourceOrder`** (`datasetartifact/structure_graph.go:589-620`) reads `{id: ids}` with `OrderBy` through
  `graphRowSearch(engine.Get(), …)` (`:605`). On a fork dataset the router sends it to the bounded engine, which refuses
  the shape. The router's own predicate is `forkprofile.Scope(ctx, db, ids)` (`engine/fork_qdrant_router.go:221-238`;
  `ForkAll` → bounded). Bounded `GetChunk` (`engine/qdrant/docengine.go:563-598`) serves a by-id read with the whole
  payload; a missing point or a point of another dataset reads `nil, nil`.
- Inventory pin: `internal/engine/compile_sites_test.go` (unit tier) over `internal/engine/testdata/compile_sites.tsv`
  (key `<path under internal/>::<func>::<form>::<n>`, TAB, class). Row 121 today:
  `service/datasetartifact/structure_graph.go::DatasetArtifactService.structureSourceOrder::engine.Get::1	source`.

## Corrections to the X9 page (lead rulings)

| # | Page says | Ruling |
|---|---|---|
| K1 | the `dataset_navigation` tool entry gets `forkprofile.Guard(dao.ErrForkRetrieval)`, refusal as the tool's `Error` result | already guarded with `ErrForkNavigation` as a Go error; no change; P9.7b cites the existing pin |
| K2 | `readStructureDocCore` gets the guard | the guard goes in `invokableRun` (fact above), once per call, before any reader, nav or engine call |
| K3 | the two `NavService` methods use "the one `RetrievalService` installs" (`ErrForkRetrieval`) | **`dao.ErrForkNavigation`** for both methods and the `navigate_structure` entry: the routes are navigation, and the existing tool entry already answers it; one error for all navigation refusals |
| K4 | P14 is replaced by P9.1 and P9.2 | P14 is already red (fact above); the X9 commit deletes it and P9.2 carries its cell with the new expectation |
| K5 | P9.3 "named refusal or an empty result", one cell per "no" route | one fixed outcome per route (table P9.3 below); routes holding the router are not re-pinned when an existing pin asserts their named refusal on a fork dataset: the pin is cited and re-run by the gate. A new cell only where no such pin exists |

## Production changes (the only ones; C6 added by Terra r1 F3)

| Id | Site | Change |
|---|---|---|
| C1 | `service/nlp/datasetnav.go` `Search` (`:687`) | first statement: `if err := navForkGuard(ctx, nil, []string{kbID}); err != nil { return nil, err }`; package var `navForkGuard = forkprofile.Guard(dao.ErrForkNavigation)` (test-swappable, never nil in production) |
| C2 | same file, `SummariesByDocIDs` (`:873`) | after the empty-input return: the same guard; on any guard error return `map[string]string{}` and log Warn with the dataset id (a database error is not a refusal, but the method has no error result; the existing engine-error path answers the same way) |
| C3 | `agentic_rag/tool_navigate_structure.go` `invokableRun` | after `if len(datasetIDs) == 0 {…}` (`:983-985`): `if err := navigateStructureForkGuard(ctx, nil, datasetIDs); err != nil { return "", fmt.Errorf("navigate_structure: %w", err) }`; package var `navigateStructureForkGuard = forkprofile.Guard(dao.ErrForkNavigation)` |
| C4 | `datasetartifact/structure_graph.go` `structureSourceOrder` | take the router once (`de := engine.Get()`); `scope, err := forkprofile.Scope(ctx, dao.DB, []string{datasetID})` (error → return it); `dao.ForkAll`: for each id in `ids` order, `de.GetChunk(ctx, <the index name graphRowSearch uses>, id, []string{datasetID})`; `nil` → skip; error → return it; a row's `chunk_order_int` (presence-gated as today) enters the map. Otherwise the existing `graphRowSearch` call, unchanged |
| C6 | `agentic_rag/tool_navigate_tree.go` `invokableRun` (`:126`; Terra r1 F3) | after `if len(datasetIDs) == 0 {…}` (`:157-161`), before `nav.NewNavServiceRouter()` (`:166`): `if err := navigateStructureForkGuard(ctx, nil, datasetIDs); err != nil { return "", fmt.Errorf("navigate_tree: %w", err) }` (the same package var as C3). Without it the tool calls `Route` per dataset (`:179`), C1's refusal lands in `anyError` and the model reads "nav-tree descent failed" (infrastructure), not the named refusal. The tool is reachable on a fork dataset under explicit tool selection (`config.go:99`, `compiled_knowledge.go:97`) |
| C5 | `engine/testdata/compile_sites.tsv` | the rows C4 adds or renumbers (a `GetChunk` row on `structureSourceOrder`, class `source`); run the inventory pin to get the exact keys; the X9 commit carries the TSV change with the code |

No other production file. In particular: no change to `dataset_navigation.go`, `retrieval.go`, the chat, wiki-search,
`agentic_rag/compiled_*` or `forkquery` routes.

## Pins

Tier `unit` = `bash build.sh --test` (via `wp17run.sh`), sqlite where a DB is needed, `forkmode.Set(true)` restored in
`t.Cleanup`; `integration` = qdrant-go private address, the `rc644Setup` harness. Name: `TestRC650<id>_<Words>` (ids below start with `X9`); one
top-level function per id. The gate reads the cell as the text between `TestRC650` and the first `_`.

| Id | Tier, package | Cell | Drive | Assert |
|---|---|---|---|---|
| X9P91 | integration, `datasetartifact` | fork dataset (profile row, fork mode on) with planted compile rows: **two** structure rows of one bucket, row ids `s-a` < `s-b`, whose single `source_chunk_ids` name fork-store rows with `chunk_order_int` 9 (for `s-a`) and 1 (for `s-b`); a wiki page row | `artifacts/structure`, wiki page list, wiki page read (the service functions behind `router.go:399-417`) | the planted rows are returned; the bucket lists `s-b` before `s-a` (source order reverses id order; Terra r1 F1: `buildBucket` swallows an order-lookup error at `structure_graph.go:542-547`, so only the reversed order shows that C4 ran) |
| X9P92 | integration, `datasetartifact` | fork dataset, never compiled (no compile collection) | the same three routes | each answers empty with `err == nil` (replaces P14) |
| X9P95a | integration, `datasetartifact` | `structureSourceOrder` on a fork dataset: five source ids: own row with `chunk_order_int 3`, own row with `chunk_order_int 0`, own row **without** `chunk_order_int`, an id absent from the fork store, an id of another dataset's row (same tenant collection) | direct call | the map is exactly `{own3: 3, own0: 0}`: 0 kept, the field-less row and the two foreign ids absent (Terra r1 F8) |
| X9P95b | integration, `datasetartifact` | upstream-kind control (no profile row) with source rows in its ChunkStore | direct call | order map correct (the unchanged `graphRowSearch` path) |
| X9P96 | integration, `datasetartifact` | fork dataset with planted nav tree rows (one `nav_cluster` root with one `nav_doc` child) in the compile collection | the nav browse service functions behind `service.go:1716` (`ListClusters`) and `:1730` (`ListChildren`) | cluster and child listed |
| X9P94a | unit, `service/nlp` | fork dataset (sqlite profile row, fork mode on), `NavService{engine: recorder, embed: recorder}` | `Search` with a **nil** vector (so the embed call is reachable; Terra r1 F9) | `errors.Is(err, dao.ErrForkNavigation)`; zero engine calls, zero embed calls |
| X9P94b | unit, `service/nlp` | same, no profile row (upstream dataset) | `Search` with a given vector | the recorder sees one search (the existing path ran) |
| X9P94c | unit, `service/nlp` | fork dataset | `SummariesByDocIDs` | empty map, zero engine calls |
| X9P94d | unit, `service/nlp` | upstream dataset, recorder returns one `nav_doc` row | `SummariesByDocIDs` | the row's summary returned (control) |
| X9P97a | unit, `agentic_rag` | tool bound to `[upstream, fork]` (sqlite profile on the second, fork mode on), a recording `structureReader`, a recording nav service installed with `nav.SetNavService` and restored | `invokableRun` with and without `doc_id`, and the public `InvokableRun` once (Terra r1 F5) | private: `errors.Is(err, dao.ErrForkNavigation)`; public: the `<tool_error>` notice carrying the refusal's message, nil Go error; zero reader calls, zero nav calls in every case; same with only the fork dataset |
| X9P97c | unit, `agentic_rag` | `navigate_tree` bound to `[fork]` and to `[upstream, fork]`, a recording nav service installed with `nav.SetNavService` | the **public** `InvokableRun` | the result is the `<tool_error>` notice (`helper.go:80-96` `guardedToolRun`, `:87`) whose text carries `ErrForkNavigation`'s message, nil Go error, zero nav calls |
| X9P97b | cited | `dataset_navigation_by_tree` on a fork dataset | existing pin (explorer list, below) | re-run by the gate |
| X9P93* | see below | | | |

## P9.3: routes that must not reach the compile collection

Existing pins were enumerated by an explorer pass (scratchpad `x9_existing_pins.md`, 13r), spot-checked by the lead
(row 7). Every route below holds the router (`engine.Get()`), never the view; the X1 inventory pin (`TestRC650X1P2_
SiteInventory`, TSV classes `router-on-purpose`/`source`) turns red if a site flips to the view. A route with an existing
named-refusal pin on a fork dataset is **cited**, not re-pinned, and **not re-run by the X9 gate** (Terra r1 F4): X9
touches no file in those packages, so their pins cannot change; the handle each holds is X1P2's. Only the cited pin of
`agent/tool` (X9P97b) is re-run, because C1 changes the `NavService` it constructs. A new cell exists where none does.

| Route (READ) | Fixed outcome on a fork dataset | Pin |
|---|---|---|
| `RetrievalService` (`nlp/retrieval.go:59-76`) | `ErrForkRetrieval` before any engine call | cited: `nlp/retrieval_fork_test.go:17` |
| `SearchDatasets` (`dataset/search.go:148-162`) | `ErrForkRetrieval` / `ErrForkMixedRetrieval` | cited: `dataset/search_fork_test.go:16` |
| chat pipeline, bot completion, channel, OpenAI, dify | `ErrForkChat` / `ErrForkRetrieval` | cited: `service/chat_fork_test.go` (`:53`, `:77`, `:410`, `:486`, `:522`, `:1028`, `:1070`, `:1131`), `handler/dify_retrieval_fork_test.go:95`, `:223` |
| `retrieval_nlp` tool, chunk retrieval | `ErrForkRetrieval` | cited: `agent/tool/retrieval_fork_test.go:72`, `chunk/retrieval_fork_test.go:33` |
| `forkquery` adapter | the worker's named refusal | cited: `forkquery/retrieval/adapter_test.go:112` |
| `dataset_navigation_by_tree` | `ErrForkNavigation`, empty output, no nav read | cited (X9P97b): `agent/tool/retrieval_fork_test.go:149` `TestDatasetNavigationIsRefusedBeforeTheNavSearch` (lead read) |
| **Wiki search** `wikisearch/engine_service.go` `QueryPages` (`:70-112`) | **empty result, `err == nil`**: the router refuses `FeatureWikiSearch` only on the upstream surface (`engine/fork_qdrant_router.go:417-431`), so a fork dataset reaches the bounded `Search`, whose error or empty answer `:109-110` turns into an empty result. The X9 page's "bounded refusal, returned" is corrected here | **new X9P93w** [integration, `wikisearch`]: fork dataset with a planted, available wiki page row in the compile collection; `engineWikiService` built on `engine.Get()` (the production wiring); assert empty `Chunks`, nil error. Control in the same test: the same call through a service built on `engine.CompileStore(engine.Get())` returns the planted page (proves the plant is findable, so the empty answer is the router's) |
| **Agentic compiled serving** `agentic_rag/compiled_knowledge.go` `datasetsHaveCompiledKnowledge` (`:66-93`), `datasetsHaveClaims` (`:125-140`) | **false** (no compiled knowledge: the tools stay undeclared) | **new X9P93c** [integration, `agentic_rag`]: fork dataset with a planted compiled row (`compile_kwd` set) and a claim row (`entity_type_kwd` = `navClaimRowType`) in the compile collection; `datasetsHaveCompiledKnowledge(ctx, engine.Get(), ids)` and `datasetsHaveClaims(ctx, ids)` are false. Controls: `datasetsHaveCompiledKnowledge(ctx, engine.CompileStore(engine.Get()), ids)` is true; `datasetsHaveClaims(ctx, ids)` is true with the view installed as the global engine for that call (`engine.InstallForIntegration`, restored) (Terra r1 F7) |
| `navigate_structure` | `ErrForkNavigation` | new X9P97a (Pins table) |
| **Nav router callers** `nav/nav_service_router.go:62-80` `Route`, `nav/chunk_agg_router.go:199-206` `ChunkAggSummarize` | `Route`: returns the `Search` error, `errors.Is(err, dao.ErrForkNavigation)`. `ChunkAggSummarize` (0 production callers in the index) is covered by X9P94c at the method: a unit run has no engine, so an empty map there proves nothing (Terra r1 F2) | **new X9P93n** [unit, `service/nav`, external test package `nav_test` so it can import `nlp`]: `nav.SetNavService(nlp.NewNavService(<embedder that fails the test when called>))` (restored), sqlite fork profile row, fork mode on; assert `Route`'s error and no embed call. The agentic `Route` callers (`tool_navigate_tree.go:179`, `navStructureRoute` `tool_navigate_structure.go:105`) are behind C6 and C3 |
| Bot default wiring (`bot.go:67`, never exercised through `NewBotService`) | | reported, not X9 (chat route, outside the compile-store question) |


## Mutants (patch file `<id>.patch`; KILLED only when every listed cell fails by name)

| Id | Mutation | Cells |
|---|---|---|
| nl-search-noguard | C1 removed | X9P94a |
| nl-search-wrongerr | C1 with `dao.ErrForkRetrieval` | X9P94a |
| nl-search-late | C1 moved after the embedding call | X9P94a |
| nl-summ-noguard | C2 removed | X9P94c |
| ar-noguard | C3 removed | X9P97a |
| ar-late | C3 moved after `routeDocIDsForQuery` | X9P97a |
| da-order-nofork | C4 fork branch removed (always `graphRowSearch`) | X9P91 X9P95a |
| da-order-nilerr | C4: a `nil` row returns an error instead of skipping | X9P95a |
| da-order-otherkb | C4 passes `nil` (or the tenant's) dataset ids to `GetChunk` instead of `[datasetID]` | X9P95a |
| da-order-zero | C4 drops the presence gate: every returned row enters the map with `intValue(row["chunk_order_int"])`, so the field-less row reads as 0 | X9P95a |
| en-tsv-row | C5's new TSV row removed | X1P2 (`TestRC650X1P2_SiteInventory`) |
| nl-search-always | C1 refuses every dataset (`return nil, dao.ErrForkNavigation`) | X9P94b |
| ws-router-store | `engine/fork_qdrant_router.go` `Search`: the bounded branch for a `ForkAll` scope answers from `r.store` (the router reaches the compile collection) | X9P93w |
| aq-router-store | the same patch, run against `agentic_rag` | X9P93c |
| en-wiki-view | `server/bootstrap/agent.go:94` wires `wikisearch.NewEngineService(engine.CompileStore(engine.Get()))` | X1P2 |
| en-agentic-view | `agentic_rag/agent.go:760` passes `engine.CompileStore(engine.Get())` to `toolsForRun` | X1P2 |
| nv-route-swallow | `Route` returns `nil, nil` on a `Search` error | X9P93n |
| ar-tree-noguard | C6 removed | X9P97c |

X9P95b, X9P94b, X9P94d and X9P92 are controls against over-refusal (nl-search-always). Mutant prefixes choose the
package and tier: `nl`, `ar`, `en`, `nv` unit; `da`, `aq`, `ws` integration (`aq` = `agentic_rag` on qdrant-go).
Mutant patches may touch any file (they are not changes). Division of labour: X9P93w and X9P93c prove the router's answer on a fork dataset with compile rows planted (the router mutants); a wiring flip to the view at `bootstrap/agent.go:94` or `agentic_rag/agent.go:760` is X1P2's (the `en-*-view` mutants). If either `en-*-view` mutant does not fail X1P2, the TSV does not cover that site: report it under Brief challenges, do not edit the TSV for it.

## Whole-package runs and named skips

The gate runs every touched or pinned package whole: unit `nl ar at en nv`, integration `da nl aq ws`. Two tests need
Elasticsearch and are skipped by name in the integration runs (lead run at base, connection refused on `:1200`):
`TestDatasetNav_AvailableIntZero_Isolation` (`nl`), `TestFetchScopedIgnoreAbove_ES` (`agentic_rag`). Pre-existing,
environmental, not X9.

## Review

Terra r1 (`rc650_x9_brief_review_terra_r1.md`): SHIP WITH FIXES. F1-F10 lead-verified against the code and folded
(F3 adds C6, X9P97c, `ar-tree-noguard`; F2 drops `nv-summ-fallthrough`; F4 narrows the cited-pin claim; F6 and F10 fix
the gate). One round; the next review is the diff review.

## After implementation (lead, 13s; merged `93f43a937b`)

Corrections the implementer found, accepted by Terra diff r1 (`rc650_x9_review_terra_r1.md`, SHIP):
- **X9P93w control.** On qdrant the view side of `QueryPages` cannot be positive: the compile-store view refuses the
  `wiki_search` feature, and the chunk store refuses its text match. The pin keeps `QueryPages` (router: empty, nil
  error) and adds a filter-only search (router 0 rows, view 1 row), which kills `ws-router-store`.
- **Fork mode in the existing unit tests.** Undecided mode counts as on, so C1-C3 broke 21 existing `nlp` and
  `agentic_rag` tests. A `TestMain` in each new unit file sets fork mode off for the package; the pins turn it on.
- **Pins X9P97a/X9P97c** also bind `{fork, plain}` (Terra F1): a guard on the last id only fails both (lead mutant).
- Harness notes for the next qdrant fork pin: the bounded engine refuses `DropChunkStore` once a profile row exists,
  so delete the profile row first; rows planted through the router need `doc_id` and `available_int`.
