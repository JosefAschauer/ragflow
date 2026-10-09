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

## Implementation: steps 3-3a

Scope: v2 §7 step 3 + v2.1 A13 step 3 (`forkrun` admission, runner reorder, `Guard.Holds` (A3), `AdmitDocuments`
mapping `invalid` (A5), the `handleAndExecute` reorder (A1, v2.2 Q1, #4 pin sub-case)) and step 3a (`service/document`,
`service/chunk`, with the v2.2 Q2 pre-purge hook point). Base `369625fe7`, not committed. Not touched: `cmd/`
(step 4), `sync_document.go` (step 3b), records (step 6: `go_lab_rebase_prompt.md`, ledger, `CANONICAL.md`),
`internal/forkquery/labdata/`, `vision_sidecar/`. No container was started, restarted or written to; every Go run went
through the pinned offline builder (`builder-test.sh`, mutations through `builder-test-mut.sh` with read-only scratch
copies, harness `pbp-s3-mut.sh`; logs `pbp-s3-*.log` in the session scratchpad). All source edits went through
Edit/Write.

### Files

| File | Change |
|---|---|
| `internal/ingestion/forkrun/admit.go` (new) | `AdmitBudget` (var, 60 s); `ErrAdmissionNotConfigured` (wraps `ErrNotAdmitted`); `Admitter`; `PoolAdmitter{Pool visioncanonical.AdmitCaller}` → `visioncanonical.CallAdmit`; `AdmissionStore` (Profile, DocumentConfig; `SQLStore` satisfies it); `Admissions` {`Admitter`, `Store`, `Objects`, `SourceAddress`, `Models`, `ChatMode`, `ChatStubURL`}; `Admitters` hook (default refuses not-configured); `Admission` token (`Admits`, nil-safe; `Merge`); `RefusalError` (one error naming every refused document, unwraps to `ErrNotAdmitted`) and `JoinRefusals`; `refuseCustomPipeline`; `AdmitDocuments`; `admitDocument` (frame entry from the plan's builders); `admitResources` (`admitModels` + `checkSource`). |
| `internal/ingestion/forkrun/runner.go` | `Run` reordered: identity → `refuseCustomPipeline` → profile → source + size → `planConfigs` → `Plan` → refusal → if ranges > 0: `runOnlyChecks` (vision range cap, LLM cache, cloud chat key) then `admitModels` → ledger read + purge of a prior run → zero ranges → `ErrNothingToParse` → `CreateLedger` → ranges. `visionRun`/`chatRun` replaced by `runOnlyChecks` + `admitModels` (vision, chat with `ChatEndpoint`, embedding; returns the resolved configs the ranges use). `planConfigs` and `planRecords` factored out of `Run`/`planRequest`; `planRequest` uses them. |
| `internal/ingestion/forkrun/purge.go` | `Guard.Holds(docID)`: `docID` is one of the guard's targets (A3; never reads `release`). |
| `internal/ingestion/forkrun/runner_test.go` | `fakeStore.docConfig`/`order`, `fakeModels.embeddingErr`/`embedAsked`; `TestRunnerPurgesAPriorRunFirst` replaced by `TestRunnerPurgesAPriorRunOnlyAfterAdmission`; `TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger`, `TestRunnerRefusesACustomPipelineFirst` added; `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask` comment and message reworded (assertions unchanged). |
| `internal/ingestion/forkrun/admit_test.go` (new) | §4.4 / A3 / A5 pins (below). |
| `internal/ingestion/service/fork_document.go` | `runForkDocument`'s pipeline check deleted (the runner's is the one). |
| `internal/ingestion/service/ingestion_service.go` | `handleAndExecute` (A1): `GetTask` (not found → ack; other → nack) → `leaseForkRun` for every status (busy → renew only; other error → nack; nothing written either way) → `defer releaseRun()` → `TransitionTaskToRunning` and the switch unchanged; the RUNNING case's second lease point is gone (a failed claim renews; the defer releases). |
| `internal/ingestion/service/fork_admission_test.go` (new) | A1.4 pins. |
| `internal/service/document/document.go` | `StartParseOptions.Admission`, `.BeforePurge`, `.Publish` (contracts in the doc comments and below). |
| `internal/service/document/document_parse.go` | `StartParseDocuments`: the clear gets `&reparseClear{Admission, BeforePurge}`; `Publish` runs after the clear and before `IngestDocuments`. `clearDocumentParseResults(ctx, doc, tenantID)` keeps its signature (delete-only; the existing tests call it) and delegates to `clearParseResults(…, reparse *reparseClear)`. The re-parse slot sits after the RUNNING/STOPPING refusal and `GuardForkDocuments`: if the guard `Holds` the document and the token does not admit it, `admitForkReparse` (kb + tenant reads, `AdmitDocuments` for this one document under the lease, own `AdmitBudget` deadline); then `BeforePurge`; then `Purge()`, supersede and the rest unchanged. |
| `internal/service/document/document_reparse.go` (new) | `PrepareForkReparse(ctx, docs, kbs)`: `GuardDocumentsByID` on the request context → one `AdmitBudget` deadline → per dataset (first-seen order, duplicates dropped) tenant read + `AdmitDocuments` → refusals of all datasets joined → `actx.Err()` check → guard + merged token; any error releases the guard. |
| `internal/service/document/document_ingest.go` | `run == 1 && delete`: `PrepareForkReparse` over `toStart` before the loop (`ErrNotAdmitted` → `CodeDataError`, else `CodeExceptionError`), `defer Release`, `WithGuard`, token in the loop's options. |
| `internal/service/document/document_dataset_update.go` | §2.9: `ResolveParseMode` and the `reparseParserID`/`reparsePipelineID` computation hoisted above the first write (unchanged code); when the guard `Holds` the document and a reset will happen, the would-be document (new `ParserID`, `PipelineID`, `Name` when present) is admitted through `admitForkReparse` before `meta_fields`/`name`/`parser_config`/purge/reset/`enabled`; refusal or error → `CodeDataError`, nothing written. |
| `internal/service/document/document_reparse_test.go` (new) | §4.2 / §4.4a / A3 / A5 pins and the hook pin (below). |
| `internal/service/chunk/chunk.go` | `prepareForkReparseFunc` (nil → `document.NewDocumentService().PrepareForkReparse`); `Parse` calls it after `AssertIngestionTasksTerminal` (`ErrNotAdmitted` → `CodeDataError`, else `CodeServerError`), `defer Release`, `WithGuard`, token in the start options. |
| `internal/service/chunk/chunk_test.go` | `newParseTestService` sets a no-op `prepareForkReparseFunc` (the one fixture change §3 allows; no test body changed). |
| `internal/service/chunk/chunk_reparse_test.go` (new) | E2 pins with the real `PrepareForkReparse` (fork tables migrated in that file only). |

### Contracts for step 3b and step 4

- **`StartParseOptions.BeforePurge func(ctx) error`** (v2.2 Q2's hook point): called only with `RerunWithDelete`, inside
  the clear, under the clear's fork guard (its own lease, or the request's through `WithGuard`), after the
  RUNNING/STOPPING refusal, `GuardForkDocuments` and the admission (token or per-document), immediately before
  `forkGuard.Purge()` and `SupersedeUnstartedTask`; also for non-fork documents (guard no-op, no admission), so it runs
  before the task supersede/delete and counter reset of every synced document. Its error returns with nothing purged
  or superseded. It is not called on a refusal, a busy lease, a RUNNING/STOPPING task, or a missing storage address.
  Without `RerunWithDelete` there is no clear and it is never called: step 3b's no-`auto_parse` path and insert path
  must write the NULL hash in their own publish/location write (v2.2 Q2, #5).
- **`StartParseOptions.Publish func(ctx) error`**: called after the clear (when `RerunWithDelete`) and before
  `IngestDocuments`, under `lockDocumentParse` but after the clear's fork guard was released; its error returns before
  the enqueue. Without `RerunWithDelete` it runs right after the storage-address check.
- **Interim hazard until 3b lands**: with today's `Upsert` order (publish of location + hash before
  `StartParseDocuments`), a connector sync of a changed source into a fork-profile dataset now meets a deterministic
  refusal in the clear (`ErrAdmissionNotConfigured` in the syncer, or a stage refusal in API mode), and `Upsert`'s
  armed cleanup then removes the staged object the row already names — the upstream defect of v2 §2.5.1, now reached
  on every such sync instead of only on a busy lease or RUNNING task. The lab has 0 connectors; 3b must land before any
  connector targets a fork-profile dataset.
- The clear admits the `doc` it is given (step 3b passes the in-memory `next`): `AdmitDocuments` sends `next`'s name,
  type and parser, and stats `SourceAddress(next)` with `next.Size`. With the production `SourceAddress`
  (`GetDocumentStorageAddress`), a document linked to a file row of `source_type` `""`/`local` resolves the file row's
  location, not `next.Location`; synced file rows are `knowledgebase`, so `next.Location` is used — 3b should keep it so.
- **Step 4** sets `forkrun.Admitters` in `runAPI` to `&forkrun.Admissions{Admitter: forkrun.PoolAdmitter{Pool:
  <admit pool>}, Store: forkrun.SQLStore{DB: dao.DB}, Objects: <storage>, SourceAddress:
  documentpkg.NewDocumentService().GetDocumentStorageAddress, Models: <NewForkModels>, ChatMode, ChatStubURL}` (a
  `SQLStore` without `Objects` is enough for `Store`). Until then **every fork-profile re-parse with delete and every
  parser-resetting PATCH of a fork-profile document is refused** with `ErrAdmissionNotConfigured` (`CodeDataError`),
  in API mode too — fail-closed, nothing changes. `runSyncer` keeps the default (§2.6).

### Tests (exact output lines)

Final sweep (`builder-test.sh ./internal/ingestion/... ./internal/service/... ./internal/handler/...
./internal/visioncanonical/ ./internal/storage/... ./cmd/ -count=1`, `pbp-s3-final.log`): exit 0, 38 `ok`, no FAIL.
Relevant lines:

```
ok  	ragflow/internal/ingestion/forkrun	23.859s
ok  	ragflow/internal/ingestion/service	4.346s
ok  	ragflow/internal/ingestion/task	5.669s
ok  	ragflow/internal/service	5.796s
ok  	ragflow/internal/service/chunk	0.680s
ok  	ragflow/internal/service/document	4.602s
ok  	ragflow/internal/service/file	0.233s
ok  	ragflow/internal/handler	1.016s
ok  	ragflow/internal/visioncanonical	0.125s
ok  	ragflow/internal/storage	0.035s
ok  	ragflow/cmd	0.049s
```

New and changed pins, verbose (`pbp-s3-pins-v.log`), all `--- PASS`:

```
--- PASS: TestAdmissionRequestMatchesThePlanRequest (0.00s)
--- PASS: TestAdmitModelsIsSharedByRunAndRequest (0.00s)
--- PASS: TestAdmissionsDefaultIsNotConfigured (0.00s)
--- PASS: TestAdmitDocumentsRefusesAnInvalidDocumentByName (0.00s)
--- PASS: TestPoolAdmitterSplitsADatasetAtTheFrameBound (0.01s)
--- PASS: TestGuardHoldsItsTargetsUnderAnEnclosingGuard (0.02s)
--- PASS: TestRunnerFailsWithTheForksMessageWhenItPlansNoTask (0.00s)
--- PASS: TestRunnerPurgesAPriorRunOnlyAfterAdmission (0.00s)
--- PASS: TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger (0.00s)
--- PASS: TestRunnerRefusesACustomPipelineFirst (0.00s)
ok  	ragflow/internal/ingestion/forkrun	0.088s
--- PASS: TestForkDeliveryLeasesBeforeTheTaskRuns (0.14s)
--- PASS: TestForkBatchReparseKeepsAQueuedDeliveryWaiting (0.02s)
--- PASS: TestDefaultRunDocumentTaskRoutesForkProfileDatasets (0.01s)
ok  	ragflow/internal/ingestion/service	0.204s
--- PASS: TestForkReparseRefusalLeavesTheDocumentUntouched (0.02s)
--- PASS: TestStartParseRefusalUnderTheGuardPurgesNothing (0.02s)
--- PASS: TestForkReparseAdmittedPurgesThenEnqueues (0.02s)
--- PASS: TestForkReparseRefusesTheWholeBatchFirst (0.02s)
--- PASS: TestForkReparseHoldsOneGuardAcrossAdmissionAndClears (0.02s)
--- PASS: TestForkReparseAdmissionDeadlineCoversEveryDataset (0.22s)
--- PASS: TestForkReparseGuardOutlivesTheAdmissionDeadline (0.02s)
--- PASS: TestForkReparseAdmissionFailureFailsClosed (0.02s)
--- PASS: TestForkReparseQueuedTaskSupersededOnlyAfterAdmission (0.02s)
--- PASS: TestForkReparseRefusesACustomPipelineBeforeThePurge (0.02s)
--- PASS: TestForkReparseRefusesAMissingOrResizedSource (0.10s)
--- PASS: TestUpstreamReparseNeverAdmits (0.02s)
--- PASS: TestDeleteOnlyIngestNeverAdmits (0.02s)
--- PASS: TestAdmissionTokenCoversOnlyItsDocuments (0.02s)
--- PASS: TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses (0.02s)
--- PASS: TestForkReparseRenamedDocumentIsRefusedByName (0.02s)
--- PASS: TestStartParseHooksRunInTheirSlots (0.09s)
--- PASS: TestForkPatchRefusedParserChangeChangesNothing (0.02s)
--- PASS: TestForkPatchAdmitsTheWouldBeDocument (0.02s)
--- PASS: TestForkPatchRefusesACustomPipelineBeforeAnyWrite (0.02s)
--- PASS: TestForkPatchAdmittedPurgesThenResets (0.02s)
--- PASS: TestForkPatchWithoutResetNeverAdmits (0.03s)
ok  	ragflow/internal/service/document	0.822s
--- PASS: TestForkReparseRefusesTheWholeBatchFirst (0.02s)
--- PASS: TestForkReparseAdmissionFailureFailsClosed (0.01s)
--- PASS: TestForkReparseThroughParsePassesTheToken (0.01s)
--- PASS: TestParseRefusalKeepsAQueuedTask (0.01s)
ok  	ragflow/internal/service/chunk	0.087s
```

(The second `TestForkReparseRefusesTheWholeBatchFirst`/`…AdmissionFailureFailsClosed` block is `service/chunk`, the E2
halves of those pins.) `TestForkDeliveryLeasesBeforeTheTaskRuns` subtests: CREATED busy/free, SCHEDULED busy/free,
COMPLETED busy/free, not a fork dataset, profile read fails — all PASS. Existing suites unchanged (§3): every
`TestStartParseDocuments_*`, `TestClearDocumentParseResults*`, the two staged-object tests, `TestChunkServiceParse_*`
and the `handleAndExecute`/fork lease tests pass with their bodies untouched. `gofmt -l` over every changed file: empty.

### Pins

| Pin | Package | Asserts |
|---|---|---|
| `TestRunnerPurgesAPriorRunOnlyAfterAdmission` | forkrun | Prior ledger + refused plan, and + vision-model error: no purge, no ledger. Admitted: order `[purge ledger]`. Fresh document: no purge. |
| `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask` (kept) | forkrun | Zero ranges: the fork's message, no ledger, the prior run purged (before the zero-range end). |
| `TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger` | forkrun | Embedding error (exact text): no purge, no ledger. |
| `TestRunnerRefusesACustomPipelineFirst` | forkrun | `" canvas-1 "` → `ErrNotAdmitted` + "custom pipelines are refused", no plan, no purge; `"  "` runs. |
| `TestDefaultRunDocumentTaskRoutesForkProfileDatasets` (existing, unchanged) | ingestion/service | The pipeline refusal still holds with `runForkDocument`'s copy gone (`planned` stays 1). |
| `TestAdmissionRequestMatchesThePlanRequest` | forkrun | Through `Run` and `AdmitDocuments` on one input (location, hash, language, tenant models set), with and without `fork_document_config`: `doc`, `kb_parser_config`, `chunking_config` JSON byte-equal; scope equal. |
| `TestAdmitModelsIsSharedByRunAndRequest` | forkrun | Vision, chat, embedding failures: the request refuses with exactly `"document <id>: " + <run's error>`; the run purged nothing. Zero ranges: the run purges and ends "Nothing to parse" without a model lookup; the request refuses. |
| `TestAdmissionsDefaultIsNotConfigured` | forkrun | Default hook → `ErrAdmissionNotConfigured` wrapping `ErrNotAdmitted`; `AdmitDocuments` returns it. |
| `TestAdmitDocumentsRefusesAnInvalidDocumentByName` | forkrun | `invalid: source_name` for B → `RefusalError` exactly `document doc-b: fork profile: request not admissible: source_name`; one frame with both. |
| `TestPoolAdmitterSplitsADatasetAtTheFrameBound` | forkrun | 257 documents through `PoolAdmitter` + `CallAdmit` (a fake pool answering the wire shape): frames `[256 1]`, all admitted; the token admits nothing else; a nil token admits nothing. |
| `TestGuardHoldsItsTargetsUnderAnEnclosingGuard` | forkrun | `GuardDocumentsByID(a, b)`; nested `GuardForkDocuments(b)` under `WithGuard` holds b, not a or c; `&Guard{}` holds nothing. |
| `TestForkDeliveryLeasesBeforeTheTaskRuns` | ingestion/service | CREATED/SCHEDULED busy: status unchanged, 1 renewal, no ack/nack, claim free, no run. Free: status at the lease = queued, at the run = RUNNING, lease released once, ack. COMPLETED busy: renewed, not acked; free: acked, released once. Non-fork: no lock call, runs. Profile read failure (table dropped): nack, status unchanged. |
| `TestForkBatchReparseKeepsAQueuedDeliveryWaiting` | ingestion/service | E2 through `chunk.NewChunkService().Parse`, real `PrepareForkReparse` and `StartParseDocuments`, exclusive leases, a publishing MQ fake: B's delivery during the admission leaves B SCHEDULED (1 renewal, no ack/nack, no run); `Parse` succeeds; both purged, two publishes; B's old task gone, its run's terminal event "Task superseded by a new parse request.", a new task for B; no lease left. |
| `TestForkReparseRefusalLeavesTheDocumentUntouched` | document | E1 refusal → `CodeDataError`, exact text, `ErrNotAdmitted`; document, KB, ingestion task, ledger and inventory rows byte-equal (JSON snapshot); nothing purged or enqueued; no lease left. |
| `TestStartParseRefusalUnderTheGuardPurgesNothing` | document | No token: one admission call with the document's lease held; refusal; untouched. Default `Admitters`: `ErrAdmissionNotConfigured`; untouched. |
| `TestForkReparseAdmittedPurgesThenEnqueues` | document | Order `lease doc-1, admit doc-1, purge doc-1, enqueue, release doc-1`; old ingestion task gone; one enqueue. |
| `TestForkReparseRefusesTheWholeBatchFirst` | document + chunk | E1 and E2: second document refused → neither changed, nothing started; one admission call with both. |
| `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` | document | Order `lease doc-1, lease doc-2, admit doc-1+doc-2, purge doc-1, purge doc-2, release doc-1, release doc-2`, 2 acquisitions, both held at the admission. |
| `TestForkReparseAdmissionDeadlineCoversEveryDataset` | document | `AdmitBudget` 600 ms, two fork datasets, each call blocks 350 ms: two calls with the same deadline; the second expires → `CodeExceptionError` wrapping `DeadlineExceeded`; untouched. (First written with 200/120 ms, the plan's figures; widened after review so a loaded builder cannot expire the first call. Re-run after the change: `--- PASS: TestForkReparseAdmissionDeadlineCoversEveryDataset (0.62s)`; D09 re-run: `Ingest = 0, <nil>; want the request's deadline`; whole package `ok ragflow/internal/service/document 4.389s`.) |
| `TestForkReparseGuardOutlivesTheAdmissionDeadline` | document | After the request: the admission context is done; the purge ran under a live (guard) context. |
| `TestForkReparseAdmissionFailureFailsClosed` | document + chunk | Worker error → `CodeExceptionError` (E1) / `CodeServerError` (E2), not a refusal; untouched / nothing started. |
| `TestForkReparseQueuedTaskSupersededOnlyAfterAdmission` | document | CREATED task + refusal through the clear's own admission: task CREATED, same id; untouched. |
| `TestParseRefusalKeepsAQueuedTask` | chunk | E2 refusal leaves another document's CREATED task CREATED. |
| `TestForkReparseThroughParsePassesTheToken` | chunk | Each start gets `RerunWithDelete` and a token admitting its document, with both leases held; none left after. |
| `TestForkReparseRefusesACustomPipelineBeforeThePurge` | document | `pipeline_id = canvas-1` → `CodeDataError` with the text; zero worker calls; untouched. |
| `TestForkReparseRefusesAMissingOrResizedSource` | document | Missing, resized (7 ≠ 20), empty (0), over 128 MiB, a backend without `ObjectSizer`: each `CodeDataError` with its exact reason; untouched. |
| `TestUpstreamReparseNeverAdmits` | document | Non-fork dataset: zero admissions, purges, leases; one enqueue. |
| `TestDeleteOnlyIngestNeverAdmits` | document | `Ingest{run: 0, delete}` on a refused-configuration fork document: zero admissions, purge happens. |
| `TestAdmissionTokenCoversOnlyItsDocuments` | document | A's token; B gets its own admission under its own lease and is refused; untouched. |
| `TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses` | document | Batch guard over A, B under `WithGuard`, token for A: B admitted under the enclosing lease and refused; B not purged. |
| `TestForkReparseRenamedDocumentIsRefusedByName` | document | Rename through `UpdateDocument` to `a/b.pdf`; worker answers `invalid`; `CodeDataError` exact text; untouched. |
| `TestStartParseHooksRunInTheirSlots` | document | Admitted: `lease, admit, before-purge(task CREATED), purge, release, publish, enqueue`. BeforePurge error: untouched, no publish. Publish error: no enqueue. Refused: neither hook. RUNNING task (non-fork): no hook. |
| `TestForkPatchRefusedParserChangeChangesNothing` | document | PATCH chunk_method/name/meta_fields/parser_config, refusal `parser:book/DeepDOC` → `CodeDataError` exact text; untouched (incl. name, parser_config, counters; no purge; lease released). |
| `TestForkPatchAdmitsTheWouldBeDocument` | document | Stored `pipeline_id = canvas-1`: the admitted record has `parser_id: book`, the new name and the profile's `parser_config` (not the PATCH's); one call under the lease; the PATCH succeeds. |
| `TestForkPatchRefusesACustomPipelineBeforeAnyWrite` | document | `parse_type: 2, pipeline_id: canvas-1, name` → `CodeDataError`; zero worker calls; untouched. |
| `TestForkPatchAdmittedPurgesThenResets` | document | Order `lease, admit, purge, release`; parser `book`, counters and progress zero. |
| `TestForkPatchWithoutResetNeverAdmits` | document | Name-only, metadata-only, same-parser PATCHes on a fork document and a parser PATCH on a non-fork dataset: zero admissions, no purge. |

### Mutation table

Each mutation was applied by `pbp-s3-mut.sh` to a scratch copy (refused if the copy did not change; diff kept in
`pbp-s3-mut/<id>/mutation.diff`), mounted read-only over `/src/<file>` in the builder, with `-run` limited to the named
pins (logs `pbp-s3-mut-<id>.log`). The live tree was never written; `git diff --stat` after the last run shows only the
intended changes. Every mutation fails its pins.

| Id | File | Mutation | Failing pin, line |
|---|---|---|---|
| F01 | runner.go | purge a prior run right after the scope (before `Plan`) | `TestRunnerPurgesAPriorRunOnlyAfterAdmission`: `order = [purge]; a refused run must neither purge…` ×2, `order = [purge purge ledger]` |
| F02 | runner.go | zero-range return before the purge | `TestRunnerFailsWithTheForksMessageWhenItPlansNoTask`: `purges = 0, want 1` |
| F03 | runner.go | embedding resolved after `CreateLedger` (out of `admitModels`) | `TestRunnerRefusesAKeyedEmbeddingModelBeforeTheLedger`: `order = [purge ledger], ledger = [… …]` |
| F04 | runner.go | drop `refuseCustomPipeline` from `Run` | `TestRunnerRefusesACustomPipelineFirst`: `err = <nil>`; `TestDefaultRunDocumentTaskRoutesForkProfileDatasets`: `err = fork profile: stage not admitted: vision, plans = 2` |
| F05 | admit.go | no trim in `refuseCustomPipeline` | `TestRunnerRefusesACustomPipelineFirst`: `a blank pipeline id is no pipeline: … custom pipelines are refused…` |
| F06 | admit.go | admission ignores `fork_document_config` | `TestAdmissionRequestMatchesThePlanRequest`: `doc differs`, `chunking_config differs`, `the document's fork_document_config was not sent` |
| F07 | admit.go | a model failure admits (request side skips `admitModels`' verdict) | `TestAdmitModelsIsSharedByRunAndRequest`: `request: <nil>` ×3, `request: <nil>; want the model refusal the run would not make` |
| F08 | runner.go | `admitModels` regardless of ranges (`if true`) | `TestAdmitModelsIsSharedByRunAndRequest`: `run: err = fork profile: embedding model: …, order = [], embedding lookups = 1` |
| F09 | admit.go | default `Admitters` returns `nil, nil` | `TestAdmissionsDefaultIsNotConfigured`: `default Admitters = <nil>, <nil>` |
| F10 | admit.go | `invalid` treated as admitted | `TestAdmitDocumentsRefusesAnInvalidDocumentByName`: `err = <nil>` |
| F11 | admit.go | `invalid` returned as a non-refusal error | same pin: `err = invalid source_name` |
| F12 | admit.go | no split at `MaxAdmitDocuments` | `TestPoolAdmitterSplitsADatasetAtTheFrameBound`: `… invalid request: 257 documents in one admit frame (1-256)` |
| F13 | purge.go | `Holds` = `covers` | `TestGuardHoldsItsTargetsUnderAnEnclosingGuard`: `inner holds b: false` |
| I01 | ingestion_service.go | `TransitionTaskToRunning` before the lease | `TestForkDeliveryLeasesBeforeTheTaskRuns`: `status RUNNING … want CREATED`/`SCHEDULED`, `status at the lease "RUNNING"` ×2; `TestForkBatchReparseKeepsAQueuedDeliveryWaiting`: `Parse = 500, document doc-b ingestion task is RUNNING…` |
| I02 | ingestion_service.go | lease only for CREATED/SCHEDULED (the narrow variant) | `TestForkDeliveryLeasesBeforeTheTaskRuns`: `inProgress 0, acks 1; want … renewed`, `released 0`, `nacks 0, acks 1; want a nack` |
| C04 | chunk.go | `Parse` drops `WithGuard` | `TestForkBatchReparseKeepsAQueuedDeliveryWaiting`: `Parse = 500, document doc-a is busy …` |
| D01 | document_ingest.go + document_parse.go | no batch pre-check and no in-clear check | `TestForkReparseRefusalLeavesTheDocumentUntouched`, `…RefusesTheWholeBatchFirst`: `Ingest = 0, <nil>` |
| D02 | admit.go | a stage refusal treated as admitted | the two above + `TestForkPatchRefusedParserChangeChangesNothing`: `PATCH = 0, <nil>` |
| D03 | document_parse.go | in-clear check after `Purge()` | `TestStartParseRefusalUnderTheGuardPurgesNothing`: `purged [doc-1] …`, `purged [doc-1 doc-1]` |
| D04 | document_parse.go | in-clear check before `GuardForkDocuments` | same pin: `admission calls [{… held:[false] …}]; want one, under the document's lease` |
| D05 | document_parse.go | skip the purge on a re-parse | `TestForkReparseAdmittedPurgesThenEnqueues`: `order = lease doc-1, admit doc-1, enqueue, release doc-1` |
| D06 | document_parse.go | the clear moved after the enqueue | same pin: `Ingest = 100, failed to enqueue document doc-1: … status: COMPLETED…` (a first attempt that discarded the enqueue response did not reorder anything and survived; replaced by this true reorder) |
| D07 | document_reparse.go | admit with the guard released, re-take after | `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears`: `order = lease doc-1, lease doc-2, release doc-1, release doc-2, admit … (4 acquisitions)` |
| D08 | document_ingest.go | the loop without `WithGuard` | same pin: `Ingest = 100, document doc-1 is busy…` |
| D09 | document_reparse.go | a fresh deadline per dataset | `TestForkReparseAdmissionDeadlineCoversEveryDataset`: `Ingest = 0, <nil>; want the request's deadline` |
| D10 | document_reparse.go | guard taken on the admission's deadline context | `TestForkReparseGuardOutlivesTheAdmissionDeadline`: `purge contexts [context canceled]` |
| D11 / C02 | admit.go | a worker error admits the batch | `TestForkReparseAdmissionFailureFailsClosed` (document): `Ingest = 0, <nil>`; (chunk): `Parse = 0, <nil>` |
| D12 | document_parse.go | supersede a queued task before the admission | `TestForkReparseQueuedTaskSupersededOnlyAfterAdmission`: `rows changed`, `Status:STOPPED … want it CREATED` |
| D13 | admit.go | drop `refuseCustomPipeline` from `AdmitDocuments` | `TestForkReparseRefusesACustomPipelineBeforeThePurge`: `Ingest = 0, <nil>`; `TestForkPatchRefusesACustomPipelineBeforeAnyWrite`: `PATCH = 0, <nil>` |
| D14 | admit.go | skip the source stat | `TestForkReparseRefusesAMissingOrResizedSource`: all five sub-cases `Ingest = 0, <nil>` |
| D15 | admit.go | existence only (size and bounds cases removed) | same pin: resized, empty and over-bound sub-cases `Ingest = 0, <nil>` |
| D16 | document_reparse.go | admit every dataset (no `Holds` filter) | `TestUpstreamReparseNeverAdmits`: `Ingest = 100, fork profile: dataset kb-plain has no fork profile` |
| D17 | document_parse.go | delete-only clear passes a re-parse marker | `TestDeleteOnlyIngestNeverAdmits`: `Ingest = 100, document doc-1: fork profile: stage not admitted: visual_graph` |
| D18 | admit.go | `Admits` true for any id | `TestAdmissionTokenCoversOnlyItsDocuments`: `doc-b under doc-a's token = <nil>`; `TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses`: `StartParseDocuments(doc-b) = <nil>` |
| D19 | purge.go | `Holds` = `covers` | `TestAdmissionTokenGapUnderTheBatchGuardAdmitsOrRefuses`: `StartParseDocuments(doc-b) = <nil>` |
| D20 | admit.go | `invalid` treated as admitted | `TestForkReparseRenamedDocumentIsRefusedByName`: `Ingest = 0, <nil>` |
| D21 | document_parse.go | `BeforePurge` before the admission | `TestStartParseHooksRunInTheirSlots`: `order = lease doc-1, before-purge(…), admit doc-1, …`; `a hook ran for a refused document` |
| D22 | document_parse.go | `BeforePurge` after `Purge()` | same: `order = … purge doc-1, before-purge(…) …`; before-purge error: `purged [doc-1]` |
| D23 | document_parse.go | `Publish` before the clear | same: `order = publish, lease doc-1, …`; `published after a failed clear`; hooks on refused / RUNNING |
| D24 | document_parse.go | `Publish` error ignored | same: `err = <nil>` |
| D25 | document_parse.go | `BeforePurge` before the RUNNING/STOPPING refusal | same: `a hook ran past the RUNNING refusal: before-purge(task RUNNING, <nil>)` (+ order, refused) |
| D26 | document_dataset_update.go | PATCH admission after `Purge()` | `TestForkPatchRefusedParserChangeChangesNothing`: `rows changed`, `purged [doc-1]` |
| D27 | document_dataset_update.go | PATCH admission after the meta/name/parser_config writes | same pin: `rows changed` |
| D28 | document_dataset_update.go | admit the stored document | `TestForkPatchAdmitsTheWouldBeDocument`: `PATCH = 102, document doc-1: … custom pipelines are refused…` |
| D29 | document_dataset_update.go | admit with the PATCH guard released | same pin: `admission calls [{… held:[false] …}]` |
| D30 | document_dataset_update.go | skip the PATCH purge | `TestForkPatchAdmittedPurgesThenResets`: `order = lease doc-1, admit doc-1, release doc-1` |
| D31 | document_dataset_update.go | admit every PATCH (`if true`) | `TestForkPatchWithoutResetNeverAdmits`: `admissions 3, purges []` |
| C01 | chunk.go | `Parse` without `PrepareForkReparse` | `TestForkReparseRefusesTheWholeBatchFirst`: `Parse = 0, <nil>`; `…AdmissionFailureFailsClosed`: `Parse = 0, <nil>`; `…ThroughParsePassesTheToken`: `Admission:<nil> … (leases held 0)` |
| C03 | chunk.go | the loop gets no token | `TestForkReparseThroughParsePassesTheToken`: `Admission:<nil> … (leases held 2)` |
| C05 | chunk.go | guard released before the loop | same pin: `(leases held 0)` |

Two mutation expressions had to be corrected before they compiled or applied (D15 first left `size` unused; F08/F09
first used a perl delimiter that clashed with the code's braces); the reported rows are the corrected runs.

### Design notes and deviations

1. **`admitModels` returns the resolved configs** (`admittedModels{vision, chat, embedding}`); the run uses them for
   its ranges and the request discards them. Its input is `modelNeeds{vision, settings, toc}` built from the plan or
   from the worker's verdict (the plan named it `v Verdict`). Run-only checks are `runOnlyChecks` (range cap, LLM
   cache, chat key), kept in `Run` before `admitModels` — the same relative order as today's `visionRun`/`chatRun`.
   Error texts of every check are unchanged.
2. **A model failure at the request is a refusal**, except a context deadline/cancel, which is returned as itself. The
   resolvers do not distinguish "unresolvable" from a transient database error, so a transient model-lookup error is
   answered `CodeDataError` naming the document (fail-closed; nothing changes). The plan's "model lookup error that is
   not a refusal" has no separable signal today.
3. **Source stat errors**: missing object, size ≠ row, size outside 1–128 MiB and a backend without `ObjectSizer` (or
   no `SourceAddress`) are refusals naming the document; a storage error or an address-resolution error is returned as
   itself (`CodeExceptionError`/`CodeServerError`).
4. **Admissions shape**: the plan's `Store` is the narrow `AdmissionStore` (profile + `fork_document_config`;
   `SQLStore` satisfies it); `Objects` and `SourceAddress` are separate fields, as §2.3 lists them; `PoolAdmitter.Pool`
   is the `visioncanonical.AdmitCaller` interface (`*worker.Pool` satisfies it), so `PoolAdmitter` reuses `CallAdmit`
   (request checks, result check) instead of a second marshaller. The admit frame's request id is
   `admit-<kb id>-<offset>-<base36 nanos>`.
5. **Refusal error**: `RefusalError` (exported, with `JoinRefusals`) joins the reasons with `"; "` and unwraps to
   `ErrNotAdmitted`; each reason is `document <id>: <reason>`, where a stage refusal reads `fork profile: stage not
   admitted: <labels>`, a not-judged document `fork profile: request not admissible: <code>`, the pipeline refusal
   `fork profile: stage not admitted: custom pipelines are refused in fork-profile datasets`. `PrepareForkReparse`
   collects the refusals of every dataset of a request before answering (non-refusal errors return at once).
6. **`ErrAdmissionNotConfigured` text**: "fork profile: re-parse admission is not configured in this process
   (fork_sidecar.admit); a re-parse of a fork-profile document is refused" — process-neutral, since the API returns it
   too until step 4 wires the pool (the plan's text named only the connector sync).
7. **`clearDocumentParseResults` keeps its 3-argument signature** as the delete-only entry (existing tests call it);
   the re-parse slot lives in `clearParseResults(…, *reparseClear)`. Same behaviour as the plan's
   `(…, reparse *Admission, isReparse bool)`.
8. **Hook names**: v2.2 Q2's pre-purge hook is `StartParseOptions.BeforePurge`; `Publish` as planned. Neither is used
   by a caller yet (step 3b).
9. **The per-document admission runs on the request context** with its own `AdmitBudget` deadline (not on the guard's
   lease context, which is unexported); a lost lease cancels the purge that follows, as before.
10. **`Ingest`'s loop error mapping is unchanged**: a refusal raised by a clear inside the loop (only possible through a
    token gap) still answers `CodeExceptionError`; the batch refusal before the loop answers `CodeDataError`.
11. **The PATCH admits through `admitForkReparse`**, the clear's own helper (one extra dataset read), so both share one
    code path (kb + tenant reads, `AdmitDocuments`, deadline). Refusal and error both answer `CodeDataError` (§2.9.4).
12. **Fixture (§4.2)**: `fakeUploadStorage` itself was not given `ObjectSize`; the pins use `sizedStorage`, which embeds
    it and adds `ObjectSize` with per-key size overrides (needed for the empty and over-128-MiB cases without
    allocating 128 MiB), and the bare `fakeUploadStorage` is the "backend without `ObjectSizer`" case.
13. **Engine assertions**: the document pins run with `docEngine = nil` (as `testDocumentService`), so "no engine
    `DeleteChunks`" is covered by the purger, row snapshot and enqueue assertions rather than an engine recorder.
14. **`TestForkReparseQueuedTaskSupersededOnlyAfterAdmission`** is driven through `StartParseDocuments` (the clear's
    own admission): through `ChunkService.Parse` the batch refusal precedes every clear, so the plan's mutation (supersede
    before the admission, inside the clear) is unreachable there. The E2 variant is `TestParseRefusalKeepsAQueuedTask`.
15. **`TestSyncerModeRefusesForkReparseByDesign`** (v2 §4.2) is left to step 3b: it asserts through `Upsert`, whose order
    is 3b's. The default-hook refusal through the clear is pinned here (`TestStartParseRefusalUnderTheGuardPurgesNothing`,
    second half; `TestAdmissionsDefaultIsNotConfigured`).
