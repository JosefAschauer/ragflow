# RC-507 Go half and RC-510: implementation record (2026-12-06)

This implements design r3 (`design.md`) on branch `rc507/go`, in worktree `/home/jo/rf/ragflow_go-rc507`, from
`c1905fa8c`. The code, the pins and rebase rule L104 are commit `aa788abe1`. Nothing was pushed or deployed, and no
container was recreated.

## Impact checked

- **CodeGraph `callers`** was run on the full listing for each of: `ObjExist`, `ObjectExists`, `storeChunkImage`,
  `restoreChunkImage`, `removeChunkImage`, `deleteDocumentChunkImages`, `documentMetadataExists`,
  `SetDocumentMetadata` and `replaceDocumentMetadata`.
- **`ObjExist`:**
  - It has exactly 8 production callers: U1-U3, C1-C3, P1 and A1, as in design §1.
  - Its other callers are test fakes, test assertions and `MockStorage`. `MockStorage` has no references.
  - A literal grep found no tagged or out-of-index caller.
  - The one hit outside the code is `forkindex/enrichment.go:423`, a comment about the fork's Python `obj_exist`.
  - Its signature changes nowhere else.
- **`ObjectExists`:** the signature is unchanged, so no existing caller is affected.
- **`SetDocumentMetadata`:** the signature is unchanged; the new error appears at these writers:
  - `docStateSvc` (an interface), from `mergeDocMetadata`, `replayForkMetadata` and `applyBuiltInMetadata`. Their
    callers log a warning and go on (design D5).
  - `writeSyncMetadata`, from `sync_document.go:173,264,423`. It returns the error, as it already does for an
    `UpdateMetadata` error.
  - `patchDocumentMetadata`. Its caller `BatchUpdateDocumentMetadatas` (`document_metadata.go:722`) logs the error,
    skips the document and does not count it as updated, which is the existing route.
  - `replaceDocumentMetadata`. It is called from `document_dataset_update.go:446` and `fork_document_update.go:550`,
    and returns the error.
- **`documentMetadataExists`:** the two callers named above, and no others.
- **Serena:** not run, a gap against the brief. No Serena route was available in this session. CodeGraph and the
  literal grep agree on every site. A callback or method value of the deleted method would no longer compile, and the
  all-tags compile shows none, so none survives.

## What changed, per site

| Id | File | Change |
|---|---|---|
| D1 | `storage/types.go`, `minio.go`, `s3base.go` (S3 and OSS), `gcs.go`, `memory.go` | `ObjExist` deleted from the interface and from all four backends. The `ObjectExists` doc comment says a probe error is never "absent" (D3) |
| U1 | `document_upload.go` `UploadLocalDocuments` | The probe error ends the placement loop. The file goes to `errMsgs` as `<name>: check storage path <loc>: <err>`, then `continue`. No `Put` |
| U2 | `document_upload.go` `copyDocumentToDataset` | Returns `"copy-failed"` and `check storage path <loc>: %w`. No `Copy` |
| U3 | `document_upload.go` `UploadWebDocument` | Returns `CodeServerError` and `check storage path <loc>: %w`. No `Put` |
| C1 | `chunk.go` `storeChunkImage` | Returns `chunkImagePrior{}` and the probe error before any `Get` or `Put`. Contract comment rewritten (D3) |
| C2 | `chunk.go` `restoreChunkImage` | Probe deleted. An unconditional `Remove`, whose error goes to the existing log |
| C3 | `chunk.go` `removeChunkImage` | Probe deleted. An unconditional `Remove`, whose error is returned |
| P1 | `document_parse.go` `deleteDocumentChunkImages` | Probe deleted. An unconditional `Remove`, whose error is returned |
| A1 | `document_artifact.go` `GetDocumentArtifact` | Returns the probe error, so the handler answers `CodeExceptionError`. `ErrArtifactNotFound` is kept for a true miss |
| D5 | `metadata_lock.go`, `document_metadata.go` | `documentMetadataExists` returns `(bool, error)`. The "counts as absent" line and its warning are removed. `SetDocumentMetadata` and `replaceDocumentMetadata` return `check stored metadata: %w` before any record write |
| §3 | `ingestion/testutil/mocks.go` | The `MockStorage` type, its constructors and the `time` import are deleted |

