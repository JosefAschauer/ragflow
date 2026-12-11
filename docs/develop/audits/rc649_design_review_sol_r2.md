# RC-649 fix design review, sol r2 (2026-12-11, final round)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.177.1, read-only sandbox, prompt passed inline. Tree untouched by Codex: `git status --short` afterwards shows only the pre-existing `AGENTS.md`, `.codegraph/`, `.serena/` (`project.yml` mtime 2026-10-29, md5 `26876eb1…`) and `docs/develop/audits/rc644_acceptance_20261211/`, created 11:09:06, after Codex's output closed at 11:05:16, so not Codex's.
Scope: the r1 fold table (`rc649_fix_design_20261211.md:12-29`) and the sections it names as changed, at tip `0f2807e2a2` (post-RC-644 base). The r1 "Verified clean" items were not re-reviewed. Nothing was run.
Every finding was re-checked by the invoking reviewer against the cited code. "Lead check" records where that changed a verdict. The invoking reviewer found R2-1 independently before Codex returned; Codex found the same window.

## Impact checked

CodeGraph was initialized. Codex used `codegraph explore/callers/callees/impact`; the invoking reviewer re-ran `callers` for `MarkWikiDocumentDirty`, `markWikiDocumentDirty`, `MarkWikiDocumentDirtyNow`, `markWikiDirty`, `revertStatusToggle`, `DocumentDAO.Update`, plus a literal grep for `WikiDocumentDirty{}` and document `status` writes.

| Symbols | Reach found |
|---|---|
| `markWikiDocumentDirty` (the only revision-changing writer), `MarkWikiDocumentDirty`, `MarkWikiDocumentDirtyNow`, `markWikiDirty`, `markDocumentWikiDirty` | live source: `ChunkService.markWikiDirty` ← `SwitchChunks` (`chunk.go:1427`), `UpdateChunk` (`:1740`), `RemoveChunks` (`:1875`), `AddChunk` (`:2275`). `markDocumentWikiDirty` has no caller; `MarkWikiDocumentDirtyNow` a test caller only |
| other `wiki_document_dirty` writers | `claimWikiDirty` (`wiki_dirty.go:203`), `processWikiDirty` delete/reset (`:235-251`), `replaceDirtyWikiProducts` same-value lock update (`knowledge_compiler_wiring.go:425-426`), user delete (`user_delete.go:1191`, `:1194`, `:1313`) |
| `document.status` writers (sweep: `internal/service/document/*.go`, `internal/dao/document.go`, every `Model(&entity.Document{})…Updates` site in `internal/` opened: ingestion task reset, chunk counters, document CRUD, parse reset, sync, fork update, enrichment stamp; none writes `status`; create sets it at `document_upload.go:630`. Raw SQL and other processes not swept) | batch toggle (`document_dataset_update.go:125`), single toggle (`document_parse.go:1085`, reached from `UpdateDatasetDocument` `:524` and `UpdateForkDocument` `fork_document_update.go:210`), `revertStatusToggle` (`document_dataset_update.go:219-221`; sites `:134`, `:144`, `:165`, `document_parse.go:1092`, `:1099`). `DocumentDAO.Update` (whole-row `Save`) has no caller. Vendored Python writers exist (`document_api_service.py:315`, `document_api.py:2248`) on vendored API paths; the lab keeps Go as the mutation applier, so no live lab path was found |
| scheduler: `Claim`, `TryClaim`, `claimRow`, `findClaimableID`, `reclaimOne`, `requeueInflight`, `appendQueueEntries`, `Ack`, `SetError`, `TouchClaim`, `UpdateProgress`, `CancelInflight`, restore-lease trio, `WithDatasetLock` | as in r1; `claimRow` and `WithDatasetLock` both take the dataset row `FOR UPDATE` (`scheduler.go:315-331`, `:340-341`) |
| consumer: `processBatch`, `processClaim`, `tryClaimAndProcess`, `withWriteLock`, `commitWikiContributions`, artifact flush | `withWriteLock` reads the token inside the lock (`consumer.go:353-359`); `tryClaimAndProcess` is unexported (`:210`) |
| artifact recorder setters (D5) | invoking reviewer's repo-wide grep (excluding `vision_sidecar/`): `SetArtifactVersionRecorder`, `SetArtifactRemovalRecorder`, `SetArtifactRegenVersionRecorder`, `SetArtifactHeadVersion` appear only at their definitions; no installer in this tree |
| `runTask`, `completeOrSettle`, `publishPendingCompileEvent`, stagers/clearers; `MigrateForkSteps`, `ForkStepsReady` | single publish site `ingestion_service.go:1116`; `publishPendingCompileEvent` returns when no event is staged (`:1664-1675`) |

