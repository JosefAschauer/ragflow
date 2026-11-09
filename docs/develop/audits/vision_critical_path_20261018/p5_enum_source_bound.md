# Enumeration: the fork source-size bound (P5, 2026-11-08)

Enumeration only (no design). Read-only sweep of `lab/p5-bounds` by the explorer agent, saved by the main agent.
Marked INFERRED where read from code shape rather than run.

Context: 4 TCM PDFs (198-270 MB) are refused at admission ("outside 1-134217728"). Production runs with
`MAX_CONTENT_LENGTH=1000000000` (`ragflow_test` printenv); production's `DOC_MAXIMUM_SIZE` reads it
(`settings.py:556`) and `task_executor.py:1779` refuses a task above it. The lab hard-codes 128 MiB.

## Impact checked

- CodeGraph `callers`/`impact` in the worktree. `maxSource`: 3 direct users (`sidecar.go:34, :40, :51`); impact
  reaches `IndexLimits` (:59), `ProcessLimits` (:66) and `fork_redelivery_test.go:133, 146`. `maxRequest`: only
  `SidecarLimits`. `maxIndexRequest`: only `IndexLimits`, used from `forkrun/enrich.go:194`, `runner.go:638` and the
  `toc_test.go`/`sidecar_test.go` fixtures.
- Callback and method-value uses: `rg` over the Go tree (plain identifiers only). Serena not run.
- Python names (`MAX_SOURCE`, `MAX_INPUT`, `INDEX_MAX_INPUT`, `DOC_MAXIMUM_SIZE`, `MAX_CONTENT_LENGTH`): `rg` only.
- Source path callers: `checkSource` (`admit.go:345`) ← `admitResources` (:330) ← `admitDocuments` (:294).
  `SourceBytes` ← `runner.go:254` (Run) and `enrichment.go:776` (Queue). That every run passes admission first is
  INFERRED.

## Go

| Site | Bounds | Value | Must equal | Pin |
|---|---|---|---|---|
| `forkrun/sidecar.go:33 maxSource` | source bytes | 128<<20 = 134217728 | Py `MAX_SOURCE`; `DOC_MAXIMUM_SIZE` (bootstrap:401) | none direct; error text `document_reparse_test.go:630, 636` |
| `sidecar.go:34 maxRequest` | plan/canonical/enrich/VG request | (maxSource+2)/3*4 + 8 MiB = 187345580 | Py `MAX_INPUT` | `vision_test.go:276-289` |
| `sidecar.go:40 maxIndexRequest` | index request | (maxSource+2)/3*4 + 64 MiB + 8 MiB = 254454444 | Py `INDEX_MAX_INPUT` | `vision_test.go:276-289` |
| `sidecar.go:51-68` SidecarLimits/IndexLimits/ProcessLimits | per-mode limits | | | `vision_test.go:282-288` |
| `forkrun/admit.go:363` | refuses size ≤ 0 or > maxSource (stat, before read) | | | `document_reparse_test.go:630-636` |
| `forkrun/runner.go:254-264` | SourceBytes, base64, doc.Size equality | no cap on the read | | none |
| `forkrun/enrichment.go:776-784` | same for Queue | | | none |
| `visioncanonical/validate.go:92` | response base64 and decoded length ≤ limit | | | `validate_test.go:307-308` |
| `visioncanonical/index.go:224` | request base64 ≤ (MaxSourceBytes+2)/3*4 | | Py `read_source` | `index_test.go:227, 269-291` |
| `visioncanonical/plan.go:125`, `index.go:195`, `enrich.go:132`, `visualgraph.go:162`, `caller.go:38` | marshalled request ≤ MaxRequestBytes | | | `index_test.go:269-291` |
| `internal/common/http.go:48 DefaultMaxDocumentUploadBytes` | per-file upload, env `MAX_DOCUMENT_UPLOAD_SIZE` | 128<<20 | equal to maxSource by literal only | `http_test.go:75-90` |
| `common/http.go:46` multipart body | `MAX_MULTIPART_CONTENT_LENGTH`, fallback `MAX_CONTENT_LENGTH` | 1<<30 | | `request_body_limit_test.go:114-141` |
| `document_upload.go:451-464, 291` | per-file cap on upload and URL fetch | GetMaxDocumentUploadBytes | | |
| `storage/minio.go:168-188 Get` | reads the whole object, NO cap | | | |
| `forkindex/visiongateway.go:20 MaxObjectBytes` | object fetch (not source) | 32 MiB | Py `MAX_OBJECT_BYTES` | |
| `server/config/fork_sidecar_config.go:96, 116` | query `MaxContentLength` (query route) | 1e9 | production `MAX_CONTENT_LENGTH` | `fork_sidecar_config_test.go` |

