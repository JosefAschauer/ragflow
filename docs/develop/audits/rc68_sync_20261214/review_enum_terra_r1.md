# Review r1: RC-68 R1 ENUMERATION (round 1 of at most 2)

Reviewer: codex gpt-6.1-terra, reasoning effort high (profile: default), Codex app 0.177.4, read-only sandbox, exit 0.
The invoker named this model; the agent file's regular tier says gpt-6.2-sol. Every finding below was checked
against the code by the Claude wrapper. Findings marked [wrapper] were added in that pass. The tree was unchanged
after the run (`git status --short` showed only the pre-existing AGENTS.md, .codegraph/, .serena/ and this directory).
Scope: `docs/develop/audits/rc68_sync_20261214/ENUMERATION.md` at HEAD 0c069a697c.

## Impact checked
CodeGraph is initialized. Codex used the `codegraph explore` and `codegraph callers` CLI. The wrapper added literal
greps for the classifiers and read every call site.
- `isGoogleRateLimited` (gmail.go:843) is called by `isGooglePermissionDeniedOrNotFound` (gmail.go:838) and by
  Drive `listFilePageWithRetry` (google_drive.go:379).
- `isGooglePermissionDeniedOrNotFound` (gmail.go:833) is called by:
  - `isGoogleForbiddenOrNotFound` (gmail.go:830);
  - Drive sync `nextDocumentPage` (:639) and `finishScope` (:678);
  - **Drive prune `nextSlimPage` (:935) and prune `finishScope` (:967).** The enumeration does not list these two.
- `isGoogleForbiddenOrNotFound` is called only by Gmail `nextDocumentPage` (gmail.go:383).
- `listFilePageWithRetry` is called by Drive sync `nextDocumentPage` (:636) and prune `nextSlimPage` (:933).
  `listFolderIDs` (:392) calls `getJSON` directly, with no retry, and is called by both `finishScope`s.
- Runner: `processDocuments` is called from `submitBatch`. `processDocument` is called through
  `processDocumentWithRetry`. `DocumentSink.Upsert` is implemented by `DocumentService.Upsert`
  (`internal/service/document/sync_document.go`). `collectResults` is called from `Run` (:148, :177).
- Prune: `PruneRunner.Run` (prune_runner.go:44) calls `OpenPrune` and `NextBatch`, then `SyncPruneService.DeleteStale`
  (sync_prune_service.go:48-72). That deletes every existing document of the source that is missing from the retain set.
- Fingerprint consumers: runner skip (sync_runner.go:449), resolver `StoredFingerprint` (sync_document_id_resolver.go:78),
  and sink `contentHash` (sync_document.go:87-97, :326).

## Findings

### F1. G3 effects miss the Drive prune path (deletion)
- UNIT: G3 / Q2. VERDICT: **NEW** (High; VERIFIED).
- REASON: The shared classifier is also used by prune. When a rate-limited 403 is misclassified, `nextSlimPage`
  skips the whole scope, or prune `finishScope` drops the child folders. The prune then completes with an incomplete
  retain set, and `DeleteStale` deletes every synced document in that scope. That is data loss, not a held window.
- EVIDENCE: google_drive.go:933-938, :964-970; prune_runner.go:71-97; sync_prune_service.go:55-69.
  - Prune is gated by `sync_deleted_files` plus `prune_freq` (scheduler.go:269-273).
  - [wrapper] Whether the census Drive connector has `sync_deleted_files` set was not checked. One read-only SELECT on
    its config would settle it.
- SCOPE: G3 effects list, RC-745 severity line and the pin list. Add a prune pin: a rate-limited 403 on a scope must
  fail the prune, and nothing is deleted.

### F2. G2 parity citation is the wrong code path
- UNIT: G2 / Q1. VERDICT: **REFUTED** (Medium; VERIFIED).
- REASON: `doc_conversion.py:551-563` is a per-file retrieval fallback. It retries other retriever emails, then skips
  one file. It is not scope listing.
- The fork's listing behaviour is in `common/data_source/google_util/util.py:140-144`. A 403 or 404 returns empty
  results when `continue_on_404_or_403=True`:
  - True at `file_retrieval.py:65` (`_get_folders_in_parent`), `:101` (`_get_files_in_parent`), and `:211` and `:230`
    (`get_files_in_shared_drive`).
  - False at `:295` (`get_all_files_in_my_drive_and_shared`) and `:337` (`get_all_files_for_oauth`). There prod raises.
- So Go's scope skip matches prod only for the folder and shared-drive listings. For the my-drive and OAuth listings,
  prod fails the run and Go skips the scope.
- EVIDENCE: the cited lines above; google_drive.go:637-642.
- SCOPE: G2 text. Map each Go scope `corpora` kind to the prod function and its flag, and call it parity only where
  they match.

### F3. RC-745 "Prod: n/a" is unsupported
- UNIT: Classes / Q5. VERDICT: **REFUTED** [wrapper] (Medium; VERIFIED for listing, SUSPECTED for client retries).
- REASON: Prod's True-flag listings (F2) turn every 403 into empty results, including the rate-limit 403s that G3 is
  about. There is no reason parsing at all, so prod has the same transient-as-permission swallow, and a broader one.