CodeGraph has no base definition for `deleteDocumentCompiledChunks`, `ReleaseClaim`, `classifyExit`, `ErrAckIncomplete` (expected: new symbols).
Not done: Serena `find_referencing_symbols` (not activated, `.serena/project.yml` rewrite risk); enterprise implementers (not in the tree).

## Findings

### R2-1. A9 fences only dirty compiles that claimed before the bump; one claimed during the cleanup still writes stale staging rows after the verify pass
- UNIT: U1 step 0 (A9, OQ12)
- VERDICT: MAJOR (Codex: MAJOR; lead check agrees, found independently)
- REASON: The bump runs once, before the scan. A pending dirty row whose debounce expires during the cleanup (or a running row whose lease expires) is claimed at the bumped revision: `claimWikiDirty` has no parse-state condition. That worker loads the old source chunks (source deletion is the last cleanup step), compiles, and its product write passes the revision check because it holds the new revision. Its staging rows land after the verify pass and its `doc_completed` is published. This is the F2 race moved by one step. The postcondition wording at design `:52` ("no dirty compile begun before the cleanup") is literally true, but the residuals (`:198-201`) and C2 (`:659`) name only a chunk edit during the cleanup and "a partial new parse", not this old-snapshot case.
  Second interleaving (Codex): a worker commits its products and releases the dirty lock, the cleanup bumps and publishes `doc_deleted` first (publish-first), then the worker publishes `doc_completed`. If the consumer takes both before the physical delete, the completion wins (`consumer.go:620-668`) and merges products that the cleanup then deletes. D15 (`:650`) already lists this as open. Effect: SUSPECTED transient until the re-parse's own `doc_completed` replaces the contribution; not read to the end.
