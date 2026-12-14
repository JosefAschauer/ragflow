# RC-68 R1 design: cell table (lab, 2026-12-14)

Input: `ENUMERATION.md` in this directory (Terra r1 approved with changes, all folded, commit `09896e65f2`).
Tree: `/home/jo/rf/ragflow_go`, HEAD `3efc1eb03f`. Scope: WebDAV W1/W2 (option (c), lazy fetch) and G3 (RC-745).
Nothing here is implemented yet.

## Hard facts (read on HEAD, this session)

- Lab binary `1110a8b4…`. No syncer is deployed in the lab (`docker/compose.go-app.yml` has api, ingestor and
  admin). Live checks are deferred to P-SYNC's syncer deploy.
- Runner (`internal/syncer/sync_runner.go`):
  - `processDocument` (`:431-476`) is the only reader of `FetchRef` and `Fetcher`. Its only caller is
    `processDocumentWithRetry` (`:398`), and codegraph lists no other caller.
  - The fingerprint skip (`:449`) applies only when `SourceDocument.Fingerprint != ""`.
  - `processDocumentWithRetry` retries only `*service.RetryableError` (`service.IsRetryable`,
    `sync_document_sink.go:83-88`). A plain fetch error fails the document on its first attempt. The task-level
    retry (`HandleTransientFailure`) then applies. Drive's `Fetch` behaves the same.
  - `collectResults` (`:244-272`) saves a checkpoint only while no job has failed. A document that returns
    `nil` (Skipped) does not stop the checkpoint.
- `DocumentIDResolver.Resolve` (`internal/service/sync_document_id_resolver.go:64-79`) only reads
  (`GetFingerprintsByIDs`). A skip after `Resolve` leaves no row behind.
- Sink, empty `Fingerprint` (`internal/service/document/sync_document.go:87-101`):
  - `contentHash = contentHashHex(blob)`.
  - When the stored `ContentHash` is equal, the content write is skipped. `ensureSyncDocumentPostWrite`
    (`:439-476`) still runs:
    - it re-aligns the name if it changed;
    - it writes one file row (`updateSyncDocumentFile`);
    - it writes metadata only when `Metadata` is non-empty, which WebDAV's never is;
    - with auto_parse, it starts a parse only when the document has no ingestion task row.
  - Task rows survive a finished parse. They are deleted only by re-parse preparation (`DeleteIfTerminal`,
    `document_parse.go:124`, `:667`), a user delete (`ingestion_task_service.go:911`) and a rollback (`:1219`).
- Every connector that ships a `FetchRef` today also ships a non-empty `Fingerprint`:
  - an ETag: S3, R2, GCS, OCI, Azure Blob, OneDrive;
  - a metadata hash: Drive, Box, Airtable, Asana, GitLab, SeaFile.

  WebDAV under (c) is the first lazy connector with an empty fingerprint, so the sink's post-write path becomes
  its route for unchanged in-window files. See D2 and OQ-D1.
- WebDAV (`internal/syncer/connector/webdav.go`):
  - `OpenSync` `:186-226` (download loop at `:212-215`);
  - `OpenPrune` `:228-242`, which does not download;
  - `applyResume` `:302-318`;
  - `webdavClient.download` `:443-468`, which caps the body at `maxWebDAVResponseSize` (32 MiB, `:43`);
  - `defaultWebDAVSizeThreshold`: 20 MiB, overridable by `BLOB_STORAGE_SIZE_THRESHOLD`;
  - the test hook `c.downloadFile` (`:71`, set at `:101`);
  - PROPFIND asks for `<allprop/>` (`:44`).
- G3 callers (codegraph):
  - `isGoogleRateLimited` ← `isGooglePermissionDeniedOrNotFound` (`gmail.go:838`) and `listFilePageWithRetry`
    (`google_drive.go:379`);
  - `isGooglePermissionDeniedOrNotFound` ← `isGoogleForbiddenOrNotFound` (`gmail.go:830`),
    `nextDocumentPage` (`google_drive.go:639`), `finishScope` (`:678`), prune `nextSlimPage` (`:935`) and prune
    `finishScope` (`:967`);
  - `isGoogleForbiddenOrNotFound` ← Gmail `nextDocumentPage` (`gmail.go:383`).
  - `googleErrorReasons` (`gmail.go:865-886`) returns `error.errors[].reason` plus `error.status`.
  - The existing pin `google_drive_test.go:326` uses a body that carries `rateLimitExceeded`, which the substring
    test already accepts. No current test reaches the empty switch case.
- Test tiers (AGENTS.md):
  - The connector and runner pins are unit tests (`bash build.sh --test ./internal/syncer/...`), using the
    connector mock and the in-package fakes.
  - The content-skip pin needs the real sink and MySQL, so it goes in the `integration` tier.

## Decisions

