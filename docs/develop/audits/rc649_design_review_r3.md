# RC-649 fix design r2 — review round 3 (narrow, final; operator OQ14 (a))

- Design: `docs/develop/audits/rc649_fix_design_20261211.md` (r2)
- Tip: def92a9830 (branch spike/go-qdrant-rc1); no code change since the RC-644 commits
- Scope: §2.1 step 0 (135-153), step 3 order (160-164), step-0 residuals (230-239), pins R8-R8g (254-260), DIRTY-BUMP-FAILED / FINAL-BUMP-FAILED (69); §2.5 corrective-event bullets (491-501), residuals (523-527), pins S10-S11 (544-550)
- Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.177.1, read-only sandbox, exit 0). Each codex finding was re-checked against the code; codex verdict counts were 1 BLOCKER, 5 MAJOR and 3 MINOR, and after verification they are 3 MAJOR and 9 MINOR (three added by the verifier), with none killed

## Findings

### F1. Bumps make dirty-row revision reuse reachable with fewer events than "pre-existing"
- UNIT: U1 step 0
- VERDICT: MAJOR
- REASON: Each cleanup adds exactly +2 to a row that a single new mark recreates at 1, so a fresh row reaches revision 3 after one mark and one cleanup. A stalled worker that holds revision 3 then passes the fence after the final pass. Scenario: A claims at revision 3 and loads sources. It runs past the 10-minute lease (`wikiDirtyLease`). B reclaims the expired row at the same revision 3, succeeds, and `processWikiDirty` deletes the row. One chunk edit recreates it at 1. The next re-parse bumps it to 2, then 3. After that, A's product write compares 3 == 3 and is accepted, adding compiled rows built from sources older than this cleanup after its final verify pass. This violates the §1 line 69 postcondition. Line 237 calls this "pre-existing, not changed here" and says it needs a new edit. On base, the same collision needs three new edits; with the bumps it needs one, and cleanups themselves push revisions into the colliding range. Not BLOCKER: it still needs a worker stalled past the 10-minute lease and a successor's success inside that window. Reach precondition: `runWikiDirtyWorker` claims and processes sequentially in one goroutine per ingestor (`knowledge_compile.Provision`, service.go:157-163, called from ingestion_service.go:543), so A and B must run in different ingestor processes. The lab runs one ingestor, where F1 cannot occur. Any deployment with more than one ingestor, which the SKIP LOCKED claim and the lease exist to support, can reach it.
- EVIDENCE: kc/wiki_dirty.go:37 (lease 10 min), :118-131 (recreate at 1), :194-196 and :203-204 (expired lease reclaimed at the current revision), :235-236 (success deletes the row by revision and owner); wiring:440-442 (revision-only comparison); design :136, :152, :237, :69.
- SCOPE: The product-write fence identity (`replaceDirtyWikiProducts` / `wiki_document_dirty`). Options are a revision that never restarts when a row is recreated, keeping the row instead of deleting it, or a claim token compared under the lock. Add a pin for the recreate-plus-cleanup sequence. Also correct the line 237 residual.
- STATUS: VERIFIED (codex finding, re-derived against the code; codex rated it BLOCKER)

### F2. R8g is not buildable as written, and its interleaving cannot kill its stated mutant
- UNIT: U1 step 0
- VERDICT: MAJOR
- REASON: R8g lives in `internal/ingestion/task` but calls `claimWikiDirty`, which is unexported in `kc`, together with `replaceDirtyWikiProducts`, which is unexported in `task`. No exported claim seam exists or is specified. `kc` exports only `SetWikiDirtyCompiler`, `MarkWikiDocumentDirty` and `MarkWikiDocumentDirtyNow`, and the worker loop is started only by the `kc` service. Line 258 states that the split exists because one test cannot reach unexported functions of both packages, yet R8g still needs both. Its mutant "revision check moved out of the lock" cannot fail a sequential schedule either.
- EVIDENCE: kc/wiki_dirty.go:70, :79, :91, :185 (unexported claim), :156 and service.go:163 (worker start); wiring:420; design :258.
- SCOPE: R8g only. Either specify an exported test seam in `kc`, or drop the claim call and build the request from the row read at r+1 (the refusal half then duplicates R8). Put the claim half (`claimWikiDirty` returns r+1 after a bump) in `kc` as its own pin. Drop the "moved out of the lock" mutant or move it to R8b.
- STATUS: VERIFIED

