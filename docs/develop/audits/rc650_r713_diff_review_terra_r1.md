# RC-650 R713/R714 test diff review, round 1
Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default), every finding re-checked by the agent
Scope: git -C /home/jo/rf/ragflow_go-r713 diff 359d621123 d992c0bd7c (4 test files)

## Impact checked (codegraph explore/callers, Codex, in the worktree)
- compileDirtyWikiDocument: called by r713Run, R713K, the X6 tests and the registered dirty compiler. R713 P1-P6 reach compileDirtyForkWikiDocument -> writeForkDirtyWindow -> replace; R713K swaps kcWiringDeps.Engine to the router.
- processWikiDirty: called by the dirty worker and tests. R713 U1/U2 call it directly with a nil compiler and an erroring compiler.
- processClaim: called by the consumer claim loops. R714 C1-C5/S1-S4 go publish -> Claim -> processClaim; R714K also calls it.
- processBatch: called by processClaim. R714K calls it directly.
- compileStoreView.Search (compile_store.go:83) has its own routing; the other verbs go through onStore. The nav service wraps engine.Get() in engine.CompileStore (nlp/datasetnav.go:166-170).

## Findings
1. UNIT: R713 P1-P6 and R714 C1-C5/S1-S4 decoy check | VERDICT: CHANGE (low)
   REASON: the spec (cells doc line 52) says every tenant-collection row is byte-equal before and after. The tests compare the payloads of known ids only (x1bEnv.payload reads with_payload). A changed vector or an extra row in the tenant collection would still pass.
   EVIDENCE: task/rc650_r713_qdrant_integration_test.go:64-66 (tenantRows: x6q-s1..s3 payloads); knowledge_compile/rc650_r714_qdrant_integration_test.go:158 (assertDecoyUnchanged on one id); rc650_x1b_qdrant_integration_test.go:124-136.
   SCOPE: test helpers only. Read the points with with_vector, and compare a point count (or the full scroll) of e.base before and after.
2. UNIT: R713U2 fixture | VERDICT: CHANGE
   REASON: the shared-cache sqlite DB is named after t.Name() and never closed. U2 leaves its row behind (it is re-pended), and document_id is the primary key, so under -count>=2 in one process the second U2 run fails in Create with a UNIQUE error. This was found by reading the code, not by running it.
   EVIDENCE: knowledge_compile/rc650_r713_test.go:28 (open, no Cleanup), :38 (Create); entity/wiki_document_dirty.go:29 (primaryKey).
   SCOPE: rc650_r713_test.go only. Add db.DB() + t.Cleanup(Close), which x6qSetupWith already does at task/rc650_x6:83-89.
3. UNIT: R714K claim_is_not_acknowledged | VERDICT: NIT
   REASON: it asserts only inflight+backlog != 0, so it would pass on any claim-path error. The refusal itself is pinned by the processBatch subtest on an identical fixture.
   EVIDENCE: knowledge_compile/rc650_r714_qdrant_integration_test.go:305-320 (diff lines).
   SCOPE: optional. Assert the recorded error, or drop the subtest as covered.

## Question answers
Q2 cell assertions: correct otherwise.
- Absent cells check 404 before and after: R713 r713AbsentCell, R714 r714EmptyCell.
- P4/P5 check that each planted id is gone (assertGone by id). One caveat: a 404 on the collection also counts as gone. That is acceptable for "rows gone".
- S3/S4 set the stored status against the event. kq-status-ignored kills both.
- S2/S3 read "absent" through the view under test, but r714Compiled's seed check (hasRows must be true) guards against a view that always returns empty.
- R713K and R714K processBatch assert strings.Contains(refusal) and fail on any other error. R713K also asserts 0 publishes.
Q3 x6q harness: with zero opts the setup is equivalent to before. The store is created, the profile is bound to x6q-group, the template is Name/Kind "wiki", and the doc status is "1". The only change is that the document's status pointer is now a separate variable with the same value. X6 P1q/P2q are unaffected.
Q4 challenges:
- (a) Sound. Routing every view verb, Search included, to the router is the pre-view shape, so it is a real regression. Per mutant_kq-onstore-false.log, C1-C5, S2 and S3 die on the consumer's queue assertion (the batch failed). S1 and S4 die in the hasRows oracle, which reads through the mutated view.Search. Caveat: this kill does not prove that an onStore-only regression is caught by S1/S4. It is caught by C1-C5/S2/S3.
- (b) Sound. Nav always wraps engine.Get() in CompileStore (datasetnav.go:166-170), so R714K isolates the consumer's storage. It does not reproduce a nav-without-view configuration, and none exists in the code.
- (c) Sound and consistent with the deployment. It passed the gate with x1bSetup's single-connection DB.
Q5 hygiene:
- kcWiringDeps is a struct value. It is snapshotted and restored in the x6q Cleanup, which also restores R713K's Engine swap.
- The scheduler/publisher, forkrun.RunLocks, the forkmode.Set restore, engine.InstallForIntegration and nav.SetNavService are all restored in Cleanup.
- kc.SetDepsResolver is reset to a fresh production resolver, not the prior one. That predates this diff.
- Compile and tenant collections are registered for drop by dataset()/plantS() through absent(), named chunks_ragflow_u7it<run>_<kb>.
- The endpoint comes from U7IT_QDRANT_URL, with no localhost:6333.
- Build tags are correct: integration on both qdrant files, none on the unit file.

## Side effect
The worktree gained an untracked .serena/ at 07:26:30Z, during this Codex run's startup. It is most likely the Serena MCP server from the Codex config, not an action the model took. No tracked file changed (git status: ?? .codegraph/ ?? .serena/). Do not stage it.

## Verdict: SHIP WITH CHANGES (findings 1 and 2; 3 optional). Model that ran: gpt-6.1-terra (high).