16. **A1 records (v2.2 #2/#4)** are step 6 text; the code comment in `handleAndExecute` states "for every status" and
    the nack of a profile-read error, and the #4 sub-case is pinned ("profile read fails": a non-fork COMPLETED delivery
    now nacks).
17. **For step 6 (records)**: L23's pin anchor `TestRunnerPurgesAPriorRunFirst` is now
    `TestRunnerPurgesAPriorRunOnlyAfterAdmission` (renamed here, v2 §5.1); L24's run-side text (A1.3) and the v2.2 #2
    MaxDeliver widening / #4 profile-read nack; L19's anchor loses `fork_document.go`'s pipeline check; L32 anchors gain
    `document_reparse.go` `PrepareForkReparse`, `document_parse.go` `clearParseResults`, `forkrun/admit.go`.
18. **Order assumption in one pin**: `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` expects `lease doc-1,
    lease doc-2`, i.e. `GuardDocumentsByID`'s JOIN returning rows in insertion order (SQLite rowid; the query has no
    `ORDER BY`). On another database that pin may need an order-insensitive comparison of the two leases.

### Not verified here

- No real admission worker: every pin uses a fake `Admitter` or a fake pool (`TestPoolAdmitterSplits…` goes through
  the real `CallAdmit` checks). The real pool path is step 1's integration test; the API wiring is step 4.