- Not read: whether `googleapiclient`'s `execute()` retries a 403 rate limit. Its default is `num_retries=0`, and the
  call at util.py:122 passes none (SUSPECTED).
- EVIDENCE: ragflow_p1 `common/data_source/google_util/util.py:122`, `:140-144`.
- SCOPE: the RC-745 class line. Under `feedback_fix_all_branch_bugs`, relay a prod note: folder and shared-drive
  listings treat a rate-limited 403 as empty.

### F4. W1 prod claim overstated
- UNIT: W1 / Q1. VERDICT: **REFUTED** (Low; VERIFIED).
- REASON: Prod advances the window to the maximum `doc_updated_at` of the batches it yielded, not to the window end.
  A failed file is lost only when a later-yielded delivered file has a newer timestamp, so "prod has the same swallow"
  needs that condition.
- EVIDENCE: ragflow_p1 `rag/svr/sync_data_source.py:283-291`, `connector_service.py:514-521`,
  `webdav_connector.py:356-357`.
  - Minor: the empty-blob skip is at `webdav_connector.py:305-307`, not `:304-306`.
- SCOPE: one sentence in W1.

### F5. Option (c): "the skip is lost" is wrong
- UNIT: Fix options W1(c) / Q4. VERDICT: **REFUTED** (Medium; VERIFIED).
- REASON: With an empty `Fingerprint`, only the runner's skip before the fetch (sync_runner.go:449) is bypassed.
  - The sink falls back to `contentHashHex(blob)` (sync_document.go:87-90). That is the same xxh3-128 hex as
    `contentFingerprint` (document_upload_helpers.go:10-13 and connector/fingerprint.go:40-43).
  - The stored `content_hash` therefore still matches, and the sink returns Skipped before `storage.Put`
    (sync_document.go:97-102).
  - Net cost against HEAD: none. Today every in-window file is already downloaded in `OpenSync`. No document is
    re-upserted, and the stored hash keeps its meaning.
- [wrapper] A metadata fingerprint (size + modified) is the worse variant:
  - W3 files (no modified time, set to the window end at webdav.go:203-205) would get a new fingerprint every run and
    be re-upserted every run.
  - It would write a non-content hash into `document.content_hash` (sync_document.go:326).
- SCOPE: option (c) text.

### F6. The W1 pin and option (b) contradict each other
- UNIT: Fix options W1(b) vs Pins / Q4. VERDICT: **NEW** (Medium; VERIFIED).
- REASON: Under (b), `NextBatch` returns an error for the whole batch (Dropbox precedent, dropbox.go:311-316). The
  runner discards that batch (sync_runner.go:144-165).
- A good file in the same batch, or sorted after the bad one, is therefore never delivered. The W1 pin ("good file
  delivered, run failed") holds unconditionally only under (c).
- SCOPE: Fix options and the W1 pin. Pick the isolation guarantee first, then align the pin.

### F7. W2 has no implementation under (c)
- UNIT: W2 under (c) / Q4. VERDICT: **NEW** (Medium; VERIFIED).
- REASON: `processDocument` upserts whatever `Fetch` returns, including an empty blob (sync_runner.go:453-475). A
  `Fetcher` has no "skip" result.
- The `size == 0` skip must therefore happen at listing time, in `OpenSync`: `hasSize && size == 0` is never listed.
  `Fetch` must return an error for an empty body when the listed size is > 0.
- SCOPE: the W2 line under the options, plus the pins.

### F8. Resume anchor, today and under (b)/(c)
- UNIT: checkpoint and resume / Q4. VERDICT: **NEW** (Low; VERIFIED).
- REASON: `applyResume` (webdav.go:303-318) searches only documents that downloaded successfully and were not empty.
  Today, when the anchor file's download fails on retry, the anchor disappears, `ErrSyncResumeInvalid` follows, and
  the anchor restart loop runs (sync_runner.go:151-163).
- Under (b) or (c) the list is metadata only, so the anchor is stable. That is a side benefit of both options.
- Checkpoints advance only over the successful prefix: the sticky `firstErr` (sync_runner.go:256-266) stops commits
  at the first failing batch. Under (c), a failed document therefore keeps its batch uncommitted and is retried on
  resume. It is not skipped by the checkpoint.
- Note on wording: checkpoints are saved only inside `collectResults`, at the end or on a `NextBatch` error, not after
  each batch. The statement at "Runner semantics" line 1 is right in effect.
- SCOPE: add the resume invariant to the design cells. Pins: retry with a failed item, a committed anchor, and a
  zero-size anchor.

### F9. Permanently failing file: the window wedges under (b) and (c)
- UNIT: Fix options / Q4. VERDICT: **NEW** [wrapper] (Medium; VERIFIED).
- REASON: `download` caps the body at `maxWebDAVResponseSize` = 32 MiB (webdav.go:43, :461-463). The listing filter
  uses `sizeThreshold`: 20 MiB by default, but raisable with `BLOB_STORAGE_SIZE_THRESHOLD` (webdav.go:41, :656-661).
  - With the threshold above 32 MiB, a file between 32 MiB and the threshold passes the listing and always fails the
    download.
  - Today that file is silently dropped. Under (b) or (c) it fails every run. The window never advances, every run
    re-downloads the whole backlog since the last good start, and `HandleTransientFailure` ends in FAIL.
  - A persistent per-file 403 behaves the same way.
- SCOPE: the design must classify deterministic failures. Options: filter on min(threshold, cap) at listing; treat
  "listed size > cap" as a recorded skip; or accept the wedge explicitly. Add a pin.

### F10. G3 classifier confirmed
- UNIT: G3 / Q2. VERDICT: **CONFIRMED** (VERIFIED).
- REASON: The empty `case` (gmail.go:858-860) never returns true. Identical on origin/main (:859), commit dd52dee600.
  - The substring test at :854 runs on the raw body (truncated to 4096 bytes, google_drive.go:540). HTTP 429 is
    handled separately at :848.
  - Google's documented Drive 403 `dailyLimitExceeded` body contains none of the three substrings (Codex cites
    developers.google.com/workspace/drive/api/guides/handle-errors). That case is real.
  - Whether Drive actually emits HTTP 403 with status `RESOURCE_EXHAUSTED` was not established (SUSPECTED).
