# RC-68 R1 design review, round 1 (2026-12-14)

Reviewer: codex gpt-6.1-terra, reasoning high (profile: default), operator override of the regular tier.
Scope: `DESIGN.md` at `b4f7d4d705`. Read-only; no builds, no tests. Codex findings were re-verified against the code by
the wrapper; findings marked [wrapper] were added by it.

## Impact checked

- `processDocument` (codegraph callers): only caller `processDocumentWithRetry` (`sync_runner.go:398`), reached from
  `processDocuments` <- `submitBatch`. Sole `Fetcher` reader (`:453-464`). A nil-error Skipped result flows to
  `stats.AddResult` and the `File <id> <action>` event (`:385-386`), then `collectResults` (`:244-272`) and
  `CompleteSync` (`:183`).
- `WebDAVConnector.OpenSync` (codegraph + Serena): called through the `Connector` interface by the runner and
  directly by `webdav_test.go`. `downloadFile` hook: assigned `webdav.go:101`, read only at `:212`; D4 moves the read
  into the session `Fetch`.
- `webdavSyncSession`: built by `OpenSync`; read by `NextBatch` (checkpoint per batch) and `applyResume`
  (`:302-318`).
- `isGoogleRateLimited` (codegraph callers): `isGooglePermissionDeniedOrNotFound` (`gmail.go:838`),
  `listFilePageWithRetry` (`google_drive.go:379`).
- `isGooglePermissionDeniedOrNotFound`: `isGoogleForbiddenOrNotFound` (`gmail.go:830`, read at `:383`), Drive
  `nextDocumentPage` (`google_drive.go:639`), `finishScope` (`:678`), prune `nextSlimPage` (`:935`), prune
  `finishScope` (`:967`). Matches the design.
- Fetcher implementers (grep, literal): 13 connector sessions plus `mock.SyncSession.Fetch` (`mock/mock.go:98`).
  None returns the new sentinel; the design's writer/reader list (WebDAV `Fetch` / `processDocument`) is complete for
  code. Doc reader missed: see F6.

## Findings

### F1. G4-G8 path cells have no kill, so they can pass on the unfixed code [wrapper]
- UNIT: Cells G4-G8. SEVERITY: Medium. VERDICT: NEW. STATUS: VERIFIED.
- REASON: both classifiers use a value type assertion `err.(googleHTTPError)` (`gmail.go:834`, `:844`); a path pin
  that injects a wrapped or pointer error makes `isGooglePermissionDeniedOrNotFound` false, so the error propagates
  and G4-G8 pass with the empty case body still in place. G4 also claims "retry base delay shrunk in test", but
  `googleDriveListRetryBaseDelay` is a `const` (`google_drive.go:49`).
- EVIDENCE: `gmail.go:833-863`; `google_drive.go:42-52`, `:370-388`; design `DESIGN.md:129-133`, `:136`.
- SCOPE: give G4-G8 the kill "empty case body (revert D6)" and add them to the mutation-run line; require
  `googleHTTPError{...}` by value. For G4 either accept the 1.4 s real delay (200+400+800 ms) or list the const->var
  change as part of the unit.

### F2. Post-write branches newly reached by WebDAV have no cells (codex F3, extended)
- UNIT: D2 / IT1. SEVERITY: Medium. VERDICT: NEW. STATUS: VERIFIED.
- REASON: today an unchanged WebDAV file stops at the runner fingerprint skip (`sync_runner.go:449`); under D2 it
  reaches `ensureSyncDocumentPostWrite` (`sync_document.go:96-101`, `:439-476`), which re-aligns the name, writes the
  file row and, with auto_parse and no task row, calls `StartParseDocuments`. IT1 pins only "task row exists".
  Scenario: a user deletes a document's ingestion task (`ingestion_task_service.go:911`); the next window that holds
  the file (every run for W3 files) starts a new parse of unchanged content, which today never happens.
- EVIDENCE: `sync_document.go:439-476`; `DESIGN.md:80-84`, `:125`.
- SCOPE: IT cells for auto_parse on + task row (IT1), auto_parse on + no task row (parse starts: record it as the
  intended behaviour or decide against it), auto_parse off (no parse), and a changed `SemanticIdentifier` (name
  re-aligned). Test-only plus a sentence in D2.

### F3. The real HTTP body cap loses its only pin (codex F2)
- UNIT: D4 / W8 / existing test rewrite. SEVERITY: Medium. VERDICT: NEW. STATUS: VERIFIED.
- REASON: `TestWebDAVConnectorOpenSyncRejectsOversizedResponse` (`webdav_test.go:526-547`) serves a real cap+1 body;
  under D3 its listing size (cap+1) is filtered at listing, and W8 injects a ready-made error through the hook, so
  deleting the `LimitReader`/length check in `webdavClient.download` (`webdav.go:459-465`) fails no pin.
- EVIDENCE: `webdav.go:443-468`; `DESIGN.md:118`, `:143-144`.
- SCOPE: keep one test-server cell: listing size within cap, GET body cap+1, `Fetch` returns a non-gone error; kill
  = remove the cap check. W8 stays for propagation.

### F4. R1-R3 need a mock change the design does not list [wrapper]
- UNIT: Cells R1-R3. SEVERITY: Low. VERDICT: NEW. STATUS: VERIFIED.
- REASON: `mock.SyncSession.Fetch` always returns `FetchBlobs[ref.Key], nil` (`mock/mock.go:98-100`), so "mock
  session, `Fetch(b)` returns wrapped `ErrSourceDocumentGone`" cannot be expressed without a new field.
