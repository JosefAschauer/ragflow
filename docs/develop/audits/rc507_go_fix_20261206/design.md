# RC-507 Go half (and RC-510): existence probes fail closed (design r3, final, 2026-12-06)

r2 applies sol r1 (`design_sol_r1.md`, APPROVE WITH CHANGES):
- F1: drop the probe before `Remove` at C2, C3 and P1;
- F2-F5: the D4 table, D5 (RC-510 folded in) and the §4 pins;
- F6-F7: wording.

r3 applies sol r2 (`design_sol_r2.md`, APPROVE WITH CHANGES):
- R2-1: the delete-then-write window is named, and pin P-M3e added;
- R2-2: the D4 row and the RC-511 trigger note;
- R2-3: the ingestion wording;
- R2-4: the P-C1e assertions;
- R2-5: the P-P1 fake.

That was review round two of two. Residual risk:
- R2-1 widens a window that already exists (a trigger-width regression only);
- R2-2 widens the trigger for the pre-existing RC-511.

Both are named, and binding on the diff review.

Branch `rc507/go` (worktree `/home/jo/rf/ragflow_go-rc507`, off `spike/go-qdrant-rc1` @ `121c8356f`).
Register: RC-507, "Lab, Go twin: A, provisional"; RC-508 names the same Go shape as its twin.

## 1. Hard facts (read by the lead on 2026-12-06)

- `storage.Storage` (`internal/storage/types.go:79-82`) has two probes:
  - `ObjExist(ctx, bucket, fnm, tenantID...) bool`;
  - `ObjectExists(ctx, bucket, fnm) (bool, error)`.
- Every backend's `ObjExist` reads **any** stat error as "absent":
  - MinIO (`minio.go:217-236`): a `BucketExists` error or false, and any `StatObject` error. The latter is logged.
  - S3 and OSS (`s3base.go:185-196`; OSS embeds `s3Base`, `oss.go:38`): any `HeadObject` error.
  - GCS (`gcs.go:121-131`): any `Attrs` error.
  - Memory (`memory.go:125-135`) cannot fail.
- Every backend's `ObjectExists` already has the three-state shape. Only not-found maps to `(false, nil)`:
  - MinIO (`minio.go:238-249`): `NoSuchKey` or `NoSuchBucket`. minio-go maps an object-level HEAD 404 to
    `NoSuchKey`, even when the bucket is missing.
  - S3 and OSS (`s3base.go:199-213`, `isS3NotFound` at `s3.go:271-280`): `NotFound`, `404`, `NoSuchKey` or
    `NoSuchBucket`.
  - GCS (`gcs.go:133-142`): `ErrObjectNotExist` or `ErrBucketNotExist`.
  - Memory (`memory.go:137-145`): errors only on a cancelled context.

  So a fresh bucket still reads as "free" on every backend.
- **Production callers of `ObjExist`: exactly 8.** The search was
  `grep -rn '\.ObjExist(' internal cmd --include=*.go`, minus `_test.go`. grep ignores build tags, so tagged files
  are included. No caller passes `tenantID`.

  | Id | Site | Route |
  |---|---|---|
  | U1 | `service/document/document_upload.go:91` | `UploadLocalDocuments`, the per-file placement loop, then `Put` |
  | U2 | `document_upload.go:154` | `copyDocumentToDataset`, the placement loop, then `LocationNamedInKB`, then `Copy` |
  | U3 | `document_upload.go:419` | `UploadWebDocument`, the placement loop, then `Put` |
  | C1 | `service/chunk/chunk.go:1962` | `storeChunkImage` (from `UpdateChunk:1312` and `AddChunk:1589`): prior read, then `Put` |
  | C2 | `chunk.go:2030` | `restoreChunkImage`: when the prior was absent, it removes the stored object |
  | C3 | `chunk.go:2062` | `removeChunkImage` (from `UpdateChunk:1356`): probe, then `Remove` |
  | P1 | `service/document/document_parse.go:954` | `deleteDocumentChunkImages` (from `:491`, the reparse/delete cleanup): probe, then `Remove` |
  | A1 | `service/document/document_artifact.go:153` | `GetDocumentArtifact`: probe, then `Get` |

  The handover named seven sites. U2, the copy path, is the eighth.
- **Template:** `service/file/file_folder.go:942-948` `folderObjectKey` already places keys through
  `ObjectExists`. It returns `check object key <k>: <err>` on a probe error.