- **D1 (sentinel for a vanished file).**
  - New: `var ErrSourceDocumentGone = errors.New("source document no longer exists")` in
    `internal/syncer/connector/interface.go`, next to `Fetcher`. Its documented contract: `Fetch` returns an error
    wrapping it when the source answers that the listed item no longer exists.
  - `processDocument` maps `errors.Is(err, ErrSourceDocumentGone)` from `Fetch` to
    `DocumentUpsertResult{DocID, Action: DocumentActionSkipped}, nil`. It records a `[WARN]` file event, "File
    <docID> no longer exists at the source; skipped", and no `[ERROR]` event.
  - Writers: WebDAV `Fetch` only. Readers: `processDocument` only. Every other connector's `Fetch` keeps
    returning plain errors, so their behaviour is unchanged.
  - Effect on stats: `Skipped` now counts "unchanged or vanished". The batch message format is unchanged. The
    stored document stays until prune deletes it, which it does only with `sync_deleted_files`. Today such a file
    is also kept (it is silently dropped before delivery).
  - Rejected: a WebDAV-local nil-blob return. The runner would upsert an empty body.
- **D2 (lazy WebDAV documents).**
  - `OpenSync` no longer downloads. Each accepted in-window file becomes a `SourceDocument` with
    `FetchRef{Key: file.url, SizeHint: file.size}`, `Blob: nil` and `Fingerprint: ""`. `SizeBytes`,
    `SemanticIdentifier`, `Extension` and `UpdatedAt` are as today.
  - Unchanged in-window files are fetched and hashed by the sink every time they fall in a window, as they are
    downloaded today. For each one the new costs are one file-row UPDATE, plus a parse start only for a document
    with no task row.
  - Incremental windows hold only files modified after the window start, plus W3 files (no modified time). W3
    files therefore pay this on every run.
- **D3 (listing filter, sync only).**
  - Accept a file when its extension is accepted, it has a size, its size is > 0, and its size is
    ≤ `min(c.sizeThreshold, maxWebDAVResponseSize)`. One helper, used by `OpenSync`.
  - `OpenPrune` keeps its current filter (accepted extension, has a size, size ≤ threshold). The prune retain set
    stays a superset of what sync accepts, so `DeleteStale` never deletes a document sync would still deliver.
    Zero-size and over-cap files are retained by prune and never synced, which is unchanged behaviour.
- **D4 (WebDAV `Fetch`).**
  - The session implements `Fetcher`. It reaches the connector's `downloadFile` hook, so tests keep overriding it.
  - The outcomes:
    - a 404 `webdavStatusError` → `fmt.Errorf("…: %w", ErrSourceDocumentGone)`, with the URL in the text;
    - any other error, a body over the cap included (a file that grew after the listing) → returned as is, which
      is a per-document error;
    - an empty body → an error ("webdav returned an empty body for a file listed with %d bytes"). Listing
      guarantees size > 0;
    - otherwise → the blob.
- **D5 (resume).** No code change. `applyResume` now searches every accepted in-window file, so an anchor whose
  fetch failed is found.
- **D6 (G3).** `isGoogleRateLimited`: the parsed-reason case returns `true`. No other change. Each G3 caller is
  covered by a cell below.

## Cells

Each row is one pin. "Kill" names the mutant the pin must fail on. All pins are unit tier unless marked IT.

