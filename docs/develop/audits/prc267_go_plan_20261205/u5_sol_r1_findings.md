# U5 design review, sol r1 (2026-12-07)

Reviewer: codex gpt-6.2-sol (profile: default), findings verified against the code by the reviewing agent (Claude). Reviewer-added: F8, the `{}` mutant in F1, and the severity changes on F2 and F6.
Scope: `u5_design.md` at `prc267/go` `6cbddc28d`, against PLAN §2 D3, §3 U5, §4 U5 and U4 O3. Static review; no code yet.

## Impact checked

| Symbol | Tool | Result |
|---|---|---|
| `forkquery.Dataset` (`registry.go:34`) | `codegraph callers Dataset` | Constructors: `FrameKBs` (`datasets.go:48`), `Shell.retrieve` (`route.go:714`). Readers: `checkScope` (`route.go:968`), `Delegation`. Tests: `gateway_test.go:296,300,305,321`, `chat_fork_test.go:948`. Matches §0. |
| `Registry.Register` | `codegraph callers Register --file internal/forkquery/registry.go` | `route/frame.go:63` and `forkanswer/laberror.go:169` (interfaces; called from `retrieve` `route.go:721` and `forkTurn` `chat_fork.go:185`); tests `gateway_test.go:323,1314,1330,1859-1896,2005,2173`. Matches §0. |
| `DBStore.knowledgebases` | `codegraph callers knowledgebases`, `codegraph callers KnowledgebaseByID --file route/store.go` | `KnowledgebasesByIDs`, `KnowledgebaseByID`. Downstream `KnowledgebaseByID` callers: `serve` (`route.go:606`, codegraph places it in `serve`, not `retrieve`), `retrieve` (`:708`), `fork_eval.go:27,41`, **`DatasetService.forkEmbeddingCheck` (`fork_embedding_check.go:180`), missing from §0** (F7). Chat reads through `forkKBReader`, which defaults to `route.DBStore` (`chat_fork.go:41-48`). |
| `FrameKBs` | `codegraph callers FrameKBs` | `forkTurn` (`chat_fork.go:166`); tests `TestFrameKBsCarryEachRowsVisionGeneration`, `TestVisionGenerationWireGolden`. Matches §0. |
| `VisionName` | `codegraph callers VisionName` | Production: `build` (`registry.go:248`, U5), `VisionCollectionNames` (`vision_lifecycle.go:14`), `DropVisionCollection` (`vision.go:232`), `labdata.visionCollection` (`selection.go:29`), `visionAttempt` (`runner.go:1042`), `PrepareEnrich` (`enrich.go:206`), `initVisualGraph` (`visualgraph.go:187`), `initEnrichment` (`enrichment.go:170`), `initVision` (`visiongateway.go:59`). After S4 the literal-0 sites are exactly U6's two and U10's one. Exit check holds. |

C1 holds (frame and delegation take the same `row`/`rows[i]` in `retrieve` and `FrameKBs`). C2 holds: the Go gateway relays `GET /collections/<name>/exists` for an admitted name to Qdrant and refuses a non-admitted name with 403 (`gateway.go:159-162,193-199`); `FakeGateway` answers `{"exists": coll in store}` for any name, without admission (`harness/q1_fake_gateway.py:515-516`), and keeps a request log (`:451,484`); `search()` skips a false and raises only for the text-lexical expression (`qdrant_conn.py:1624-1639`). C3's path correction holds (`probe_test.go:22`), but its claim about `assertFrame` does not (F5). C4 holds (`seed`, `golden_test.go:522-525`, writes no generation).

## Findings

