# RC-507 Go fix design r2 — review (sol, round 2, final)

Reviewer: codex gpt-6.2-sol (profile: default; newest app binary), then reviewer-side verification of every finding
against the code. Scope: the r1->r2 delta of `design.md` (`git diff f961cbac4 cc84fd3d8`). Read-only; no builds or
tests; Codex left the tree unchanged (`git status --short`: only the untracked `.codegraph/`, `.serena/`).

## Impact checked

| Symbol | Tool | Callers / readers found |
|---|---|---|
| `documentMetadataExists` | `codegraph callers` + literal grep | `SetDocumentMetadata` (document_metadata.go:65), `replaceDocumentMetadata` (:552). Nothing else. |
| `SetDocumentMetadata` | `codegraph callers` + grep | Its own lock callback; `replaceDocumentMetadata` :558; `patchDocumentMetadata` :599 (from `BatchUpdateDocumentMetadata` :714); `writeSyncMetadata` sync_document.go:409 (insert :173, update :264, retry :423); ingestion via `docStateSvc`: `mergeDocMetadata` doc_state.go:102, `replayForkMetadata` :124, `applyBuiltInMetadata` :162; tests in metadata_lock_test.go and document_test.go. |
| `replaceDocumentMetadata` | `codegraph callers` | `UpdateDatasetDocument` document_dataset_update.go:446, fork `BeforeWrites` fork_document_update.go:550, two lock tests. |
| `SearchMetadata` (engines) | grep for `func .*SearchMetadata(` + read | Qdrant docengine.go:988 (via `forkQdrantRouter` :319), Elasticsearch metadata.go:585, Infinity metadata.go:582, OceanBase :196, SereneDB :213, Vastbase :258. No OpenSearch Go engine. |
| `EnsureMetadataStore` | `codegraph callers` | `SetDocumentMetadata` only (not `replaceDocumentMetadata`'s first probe). |
| `restoreChunkImage` / `removeChunkImage` | `codegraph callers` | Deferred in `AddChunk`/`UpdateChunk` after a successful store; `removeChunkImage` from `UpdateChunk` :1356 (after the committed `UpdateChunks`) and `TestRemoveChunkImageSkipsMissingObject`. |
| `deleteDocumentChunkImages` / `clearParseResults` | `codegraph callers` | `clearParseResults` :491 only; reached from `StartParseDocuments` and `clearDocumentParseResults` (delete-only `Ingest`). |

Key risk (question 2) checked at source: every engine's `SearchMetadata` returns an empty result, not an error, for an
absent store (Qdrant `CollectionExists` false -> empty, docengine.go:1020-1023; ES `indexExists` false -> empty,
metadata.go:596-606; Infinity table absent -> empty, :618-631; OceanBase :204-209; SereneDB :219-225; Vastbase
:266-271). A fresh store created by `EnsureMetadataStore` is then queried normally. So failing closed does **not** break
first writes into an absent or just-created store. Ingestion's reads (`GetDocumentMetadataByID`, document_metadata.go:146-170)
use the same `SearchMetadata`, so they meet the same lookup before the write.

## Findings

### R2-1
- UNIT: D5 (`replaceDocumentMetadata`, `patchDocumentMetadata`) and pin P-M2e
- VERDICT: CHANGE (Codex rated BLOCKER; downgraded, see REASON)
- REASON: `replaceDocumentMetadata` probes (:552), then `DeleteDocumentAllMetadata`, then `SetDocumentMetadata`, which
  probes again (:65). Under r2 a lookup error at the **second** probe returns after the record is already deleted; today
  that error reads as absent and the write proceeds. Same order in `patchDocumentMetadata`: `DeleteDocumentMetadata`
  (keys) commits, then `SetDocumentMetadata`'s probe can fail, leaving the deletes applied and the updates not (the batch
  logs and skips the document, :714-716). The delete-then-write window itself is pre-existing (an `EnsureMetadataStore`
  or `UpdateMetadata` error there already leaves the record deleted), and a PATCH retry restores it (whole-record
  replacement), so this widens a pre-existing window by one fallible call rather than adding a new loss shape. Not a
  blocker, but D5's "both callers return the error before any write" is false for the second probe, and P-M2e only
  faults the first probe.
- EVIDENCE: document_metadata.go:538-559, :60-68, :560-600, :694-716; design.md D5 and P-M2e row.
- SCOPE: design D5 text and §4 pins. Either (a) name the window in D5 and add a P-M2e cell that faults only the second
  lookup with an existing record and asserts the error surfaces (and record the deletion as the documented outcome), or
  (b) have `replaceDocumentMetadata` hand its own probe result to the write so it does not re-probe after the delete. (b)
  needs a reason why the lease-less window it reopens (RC-510 trace step 5) is acceptable; (a) is the smaller change.
  Patch path: name it in D5 the same way.

### R2-2
- UNIT: D2 rows C3 and P1 (unconditional `Remove`), D4 and §6
- VERDICT: CHANGE
- REASON: Dropping the probe makes every storage error at P1 abort cleanup, where the original code's error-as-absent
  probe silently skipped the image. That includes an expired `batchCtx` (30 s per 1000-row batch, document_parse.go:932,
  38) and any transient storage fault: Memory `Remove` checks `ctx.Err()` first (memory.go:108-112), and every network
  backend fails a cancelled request. At P1 the abort lands after the generated rows are deleted, so it is a new trigger for
  the §6 lost-deletion-event defect. At C3 a storage fault now answers "Failed to remove chunk image" after the committed
  index update, where it used to leak the orphan silently (chunk.go:1343-1360; that answer is the existing post-commit
  contract). This is the intended fail-closed direction and matches r1 F1's reasoning, but D4's behaviour-change table
  does not list it and §6 should say that RC-507 widens its trigger.