- **Error routes the new errors land in (all read):**
  - `storeChunkImage`'s callers already answer "Failed to store chunk image" (`CodeDataError`). They install the
    restore only after a successful store, so a zero `chunkImagePrior` restores nothing.
  - `restoreChunkImage` logs its error.
  - `removeChunkImage`'s caller (`chunk.go:1356`) already answers "Failed to remove chunk image" after a committed
    index update.
  - `deleteDocumentChunkImages` already returns on a `Remove` error. Its caller (`document_parse.go:491`) returns
    "delete chunk images for document …" before `deleteSourceChunks`. Its doc comment says a repeat is safe.
  - The artifact handler (`handler/document.go:272-281`) maps `ErrArtifactNotFound` to `CodeDataError` and any other
    error to `CodeExceptionError`, as it already does for a `Get` error.
- **No collision with `prc267/go`:** `git diff spike/go-qdrant-rc1...prc267/go` touches none of
  `internal/storage/`, `chunk.go`, `document_upload.go`, `document_parse.go` or `document_artifact.go`.
- **Gates:** unit through `bash build.sh --test ./internal/...`. `minio_test.go` is `//go:build integration`, against
  the lab MinIO. The S3 and OSS tests use an in-process HTTP fake (`newS3TestStorage`, untagged).

## 2. Decision

**D1. Delete `ObjExist`.** Remove it from the `Storage` interface and from the MinIO, `s3Base`, GCS and Memory
backends. Every caller moves to `ObjectExists`. The repo rule is "converge to one implementation"; a lossy probe kept
beside a strict one is a dual path. Deleting it also means a reintroduced call (from an upstream merge) fails to
compile instead of passing review.

**D2. The probe-error behaviour of each site** (one row per site, with three cells):

| Id | exists | absent | probe error (new) |
|---|---|---|---|
| U1 | next attempt | take this key, then `Put` | this file fails: `errMsgs += "<name>: check storage path <loc>: <err>"`, then `continue`. No `Put` |
| U2 | next attempt | then `LocationNamedInKB` | `return "copy-failed", fmt.Errorf("check storage path %s: %w", loc, err)`. No `Copy` |
| U3 | next attempt | take this key, then `Put` | `return nil, CodeServerError, fmt.Errorf("check storage path …: %w")`. No `Put` |
| C1 | `Get` the prior, then merge or replace | `Put` | `return chunkImagePrior{}, err`. No `Get` and no `Put`; the caller answers "Failed to store chunk image" |
| C2 | **probe deleted** (r2, sol F1): an unconditional `Remove`; its error goes to the existing log | | |
| C3 | **probe deleted** (r2, sol F1): an unconditional `Remove`; its error is returned, as today | | |
| P1 | **probe deleted** (r2, sol F1): an unconditional `Remove`; its error is returned, as today | | |
| A1 | `Get` | `ErrArtifactNotFound` | return the error, so the handler answers `CodeExceptionError` and not "not found" |

**Why C2, C3 and P1 lose their probe** (r2, sol F1, checked by the lead). At these sites the probe only guards a
`Remove`, and every backend's `Remove` already returns nil for a missing object or bucket:

| Backend | Lines |
|---|---|
| MinIO | `minio.go:201-214` |
| S3 and OSS | `s3base.go:166-182` |
| GCS | `gcs.go:105-118` |
| Memory | `memory.go:108-122` |

So the probe adds a second way to fail and nothing else:
- **P1:** a probe error returned from `deleteDocumentChunkImages` would lose the deletion event. See §6, the new
  register candidate.
- **C2:** keeping the object on a probe error would leave an orphan at a content-derived key. The next append would
  then stack onto it.

Removing an absent object is a no-op. One exception: on a versioned S3 bucket it writes a delete marker, which is
harmless.

C1 keeps its probe, because there it decides whether to read the prior image. After the fix it records
`prior.existed` truthfully. C2 then puts the prior bytes back, or removes the object.

**D3. Comments.** Rewrite the `storeChunkImage` contract (`chunk.go:1942-1944`): a probe error fails the store, and
the store then writes nothing. Also fix the `ObjectExists` doc comment in `types.go`.

**D4. Behaviour changes to state:**

