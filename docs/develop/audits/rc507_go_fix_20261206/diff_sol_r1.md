# RC-507 Go fix: diff review, sol round 1 (2026-12-06)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0), findings verified in-model against the code.
Scope: `git diff 46ab9b700 b67ff4366` in /home/jo/rf/ragflow_go-rc507 (branch rc507/go). Read-only; no builds or tests run.
Raw Codex output: session scratchpad (not retained).

## Impact checked

CodeGraph CLI (`callers`, plus Codex's `impact`/`callees`), index initialised and current. Serena not run (same gap
as the implementer); callback sites checked by literal grep only.

| Symbol | Callers / readers found |
|---|---|
| `Storage.ObjExist` (deleted) | no remaining reference in `internal`, `cmd`, tests or docs outside audits/register/L104 (grep); `MockStorage` / `NewMockStorage` unreferenced |
| `Storage.ObjectExists` | U1-U3, C1, A1 (this diff); pre-existing: `admin/user_delete.go:387`, `forkrun/store.go:150`, `forkindex/enrichment.go:447`, `file/file_folder.go:942`, `linked_file_repair.go:537,541,745,762`, `dataset/crud.go:569`, `dao/file_object.go:227` |
| backend `ObjectExists` (MinIO, s3Base/OSS, GCS, Memory) | interface; missing object/bucket -> (false, nil), else error (read) |
| backend `Remove` (all four) | nil on missing object or bucket (MinIO NoSuchKey/NoSuchBucket, S3 isS3NotFound, GCS ErrObjectNotExist/ErrBucketNotExist, Memory) |
| `UploadLocalDocuments` | handler `uploadLocalDocuments` (`handler/document.go:1110`) |
| `copyDocumentToDataset` | `linkDatasetFile`; MySQL integration tests |
| `UploadWebDocument` | handler `uploadWebDocument` (`handler/document.go:1211`) |
| `storeChunkImage` | `AddChunk`, `UpdateChunk` |
| `restoreChunkImage` | `AddChunk` (chunk.go:1603), `UpdateChunk` (chunk.go:1324) |
| `removeChunkImage` | `UpdateChunk` (chunk.go:1356) |
| `deleteDocumentChunkImages` | `clearParseResults` (document_parse.go:491) |
| `GetDocumentArtifact` | handler `GetDocumentArtifact` (`handler/document.go:271`): non-sentinel error -> `CodeExceptionError` |
| `documentMetadataExists` | `SetDocumentMetadata` (:65), `replaceDocumentMetadata` (:556) |
| `SetDocumentMetadata` | `replaceDocumentMetadata`, `patchDocumentMetadata`, `writeSyncMetadata`, ingestion `docStateSvc` (`mergeDocMetadata`, `applyBuiltInMetadata`, `replayForkMetadata`) |
| `replaceDocumentMetadata` | `UpdateDatasetDocument`, fork update `BeforeWrites` |

## Question answers

1. **Production correctness: clean.** All 13 production files match design §2 (U1-U3, C1-C3, P1, A1, D3) and D5. Every
   new probe returns its error before any `Put`/`Copy`/`Get`/record write; U2, U3 and D5 wrap with `%w`, C1 and A1
   return the error unwrapped, so `errors.Is` holds. U1: `filename, err := ...` at document_upload.go:74 declares a
   per-iteration `err` in the loop body; the probe loop always assigns it at least once, the `break` covers both error
   and absent, the post-loop `err != nil` check records `errMsgs` and `continue`s; nothing after the outer loop reads
   `err`. No write or remove is reachable on a probe error.
2. **Pins:** each `...e` pin occupies the probed key, injects the cause, asserts `errors.Is` (or the text in
   `errMsgs`), the probed key, no write and intact occupant. Each would fail under the design's `exists, _ :=` mutant
   (checked by reading). Residual weaknesses are F2-F5 (all NIT).
3. **Fake conversions: clean.** Every `objectPresent` helper `t.Fatalf`s on a probe error; `objectGuardStorage.Copy`
   reports a probe error with `t.Errorf`; `fakeUploadStorage`, `chunkImageStorage`, `faultStorage`, `copySpyStorage`
   and `file.fakeStorage` keep their steering on `ObjectExists`. Deleted `MockStorage` had no references and did not
   implement the interface.
4. **L104:** accurate on the probe contract, the deleted `ObjExist`, the three probe-free `Remove` sites and the pin
   list; two sentences overstate (F1).
