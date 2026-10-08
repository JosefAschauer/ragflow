# Gate T acceptance: oracle replays (O1 Dividing the Sky, Docling, TOC on) - 2026-10-08

Code: HEAD 2699a4d7d (+ the uncommitted harness and replay-test edits of slice T-c). Method (Gate V): throwaway oracle stack
(`docker/compose.gate-v-oracle.yml`, vendored fork's own TaskHandler, own MySQL/Redis/Qdrant/MinIO, torn down after each run) with the
same chat stub, then the lab replay through the real Go path (`Runner.Run`: plan, ledger, objects, index mode, sidecar, gateway, run
lease, tenant lock) with the oracle's canonical result, then `oracle_compare.py` (exact: payloads except `create_time` /
`create_timestamp_flt`, all vectors float32-exact, objects by bytes). Chat model: tenant `llm_id` `lab-chat-stub@chat-stub@OpenAI-API-Compatible`
on both sides (rows identical: model `lab-chat-stub`, type 1, `max_tokens` 32768, OpenAI-API-Compatible, no tools). Strict stub
(fixtures only), zero misses, `cache_errors` 0 on every lab range. The fixtures were rendered from each recording's canonical chunks and
proved against a record-mode harvest (31/32/11 harvested hashes, 0 missing, 0 answer differences). Kvrocks `forkllm:*` flushed before
each lab replay; the oracle Redis is fresh (keys 0 before and after the flush the runner performs).
Every lab replay ran with the ingestor stack at 2699a4d7d and the stub at 172.24.0.2:18090 (defect T-c-1 workaround, see slice_tc_notes.md).

Equal LLM bounds: oracle `chat_client_defaults` = `{timeout_seconds 600, max_retries 5, base_delay 2.0}`, env keys absent
(`run-*/oracle_seed_evidence.json`); lab sidecar (`chat_env_probe.py`, parent env deliberately set to 777/9/9.5, cleared by
`isolate("index")`): `{timeout_seconds 600, max_retries 5, base_delay 2.0}` (`chat_env_lab.txt`). Both run the fork defaults.

| Run | Document / config | Ranges | Oracle stub | Lab stub | Multiset sha256 (both) | Compare |
|---|---|---|---|---|---|---|
| (a) | gv-toc-a `0633edd5...`, doc `c37db36a...`, production O1 config, pages [[1,1024]] | (0,38] | 31 hits, 0 misses (30 batch, 1 levels) | 31 hits, 0 misses | `3e86c285585e81f280e6c3ee5bc09107e58579687d5dd15ababe8799e785fef2` | EQUAL |
| (b) | gv-toc-b, pages [[1,20],[20,39]] | (0,19], (19,38] | 32/32 hits (30 batch, 2 levels) | 32/32 | `40fdf9f6169fbc1a68b1278e1f4e078b37140152505d151c431a9d05e9c8cad0` | EQUAL |
| (c) | gv-toc-c, TOC + vision (O2 vision settings, SPLADE), pages [[1,13]] | (0,12] | 11/11 hits (10 batch, 1 levels) | 11/11 | `ccc2edc5c95ae45f4d7f5d7cde796082233bc6bfad897f300eb1e21e54b9bfe9` | EQUAL, nothing excluded |

TOC points: (a) 1 (lab id `93a07832646b0239`, 86 entries, +1 chunk / 0 tokens, document 45 chunks / 13617 tokens); (b) 2 (`e3e91b9e28c2fcba`,
`7819f406c21a8793`; ranges 25 + 19 chunks); (c) 1 (`19c797e77e8191d6`) beside 21 vision points. Index results carried `toc` and `cache_errors: 0`
for every range (`run-*/replay-lab-*.log`).

**F-T-2 race, run (c):** the TOC point is equal in every field on both sides, including `source_region_provenance`, which neither side
stored (the stamp lives on the in-memory row; text points in the oracle and the lab carry none: 0 of 16). The race made no difference
in this run; `source_region_provenance` was therefore not excluded.

Compare reports (`run-*/compare.json`; lab-only empty vision collections of other datasets, 0 points of this document, were the only
ignored collections): ok true in all three. Compact form, `run-*/compare.line`:

```
a: {"ok": true, "text_points": 45, "text_points_b": 45, "payload_mismatch": 0, "vectors_checked": 135, "vector_mismatch": 0, "objects": 46, "objects_b": 46, "objects_ok": true, "collections_ok": true, "vision": {}}
b: {"ok": true, "text_points": 46, "text_points_b": 46, "payload_mismatch": 0, "vectors_checked": 138, "vector_mismatch": 0, "objects": 46, "objects_b": 46, "objects_ok": true, "collections_ok": true, "vision": {}}
c: {"ok": true, "text_points": 16, "text_points_b": 16, "payload_mismatch": 0, "vectors_checked": 48, "vector_mismatch": 0, "objects": 33, "objects_b": 33, "objects_ok": true, "collections_ok": true, "vision": {"ragflow_b6d5c4fe0e4445399d07b8102c27d857_422e48731cfb4148ba85978176e21bd7_vision": 21}}
```

Transcripts: `run-*/oracle-*.jsonl`, `run-*/lab-*.jsonl` (one line per request: hash, hit, kind, first chunk, status), summaries beside them;
record-mode harvest summaries `oracle-*-record.summary.json`.