| Change | Before | After |
|---|---|---|
| Transient stat error during placement (U1-U3) | Overwrote the object at the occupied key | The upload or copy fails |
| S3, OSS or **MinIO** credentials without list permission (a HEAD on a missing key answers 403; on MinIO, `BucketExists` used to fail first) | Read as free | Fails every upload (sol F2) |
| Chunk-image removal (C3, P1) on a storage fault, including an expired 30 s P1 batch context (Memory `Remove` checks `ctx.Err()`) | The probe read the fault as absent and skipped the image (a leak) | `Remove` returns the error. C3 answers "Failed to remove chunk image"; P1 aborts `clearParseResults`, which adds a trigger for RC-511 (§6) (sol r2 R2-2) |
| Uploads (U1-U3) | | A probe failure can leave the empty dataset folder that `ensureKBFolder` committed before the probe. Every later failure already does this, and U2's contract allows it (sol F7) |

Failing closed is intended. Name it in the ledger checkpoint. Lab MinIO uses root credentials, so the lab is not
affected.

**D5. RC-510 is folded in** (the same defect class: an existence lookup error read as "absent").
- Trace: `rc510_trace.md`.
- `documentMetadataExists` (`metadata_lock.go:111-122`) returns `(bool, error)`.
- Both callers return the error before any write:
  - `SetDocumentMetadata` (`document_metadata.go:65`): `return fmt.Errorf("check stored metadata: %w", err)`;
  - `replaceDocumentMetadata` (`:552`): the same, so neither `DeleteDocumentAllMetadata` nor `SetDocumentMetadata`
    runs.
- The doc comment loses its "counts as absent, as in the fork's update path" line. The fork's insert-on-failed-lookup
  is about the insert, not the lease guard.
- Behaviour change: on a lookup error a metadata write now fails before any **record** write, where it used to
  write without the guard. `EnsureMetadataStore` may already have created the store, which is harmless (sol r2 R2-3).
- **Ingestion does not fail the run** (sol r2 R2-3, checked by the lead):
  - `docStateUpdater.apply` (`doc_state.go:60-78`) and the fork replay (`fork_document.go:284-288`) log a warning and
    go on without the metadata, as they already do on a failed read.
  - So a lookup error drops that run's metadata write instead of clobbering. State this in the ledger.
- **Delete-then-write window** (sol r2 R2-1):
  - `replaceDocumentMetadata` deletes the record and then calls `SetDocumentMetadata`, which looks the record up a
    second time. `patchDocumentMetadata` (`:560-600`) works the same way: its key deletes commit, then
    `SetDocumentMetadata` looks the record up.
  - A lookup error on that second probe now returns after the delete, leaving the record deleted or partly deleted
    until the request is retried. Before, the probe read the error as absent and the write went on.
  - The window already exists for any `UpdateMetadata` error at the same point, and a retry of the request restores
    the record.
  - Kept as is: passing the first lookup's result through would skip the lease check on the re-insert (RC-510
    trace, step 5).
  - Pinned by P-M3e.

## 3. Test fakes and assertion helpers

These are classified up front. A leftover `ObjExist` method on a fake still compiles once the interface method is
deleted, but it no longer steers anything.

**Fakes that steer a moved site** (move the steering to `ObjectExists`, then delete their `ObjExist`):