5. **GCS gap: confirmed.** storage@v1.63.0 `ObjectHandle.Attrs` (storage.go:1051) -> `httpStorageClient.GetObject`
   (http_client.go:477-503) returns `formatObjectErr(err)`, which wraps every 404 in `ErrObjectNotExist`
   (storage.go:2880-2887); `ErrBucketNotExist` comes only from `formatBucketError` (storage.go:2891). gRPC path the same
   (grpc_client.go ~663). `ShouldRetry` (invoke.go:192-207) does not retry 403, so the P-GCS forbidden cell answers at once.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | SHOULD-FIX (doc) | docs/develop/go_lab_rebase_prompt.md:4452-4457 | L104 says the metadata callers "return the error before any record write", but `replaceDocumentMetadata`'s second lookup (inside `SetDocumentMetadata`) fails after `DeleteDocumentAllMetadata` already ran: the accepted R2-1 window that P-M3e pins. It also says the upload loops return "before any write or read", while `ensureKBFolder` (folder row) and the input read precede the probe (D4, accepted). | Reword: "before the object write / before `UpdateMetadata`", and name the R2-1 window as the one exception. | VERIFIED |
| F2 | NIT | internal/service/document/existence_probe_test.go:107 | P-U1e only forbids a `Put` to `fail.pdf`; it does not assert `store.puts` holds only `kb-probe/ok.pdf`. Only a contrived mutant (Put to a suffixed key, then still report the probe error) would pass; the design's mutant fails. | Optionally assert `puts == [kb-probe/ok.pdf]`. | VERIFIED |
| F3 | NIT | internal/service/document/file2document_copy_test.go:735-745 | The cited P-U2x test (`TestLinkDatasetFileSkipsAnUnnamedObjectInTheTarget`) asserts only `Location != "a.pdf"`, not attempt 1 (`a(1).pdf`). | Optionally assert the exact attempt-1 key. | VERIFIED |
| F4 | NIT | existence_probe_test.go:287; chunk_test.go:1667-1691; chunk_image_restore_test.go:364 | P-P1 counts two `Remove` calls without checking their keys; P-C2/P-C3/P-P1 do not assert zero `ObjectExists` calls, so a re-added probe whose result is discarded would pass (behaviourally harmless). The design's mutation (re-add the probe, skip on error/absent) is caught. | Optionally record removed keys and assert `probed` empty. | VERIFIED |
| F5 | NIT | internal/storage/s3_test.go:382-387; internal/storage/minio_test.go:302-322 | P-S3's transport answers every path alike, so it does not pin the probed key; P-MINIO's "default mode" cell inherits `config.Bucket` from the service config, so it tests the never-created physical bucket only when `minio.bucket` is empty (it is in `conf/service_conf.yaml` and the template default; the implementer's MINIO mutant was killed, so it ran in default mode). | Optionally assert the request path in P-S3 and force `config.Bucket = ""` in the default cell. | VERIFIED |

Rejected: Codex's claim that L104 conflicts with L44 (`dao.ReleaseFileObject` probes before `Remove`). L104's "held"
sentence is scoped to "one of these `Remove` calls" (the three named chunk-image sites), so L44 is untouched.

## Verified clean

- `grep -rn ObjExist internal cmd` empty; no tagged test references the deleted symbols.
- Backend `ObjectExists` semantics for MinIO (NoSuchKey/NoSuchBucket), s3Base/OSS (`isS3NotFound`), GCS, Memory
  (`ctx.Err()` -> error); every backend `Remove` nil on missing object or bucket, so C2/C3/P1 lose nothing.
- `GetDocumentArtifact` probe error reaches the handler's default branch (`CodeExceptionError`), not "not found".
- Probe-error mutants for U1, U2, U3, C1, A1, M1, M2/M3 fail their pins by reading.

## Tests touched

existence_probe_test.go (new), chunk_image_restore_test.go, chunk_test.go, document_test.go, file2document_copy_test.go,
linked_file_repair*_test.go, cleanup_file_key_test.go, crud_delete_test.go, crud_visual_graph_delete_test.go,
file_delete_test.go, file_test.go, skill_space_parent_lock_test.go, code_exec_artifact_test.go, storage
{gcs,memory,minio,oss,s3}_test.go; testutil/mocks.go `MockStorage` deleted. Not run here (read-only).

## Verdict

SHIP WITH FIXES: production code ships as is; F1 is a two-sentence L104 wording fix. F2-F5 are optional pin
tightenings, no regression risk.
