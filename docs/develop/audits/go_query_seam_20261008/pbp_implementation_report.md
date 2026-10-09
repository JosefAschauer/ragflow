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

## Implementation: steps 0-1

Scope: §7 step 0 (v2 §7 step 0 + v2.1 A11, M5) and step 1 (v2 §7 step 1 + v2.1 A13: shared checks, the
`fork-admit.v1` worker with per-document `invalid` answers (A5, v2.2 #8), its result check (A2), `ADMIT.md`, the
sidecar tests (§4.6), `internal/visioncanonical/admit.go` with the §4.5 pins and the §4.7 integration test). Base
`506ca695f` (step 2 landed meanwhile as `b804096c6`; nothing here touches its files). Not committed. Not touched:
`internal/storage/`, `internal/forkquery/labdata/`, `internal/service/`, `internal/ingestion/forkrun/`; in
`internal/server/config/` only step 2's three "awaits step 0" defaults and their pin. No lab ingestion was RUNNING before the sidecar edits or the test runs
(`ingestion_task`: COMPLETED 15, FAILED 8, STOPPED 2, re-checked before each edit batch). No container was restarted;
nothing was written to the lab stack.

### Step 0: measurements and the option

Recorded in `measurements.md` ("Plan-before-purge step 0", tables M4 and M5) with the probe `admit_probe.py`. Input:
the 25 lab fork documents from one read-only SELECT on `ragflow_go`, plus 17 corpus requests.

| | run 1 | run 2 |
|---|---|---|
| M4 cold start (`isolate("plan")` + `load_plan_modules()`) | 26.74 s | 26.55 s |
| M4 VmRSS after load / after all calls | 1,473.8 / 1,473.8 MiB | 1,474.6 / 1,474.6 MiB |
| M4 per document, lab (median / max) | 0.249 / 0.458 ms | 0.209 / 0.268 ms |
| M4 256-document frame | 0.038 s | 0.034 s |
| M5 validate worker `import_seconds` / `rss_bytes` / `max_rss_bytes` | 4.141 s / 62.6 / 69.1 MiB | 4.199 s / 63.2 / 69.3 MiB |

- **Option A** (long-lived worker kind): cold start ≫ 0.5 s and RSS ≫ 256 MiB in both runs.
- Sizing (§7 step 0 rule): `max_rss` **2,240 MiB**, `startup_budget` **81 s**, call `timeout` **10 s**, `AdmitBudget`
  **60 s**, `MAX_ADMIT_DOCUMENTS` 256 kept.
- Memory sum in the 12 GiB api container: measured 3,247 MiB (query 1,525 + admit 1,475 + validate 69 + Go 178); at
  the configured bounds 6,514 MiB (query 3,072 + admit 2,240 + validate 1,024 + Go 178). Fits; no stop.
- **Step 2's defaults set from M4** (they were marked "awaits step 0"): `defaultForkAdmitStartupBudget` 30 s →
  **81 s** (30 s was about 3 s above the cold start of an idle container; the api starts the query and admit workers
  together, both importing torch), `defaultForkAdmitMaxRSSMiB` 2048 → **2240**, `defaultForkAdmitTimeout` 10 s
  unchanged. `TestParseForkAdmitConfig` gains a line pinning the three values.

### Files

| File | Change |
|---|---|
| `vision_sidecar/canonical.py` | `check_source_name(name)` factored out of `read_source` (same rule, same code `source_name`). |
| `vision_sidecar/canonical_plan.py` | `check_doc(doc, scope, kb_parser_config)` and `check_chunking(config, doc, scope)` factored out of `read_plan_request`; plan mode calls them (`doc_source` stays plan-only, now checked after `check_doc`). |
| `vision_sidecar/canonical_bootstrap.py` | `ADMIT_MODE = "admit"` in `LONG_LIVED_MODES`. |
| `vision_sidecar/canonical_admit.py` (new) | Worker `fork-admit.v1`: start → `isolate("admit")` → `load_plan_modules()` → ready (`import_seconds`, `rss_bytes`, `max_rss_bytes`, provenance from the manifest, `executed`). `read_admit`: the frame-level fatal set (A5.1). `judge`: per document `check_doc`, `check_source_name(doc["name"])`, `check_chunking` → `invalid:<code>`; `admission()` + `toc_requested()`; an `Exception` → `invalid:"admission_error"` (v2.2 #8); `SideEffectDenied` (BaseException) is not caught → fatal. `check_verdict` self-check (`admit_result`, fatal). |
| `vision_sidecar/test_canonical_admit.py` (new) | §4.6 + A5.4 + v2.2 #8 pins (below). |
| `vision_sidecar/ADMIT.md` (new) | Process, isolation, frames, fatal set, per-document checks, result shape, Go checks, known exception, tests; the ready frame's inherited `max_rss_bytes` (M5). |
| `internal/visioncanonical/admit.go` (new) | `AdmitProtocol`, `MaxAdmitDocuments` (256), `AdmitContract` (`canonical-admit`), `NewAdmitPool`, `AdmitScope`/`AdmitDocument`/`AdmitRequest`/`AdmitVerdict` (`Admitted()`)/`AdmitResult`, `CallAdmit`, `CheckAdmitResult` (ids and order against the request), `CheckAdmitAnswer` (the pool's shape check; shares `inspectJSON`, `exactObject`, `validVisionSettings`, `identifier`, `isNull` with plan mode). |
| `internal/visioncanonical/admit_test.go` (new) | `TestCheckAdmitResult`, `TestAdmitContract`, `TestCallAdmit`. |
| `internal/visioncanonical/admit_integration_test.go` (new, `integration`) | `TestAdmitPoolThroughTheRealWorker`. |
| `internal/server/config/fork_sidecar_config.go`, `…_test.go` | The admit defaults from M4 (81 s, 10 s, 2,240 MiB) and their comment; `TestParseForkAdmitConfig` pins them. |
| `docs/develop/audits/go_query_seam_20261008/admit_probe.py` (new), `measurements.md` | Step 0. |

### Tests (exact output lines; logs in the session scratchpad)

Sidecar, prescribed command (`docker run --rm --network none --volumes-from ragflow-go-app-ingestor-1 --user 0:1000
--cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -w /sidecar --entrypoint /lab-python/bin/python
ragflow-go-lab-app:local -B -m unittest …`):

```
test_canonical_plan test_canonical (after the refactor alone; pbp-s1-sidecar-refactor.log):
Ran 67 tests in 160.538s
OK (skipped=1)
test_canonical_admit -v (pbp-s1-sidecar-admit.log):
Ran 13 tests in 109.447s
OK
test_canonical_plan test_canonical_admit test_canonical_query test_canonical_validate test_canonical (pbp-s1-sidecar-all.log):
Ran 170 tests in 603.459s
OK (skipped=1)
```

The skip is `test_canonical.py:364` (`skipIf(LAB_RUNTIME)`, by design).

Go unit (`builder-test.sh ./internal/visioncanonical/... -count=1 -v -run Admit`, pbp-s1-go-unit-v.log):

```
--- PASS: TestCheckAdmitResult (0.00s)
--- PASS: TestAdmitContract (0.00s)
--- PASS: TestCallAdmit (0.00s)
ok  	ragflow/internal/visioncanonical	0.006s
```

Dependents (`builder-test.sh ./internal/visioncanonical/... ./internal/ingestion/forkrun/... ./internal/forkquery/worker/... ./internal/forksettings/... -count=1`, pbp-s1-go-dependents.log):

```
ok  	ragflow/internal/visioncanonical	0.126s
ok  	ragflow/internal/ingestion/forkrun	1.928s
ok  	ragflow/internal/forkquery/worker	8.631s
ok  	ragflow/internal/forksettings/validate	0.357s
```

Go integration: compiled with `builder-test.sh -tags cgo,static,integration -c -o /build/tmp/visioncanonical_admit.test
./internal/visioncanonical`, run in `ragflow-go-lab-app:local` with `--volumes-from ragflow-go-app-ingestor-1 --user
0:1000 --network none --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp`, the fixture
`internal/ingestion/forkrun/testdata/thirty-pages.pdf` bound read-only, `FORK_ADMIT_PYTHON=/lab-python/bin/python
FORK_ADMIT_SIDECAR=/sidecar FORK_ADMIT_PDF=…`, `-test.run Admit` (pbp-s1-go-integration.log):

```
--- PASS: TestAdmitPoolThroughTheRealWorker (89.59s)
--- PASS: TestCheckAdmitResult (0.00s)
--- PASS: TestAdmitContract (0.00s)
--- PASS: TestCallAdmit (0.00s)
PASS
```

Without `-test.run`, five `TestValidateIndexResult*` tests fail in that container only because they read repository
fixtures by relative path (`../../docs/…/index-result.json`), which the app image does not have; they pass in the
builder run above.

Config (`builder-test.sh ./internal/server/config/ -count=1`, pbp-s1-config-all.log; `-v -run ForkAdmit`,
pbp-s1-config.log):

```
--- PASS: TestParseForkAdmitConfig (0.00s)
ok  	ragflow/internal/server/config	0.006s
```

`gofmt -l internal/visioncanonical internal/server/config`: empty.

| Pin | Asserts |
|---|---|
| `FrameTests.test_admit_is_a_long_lived_mode` | `admit` in `LONG_LIVED_MODES`, not in `BUDGETS`. |
| `FrameTests.test_valid_frame` | 2 and 256 documents read. |
| `FrameTests.test_protocol_errors_are_frame_level` | 16 fatal cases: `frame_type`; `envelope_fields` (frame `source`, missing `profile`, document `source`, missing record, non-object entry, scope with `generation`); `identifier` (request id, empty doc id); `schema_profile`; `documents` (empty, not a list, 257); `mixed_dataset` (kb, tenant); `duplicate_document`. |
| `FrameTests.test_record_checks_are_plan_modes_own` | 15 record mutations: `read_plan_request` and the admit judge give the same code; admit answers it as the not-judged verdict. |
| `FrameTests.test_names_follow_the_shared_source_name_rule` | 12 bad names (`/`, `\`, NUL, `\x01`, `\x1f`, newline, `.`, `..`, empty, 256 bytes ASCII and multibyte, non-string) → `source_name` in both readers; 4 good names (255 bytes, `’`, `..pdf`, space) pass both. |
| `FrameTests.test_a_fork_exception_is_answered_for_its_document` | A fork `KeyError` → `admission_error`; a `SideEffectDenied` propagates. |
| `FrameTests.test_verdict_self_check` | The worker's own shape check (refusal beside settings accepted; 9 bad shapes → `admit_result`). |
| `AdmitModeTests.test_ready_frame` | Protocol, provenance (`fork_commit` = manifest `source_head`, sha256), `import_seconds`, RSS, `executed` list. |
| `AdmitModeTests.test_verdicts_equal_plan_modes` | 23 corpus documents in one frame (every refusal predicate, `figure_description`, vision admitted/refused/opt-out, SPLADE + int8, `visual_graph` and `raptor` beside vision, TOC, `general` without TOC, non-PDF, Docling): ids in order; `refused`, `vision`, `vision_settings`, `toc` equal `plan()`'s; `visual_graph` keeps `vision: true` (A2). |
| `AdmitModeTests.test_invalid_documents_are_answered_and_the_worker_stays` | `a/b.pdf`, `x\x01.pdf`, a valid document → two `invalid: source_name` (not-judged shape) and one judged verdict; the same worker answers the next frame (A5.4). |
| `AdmitWorkerFailureTests.test_protocol_error_ends_the_worker` | Duplicate `doc_id` → `{"type":"fatal","code":"duplicate_document"}`, exit 1, stderr ready line + `canonical-admit: duplicate_document`. |
| `AdmitWorkerFailureTests.test_fork_exception_is_per_document_and_a_store_read_is_fatal` | A patched predicate raising `ValueError('secret text')` → `admission_error` for that document, the other judged, no text echoed; a predicate calling `DocumentService.get_by_id` under `isolate("admit")` → `fatal side_effect_denied`, exit 1. |
| `AdmitWorkerFailureTests.test_isolation_of_admit_mode` | No alarm, unchanged `RLIMIT_CPU`, core 0, `oom_score_adj` 1000, sockets and other reads denied. |
| `TestCheckAdmitResult` | Good answer (admitted, refused-beside-settings, invalid); the longest label the worker can emit; 27 bad verdict shapes and 7 bad frames rejected (count, order, other id, vision ⇔ settings, settings keys missing/fifth/null/non-string/out of scope, unknown keys, duplicate/empty/padded refusal, null/non-bool fields, judged fields beside `invalid`, non-code `invalid`, other request, not a result, duplicate key). |
| `TestAdmitContract` | Start frame, protocol, name; `NewAdmitPool` with the M4 sizing passes `worker.Config` validation. |
| `TestCallAdmit` | The exact frame sent (keys, profile, document keys, scope); 9 requests the worker would end on refused before the pool (`ErrRequest`, 0 frames); a 256-document frame passes the request check; pool error returned as is; mismatched answer → `ErrProtocol`. |
| `TestAdmitPoolThroughTheRealWorker` (`integration`) | Real pool + real worker vs. one-shot plan mode on the 30-page PDF: `visual_graph_enabled` true → `refused [visual_graph]`, `vision` true with the four settings, equal to the plan; false → admitted, equal to the plan; `a/b.pdf` beside a valid document → `invalid source_name` and an admitted verdict; the next frame answers within 5 s (a replacement worker needs ~27 s). |

### Mutation table

Sidecar mutations: scratch copies bound read-only over `/sidecar/<file>` (live tree untouched), only the named tests
run (logs `pbp-s1-mut-<id>.log`). Go mutations: scratch copy of `admit.go` bound read-only over
`/src/internal/visioncanonical/admit.go` in the builder (live tree untouched), `-run` limited to the named pins.

| Id | Mutation | Failing pin, line |
|---|---|---|
| s1 | admit: force `vision_settings = None` after `admission()` (skip the vision verdict) | `test_verdicts_equal_plan_modes` [vision admitted], [vision splade int8], [vision beside visual_graph], [vision beside raptor], … (7 failures) |
| s2 | admit: drop `toc_requested` (`toc = False`) | `test_verdicts_equal_plan_modes` [toc], [toc beside vision] |
| s3 | admit: its own name check without the `/` rule | `test_names_follow_the_shared_source_name_rule` (name='slash'); `test_invalid_documents_are_answered_and_the_worker_stays` |
| s4 | admit: re-raise a per-document `BoundaryError` (frame-level) | `test_record_checks_are_plan_modes_own` (15 errors); `test_invalid_documents_are_answered_and_the_worker_stays` |
| s5 | admit: catch `BaseException` (swallow `SideEffectDenied`) | `test_a_fork_exception_is_answered_for_its_document`; `test_fork_exception_is_per_document_and_a_store_read_is_fatal` |
| s6 | admit: drop the duplicate-id check | `test_protocol_errors_are_frame_level` (code='duplicate_document'); `test_protocol_error_ends_the_worker` |
| s7 | admit: drop the `except Exception` → `admission_error` | both fork-exception pins (errors) |
| s8 | bootstrap: `admit` not long-lived (a 150 s budget instead) | `test_admit_is_a_long_lived_mode`; `test_isolation_of_admit_mode` |
| s9 | admit: drop the mixed-dataset check | `test_protocol_errors_are_frame_level` (code='mixed_dataset', 'mixed_dataset ') |
| i1 | s1 under the integration test | `TestAdmitPoolThroughTheRealWorker`: `admit_integration_test.go:100: visual_graph true: admit {… Vision:false VisionSettings:<nil> …}, plan … vision=true` |
| i2 | s4 under the integration test | `TestAdmitPoolThroughTheRealWorker`: `admit_integration_test.go:76: a-names: worker: protocol violation: answer is not the request's result frame (canonical-admit: source_name)` |
| g1 | accept a missing or extra verdict (count check off) | `TestCheckAdmitResult`: panic `index out of range [3] with length 3` (the extra-verdict case) |
| g2 | drop `exactObject` on `vision_settings` | `TestCheckAdmitResult`: `settings key missing, sparse off: admitted`, `settings value null, sparse off: admitted` |
| g2b | accept a fifth settings key (`exactObject` and `DisallowUnknownFields` off) | `TestCheckAdmitResult`: `fifth settings key: admitted` (+ the two above) |
| g3 | add v2's "settings absent when refused" clause | `TestCheckAdmitResult`: `admit_test.go:43: good answer: <nil> verdict 1: settings beside a refusal` |
| g4 | accept `vision` without settings | `TestCheckAdmitResult`: `vision no settings: admitted` |
| g5 | accept a judged field beside `invalid` | `TestCheckAdmitResult`: `invalid beside vision/toc/a refusal: admitted` |
| g6 | ids and order unchecked | `TestCheckAdmitResult`: `order: admitted`, `another id: admitted`; `TestCallAdmit`: `mismatched answer = <nil>` |
| g7 | `CallAdmit` sends a frame spanning two datasets | `TestCallAdmit`: `mixed tenant: <nil>, 1 frames sent`, `mixed dataset: …` |
| g8 | refusal labels bounded at 255 bytes (plan mode's bound) | `TestCheckAdmitResult`: `longest label: verdict 0: refused labels` |
| g9 | contract name `canonical-query` | `TestAdmitContract`: `contract = {"type":"start"} <nil> "fork-admit.v1" "canonical-query"` |
| c1 | admit start-up default back to 30 s | `TestParseForkAdmitConfig`: `fork_sidecar_config_test.go:144: step 0 sizing: {Workers:1 Queue:8 StartupBudget:30s Timeout:10s MaxRSSBytes:2348810240}` |

The first g2 attempt (only `exactObject` off) survived the original table: `DisallowUnknownFields` still refused a fifth
key and an empty object failed `validVisionSettings`. Two cases were added (a missing and a null
`vision_sparse_model_id` with sparse off, which the decoder alone admits as `""`); g2 then failed as above, and g2b
covers the plan's "fifth key" mutation.

### Deviations from the plan, with reasons

1. **`check_doc(doc, scope, kb_parser_config)`** instead of `check_doc(doc, scope)`: the `kb_config` check the plan puts
   in it reads the request's dataset config, which is not part of `doc`. Plan mode now checks `doc_source` after
   `check_doc` (it was between `doc_scope` and `doc_type`): only which code wins when several violations co-occur
   changes; every single-violation pin is unchanged and green.
2. **Two Go checks.** The pool's `CheckAnswer` sees only the answer, so `CheckAdmitAnswer` checks the shape (and a
   rejected frame ends the worker) and `CheckAdmitResult` checks ids and order against the request (`ErrProtocol`,
   the worker is not ended). Recorded in `ADMIT.md` as the same known exception `VALIDATE.md` records.
3. **`CallAdmit` lives in `visioncanonical`** (marshal, request checks, call, result check): the integration test needs
   it, and step 3's `PoolAdmitter` (`forkrun`) can call it instead of a second marshaller. `Admitter`/`PoolAdmitter`
   themselves are not written (step 3).
4. **Refusal labels are bounded at 584 bytes** (`maxAdmitLabelBytes`: `parser:` + a 64-byte parser id + `/` + 128
   four-byte characters, the longest label `admission()` can emit), not plan mode's 255. A layout name is user data;
   at 255 a long multibyte layout label would be a protocol error that ends the worker and fails the request
   unnamed. Doc ids and vision settings keep 255, as plan mode.
5. **A `BoundaryError` raised inside `admission()`** is answered with its own code (as A5.1 answers the record
   checks); v2.2 #8 names only non-`BoundaryError` exceptions (→ `admission_error`). `admission()` raises none today.
6. **Integration test**: in `internal/visioncanonical` (as §4.7), fixture passed by `FORK_ADMIT_PDF`; "zero worker
   restarts" (A5.4) is asserted as "the next frame answers within 5 s" because the pool exposes no restart count and a
   replacement worker needs ~27 s (M4). Its `StartupBudget` is 180 s.
7. **Step-0 probe**: binds under `/tmp/probe` (torch reads stack-frame sources at import; any other path is denied by
   the audit hook); M5 runs before M4 (a child's `ru_maxrss` inherits the parent's size: a first attempt reported
   1,476 MiB for the validator and was discarded).
8. **`CANONICAL.md`'s plan-mode line** (v2 §5.1, v2.1 A10.2) is a §5 record and is left for step 6.

### Not verified here

- The admit pool inside the running api process: start-up there (concurrently with the query worker's start) was not
  measured; 81 s assumes the measured 27 s scales at most 3×. The ready frame's `max_rss_bytes` under a Go parent
  was not observed (M5 shows the inheritance artifact; the pool's bound reads VmRSS).
- Nothing calls `CallAdmit` or `NewAdmitPool` outside tests yet (steps 3 and 4); the lab config was not changed.
- The memory sum's Go term is the api process's VmRSS at one moment (178 MiB); its peak was not measured. The api
  container showed no query worker child at that moment (not investigated; the sum uses M1 for that worker).
- Plan mode's own result check bounds refusal labels at 255 bytes (`validatePlanResult`), so a parser label over that
  fails a plan with `ErrResult` (fails closed); not changed (outside step 1).
- Process note: four small source edits went through Bash scripts instead of Edit (the probe's output marker and
  `/tmp/probe` paths in `admit_probe.py`; the launcher's `sys.path` line in `test_canonical_admit.py`; the `manyIDs`
  helper and two added cases in `admit_test.go`); the `measurements.md` and report sections were appended with a
  heredoc. Every file was read back through the test runs above; all other edits went through Edit/Write.