### F3. The bump-2 premise (no old source left) rests on an unverified offset-scan delete
- UNIT: U1 step 0
- VERDICT: MINOR
- REASON: Case-table row 5 needs every old source row gone before bump 2. `deleteSourceChunks` collects ids with an offset-paged scan (page size `sourceChunkAvailabilityBatchSize`) and has no verify pass, unlike the compiled-row helper. A concurrent accepted dirty write that deletes rows of the same `doc_id` during a multi-page scan shifts the offsets, and a source row can be skipped. A post-bump-2 worker then loads it through `loadActiveSourceChunks` and writes after the final pass. Reaching this needs two accepted dirty writes between the bumps, the second deleting rows of the first, during a scan of more than one page: a chunk edit during the cleanup (C2), or a lease-expired reclaim. Line 191 covers page order only for compiled rows.
- EVIDENCE: docsvc/wiki_refresh.go:133-168 (offset scan), :170-195 (delete, no verify); wiring:609-611 (worker deletes stale staging ids); design :150, :160, :191.
- SCOPE: Add a rescan and verify after the source delete (the same helper shape as the compiled pass), or name the residual next to row 5.
- STATUS: VERIFIED mechanism, low reach

### F4. Neither bump has a stated deadline
- UNIT: U1 step 0
- VERDICT: MINOR
- REASON: DIRTY-BUMP-FAILED says the bump "fails or times out on the row lock", but the design names no context deadline for either bump. The SQL row-lock wait is bounded by the server's lock-wait timeout. Waiting for a pool connection is bounded only by ctx, and request contexts here carry no deadline. The dirty write already holds one connection for its transaction and reads through the non-transaction handle `kcWiringDeps.DB` inside it (`recordWikiStagingVersions`, wiring:1391), so pool exhaustion is a pre-existing hazard that the bump would join with no bound (call site wiring:535, inside `replaceLockedDirtyWikiProducts`, which runs in the transaction opened at :422). No SQL deadlock exists: the cleanup holds no open transaction at either bump.
- EVIDENCE: dao/database.go:710-711 (pool size); wiring:422-428, :1391-1395; docsvc/document_parse.go:441-480 (no transaction around the clear); design :69, :137-138.
- SCOPE: Step 0 text, and R8c/R8f if they pin a timeout. Run each bump on `context.WithTimeout` with a named bound, and name which context it runs on (`ctx` or `leaseCtx`).
- STATUS: VERIFIED (codex rated it MAJOR; downgraded because the pool hazard is pre-existing and the bump only joins it)

### F5. After FINAL-BUMP-FAILED a retry can publish a second doc_deleted, contrary to line 163
- UNIT: U1 step 0
- VERDICT: MINOR
- REASON: Line 163 says a retry after a failure past the publish finds no variants once the first pass has run. After FINAL-BUMP-FAILED the revision stays at r+1. A worker claimed between the bumps is then accepted and writes routable compiled rows. The retry resolves them as variants and publishes a second `doc_deleted`. Line 177 calls that harmless (idempotent), but the statement and R8f's "enqueued once" do not cover this case.
- EVIDENCE: wiring:440-452, :530; docsvc/knowledge_compile_status.go:59-110; design :69, :163, :260.
- SCOPE: Line 163 text, and R8f's retry expectation: once or twice, depending on whether the fixture writes rows between the bumps.
- STATUS: VERIFIED