| Fake | File | Steers | Fault to add |
|---|---|---|---|
| `chunkImageStorage` | `chunk/chunk_test.go:2371` | C1 (and C3's `Remove`) | an `existsErr` field. The tests that assert `removeCalls == 0` for a missing image now expect one call |
| `faultStorage` | `chunk/chunk_image_restore_test.go` | C1, C2 | an `existsErr` fault on `ObjectExists`. It embeds `MemoryStorage` and has no `ObjExist` override to delete (sol F6) |
| `fakeUploadStorage` | `document/document_test.go:138` | U1-U3, P1 | inline its `ObjectExists` (today it delegates to `ObjExist`); add an injectable `(false, err)` per key, plus a `Remove` call counter and an injectable `Remove` error for P-P1 (sol r2 R2-5). P-C3's `Remove`-error cell is already covered by the `removeChunkImageFunc` test (`chunk_test.go:1031-1050`); cite it |
| `fakeStorage` | `file/file_test.go:110` | none of the 8 sites | inline its `ObjectExists`, then delete `ObjExist` |

**Assertion uses of `ObjExist` on a real store** (`MemoryStorage`, or the integration MinIO). Move each to
`ObjectExists`, and fail the test on an error. A per-package unexported test helper is allowed; production code gets
no helper. Files:

- `skill_space_parent_lock_test.go`
- `file/file_delete_test.go`
- `document/linked_file_repair_test.go:81`
- `document/cleanup_file_key_test.go`
- `document/linked_file_repair_owner_gone_test.go`
- `document/linked_file_repair_release_test.go`
- `document/document_test.go:1150,3760,6152`
- `dataset/crud_delete_test.go`
- `dataset/crud_visual_graph_delete_test.go`
- `chunk/chunk_image_restore_test.go:68`
- `agent/component/code_exec_artifact_test.go:95`
- `storage/memory_test.go`
- `storage/minio_test.go` (integration)

**Tests of `ObjExist` itself:**

| Test | What to do |
|---|---|
| `TestMemoryStorage_ObjExist` | Rewrite against `ObjectExists`, keeping its sibling-key and sibling-bucket cells |
| `TestMinioStorage_ObjExist` | Same |
| `TestOSSStorageObjExistDistinguishesPresent` | Same; its present and absent cells move over |

`internal/ingestion/testutil/mocks.go` `MockStorage` is not referenced anywhere; the lead and sol both checked. It
does not implement `storage.Storage`. Delete the whole type (sol F6).

## 4. Pins (one per cell; the probe-error cells are new)

Each probe-error pin injects `(false, injected)` **with the key occupied** where the site writes. It asserts:
- no write was issued, and the original bytes are intact;
- the error is surfaced in the site's way (D2), with `errors.Is(err, injected)` (or the injected text in `errMsgs`);
- the probed key is the expected one, so the pin cannot pass for another reason (sol F4).

| Pin | Cell | Asserts |
|---|---|---|
| P-U1e | U1: one batch with a failing file and a succeeding file (sol F5) | The failing file is in `errMsgs` with the injected cause. No `Put` and no document row for it; the occupant's bytes are unchanged. The other file is uploaded. (The handler turns any `errMsg` into an error response, `handler/document.go:1110-1113`; that is unchanged) |
| P-U1x | U1: attempt 0 exists, attempt 1 absent | Places at attempt 1. Cite the existing test if one covers it |
| P-U2e | U2 probe error; the occupied key is named by **no** document row (sol F4) | Returns `copy-failed` with `errors.Is(injected)`. No `Copy`; the occupant is unchanged |
| P-U2x | U2: attempt 0 exists | Next attempt |
| P-U3e | U3 probe error, through the `AssertURLSafeWithContext` and `PinnedHTTPClient` seams (`utility/upload_test.go:50-61`) | `CodeServerError` with `errors.Is(injected)`. No `Put`; the occupant is unchanged |
| P-U3x | U3: attempt 0 exists | Next attempt |
| P-C1e | C1 probe error, in append and in replace | On `storeChunkImage`'s own return: `errors.Is(injected)`. At the caller (`AddChunk`, `UpdateChunk`): the fixed message "Failed to store chunk image", no `Get`, no `Put` and no restore. The stored image is unchanged (sol r2 R2-4) |
| P-C1x | C1 exists (append merges) and absent (`Put`) | Cite the existing tests |
| P-C2 | C2: prior absent, object present at restore → `Remove`. Separately, a `Remove` error → the restore log carries it (a zap observer, as `file2document_copy_test.go:463` does) | The object is gone after a refused `AddChunk`; the error is in the log |
| P-C3 | C3: object missing → one `Remove` call, then nil. Separately, a `Remove` error → "Failed to remove chunk image" | |
| P-P1 | P1: object missing → `Remove` called, then nil, and the loop continues. Separately, a `Remove` error → returned | |
| P-A1e | A1 probe error, with storage initialised and the caller authorised | `errors.Is(injected)`, not `ErrArtifactNotFound`; `Get` not called |
| P-A1x | A1: authorised caller, artifact missing (sol F5) | `ErrArtifactNotFound` |
| P-S3 | `TestS3StorageExistenceChecksDistinguishMissingFromFailure` | Add cells: a bodyless HEAD 404 → `(false, nil)`; 403 → error |
| P-GCS | GCS `ObjectExists` (no test today; sol F5) | Not-exist object or bucket → `(false, nil)`; another error → error. Use the package's existing GCS fake or HTTP seam. If none exists, record the gap; do not build a new client stub |
| P-MEM | Memory | The rewritten `ObjectExists` test keeps the sibling-key and sibling-bucket cells, and adds a cancelled context → error |
| P-MINIO (integration) | MinIO `ObjectExists` on a never-created physical bucket, and in single-bucket mode (sol F5) | `(false, nil)` for both |
| P-M1e | RC-510: `SetDocumentMetadata`, lookup error | `errors.Is(injected)`. No `UpdateMetadata` call |
| P-M2e | RC-510: `replaceDocumentMetadata`, lookup error | `errors.Is(injected)`. No `DeleteMetadata` and no `UpdateMetadata` call |
| P-M3e | RC-510: `replaceDocumentMetadata`; the first lookup succeeds (the record exists, the lease is held), then the **second** lookup inside `SetDocumentMetadata` fails (sol r2 R2-1) | `errors.Is(injected)`; `DeleteMetadata` ran; no `UpdateMetadata`. This pins the named window |
| P-Mx | RC-510: record exists and the lease is held → write; record absent → insert without a lease | Cite the existing L6 tests |

**Mutations** (record each one as killed):
- For every `…e` pin, revert its site so a probe error reads as absent (`exists, _ := …`). The pin must fail.
- For P-S3, map 403 to not-found in `isS3NotFound`.
- For P-C2, P-C3 and P-P1, re-add the probe with an injected error. The `Remove` call count must catch it.

## 5. Rebase rule

Add `L104` to `docs/develop/go_lab_rebase_prompt.md` in the same commit:

- the `Storage` interface has one existence probe, `ObjectExists`;
- a probe error never reads as "absent";
- the same holds for the metadata existence lookup (RC-510);
- a `Remove` of a possibly-absent object is unconditional, with no probe before it;
- an upstream merge that reintroduces `ObjExist`, or calls `ObjectExists` while ignoring its error, is held;
- it lists the pins.

Gap: the enterprise repository's `*_ee.go` cannot be checked from here. If any of it calls `ObjExist`, it stops
compiling under the `ee` tag. That is intended, but name it in the ledger.

## 6. Out of scope (RC-507 stays partly open)

These are RC-507's "Smaller" items. The register update after this unit is a **partial close**, and it names them:

- `MinioStorage.Remove` returns nil on `NoSuchBucket` (`minio.go:201-214`). So a purge against a misnamed bucket
  (`forkrun/purge.go:118-122`) closes with the object left behind: a leak, and a false success certificate.
  Changing `Remove` touches every remover (L44 `ReleaseFileObject` and others), so it is its own unit.
- `ObjectSize` and the lab-data `Stat` read a missing bucket as an absent object. Their callers skip work or fail
  closed (twin file, items 1-10).
- **New register candidate** (sol F1, pre-existing; the lead read the order). `clearParseResults`
  (`document_parse.go:459-499`) runs these steps in order:
  1. it purges fork output, resets the tasks and clears the counters;
  2. it reads the routing `variants` from the generated rows (`:484`);
  3. it deletes those rows (`:488`);
  4. only then does it run `deleteDocumentChunkImages` (`:491`) and `deleteSourceChunks`.

  An error after step 3, such as a `Search` or `Remove` error in step 4, returns. A retry then finds no generated
  rows, so `variants` is empty and `PublishDeleted` is skipped (`:496-498`): the document cleanup event is lost.
  It is registered as **RC-511** (`8c5e5c1a8`) and is not fixed in this unit. This unit **adds a trigger** for it:
  P1 now returns `Remove` errors that the old probe swallowed (D4, sol r2 R2-2). The RC-511 entry gets that
  note when this unit merges.

## 7. Verification

- `bash build.sh --test` on these packages, then the unit baseline:
  - `./internal/storage/...`
  - `./internal/service/document/...`
  - `./internal/service/chunk/...`
  - `./internal/service/file/...`
  - `./internal/service/dataset/...`
  - `./internal/service/...`
  - `./internal/agent/component/...`
- All-tags compile. The known failure is RC-497 only.
- Integration: `./internal/storage/...` against the lab MinIO (`TestMinioStorage_*`).
- `grep -rn 'ObjExist' internal cmd` returns nothing.
- Build the binary (LLD 20), then run `--help` for each mode.
