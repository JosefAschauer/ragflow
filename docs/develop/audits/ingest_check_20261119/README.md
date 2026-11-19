# Fork-path ingest on the RC-144 vendor (2026-11-19)

Closes the open item "Ingest on the new vendor" of `handover_20261119_lab_next.md`: the first fork ingest since the
RC-144 deploy (merge `3de45dbf8`), whose vendor moved `chat_model`, `llm_service`, `generator`, `vision_pipeline` and
`token_utils`.

## Method

The Gate F-h driver `vision_sidecar/harness/f_h_acceptance.py`, unchanged, as the ingest-check user (tenant
`b6d5c4fe…`). It runs O1 pages 1–13 with Docling, vision and TOC, and the TOC calls go to the chat stub in strict mode
with the `o1-toc-vision` fixtures. No paid call was made. The Jina encodes ran on the lab service.

- Steps: `create`, `upload`, `host preflight-parse A ic-20261119-a`, `parse A`, `wait A`,
  `host run-done A ic-20261119-a`, `cleanup`, `host cleanup`.
- Only document A was parsed. B was uploaded, never parsed, and deleted with the dataset.
- The handover suggested a txt, but the fork admission refuses `.txt` (D16 record). This check uses the driver's PDF
  instead.
- Throwaway dataset `313ae3a30ba245e4b3fb8440308eff9a`, now deleted. Evidence: `evidence/`.

## Result: PASS on everything the vendor change can affect

| Check | Result |
|---|---|
| preflight (no active task, stub idle, config = run (c), `forkllm:*` flushed, strict run begun) | PASS |
| parse 07:04:25 → COMPLETED after about 120 s | PASS |
| counts = run (c): chunks 16, tokens 4624, text points 16, TOC points 1, vision points 21 | PASS (exact) |
| stub: 11 requests, 11 hits, 0 misses, multiset `ccc2edc5…` = run (c) | PASS (exact) |
| delete: 0 text points of the dataset, A or B; vision collection 404 | PASS |
| 8 SQL tables hold no row of the dataset; MinIO prefix gone | PASS |
| api, ingestor and admin logs since 07:00 UTC: `byte drift\|traceback\|panic` 0, error lines 0 | PASS |

The ingestor log shows the fork admission running the plan, canonical and index children for document A (cold, one
at a time).

## Driver drift, not product defects

The driver predates the rc3 schema and the current API answers. Three checks did not run or failed for that reason:

- `run-done A` stopped at its first SQL query, before writing its record. `recompute_digest` selects
  `tenant.img2txt_id`, and MySQL answers `ERROR 1054 Unknown column 'img2txt_id'` because rc3 moved the tenant
  defaults. Four checks therefore did not run: the ledger range, the ledger digest against the recomputed digest,
  `vision_settings`, and the generation and config invariance. The stub summary and transcripts were saved before
  the failure.
- `cleanup` expects the deleted dataset's GET to answer code 102; it now answers code 404 "Resource not found".
- `host cleanup` expects B's COMPLETED `ingestion_task` as the only survivor. Here it is A's, because only A was parsed.

Not verified this time: the ledger digest equality. It belongs to Gate F-h's planning contract, not to the modules
RC-144 moved. To restore it, the driver's tenant query needs the rc3 source of `img2txt_id`/`asr_id`/`llm_id`.