- Effects at each caller:
  - Drive file-page listing: no retry, and the sync scope is skipped (the window advances).
  - Drive folder-child listing: no retry exists at all (`listFolderIDs` calls `getJSON`). After the fix, a
    rate-limited child listing returns an error, so the run fails rather than retrying.
  - Gmail: the thread is skipped.
  - Prune: deletion (F1).
- SCOPE: the G3 pins should assert "after the retries are exhausted, the run fails and the scope is not skipped", not
  only "retried". Add a folder-child-listing pin.

### F11. Other Facts line claims confirmed
- UNIT: other Facts line claims / Q1. VERDICT: **CONFIRMED** (VERIFIED).
- sync_runner.go: 144-165, 378-384, 431-476, 449-451, 453-464.
- dao/sync_task.go: 363 (`HandleTransientFailure`), 414 (`CompleteSyncTask`). No sync-path writer of
  `stats.ErrorCount` was found.
- webdav.go: 186-189, 203-205, 209, 212-215, 218, 228-242, 252, 383-386, 401-403, 440-466, 560-563, 568-573.
- google_drive.go: 189, 379, 637-642, 676-681, 706.
- dropbox.go: 311-316.
- census: prod_usage_census.md:122.
- SCOPE: none.

### F12. Swallow inventory complete for errors; deliberate filters unlisted
- UNIT: swallow inventory / Q3. VERDICT: **CONFIRMED, with additions** (Low; VERIFIED).
- REASON: Apart from W1, W2, G2/G3 and the unresolved href, no error-swallow branch is missing on the Drive or WebDAV
  sync path.
- The deliberate filters are not listed, and an inventory should record them as intended:
  - Drive: folder-like items, disallowed images, no source ID (google_drive.go:1052-1058), and duplicates
    (`filterSeenDocuments`).
  - WebDAV: unsupported extension, `!hasSize`, and size > threshold (webdav.go:209).
  - [wrapper] Parity nuance: prod skips a missing size only when a threshold is configured
    (webdav_connector.py:287-291). Go always has a threshold (default 20 MiB), so the outcome matches.
- SCOPE: one "intended filters" line per connector.

### F13. Class reasoning consistent
- UNIT: Classes / Q5. VERDICT: **CONFIRMED** (VERIFIED for the lab facts).
- REASON:
  - The census shows 5 WebDAV and 1 Drive connector, and the lab compose has no syncer. RC-68 as B in P-SYNC, with a
    deferred live smoke carried into DONE, is consistent. So is RC-745 as B riding with it.
- Amendments:
  - RC-745's severity now includes prune deletion (F1).
  - "Prod: n/a" changes (F3).
  - The deferred smoke should include a prune run on a connector with `sync_deleted_files` set.
- SCOPE: the Classes section.

## Q4 recommendation
**(c) lazy `FetchRef` + `Fetcher`, with an empty `Fingerprint`.** The evidence:
- F5: the sink-level content skip is kept, there is no re-upsert, and no extra downloads against HEAD.
- F6: only (c) gives per-file isolation.
- F8: the anchor is stable.
- Required with it:
  - Exclude `size == 0` at listing, and treat an empty body with size > 0 as a `Fetch` error (F7).
  - Decide the deterministic-failure rule (F9).
- (b) is acceptable only if the pin is reworded to the "wedge after the bad file" semantics.

## Verdict
**APPROVE WITH CHANGES.** Codex returned REVISE. The wrapper downgrades that because every required change is a
bounded correction to this document (F1-F9, F12, F13). The core W1 and G3 defects stand, and the enumeration's scope
holds apart from the prune callers. F1 (prune deletion) must be in the revised document before the design step.
