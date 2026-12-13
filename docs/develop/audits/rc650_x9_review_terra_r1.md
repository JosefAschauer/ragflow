# RC-650 X9 diff review, Terra r1 (2026-12-13)

Reviewer: codex gpt-6.1-terra (profile: default), Codex 0.177.4, read-only sandbox; findings verified by the
claude reviewer agent. Scope: `git -C /home/jo/rf/ragflow_go-rc650x9 diff af2ba9e3aa fd3d2ee7b4` (12 files,
+857/-24). Tree unchanged after the run (`git status --short`: only the pre-existing untracked `.codegraph/`,
`.serena/`). No tests run (lead gate results taken as given). Serena not activated.

## Impact checked (`codegraph callers`, in /home/jo/rf/ragflow_go-rc650x9)

| Symbol | Callers |
|---|---|
| `nlp.NavService.Search` (`datasetnav.go:695`) | via `nav.NavService.Search` (`nav/nav.go:128`): `NavServiceRouter.Route` (`nav_service_router.go:74`), `agent/tool/dataset_navigation.go:207` `InvokableRun` (already behind `ErrForkNavigation` guard); tests `datasetnav_test.go` (1111, 1169-1207, 380), `datasetnav_integration_test.go:111`, X9 P94a/b |
| `nlp.NavService.SummariesByDocIDs` (`:884`) | via `nav/nav.go:156`: `ChunkAggSummarize` (`chunk_agg_router.go:205`, no production caller); tests `datasetnav_test.go:1728-1768`, X9 P94c/d |
| `structureSourceOrder` (`structure_graph.go:590`) | `buildBucket` (`:543`; reached from the structure routes `GetDocumentGraph`/`GetDatasetStructure`), X9 P95a/b |
| `NavigateStructureTool.invokableRun` (`:965`) | `InvokableRun` (`:962`, via `guardedToolRun`), X9 P97a |
| `NavigateTreeTool.invokableRun` (`:126`) | `InvokableRun` (`:123`) |
| `NavServiceRouter.Route` (`:62`) | `NavigateTreeTool.invokableRun` (`:182`, behind C6), `navStructureRoute` (`tool_navigate_structure.go:113`, behind C3), tests `nav_service_router_test.go:71,91`, X9 P93n |

No caller outside the cell table is affected.

## Findings

| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| 1 | X9P97a, X9P97c | Low, test gap, VERIFIED | Both pins bind `[fork]` and `[upstream, fork]` only; a guard that checks only the last dataset id passes both and admits `[fork, upstream]`. No mutant covers it. Production passes the full slice to `forkprofile.Guard` (`AnyForkProfile` over all ids), so this is coverage only | `internal/agentic_rag/rc650_x9_test.go:84` (P97a, func :81), `:108` (P97c, func :105); guard calls `tool_navigate_structure.go:993`, `tool_navigate_tree.go:162` | add `{"kb-fork","kb-plain"}` to both `bound` lists; test file only |

Killed Codex finding: "X9P93w's `QueryPages` assertion passes if the service reads the view" (Codex: Medium). Wrong:
`QueryPages` calls `engine.RefuseDatasetFeature` first (`wikisearch/engine_service.go:76`), and the compile-store view
refuses every feature for any named dataset (`engine/compile_store.go:104-113`), so a view-built service returns a
`DatasetFeatureRefusal` error and the pin's `err != nil` check fails. The `err == nil` half of the router assertion
distinguishes router from view; the filter-only probe (router 0, view 1) proves the plant is findable and kills
`ws-router-store`. The test comment ("its empty answer alone cannot tell") is accurate for the empty half only.

## Q1 (C1-C6 against the table)

All six match. C1 first statement of `Search`, returns `nil, err`, package var `navForkGuard` =
`forkprofile.Guard(dao.ErrForkNavigation)` (`datasetnav.go:691-698`). C2 after the empty-input return, `WarnCtx` with
`kb_id` and the error, returns `map[string]string{}` (`:888-893`). C3 after the empty-scope return, before
`getStructureReader()`, wrapped `navigate_structure: %w` (`tool_navigate_structure.go:993-995`). C6 after the empty
check, before `nav.NewNavServiceRouter()`, same var, `navigate_tree: %w` (`tool_navigate_tree.go:162-164`). C4: one
`engine.Get()`, `forkprofile.Scope(ctx, dao.DB, [datasetID])` error returned, `ForkAll` reads `GetChunk` per id in
`ids` order on `ragflow_<tenantID>` (equal to `graphRowSearch`'s `IndexNames`, `structure_graph.go:82`) with
`[]string{datasetID}`, nil row skipped, presence-gated `chunk_order_int` (0 kept), else the unchanged `graphRowSearch`
on the same handle. C5: one row `…structureSourceOrder::GetChunk::1	source`. P14 deleted (K4).

## Q2 (deviations)

1. `TestMain` `forkmode.Set(false)` in `nlp` and `agentic_rag`: hides nothing. In both packages the only tests that
   plant a fork profile set fork mode on themselves (`rc650_x1b_qdrant_integration_test.go:70`, the X9 pins,
   `agentic_rag/rc650_x9_qdrant_integration_test.go:57`); `forkmode_off_test.go` sets off; `retrieval_fork_test.go`
   injects its guard. No other test in either package mentions fork state, and the only production fork reads in the
   packages are the two new guards and `RetrievalService.forkGuard`. Off answers "none" without a read, which is what
   an unprofiled database answers under undecided-on, so every pre-existing test sees the same admission; only
   error-path tests (none exist) could differ. `forkmode.On()` readers are unaffected (unset and off are both false).
   No other `TestMain` exists in either package under any build tag, so no tag-dependent duplicate definition.
2. X9P93w: yes, the pin still proves the router answer (see the killed finding above). Which handle production wires
   is X1P2's (`en-wiki-view`), as the table divides it.

## Q3 (wrong implementations the mutants miss)

Only finding 1. Checked and covered: guard keyed on tenant instead of dataset (P94a fails, `t1` has no profile); C4
on a wrong index name (P95a/P91 lose their rows); C4 with nil ids (`da-order-otherkb`); field-less row as 0
(`da-order-zero`). Cross-tenant: C4 derives the index from the caller's `tenantID` exactly as `graphRowSearch` does and
filters on `[datasetID]`; no new tenant input, so nothing new to pin.

## Verified clean / notes (not defects)

- C4 issues one `GetChunk` round trip per source id per bucket (table-mandated shape); a latency note only.
- C4's `forkprofile.Scope(ctx, dao.DB, …)` would panic on a nil `dao.DB` under fork mode (`Classify` dereferences the
  db), unlike `Guard`'s named error; unreachable in a server process (the DB opens before any route) and in the
  existing unit tests (none reach `structureSourceOrder`). Table-specified form.

## Verdict

SHIP (finding 1 is an optional test-only hardening; no production defect).
