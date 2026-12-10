# Review: U14-F design (RC-619 bounded Search accepts the scope kb_id), sol r1, 2026-12-10

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.175.0, read-only; every finding re-checked against the code by the agent.
Raw Codex output: /tmp/claude-1000/s/332428074180/scratchpad/codex_u14f.out (lines 4625-4642). Tree untouched after the run.
Document: `inputs/u14/u14f_design.md`. Code: `/home/jo/rf/ragflow_go-wp17` at `0e2a67c02` (+ uncommitted red pins).

## Impact checked (reviewer, codegraph CLI in the wp17 worktree)
- `parseChunkCondition` (docengine.go:179): callers `Search` :370, `DeleteChunks` :319, `UpdateChunks` :589
  (shapeAvailability). Impact: 31 symbols, all within `internal/engine/qdrant` plus
  `TestRouterNonDatasetShapesStayOnTheBoundedSurface` (fork_qdrant_router_test.go:349).
- `forkQdrantRouter.Search` (fork_qdrant_router.go:257-271) passes the request through unchanged to `bounded.Search`.
  `forkQdrantRouter.GetType` (:366) returns the bounded type, so `VisitChunkGroups` (group.go:49) does not wrap the
  filter in `and` (that is ES/OpenSearch only); the router implements no `GroupChunks`, so the Search fallback runs.
- Gate D0 intent (c1d6ce142 `gate_d_plan_v3.1.md:36,139`): "the bounded `Search` shapes the lifecycle reaches
  (rerun/delete compile-type ...)" are native. The "kb filter" refusal row is the generic "any shape not listed is
  refused" bound, not a deliberate block of a known caller.

Codex impact (CodeGraph `impact`/`callers`/`callees` opened fine): same three parser callers; `DropChunkStore` reaches
the parser through `DeleteChunks`; production dispatcher of `Search` is `forkQdrantRouter.Search`.

## Answers to the narrow questions
1. **Correctness: yes.** The accepted `kb_id` touches neither `selectors`, `scope` nor `additional`, so the scroll
   filter stays `scopedFilter` (`storage.go:65-66`) plus the `doc_id` condition: identical to the plain `{doc_id}` body.
   `{kb_id}` alone fails the gate (and would fail the parser at `:243-245`, shape != delete). An empty `doc_id` list
   still increments `selectors` and sets `sel.none`, so the dataset-wide branch is skipped and `Search` returns empty
   before HTTP (`:389-391`). A mismatching `kb_id` fails the parser; several `KbIDs` fail at `:360`. Delete and
   availability keep the `string`-only branch.
2. **Engine is the right seam.** Gate D0 (`c1d6ce142`, `gate_d_plan_v3.1.md:36,139`) meant the compile-type lifecycle
   read to be native. The "kb filter" row only enforced the original filter allowlist, it guarded no known caller.
   The oracle merges `kb_id` into the condition (`qdrant_conn.py:1760,1777`).
3. **Mutants:** M1, M2 (P1, P2), M3 (P3 mismatch rows), M4 (P3, if the row's first element matches) and M6 (P2) bite
   on paper. **M5 does not** (finding 2). None were executed; this was a read-only design review.

## Findings
| # | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|
| 1 | Search refusal text | Low, VERIFIED | The new `kb_id` refusals (mismatch, two values, empty list, blank) move from the `Search` gate into `parseChunkCondition`. That error does not carry `forkRetrievalRoute`. Gate Q1 asks that the engine's filter refusals all name the route (`q1d3_plan_v3.md:52`). Today `{doc_id, kb_id}` is refused at the gate with the hint. Parser refusals of a wrong-typed `doc_id` already lack it, so the gap partly predates this change. | `docengine.go:367-373`, `:188-191`; `docengine_fork_test.go:14-25` | Append the hint to parser errors that `Search` returns, or validate `kb_id` in the `Search` gate. Add a `kb_id`-mismatch row to `TestSearchRefusalsNameTheForkRoute`. |
| 2 | M5 / P3 | Medium, VERIFIED | M5 is an equivalent mutant as the pins are written. The P3 row `{doc_id, kb_id, available_int}` is still refused by `len > 2` under M5. Every second key other than `kb_id` (`available_int`, `id`, unknown) is refused by the parser for `shapeSearch` anyway (`:211`, `:221`, `:231`), and P3 checks only `errors.Is(ErrUnsupported)` and zero HTTP. The `doc_id`-presence part of the gate is just as redundant (`selectors==0` refuses at `:244`). | `docengine_test.go:352-355`; `docengine.go:211,221,231,244` | Make M5 killable by asserting the gate's route hint on a two-key `{doc_id, available_int}` row (this ties in with finding 1). Otherwise drop M5 and record the parser as the backstop. |
| 3 | P2 / P3 input cells | Medium, VERIFIED | Cells with no pin: (a) scalar `doc_id` with `kb_id` (string and list). That is the Gate D0 "kb filter" input that P3 says "moves to P2", but P2 lists only `doc_id:[d]`. On the scope path (`sel.scope.DocID`) the expected body is `must:[kb, doc_id value]`. (b) A valid `kb_id` with an empty `doc_id` list should return empty with zero HTTP. (c) A blank `kb_id` (`""`, `[" "]`) and a wrong-typed one (`[]any{1}`, `int`). (d) The M4 row has to be written with a matching first element (`["kb1","kb2"]`), or M4 survives. (e) `[]any{"kb1"}` in the refusal direction is fine. Delete and availability have no row with a list-valued `kb_id`, which must stay refused. | design `:49-50,57`; `docengine_test.go:204,454` | Add the cells to P2/P3 and add one list-`kb_id` row to the delete and availability refusal tables, to pin "unchanged". |
| 4 | P5 | Low, VERIFIED | P5 is described as "new" but already exists (`TestClearParseResultsOnTheBoundedEngine`, uncommitted). It counts any `/points/scroll`. The later delete in the clear also scrolls (`docengine.go:334`), so a mutant that skips the compile-type read would leave P5 green. Today it is red only because the read errors. | `fork_bounded_engine_test.go:100-125`; `knowledge_compile_status.go:65-72` | Say that P5 exists. Assert that one scroll's `with_payload` carries the compile fields. |
| 5 | Docs in the change | Low, VERIFIED | The change list updates the `Search` comment and COVERAGE, but not the `shapeSearch` const comment ("doc_id or doc_id list", `docengine.go:172`) or the `parseChunkCondition` doc comment (`:178`). Both describe the old shape. | `docengine.go:172,178` | Change item 4 adds both comments. |

## Verified clean
- Scroll request identity: holds by construction, as long as the accepted `kb_id` touches no selection field.
- Router: `GetType` returns the bounded type (`fork_qdrant_router.go:366`), so `VisitChunkGroups` does not apply the
  ES/OpenSearch `and` wrap (`group.go:49`). The router has no `GroupChunks`.
- Write shapes: `UpdateChunks` pagerank compares `condition["kb_id"] != datasetID` on its own (`docengine.go:596`).
  The parser change does not reach it.

## Verdict
**REVISE**: the design is sound (seam, mechanism, flip set). The pin table needs findings 2 and 3, and the decision
on finding 1, before implementation. Both are pin and test edits, not design changes.
