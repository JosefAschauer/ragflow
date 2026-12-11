# RC-649 U1 diff review r1 (35a4b9dc77..c2a8051ebd, branch rc649/build)

Reviewer: codex gpt-6.2-sol (profile: default). Every finding was re-checked against the code by the reviewing agent. Codex's verdict was BLOCK, on F1; after tracing F1's consumer path, the verdict below is also BLOCK.
Tier: regular. Codex ran read-only; `git status --short` afterwards showed only the pre-existing untracked `.codegraph/` and `.serena/`.

## Impact checked

Tool: `codegraph callers` in /home/jo/rf/ragflow_go-rc649. Codex ran callers, impact and node for all seven symbols. My codegraph output was cut at 12 lines per symbol, so the production callers below come from codegraph plus grep and reads of the call sites.
- `clearParseResults` <- `StartParseDocuments` (document_parse.go:181, re-parse), `clearDocumentParseResults` (:396, delete-only Ingest), tests (R1, R8b, N1b, R8d family).
- `deleteDocumentCompiledChunks` <- `clearParseResults` only (document_parse.go:530, :549).
- `BumpWikiDocumentDirtyRevision` <- `bumpWikiDirtyRevision` package var (document_parse.go:562), tests R8, R8g. No other production writer.
- `replaceDirtyWikiProducts` <- `compileDirtyWikiDocument` only (4 calls, knowledge_compiler_wiring.go), plus tests. `WikiDirtyRequest{` literal: one production builder (`processWikiDirty`, wiki_dirty.go:244-256, sets `Owner: owner`) and two test files (reconcile, vectorless), both updated with `Owner: "worker"` and a running row.
- `processWikiDirty` <- `runWikiDirtyWorker` <- service.go:164 with `s.holder` = `generateHolder()` (8 random bytes, unique per process), tests.
- `processBatch` <- consumer claim path; tests incl. R6, nav lifecycle, failfast.
- `DeleteDocLevelForDocs`: absent from the head index and from all non-doc Go files (grep at c2a8051ebd). Interface method, implementation, fakeWriter method and failfast case removed. No in-tree `ee` reference. The downstream enterprise tree was not readable (X14 stays a by-contract item).
- doc_deleted publishers (grep `PublishDeleted(`): document_parse.go:575 (re-parse), document_crud.go:655 (document delete), user_delete.go:301 (nil variants, never enqueued). No other `EventTypeDeleted` producer.
- `wiki_document_dirty` writers (grep): mark (wiki_dirty.go:102-158), bump (:169), claim (:210-238), processWikiDirty delete/reset (:263-279), product-write no-op lock (wiring:425), user delete (user_delete.go:1191/1194/1313). Document delete (`document_crud.go`) does not touch it (see F1).

## Findings

### F1 MAJOR, regression (widens pre-existing C1). Document delete loses the consumer sweep but never fences the dirty Wiki writer.
- UNIT: U1 a0 (consumer `DeleteDocLevelForDocs` removal), document-delete publisher.
- VERDICT: FAIL (design premise gap).
- REASON: The design's writer table marks document delete "unchanged: deletes the rows itself" (§2.1, "Writers the invariant reaches (1)"). That holds only against writers that finished before its `{doc_id}` sweep. A dirty compile that loaded the document and sources before the delete (`compileDirtyWikiDocument` reads the document once, wiring:204, and never re-reads it) can commit its staging rows after `deleteDocEngineData`'s sweep (document_crud.go:621). Its product write passes the owner, state and revision check, because document delete neither bumps nor deletes the dirty row. On base, the consumer's `DeleteDocLevelForDocs` on the later doc_deleted removed rows that landed before the retraction ran. Now nothing does. The doc's hidden `wiki_page`/`wiki_section` rows stay with `doc_id` = a deleted document, and the worker also publishes a `doc_completed` for it.
- EVIDENCE: document_crud.go:614-656 (sweep, then publish; no dirty-row interaction); grep shows no `WikiDocumentDirty` in document_crud.go; wiring:420-456 (check, then write, then publish); wiring:204 (single document load); consumer.go:744-790 (retraction now strip, structure and nav only).
- Impact (VERIFIED by reading the consumer path): the worker publishes `doc_completed` after its commit (wiring:456). If the consumer claims the delete's `doc_deleted` alone first, the later `doc_completed` wins its own batch as a re-ingest (consumer.go:660-667, tombstone cleared). `prepareWikiContributionDiff` then loads that document's products through `LoadDocProductsByDocs` (wiki_contribution.go:366; reader.go:282-324, filter `{doc_id: batch, exists: compile_kwd}` at reader.go:342). That load has no live-document filter (`enabledDocumentIDs` is used only at reader.go:455 and writer.go:1838). The deleted document's stale Wiki pages are merged into the dataset-level products. On base, the batch-1 sweep had removed them, so batch 2 loaded nothing. The same-batch case (completed last) merges on base too and is pre-existing.
- SCOPE: `deleteDocEngineData` (or its caller), and design §2.1's writer table and X14. One fix applies the re-parse pattern: bump (or delete the dirty row) before the sweep, then bump again and run a final compiled pass. Another option is to delete the dirty row before the sweep: `replaceDirtyWikiProducts` returns nil on ErrRecordNotFound, and a recreated row is pending, which the owner and state check refuses. A mark racing the delete can still recreate a claimable row, though, so this option needs the same final-pass reasoning. The alternative to a fix is to register it as C1 widened by a0 and have the operator accept it.