- EVIDENCE: document_parse.go:930-961, :484-498; memory.go:106-122; chunk.go:1343-1360, :2046-2066.
- SCOPE: design D4 table (one row for C3/P1), §6 wording (the candidate's trigger set now includes a P1 `Remove` error
  on a missing image under an expired batch context). No code change in this unit.

### R2-3
- UNIT: D5 behaviour statement
- VERDICT: CHANGE (wording)
- REASON: "The ingestion callers already abort on a failed read (`doc_state.go:96-98`), so a run fails closed in the
  same way" overstates it. The merge aborts, but `docStateUpdater.apply` and the fork replay only log a warning and the
  task continues: metadata is silently not written for that run. Also `SetDocumentMetadata` may create the store
  (`EnsureMetadataStore`, idempotent, harmless) before the new lookup fails, so "before any write" means "before any
  record write".
- EVIDENCE: doc_state.go:60-78; fork_document.go:284-288; document_metadata.go:58-68.
- SCOPE: D5 text and the ledger checkpoint wording.

### R2-4
- UNIT: §4 P-C1e (assertion level)
- VERDICT: NIT
- REASON: `AddChunk` and `UpdateChunk` log the store error and answer a fixed "Failed to store chunk image", so
  `errors.Is(err, injected)` cannot hold at the caller. Assert `errors.Is` on `storeChunkImage`'s return and the translated
  message plus zero `Get`/`Put`/restore at the caller. (Codex also asked to arm a C2 `existsErr` after C1; that is moot
  in r2, C2 has no probe, and `faultStorage` already has `removeErr` and a `removes` counter for P-C2.)
- EVIDENCE: chunk.go:1312-1319, :1589-1596; chunk_image_restore_test.go:21-53.
- SCOPE: P-C1e fixture/assertions.

### R2-5
- UNIT: §3 fakes for P-P1 (and P-C3's error cell)
- VERDICT: NIT
- REASON: r2 dropped P1 from `fakeUploadStorage`'s "Steers" column, but P-P1 needs a `Remove` counter (to observe
  "object missing -> Remove called") and an injectable `Remove` error; `fakeUploadStorage.Remove` has neither
  (document_test.go:132-137) and §3 names no other fake. P-C3's `Remove`-error cell is already covered by the
  `removeChunkImageFunc` test (chunk_test.go:1031-1050); cite it rather than adding a fault to `chunkImageStorage`.
- EVIDENCE: document_test.go:132-137, :3735-3762; chunk_test.go:1031-1050, :2350-2372.
- SCOPE: §3 table and the P-P1 fixture.

## Verified clean
- Q1 (F1 application): C2/C3/P1 rows and the backend `Remove` table are correct; `TestRemoveChunkImageSkipsMissingObject`
  (chunk_test.go:1664-1688, asserts `removeCalls == 0` on a miss) is the only test contract broken and §3 already says it
  flips to one call. No production caller depends on `removeChunkImage` returning nil without a storage call. C2 keeps
  its detached restore context and log-only contract.
- Q2: no engine errors on an absent metadata store (table above); the failing-closed lookup does not break a first write
  or a write after `EnsureMetadataStore`. sync (`writeSyncMetadata`) and batch-update paths fail through routes that
  already exist for `EnsureMetadataStore`/`UpdateMetadata` errors.
- Q3: P-U1e/P-U2e/P-U3e/P-A1e (with `errors.Is` and the probed key), P-S3 (403 -> not-found mutation), P-C3/P-P1 (probe
  re-added -> `Remove` count 0 on a miss) and P-M1e/P-M2e (first-probe error swallowed -> `UpdateMetadata`/`DeleteMetadata`
  observed) each kill their stated mutation. r1 F2, F4, F5, F6, F7 are applied; F3 is moot (C2 has no probe). P-GCS can
  use the existing `gcsRoundTripper` seam (gcs_test.go:16).
- Q4: the §6 register candidate is correct as stated: `documentKnowledgeCompileTypes` (knowledge_compile_status.go:58-100)
  derives variants from the generated rows at document_parse.go:484, the rows are deleted at :488, P1 at :491 and
  `deleteSourceChunks` at :494 can then fail, and a retry finds no variants and skips the event (:496-498).
  Pre-existing.

## Verdict
APPROVE WITH CHANGES (Codex: REJECT, on R2-1 as a blocker; downgraded after verification because the
delete-then-write window and its retry recovery are pre-existing).

Remaining risk:
- R2-1: regression in trigger width only (one more fallible call inside a pre-existing delete-then-write window in
  replace and batch patch). Must be named in D5 with a second-lookup pin, or designed out.
- R2-2: regression in trigger width for the pre-existing §6 lost-event defect (P1 now aborts on storage errors that the
  old probe silently skipped) and a new error answer at C3 on storage faults; intended fail-closed, must be named in D4/§6.
- R2-3: wording; ingestion silently skips the metadata write on a lookup error (pre-existing shape for read errors).
- §6 lost deletion event on retry: pre-existing, register it (not this unit).
