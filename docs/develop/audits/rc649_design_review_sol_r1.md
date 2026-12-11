# RC-649 fix design review, sol r1 (2026-12-11)

Reviewer: codex gpt-6.2-sol (profile: default), Codex app 0.177.1, read-only sandbox. Tree untouched afterwards (`git status`, `.serena/project.yml` md5 unchanged).
Scope: `docs/develop/audits/rc649_fix_design_20261211.md` at `f255edd129` and the code it cites. Binding inputs: enumeration "Corrections 2026-12-11", `rc649_enumeration_review_sol_r1.md`, register RC-649, RC-652..RC-655.
Each Codex finding was re-checked by the invoking reviewer against the cited code. Where the re-check changed a verdict, the line "Lead check" records it. OQ1-OQ11 were not re-decided.

## Impact checked

CodeGraph was initialized. Codex ran `codegraph impact/callers/callees` on the production paths and used Serena references for the `runTask` callback, the `LoadDocProductsByDocs` method value and the artifact-flush closure.

| Units | Symbols and reach |
|---|---|
| U0-U1 | `clearParseResults` ← `StartParseDocuments`, `clearDocumentParseResults` (delete-only `Ingest`); calls `documentKnowledgeCompileTypes`, `deleteDocumentGeneratedChunks`, `deleteDocumentChunkImages`, `deleteSourceChunks`→`loadSourceChunkIDs`, `PublishDeleted`. Other `doc_deleted` publishers: `deleteDocEngineData`, `CleanupUserExternal`. `DeleteDocLevelForDocs`: one production caller (`processBatch`), the fake, one direct test. Checked `IsCompilationRow`, `IsNavigationRow`, `VisitChunkGroups`, both Qdrant search/delete paths. The wiki dirty compiler (`knowledge_compiler_wiring.go`) writes document products independently of the scan. |
| U2 | `Claim`, `TryClaim` → `claimRow`; `TryClaim` → `findClaimableID`, `reclaimOne`. `requeueInflight` ← `reclaimOne`, `CancelInflight`, `BeginRestoreLease`. Queue writers: `appendQueueEntries` (publish, claim), claim's position delete, `Ack`'s pair delete, requeue, queue migration. `RebuildDataset`/`WithDatasetRewriteLock` reach cancel. Status DAO counts both queues. |
| U3 | `KnowledgeCompileDataset` writers: `publishEntry`, `claimRow`, `Ack`, `CancelInflight`, `reclaimOne`, `WithDatasetLock`, `UpdateProgress`, `SetError`, `TouchClaim`, the three restore-lease functions, baseline/queue migration, user-row deletion; fake twins. `processClaim` owns heartbeat, exits, `Ack`, error recording. Readers: claim selection, `claimWikiDirty`, status service and handler, `useTraceQuery`/`useGenerateStatus`. `MigrateForkSteps` ← `Migrate`; `ForkStepsReady` ← `NeedsMigration`. |
| U4-U5 | `withWriteLock` reaches retraction, structure merge, wiki writes, graph projection, nav. `commitWikiContributions`: two call sites, store `Put`/`Delete`. Deferred `withArtifactVersionBatch` path (Serena). Status writers: `BatchUpdateDocumentStatus`, `updateDocumentStatusOnly` (both routes), `revertStatusToggle`. |
| U6-U7 | `executeTaskWithHeartbeat` → `runTask` → `completeTask` → `completeOrSettle`, `publishPendingCompileEvent`. Stagers: normal and fork runs; clearers: `runTask`, `settleMessage`, `failVisionGenerationChanged`. `Consumer.Run` polls independently of notify. |

Not done: downstream enterprise implementers (not in the tree). No pin or reproduction was run.

## Findings

### F1. P0c's green state does not require the batch to succeed
- UNIT: U0 (and the green side of U1)
- VERDICT: MAJOR (Codex: BLOCKER; lead check downgraded, see below)
- REASON: With no nav service wired, the post-fix consumer fails the delete-only batch at `removeNavLocked`. P0c checks only that rows survive, so it passes green while the batch never acks. P0b is also vacuous on fixed code: step 3 now returns `[(del),(comp)]` and step 4 acks it, so step 4's `tryClaimAndProcess` processes nothing.
- EVIDENCE: design §2.0 steps 3-5, P0b/P0c, D8; `consumer.go:785-790` (nav removal after the strip), `consumer.go:1938-1941` (nil nav service → error); `service.go:85-93` (`WithStorage` does not wire nav); `scheduler.go:434-466` (Ack drains the folded batch).
- SCOPE: P0 harness only. Wire the real nav service (or record why it cannot be), and make the green assertion include a successful Ack, empty inflight and backlog, and exact before/after row ids. State in the table that P0b is base-only evidence.
- Lead check: red on base still holds for P0b and P0c, because `DeleteDocLevelForDocs` (`consumer.go:751-753`) runs before the nav step, and the U1 mutant (put the delete back) is still killed by P0c. The defect is a weak green, not an invalid red. Hence MAJOR.
- VERIFIED.