### F2 MINOR, regression (comment). Stale retraction comment contradicts the new contract.
- UNIT: U1 a0, consumer.
- VERDICT: FAIL (doc).
- REASON: consumer.go:733 still says "deleted docs also lose their document-level compiled products". The next paragraph (:735-739) says the consumer never deletes by doc_id. AGENTS.md: no stale comments.
- EVIDENCE: internal/ingestion/knowledge_compile/consumer.go:730-739.
- SCOPE: delete line 733, and reword 734 if needed.

### F3 MINOR, regression (comment and test shape). The "navigation rows stay" wording and R8d's nav fixture encode the false premise.
- UNIT: U1 a0, docsvc helper and R8d.
- VERDICT: FAIL (doc/test fidelity). The code does not rely on nav rows surviving.
- REASON: `deleteDocumentCompiledChunks`' comment (wiki_refresh.go:241-245) says "navigation rows stay". Production nav rows are `available_int: 0` and step 2 (wiki_refresh.go:257-261) removes them, on base as well. R8d's `rc649Nav()` (rc649_cleanup_test.go:287-289) uses `available_int: 1`, a shape production does not write, and asserts it is the only row left (:330-332). The MD14 mutant (no nav skip) is killed only by this fabricated shape. For production-shaped rows the nav skip is inert. R1 logs the nav row instead of asserting it (rc649_cleanup_qdrant_integration_test.go:153), and its comment (:82-83) says "expected fate is open". The design rewording will say no row is left.
- Nav reliance: the consumer's `RemoveDoc` (datasetnav.go:1850-1876) handles both a present and an absent nav_doc row (`deleteNavDoc`, then `findClusterContainingDoc`). With publish-first the consumer can see either. Nothing in the code depends on the nav row surviving re-parse.
- SCOPE: the comment wording; R8d's nav row to `available_int: 0` (asserting it is gone) or a comment that it is a defensive shape. R1: assert no doc-1 row is left once the design is reworded.

### F4 MINOR, new test weakness. R6 evidences the strip by its search, not by the rewritten `source_doc_ids`.
- UNIT: U1 R6.
- VERDICT: WEAK PIN (not vacuous: red on base through the doc_id delete, and MD16 kills it).
- REASON: R6 asserts no delete with a `doc_id` condition, a search with `source_doc_ids=[d1]`, a structure search and a nav RemoveDoc call (rc649_retraction_test.go:39-56). It does not check that merged-1's `source_doc_ids` became `[d2]`. P0c covers fresh-row preservation on a real engine.
- SCOPE: R6 only (assert the recorded update or the remaining rows of the store double).

### F5 NIT, new test. R8b's held row would also be removed by step 2.
- UNIT: U1 R8b.
- VERDICT: WEAK ATTRIBUTION (the pin still bites).
- EVIDENCE: rc649_bump_lock_mysql_integration_test.go:64, :83-85; wiki_refresh.go:257-261; sweep.out MD05/MD18 rows.
- REASON: `c-held` is inserted with `available_int: 0` (rc649_bump_lock_mysql_integration_test.go:64), so the `available_int: 0` delete removes it even without a compiled pass. The test's "removed by a compiled pass" wording (:21-22, :84) over-claims. Its designated mutant (bump 1 removed, MD18) and MD05 do kill it, and production dirty-compile rows are hidden, so the fixture is realistic.
- SCOPE: comment wording, or a visible second row if the attribution matters.

