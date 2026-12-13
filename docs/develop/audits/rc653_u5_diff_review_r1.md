# RC-653 / RC-649 U5 diff review, round 1 (2026-12-13)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default; Codex 0.177.4), invoked by
`codex-code-reviewer` with model override from the lead brief. TIER: complex. Read-only, no tests run.
Scope: worktree `/home/jo/rf/ragflow_go-rc649`, `git diff 75a9a9654e..2edfe68419` (9c04d6159f, 2edfe68419).
Brief: `rc653_u5_review_brief.md`. Raw Codex log: session scratchpad (not retained).

## Impact checked

CodeGraph CLI ran inside the worktree (by Codex and re-run by the agent); Serena `find_referencing_symbols` was run by
Codex for the two publisher entry points and `processBatch`. No method-value references found.

| Symbol | Tool | Callers / writers / readers |
|---|---|---|
| `revertStatusToggle` | codegraph callers | `BatchUpdateDocumentStatus` (document_dataset_update.go:134,144,165), `updateDocumentStatusOnly` (document_parse.go:1138,1145) |
| `publishRevertedStatus` | codegraph callers | `revertStatusToggle` only (document_dataset_update.go:239 res.Error exit, :264 restored exit) |
| `statusInt` | codegraph callers | `revertStatusToggle` only (:239, :248); inputs are a dereferenced `*doc.Status` string or nil (NULL -> 1) |
| `statusRevertTimeout` / `statusRevertPublishTimeout` | read | `revertStatusToggle` / `publishRevertedStatus`; only S10e mutates `statusRevertTimeout`, restored via t.Cleanup, no t.Parallel |
| `publishKnowledgeCompileStatusChange` | codegraph callers | `BatchUpdateDocumentStatus` (:177), `updateDocumentStatusOnly` (document_parse.go:1152); success paths only |
| `publishKnowledgeCompileStatusEvent` | codegraph callers | `publishKnowledgeCompileStatusChange` (:47), `publishRevertedStatus` (:289) |
| `isStatusEvent` | codegraph callers | `processBatch` (consumer.go:801, :814) |
| `documentStatuses` | codegraph callers | `processBatch` (consumer.go:808); reads `document.id`, `document.status` (`*string`, size 1, entity/document.go:49) |
| `processBatch` | codegraph callers + Serena | production caller `processClaim`; rest are tests. Downstream: `disabled[]` is read only for DocID (consumer.go:880), so the nil Variants on status-derived disabled entries is harmless |

Gap (stated by Codex): the compiled-product writer inventory relies on the lead addendum's inventory, not an
independent enumeration of every interface-dispatched writer.

## Named questions

1. **Delta §4 + A4.** C2 plus the corrective publish closes F11 for the restored-toggle shape. The zero-chunk site
   (pipeline_executor.go:436-449, RC-708, recorded) leaves old compiled rows, but no additional A0-4 regression from C2
   was found: the status lookup includes unavailable compiled rows and the consumer loads recognized compiled rows.
   Bounded by the addendum's malformed-kind and writer-inventory limits.
2. **U4b consistency.** S12 cells match: missing + sawDeleted -> deleted; missing alone -> dropped; "0" -> disabled;
   "1"/NULL -> completed + replaced (if sawDeleted) + navRetracted (if sawDeleted or sawDisabled). navRetracted on
   sawDisabled with row "1" is consistent with the existing rule that a retraction in the batch stops a wiki-only
   completion keeping navigation without new navigation input (consumer.go:814-831, and :851 on the event-type path).
3. **Revert exits.** res.Error -> publishes `statusInt(newStatus)`; RowsAffected>0 -> publishes previous after the store
   restores, whether or not they failed; RowsAffected==0 or nil engine -> nothing. `WithoutCancel` detaches a cancelled
   caller ctx and the publish has its own 15 s deadline. A failed toggle never reaches its own success-path publish
   (BatchUpdateDocumentStatus `continue`s / updateDocumentStatusOnly returns before :1152), so no double publish from
   one toggle; concurrent toggles' events coexist and are classified from the current row. Corrective publish failure
   is the recorded best-effort residual.
4. **Status read.** `sql.NullString` separates NULL (merge) from a missing row. IN-list is bounded by the claim size
   (`defaultClaimBatch = 32`, scheduler.go:231). A status change after the read is reconciled by the event its toggle
   publishes (or the corrective), in a later batch, subject to the recorded publish-failure residual.
5. **Pin truth.** S8's status-"0" cell is vacuous (finding F1). S10e's 300 ms deadline also bounds the SQL restore, but a
   slow fixture fails loudly ("restore context did not expire"), it cannot pass falsely. S13/S14 lack a merged Wiki page
   (accepted deviation).

## Findings

### F1
- UNIT: S8 Qdrant integration pin (`rc653_u5_qdrant_integration_test.go`)
- VERDICT: Medium, VERIFIED (test coverage defect; not a production defect)
- REASON: the `final_status_0_events_disabled_then_enabled` cell starts from a freshly created empty chunk store
  (rc644Setup) and asserts only that no structure row names "d" afterwards. It passes if retraction does nothing, and
  also if `processClaim` hits a batch error, because `processClaim` records the failure (exitBatchError) instead of
  returning it. Only the status-"1" cell has a non-vacuous shape.
- EVIDENCE: rc653_u5_qdrant_integration_test.go:74-80, :89-92; rc644_qdrant_integration_test.go:91-95 (new empty
  store); consumer.go:334, :388-394 (batch error recorded, not returned).
- SCOPE: test file only. Seed a merged row for "d" (or process an enabling batch first) and assert it is present before
  the status-0 batch, then assert removal and that the claim completed (no failure recorded / backlog acked).

## Killed or downgraded

- Zero-chunk stale products as a U5 defect: RC-708, recorded; no separate C2 regression found.
- Unchunked `documentStatuses` IN list: bounded at 32 by the claim size; not a defect.
- S13/S14 missing merged-page assertion: accepted implementer deviation per brief.
- S10e timing: downgraded; can fail loudly under load, cannot pass on a wrong implementation.
- (agent) Status-derived disabled entries carry nil Variants: killed, `disabled[]` is read only for DocID (consumer.go:880).
- (agent) Corrective publish bypasses the `len(variants)==0` gate of `publishKnowledgeCompileStatusChange`: a doc with no
  products gets an extra event that loads nothing; cost only, by design (doc comment at document_dataset_update.go:218-226).

## Verdict

Codex: REQUEST CHANGES, on F1 alone (a test-only defect). No production-code defect found in the publisher or the
consumer. Agent reading: the code is shippable; F1 should be fixed in the pin before merge since S8 is the only
real-Qdrant evidence for the status-"0" direction.