### F2. The compiled-row invariant has a writer the design does not list: the wiki dirty compiler
- UNIT: U1
- VERDICT: MAJOR (Codex: BLOCKER; lead check: race predates the design, effect SUSPECTED)
- REASON: A wiki dirty worker can load the old source chunks before re-parse and insert products from that snapshot after cleanup and its verify pass. Its revision check does not see the re-parse, so stale compiled rows remain. Today a later-processed consumer `doc_deleted` could remove them by accident. After U1 nothing does.
- EVIDENCE: `internal/ingestion/task/knowledge_compiler_wiring.go:204-273` (source load and compile before the transaction), `:425-452` (revision check, insert, `PublishCompleted`), `:526-532` (`InsertChunks`); `document_parse.go:484-532` (no revision bump, no serialization with that writer). Design §2.1 lists only `doc_deleted` publishers.
- SCOPE: U1 writer table. Add the dirty-product writer, choose bump-revision-at-cleanup or a lock, and add a pin with a held worker released after the verify pass. If it is judged pre-existing and out of scope, it needs a register entry, not silence.
- VERIFIED (code paths). SUSPECTED: whether the dirty rows survive the next pipeline compile.

### F3. Legacy type-only products are deleted without a retraction (pre-existing)
- UNIT: U1
- VERDICT: MINOR (Codex: MAJOR; lead check: not introduced by U1)
- REASON: A document whose products are only legacy `type_kwd=wiki_page` rows with empty `compile_kwd`/`compilation_template_kind_kwd` yields no variant. The resolver requires one of those two fields. `PublishDeleted` then drops the event, and merged products are never retracted.
- EVIDENCE: `knowledge_compile_status.go:65-73` (`RequireAnyField: compile_kwd, compilation_template_kind_kwd`); `internal/engine/types/compilation.go:99-107` (type-only rows are compiled rows); `event.go:128` (no variants → no enqueue). R1 seeds the legacy row beside modern rows, so this cell is not covered.
- SCOPE: register entry (pre-existing: today `deleteSourceChunks` already sweeps these rows, per design §2.1). Optionally add a legacy-only R-pin documenting the behaviour.
- VERIFIED.