### F6 NIT, pre-existing pattern (Q6). The claim takeover's fold Warn is logged inside claimRow's transaction.
- UNIT: U2 r1 fold (F1 log).
- VERDICT: ACCEPTABLE.
- EVIDENCE: scheduler.go:386-391, :430; restore_lease.go:141-145; scheduler.go:654-658.
- REASON: scheduler.go:386-391 logs "reclaimed expired inflight lease" before the backlog read, append, delete and `tx.Save` (:392-427). If any of those fails, the transaction rolls back and the log line is false, and a retry logs it again. Base already logs "claimed dataset batch" inside the same transaction (base scheduler.go:421; head :430), so this follows the existing convention. Cancel (scheduler.go:655) and Restore (restore_lease.go:142) log after commit.
- SCOPE: optional. Return `folded` from claimRow and log after the commit in Claim and TryClaim, or leave it as is.

### F7 NIT, doc. The rebase-notes half of the doc_deleted contract is not written.
- UNIT: U1 a0.
- VERDICT: FAIL (doc, listed deviation).
- EVIDENCE: scheduler.go:110-111; design §2.1 writer table.
- REASON: the design (§2.1, writer table row "enterprise publishers") asks for the contract in the `Publisher` comment and in the rebase notes. Only the comment is there (scheduler.go:110-111). The implementer's report lists this deviation.
- SCOPE: the rebase notes doc.

## Answers to the brief's questions

1. Owner check: yes. Under the no-op-update row lock, wiring:443 compares revision, `State == running` and `ClaimOwner == request.Owner`, and returns nil before `current = true`, so there is no write and no `PublishCompleted`. `Owner` comes from `processWikiDirty`'s `owner` argument (wiki_dirty.go:253-255), not from `row.ClaimOwner`. No production builder lacks Owner (one builder). The owner is unique per process (generateHolder).
2. Bumps: each runs through `bumpDocumentWikiDirty` with `context.WithTimeout(ctx, 15*time.Second)` (document_parse.go:555-568). R8d checks the 14-15 s window and MD13 is killed. Bump 1 (:488) comes after the RUNNING/STOPPING refusal (:455), the fork admission and `beforePurge` (:478), and before `forkGuard.Purge` and any engine call. R8c verifies a failure is refused with no engine call and the task kept. Bump 2 (:546) failure returns before the final pass (R8f). No row means zero rows affected and nil error (R8g). Note: the bumps use the request `ctx`, not `leaseCtx`, and not `WithoutCancel`. A client cancel after the source delete fails bump 2, which is a retryable FINAL-BUMP-FAILED, consistent with the deletes, which also use `ctx`.
   Lock order, per pair:
   - bump vs `claimWikiDirty`: the claim takes the row with FOR UPDATE SKIP LOCKED and updates it in one transaction. The bump waits for it, or the claim skips the row. No cycle.
   - bump vs product write: the product write holds the dirty-row lock, then engine I/O and other-table writes. At its bumps the cleanup holds no MySQL transaction: `lockDocumentParse` is in-process (document_parse.go:151); the fork guard is a renewable lease from `RunLocks`, not a held transaction (forkrun/lease.go:43-49, read); and the bump is a single autocommit UPDATE on the PK (`document_id` is the primary key). The product-write path has no fork fence or lease reference (grep of knowledge_compiler_wiring.go). R8b's dataset has no fork profile, so the fork-guard pairing is verified by reading only. No cycle. A product write longer than 15 s turns bump 1 into DIRTY-BUMP-FAILED (the designed refusal) or bump 2 into FINAL-BUMP-FAILED (retryable).
   - bump vs mark: both are single-row PK locks. No cycle.
   - bump vs `processWikiDirty` delete/reset: these are revision-keyed single statements. After a bump they match zero rows, and the row stays running until its 10-minute lease (designed).
   The MySQL R8b run passed on lab MySQL (log read).