- EVIDENCE: `internal/ingestion/knowledge_compile/wiki_dirty.go:185-208` (claim on `run_after <= now AND (pending OR expired running)`, at the row's current revision); `internal/ingestion/task/knowledge_compiler_wiring.go:231` (sources loaded after the claim, before the compile), `:425-447` (write accepted when `dirty.Revision == request.Revision`), `:452` (publish after the transaction); design `:118-124`, `:131`, `:198-201`, `:216-218`, `:659`.
- SCOPE: §2.1 step 0, its order (step 3), its residuals, C2, R8/R8b, and §3 OQ12 (its reason for (a), that the bump makes `ROWS-REMAIN` truthful, does not hold as written). The property the fold must reach: the barrier holds until the source chunks are gone, and a compiled-row scan and verify runs after the last bump. Note that the verify pass sits inside the compiled-row delete (design `:125-131`), before the image and source deletes, so "a second bump before the verify pass" has the same hole: a worker claimed after it still loads the old sources. One shape that holds: bump → publish → delete compiled → delete images → delete sources → bump → compiled-row scan, delete and verify. A worker that claimed between the bumps is then refused at its write, or its earlier write is caught by the final scan; one that claims after the second bump finds no old sources. Alternatively name the window in the residuals and C2 and restate U1's output. Add an R8 cell: claim after the first bump, release the worker after the verify pass. D15 stays open or gets a pin. This fold will not be reviewed again (round cap).
- VERIFIED (code paths). SUSPECTED: the merged-product effect of the second interleaving.

### R2-2. U5's corrective event is lost in the failure that triggers it
- UNIT: U5 (A10, C5)
- VERDICT: MAJOR (Codex: MAJOR, for the context reason only; lead check adds the correlated case below and keeps MAJOR)
- REASON: (a) Correlated store failure. The reverts at `document_dataset_update.go:144` and `document_parse.go:1092` fire because a text-store write failed. The corrective publish goes through `publishKnowledgeCompileStatusChange`, which first resolves variants with `documentKnowledgeCompileTypes` → `engine.VisitChunkGroups` on the same `s.docEngine`, and on an error logs and returns with no event. While the store is still failing, the corrective event is therefore not published, and F8's sequence ends as before the fold: status 1, products retracted, nothing queued to repair it when the store recovers. Today the event type gets this case right independent of the store, so in this failure class U5 still regresses it. The design's residual "a publish that is skipped because the variant lookup failed" (`:476`) names the mechanism generically but not that it is correlated with the revert's own trigger. (b) Context. `revertStatusToggle` runs on one `WithTimeout(WithoutCancel(ctx), 30s)` context; the design does not say which context the corrective publish uses. After a restore that failed by deadline, or store restores that used the budget, the lookup fails on the expired context. S10's engine double fails only the availability write, so it cannot see either case.
- EVIDENCE: `document_dataset_update.go:142-145`, `:215-226` (single bounded context, error branch), `:239-254` (store restores on it); `document_parse.go:1089-1093`; `knowledge_compile_status.go:37-43` (lookup error → Warn, return), `:59-74` (lookup reads `s.docEngine`); design `:448-452`, `:459`, `:476`, `:494`, `:662`.
- SCOPE: §2.5 corrective-event bullet and S10. Resolve the document's variants before the toggle's first store write and pass them to the corrective publish (so the publish needs only the scheduler), on a fresh detached bounded context. Add S10 cells: store still failing at revert time; restore error; expired revert context. Reword C5 and the Q2 claim accordingly.
- VERIFIED.

### R2-3. Shutdown that begins while `Ack` runs is still charged
- UNIT: U3 item 6
- VERDICT: MINOR (Codex: MAJOR; lead check: window is the length of one `Ack` transaction; the design's own reasoning at `:315` covers a shutdown that began before the select exit, not one that begins during `Ack`)
- REASON: Item 6's rule is evaluated "when `processClaim` leaves its `select`"; `Ack(ctx)` runs after the select (`consumer.go:312`). A cancellation that arrives during `Ack` makes it fail. The table's "failed `Ack`, context alive" qualifier implies a context check at that exit, but the rule text, `classifyExit`'s inputs (no `Ack` error) and T16b/T16c do not state or pin it, so an implementation of the rule as written charges the attempt and writes `SetError` with no `ReleaseClaim`. Pin gap plus wording.
- EVIDENCE: design `:310-327`, `:383-385`; `consumer.go:269-287` (select), `:312-319` (`Ack(ctx, …)` and its failure exit, read); `scheduler.go:420-428` (Ack transaction on the supplied context).
- SCOPE: §2.3 item 6: re-check `ctx.Err()` at the failed-`Ack` exit (or classify on the `Ack` error); one deterministic pin with a fake whose `Ack` cancels the context and fails.
- VERIFIED.

### R2-4. K5 does not kill "token read before the lock", one of the two mutants it names
- UNIT: U4 K5
- VERDICT: MINOR (Codex: MAJOR; lead check: `withWriteLock` already reads the token inside the lock, so the mutant is unlikely in practice; the pin's claim is still overstated)
- REASON: Cell a (takeover before the commit starts) and cell b (claim during a commit already under the lock) both pass an implementation that checks the token and then takes the lock, because neither places a takeover between the check and the lock. K5 does kill "no fence" (cell a) and "a lock the claim does not take" (cell b). Cell a depends on its hold point, which K5 does not fix. If worker 1 is held before an already-fenced write (strip, structure, nav, `WriteMerged`, `ProjectWikiGraph`), base already returns `errClaimSuperseded` from that write, so cell a passes on base and without the new fence (not RED). A gate inside the contribution store sits under the lock on fixed code, so worker 2 cannot take over there. Cell a therefore needs a hold point between the last fenced write and the commit (K1's delay overlay at `:431`), not the store gate. K5 also leaves unstated how the consumer reaches the commit site (which batch, which writer, nav service; the delete-only path needs the F1 nav wiring).
- EVIDENCE: design `:429-437`; `consumer.go:353-359`; `scheduler.go:315-331`, `:338-359`.
- SCOPE: §2.4 K5: put cell a's hold point after the last fenced write and before the commit; either drop the "token read outside the lock" mutant from the table, or add a cell with a hook between token read and lock acquisition; name the batch shape; assert worker 2's token committed before worker 1 is released.
- VERIFIED.

### R2-5. P0 harness: the store named is not a `DocEngine`, and the external-package fallback cannot reach `tryClaimAndProcess`
- UNIT: U0 (F1 fold, D8)
- VERDICT: MINOR (Codex: MAJOR; lead check: the existing integration constructor gives the needed engine, so this is a wording fix)
- REASON: `WithStorage` takes `engine.DocEngine`; `qdrant.ChunkStore` is the bare store. The working route is `engine.NewQdrantEngineForIntegration` (router over the upstream store) plus `engine.InstallForIntegration` for the process engine the nav service reads. If the nlp import forces an external test package, the unexported `tryClaimAndProcess` is out of reach unless an in-package export shim is added.
- EVIDENCE: `kc/service.go:85-93`; `internal/engine/qdrant/chunkstore.go:28-37`; `internal/engine/qdrant_integration.go:27-52` (`//go:build integration`); `consumer.go:210`; design `:87-91`, `:643`.
- SCOPE: §2.0 harness bullets and D8.
- VERIFIED.

### R2-6. A2: the log window does not prove a committed, unacked claim, and one completion ordering is missing
- UNIT: U2/U3 acceptance A2
- VERDICT: MINOR (Codex: MAJOR; lead check: both effects produce a false fail, not a false pass, because criteria (i) and (iii) would expose a run that did not interrupt a committed claim)
- REASON: "claimed dataset batch" is logged inside the claim transaction before commit; "acked dataset batch" after the Ack commit. Killing between the lines can, in principle, hit before the claim commit or after the Ack commit (microsecond slivers). Separately, the restarted ingestor in step (3) also parses d1; if that parse publishes before the kill, the restart batch is `en(d2), del(d1), comp(d1), dis(d3)`, an order criterion (i) and its timing note do not allow.
- EVIDENCE: `scheduler.go:387-397` (claim log before `Claim`'s commit at `:405-416`), `:466-479` (ack log after commit); design `:587`.
- SCOPE: §4 A2: confirm the interruption by `claim_token` and inflight rows in MySQL after the kill, and add the third ordering to the pass criterion.
- VERIFIED.

### R2-7. G1 and G2 are green on base as written: the unstamped fixtures stage no compile event
- UNIT: U6
- VERDICT: MINOR (Codex: MAJOR; lead check: G4 gives U6 a real red pin; the gate sits at the single shared site)
- REASON: `TestRunTask_PipelineSucceedsConcurrentStopSettlesStopped` and `TestRunTask_SuccessfulCompletion` set `runDocumentTask` to a stand-in that stages nothing; `publishPendingCompileEvent` returns when no event is staged. G1's added assertion therefore passes with an unconditional publish (GUARD, not RED), and G2 cannot see "one `doc_completed`".
- EVIDENCE: `internal/ingestion/service/run_task_test.go:221-241`, `:268-281`; `ingestion_service.go:1664-1675`; design `:505-506`.
- SCOPE: §2.6 G1/G2: stage the event in the fixture and install a recording publisher.
- VERIFIED.

### R2-8. Base-column misclassifications (Q4)
- UNIT: U1, U2, U3, U4 pin tables
- VERDICT: MINOR
- REASON / EVIDENCE:
  - R8 (`:216`) is RED but needs the new bump helper. Driven through a raw `UPDATE` instead, base already refuses the stale write (`knowledge_compiler_wiring.go:440-442`), so it is GUARD. Either way not RED.
  - O13 (`:286`) is RED but asserts the new `ErrAckIncomplete` → NEW (or assert "an error and the rollback" for the RED half, the sentinel separately). O14 inherits.
  - G1 (`:505`) → GUARD as written (R2-7).
  - T7 (`:374`): `SetError; expire; claim` with an empty backlog: base `claimRow` returns not acquired at `scheduler.go:358-360`, before it would clear the error at `:383`, so `e1` is kept on base. Needs a backlog entry so the base claim is acquired.
  - O9 (`:282`): empty backlog; on base the takeover goes through `reclaimOne`, not the hold point between candidate read and row lock; the base fixture needs its own hold point.
  - K1/K2: the "folded batch" wording cannot hold on base; the RED assertion must be the commit result only.
  - R2 (`:209`): state the seeded compiled row's `available_int` (the base `available_int: 0` delete already removes a hidden row).
- SCOPE: the Base cells and fixtures named.
- VERIFIED (R8, O13, G1, T7 read; O9, K1/K2, R2 from the design text).

### R2-9. Two-service pins carry the one-service tier
- UNIT: U0 P0, U5 S8
- VERDICT: MINOR
- REASON: P0 and S8 need real MySQL and real Qdrant; AGENTS.md defines `integration` as "a real service … single component" and `e2e` as a full pipeline. The existing integration constructor takes a MySQL handle (`qdrant_integration.go:27`), so MySQL-plus-Qdrant integration tests may already be the house practice (not checked); the finding is then only to record that choice.
- EVIDENCE: design `:87-91`, `:492`; `AGENTS.md:107-113` (read).
- SCOPE: tier assignment only (or record why `integration` is kept).
- VERIFIED.

## Per-question answers

**Q1. Folds F1-F10**

| Finding | Verdict | Evidence |
|---|---|---|
| F1 | CLOSED in substance | P0b base-only, P0c green requires Ack, empty queues, `completed`, identical ids (`:107-108`). Harness wording fix in R2-5 |
| F2 | PARTIAL | dirty writer listed, revision writers complete; the barrier misses a claim after the bump (R2-1) |
| F3 | CLOSED | C3 + R9 |
| F4 | CLOSED | U8 ahead of U1 (`:65`, `:73`), N1a-c |
| F5 | CLOSED | head-prefix invariant, T25, `ErrAckIncomplete` rollback; O13 Base cell wrong (R2-8) |
| F6 | PARTIAL | select-arm races and detached release covered; cancel during `Ack` not (R2-3) |
| F7 | PARTIAL | U2→U4, U3→U4 declared; D5 closed by reading (no recorder installer in the tree: grep above); K5 real but cell a's hold point is unfixed and it overclaims one mutant (R2-4) |
| F8 | PARTIAL | corrective event, S9, S10, S10b added; the corrective event is lost while the store failure that triggered the revert persists, and its context is unspecified (R2-2) |
| F9 | PARTIAL | A5/A5b and G4 fixed; A2 has a third ordering and an unconfirmed interruption (R2-6); G1/G2 fixtures stage nothing (R2-7) |
| F10 | CLOSED | change-log entry in U3 item 8 and the file list |

**Q2. A9 / A10 soundness and writer lists.** Writer lists: the design's `wiki_document_dirty.revision` table (`:187-196`) matches CodeGraph and the literal grep (no missing writer). Its `document.status` table (`:465-472`) matches every site in the sweep described under Impact checked; raw SQL and out-of-tree processes were not swept (the design's D13 stays). Soundness: A9 is not sound as a barrier (R2-1). A10 is not sound in the failure class that triggers it (R2-2): the corrective event depends on the failing store for its variant lookup.

**Q3. K5.** Real MySQL, and cell b is a real exclusion pin: it fails without a lock that `claimRow` also takes. Cell a is a real takeover pin only if worker 1 is held between the last fenced write and the commit; held earlier, an existing fenced write refuses it and cell a passes on base and without the new fence. K5 does not kill a token check placed before the lock (R2-4), and its harness path to the commit site is unspecified.

**Q4. RED pins on base.** Misclassified: R8 (NEW or GUARD), O13 (NEW), G1 (GUARD as written), T7 (green on base as written). Need a tighter base fixture: O9, K1/K2, R2. The remaining RED cells (P0a-c, R1, R3, R3b, R6, O1, O3-O7, O10-O12, T15, T22, S1, S2, S5/S9 disabled cells, S6, S8, S10, G4, N1a, N1b) can fail on base through existing symbols (Codex enumeration; spot-checked: P0c, R3, S10, G4).

## Verdict

Codex: REVISE. After lead check: **REVISE, narrow**: two mechanism changes, U1 step 0 (R2-1) and U5's corrective event (R2-2). Every other unit is APPROVE WITH NOTES. Three facts lead:
1. U1 is gated on R2-1 and U5 on R2-2: neither is implemented until its fold lands (R2-1: barrier past the source delete, or the window named and U1's output restated; R2-2: variants resolved before the store write, publish on its own context).
2. R2-1 and R2-2 are design-introduced regressions, not pre-existing defects: U1 removes the consumer sweep that could clean up a late dirty write, and U5 replaces event-type classification that is right today in the store-failure case.
3. Their folds will not be reviewed again (round cap). The lead verifies them against this file, or the operator authorises a third round.
Everything else (R2-3 to R2-9) is pin, fixture or wording, binding on the implementing unit. U0 and U8 depend on no r2 finding and can start.

## Remaining risk

- Design-introduced, if R2-1 is not folded: a dirty compile claimed during the cleanup inserts old-snapshot staging rows after the verify pass, and no later sweep removes them.
- Design-introduced, if R2-2 is not folded: a toggle that fails on a persistently failing store leaves status 1 with products retracted.
- Design-introduced, minor: a cancel during `Ack` charges an attempt (R2-3).
- Verification gaps (not behaviour): P0 harness wording, K5 hold point and mutant claim, A2 ordering, G1/G2 fixtures, Base cells.
- Pre-existing, register: C1 (document-delete dirty race), C3 (legacy-only retraction), U7's best-effort publishes. Nothing was run; every Base cell remains derived from reading (D1).
