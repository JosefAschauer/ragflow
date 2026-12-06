# RC-507 Go fix design r1 — review (sol, round 1)

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.174.0), then lead-side verification of every finding against the code.
Scope: `docs/develop/audits/rc507_go_fix_20261206/design.md` at f961cbac4. Read-only; Codex left the tree unchanged
(`rc510_trace.md` in this directory is the lead's, created during the run, not the reviewer's).

## Impact checked

| Symbol | Tool | Found |
|---|---|---|
| `ObjExist` | `codegraph callers` + literal grep over all `*.go` (build tags ignored) | 8 production call sites exactly as design §1; implementers MinIO, s3Base (OSS embeds), GCS, Memory; test fakes `chunkImageStorage`, `fakeUploadStorage`, `fakeStorage`, `MockStorage` (not a `storage.Storage`; the whole type has no reference outside `testutil/mocks.go`). No omitted implementer or caller. |
| `ObjectExists` | `codegraph callers` (Codex) + grep of test implementers | Existing callers (file-object release, admin user delete, dataset delete, `folderObjectKey`, linked-file repair, forkrun). Test implementers outside the design's list (`deletionStorage`, `recordingStore`, `fakeStore`, `objectStoreFake`, `failingObjectCheckStorage`, `objectGuardStorage`) are unaffected by D1. |
| `storeChunkImage` | codegraph | `UpdateChunk` (chunk.go:1312), `AddChunk` (:1589). Restore deferred only after a successful store (verified :1313-1326, :1589-1604). |
| `restoreChunkImage` | codegraph | deferred in `UpdateChunk` and `AddChunk`. |
| `removeChunkImage` | codegraph | `UpdateChunk` :1356, after `UpdateChunks` committed (:1343-1347). |
| `deleteDocumentChunkImages` | codegraph | `clearParseResults` (document_parse.go:491) only; reached from `StartParseDocuments` and delete-only `Ingest` (document_ingest.go:226 via `clearDocumentParseResults`). |

Backend `Remove` on an absent object/bucket returns nil on every backend: MinIO minio.go:201-214, s3Base s3base.go:166-182,
GCS gcs.go:107-118, Memory memory.go:108-122. This matters for F1.

## Findings

### F1 — UNIT §2 D2 rows C2, C3, P1 — VERDICT: CHANGE (P1 part: BLOCKER as written)
REASON: At C2, C3 and P1 the probe only guards a `Remove`, and every backend's `Remove` already treats an absent
object/bucket as success. The probe is redundant; deleting it removes the new probe-error path entirely and leaves only
the `Remove` error routes, which already exist. Keeping it and returning the error is worse at each site:
- P1: the design's premise "a repeat is safe" is false. `clearParseResults` has already purged fork output, reset tasks,
  cleared counters and deleted generated chunks (document_parse.go:459-490) before P1. Deletion-event routing
  (`variants`) is derived from the generated rows before they are deleted (:484-490;
  knowledge_compile_status.go:58-90). After an abort at P1, a retry finds no generated rows, `variants` is empty, and
  `PublishDeleted` is skipped with a warning (:496-499). The old behaviour (probe error = absent) completed cleanup and
  only leaked an image. As written, D2 P1 turns a leak into a lost deletion event: a regression for this trigger.
  (The same hole for a `Remove` or `Search` error is pre-existing: register it, do not fix it here.)
- C2: the store just wrote the object (`prior.stored && !prior.existed`), so keeping it on a probe error leaves an
  orphan at a content-derived key (`common.ChunkID(docID, content)`, chunk.go:1511). A retried `AddChunk` (append mode,
  :1589) then stacks the image onto the orphan. Unconditional `Remove` restores "no object" cleanly. The probe never
  protected a concurrent writer anyway (exists -> Remove removes it too).
- C3: a probe error after the committed index update (chunk.go:1343-1360) becomes a new "Failed to remove chunk image"
  trigger. It matches the existing post-commit contract for a `Remove` error, so it is not a blocker, but dropping the
  probe avoids the extra trigger.
EVIDENCE: document_parse.go:459-499, 949-957; chunk.go:1511, 1589-1604, 2027-2033, 2062-2065; backend `Remove`
lines above.
SCOPE: chunk.go `restoreChunkImage` and `removeChunkImage` (delete the probe, call `Remove`), document_parse.go
`deleteDocumentChunkImages` (delete the probe). D2 rows C2/C3/P1, pins P-C2e/P-C3e/P-P1e are replaced by "absent
object -> `Remove` called, nil" and "`Remove` error surfaced" cells (check existing tests that assert
`removeCalls == 0` on an absent image and update them). Note: on a versioned S3 bucket a DELETE of an absent key writes
a delete marker; not a lab concern, name it.

### F2 — UNIT §2 D4 — VERDICT: CHANGE
REASON: The behaviour-change table names only S3/OSS for credentials lacking `s3:ListBucket`. A MinIO deployment with a
scoped user policy (no ListBucket) behaves the same: today `BucketExists` fails and `ObjExist` returns false (absent);
after D1 `StatObject` on a missing key returns 403 `AccessDenied`, which `ObjectExists` returns as an error, so every
upload/copy fails. The lab is safe (root credentials), but production-style MinIO is not covered by the note.
EVIDENCE: minio.go:217-236 (old), minio.go:238-249 (new).
SCOPE: design §2 D4 table and the ledger checkpoint wording only.

