# RC-507 Go half: existence probes fail closed (design r1, 2026-12-06)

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
| C2 | `Remove` | nil | return the error into the existing log. No `Remove`; the object stays as a logged orphan |
| C3 | `Remove` | nil | return the error. No `Remove`; the caller answers "Failed to remove chunk image" |
| P1 | `Remove` | skip | `cancel()`, then return the error wrapped with the key. The source chunks are not deleted; a repeat is safe |
| A1 | `Get` | `ErrArtifactNotFound` | return the error, so the handler answers `CodeExceptionError` and not "not found" |

C2 note: when `prior.existed` is false and the probe fails, keeping the object is the safe choice. After D2, C1
records `existed` truthfully, so the probe here only decides between "nothing to remove" and an orphan.

**D3. Comments.** Rewrite the `storeChunkImage` contract (`chunk.go:1942-1944`): a probe error fails the store, and
the store then writes nothing. Also fix the `ObjectExists` doc comment in `types.go`.

**D4. Behaviour changes to state:**

| Change | Before | After |
|---|---|---|
| Transient stat error during placement (U1-U3) | Overwrote the object at the occupied key | The upload or copy fails |
| S3 or OSS credentials without `s3:ListBucket` (a HEAD on a missing key answers 403) | Read as free | Fails every upload |

Failing closed is intended. Name it in the ledger checkpoint. Lab MinIO uses root credentials, so the lab is not
affected.

## 3. Test fakes and assertion helpers

These are classified up front. A leftover `ObjExist` method on a fake still compiles once the interface method is
deleted, but it no longer steers anything.

**Fakes that steer a moved site** (move the steering to `ObjectExists`, then delete their `ObjExist`):

| Fake | File | Steers | Fault to add |
|---|---|---|---|
| `chunkImageStorage` | `chunk/chunk_test.go:2371` | C1, C3 | an `existsErr` field |
| `faultStorage` | `chunk/chunk_image_restore_test.go` | C1, C2 | an `existsErr` (or per-call) fault on `ObjectExists` |
| `fakeUploadStorage` | `document/document_test.go:138` | U1-U3, P1 | inline its `ObjectExists` (today it delegates to `ObjExist`); add an injectable error per key |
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

`internal/ingestion/testutil/mocks.go:135` `MockStorage.ObjExist(bucket, fnm, …)` takes no `ctx`, so it does not
implement `storage.Storage`. Delete the method if nothing calls it (check), and keep the rest of the mock.

## 4. Pins (one per cell; the probe-error cells are new)

Each probe-error pin injects the error **with the key occupied** where the site writes or removes. It asserts:

- no write or remove was issued;
- the original bytes are intact;
- the error is surfaced in the site's way (D2).

| Pin | Cell | Asserts |
|---|---|---|
| P-U1e | U1 probe error | The file is in `errMsgs`, no `Put`, the occupant's bytes are unchanged, and no document row |
| P-U1x | U1 attempt 0 exists, attempt 1 absent | Places at attempt 1. Cite the existing test if one covers it |
| P-U2e | U2 probe error | Returns `copy-failed`, no `Copy`, the destination occupant is unchanged |
| P-U3e | U3 probe error | `CodeServerError`, no `Put`, the occupant is unchanged |
| P-C1e | C1 probe error, append and replace | The error is returned, no `Get`, no `Put`, the stored image is unchanged, and the caller's restore does not run (zero prior) |
| P-C1x | C1 exists (append merges) and absent (`Put`) | Cite the existing tests |
| P-C2e | C2 prior absent, probe error | The object is not removed and the error is logged. Drive it through `AddChunk` with a refused insert |
| P-C3e | C3 probe error | Returns the error, no `Remove` |
| P-P1e | P1 probe error | Returns the error, no `Remove`, `deleteSourceChunks` not reached. Context hygiene is visible only as no leak; the pin asserts the return |
| P-A1e | A1 probe error | A non-`ErrArtifactNotFound` error, and `Get` not called |
| P-S3 | `TestS3StorageExistenceChecksDistinguishMissingFromFailure` | Add cells: a bodyless HEAD 404 → `(false, nil)`; 403 → error |
| P-MEM | Memory | The rewritten `ObjectExists` test keeps the sibling-key and sibling-bucket cells |

**Mutation** (record each as killed). For every `…e` pin, revert its site to `exists, _ := ObjectExists(...)`, so an
error reads as absent. The pin must fail. For P-S3, map 403 to not-found in `isS3NotFound`.

## 5. Rebase rule

Add `L104` to `docs/develop/go_lab_rebase_prompt.md` in the same commit:

- the `Storage` interface has one existence probe, `ObjectExists`;
- a probe error never reads as "absent";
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