## Test fakes and helpers (design §3)

- **`chunkImageStorage`** (`chunk_test.go`):
  - `ObjExist` deleted, and an `existsErr` field added.
  - `TestRemoveChunkImageSkipsMissingObject` became `TestRemoveChunkImageRemovesWithoutProbing` (P-C3). It expects
    one `Remove` call for a missing object.
- **`faultStorage`** (`chunk_image_restore_test.go`): gained an `ObjectExists` override with `existsErr`, and a `gets`
  counter.
- **`fakeUploadStorage`** (`document_test.go`):
  - `ObjectExists` is inlined, and `ObjExist` deleted.
  - Added:
    - an `existsErr` map keyed by bucket and key;
    - a `probed` key log and a `puts` key log;
    - `removeErr` and `removeCalls`.
- **`fakeStorage`** (`file_test.go`): `ObjectExists` inlined, and `ObjExist` deleted.
- **`copySpyStorage`** (`file2document_copy_test.go`):
  - Gained an `ObjectExists` override with an `existsErr` map and a `probed` log. It records only while a fault map is
    set, so the concurrent link tests are untouched.
  - **Deviation:** design §3 lists `fakeUploadStorage` as U2's fake, but U2's fixture (`linkFixture`) uses
    `copySpyStorage`. The P-U2e fault therefore lives there.
- **`objectGuardStorage.Copy`** (`linked_file_repair_test.go`): the guard uses `ObjectExists` and reports a probe
  error with `t.Errorf`. It does not call `t.Fatalf`, which must not run outside the test goroutine.
- **Assertion uses:** every listed file moved to a per-package unexported test helper, `objectPresent(t, store,
  bucket, key)`, which fails the test on a probe error. It is defined in:
  - `storage/memory_test.go`;
  - `document_test.go`;
  - `file_delete_test.go`;
  - `crud_delete_test.go`;
  - `skill_space_parent_lock_test.go`;
  - `code_exec_artifact_test.go`;
  - `chunk_image_restore_test.go`.

  `TestMinioStorage_TenantID` drops its tenant argument; `MinioStorage` ignores the tenant ID.
- **Tests of `ObjExist` itself:**

  | Before | After |
  |---|---|
  | `TestMemoryStorage_ObjExist` | `TestMemoryStorage_ObjectExists`; it keeps the sibling-key and sibling-bucket cells |
  | `TestMinioStorage_ObjExist` | `TestMinioStorage_ObjectExists`, with a sibling-key cell added |
  | `TestOSSStorageObjExistDistinguishesPresent` | `TestOSSStorageObjectExistsDistinguishesPresent` |

## Shape table (input shape × site, one pin per cell)