### F6. The empty completion of the post-cleanup successor is not named among the residuals
- UNIT: U1 step 0
- VERDICT: MINOR
- REASON: A worker refused by a bump leaves its row `running` until the lease ends. Its successor claims at the new revision and, on the delete-only path, finds no sources. `replaceDirtyWikiProducts(nil, …, fullReplace)` then publishes `doc_completed{wiki}`. If that event lands in the same consumer batch as an unconsumed `doc_deleted`, the last event wins and the tree and navigation retraction for the document is lost. This is not worse than base: a pending row behaves the same way on base, and the refused worker's successor runs only after the 10-minute lease, by which time `doc_deleted` has normally been consumed. Row 5 names the publish but not the supersede, and C6 covers only accepted workers.
- EVIDENCE: kc/wiki_dirty.go:235-251; wiring:230-236, :452; cons:633-672 (last event wins), :827-831 (variant filter); design :150, :231-234.
- SCOPE: Residual text: extend C6 to the empty successor completion.
- STATUS: VERIFIED (codex rated it MAJOR; downgraded as not worse than base)

### F7. S10 and S11 assert things their own mechanism contradicts
- UNIT: U5 corrective
- VERDICT: MINOR
- REASON: S10 requires "exactly one status event … each revert site", but §2.5 bullet 1 makes the `:134` site (nil engine) publish nothing, and S10's engine double cannot reach that site anyway. S11 requires "a `ChunkNum == 0` document toggles without a lookup", but the success path keeps `publishKnowledgeCompileStatusChange` (bullet 2), which looks up variants for every toggled document. A correct implementation would fail that assertion as written.
- EVIDENCE: docsvc/document_dataset_update.go:131-139, :177; docsvc/knowledge_compile_status.go:37-38; design :497, :498, :544, :550.
- SCOPE: Pin text: S10 "each revert site with a store (:144, :165, :1092, :1099)"; S11 "without the early lookup".
- STATUS: VERIFIED

### F8. S10g cannot tell an attempted publish from a skipped one
- UNIT: U5 corrective
- VERDICT: MINOR
- REASON: S10g asserts no event, a Warn line naming the document, and the returned error. The existing SQL-restore Warn (document_dataset_update.go:222) already names the document, so an implementation that skips the corrective publish entirely also passes. As a behaviour record of C5 it should show that the append was attempted and failed.
- EVIDENCE: docsvc/document_dataset_update.go:221-224; docsvc/knowledge_compile_status.go:53-56; design :525, :549.
- SCOPE: S10g's assertion: the publish-failure Warn, or a scheduler double that records the attempt.
- STATUS: VERIFIED

### F9. R8b's mutants are not killed as written
- UNIT: U1 step 0
- VERDICT: MINOR
- REASON: Under the mutant "bump placed after the scan", the row inserted under the held lock is still removed by the final pass after bump 2, so "a compiled pass then removes the inserted row" passes. The cleanup also still blocks at its late bump, so "does not pass bump 1 until the transaction commits" passes too, unless the pin asserts that no engine scan happened before the commit. The mutant "a bump that does not take the row lock" cannot be built: a MySQL `UPDATE … WHERE document_id = ?` on the primary key always takes the row lock.
- EVIDENCE: entity WikiDocumentDirty `DocumentID` primaryKey; design :160, :255.
- SCOPE: R8b: assert that no store scan or delete reached the engine before the commit, and drop the unbuildable mutant.
- STATUS: VERIFIED

### F10. S10e's Base cell says RED, but the test cannot compile on base
- UNIT: U5 corrective
- VERDICT: MINOR
- REASON: S10e shortens `statusRevertTimeout`, which is a `const` on base (document_dataset_update.go:202). A test that assigns it does not compile until U5 makes it a variable. By the design's own Base convention (R8: "NEW (needs the bump helper)"), that is NEW, not RED.
- EVIDENCE: docsvc/document_dataset_update.go:201-202; design :547.
- SCOPE: S10e Base cell.
- STATUS: VERIFIED