### F1
- ID: U5-F1
- SEVERITY: High
- UNIT: U5 pins P9-P14
- VERDICT: pin cannot fail under a relevant mutant
- REASON: P9-P14 assert legacy hits, no g4 request, no exception. A worker that drops the per-dataset name entirely (e.g. `get_vision_generations` returning `{}`, which `_vision_collection_names` turns into "legacy only", `search.py:293-304`) passes all three assertions in both the absent and the empty case. The cell's claim, that the request searches the old generation's collection, is not observed.
- EVIDENCE: `u5_design.md:109-114`; `vision_sidecar/vendor/rag/nlp/search.py:293-304`; `qdrant_conn.py:1624-1639`.
- SCOPE: P9-P14 assertions (through `FakeGateway`'s request log) and the mutant table: require the g3 `exists` request (absent case: no g3 search follows; empty case: a g3 search returning zero hits); add a mutant "adapter answers `{}`".

### F2
- ID: U5-F2
- SEVERITY: Medium (codex: High)
- UNIT: U5 pins vs PLAN §4 U5 cell 1
- VERDICT: cell partly unpinned
- REASON: The cell is "a multi-KB request with mixed generations, each dataset under its own name, in query, probe and answer". Go: P3 covers query, P4 chat; there is no Go probe-mode multi-KB cell (probe shares `retrieve`, so this is a small gap). Sidecar: Q12 and P8 call `_vision_collection_names` directly under a binding; P9-P14 are single-dataset. No cell observes a worker run in any mode that issues both `…_KBa_g17_vision` and `…_KBb_g3_vision`. Downgraded from High: the search sites all call the pinned helper (`search.py:651,721,824,1002`), so the remaining risk is wiring, not naming.
- EVIDENCE: `PLAN.md:466`; `u5_design.md:100-115`; `search.py:651,721,824,1002`.
- SCOPE: add one mixed-generation worker cell per mode through `QdrantConnection` + `FakeGateway` (can share the P9-P14 fixture), or record why the helper pin suffices.

### F3
- ID: U5-F3
- SEVERITY: Medium
- UNIT: U5 S4 / P5
- VERDICT: pin names an impossible shape
- REASON: S24 (visual-graph relation scroll) targets the tenant text collection (`index_name(tid)`, `search.py:788-800`). On a vision collection, `checkScroll` returns S22 before the S24 branch (`shapes.go:900-903`). A positive S24 case on a generated vision name cannot exist. The vision shapes are S19 (query), S23s (split stage 1), S20 (sparse), S22 (group scroll), S25 (neighbour/by-id fetch).
- EVIDENCE: `u5_design.md:43-44,105`; `internal/forkquery/shapes.go:50-66,898-910`; `search.py:788-800`.
- SCOPE: S4 text and P5's shape list (S19/S20/S22/S25, plus exists).

### F4
- ID: U5-F4
- SEVERITY: Medium
- UNIT: U5 P3 / M6
- VERDICT: pin as written cannot observe its claim
- REASON: `Registry.Admitted` returns counters keyed by shape name (`vision_exists`, `vision_query_S19`, …), filled only by gateway requests (`gateway.go:194-248`); registration alone leaves it empty, and the route tests' `fakeWorker` sends no gateway request. "Through `Admitted`" cannot show that `…_KBa_g17_vision` is admitted. M6 is still killed by P5/P6, so the table entry "M6 → P3" is wrong, not the coverage. P3 also needs a vision-on world with two datasets of one tenant, or the delegation adds no vision names at all (`registry.go:240-242`).
- EVIDENCE: `internal/forkquery/registry.go:295-324`; `gateway.go:159,194`; `route/golden_test.go:603-614` (`fakeWorker` records frames and calls an `answer` hook; no gateway traffic unless the hook sends it), `route/route_test.go:32-45,66-84` (`spyDelegations`, `newT1`).
- SCOPE: P3: assert the spied `Delegation.Datasets` (kills M4/M5) and either drive the real gateway with the token during the worker call or drop the admission clause and M6 from P3's row; name the vision-on world.

### F5
- ID: U5-F5
- SEVERITY: Medium
- UNIT: U5 C3 / P15 (O3)
- VERDICT: clarification contradicts code; O3 half open
- REASON: C3 says `assertFrame` does not compare `kbs` rows. It does: each `FrameKB` is `reflect.DeepEqual` to a `want` built from the world, with `VisionGeneration` left zero (`golden_test.go:829-836`). So the route golden keeps pinning 0 for every golden case, and O3's "route golden at N≠0" is met only by P15's probe fixture. Any test that runs `assertFrame` on a world updated to 17 will fail.
- EVIDENCE: `internal/forkquery/route/golden_test.go:771,829-836`; `u4_implementation.md:348-350`; `u5_design.md:66-69`.
- SCOPE: C3 text; `want` in `assertFrame` takes `VisionGeneration` from the seeded row (or the world), plus one route golden cell at 17 (test-local update, goldens file unchanged).

### F6
- ID: U5-F6
- SEVERITY: Low (codex: Medium)
- UNIT: U5 §3 failure states / P7
- VERDICT: failure state incomplete
- REASON: A negative `vision_generation` (the column is signed, `entity/dataset.go:204`) is refused by `Register` only when `Vision` is true: `build` skips the codec otherwise (`registry.go:240-242`). With vision off the frame carries the negative value, registration succeeds, and the worker refuses the frame (`generation_fields` → `vision_generation`, `canonical.py:80-86`, called from `read_kbs`, `canonical_query.py:345`). §3 says "nothing is sent to a worker". Go never writes a negative value, so this needs a manual DB write.
- EVIDENCE: as cited.
- SCOPE: §3 text and a vision-off P7 variant; or validate the generation in `frameKB`/`build` before the vision gate.

### F7
- ID: U5-F7
- SEVERITY: Low
- UNIT: U5 §0
- VERDICT: impact table incomplete
- REASON: `DatasetService.forkEmbeddingCheck` reads through `Store.KnowledgebaseByID` (`fork_embedding_check.go:180`), so S1's SELECT change and its failure (`storeRaised`) reach it. It builds no carrier. Also §0 places the `:606` read in `retrieve`; it is in `serve` (M5 therefore needs `kb` passed into `retrieve`).
- EVIDENCE: `codegraph callers KnowledgebaseByID --file internal/forkquery/route/store.go`; `internal/service/dataset/fork_embedding_check.go:180-183`; `route.go:606`.
- SCOPE: §0 table and §3 S1 read-error row; M5 wording.

### F8
- ID: U5-F8
- SEVERITY: Low
- UNIT: U5 C2 / P9-P14
- VERDICT: bump-window argument covers one branch
- REASON: C2 argues only `QdrantConnection.search`. Four other vision sites name the old generation in the bump window: sparse (`search.py:721`, `search()` with `SPARSE_VECTOR_NAME` = "sparse" (`sparse_vector.py:25`) ≠ `TEXT_LEXICAL_VECTOR_NAME` = "text_lexical" (`text_lexical.py:22`) → skip), neighbour fetch (`:824`, `get_points_payloads` skips via `index_exist`, `qdrant_conn.py:1585`), patch grounding (`:1002`, `retrieve_vision_vectors` returns `{}` via `index_exist`, `:1477`), group annotation (`:1334`, `index_exist`). All skip silently (verified), but the fixture settings of P9-P14 are not stated, so "raises nothing" holds only for the branches the fixture enables.
- EVIDENCE: as cited.
- SCOPE: C2 text; P9-P14 fixture enables sparse, visual graph, patch grounding and (answer) group annotation, or names which it leaves off.

## Verdict

REVISE (codex verdict: REVISE). S1-S5, C1, C2, C4 and the §0 exit check need no re-review; send back only the pin table (P3, P5, P9-P15, mutants), C3 and §3 (plus the F7 §0 row). §3's "U1's start-time check" is confirmed (`dao/database.go:402`, `requireVisionGeneration`).
