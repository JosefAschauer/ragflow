# Lab handover 2026-12-06d → next lab session

Supersedes `handover_20261206c_lab_next.md`. Its open items carry forward unless they are settled below.

## Done this session

### RC-507 Go half + RC-510 deployed to the lab; P1 batch-budget check PASS

- **Record:** `audits/rc507_go_fix_20261206/deploy/README.md`. The ledger entry and the register (RC-507) are
  updated.
- **Binary:** `4c606ffb` was live in api, ingestor and admin from 03:07Z, with 0 restarts.
  - Only `aa788abe1` shipped beyond the previous binary `b393a362`, so no `--migrate` was needed.
  - The backup is `backups/ragflow_server.pre-rc507-20261206T030652Z`.
- **Checks:**
  - Retrieval smoke: 3 × http 200 with 30 chunks.
  - Logs from 03:06:52Z to 05:26Z: 0 `byte drift|traceback|panic` and 0 `error` lines.
- **P1:**
  - Setup: a throwaway copy of TCM `f177f224…`, re-chunked at 128 tokens, gave 1590 chunks.
  - Result: 1590 `Remove` calls took 1.03 s on the lab MinIO, against 30 s per 1000-page. The first 1000 took 0.66 s.
  - The throwaway dataset and the oracle model setup are cleaned up: 0 objects, 0 points, tenant defaults NULL.
- **Not verified:**
  - slower stores;
  - credentials without list permission;
  - the `*_ee.go` callers;
  - the live fail-closed branches, which are covered by unit pins only;
  - the single-document delete routes, since only the dataset delete was run.

### Facts learned (lab mechanics)

- **Reparse:** a plain `POST /datasets/{id}/documents/parse` on a COMPLETED document starts nothing
  (`success_count` 0). Reparse is `POST /api/v1/documents/ingest` with `{"doc_ids": [...], "run": "1", "delete": true}`.
- **Fork chunking config:** a fork document keeps its own `fork_document_config`. Changing `chunk_token_num` on the
  dataset (`PUT /datasets/{id}`) does not reach an existing document; use
  `PATCH /api/v1/datasets/{id}/documents/{doc_id}`.
- **Cleanup cost:** `chunkImageStorageKey` falls back to the chunk ID, so every chunk without `compile_kwd` costs
  one `Remove` on reparse cleanup, image or not.
- **MinIO trace:**
  - `mc admin trace --json lab` inside the MinIO container works only unfiltered. `--method`/`--path` filters
    dropped every event; filter with jq afterwards.
  - The container has no `pkill`/`grep`: kill trace processes through `/proc/*/cmdline`.
  - Remove the `mc` alias afterwards, because it stores the root credentials.
- **Fork defaults:** the fork naive defaults carry `use_graphrag: true` and `use_raptor: true`, but a plain parse
  starts neither. Evidence is in the record.
- **Speed:** a fork parse of a 2.4 MB PDF took about 32-35 min (DeepDOC plus the local Jina).
- **Throwaway helpers:** they reuse `p_parsers_20261202/oracle_t1/t1_lab.py`. The password file is copied from an
  earlier session's scratchpad (`…/b53be991…/scratchpad/t1sec/t1-password`).

## Next (lab)

1. **P-RC267 U4 (boundary)**, unchanged from handover 06b/06c:
   - **First** extend the trial vendor to the step-4 Python.
   - **Binding:**
     - C1: the plan-request `vision_generation`;
     - C4: the `forkTask` key, the four goldens and the open-set reader check;
     - G1: the abstain export reads no generation.
   - Then U5-U10 as in PLAN §3.
   - The trial vendor (`vision_sidecar/manifest.json` and the rc267 golden) in the prc267 worktree stays uncommitted
     on purpose. **Never stage it.**
2. **RC-511:** read the cleanup event's consumer to settle the class, then design the fix: publish before the deletes,
   or carry `variants` across a retry. This run saw the `skip document cleanup event … no routing metadata` warning 3
   times, which is the no-products path.
3. **RC-507 remainder (C, provisional):** read the `PurgeDocument` body (`purge.go:78-150`) to settle the class.
   `Remove` on `NoSuchBucket` touches every remover (L44), so it is its own unit.
4. **Optional:** trace whether the single-document delete routes reach the same object cleanup as the dataset delete.
5. **Unchanged:**
   - R1 is blocked on prod's RC-417 merge.
   - Prod's C3-F5 is unmerged and waits for the operator.
   - The Phase 8 paid run needs the operator's OK.
   - The register's state tally is stale.

## Facts and caveats

- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
- Prod confirmed the re-author map independently (its message, 2026-12-06):
  - All 7 pairs have the same tree, and the authors are Josh66.
  - Prod recorded it in `780a01f89` (feat/artifact-enrichment-p1) and `b4b02577e` (c3f5/guarded-deletes, unmerged).
  - No reply was needed.
- MinIO test buckets left by the storage integration tests (`test-bucket*`, `test-copy-*`) are still there and not
  registered.
- `TaskDAO.DeleteIngestionTasksByDocIDs` (test callers only) is still an unregistered deletion candidate.
- `UploadWebDocument` stores `web.pdf` as `webpdf.pdf`. This is not investigated and not registered.
