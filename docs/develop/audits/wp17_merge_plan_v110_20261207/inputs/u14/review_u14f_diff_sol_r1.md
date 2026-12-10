# U14-F diff review, sol r1 (commit a8eb53e02, wp17/merge-v110)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.175.0, read-only sandbox; tree unchanged afterwards
(`git status --short`: only `.codegraph/`, `.serena/` untracked). Raw output:
/tmp/claude-1000/s/332428074180/scratchpad/codex_u14f_diff.out (tail). Each finding re-checked against the code by the invoking reviewer.

## Impact checked
- `searchFilter` (codegraph callers/impact): one caller, `qdrant.DocEngine.Search` (docengine.go:399); impact reaches the
  qdrant Search tests, router `Search` (fork_qdrant_router.go:26, :257), the live integration test.
- `qdrant.DocEngine.Search`: reached through the fork router for fork datasets; gate and parser run before
  `CollectionExists`/`scrollChunks`. Previously served shapes (`loadSourceChunkIDs`, `loadAvailabilityToggleChunkIDs`,
  `loadDocumentCompiledState` doc_id lists; `deleteDocumentChunkImages`, forkrun purge `imageRefs` scalar doc_id) take the
  len==1 branch: the original map, same parser, same wire.
- `engine.VisitChunkGroups` (8 callers): router has no `GroupChunks`, so the fallback adds `kb_id: []string{DatasetID}`
  (group.go:44). Newly served: `documentKnowledgeCompileTypes` ({doc_id:[d]}). `loadDocProductTypes` same shape but
  unreachable behind the rebuild engine-type gate (writer.go:1900). The others (`visitGraphTemplateGroups`,
  `visitReadableSourceGroups`, `ListWikiTopics`, `GetWikiAlteration`, `SkillSourceDocGroups`) carry extra keys and stay
  refused. Matches u14f_enumeration.md "Flip set".

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | internal/engine/qdrant/docengine.go:399-404 | `{doc_id: <non-string, e.g. 7>, kb_id: "kb1"}` now passes `searchFilter` and is refused by `parseChunkCondition` as `chunk condition doc_id=int` without the fork-route hint; at the parent it got the hinted refusal. Still refused before HTTP; no caller sends such a doc_id. | Optional: append `forkRetrievalRoute` to a parse error in Search, or accept as is (plain `{doc_id:7}` already lacks the hint, pre-existing). | VERIFIED |
| 2 | Low | internal/service/document/fork_bounded_engine_test.go:116-121 | The re-parse pin matches `compilation_template_kind_kwd` anywhere in the scroll body, not in `with_payload`; a scroll naming it only in the filter would pass. | Optional: decode the body and check `with_payload`. | VERIFIED |
| 3 | Low | docs/develop/go_lab_rebase_prompt.md:5107-5108 | RC-619 "Why" says re-parse clear and status publish "failed": the clear fails only when the collection exists (document_parse.go:502-508), and the status path logs a warning and skips the publish (knowledge_compile_status.go:38-42), it does not fail the toggle. | Optional wording: "the re-parse clear (existing collection) failed and the status publish was skipped". | VERIFIED |

Killed: Codex finding 4 (enumeration path in RC-619 not present in the worktree): the rebase prompt already cites
`audits/wp17_merge_plan_v110_20261207/...` in three other places; the audit tree lives in the main checkout by convention.

## Verified clean
- Q1: `searchFilter` accepts exactly `{doc_id}` or `{doc_id, kb_id}` with `kb_id` == `KbIDs[0]` as a string or a
  one-element `[]string`/`[]any` (blank rejected by TrimSpace or `stringList`), returns `{doc_id}` only; everything else
  -> `unsupported(... + forkRetrievalRoute)` before HTTP. `len(KbIDs)==1` is checked first; blank scope still yields
  `ErrScope` from the parser. `parseChunkCondition`, delete and availability shapes unchanged (only a comment changed).
- Q2: plain `{doc_id}` path byte-identical; returning the caller's map is safe (parser only reads; `stringList` copies);
  the two-key branch builds a new map and never mutates `req.Filter`.
- Q3: router pin answers the real `GET .../exists` and `POST .../points/scroll` paths, fails on any other request,
  asserts no upstream-store call and one doc_id scroll; accept pin compares decoded `filter` and `with_payload` for
  2 doc_id shapes x 3 kb_id forms plus the empty-list no-HTTP case; refusal pin asserts `ErrUnsupported`, the
  `POST /api/v1/retrieval` hint and zero HTTP calls. L17 clause, group.go:44, document_parse.go:502-512 and the
  qdrant_conn.py :1760/:1777 anchors are accurate.

## Tests touched
docengine_test.go (accept + refusal pins, one row removed from the unbounded-shape refusals, two new delete/update
refusal rows), fork_qdrant_router_group_test.go (new), fork_bounded_engine_test.go (new). Not re-run by the reviewer;
lead's runs and mutants M1-M6 taken as supplied evidence.

## Verdict
APPROVE (Codex: SHIP WITH FIXES; all three remaining findings are Low and optional; no correctness defect).
