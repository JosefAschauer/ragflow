# U14-F design: the bounded Search accepts the redundant scope `kb_id` (RC-619), 2026-12-10

Inputs: `u14f_enumeration.md` (sol r1 applied, commit `51b097ede`) and `u14f_red_pins.md`. The code goes on the wp17
worktree (`/home/jo/rf/ragflow_go-wp17`, `wp17/merge-v110`, tip `0e2a67c02`).

## Problem
- The bounded `DocEngine.Search` (`internal/engine/qdrant/docengine.go:355-421`) serves exactly `{doc_id}`.
- Upstream `engine.VisitChunkGroups` (`internal/engine/group.go:42-44`) adds `kb_id: []string{DatasetID}`.
- So `documentKnowledgeCompileTypes` (`knowledge_compile_status.go:59-98`) fails on every fork-profile dataset. That
  breaks delete, keep-file removal, the re-parse clear and the status publish.

## Decision
**The fix goes in the bounded engine, not in the router, the caller or the upstream helper.**
- **The oracle carries the same key.** `qdrant_conn.py` `search` merges `kb_id: knowledgebase_ids`, a list, into the
  condition itself (`vision_sidecar/vendor/rag/utils/qdrant_conn.py:1760, 1777`; `_build_filter :573-574`). A
  redundant `kb_id` that equals the scope is therefore the oracle's own shape. The delete shape already accepts it
  (`docengine.go:188-191`).
- **The router is a pure dispatcher.** It rewrites no request today. Stripping a key there would put shape knowledge
  in a second place.
- **`VisitChunkGroups` and its callers are upstream code** (decision: follow upstream mechanisms, narrowest seam).
  Changing them would diverge for every engine.

## Change (`internal/engine/qdrant/docengine.go` only)
*Revised after sol r1 (`review_u14f_design_sol_r1.md`).* The `kb_id` check moved out of `parseChunkCondition` and
into the `Search` gate. This applies findings 1 and 2, and leaves the delete and availability shapes unchanged by
construction.

1. **`Search` gate (`:367`)**, a new helper `searchFilter(filter, datasetID) (map[string]any, bool)`:
   - The filter must hold `doc_id`.
   - With one key, it is returned unchanged.
   - With two keys, the second must be `kb_id`, and its value must be either a non-blank `string` equal to `datasetID`
     or a one-element list equal to `datasetID` (`stringList`, so `[]string` or `[]any` of non-blank strings). The
     helper then returns a copy holding only `doc_id`.
   - Anything else is refused with the existing message, `"search filter %v" + forkRetrievalRoute`. Every new refusal
     therefore names the fork route (Gate Q1).
2. **`parseChunkCondition` is unchanged.** It receives the stripped filter, so the delete and availability shapes do
   not change.
3. **No Qdrant condition is added for that `kb_id`.** The scope already emits the `kb_id` match (`storage.go:65-66`).
   So the scroll request is byte-identical to the plain `{doc_id}` one.
4. **Docs:**
   - `internal/engine/qdrant/COVERAGE.md` row `Search` (`:16`) becomes "filter `{doc_id: s or [..]}`, optionally with
     `kb_id` equal to the request's one dataset (the oracle's merged condition)";
   - the `docengine.go` `Search` doc comment and the `shapeSearch` const comment (`:172`) say the same.
     `parseChunkCondition`'s own comment (`:178`) still holds, because the parser does not change.

## Flip set (from the enumeration)
- `documentKnowledgeCompileTypes`: the intent.
- `loadDocProductTypes`: never reached on qdrant, because the rebuild stops at the `datasetStructureSupported` gate.
- Nothing else. Every other `kb_id`-merging filter that has a `doc_id` carries another key (enumeration, "Flip set").
- No delete or update shape changes.

## Pins (each red on the unfixed tree or killing a named mutant)
| Pin | Package | Asserts |
|---|---|---|
| P1 `TestRouterForkDatasetServesChunkGroupFallback` (exists, uncommitted; wire fake whose collection exists) | `engine` | `VisitChunkGroups` through the router on a fork dataset returns nil; nothing reaches the upstream store; exactly one `doc_id` scroll |
| P2 new, `TestSearchAcceptsTheScopeKbID` in `docengine_test.go` | `qdrant` | For `kb_id` as `"kb1"`, `[]string{"kb1"}` and `[]any{"kb1"}`, each with `doc_id` as a list and as a string: the scroll `filter` body and `with_payload` equal those of the plain `{doc_id}` request. A valid `kb_id` with an empty `doc_id` list returns empty with no HTTP call |
| P3 amend `TestSearchRefusesUnboundedShapesBeforeHTTP`; the "kb filter" row moves to P2 | `qdrant` | New refusal rows, all before HTTP and each with an error that **contains the fork route hint**: `kb_id` of another dataset (string, list); `["kb1","kb2"]`; `[]`; `""`; `[" "]`; `[]any{1}`; int `7`; `{kb_id}` without `doc_id`; `{doc_id, kb_id, available_int}`; and `{doc_id, available_int}` with the hint |
| P3b one row each in the delete and availability refusal tables (`docengine_test.go:204`, `:454`) | `qdrant` | a list-valued `kb_id` is still refused there (the parser did not change) |
| P4 `TestDeleteDocumentFullOnTheBoundedEngine`, `TestRemoveDocumentKeepFileOnTheBoundedEngine` (exist, uncommitted) | `service/document` | delete and keep-file succeed with the bounded engine; the row is gone |
| P5 `TestClearParseResultsOnTheBoundedEngine` (exists, uncommitted; sol r1 finding 4) | `service/document` | the clear succeeds, and one scroll's `with_payload` carries `compilation_template_kind_kwd`. Only the compile-type read projects that field (`loadSourceChunkIDs` projects `id`, `compile_kwd` and `type_kwd`) |

Mutants (each must fail at least one named pin):
- **M1** the gate back to `len != 1`: P1, P2, P4, P5.
- **M2** `searchFilter` passes `kb_id` through to the parser instead of stripping it: P1, P2, P4, P5.
- **M3** the `kb_id` equality check dropped: the P3 "another dataset" rows.
- **M4** the one-element bound dropped (only the first element compared): the P3 `["kb1","kb2"]` row.
- **M5** the key-count check dropped, so `kb_id` is stripped and the rest goes to the parser: the P3
  `{doc_id, kb_id, available_int}` row. The parser's refusal there lacks the route hint.
- **M6** an extra Qdrant `kb_id` condition emitted for the accepted key: P2, which compares against the plain body.

## Records (in the commit that changes the code)
- **Rebase prompt:**
  - the L108 entry "RC-619: bounded Search accepts the scope `kb_id`", with the pins and mutants above;
  - the L-section text that lists the bounded engine's native shapes (`go_lab_rebase_prompt.md:856-865`) gains the
    `kb_id` clause.
- **Register** (main checkout, after the code lands):
  - RC-619 gets its class letter, the fix, the pins and the commit;
  - **RC-620**: the pre-existing purge-before-read order in `deleteDocumentFull` (BASE `document_crud.go:297/314`).
    Its class is settled there.

## Verification
- Run `wp17run.sh test` for `./internal/engine/`, `./internal/engine/qdrant/` and `./internal/service/document/`,
  then the mutants M1-M6 one at a time.
- Build with `wp17run.sh build --go`; check the binary help for `--api` and `--ingestor`, and `ld.lld`.
- Sol diff review.
