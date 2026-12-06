# RC-507 Go half + RC-510 lab deploy (2026-12-06)

AUTH: handover `handover_20261206c_lab_next.md` "Next" item 1 (lab deploy of a merged, reviewed unit; standing
lab autonomy). Merge `1c6a6d7bd` (fix `aa788abe1`).

## Build

- Binary `build-u2adm/bin-rc507/ragflow_server`, sha256 `4c606ffbf60074bd267387a2109d287f9e6fe64602d2334a373949e3b4c00b22`
  (implementation record: LLD 20.1.8, help per mode). `git diff rc507/go 1c6a6d7bd -- internal cmd` and
  `git diff rc507/go HEAD -- internal cmd go.mod go.sum build.sh` are empty.
- What ships beyond the previous binary (`b393a362`, built from `b7e6827b4`): `git log b7e6827b4..HEAD -- internal
  cmd go.mod vision_sidecar/manifest.json docker/ conf/` lists only `aa788abe1` and `0687cdb91` (template
  `service_conf.go-lab.yaml.tmpl`, not the live conf). No `internal/entity` change, so no `--migrate`.

## Window (03:06:48Z to 03:07:30Z)

- Preflight 03:06:48Z: active `ingestion_task` (CREATED/SCHEDULED/RUNNING/STOPPING) 0; open `task` rows: 3
  `visual_graph_due` at progress 0 (idle markers), no `artifact_enrichment`.
- Stopped api, ingestor, admin; backup `/home/jo/rf/ragflow-go-lab/backups/ragflow_server.pre-rc507-20261206T030652Z`
  (`b393a362…`); `.new` + `mv -f`; `up -d --no-deps --pull never --force-recreate api ingestor admin`, rc=0.
- In-container `sha256sum /ragflow-go/bin/ragflow_server`: `4c606ffbf60074bd` in all three; RestartCount 0.

## Checks

- Retrieval smoke (`smoke_retrieval.jsonl`, script `w6_f2_gap_20261120/g9_smoke/smoke_retrieval.sh`): Psychology,
  music, TCM each http 200, code 0, 30 chunks.
- Logs since 03:06:52Z (scan at about 03:45Z, `rtk proxy`): 0 `byte drift|traceback|panic`, 0 tab-separated `error`
  lines; positive control 251 / 146 / 92 `info` lines (api / ingestor / admin).
- Live fail-closed upload probe: the throwaway upload below (`POST /datasets/{id}/documents`) succeeded on the new
  binary (one placement probe, object absent).

## P1 batch-budget check (ledger 2026-12-06, binding)

Setup (no paid model reachable):
- Throwaway fork-profile dataset `662cd296c4b647e4940aef8c93f0e783` of the T1 oracle user `t1-oracle@lab.invalid`
  (tenant `108f0799…`, chat/image/embedding defaults NULL), created with `oracle_t1/t1_lab.py` (bootstrap: local
  jina-runtime embedding, stub-URL chat/image instances; `chat_model: stub`, `image_model: stub` in the live conf).
- Document `88c773f261bb4a90870eef3307b90940`: a byte copy (2,438,722 bytes) of the TCM document `f177f224…`
  (2838 chunks in TCM). TCM and the other smoke datasets are not touched.
- Why any large document loads the budget: `chunkImageStorageKey` (`document_parse.go:969`) falls back to the chunk
  ID when `img_id` is empty, so every chunk without `compile_kwd` costs one `Remove`.

First parse (DeepDOC, `chunk_token_num` 512): started 03:11:13Z, COMPLETED by 03:45:41Z with 491 chunks (TCM's
copy has 2838 under Docling), 0 with `compile_kwd`, 491 chunk objects + the source in MinIO. Too few for a full
page. Setting `chunk_token_num` 128 on the dataset (`PUT /datasets/{id}`) did not reach the document (a fork
document keeps its own `fork_document_config`); the reparse after it (03:47:59Z) re-chunked to 491 again. The
document's own config was then set with `PATCH /api/v1/datasets/{id}/documents/{doc_id}` (row reads 128).

Notes: a plain `POST /datasets/{id}/documents/parse` on a COMPLETED document starts nothing (`success_count` 0,
`document_ingest.go` skips COMPLETED without `delete`); the reparse path is `POST /api/v1/documents/ingest`
`{"doc_ids": [...], "run": "1", "delete": true}` → `StartParseDocuments` (`RerunWithDelete`) → `clearParseResults`
→ `deleteDocumentChunkImages`. MinIO trace: `mc admin trace --json lab` inside the MinIO container (method/path
filters dropped every event; filtered in jq afterwards). Server-side duration per call; wall = first to last
DeleteObject timestamp.

### Reparse 1 (491 chunks to clean), 03:47:59Z

- 491 `s3.DeleteObject`, all 204, under `ragflow-go/662cd296…/`; one page (< 1000).
- Wall 03:47:59.604 to 03:47:59.879Z = 0.275 s, about 0.56 ms per `Remove` (client loop incl. round trip).
  Server-side p50 0.40 ms, p95 0.49 ms, max 0.72 ms.
