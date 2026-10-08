# Gate T acceptance: failure matrix (A3') and lifecycle, live with the stub - 2026-10-08

Real ingestions through the lab API and the ingestor (real Docling canonical stage, real sidecar, Go gateway, Kvrocks LLM cache), one O1 copy per case, config of run (a)
(pages [[1,1024]], TOC on), strict stub with the fixtures `o1-whole` (rendered from run (a)'s recording). The real Docling output hashed to exactly the oracle's 31 requests
(`3e86c285...`): the live canonical chunks equal the recorded ones. Server at 2699a4d7d. Kvrocks `forkllm:*` flushed before every run except the rerun.
Raw: `acceptance_t_evidence/live/` (state dumps, stub summaries, transcripts).

| Case | Dataset | Stub injection | Stub requests (hit/miss) | Result |
|---|---|---|---|---|
| happy | gv-toc-d `8e0efbbf...` | none | 31 / 0 (200 x31); multiset `3e86c285...` = oracle (a) | COMPLETED, 45 chunks (44 + TOC), 13617 tokens, KB 1/45/13617, TOC `f73b32b5d584b0c6` (86 entries, available_int 0, page_num_int [100000000]), log "indexed 44 chunks, TOC chunks: 1, LLM cache errors: 0" |
| one batch 500 | gv-toc-e | batch with first chunk 19 -> HTTP 500 | 36 / 0 (200 x30, 500 x6: the fork's 5 retries + the first try) | COMPLETED, partial TOC (72 entries, TOC `e2f18ac280be5088`), 45 chunks |
| all batches 500 | gv-toc-f | every batch -> HTTP 500 | 180 / 0 (30 batches x 6 tries, all 500; no levels call) | COMPLETED, no TOC point, 44 chunks, 13617 tokens, no TOC in the log line, cache errors 0 |
| levels `**ERROR**` | gv-toc-g | levels answer = `**ERROR**` text, HTTP 200 | 31 / 0 | COMPLETED, no TOC point, 44 chunks |
| rerun within the cache TTL | gv-toc-d (same document) | none | **0 requests** | new ingestion task COMPLETED (rerun-with-delete), same TOC id `f73b32b5d584b0c6`, counts unchanged 45 / 13617, KB 1/45/13617 |

Observations: the all-500 and levels-error answers are cached by the fork's cache (F-T-3), visible as 30 `forkllm:stub:` keys left in Kvrocks after f. A HTTP 500 is retried six times per
batch (concurrent), so the all-batches case lasts 220 s.

## Lifecycle (gv-toc-d document `645b63cb258e4061af1486cdbe7d6f42`)
- Rerun: above (zero stub calls, same TOC id, counts not doubled).
- Toggle (`batch-update-status`), TOC point `available_int`: created 0; after disable (document status 0) **0** (all 45 points 0); after enable (status 1) **1** (all 45 points 1). 0 -> 0 -> 1 as pinned (F-T-1).
  `live/toggle.txt`.
- Delete (`DELETE /datasets/{id}/documents`): `deleted: 1`; Qdrant points of the document 0 (TOC included), document row 0, KB counters 0/0/0, task rows 0. `live/delete.txt`.
