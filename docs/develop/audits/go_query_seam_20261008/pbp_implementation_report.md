# Plan-before-purge: implementation report

Plan: `plan_before_purge_plan_v2.md`, amended by `plan_before_purge_plan_v2_1.md` and `plan_before_purge_plan_v2_2.md`.
Each step appends its own section.

## Implementation: step 2

Scope: §7 step 2, `storage.ObjectSizer` on the five backends (v2 §2.1.4, v2.1 A9) and the `fork_sidecar.admit`
config block (v2 §2.2.3, §4.5). Base `506ca695f`, not committed. Not touched: `vision_sidecar/`,
`internal/ingestion/`, `internal/forkquery/labdata/`, `internal/service/`.

### Files

| File | Change |
|---|---|
| `internal/storage/types.go` | `ObjectSizer { ObjectSize(ctx, bucket, name string) (size int64, exists bool, err error) }` beside `Storage` (not added to it). Compile-time assertions for `*MinioStorage`, `*S3Storage`, `*OSSStorage`, `*GCSStorage`, `*MemoryStorage` in this untagged file (`minio_test.go` is `integration`-tagged and would not see them). |
| `internal/storage/minio.go` | `ObjectSize`: `resolveBucketAndPath` + `StatObject`, as `ObjectExists`. `NoSuchKey`/`NoSuchBucket` → `(0, false, nil)`; other errors returned; `info.Size < 0` is an error. |
| `internal/storage/s3.go` | `ObjectSize`: `resolveBucketAndPath` + shared `headObjectSize`. `headObjectSize` (S3 and OSS): `HeadObject`, `isS3NotFound` → `(0, false, nil)`, other errors returned. `headObjectContentLength`: nil or negative `ContentLength` is an error, never 0 (A9). |
| `internal/storage/oss.go` | `ObjectSize`: `resolveBucketAndPath` + `headObjectSize`, as its `ObjectExists` (A9.1). |
| `internal/storage/gcs.go` | `ObjectSize`: `Attrs`, with no address resolution, as its `ObjectExists`. `ErrObjectNotExist`/`ErrBucketNotExist` → `(0, false, nil)`; a negative size is an error. |
| `internal/storage/memory.go` | `ObjectSize`: context check, `len` of the stored bytes; a missing bucket or key → `(0, false, nil)`. |
| `internal/storage/object_size_test.go` (new) | The six storage pins below (no build tag, no service). |
| `internal/server/config/fork_sidecar_config.go` | `ForkSidecarConfig.Admit ForkAdmitConfig` (`Workers`, `Queue`, `StartupBudget`, `Timeout`, `MaxRSSBytes`, `Enabled()`); `parseForkAdmit`, strict like `parseForkQuery`; workers > 0 without `python`/`dir` fails start-up. Named default constants `defaultForkAdmit{Workers,Queue,StartupBudget,Timeout,MaxRSSMiB}`. |
| `internal/server/config/fork_sidecar_config_test.go` | `TestParseForkAdmitConfig`. |

The factory returns the raw backend (`storage_factory.go` `initMinio`/`initS3`/`initOSS`/`initGCS` store the
`*XStorage` from `NewXStorage` directly in `f.storage`; `NewMemoryStorage` returns `*MemoryStorage`), so a type
assertion on `GetStorage()` sees `ObjectSizer`. A grep for `ObjectExists` method bodies finds three test doubles
outside `internal/storage` (`fakeStorage` in `service/file`, `fakeUploadStorage` in `service/document`,
`chunkImageStorage` in `service/chunk`); a double that embeds the `Storage` interface would not show there, and it too
lacks `ObjectSize` and fails closed the same way. `fakeUploadStorage` gains it in step 3a (§4.2), outside this step.

### Config `fork_sidecar.admit`

