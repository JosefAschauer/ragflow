# RC-737 diff review, round 1

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default), exit 0; findings verified by the reviewer agent.
Scope: /home/jo/rf/ragflow_go-rc737, `git diff 828d466f55 962f3d1272`
(internal/ingestion/task/fork_compile_run.go, internal/ingestion/task/rc650_x5_test.go).

## Impact checked
- CompileForkDocument (codegraph callers): runForkDocument (fork_document.go:345) + X5 unit and qdrant integration tests.
- discardForkCompileDetached (codegraph callers): runForkDocument CompileErr (fork_document.go:312); runTask cancel/timeout/failure/non-DONE;
  failVisionGenerationChanged; settleMessage panic. All delete only rec.NewIDs via forkCompileDeleter -> DeleteForkCompileIDs ({id, kb_id}).
- keepForkCompileRows: runTask after DONE (nils NewIDs).
- wiki_map_active rows. Writers: CompileForkDocument; putWikiActiveStates (processOutput, replaceLockedDirtyWikiProducts).
  Deleters: clearWikiActiveStates (full dirty replace), discard. Readers: runVersionedMap (wiki_map_cache.go:56),
  compareDirtyMapBase (wiki_dirty_fork.go:275). Key is per doc/template/LLM (wiki_map_cache.go:48-51); MAP extract cache is separate rows.

## Findings

### F1 Medium, VERIFIED: the committed tests do not fail when the old guard is reintroduced
- UNIT: rc650_x5_test.go fixture + RC-737 subtests.
- REASON: the fake map-get branch was removed from x5Engine.Search. The old guard's GetWikiMapActiveState
  (wiki_map_store.go:48-62, filter id/type_kwd/available_int, no doc_id) now falls to the "source" branch of
  the compile engine, which has no source rows (x5Setup line 419: `compile: &x5Engine{}`), so it returns empty
  and the old code records the key. Both "existing key" subtests (rc650_x5_test.go:681, :699) would pass on
  the old production code with the committed fixture.
- EVIDENCE: static trace above (VERIFIED). Under the committed fixture the old guard's get returns empty and
  records the key, so M1's logged failure cannot come from the committed test file; consistent with that,
  mutant_M1_old_guard.log fails at rc650_x5_test.go:694/:712, 13 lines below the committed :681/:699 (inferred:
  the 13-line fake branch was restored for M1). The empirical re-run (only fork_compile_run.go reverted) is the lead's.
- SCOPE: rc650_x5_test.go only. Keep a faithful active-state lookup in the fake (serve e.maps for
  type_kwd wiki_map_active, count "map-get"), optionally assert opCount("map-get")==0; re-run M1 against the
  committed fixture with only fork_compile_run.go reverted.

### F2 Low, VERIFIED: residual (c) text is now stale for MAP rows
- UNIT: docs/develop/audits/rc650_x5_cell_table.md:160-161 ("MAP rows that existed before and were rewritten
  likewise keep this attempt's payload"). After the fix a discard deletes them (when the discard runs).
- SCOPE: the RC-737 docs commit; doc only.

## Questions
1. Correct for every discard caller. CompileErr path: document settles without variants, state deleted, next
   compile has no base -> all pages affected (wiki_incremental_state.go:65-71), unplanned pages removed
   (knowledge_compiler_wiring.go:602-612). Multi-template: each key appended before its own put, so an earlier
   succeeded put and the failing one are both deleted; later unattempted keys are not recorded and keep their
   prior (untouched) state. Pre-existing residual, not changed by the fix: MAP keys are appended last in NewIDs
   and DeleteForkCompileIDs stops at the first failed 1000-id page under the 5 s discard timeout
   (fork_compile_run.go:218-227, fork_document.go:390), so a partial discard can delete pages but leave the
   state, which is the RC-737 shape again.
2. Widened, benign. X5 and the X6 write window take the same lease: forkrun.HoldRunLease keyed by document id
   (X5: leaseForkRun fork_document.go:468 -> slot leaseCtx ingestion_service.go:671/740; X6: holdDirtyRunLease =
   forkrun.HoldRunLease wiki_dirty_fork.go:38, held at :231). Cell table item (d) "X6 holds no run lease" is
   superseded by this code. X6 holds the lease only for its write window; its earlier base read is covered by
   compareDirtyMapBase (wiki_dirty_fork.go:265).
   the discard checks leaseCtx.Err() once then deletes detached (fork_document.go:404-413), the documented C4
   check-then-act window. Pre-fix that window could delete a newer writer's state only for new keys; now for
   overwritten keys too. Deleting a state only removes the incremental base (no CAS, single reader for
   compile; compareDirtyMapBase refuses an X6 write whose base changed), so the cost is a full page recompile,
   no product loss. The pre-existing, more severe exposure (NewIDs page ids deleted in the same window) is unchanged.
3. Partially. M2 (record after put) is killed by the new failed-put subtest (put fails before append). The
   flipped and new subtests do not bite against the old guard with the committed fixture (F1). Dropping the
   "MAP get" F1 cell and the map-get op counts matches the removed operation, but with the fake branch gone
   nothing detects a reintroduced pre-put get.

## Process note
Codex's MCP autostart ran Serena (the Codex prompt did not forbid it; reviewer-agent omission): untracked /home/jo/rf/ragflow_go-rc737/.serena/ was created at
06:20:14Z (log: "mcp: serena/initial_instructions"). No tracked file changed (`git status --short`: only
?? .codegraph/, ?? .serena/). Do not stage it. Main checkout /home/jo/rf/ragflow_go/.serena/project.yml
unchanged (mtime 2026-10-29).

## Verdict
FIX, scoped to rc650_x5_test.go (F1). The production change is correct; F2 goes in the RC-737 docs commit.