- No MySQL: SQLite only. `GuardDocumentsByID`'s JOIN and the per-document `DeleteIfTerminal` ran on SQLite.
- `cmd/` compiled and its tests passed, but no binary was built and no `--api/--ingestor/--syncer --help` was run
  (step 4).
- No code review yet (§7 step 5: `codex-code-reviewer` on the diff).
- The `handleAndExecute` change was exercised only with the in-memory task handle and fake locks; the NATS
  `MaxDeliver` exhaustion widening (v2.2 #2) is a record, not tested.

## Implementation: steps 3b-4

Scope: v2 §2.5, §2.6, §7 steps 3b and 4 with v2.1 A4, A6, A7 and v2.2 Q2, Q3, #1, #5, #6, #7. Base `5575cda07`, not
committed. Not touched: records (step 6: L32, L19/L20/L23/L24, `CANONICAL.md`, ledger), the lab config,
`internal/forkquery/labdata/`, `vision_sidecar/`. No container was started, restarted or written to except the pinned
offline builder runs and four `docker run --rm --network none` `--help` probes of the built binary. Logs `pbp-s4-*.log`
in the session scratchpad; mutations through `pbp-s4-mut.sh` (a copy of step 3's harness: scratch copy, read-only bind
over `/src/<file>`, live tree never written; diffs in `pbp-s4-mut/<id>/mutation.diff`).

### Files

| File | Change |
|---|---|
| `internal/service/document/sync_document.go` | `Upsert` reordered (below). `syncStagedObject{key, armed}` replaces the `cleanupLocation` bool. `insertSyncDocument`: `doc.ContentHash = nil` before `InsertDocument`; the location write stores `{"location": key, "content_hash": nil}` (v2.2 #5), then disarms; `addFileFromKB`/location-write failures go through `rollbackSyncInsert` (re-arms only when the row delete succeeded); metadata; `StartParseDocuments{}` with `auto_parse`; `commitSyncDocument` last. `updateSyncDocument`: reads `prev` (row location + linked file row location) before any write; builds `next` (copy of the row with the new name, size, type, suffix, source_type, staged location, hash nil); `publish` = one `UpdateByID` of those six fields plus `content_hash: NULL` → disarm → `updateSyncDocumentFile(next)` → metadata; with `auto_parse` `StartParseDocuments(&next, {RerunWithDelete, BeforePurge: UpdateByID(content_hash: NULL), Publish: publish})`, without it `publish(ctx)`; if the publish write was made, `retireSyncObjects` (success or failure, v2.2 #6 step 4b); then the error; then the commit. New helpers `commitSyncDocument`, `syncDocumentFileLocation`, `retireSyncObjects`, `isSyncStagedKey`, `syncObjectNamed`, `writeSyncMetadata`, `stringValue`. Deleted: `publishSyncDocument`, `afterSyncDocumentUpsert` (no callers left). `ensureSyncDocumentPostWrite` uses `writeSyncMetadata` (same behaviour). |
| `internal/service/document/sync_document_test.go` (new) | §4.3 / A4.4 / A6.3 / A7.3 / v2.2 #1 pins, the end-state tables (below), fixture `syncFixture` on `newReparseFixture`. |
| `internal/ingestion/forkrun/admit.go` | `PoolAdmitter.Timeout`: one frame's call gets `context.WithTimeout(ctx, Timeout)` when > 0 (`fork_sidecar.admit.timeout` had no consumer). |
| `internal/ingestion/forkrun/admit_test.go` | `TestPoolAdmitterBoundsOneCallByItsTimeout`, `deadlinePool`. |
| `internal/ingestion/service/fork_document.go` | `NewForkModels(catalog *forkrun.FactoryCatalog) forkrun.Models` exported; `newForkRunner` uses it (one construction path). |
| `cmd/fork_admission.go` (new) | `startForkAdmission(cfg)`: admit not enabled → no-op stop, `Admitters` untouched; else requires `python`/`dir`, `chat_model` stub/cloud (as `newForkRunner`), manifest + `LoadFactoryCatalog`, storage and `dao.DB`; `visioncanonical.NewAdmitPool(forkAdmitPoolConfig(sidecar))`, `pool.Start()`, `forkrun.Admitters` = `forkAdmissions(...)`; stop restores the default, then `pool.Stop()`. `forkAdmitPoolConfig`: `-B <dir>/canonical_admit.py`, env, dir, admit workers/queue/startup_budget/max_rss, the query pool's RSS interval, stop grace and backoffs. `forkAdmissions`: `PoolAdmitter{Pool, Timeout: admit.timeout}`, `SQLStore{DB: dao.DB}`, storage, `document.NewDocumentService().GetDocumentStorageAddress`, models, chat mode, stub URL (the 3a snippet). |
| `cmd/fork_admission_test.go` (new) | `TestForkAdmissionWiring`. |
| `cmd/ragflow_server.go` | `startServer` (API mode): `startForkAdmission` right after `startForkRetrieval`, `defer stopForkAdmission()` (runs before the retrieval's stop). `runSyncer`: comment only; the default hook stays (§2.6). |
| `build.sh` | `cmd/fork_admission.go` added to the server's explicit file list (`:662`). |

### Design notes

1. **Order (update path, v2.2 Q2).** Nothing of the new source is written before the parse start passed the address
   check, the RUNNING/STOPPING refusal, the lease, the admission (on `next`: new location, size, name) and the stat.
   `BeforePurge` writes the NULL hash right before `forkGuard.Purge()`, so a refusal or a busy lease changes nothing,
   hash included (the refusal pin asserts H0). The publish write always stores `content_hash = NULL`: required without
   `auto_parse` (no clear), harmless with it (v2.1 review Q2); it also covers a publish after a clear whose
   `BeforePurge` ran.
2. **R1.** The staged object's removal is disarmed in the same step as the successful write that makes a row name it
   (insert: location write; update: publish write), and re-armed only by a successful insert rollback. Upstream defect
   fixed: any `StartParseDocuments` error before the publish write removes the staged object and leaves the row
   unchanged; any error after it keeps the object the row names.
3. **Insert (v2.2 #5).** The row is inserted without the blob's hash (GORM writes the column default `''`), then the
   location write stores NULL explicitly; the pin asserts `content_hash IS NULL`. Nilling the hash before the insert
   too keeps a crash between insert and location write from leaving a row whose hash equals the source (it would be
   taken by the skip path and fail on an empty location at every sync).
4. **Retirement (§2.5.3, A7, v2.2 #1, #6).** Runs once the publish write was made (also when the attempt then fails),
   on `context.WithoutCancel`, through `removeObjectBestEffort`; errors and kept keys are logged, never returned. A
   `prev` key is removed only when it is not the new key, has the staged shape `sync/<src>/.staged/<token>/<doc_id><ext>`
   for this document, and no `document` or `file` row of any dataset has `location = K` (two indexed `COUNT` lookups);
   without `auto_parse` nothing is retired while the document's task is RUNNING/STOPPING (or unreadable). The
   reference check subsumes v2's "own row / own file row" condition.
5. **`next.ContentHash = nil`**, so the admission's `chunking_config.content_hash` is `""`, what the run sends before
   the commit (A10).
6. **`PoolAdmitter.Timeout`** (step 4 gap): `fork_sidecar.admit.timeout` was parsed but consumed nowhere; it now bounds
   one frame's pool call (queue wait included); `AdmitBudget` still bounds the request.
7. **Admission pool lifecycle.** Started in API mode only, before the handlers and the HTTP server; `Pool.Start` does
   not block, so for the first ~27 s (M4 cold start; budget 81 s) a fork-profile re-parse waits within its
   `AdmitBudget`/timeout and fails closed with an error if the worker is not ready.

### Deviations from the plan, with reasons

1. **Retirement keeps the `published` guard although the reference check makes it redundant** (M16 below survives:
   without a publish write the row and file row still name every `prev` key). Kept as the plan's stated point and to
   avoid two lookups per failed attempt.
2. **Post-publish failure injection.** `SetDocumentMetadata` is skipped with the tests' nil engine, so the plan's
   "metadata write error" sub-cases use the file-row update (GORM callback on `file` updates with `location`) or the
   broker publish error; both sit in the same end-state row. The "clear after the purge" case uses the injectable
   `purgeTaskState` (A4.3 lists task state among those steps) instead of an engine `DeleteChunks` error.
3. **`TestSyncUpsertBusyParseStartChangesNothing`'s second step asserts the new task SCHEDULED**, not CREATED: the
   recording broker accepts the publish and `markScheduledAfterPublish` advances it. A fork sub-case (busy lease)
   was added beside the RUNNING one.
4. **`TestSyncUpsertRefusedReparseChangesNothing` asserts H0** (v2.2 Q2), and also that the admitted record is the
   would-be row (staged location, new size); the latter was added after mutation M19 survived the first table.
5. **Mutation pairings (v2.2 #7).** "Write the hash in the publish" and "disarm only at return" are paired with the
   post-publish pins, not the refusal/busy pins; the refusal pin's replacement mutation is "write the NULL before the
   parse start" (M02).
6. **`cmd/fork_admission.go` is a new file** (needs the `build.sh` list entry; a `./cmd/` test run would not notice
   its absence there). Step 6 should name it beside `fork_retrieval.go` in the rebase invariant that records the list.
7. **`build.sh`'s one-word list edit was applied with `sed`**, not Edit (process note); every other source edit went
   through Edit/Write; `gofmt -w` was run on the three test files.

### Tests (exact output lines)

New pins, verbose (`pbp-s4-pins2.log`, `builder-test.sh ./internal/service/document/ ./internal/ingestion/forkrun/
./cmd/ -count=1 -run 'Sync|ForkAdmission|PoolAdmitter' -v`), all PASS:

```
--- PASS: TestSyncDocumentUpsertRemovesStagedBlobWhenInsertFails (0.02s)
--- PASS: TestSyncDocumentUpsertRemovesStagedBlobWhenUpdateFails (0.02s)
--- PASS: TestSyncUpsertRefusedReparseChangesNothing (0.02s)
--- PASS: TestSyncerModeRefusesForkReparseByDesign (0.02s)
--- PASS: TestSyncerModeRefusesAnUnparsedInsertedForkDocument (0.02s)
--- PASS: TestSyncUpsertBusyParseStartChangesNothing (0.04s)
--- PASS: TestSyncUpsertFailureAfterPublishKeepsTheSource (0.03s)
--- PASS: TestSyncInsertFailureAfterPublishKeepsTheSource (0.02s)
--- PASS: TestSyncInsertRollbackRemovesTheStagedObject (0.02s)
--- PASS: TestSyncUpsertSourceReversionReparses (0.09s)
--- PASS: TestSyncUpsertEnqueueErrorAfterBrokerPublish (0.02s)
--- PASS: TestSyncUpsertRetiresTheSupersededStagedObject (0.71s)
--- PASS: TestSyncUpsertKeepsAnObjectAnotherDatasetNames (0.03s)
--- PASS: TestSyncUpsertEndStates (0.34s)
--- PASS: TestSyncInsertEndStates (0.13s)
--- PASS: TestPoolAdmitterSplitsADatasetAtTheFrameBound (0.01s)
--- PASS: TestPoolAdmitterBoundsOneCallByItsTimeout (0.00s)
--- PASS: TestForkAdmissionWiring (0.00s)
```

Subtests (all PASS): busy `fork=false`, `fork=true`; reversion `after the publish (file row)` and `after the purge
(task state)` × `fingerprint=true/false`; retirement `retired on success`, `retired in the failing attempt, the next one
retires its own`, `kept while the file row names it`, `kept for a running task without auto_parse`, `retired without
auto_parse when no run reads it`, `a removal error does not fail the sync`; cross-dataset `document`, `file`; the 18 and
6 end-state rows below. The two existing staged-object tests pass with their bodies untouched (the update one now fails
at the `prev` file-row read, still before any row names the staged object).

Final sweep (`builder-test.sh ./internal/ingestion/... ./internal/service/... ./internal/handler/... ./internal/syncer/...
./internal/visioncanonical/ ./internal/storage/... ./internal/forkquery/... ./internal/router/ ./internal/server/...
./cmd/ -count=1`, `pbp-s4-final.log`; run after the M19 record assertion was added, which the verbose log above
predates; that pin re-run alone afterwards, `pbp-s4-refusal-v.log`: `--- PASS:
TestSyncUpsertRefusedReparseChangesNothing (0.02s)`): exit 0, 47 `ok`, no FAIL. Relevant:

```
ok  	ragflow/internal/ingestion/forkrun	1.383s
ok  	ragflow/internal/ingestion/service	4.430s
ok  	ragflow/internal/service	5.684s
ok  	ragflow/internal/service/chunk	0.687s
ok  	ragflow/internal/service/document	6.388s
ok  	ragflow/internal/service/file	0.243s
ok  	ragflow/internal/handler	1.004s
ok  	ragflow/internal/syncer	4.209s
ok  	ragflow/internal/syncer/connector	1.192s
ok  	ragflow/internal/visioncanonical	0.126s
ok  	ragflow/internal/storage	0.176s
ok  	ragflow/internal/forkquery	2.875s
ok  	ragflow/internal/forkquery/labdata	1.102s
ok  	ragflow/internal/forkquery/route	11.714s
ok  	ragflow/internal/forkquery/worker	8.644s
ok  	ragflow/internal/router	0.055s
ok  	ragflow/internal/server	0.007s
ok  	ragflow/internal/server/config	0.006s
ok  	ragflow/cmd	0.051s
```

`gofmt -l internal/service/document internal/ingestion/forkrun internal/ingestion/service cmd`: empty.

### End-state tables as tests (v2.2 #6)

`TestSyncUpsertEndStates`: committed synced document (staged-shape key K0, H0, COMPLETED task, counters, ledger,
inventory, file row naming K0), a changed sync failing at the row's point; asserted after the attempt: row, previous
object, staged objects, purge, task; then the next identical sync must publish and commit H1 with only its own object
left. Crash rows are records (not testable in-process); a metadata failure needs an engine and shares the file-row row.

| Row (auto_parse unless noted) | Dataset | Row after | K0 | Purged | Task |
|---|---|---|---|---|---|
| staging (`Put`) | upstream | unchanged, H0 | kept | no | COMPLETED |
| invalidation write (`BeforePurge`) | fork | unchanged, H0 | kept | no | COMPLETED |
| RUNNING / STOPPING task | upstream | unchanged, H0 | kept | no | RUNNING / STOPPING |
| busy lease, admission refusal, source stat | fork | unchanged, H0 | kept | no | COMPLETED |
| clear after the purge (task state) | fork | unchanged, NULL | kept | yes | COMPLETED |
| publish write | fork | unchanged, NULL | kept | yes | none |
| file row | fork | new object, NULL | kept (file row names it) | yes | none |
| enqueue: run identity | fork | new object, NULL | retired | yes | none |
| enqueue: run identity, rollback failed | fork | new object, NULL | retired | yes | CREATED |
| enqueue: broker publish | fork | new object, NULL | retired | yes | FAILED |
| enqueue: scheduled mark after the broker | fork | new object, NULL | retired | yes | CREATED (1 message) |
| commit | fork | new object, NULL | retired | yes | SCHEDULED |
| no auto_parse: publish write | upstream | unchanged, H0 | kept | no | COMPLETED |
| no auto_parse: file row | upstream | new object, NULL | kept | no | COMPLETED |
| no auto_parse: commit | upstream | new object, NULL | retired | no | COMPLETED |

`TestSyncInsertEndStates` (insert path, `auto_parse`): location write and file-manager link → row rolled back, staged
object removed, next sync inserts (`added`); link with a failed rollback → row kept naming its object, NULL; run
identity → row kept, NULL, no task; broker publish → row kept, NULL, task FAILED; commit → row kept, NULL, SCHEDULED;
each next sync takes the update path (`updated`) and commits.

### Mutation table

Every mutation applied to a scratch copy only; `-run 'Sync|Syncer'` on `./internal/service/document/` for
`sync_document.go` and F03, `PoolAdmitter` for F01/F02, `ForkAdmission` for `cmd`. Summary `pbp-s4-mut-summary.log`.

| Id | File | Mutation | Failing pins, line |
|---|---|---|---|
| M01 | sync_document.go | v1 order: publish before the parse start | `…RefusedReparseChangesNothing`: `state changed`, `stored fingerprint ""`; `TestSyncerModeRefusesForkReparseByDesign`, `…UnparsedInsertedForkDocument`, `…BusyParseStartChangesNothing`: `state changed`; `…SourceReversionReparses` |
| M02 | sync_document.go | write the NULL before the parse start (A4 2b, replaced by Q2) | `…RefusedReparseChangesNothing`: `stored fingerprint ""; want "6378…"`; both syncer-mode pins, busy pin: `state changed`; `TestSyncUpsertEndStates` |
| M03 | sync_document.go | `BeforePurge` writes nothing | `…SourceReversionReparses`: `after the failure: fingerprint "fp-0" (present true), NULL false` (×2 variants); `TestSyncUpsertEndStates` `clear after the purge`: `row names … NULL false; want it unchanged with no hash` |
| M04 | sync_document.go | publish writes the new hash | `…FailureAfterPublishKeepsTheSource`: `hash NULL false`; `…SourceReversionReparses`: `fingerprint "fp-1"`; `…EnqueueErrorAfterBrokerPublish`: task stays CREATED (second sync skipped); `…Retires…`: two staged objects; end-state new-object rows `NULL false` |
| M05 | sync_document.go | publish writes the old hash back | `…FailureAfterPublishKeepsTheSource`; `…SourceReversionReparses` (a): `fingerprint "fp-0" … NULL false`; `…EnqueueErrorAfterBrokerPublish`; end-states (4 rows) |
| M06 | sync_document.go | update: disarm only at return (today) | `…FailureAfterPublishKeepsTheSource`: `(present false)`; `…EnqueueErrorAfterBrokerPublish`; `…Retires…`: `after attempt 1: []`; end-states (5 rows `present false`) |
| M06b | sync_document.go | insert: disarm only at return | `TestSyncInsertFailureAfterPublishKeepsTheSource`: `(present false)`; `TestSyncInsertEndStates` (4 rows `staged []`) |
| M07 | sync_document.go | insert keeps the blob hash, no NULL in the location write (v2) | `…UnparsedInsertedForkDocument` (`after the insert`); `TestSyncInsertFailureAfterPublishKeepsTheSource`: `content_hash IS NULL false`; `TestSyncInsertEndStates` (4 rows) |
| M08 | sync_document.go | insert: drop only the explicit NULL (column default `''`) | same three pins: `content_hash IS NULL false` |
| M09 | sync_document.go | no re-arm after the rollback | `TestSyncInsertRollbackRemovesTheStagedObject`: `staged objects [...] left after the rollback`; `TestSyncInsertEndStates` |
| M10 | sync_document.go | re-arm even when the rollback failed | `TestSyncInsertEndStates` `rollback failed`: `staged [], NULL true; want the row naming its object` |
| M11 | sync_document.go | retire only after the commit (v2 point) | `…FailureAfterPublishKeepsTheSource`, `…EnqueueErrorAfterBrokerPublish`: two staged objects; `…Retires…`: `after attempt 1: [... t0 ...]`; end-states (5 rows `previous object present true (want false)`). (First expression did not compile, `published` unused; corrected with `_ = published`.) |
| M12 | sync_document.go | no reference check | `…Retires…`: `the object the file row still names was removed`; `…KeepsAnObjectAnotherDatasetNames`: both sub-cases; end-state `file row` rows |
| M13 | sync_document.go | reference check on `document` rows only | `…Retires…` (file row); `…KeepsAnObject…/file`; end-states |
| M13b | sync_document.go | reference check on `file` rows only | `…KeepsAnObjectAnotherDatasetNames/document`: `removed an object another dataset's row names` |
| M14 | sync_document.go | no RUNNING check without auto_parse | `…Retires…`: `removed the object a running task may read` |
| M15 | sync_document.go | no staged-shape check | `…BusyParseStartChangesNothing` (both): `a previous key of another shape is never removed` |
| M16 | sync_document.go | retire even without a publish write | **survives** (equivalent: without the publish write the row/file row still name every `prev` key; deviation 1). (First expression did not compile; corrected to `published \|\| true`.) |
| M17 | sync_document.go | commit before the parse start | `…RefusedReparseChangesNothing`: `attempt 2: Upsert = <nil>` (skipped); syncer-mode and busy pins `state changed`; end-states `hash "f7c5…"; want it unchanged with H0` |
| M19 | sync_document.go | admit the stored row instead of `next` | first table: **survived** (the stat skew hit K0 too, also a staged key); after adding the record assertion: `…RefusedReparseChangesNothing`: `admitted record location sync/github/.staged/t0/doc-1.pdf, size 14; want the staged object of 23 bytes` |
| M20 | sync_document.go | `prev` without the file row's location | `…SourceReversionReparses` (a), `…Retires…`, end-states `file row`: `staged objects [... t0 ...]; want only the one the row names` |
| F01 | forkrun/admit.go | `PoolAdmitter` ignores `Timeout` | `TestPoolAdmitterBoundsOneCallByItsTimeout`: `deadline is 59m59.99s away; want about 5s` |
| F02 | forkrun/admit.go | `Timeout` on a fresh context (drops the request's deadline) | same: `request earlier than the timeout: … 1m0s away; want about 1s` |
| F03 | forkrun/admit.go | not-configured admits (`&Admission{}, nil`) | `TestSyncerModeRefusesForkReparseByDesign`: `Upsert = <nil>`; `…UnparsedInsertedForkDocument`: `second Upsert = <nil>` |
| C01 | cmd/fork_admission.go | `canonical_query.py` | `TestForkAdmissionWiring`: `pool config = {… Args:[-B /sidecar/canonical_query.py] …}` |
| C02 | cmd/fork_admission.go | `PoolAdmitter.Timeout` 0 | same: `Admitter = {Pool:{} Timeout:0s}` |
| C03 | cmd/fork_admission.go | `StartupBudget` from `Timeout` | same: `StartupBudget:10s` |
| C04 | cmd/fork_admission.go | `SourceAddress` = the row's own location | same: `SourceAddress(doc-2) = "kb-1", "doc.pdf"; want "folder-1", "files/doc.pdf"` |
| C05 | cmd/fork_admission.go | no not-enabled early return | same: `fork_sidecar.python and fork_sidecar.dir are required` |
| C06 | cmd/fork_admission.go | chat mode always stub | same: `ChatMode:stub` |
| C07 | cmd/fork_admission.go | workers from `query` | same: `Workers:0` |

### Build and binary checks

- `builder-build.sh --go` (`pbp-s4-build.log`): exit 0; the server link line is `go build -tags cgo,static,sonic -o
  /src/bin/ragflow_server cmd/ragflow_server.go cmd/deepdoc_server_ee.go cmd/fork_retrieval.go cmd/fork_admission.go`;
  `/mnt/backup/ragflow-go-lab/build/bin/ragflow_server` 311,353,344 bytes, 2026-10-09 21:22:19 UTC, sha256
  `a8e0c269f855120f…`.
- `readelf -p .comment … | grep -i lld`: `Linker: Ubuntu LLD 20.1.8`.
- `docker run --rm --network none --entrypoint /bin/sh -v …/ragflow_server:/x/ragflow_server:ro ragflow-go-lab-app:local
  -c '/x/ragflow_server <mode> --help'`: each prints its mode's usage (`printHelp` exits 1 by design):
  `Usage: /x/ragflow_server --api [OPTIONS]` / `RAGFlow API Server`; `--ingestor` / `RAGFlow Ingestion Worker - Document
  ingestion processing`; `--syncer` / `RAGFlow Sync Service - Sync files from source to RAGFlow`; `--admin` / `RAGFlow
  Admin Server`.

### For step 6 (records)

L32: the `Upsert` order (Q2 hook, publish NULL, insert NULL), retirement after the publish with the cross-dataset
reference check (and the remaining race: a `convertFiles` that read K before the file-row update and inserts after the
check), the end-state tables' pins, `PoolAdmitter.Timeout`, `cmd/fork_admission.go` on `build.sh`'s list, the syncer's
default hook (`runSyncer` comment). The `published` guard is redundant with the reference check (M16).

### Not verified here

- No real admission worker, MySQL, MinIO or NATS: SQLite, the fake admitter/broker/storage, GORM write faults. The
  admit pool inside a running API process (start-up next to the query pool, `canonical-admit: ready` in the api log)
  is lab acceptance (§4.7), not run: the lab config has no `fork_sidecar.admit` and no container was restarted.
- `startServer`'s call of `startForkAdmission` is covered by the build and review only; the unit pin covers the
  composition helpers and the not-enabled path, not `pool.Start` or the stop's restore of the default hook.
- The OSS aliasing case (v2.2 #1) is pinned through row lookups only; no OSS backend was exercised.
- `SetDocumentMetadata` failures (engine) were not injected; they sit in the file-row row of the table.
- No code review of this diff yet (§7 step 5).

## Fix round (review_pbp_impl.md) and records

Scope: `review_pbp_impl.md` finding 1 (Medium) and §7 step 6 (records: v2 §5, v2.1 A12, v2.2, the step sections'
"for step 6" notes, the review's gaps). Base `f966790c0`, not committed. Not touched: `internal/forksettings/`,
`internal/forkquery/labdata/`, `vision_sidecar/` code (only `CANONICAL.md`, which had no uncommitted change when
checked right before the edit). No container was started, restarted or written to; Go runs through the pinned offline
builder (`builder-test.sh`), logs `pbp-fix-*.log` in the session scratchpad.

### Files

| File | Change |
|---|---|
| `internal/service/document/sync_document.go` | `commitSyncDocument(ctx, docID, key, hash, action)`: `UPDATE document SET content_hash = ? WHERE id = ? AND location = ?` (the attempt's staged key); 0 rows → `common.Warn`, result `skipped`, no error. Both callers (insert and update path) pass `staged.key`. `updateSyncDocument`: the outer read of `prev` is gone; `publish` re-reads the row's location and its file row's location right before its write (`replaced`), and the retirement takes `replaced`; without `auto_parse` the publish runs under `lockDocumentParse` (with `auto_parse` it already runs under it inside `StartParseDocuments`). `insertSyncDocument`: insert, location write, file link and metadata run as one publish under `lockDocumentParse` (released before `StartParseDocuments`). `ensureSyncDocumentPostWrite(ctx, input, docID)`: under `lockDocumentParse` it re-reads the row and writes the file row and metadata from it (it used the row read before the skip decision). |
| `internal/service/document/sync_document_test.go` | `syncStore.beforePut`/`beforeRemove` one-shot hooks; `TestSyncUpsertInterleavedAttemptsCommitOnePair` (4 orders × `auto_parse`), `TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow` (2 orders × `auto_parse`); helpers `newInterleavedSync`, `concurrentlyAt`, `assertOneAttemptCommitted`. |
| `internal/ingestion/forkrun/purge.go` | `GuardDocumentsByID`: `ORDER BY d.id` per batch (the review's SQLite-order caveat; leases in document id order on every database). |
| `internal/service/document/document_reparse_test.go` | `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears`: documents inserted and requested as doc-2, doc-1; the leases are expected in id order. |
| `docs/develop/go_lab_rebase_prompt.md`, `vision_sidecar/CANONICAL.md`, `docs/develop/go_migration_execution.md`, `labdata_implementation_report.md` §7.1 | Records (below). |

### Design

1. **Fence.** The commit matches only while the row names the attempt's own staged key, which is unique per attempt
   (`GenerateToken()`), so the row's (location, hash) pair is always one attempt's. A missed fence means another
   attempt published over this one after its publish; that attempt read this one's key as replaced and retired it.
   The result is `skipped` (no syncer code reads the action today; `Upsert` has one caller,
   `SyncRunner.processDocument`); the sync is not failed. MySQL's `RowsAffected` counts
   changed rows: the commit always moves NULL to a hash and `BeforeUpdate` sets the timestamps, so a matched row
   always counts.
2. **What a publish replaces is read under the parse lock.** The review's interleaving (B inside A's publish→commit
   window) is closed by the fence alone; the stale-read interleavings are not: B reads the row, A publishes K_A (and
   may finish), B publishes K_B over K_A, and B's first read never named K_A. The re-read inside the publish, under the
   lock that serializes every location write of the document in the process, names exactly what the write replaces.
   The row's location is re-read too, not only the file row's: after a file-row failure the two differ (pinned).
3. **Insert path under the lock.** Without it, an update attempt can publish between the insert and its location
   write and both attempts link a file row (two `file2document` rows; pinned).
4. **Skip path.** A skip that read the row before another attempt published wrote the file row from that old read:
   the file row then named an object the other attempt had retired. It is the same interleaving class and new to this
   slice (per-attempt keys plus retirement; upstream wrote one fixed key), so it is fixed here.
5. **No self-retirement on a missed fence.** In-process, the attempt that published second always retires the
   replaced key from its re-read, so a fenced-out attempt retiring its own key would be an equivalent (unpinnable)
   mutation. Kept keys (RUNNING task without `auto_parse`, removal error) stay logged orphans, as before.
6. **One syncer process.** The parse lock is in-process (the `auto_parse` clear already relies on it). Across
   processes the fence still keeps the pair, but retirement completeness and the file row's agreement do not hold;
   recorded in L32.
7. **Found while tracing, recorded not fixed (L32 open deviation).** Between attempt A's parse start (lock released)
   and A's fenced commit, B's clear can supersede A's queued task and purge, then fail before B's publish write. A's
   commit still matches K_A and stores H_A over the purged output. The skip path re-enqueues only when no task row
   exists, so if B failed between the supersede and the task delete (`purgeTaskState`) the document stays unparsed
   until its source changes or a user re-parses. Closing it needs the commit inside the parse start's lock (a new
   `StartParseOptions` hook) or a task-identity fence; both are outside finding 1's fix as proposed.
8. **Concurrency harness.** The fixture DB is `:memory:` per connection, so the two-goroutine orders set
   `SetMaxOpenConns(1)` and start the other attempt from a GORM callback outside any transaction; the started attempt
   gets up to one second before the first goes on. On correct code the parse lock holds it (so those subtests take
   ~1 s); on a mutant it finishes inside the window. The assertions do not depend on which attempt wins. Timing
   assumption: an unheld attempt finishes within the second (it takes about 20 ms); on a builder slow enough to
   break that, a mutant could survive, but correct code still passes (both attempts then truly overlap, and the
   update-path attempts clear each other's task instead of meeting `already exists`).
9. **Auto_parse insert order.** When A's own parse start loses the lock to B's, A's enqueue finds B's task and fails
   (`already exists`); A commits nothing and the row is B's. The pin accepts exactly that error for A.

### Tests (exact output lines)

New and changed pins, verbose (`pbp-fix-pins-v.log`, `builder-test.sh ./internal/service/document/ -count=1 -run
'TestSyncUpsertInterleavedAttemptsCommitOnePair|TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow|TestForkReparseHoldsOneGuardAcrossAdmissionAndClears' -v`):

```
--- PASS: TestForkReparseHoldsOneGuardAcrossAdmissionAndClears (0.02s)
--- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair (3.16s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=true/A_failed_after_its_publish,_in_B's_read-publish_window (0.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=true/B_in_A's_publish-commit_window (0.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=true/A_in_B's_publish (0.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=true/B_in_A's_insert (1.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=false/A_failed_after_its_publish,_in_B's_read-publish_window (0.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=false/B_in_A's_publish-commit_window (0.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=false/A_in_B's_publish (1.02s)
    --- PASS: TestSyncUpsertInterleavedAttemptsCommitOnePair/auto_parse=false/B_in_A's_insert (1.02s)
--- PASS: TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow (2.07s)
    --- PASS: TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow/auto_parse=true/change_after_the_skip's_read (0.02s)
    --- PASS: TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow/auto_parse=true/change_in_the_skip's_file_row_write (1.02s)
    --- PASS: TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow/auto_parse=false/change_after_the_skip's_read (0.02s)
    --- PASS: TestSyncUpsertSkipWritesTheFileRowFromTheCurrentRow/auto_parse=false/change_in_the_skip's_file_row_write (1.02s)
ok  	ragflow/internal/service/document	5.293s
```

The `TestSync` set ran twice in a row before the mutations (`pbp-fix-doc-iter4-1.log`, `-2.log`): exit 0 both times,
`ok ragflow/internal/service/document 4.818s` / `4.823s`. Every existing sync pin (end-state tables, retirement,
refusal) passes with its body untouched.

Final line (`pbp-fix-final.log`): `builder-test.sh ./internal/service/document/ ./internal/service/...
./internal/syncer/... ./internal/ingestion/... -count=1`: exit 0, 35 `ok`, 0 `FAIL`. Relevant:

```
ok  	ragflow/internal/service/document	11.428s
ok  	ragflow/internal/service/chunk	20.411s
ok  	ragflow/internal/service/file	11.989s
ok  	ragflow/internal/service	5.569s
ok  	ragflow/internal/syncer	14.678s
ok  	ragflow/internal/syncer/connector	6.155s
ok  	ragflow/internal/ingestion/forkrun	1.404s
ok  	ragflow/internal/ingestion/service	4.581s
```

`gofmt -l internal/service/document internal/ingestion/forkrun`: empty.

### Mutation table

`pbp_mutrun.sh` / `pbp_mutate.py` (scratchpad): each mutation applied to the live file with a backup and a restore
trap (`cmp` after the last run: restored), `-run 'TestSync'` on `./internal/service/document/`; summary
`pbp-fix-mut-summary.txt`, logs `pbp-fix-mut-<id>.log`. Every mutation of `sync_document.go` fails a pin.

| Id | Mutation | Failing subtests, line |
|---|---|---|
| M0 | `sync_document.go` at `f966790c0` (before the fix) | all 8 interleaving subtests and all 4 skip subtests; e.g. `B in A's publish-commit window`: `A = {… Action:updated} (want skipped)`; `A failed after its publish…`: `staged objects [<2 keys>]; want only the one the row names`; `B in A's insert`: `hash "" is no attempt's` |
| M1 | fence dropped (`WHERE id = ? AND ? <> ''`) | `B in A's publish-commit window` (both modes): `A = {DocID:doc-1 Action:updated}, <nil> (want skipped)` |
| M2 | a missed fence still reports the attempt's action | same two subtests, same line |
| M3 | the publish takes the row's location from the first read (`current := existing`) | `A failed after its publish, in B's read-publish window` (both modes): `staged objects [<2 keys>]` |
| M4 | the replaced read hoisted out of the publish (before the parse lock) | `A in B's publish` and `B in A's insert` (both modes): `staged objects [<2 keys>]` |
| M5 | no parse lock around the publish without `auto_parse` | `auto_parse=false` `A in B's publish`, `B in A's insert`: `row names "…", file row "…"; want one staged object named by both`; skip `auto_parse=false/change in the skip's file row write` |
| M6 | no parse lock around the insert's publish | `B in A's insert` (both modes): `hash "" is no attempt's`, `row names …, file row …` |
| M7 | no parse lock around the skip path's re-read and file row write | skip `change in the skip's file row write` (both modes): `row names "…", file row ".../t0/doc-1.pdf"` |
| O1 | `GuardDocumentsByID` without `ORDER BY d.id` | **survives** `TestForkReparseHoldsOneGuardAcrossAdmissionAndClears` with doc-2 inserted and requested first: SQLite already returns the rows in id order (`pbp-fix-mut-O1.log`). The `ORDER BY` makes the order a contract on MySQL; the unit tier cannot observe it. |

### Records written

- `docs/develop/go_lab_rebase_prompt.md`: **L32** new at `:1275` (L30 was last; L31 stays reserved for Gate F,
  `gate_q1_plan_v2_2.md:8`): v2 §5.1 bullets with A1.3's batch bullet and A12's `Upsert` bullet; configuration and
  `PoolAdmitter.Timeout`; the fix round (`:1315`); open deviations (`:1330`) with A6.2, A7.1's orphans plus the
  `convertFiles` race (v2.2 #1), A12 (d), v2.2 #3, A10.2, the ~27 s start-up window (`:1347`) and the
  publish-to-commit hole (`:1356`); anchors (`:1368`); pins (`:1378`) with what is not pinned. **L19** `:500` (the
  re-parse verdict and `refuseCustomPipeline`; anchors drop `fork_document.go`'s pipeline check; pin
  `TestRunnerRefusesACustomPipelineFirst`). **L20** `:538` (purge after the plan admitted, visibility window, digest
  input). **L23** `:640` (purge after admission; pin renamed to `TestRunnerPurgesAPriorRunOnlyAfterAdmission`), `:648`
  (rerun paths after admission). **L24** `:668` (run side, A1.3, v2.2 #4 nack), `:695`/`:701` (admission under the
  held lease; PATCH), `:713` (`Ingest`/`Parse` `WithGuard`, id order), `:743` (v2.2 #2 `MaxDeliver` widening), anchors
  (`handleAndExecute`) and pins `:776`. **L30** `:1188` (`build.sh` list names `cmd/fork_admission.go`).
- `vision_sidecar/CANONICAL.md`: `:185` (the admit worker serves plan mode's predicates and shared checks; step 1's
  deferred line), `:245` (A10 digest deviation).
- `docs/develop/go_migration_execution.md`: checkpoint `:133` (top of the 2026-10-09 group: commits, review, fix
  round, open items), deferred list `:269` (connector sync into a fork-profile dataset).
- `labdata_implementation_report.md` §7.1 `:298`: the G8 consequence (v2 §5.2), conditional on the lab API running
  the slice.
- `review_pbp_impl.md` finding 1: Status FIXED.

### Not verified here

- No MySQL: the fence's `RowsAffected` and the `ORDER BY` were exercised on SQLite only.
- No second syncer process: the in-process lock's limit is recorded, not tested.
- No re-review of this fix round by `codex-code-reviewer`.
- The lab acceptance with a `fork_sidecar.admit` block stays open (no config change, no restart). The running lab
  API started 2026-10-08 02:21 UTC, before the slice; the bind-mounted binary on disk (2026-10-09 21:22 UTC) has
  steps 3b-4 without this fix round.
- Process note: the first `syncStore` hook insertion went through a Python string replacement, not Edit; every
  later source and record edit went through Edit. Mutations were applied to the live file by script with a restore
  trap (not the read-only scratch-copy mount of the earlier steps); the file was verified byte-equal afterwards.