- EVIDENCE: `internal/syncer/connector/mock/mock.go:98-100`.
- SCOPE: add a per-key fetch-error map to the mock (test infrastructure), named in the design.

### F5. D3 "never synced, unchanged behaviour" is inaccurate; zero-size filter diverges from prod (codex F1, narrowed)
- UNIT: D3 / W2. SEVERITY: Low. VERDICT: REFUTED (wording). STATUS: VERIFIED.
- REASON: today a file listed with size 0 whose GET returns a non-empty body is delivered (`webdav.go:209-216`); prod
  checks only the downloaded body (`ragflow_p1 common/data_source/webdav_connector.py:305`), not the listed size.
  Under D3 such a file (e.g. listed mid-upload) is dropped and, if its mtime does not move past the next window
  start, not synced. The listing-time zero filter was approved in the enumeration (F7), so this is a recorded
  trade-off, not a blocker.
- EVIDENCE: `webdav.go:202-216`; `DESIGN.md:88-90`; prod `webdav_connector.py:305-307`.
- SCOPE: correct the D3 sentence and record the zero-size divergence from prod, or accept size 0 at listing and let
  `Fetch` decide (empty body with `SizeHint == 0` needs its own skip outcome). Operator/lead choice.

### F6. The Fetcher contract doc is a reader the design misses [wrapper]
- UNIT: D1 readers. SEVERITY: Low. VERDICT: NEW. STATUS: VERIFIED.
- REASON: `internal/syncer/README.md:364-380` documents the `Fetcher` contract for connector authors; the sentinel
  contract ("wrap `ErrSourceDocumentGone` when the item no longer exists; the runner skips it") is not planned there.
- EVIDENCE: `internal/syncer/README.md:364-380`.
- SCOPE: one paragraph in the README in the same unit.

### F7. No pin keeps stored WebDAV hashes compatible across the switch [wrapper]
- UNIT: D2 / IT1. SEVERITY: Low. VERDICT: NEW. STATUS: VERIFIED (equality today), SUSPECTED (impact size).
- REASON: existing WebDAV rows were written with `contentFingerprint(blob)` (`connector/fingerprint.go:40-43`); after
  D2 the sink compares `contentHashHex(blob)` (`document/document_upload_helpers.go:10-13`). Both are hex xxh3-128
  today, so they match, but nothing pins it; a drift would re-upload every WebDAV document on the first run after
  deploy (6 census links with auto_parse).
- EVIDENCE: the two functions above; `sync_document.go:87-96`.
- SCOPE: IT1 run 1 stores the row the way the current eager code does (Fingerprint = `contentFingerprint`), run 2
  uses the lazy shape; expect Skipped.

### Dropped
- Codex F4 (prune and sync list independently, so a file can be delivered and then missing from the retain set):
  a file absent from a later prune listing is deleted at the source or now filtered, and prune deleting it is the
  intended semantics, same as today. Not a defect; D3's predicate superset holds for any one listing.

## Decisions D1-D6

- D1: correct. A nil-error Skipped result keeps `firstErr` nil in `processDocuments` (`sync_runner.go:378-386`), so
  `collectResults` saves the checkpoint (`:256-266`) and the run reaches `CompleteSync` (`:183`). `Resolve` is
  read-only (`sync_document_id_resolver.go:64-79`). The `processDocument` defer writes `[ERROR]` only when the named
  `err` is non-nil (`:434-443`), so mapping inside the fetch block and returning `nil` emits no `[ERROR]`. Note: the
  inner `blob, err :=` (`:459`) shadows `err`; the mapping must return explicitly, as designed. Without the sentinel a
  vanished file would also heal on the task retry (re-list drops it); D1 saves a FAIL cycle and makes it visible as
  `[WARN]`.
- D2: correct; see F2, F7.
- D3: correct for the predicate: sync accept (ext, hasSize, 0 < size <= min(T, 32 MiB), in window) is a subset of
  prune retain (ext, hasSize, size <= T) (`webdav.go:209`, `:235`). See F5 for the wording.
- D4: correct. Only 404 maps to gone; 410 and others are per-document errors, which heal on re-list when the file
  is really gone. W5-W9 kills bite (hook-driven). See F3.
- D5: correct; `applyResume` searches `s.documents`, which under D2 holds every accepted in-window file.
- D6: correct one-line fix (`gmail.go:858-860`); see F1 for the cells.

## Cell kills (Q2)

W1-W3, W5-W7, W10, R1-R3, G1-G3 kills bite as written (W2's threshold-above-cap setup makes "drop the min" fail; W3
kills "min as max"). W4 bites on "prune uses the sync helper". W8 bites only on propagation (F3). IT1 bites on the
sink skip only. G4-G8 have no kill (F1). Missing cells: F1 (kills), F2 (three post-write states + rename), F3 (real
cap), F7 (hash compatibility).

## Open questions

- OQ-D1: keep the empty fingerprint for R1 (agree with lead and codex). Additional evidence: an ETag fingerprint
  would differ from every stored `content_hash` (content xxh3 from the eager code), so the first run would refetch
  and rewrite every WebDAV document (SUSPECTED: and re-parse those with auto_parse; `updateSyncDocument` not read);
  and weak or inode-based ETags can stay equal across a content change. Conditional on F2's cells.
- OQ-D2: keep `Skipped`. A new counter touches `SyncStats`, the checkpoint state fields
  (`sync_runner.go:305-322`, `resetCheckpointForRestart :236-243`) and the batch message (`:328`); the `[WARN]`
  event already distinguishes the case. R1 should assert the `[WARN]` text.

## Verdict

APPROVE WITH CHANGES: fold F1-F3 into the cell table (Medium), F4-F7 as listed (Low). No REJECT-level defect.