- After the clear: 1 object left under the dataset prefix (the source PDF).

### Reparse 2 (491 chunks to clean, re-chunk at 128 tokens), 04:20:59Z

- 491 `s3.DeleteObject`, all 204; wall 04:21:00.032 to 04:21:00.350Z = 0.318 s (0.65 ms per `Remove`); server-side
  p50 0.44 ms, p95 0.63 ms, max 7.29 ms.
- The re-parse COMPLETED at 04:53:17Z with **1590 chunks** (Qdrant count by `doc_id`; 0 with `compile_kwd`) and 1590
  chunk objects + the source in MinIO.

### Reparse 3: the full-page check (1590 chunks to clean), 04:53:28Z

- 1590 `s3.DeleteObject`, all 204; no other S3 call on the prefix in the window except one `HeadObject` and one
  `GetObject` (the source read of the following parse).
- **All 1590 removals: wall 04:53:28.882 to 04:53:29.914Z = 1.032 s** (0.65 ms per `Remove`). The page boundary is
  not visible in the trace: the largest gap between consecutive removals is 2.5 ms, so the second `Search` hides
  in the normal spacing. The split into a 1000 page and a 590 page follows from the code (`pageSize` 1000, a fresh
  30 s `cleanupBatchTimeout` per page), not from the trace. Even if all 1590 had run under one batch context, they
  took 1.03 s against 30 s.
- By that split: the first 1000 removals took 0.656 s (server-side p50 0.44 ms, p95 0.65 ms, max 2.24 ms), and the
  last 590 took 0.376 s (p50 0.42 ms, max 1.42 ms).
- After the clear: 1 object left under `ragflow-go/662cd296…/` (the source PDF).

**Verdict P1: PASS on the lab MinIO.** A full 1000-`Remove` page finishes in well under 1 s. The ledger's risk (a
store slower than about 30 ms per `Remove`) stays a property of slower stores, not of this lab.

## Cleanup and dataset delete (05:26:09Z)

- The parse after reparse 3 COMPLETED at 05:25:59Z. `t1_lab.py delete-datasets`: 200, `success_count` 1.
- Trace for the dataset delete: 1591 `s3.DeleteObject` (1590 chunk objects + the source), all 204, in 1.547 s wall
  (the last call, the source, came 274 ms after the chunk objects). Afterwards 0
  objects under `ragflow-go/662cd296…/`, 0 Qdrant points for the document, 0 `document` rows, 0 live datasets of the
  oracle tenant.
- `t1_lab.py teardown`: the three instances and providers dropped (all 200/0); oracle tenant defaults NULL; 0
  providers left.
- After: active `ingestion_task` 0; open `task` rows 3 `visual_graph_due` at 0 (unchanged); RestartCount 0 on api,
  ingestor and admin.

## Logs (03:06:52Z to 05:26Z; `logs_*.txt`, `rtk proxy grep`)

- 0 `byte drift|traceback|panic`, 0 tab-separated `error` lines in api, ingestor and admin. Positive control: 291 /
  501 / 282 `info` lines.
- `warn` lines: 3 `skip document cleanup event for 88c773f2…: existing knowledge products have no routing metadata`
  (expected: the document had no knowledge products; RC-511's path, not exercised further here); one 404 for the
  author's first wrong document-update route; the rest are the known startup warnings.
- Credential fields in the kept logs read `<redacted>`.

## Paid-model evidence

The throwaway's fork config carried `graphrag.use_graphrag: true` and `raptor.use_raptor: true` (the fork naive
defaults). Neither ran:
- The kept api, ingestor and admin logs have no `graphrag|raptor|openrouter|chat-stub|image2text|figure` line
  outside the startup config line.
- There are 0 `task` rows for the document.
- The chat stub and the answer-chat egress logged 0 lines since 03:06:52Z.
- The kb row was hard-deleted with the dataset, so its `graphrag_task_id` and `raptor_task_id` could no longer be
  read.

## Trace evidence and lab leftovers

- `trace_deleteobject.jsonl`: every `DeleteObject` row on the dataset prefix (time, server ms, status). The order is
  reparse 1 (rows 1-491), reparse 2 (492-982), reparse 3 (983-2572), then the dataset delete (2573-4163).
- The MinIO `mc` alias `lab`, holding the root credentials and set up for the trace, was removed afterwards. The
  four `mc admin trace` processes in the container were killed: three unfiltered or filtered probes and the main
  trace. `docker top` now shows only `minio server`.

## Not verified

- The single-document delete routes (`DELETE /api/v1/datasets/{id}/documents`, `DELETE /api/v1/documents/:id`)
  were not run; only the dataset delete was. Whether they reach the same object cleanup was not traced.
- A store slower than the lab MinIO (the ledger's 30 ms per `Remove` risk); credentials without list permission
  (the lab uses root); the enterprise `*_ee.go` callers.
- The fail-closed branches themselves (a probe error) are pinned by unit tests only; the live run took the success
  branches.