### F4. Publish-first adds a trigger for ROWS-REMAIN through the notify error (RC-655 / N1)
- UNIT: U1 / U7
- VERDICT: MINOR (Codex: MAJOR; lead check: the resulting state is U1's named, accepted failure state)
- REASON: `publishEntry` returns the NATS error after the append committed. With publish-first, re-parse then returns before any row delete. Meanwhile the poller still claims the committed `doc_deleted` and retracts merged products while every row of the document remains. This happens on a healthy store.
- EVIDENCE: `scheduler.go:291-299`; `document_parse.go:527-531`; consumer polling `consumer.go:178-193`; design §2.1 step 3, §2.7 ("N1 is independent of OQ11").
- SCOPE: move the N1 change (log notify failure, return nil) out of blocked U7 into U1 or ahead of it, with a pin: committed append plus failed notify → re-parse proceeds to the deletes.
- VERIFIED.

### F5. "The head batch is the unacked one" does not hold for membership; the partial-Ack outcome is undefined
- UNIT: U2 / U3
- VERDICT: MINOR (Codex: MAJOR; lead check: consequence is an earlier, recoverable `failed`, and the partial Ack is unreachable after the fold)
- REASON: After the fold, `claimRow` takes a fresh head of up to 32 entries. A short failed batch is therefore refilled with newer events, which join at the dataset's current attempt count (one budget, A3) and can reach `failed` after one execution. O13 has the defensive `Ack` write `pending` but return success, and U3 resets `claim_attempts` and `error_msg` on success, while `processClaim` logs COMPLETED.
- EVIDENCE: `scheduler.go:352-369` (fresh limited head), `:434-479` (pair delete, success return); `consumer.go:312-324`; design §2.2 item 4, §2.3 items 2-3, U3 input in §1.
- SCOPE: state the U3 invariant as "the head prefix", not "the batch". Have O13's incomplete Ack keep the counter and error (or return an error), and pin that.
- VERIFIED.

### F6. Give-back on graceful shutdown is underspecified
- UNIT: U3
- VERDICT: MINOR (Codex: MAJOR; lead check: race window narrow; context issue added)
- REASON: (a) If `ctx.Done()` and `done` are both ready, `select` may take `done`, and the batch error path then charges the attempt (SetError, no `ReleaseClaim`). (b) In the shutdown branch `ctx` is already cancelled, so a `ReleaseClaim(ctx, …)` fails unless it runs on `context.WithoutCancel`. The existing log call there already does that.
- EVIDENCE: `consumer.go:263-311` (select, batch-error path), `:271-278`; design §2.3 item 6, T16.
- SCOPE: U3 item 6. Check `ctx.Err()` before charging a batch error, use `WithoutCancel` for the release, and pin cancel-plus-done.
- VERIFIED (code). Race frequency: SUSPECTED low.

### F7. U4's pins rest on U2/U3, and the fake cannot prove the fence
- UNIT: U4
- VERDICT: MAJOR
- REASON: F1/F2 need U2's fold ("worker 2 claims the folded batch") and F4 needs U3's terminal transition, yet §1 marks U4 independent. The fake scheduler uses separate locks, so a token change can happen while a fenced callback runs, and a consumer+fake pin does not prove the real row-lock fence. The deferred `flushArtifactVersion`/version-batch writes run outside the fence when a recorder is installed (D5 is still open).
- EVIDENCE: design §1 dependency block, §2.4 pins F1-F4; `scheduler.go:866-894`, `:966-980` (fake locks); `consumer.go:598-599`, `:1207-1209`; `wiki_page_version_batch.go:126-176`; `wiki_page_version.go:62-70`.
- SCOPE: §1 dependencies (U2 → U4, U3 → U4 for F4, or rewrite the pins), one real-MySQL takeover pin, and resolve D5 before U4 is approved.
- VERIFIED (locking and call paths). Downstream recorder implementations: not available.

### F8. U5's reconcile creates a new inconsistency when a toggle fails and reverts
- UNIT: U5
- VERDICT: MAJOR
- REASON: A queued `doc_enabled` processed while a later disable request has committed status 0 but not yet failed reads 0 and retracts. The disable then fails, `revertStatusToggle` restores 1 and publishes nothing. Result: status 1, products retracted. Today event-type classification gets this case right, so U5 regresses it. The design lists the case as a "narrow" residual, not as a regression. Also missing from the matrix: a present row with NULL `status` (the column is nullable, default '1'); the dirty compiler treats only an explicit "0" as disabled.
- EVIDENCE: `document_dataset_update.go:125` (status commit), `:131-170` (engine writes, revert on failure), `:177` (publish only on success), `:215-238` (`revertStatusToggle`, no publish); `document_parse.go:1086-1106` (same shape); `internal/entity/document.go:49`; `knowledge_compiler_wiring.go:211`; design §2.5.
- SCOPE: U5. Have `revertStatusToggle` publish a corrective event when it actually reverts (RowsAffected > 0), or record the regression for the operator. Add a NULL-status cell (S9) and a revert-interleaving pin.
- VERIFIED.

### F9. Acceptance scenarios A2 and A5 cannot isolate what they claim; G3 has no STOPPED cell
- UNIT: U2 / U3 / U6 (§4, §2.6)
- VERDICT: MAJOR
- REASON: A2 kills the lab's only ingestor and then asks the re-parse to "finish", but parsing runs in that ingestor, so `doc_completed` cannot be published until it restarts. A5's re-parse of another compiled document publishes `doc_deleted` first, which re-arms the dataset under A5 before the `doc_completed` under test arrives. G3 names a DONE-only fixture, so an unconditional publish on the stamped path passes.
- EVIDENCE: `docker/compose.go-app.yml:143-156` (single ingestor); `document_parse.go:180-199` (cleanup and publish before the ingestion enqueue); `fork_done_gate_test.go:296-307`, `:722-751` (separate DONE and STOPPED fixtures).
- SCOPE: §4 and §2.6 only. For A2, use a controlled claim interruption or a second consumer. For A5, use a completion-only producer (e.g. a document with no prior compiled rows) and pin the delete re-arm separately. Add a stamped-STOPPED G-cell asserting no publish and a cleared event.
- VERIFIED.

### F10. Migration change log not listed
- UNIT: U3
- VERDICT: NIT
- REASON: AGENTS.md requires `docs/administrator/upgrade_and_migration/database_change_log.md` to be updated with any migration change. U3 item 8 does not list it.
- EVIDENCE: `AGENTS.md:103`; design §2.3 item 8, "Also touched" list.
- SCOPE: U3 file list.
- VERIFIED.

## Verified clean
- The U2 signed head-fold arithmetic (`pi - P + m - 1`, `MAX+1` appends) and the full-batch pair Ack are sound under the dataset row lock (`scheduler.go:186-200`, `:434-441`).
- The fork-step migration hook reaches both `Migrate` and startup readiness (`ForkStepsReady` ← `NeedsMigration`).
- U6's DONE check sits at the single shared call site (`ingestion_service.go:1101-1117`, `completeOrSettle` returns the persisted status at `:1220-1243`).
- P0a and the base-red claims of P0b/P0c follow from `findClaimableID` (backlog-only EXISTS, `scheduler.go:675-685`), `reclaimOne`→`requeueInflight` tail append (`:204-225`, `:691-733`), and `Ack` keeping the lease while inflight is non-empty (`:447-451`).

## Tests touched
None. This is a plan review, and nothing was run.

## Verdict
REVISE. Codex raised two BLOCKERs (F1, F2). On lead check both are MAJOR: P0's red holds, and F2's race predates the design. The design should still add the dirty-compiler writer (F2) and fix the unit dependencies for U4 (F7), the U5 revert regression (F8) and the acceptance scenarios (F9) before implementation starts. F3 is pre-existing and goes to the register.