| Site | exists | absent | probe error (occupied key) | `Remove` error |
|---|---|---|---|---|
| U1 | P-U1x `TestUploadLocalDocumentsPlacesPastAnOccupiedKey` | every existing upload test | P-U1e `TestUploadLocalDocumentsRefusesAFileWhoseProbeFails`, in a two-file batch | n/a |
| U2 | P-U2x, cited: `TestLinkDatasetFileSkipsAnUnnamedObjectInTheTarget` | `TestLinkDatasetFileWritesItsOwnRows` | P-U2e `TestCopyDocumentToDatasetFailsWhenTheProbeFails` | n/a |
| U3 | P-U3x `TestUploadWebDocumentPlacesPastAnOccupiedKey` | (the P-U3x run after attempt 0) | P-U3e `TestUploadWebDocumentFailsWhenTheProbeFails` | n/a |
| C1 | P-C1x, cited: `TestStoreChunkImageMergesExistingImage` (append), `TestStoreChunkImageReplaceOverwritesExistingImage` | `TestUpdateChunkRefusalRestoresTheImageObject` U2/U5 (`Put`) | P-C1e `TestStoreChunkImageFailsWhenTheProbeFails`: `storeChunkImage` ×2 modes, `UpdateChunk` ×2 modes, `AddChunk` | n/a |
| C2 | (prior existed: `Put` back, `TestUpdateChunkRefusalRestoresTheImageObject` U1/U4) | P-C2 `TestAddChunkRestoreRemovesWithoutProbing`, "probe failing at restore" (the object is present, the probe would fail) | the same cell | P-C2, "remove error is logged" (zap observer) |
| C3 | P-C3 `TestRemoveChunkImageRemovesWithoutProbing`, "present object" | P-C3, "missing object" (one `Remove`) | P-C3, "present object, failing probe" | cited: `TestUpdateChunkMarksWikiDirtyWhenImageRemovalFails` |
| P1 | P-P1 `TestDeleteDocumentChunkImagesRemovesWithoutProbing`, second chunk | P-P1, first chunk: missing, and the loop goes on | P-P1: a probe of the stored image would fail | P-P1, "remove error" (returned) |
| A1 | `TestGetDocumentArtifact_AuthGate` case 0 | P-A1x `TestGetDocumentArtifactMissingIsNotFound` | P-A1e `TestGetDocumentArtifactReturnsTheProbeError` | n/a |
| M (Set) | P-Mx, cited: `TestSetDocumentMetadataMergesMetadataRow` (lease held, write); `TestSetDocumentMetadataRefusesReplacementWithoutLease` (no lease, refused) | P-Mx, cited: `TestSetDocumentMetadataInsertsAbsentRecordWithoutLock` | P-M1e `TestSetDocumentMetadataFailsWhenTheLookupFails` | n/a |
| M (replace) | `TestReplaceDocumentMetadataChecksLeaseBeforeDelete` | n/a | P-M2e `TestReplaceDocumentMetadataFailsWhenTheLookupFails`; second lookup: P-M3e `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails` | n/a |
| S3/OSS backend | `TestOSSStorageObjectExistsDistinguishesPresent` | P-S3, "missing" (`NoSuchBucket`) and "missing, bodyless HEAD 404" | P-S3, "unavailable" (500) and "forbidden, bodyless HEAD 403" | n/a |
| GCS backend | P-GCS, "present" | P-GCS, "missing object" and "missing bucket" (both 404) | P-GCS, "forbidden" (403, not retried) | n/a |
| Memory backend | P-MEM | P-MEM (sibling key, sibling bucket) | P-MEM, cancelled context | n/a |
| MinIO backend (integration) | `TestMinioStorage_ObjectExists` | `TestMinioStorage_ObjectExists` (missing key, sibling key); P-MINIO `TestMinioStorage_ObjectExistsOnANeverCreatedBucket` (default and single-bucket modes) | not drilled (no fault seam against a real server) | n/a |

Each probe-error pin occupies the probed key and asserts that nothing was written and the occupant's bytes are
unchanged. It also asserts that the probed key is the expected one (sol F4):
- the `probed` log of `fakeUploadStorage`, `copySpyStorage` or `faultStorage` (P-U1e, P-U2e, P-U3e, P-A1e, P-C1e);
- the `id` filter of every `SearchMetadata` call (P-M1e, P-M2e, P-M3e).

## Pin → mutant → result

Each mutant is a copy of the production file, overlaid read-only into the builder with
`BUILDER_EXTRA="--mount …,readonly"`. The worktree source was never edited for a mutant. Each mutant ran under
`go-lab-test.sh <pkg> -run '<pin>' -v`.

| Mutant | Mutation | Pin | Result |
|---|---|---|---|
| U1 | `exists, _ = ObjectExists(…); !exists` (the error reads as absent) | P-U1e | killed (`errMsgs = []`) |
| U2 | `if err != nil` at the probe → `if false` | P-U2e | killed |
| U3 | the same at the U3 probe | P-U3e | killed |
| C1 | the same at the C1 probe | P-C1e | killed; all 5 subtests fail |
| A1 | the same at the A1 probe | P-A1e | killed |
| MSet | the same at the `SetDocumentMetadata` lookup | P-M1e, P-M3e | both killed |
| MRep | the same at the `replaceDocumentMetadata` lookup | P-M2e | killed |
| S3 | `isS3NotFound` also maps `Forbidden` / `403` | P-S3 | killed by the "forbidden, bodyless HEAD 403" cell, whose code is `api error Forbidden` |
| GCS | `ObjectExists` reads every error as `(false, nil)` | P-GCS | killed by "forbidden" |
| GCSb | the not-found mapping removed (every error returned) | P-GCS | killed by "missing object" and "missing bucket" |
| MEM | a cancelled context answers `(false, nil)` | P-MEM | killed |
| C2a | a probe re-added before the restore `Remove`, with the error read as absent | P-C2 | killed (`removes` 0) |
| C2b | the same probe, returning the error | P-C2 | killed |
| C3a | a probe re-added before `Remove`, with the error read as absent | P-C3 | killed |
| C3b | the same probe, returning the error | P-C3 | killed |
| P1a | a probe re-added before `Remove`, with the error read as absent | P-P1 | killed |
| P1b | the same probe, returning the error | P-P1 | killed |
| U1x | the placement loop always breaks at attempt 0 | P-U1x | killed |
| U3x | the same for U3 | P-U3x | killed |
| MINIO (integration) | the `NoSuchKey`/`NoSuchBucket` mapping removed from `MinioStorage.ObjectExists` | P-MINIO, `TestMinioStorage_ObjectExists` | killed. Lab MinIO answers `The specified bucket does not exist` for a never-created bucket |