Keys: `workers` (int ≥ 0), `queue` (int ≥ 0), `startup_budget` and `timeout` (positive duration strings),
`max_rss_mib` (int ≥ 1). Any other key, including `endpoints`, `max_content_length` and `max_rss_bytes`, is refused.

| Constant | Value | Source |
|---|---|---|
| `defaultForkAdmitWorkers` | 1 | plan §2.2.3 |
| `defaultForkAdmitQueue` | 8 | plan §2.2.3 |
| `defaultForkAdmitStartupBudget` | 30 s | **awaits step 0 (M4)**; floor of max(30 s, 3 × cold start) |
| `defaultForkAdmitTimeout` | 10 s | **awaits step 0 (M4)**; floor of max(10 s, 20 × max per-document wall × documents per frame) |
| `defaultForkAdmitMaxRSSMiB` | 2048 | **awaits step 0 (M4)**; placeholder, not measured (rule: 1.5 × max RSS after the calls, rounded up to 64 MiB) |

`AdmitBudget` (proposed 60 s) is not part of the config: the plan places it as a `forkrun` package `var` that tests
override (v2 §2.3 step 2, §4.2), which is step 3 in `internal/ingestion/forkrun`.

### Tests

Command (in the pinned offline builder): `bash builder-test.sh ./internal/storage/... ./internal/server/config/
-count=1 -v`, log `pbp-s2-final.log` (session scratchpad). Exit 0, 49 PASS, 0 FAIL. Output lines:

```
--- PASS: TestObjectSizeS3Storage (0.00s)
--- PASS: TestObjectSizeOSSStorage (0.00s)
--- PASS: TestObjectSizeTreatsANilContentLengthAsAnError (0.00s)
--- PASS: TestObjectSizeMinioStorage (0.02s)
--- PASS: TestObjectSizeGCSStorage (0.00s)
--- PASS: TestObjectSizeMemoryStorage (0.00s)
ok  	ragflow/internal/storage	0.039s
--- PASS: TestForkSidecarChatModelDefaultsToStub (0.00s)
--- PASS: TestForkQueryConfig (0.00s)
--- PASS: TestParseForkAdmitConfig (0.00s)
ok  	ragflow/internal/server/config	0.010s
ok  	ragflow/internal/deepdoc/native	0.002s
ok  	ragflow/internal/deepdoc/native/croptest	0.002s
```

`gofmt -l internal/storage internal/server/config`: empty.

