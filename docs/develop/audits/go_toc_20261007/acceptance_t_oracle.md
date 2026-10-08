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

## Defect fixes confirmed live (9b6911c63) - 2026-10-08

Code: HEAD `9b6911c63`; lab server and `forkrun-record.test` rebuilt at that commit, api/ingestor/admin recreated; lab conf
`chat_stub_url: http://chat-stub:18090/v1` (name). No code changed, nothing committed, no cloud chat call, production untouched, nothing ran while
a lab ingestion_task was RUNNING (preflight 0 before the oracle, the replay and the live run). Evidence: `acceptance_t_evidence/run-name-a/`,
`acceptance_t_evidence/run-name-b/`. Scratch helpers (not in the repo): `setup_name.sh` = `setup_run.sh` minus the
`UPDATE document SET parser_id='naive'` line; the rest is `accept.sh`, `live.sh`, `cmp.sh` unchanged.

### (a) O1 whole document, Docling, TOC on; document left as the Go API created it
Dataset `gv-toc-name-a-7760e867` (`f5d64f18...`), document `0df73316...`; lab DB `parser_id` = `general` (checked after setup and after the replay, no SQL edit).
Production O1 config (`mkcfg_toc.py`, vision off, pages [[1,1024]]); fresh oracle seed (`make_spec.py` defaults: parser id `naive`,
`chat_base_url http://chat-stub:18090/v1`, the name, as `oracle_seed.json` shows).

```
S=<scratchpad>/tc
$S/setup_name.sh name-a 0 '[[1,1024]]'            # dataset + upload through the Go API, fork config by SQL, parser_id stays general
$S/accept.sh name-a 0 '[[1,1024]]' 0:38 o1-whole  # record-mode oracle (harvest), render fixtures + harvest proof,
                                                  # strict oracle (own MySQL/Redis/Qdrant/MinIO, torn down), kvrocks forkllm:* flush,
                                                  # lab replay through Runner.Run (forkrun-record.test), lab export, cmp.sh
# cmp.sh: python3 -I vision_sidecar/harness/oracle_compare.py <oracle export> <lab export> --ignore-payload create_time,create_timestamp_flt \
#         --ignore-collections <6 lab-only empty gv-* vision collections, 0 points> --report compare.json
```

Preflight: Kvrocks `forkllm:*` flush 31 -> 0 (`cache-flush-lab-name-a.json`); oracle Redis keys_before 0 / keys_after 0. Harvest proof: 31 harvested, 31
rendered, none missing, no answer differs. Oracle and lab both ran the fork LLM bounds `{timeout 600, max_retries 5, base_delay 2.0}`.

Stub: oracle `oracle-name-a` strict, 31 requests, 31 hits, 0 misses (30 batch, 1 levels), status 200 x31, 49.0 s; lab `lab-name-a` strict,
31 requests, 31 hits, 0 misses (30 batch, 1 levels), 200 x31, 83.8 s. Request-hash multiset sha256 equal on both sides:
`3e86c285585e81f280e6c3ee5bc09107e58579687d5dd15ababe8799e785fef2` (identical to run (a) of 2026-10-08 above). Both stubs were reached by the name `chat-stub`.
Replay: `index ...: 44 chunks, 45 vision objects allowed, 50s`, `result: toc={"id":"9d7cca2529df3329","chunk_num":1,"token_num":0} cache_errors=0`,
`replayed 1 range(s): 45 chunks, 13617 tokens`, PASS, exit 0.

Compare (`run-name-a/compare.line`, verbatim; full report `compare.json`, `ok: true`, `collections` ok, `objects` 46/46 no byte differences, sparse exact):

```
{"ok": true, "text_points": 45, "text_points_b": 45, "payload_mismatch": 0, "vectors_checked": 135, "vector_mismatch": 0, "objects": 46, "objects_b": 46, "objects_ok": true, "collections_ok": true, "vision": {}}
```

TOC point present (45 points = 44 text chunks + 1 TOC, 13617 tokens, same as the 2699a4d7d run): a Go-API `general` document now gets the TOC (T-c-2), and the name-addressed
stub is reached from the sidecar (T-c-1).

### 2. Live ingestion through the real API (fresh Go-API document)
Dataset `gv-toc-name-b-3d64c844` (`9c8e27a3...`), document `bb90cb83...` (O1 copy; `parser_id` `general` in the lab DB), Docling, `toc_extraction` on, pages [[1,13]],
vision off. Stub in record mode (`live-name-b`, no fixtures for this window; record mode answers from the same `answer_for` as the fixtures, still a local stub, `hit` true for
each answered request), `forkllm:*` flushed (31 -> 0), started with `live.sh name-b live-name-b '{"mode":"record"}'` (real `POST` upload + parse through the Go API, then polled).

- Result: `130.1s ingestion_status COMPLETED, progress 1, chunk_count 16, token_count 4624`; ingestion_task COMPLETED; ledger one range 0..12 progress 1.
- Task log: `Page(1~12): indexed 15 chunks, TOC chunks: 1, LLM cache errors: 0`.
- Qdrant: 16 points, exactly one TOC point (`316727359cfffb63`, 48 entries, `available_int` 0).
- Stub transcript: 11 requests, 11 hits, 0 misses (10 batch, 1 levels), 200 x11, 131.7 s, multiset sha256 `ccc2edc5c95ae45f4d7f5d7cde796082233bc6bfad897f300eb1e21e54b9bfe9`
  (the same multiset as the (c) window of the earlier run, as expected for pages 1-12).
- Ingestor log (whole log since the recreate): 0 matches for `getaddrinfo|DENIED|side_effect_denied`.

### 3. Orphan dataset
`DELETE /datasets {"ids":["c2e58ece4fcf4f6cb5949a30177aaf21"]}` (gv-toc-a-03c8d136) -> `200 code 0 {'errors': [], 'success_count': 1}`; `SELECT COUNT(*) FROM knowledgebase WHERE id=...` = 0;
the remaining gv-toc-* listing no longer contains it. Gate D documents and the existing gv-* datasets untouched; the two new datasets `gv-toc-name-a/b-*` are left in place.

Side note: the run re-rendered `toc_fixtures/o1-whole.fixtures.json` (31 entries; the committed file has 32, cause of the extra entry not investigated); the working-tree change was reverted
with `git checkout` of that one file.

### Verdict
CONFIRMED. T-c-1 (name-addressed chat host, no getaddrinfo denial, stub hit from both sidecar and oracle by name) and T-c-2 (`general` document with `toc_extraction` gets exactly one TOC
chunk, and the lab replay is EQUAL to a fresh `naive`-seeded oracle with zero misses, equal request-hash multisets, cache_errors 0).