3. Source verify: `deleteDocumentRows` makes 3 delete passes and a 4th scan for verification (`cleanupDeletePasses = 3`, wiki_refresh.go:206-229). `SOURCES-REMAIN` is `errSourceRowsRemain`, and bump 2 is skipped after it (R8i ii). Both compiled passes call the same `deleteDocumentCompiledChunks` helper with verification. ES deletes use `refresh=true`, so verify-after-delete is sound there as well. Not a lab engine; read only.
4. Publish first: `len(variants)==0` only skips the publish and falls through to the deletes (document_parse.go:525-541; R1b, MD03 killed). A second doc_deleted on retry is harmless: retraction is now strip, structure and nav only, all idempotent (R3/R3b). Publish uses `WithoutCancel` plus 15 s.
5. Removal: no dead code or stale symbol is left in Go. Stale comment: F2. Historic audit docs still name the method, which is fine for dated audits. Enterprise: a by-contract item, unverifiable here. Retraction still strips merged products (consumer.go:756), runs the structure ghost cleanup (:767) and removes nav (:775; RemoveDoc handles a present or absent nav_doc). New risk at document delete: F1.
6. The F1 fold log inside the claim transaction is acceptable. It matches base's in-transaction "claimed dataset batch" log, and it is false only when the transaction fails, which logs its own error (F6, NIT).
7. Pins: every new pin appears in at least one FAIL list in /tmp/claude-1000/s/711544628736/scratchpad/final/sweep.out, so each is selected by the run filter and bites. R1, R2 and R8b show `--- PASS` (not SKIP) in the saved MD logs, e.g. MD17_isCompiled_by_compile_kwd.log:30/66/77. The kc N1c and fold-log test diffs were read: N1c now injects a backlog-insert failure through a GORM callback and asserts one attempt, the error, no notify and no rows; the fold-log pin covers claim (Warn), cancel and restore (Info), plus no-fold cases (killed by MA_a1-a5). MD17 is killed only by R8d, which is expected: legacy rows without compile_kwd fall to the source pass, so the end state is the same and R1/R2 cannot see the difference. Weak pins: F4 (R6), F5 (R8b attribution), F3 (R8d nav shape, R1 nav logged only). Existing-test reshaping: `TestClearDocumentParseResultsClearsCountersTasksAndChunks` going from 2 to 3 deletes, with parent-1 now removed by step 2, is fake fidelity. Base also ran step 2 before the source delete, and the old stateless fake hid that. `IncludeUnavailable` is still asserted. `rerunDeleteDocEngine` and `generatedCleanupDocEngine` were made stateful because the rescan-verify needs it. Adding `wiki_document_dirty` to the shared fixtures is required by bump 1. Not weakened beyond the behaviour change.

## Verified clean
- Order matches design step 3 exactly (R8d log; code document_parse.go:484-552).
- `isSourceChunkRow`/`isCompiledChunkRow` together cover every non-nav row; scan includes hidden rows; ids collected before deletes.
- U2 r1 fold: Info logs at cancel/restore after commit; N1c fails on append.

## Tests touched
New: rc649_cleanup_test.go (R8d, R1b, R3/R3b, R5, R8c, R8f, R8i, R9, R7), rc649_cleanup_qdrant_integration_test.go (R1, R2; integration), rc649_bump_lock_mysql_integration_test.go (R8b; integration), rc649_dirty_owner_test.go (R8, R8h), rc649_dirty_bump_test.go (R8g), rc649_retraction_test.go (R6). Modified: document_test.go, rc649_notify_test.go (docsvc + kc), knowledge_compiler_wiki_reconcile_test.go, wiki_products_vectorless_test.go, deps_failfast_test.go, structure_merge_test.go, rc649_order_test.go, rc649_p0_integration_test.go (comment), testutil/helpers.go. Not run by the reviewer.

## Verdict
BLOCK until F1 is fixed, or the operator explicitly accepts it as C1 widened by a0 with a register entry. In the race, a0 lets a deleted document's stale Wiki pages be merged back into dataset-level products, a case base's consumer sweep had covered. Everything else is SHIP WITH FIXES: F2 and F3 are small edits, and F4-F7 are optional. The owner check, both bumps and their deadlines, the source verify, publish-first and the lock order all pass.