| Pin | Asserts |
|---|---|
| `TestObjectSizeS3Storage` | Through the real S3 SDK client and a recording `RoundTripper` (the package's `s3_test.go` pattern): one `HEAD /kb01/doc/file.pdf`; 200 + `Content-Length: 42` → `(42, true, nil)`; `Content-Length: 0` → `(0, true, nil)`; 404 (`NotFound`) and `NoSuchBucket` → `(0, false, nil)`; 200 without `Content-Length`, 500 and 403 → error with `exists = false`, size 0. |
| `TestObjectSizeOSSStorage` | The same answers through `OSSStorage{bucket: "physical", prefixPath: "pre"}`; the stat goes to `/physical/pre/doc/file.pdf` (the configured bucket; the logical bucket is not in the key, as its `ObjectExists`). |
| `TestObjectSizeTreatsANilContentLengthAsAnError` | `headObjectContentLength`: nil → error; -1 → error; 7 → 7 (A9.2). |
| `TestObjectSizeMinioStorage` | Real minio-go client (path lookup, region set, one attempt) over a recording transport: `HEAD /physical/kb01/doc/file.pdf` (MinIO's configured-bucket address); 42 and 0 → present; 404 → `(0, false, nil)`; 200 without `Content-Length` (minio-go reports -1) → error; 503 and 403 → error. |
| `TestObjectSizeGCSStorage` | Real GCS client (`WithEndpoint`, `WithoutAuthentication`, `RetryNever`) over a recording transport: `GET /storage/v1/b/kb01/o/doc%2Ffile.pdf`; `size` "42" and "0" → present; 404 → `(0, false, nil)`; 503 and 403 → error. |
| `TestObjectSizeMemoryStorage` | Present (5 bytes), empty object, missing key, missing bucket; a cancelled context → error, not a size. |
| `TestParseForkAdmitConfig` | No `fork_sidecar` and an absent `admit` block → zero value, not enabled; `admit: {}` → the five defaults (workers 1, queue 8); explicit values parsed; `workers: 0` → not enabled; 13 invalid blocks refused (incl. `endpoints`, `max_content_length`, `max_rss_bytes`, wrong types, zero/negative values); workers > 0 (default or explicit) without `python`/`dir` refused; `workers: 0` without them accepted. |

### Mutation table

Each mutation was applied alone on the host tree, run in the builder with `-run` limited to the pin(s) named, and
reverted (logs `pbp-s2-mut-<id>.log`). Every mutation failed its pin; after the last revert the full run above was
green and `git diff --stat` matched the pre-mutation state.

| Id | Mutation | Failing pin, line |
|---|---|---|
| M01 | memory: drop the context check | `TestObjectSizeMemoryStorage`: `cancelled context: (5, true, <nil>)` |
| M02 | memory: report a missing key as present | `TestObjectSizeMemoryStorage`: `kb01/absent: (0, true, <nil>)` |
| M03 | S3/OSS helper: not-found returned as an error | `TestObjectSizeS3Storage`, `TestObjectSizeOSSStorage`: `missing key: got (0, false, operation error S3: HeadObject, … StatusCode: 404 …), want (0, false, nil)` |
| M04 | S3/OSS helper: every error reported as not-found | both: `unavailable: got (0, false, <nil>), want an error` |
| M05 | `headObjectContentLength`: nil → 0 | `TestObjectSizeTreatsANilContentLengthAsAnError`: `nil ContentLength accepted` |
| M05b | same mutation, end to end | `TestObjectSizeS3Storage`, `TestObjectSizeOSSStorage`: `no content length: got (0, true, <nil>), want an error` |
| M06 | accept a negative `ContentLength` | `TestObjectSizeTreatsANilContentLengthAsAnError`: `negative ContentLength accepted` |
| M07 | OSS: skip `resolveBucketAndPath` | `TestObjectSizeOSSStorage`: `present: stat "/kb01/doc/file.pdf"` |
| M08 | MinIO: accept size -1 | `TestObjectSizeMinioStorage`: `no content length: got (-1, true, <nil>), want an error` |
| M09 | MinIO: not-found returned as an error | `TestObjectSizeMinioStorage`: `missing key: got (0, false, The specified key does not exist.), want (0, false, nil)` |
| M10 | MinIO: every error reported as not-found | `TestObjectSizeMinioStorage`: `unavailable: got (0, false, <nil>), want an error` |
| M11 | MinIO: skip `resolveBucketAndPath` | `TestObjectSizeMinioStorage`: `present: stat "/kb01/doc/file.pdf"` |
| M12 | GCS: not-found returned as an error | `TestObjectSizeGCSStorage`: `missing: got (0, false, storage: object doesn't exist: googleapi: Error 404: No such object), want (0, false, nil)` |
| M13 | GCS: every error reported as not-found | `TestObjectSizeGCSStorage`: `unavailable: got (0, false, <nil>), want an error` |
| M14 | GCS: wrong size (`Size + 1`) | `TestObjectSizeGCSStorage`: `present: got (43, true, <nil>), want (42, true, nil)` |
| M15 | remove one backend's method (GCS renamed `objectSize`) | build failed: `types.go:125:18: cannot use (*GCSStorage)(nil) … does not implement ObjectSizer (missing method ObjectSize)` |
| C01 | drop the absent-block early return | `TestParseForkAdmitConfig`: `absent block: … fork_sidecar.admit: must be a mapping` |
| C01b | an absent block takes the defaults (enabled) | `TestParseForkAdmitConfig`: `absent block: {Workers:1 Queue:8 StartupBudget:30s Timeout:10s MaxRSSBytes:2147483648} <nil>` |
| C02 | drop the python/dir guard | `TestParseForkAdmitConfig`: `default workers without python/dir admitted`, `explicit workers without python/dir admitted` |
| C03 | accept `endpoints` | `TestParseForkAdmitConfig`: `endpoints: admitted` |
| C04 | default workers 0 | `TestParseForkAdmitConfig`: `defaults: {Workers:0 …}` |
| C05 | default queue 4 | `TestParseForkAdmitConfig`: `plan defaults: {Workers:1 Queue:4 …}` |
| C06 | parsed block not stored | `TestParseForkAdmitConfig`: `defaults: {Workers:0 Queue:0 …}` |
| C07 | refuse `workers: 0` | `TestParseForkAdmitConfig`: `workers 0: … workers: 0 out of range` |
| C08 | `timeout` written to `StartupBudget` | `TestParseForkAdmitConfig`: `explicit: {Workers:2 Queue:0 StartupBudget:15s Timeout:10s …}` |

### Deviations and decisions

1. **Absent `admit` block = not configured** (reversible assumption). The plan says "workers (default 1; 0 = not
   configured)" and "no `fork_sidecar` → not configured" but not what an absent `admit` block in a present
   `fork_sidecar` means. Chosen: absent block → zero value (no workers), as `parseForkQuery(nil)`; `admit: {}` or a
   block without `workers` → 1. Reasons: §2.2.3 says the lab config "gains `fork_sidecar.admit` at acceptance"; with
   the python/dir guard, defaulting an absent block to 1 would fail start-up for any `fork_sidecar` section without
   those paths; and the absent case fails closed (every fork-profile re-parse refused by name). Pinned (C01b).
2. **Key `max_rss_mib`, not `max_rss_bytes`.** The sibling `query` block and the lab YAML use `max_rss_mib`
   (field `MaxRSSBytes`); the plan's `max_rss_bytes` names the field. `max_rss_bytes` as a key is refused (pinned).
3. **No `endpoints` key** (admission reads no network, §2.2.3); refused as unknown (C03).
4. **`AdmitBudget` is not in config**: a `forkrun` package `var` per the plan, step 3.
5. **Negative sizes are errors on every backend** (refinement of §2.1.4 / A9): minio-go reports -1 when
   `Content-Length` is absent; GCS and S3/OSS apply the same rule. Pinned (M06, M08).
6. **Interface shape**: the plan's `(size int64, exists bool, err error)`. Not-found is `exists = false` with a nil
   error, distinct from every other error; there is no not-found sentinel error. On an error `exists` is false and
   size 0, so a caller that checks `err` first cannot read a size from a failed stat.
7. **MinIO and GCS pins run in the unit tier** through the real clients over a recording `RoundTripper` (no
   service). The existing `minio_test.go` is `integration`-tagged against a real MinIO and is unchanged.

### Not verified here

- No real MinIO, S3, OSS or GCS server was contacted. The pins drive the real SDK clients over recorded HTTP
  answers; a real server's `HEAD` with `Content-Length` and its error codes are assumed to match.
- The `integration`-tagged storage tests were not run.
- `defaultForkAdmitStartupBudget`, `defaultForkAdmitTimeout` and `defaultForkAdmitMaxRSSMiB` are not measured;
  step 0 (M4) sets them.
- Nothing calls `ObjectSize` or reads `ForkSidecarConfig.Admit` yet (steps 3 and 4).
- Only `internal/storage` and `internal/server/config` (and their dependencies) were compiled; `cmd/` and
  `internal/service/` were not built in this step (the change adds a struct field, an interface and methods only).
- Process note: the 3-line `Admit` field insertion in `fork_sidecar_config.go` was applied with a Bash script before
  switching to Edit; every other source edit went through Edit/Write.