The mutants ran on the final pin set. The probed-key assertions were added to P-C1e and P-M1e/M2e/M3e after the first
mutant pass. The C1, MSet, MRep, C2a and C2b mutants were rerun on them and were killed again. A gofmt blank line in
`chunk_test.go` came after the first pass, and the chunk and document packages were rerun green.

## Verification (design §7)

Every Go run went through `docker/go-lab-test.sh`, which calls `build.sh --test`. Each run used
`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm`, whose office_oxide 0.1.16 matches `go.mod`, and held the
`build-u2adm/.unit.lock` flock.

| Check | Command | Result |
|---|---|---|
| Package tests | `./internal/service/... ./internal/agent/component/... ./internal/ingestion/testutil/... ./internal/storage/...` | rc=0; every package `ok`, including service, chunk, dataset, document, file, agent/component, ingestion/testutil and storage |
| Unit baseline | `./...` | rc=0, 169 `ok` lines (two are the native `deepdoc/native` lines), 0 FAIL. The lead's prc267 baseline was 168 |
| All-tags compile | `-tags cgo,static,integration,manual,e2e,linux -run XXX_none ./internal/... ./cmd/...` | rc=1, from RC-497 only (see below); 163 `ok` |
| Integration, storage | `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private`, `RAGFLOW_GO_TAGS=integration`, `./internal/storage/... -v` | `ok ragflow/internal/storage`. See below |
| Grep gate | `grep -rn 'ObjExist' internal cmd` | empty (rc=1) |
| gofmt | `gofmt -l` over the changed Go files | clean |
| Binary | `bash build.sh --go`, worktree mounted read-only, `bin` at `build-u2adm/bin-rc507` | rc=0; `readelf -p .comment`: `Linker: Ubuntu LLD 20.1.8`; `ragflow_server` sha256 prefix `4c606ffbf60074bd` |
| Help per mode | `docker run --rm --network none --read-only … --entrypoint /b/ragflow_server ragflow-go-lab-app:local <mode> --help` | `--api`, `--admin`, `--ingestor` and `--syncer` each exit 1 with their `Usage:` text, which is the intended help exit |

The all-tags failure is RC-497:

```
internal/ingestion/task/pipeline_e2e_test.go:75:44: not enough arguments in call to elasticsearch.NewEngine
internal/ingestion/task/pipeline_e2e_test.go:99:39: not enough arguments in call to infinity.NewEngine
```

The integration run:

- **Overlay:** a scratchpad copy of `conf/service_conf.yaml` was mounted read-only. Its MinIO host was `minio-go:9000`,
  the lab container `ragflow-go-stack-minio-go-1`, with the credentials from the lab secret files. The copy was
  deleted after the run.
- **Results:**
  - all 33 `TestMinioStorage*`, `TestNewMinioStorage*` and `TestS3StorageCopyIntoMissingBucket` tests PASS, and none
    SKIP;
  - `TestMinioStorage_ObjectExistsOnANeverCreatedBucket` PASS (P-MINIO).
- **Exit code:** rc=1 comes from the native step, the `deepdoc/native` integration tests with their gitignored
  `testdata/*.png` missing, which is the known exit.
- **Lab data written:** the existing tests created test buckets in lab MinIO. Their cleanup uses the cancelled
  `t.Context()`, a pre-existing behaviour, so some buckets may remain: `test-bucket`, `test-copy-*` and `test-multi-*`.
  No production service was touched.

## Gaps and notes