### F3 — UNIT §4 P-C2e — VERDICT: CHANGE
REASON: Under the mutation `exists, _ := ObjectExists(...)` the C2 site returns nil and removes nothing, which is the
same stored state the pin asserts ("object not removed"). Only the log differs, so the pin must assert the restore log
carries the injected probe error (zap observer, as file2document_copy_test.go:463 does). The fixture must also let
C1's probe succeed with "absent" and fault only the rollback probe, otherwise the request stops at C1 and C2 is never
exercised. Moot if F1 is adopted (C2 has no probe).
EVIDENCE: chunk.go:2030-2033; design.md:153, 160.
SCOPE: the P-C2e test only.

### F4 — UNIT §4 P-U2e, P-A1e (and all `…e` pins) — VERDICT: CHANGE
REASON: The pins do not require the injected cause. U2 also returns `copy-failed` on a `LocationNamedInKB` error
(document_upload.go:157-159); A1 returns a non-NotFound error for uninitialized storage (document_artifact.go:147-150)
before any probe. Each `…e` pin must assert `errors.Is(err, injected)` (or the message carries it for U1's `errMsgs`)
and that the probe saw the expected key. P-U2e must seed an occupied key that no document names, so the mutant reaches
`Copy`. Fakes must return `(false, err)` on a fault (the backends' shape) so the mutant reads the error as absent.
EVIDENCE: design.md:145-160; document_upload.go:150-163; document_artifact.go:145-155.
SCOPE: pin fixtures and assertions.

### F5 — UNIT §4 pin table completeness — VERDICT: CHANGE
REASON: "One pin per cell" is not met. Missing cells:
- U1: a failing file plus a succeeding sibling in one batch (the only way to distinguish `continue` from aborting the
  batch; handler maps any errMsg to an error response, handler/document.go:1110-1113).
- U2x, U3x: exists -> next attempt (U3 has no service-level test; `UploadWebDocument` is reachable in a unit test via the
  `common.AssertURLSafeWithContext` / `utility.PinnedHTTPClient` seams, as utility/upload_test.go:50-61 does).
- A1x: authorized caller, absent artifact -> `ErrArtifactNotFound` (document_test.go:4946-4966 covers only the present
  object and unauthorized callers; the handler test uses a fake service).
- MinIO (integration): `ObjectExists` on a never-created physical bucket -> `(false, nil)`, and a missing logical key in
  single-bucket mode. This is exactly the path that loses the old `BucketExists` precheck; `TestMinioStorage_ObjExist`
  uses the fixed `test-bucket` (minio_test.go:267-295) and a straight rewrite does not cover it.
- GCS: no `ObjectExists` absence/error cell exists (gcs_test.go has only the Put-cancel test).
- Memory: cancelled context -> error.
EVIDENCE: as cited.
SCOPE: tests only.

### F6 — UNIT §3 — VERDICT: NIT
REASON: (a) `faultStorage` embeds `storage.Storage` (a `MemoryStorage`, chunk_image_restore_test.go:22-23, 57) and has
no `ObjExist` override; "delete their `ObjExist`" does not apply, it only needs a new `ObjectExists` fault.
(b) `MockStorage` as a whole has no reference outside `internal/ingestion/testutil/mocks.go`; per the deletion rule,
remove the type rather than only its `ObjExist`.
EVIDENCE: chunk_image_restore_test.go:22-60; `grep -rn MockStorage internal cmd` (only mocks.go).
SCOPE: §3 wording; mocks.go.

### F7 — UNIT §2 U1-U3 — VERDICT: NIT
REASON: `ensureKBFolder` commits before the probe in all three paths, so a probe failure can leave an empty dataset
folder. Pre-existing for every later failure (Put error etc.) and already allowed by U2's contract
(document_upload.go:129-139). Name it in D2; no change needed.
EVIDENCE: document_upload.go:44-60, 140-148, 386-389.
SCOPE: design text.

## Verified clean
- D1 enumeration: no missed implementer or caller (all `*.go`, tags included).
- Backend not-found mapping: MinIO `NoSuchKey`/`NoSuchBucket` (incl. minio-go's bodyless HEAD 404 mapping), S3/OSS via
  `isS3NotFound` (`NotFound` for a bodyless 404), GCS `ErrObjectNotExist`/`ErrBucketNotExist`, Memory. Both probes use the
  same resolver per backend (MinIO `resolveBucketAndPath`, s3Base `resolve`, GCS none), so single-bucket resolution is
  unchanged. A fresh bucket stays "absent" on every backend; only non-not-found errors (403, 5xx, timeouts) change.
- C1: returning the probe error before `Get`/`Put` leaves no write; callers install the restore only after success.
- U1/U2/U3/A1 error routes as described in §1.

## Verdict
APPROVE WITH CHANGES. F1 (drop the probe at C2/C3/P1; P1 as written regresses deletion-event delivery) must change
before implementation; F2-F5 are design/pin completions; F6-F7 are wording.