## Python (`vision_sidecar/*.py`)

| Site | Bounds | Value | Pin |
|---|---|---|---|
| `canonical.py:21-22` | `MAX_SOURCE` 128 MiB; `MAX_INPUT` = (MAX_SOURCE+2)//3*4 + 8 MiB | 187345580 | `test_canonical.py:222` patches it; no numeric pin |
| `canonical.py:119-122 read_request` | stdin MAX_INPUT+1 | | `test_canonical_enrich.py:174-180` |
| `canonical.py:183-199 read_source` | decoded > MAX_SOURCE → source_limit | | `test_canonical_index_vision.py:186-190` |
| `canonical.py:499 main` | stdin max(MAX_INPUT, INDEX_MAX_INPUT)+1 | 254454445 | none |
| `canonical_index.py:35 INDEX_MAX_INPUT` | (MAX_SOURCE+2)//3*4 + 64 MiB + 8 MiB | 254454444 | `test_canonical_index_vision.py:179-184` |
| `canonical_index.py:198`; `canonical_plan.py:51`, `canonical_enrich.py:106`, `canonical_vg.py:73` | input_limit | | `test_canonical_index_vision.py:214-218`, `test_canonical_enrich.py:180` |
| `canonical_bootstrap.py:290-291` | RLIMIT_FSIZE = 4*MAX_SOURCE, every mode | 512 MiB | `test_canonical_query.py:1433` |
| `canonical_bootstrap.py:401` | `DOC_MAXIMUM_SIZE = MAX_SOURCE` (ignores the env) | 128 MiB | none |
| `canonical_validate.py:36-42 FORK_MAX_CONTENT_LENGTH` | validate-mode body (not the source path) | 1e9 | |

## Pairs that must stay equal

- `maxRequest` ↔ `MAX_INPUT` (Go-pinned only); `maxIndexRequest` ↔ `INDEX_MAX_INPUT` (both pinned).
- `maxSource` ↔ `MAX_SOURCE`: no direct pin on either side.
- `maxSource` ↔ `DefaultMaxDocumentUploadBytes`: no pin (INFERRED coupling).
- `MAX_SOURCE` ↔ bootstrap `DOC_MAXIMUM_SIZE`; RLIMIT_FSIZE has no Go counterpart.

## Peak memory per call at S = 1e9 bytes (INFERRED, not measured)

- Go: the raw source (MinIO buffer, up to ~2S transient), base64 4S/3 alive for the call, json.Marshal ~4S/3 plus a
  buffer copy: about 5S ≈ 5 GB.
- Python worker: the stdin blob 4S/3 for the call, the decoded str, the parsed `bytes_b64`, the binary S, and the
  re-encode check: about 5-7 GB. The `source` local may keep the dict alive after `request["source"] = None`.
- Docling's /tmp copy up to 4S (RLIMIT_FSIZE is 512 MiB today).
- About 10-12 GB per large call. Five concurrent large calls cannot fit in the ingestor's 20 GiB. Measurement needed.

## Added by the sol review (2026-11-08)

| Site | Bounds | Value |
|---|---|---|
| `docker/compose.go-app.yml:17-18` | the ingestor's `/tmp` tmpfs, shared by all workers, counted in the memory limit | 1 GiB |
| `forkrun/runner.go:638`, `forkrun/enrich.go:194` `ChatModel.InputLimit = maxIndexRequest` | LLM-cache GET/PUT body read (`forkindex/llmcache.go:154-168`) | follows `maxIndexRequest` |
| `forkrun/sidecar.go:28-29`, `canonical.py:18` | comments naming 128 MiB | prose |

## Open questions

1. A raise moves all of these together: Go `maxSource`, `maxRequest`, `maxIndexRequest`, the upload cap; Py
   `MAX_SOURCE`, `MAX_INPUT`, `INDEX_MAX_INPUT`, the stdin read, `DOC_MAXIMUM_SIZE`, RLIMIT_FSIZE, and the
   sidecar's memory budget.
2. Should the lab's `DOC_MAXIMUM_SIZE` follow a configured value as production's does, or stay a constant?
3. How did the 198-270 MB PDFs enter lab storage past the 128 MiB upload cap? Not established.
4. Does every `SourceBytes` read pass admission first? INFERRED.
5. `MinioStorage.Get` has no cap: a large object is read in full before any length check.
6. Not measured: real RSS of one Go call and one Python worker at S = 1e9.