- **The GCS `ErrBucketNotExist` branch in `ObjectExists` is unreachable through `Object.Attrs`.** In storage v1.63.0,
  `formatObjectErr` (`storage.go:2880`) maps every 404 to `ErrObjectNotExist`. P-GCS pins a missing-bucket 404 as
  `(false, nil)` through that path. The branch stays as defensive code; no cell can drive it.
- **The MinIO probe-error cell has no fault seam against a real server.** The pins cover the call sites through fakes
  and the S3, GCS and Memory backends. The MinIO error mapping is pinned only by the integration mutant above.
- **The `ee` build cannot be checked from here** (design §5). Any enterprise `ObjExist` caller stops compiling, which
  is intended. This belongs in the ledger checkpoint.
- **D4 and D5 behaviour changes are as designed, and belong in the ledger:**
  - Uploads fail closed on a probe error, including S3, OSS or MinIO credentials without list permission.
  - P1 now returns `Remove` errors the old probe swallowed. This adds a trigger for RC-511, and the RC-511 entry gets
    that note on merge.
  - A metadata lookup error drops the write: ingestion logs it and continues, sync and dataset updates return it.
- **Residual risks from design r3:**
  - R2-1: the delete-then-write window, pinned by P-M3e.
  - R2-2: the RC-511 trigger.
- **Unrelated findings, not investigated:**
  - `UploadWebDocument` with the name `web.pdf` stored `webpdf.pdf`: the sanitiser drops the dot. The pins use the
    name `web`.
  - Lab MinIO answers `NoSuchBucket` (`The specified bucket does not exist`) for a never-created bucket. Design §1
    says minio-go maps it to `NoSuchKey`. Both codes are mapped, so the result is the same.
- **Unit baseline:** 169 `ok` here against the lead's 168 on `prc267/go`. No base count was taken on `c1905fa8c`.
- **Not done here (out of scope, design §6):** the RC-507 "Smaller" items. These are `MinioStorage.Remove` on
  `NoSuchBucket`, and `ObjectSize` / `Stat` reading a missing bucket as an absent object.

## Diff review r1 (sol, 2026-12-06): SHIP WITH FIXES

Record: `diff_sol_r1.md`. The production code has no defects.

- **F1** (L104 wording) is applied by the lead. The rule now:
  - says "before any storage write or object read";
  - names the pre-probe folder row and the input read;
  - names the R2-1 second-lookup window (P-M3e) as the accepted exception.
- **F2-F5** are optional pin-tightening NITs, left open as recorded gaps:
  - **F2:** P-U1e does not assert that `puts` holds only the succeeding file.
  - **F3:** the cited P-U2x test does not assert the `a(1).pdf` location.
  - **F4:** P-P1 counts `Remove` calls but does not check their keys; a re-added probe whose result is ignored
    would pass.
  - **F5:** P-S3 does not pin the probed key. The P-MINIO default-mode case tests a never-created bucket only while
    `minio.bucket` is empty, which is its value in `conf/service_conf.yaml`.

  None of these signals a regression. Each design mutant is still killed.

## Commit IDs re-authored (2026-12-06)

Between 02:10 and about 03:00 UTC, a prod gate run wrote a test identity ("Rebase Test") into the shared
`.git/config`. The commits below picked it up. They were re-authored by plumbing: the trees, messages and author
dates are unchanged, and nothing had been pushed.

The review records (`design_sol_r1.md`, `design_sol_r2.md`, `diff_sol_r1.md`) keep the IDs they were written
against. Map:

| Old | New | Branch |
|---|---|---|
| `f961cbac4` | `b62d9e152` | `rc507/go`, design r1 |
| `cc84fd3d8` | `06d480366` | `rc507/go`, design r2 |
| `46ab9b700` | `c1905fa8c` | `rc507/go`, design r3 |
| `b67ff4366` | `aa788abe1` | `rc507/go`, fix |
| `fec76aa23` | `4b3344dff` | `rc507/go`, implementation record |
| `b8b673654` | `7a82f705d` | `rc507/go`, diff review r1 (its author was already correct; re-parented only) |
| `8e690ead8` | `e4f6bccad` | `spike/go-qdrant-rc1`, RC-503 |
| `8c5e5c1a8` | `605130b6d` | `spike/go-qdrant-rc1`, RC-510 and RC-511 |