### F11. The corrective event's early variants can leave a variant retracted while status is 1
- UNIT: U5 corrective
- VERDICT: MAJOR
- REASON: The consumer's retraction strips the whole document, but the enable path merges only the event's variants (`productsForVariants`). The corrective event carries the variants of the early lookup. Interleaving: enable R0 commits 1 and starts its store writes. Disable R1 does its early lookup and gets `{wiki}`. A tree compile lands, and its `doc_completed{tree}` is appended and merged. R0 publishes `doc_enabled`, whose fresh lookup sees `{wiki, tree}`. R1 commits 0. The consumer takes R0's event, reads 0 and retracts the whole document, tree included. R1's store write fails, its revert restores 1 and publishes `{wiki}`. The consumer reads 1 and merges wiki only, so tree stays retracted while the document is enabled. If the early lookup was empty, the corrective publish sends nothing and every variant stays retracted. Base gets this right, because the event type decides and R0's `doc_enabled` merges. Reaching it needs a compile landing during a failing toggle and a concurrent opposite toggle that succeeds. Mid-pipeline toggles are expected (pipeline_executor.go:1000-1003).
- EVIDENCE: cons:620-672 (last event wins, carries its variants), :730-790 (retraction by document id: `StripMergedSources(delIDs)`), :820-831 and :1559-1580 (enable merges only the event's variants; an empty set means all); docsvc/document_dataset_update.go:177 (success publish with a fresh lookup); docsvc/knowledge_compile_status.go:45-47 (no event when there are no variants); design :492, :495, :497-498.
- SCOPE: The variants of the corrective publish (§2.5 bullets 1-2). For example, union the early lookup with the variants of the document's last queued event, or have the consumer's reconcile enable path load every variant of the document, since under the reconcile the event only triggers a status re-read. Add a pin for this interleaving.
- STATUS: VERIFIED by reading. Codex raised it; the verifier first killed it, then reinstated it after constructing the concurrent-toggle sequence above.

### F12. No pin decides that the final pass sees hidden rows on the real store
- UNIT: U1 step 0
- VERDICT: MINOR
- REASON: After bump 2 only the compiled-row helper runs. The staging rows written by a worker between the bumps are `available_int=0` (wiring:402-417), so case-table row 3 depends on the scan returning hidden rows. The code does return them (see Verified clean), but R1's hidden row is removed by the step-2 delete either way, and R8e runs on a double. A store change that adds an availability default would break row 3 without failing any pin.
- EVIDENCE: design :150, :186, :245, :259; qdrant/chunkstore_search.go:196-235.
- SCOPE: R1 or R8e. Seed a hidden compiled row that is written after step 2 (for example through the bump-2 seam against the real `ChunkStore`), and assert that the final pass removes it.
- STATUS: VERIFIED

## Verified clean (checked, no finding)
- Case-table rows 1-4 hold within one row lifetime. `claimWikiDirty` claims under FOR UPDATE SKIP LOCKED and writes the claim at the revision it read. On SQLite the claim's UPDATE matches no row if a bump landed in between, and the worker is then refused. `replaceDirtyWikiProducts` takes the row lock with a no-op UPDATE and compares under it. A refused worker returns nil, so `processWikiDirty`'s delete matches no row and the row stays `running` until its lease ends (kc/wiki_dirty.go:185-251, wiring:420-452).
- The final pass sees hidden rows (read, not only grepped): the `ChunkStore.Search` scope is `datasetFilter(req.Filter, ds)` alone (chunkstore_search.go:196-235, chunkstore_filter.go:23-33), with no availability clause, and the bounded `DocEngine` documents that it has none (docengine.go:380-384). The staging rows that a worker between the bumps writes with `available_int=0` are therefore removed by the final pass. No pin covers this (F12). A missing collection is skipped, not an error (:228-229).
- No SQL deadlock: `clearParseResults` holds no transaction at either bump (document_parse.go:441-532). The only SQL lock the bump waits on is the dirty-row lock.
- A retry after FINAL-BUMP-FAILED repeats bump 1, the first pass, bump 2 and the final pass, and restores the postcondition (F1 excepted).
- Q2 exits: with bullets 1-3, every `revertStatusToggle` exit is covered: `res.Error` publishes the new status; `RowsAffected == 0` publishes nothing; nil engine passes nil variants, so no event is sent and nothing was compiled; the restores publish the previous status whether or not they failed. The publish context is derived from the original ctx and not from the 30 s restore context.
- Q3: the guard's lookup request has the same shape as the store scan the toggle already sends (`loadAvailabilityToggleChunkIDs`: same `doc_id` filter, same index and dataset) and the one `clearParseResults` already sends for fork-profile documents. A missing collection or the bounded engine therefore fails the lookup only where the toggle's own store write fails today. The guard adds no failure for a document that toggles successfully on base.
- `.serena/project.yml` md5 is 26876eb1f0c84ef9a0595b7e492d5eee before and after; Serena was not activated. The directory is untracked, so a copy was kept in the scratchpad instead of relying on `git checkout`.

## Per-question verdict
- Q1: FAILS, narrowly. Case-table rows 1-5 hold within one dirty-row lifetime, no SQL deadlock exists, and a retry restores the postcondition. Revision reuse across a recreated row (F1) still lets a stalled worker write after the final pass. The unverified source sweep (F3) and the missing bump deadline (F4) are caveats.
- Q2: HOLDS WITH CAVEAT. Every exit that must publish is reached, the publish context is fresh, and `RowsAffected == 0` stays silent. The publish it reaches can still carry too few variants to undo a transient retraction (F11).
- Q3: HOLDS. The guard reaches only `BatchUpdateDocumentStatus` (handler document.go:573, route router.go:391) and `updateDocumentStatusOnly` (`UpdateDatasetDocument` document_dataset_update.go:524, handler document.go:1899; `UpdateForkDocument` fork_document_update.go:210, handler document.go:1825). No method values and no other callers.
- Q4: FAILS. R8g is not buildable as written (F2). R8d and R8e are NEW and buildable in `package document` with the specified bump seam; R8e also needs an engine double that stores rows, which does not exist in docsvc tests yet. S10c, S10d, S10f and S11 can use the existing failure-injection harness (`visionRecorder{fail, onRequest}`, document_vision_status_test.go:386-395, which already drives a failing SQL restore). Codex judged them buildable and RED on base; the verifier did not check how a docsvc test reads the enqueued events. S10e is NEW, not RED (F10). S10, S11, S10g and R8b need assertion fixes (F7, F8, F9). No pin decides that the scan returns hidden rows on the real store (F12).

## Impact checked
| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| claimWikiDirty | codegraph callers + grep | runWikiDirtyWorker (wiki_dirty.go:165); restore_lease_test.go:236,245 |
| replaceDirtyWikiProducts | codegraph callers + grep | compileDirtyWikiDocument (wiring:212,223,235,273); reconcile tests |
| processWikiDirty | codegraph callers | runWikiDirtyWorker (wiki_dirty.go:173); wiki_dirty_test.go:92,187; compiler callback via SetWikiDirtyCompiler (wiring:87) |
| clearParseResults | codegraph callers + grep | StartParseDocuments (document_parse.go:181); clearDocumentParseResults (:396), whose only production caller is Ingest Delete (document_ingest.go:303) |
| revertStatusToggle | codegraph callers + grep | BatchUpdateDocumentStatus :134,:144,:165; updateDocumentStatusOnly document_parse.go:1092,:1099 |
| publishKnowledgeCompileStatusChange | codegraph callers | document_dataset_update.go:177; document_parse.go:1106 |
| documentKnowledgeCompileTypes | codegraph callers | publishKnowledgeCompileStatusChange; clearParseResults :510; deleteDocumentFull document_crud.go:402; RemoveDocumentKeepFile :454; 2 tests |
| BatchUpdateDocumentStatus | codegraph callers + grep (method value) | handler document.go:573 through the interface; router.go:391 method value |
| updateDocumentStatusOnly | codegraph callers + grep | UpdateDatasetDocument (:524), UpdateForkDocument (fork_document_update.go:210, `leased` ctx); tests |

Codegraph was initialized and answered every query. Serena was not used.