| # | Area | Input | Expected | Kill |
|---|---|---|---|---|
| W1 | OpenSync | 3 in-window files, downloader that fails the test if called | 3 docs, each `Blob == nil`, `Fingerprint == ""`, `FetchRef.Key == url`, `SizeHint == size`; downloader never called | eager download kept |
| W2 | OpenSync filter | files of size 0, size == cap, size == cap+1 (threshold raised above 32 MiB via the field) | size 0 and cap+1 absent; cap present | drop `size > 0`; drop the `min` |
| W3 | OpenSync filter | default threshold (20 MiB) < 32 MiB; file of 20 MiB+1 | absent | min taken as max |
| W4 | OpenPrune | same listing as W2 | size 0 and cap+1 (≤ threshold) both retained | prune switched to the sync helper |
| W5 | Fetch | downloader returns `webdavStatusError{404}` | `errors.Is(err, ErrSourceDocumentGone)` | 404 not wrapped |
| W6 | Fetch | downloader returns 403, 500, transport error | error returned, **not** `ErrSourceDocumentGone` | any error mapped to gone |
| W7 | Fetch | downloader returns empty body, `SizeHint > 0` | error | empty body accepted |
| W8 | Fetch | downloader returns the oversize error | error, not gone | oversize mapped to gone |
| W9 | Fetch | downloader returns bytes | same bytes | — (positive) |
| W10 | Resume | listing A,B,C; checkpoint anchor B; B's download fails in a downloader that is never called at open | `OpenSync` succeeds; first batch starts at C | anchor search over fetched docs only |
| W11 | Resume | anchor not in listing | `ErrSyncResumeInvalid` (existing test kept) | — |
| R1 | Runner | mock session, batch [a, b(gone), c], `Fetch(b)` returns wrapped `ErrSourceDocumentGone` | run completes; a and c upserted; b counted Skipped; checkpoint saved; `CompleteSync` reached; one `[WARN]` event for b and no `[ERROR]` | sentinel not mapped (run fails) |
| R2 | Runner | same, `Fetch(b)` returns a plain error | a and c upserted; run returns the error; `CompleteSync` not reached; checkpoint of this batch not saved | plain error mapped to skip |
| R3 | Runner | `Fetch(b)` returns `fmt.Errorf("x: %w", ErrSourceDocumentGone)` wrapped twice | Skipped (as R1) | `==` instead of `errors.Is` |
| IT1 | Runner + real sink (IT) | WebDAV-shaped lazy doc, empty fingerprint, same bytes on two runs | run 2: action Skipped by the sink, `content_hash` unchanged, no new storage object, no second parse task | sink hash skip bypassed |
| G1 | `isGoogleRateLimited` | 403, body `{"error":{"errors":[{"reason":"dailyLimitExceeded"}]}}` | true | empty case body |
| G2 | `isGoogleRateLimited` | 403, body `{"error":{"status":"RESOURCE_EXHAUSTED"}}` | true | empty case body |
| G3 | `isGoogleRateLimited` | 403, body `{"error":{"errors":[{"reason":"forbidden"}],"status":"PERMISSION_DENIED"}}` | false; `isGooglePermissionDeniedOrNotFound` true | any 403 = rate limited |
| G4 | Drive list | `listFilePageWithRetry` gets G1's 403 on every attempt (retry base delay shrunk in test) | retried `googleDriveListRetryCount` times; `NextBatch` returns the error; scope not skipped | — (path pin for G1) |
| G5 | Drive folder children | `listFolders` hook returns G1's 403 | `finishScope` / `NextBatch` returns error; no subfolder silently dropped | — (path) |
| G6 | Drive prune | prune `nextSlimPage` gets G2's 403 | prune `NextBatch` returns error, so `DeleteStale` is not reached | — (path) |
| G7 | Drive prune children | prune `finishScope` gets G1's 403 | error | — (path) |
| G8 | Gmail | thread fetch gets G1's 403 | `nextDocumentPage` returns error, thread not skipped | — (path) |
| G9 | Drive list, negative | G3's real permission 403 | scope skipped as today (prod parity for folder/shared-drive listings) | — (keeps intended skip) |

Mutation runs: the "Kill" column for W1-W8, W10, R1-R3, IT1, G1-G3, each reverted after it fails its pin.

## Existing tests to rewrite (not delete) in `webdav_test.go`

- `TestWebDAVConnectorOpenSyncFull` (`:354-360`, `:381`): it asserts `Blob` and `Fingerprint`. The rewrite asserts
  the `FetchRef` and fetches through the session.
- `TestWebDAVConnectorOpenSyncIncludesSizedFileWithoutLastModified` (`:518`): the same change.
- `TestWebDAVConnectorOpenSyncRejectsOversizedResponse` (`:526`): it becomes W8 (fetch-time oversize). The
  listing-time cap is W2 and W3.
- `TestWebDAVConnectorOpenSyncResumesAfterCheckpoint` (`:549`): it still holds, and W10 is added next to it.
- The other WebDAV tests (validate, mount path, filters/images, external href, prune) are re-run as they are, with
  edits only where they call `OpenSync` and read `Blob`.

## Open cells for the reviewer

- **OQ-D1 (fingerprint).** D2 keeps the approved empty fingerprint. The alternative is the PROPFIND `getetag` as
  `Fingerprint`, which is what the ETag connectors do: S3, R2, GCS, OCI, Azure and OneDrive. Comparing the two:
  - The ETag skips the GET and the post-write for unchanged files, W3 files included, whenever the server sends
    an ETag.
  - It stores a non-content value in `content_hash`. The six ETag connectors already do that.
  - It needs a parser change (`parseWebDAVMultistatus`) and a fallback to the empty fingerprint when the server
    sends no ETag.
  - F5 rejected a *modified-time* fingerprint, not an ETag.

  Lead view: keep the empty fingerprint for R1. The cost of the post-write path is bounded by the window, and the
  ETag can be a follow-up unit if the P-SYNC smoke shows W3 load. Reviewer: confirm or overturn.
- **OQ-D2 (stats).** Is it acceptable that `Skipped` counts vanished files too (D1), or should the runner add a
  separate counter? Lead view: keep `Skipped`. A new counter changes `SyncStats`, the checkpoint state and the
  batch message, for a rare case that the `[WARN]` event already records.

## Deferred (carried into DONE)

At P-SYNC's syncer deploy: one live WebDAV sync with one failing file (expect FAIL with the message, then a retry
that succeeds after the fix), one with a file deleted between listing and fetch (expect `[WARN]` and completion),
and one prune run.

## Out of scope (recorded)

- The Drive my-drive and OAuth listing divergence: prod raises, Go skips the scope (enumeration G2).
- `parseWebDAVMultistatus` drops hrefs it cannot resolve.
- RC-746 (prod Python, lab D).
- Next free register number: **RC-747**.
