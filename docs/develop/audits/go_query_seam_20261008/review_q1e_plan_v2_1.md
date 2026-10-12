Reviewer: codex gpt-6.1-sol (profile: default)

Round-3 review of docs/develop/audits/go_query_seam_20261008/q1e_plan_v2_1.md (amending q1e_plan_v2.md), HEAD 3f1a75148.
Raw Codex output: codex_q1e_plan_v2_1.out in this directory. I re-opened every Codex cite. R1 is mine, and Codex
disagrees with it (see the row). Read-only: no production probe was needed this round. Tree unchanged.

## (1) N1-N13

| id | disposition | reason | status |
|---|---|---|---|
| N1 | Resolved | q1e-model is now on `q1e` + `q1e-egress` only, with two single-destination forwarders (L13-25). The ingestor and sidecar share no network with it. A new reachability question for the production side is raised as R1. | VERIFIED |
| N2 | Resolved | Live gates cover Qdrant and encode bodies only. Rerank is gated in P4 only. R vs M is drift (L32-38). | VERIFIED |
| N3 | Resolved | `GET /` is admitted and recorded (L55, 59). | VERIFIED |
| N4 | Resolved | Covers all three vision structures, the text legs and the sparse siblings. Line cites match qdrant_conn.py: 617-631, 695-704, 711-724, 725-733, 735-743. | VERIFIED |
| N5 | Partial | `top_k` is now labelled an override, and the candidate count is admitted, but it is taken from the wrong field (V1). | VERIFIED |
| N6 | Resolved | SELECT digests replace CHECKSUM TABLE. The serialization has a gap (V4). | VERIFIED |
| N7 | Partial | Production start-up runs in pass mode and records into P, and unused L entries are allowed. But L_k has no recording boundary (V2). | VERIFIED |
| N8 | Partial | The writing and non-writing methods are now named correctly, but lines 313 and 332 are swapped (V5). | VERIFIED |
| N9 | Resolved | ro admits by exact method+path. POST `…/points` is a read (retrieve); upsert is `PUT …/points`; `POST …/points/delete`, `/payload` and `/batch` are not admitted. A pinning test is planned. | VERIFIED |
| N10 | Partial | The deviation is recorded, but the exclusion rule points at the wrong phase (V3). | VERIFIED |
| N11 | Resolved | The helper actually used (`7640e619/.../sv/acc/prod_ro.sh:5-8`) rejects `;`, allows only select/show/describe, sets `--init-command="SET SESSION TRANSACTION READ ONLY"` and is bounded by `timeout`. v2.1 also rejects locking clauses. | VERIFIED |
| N12 | Resolved | `init_command` needs no vendored edit. The mysql conf block reaches pymysql: settings.DATABASE (common/settings.py:150-161, config_utils.py:152-167) → `PooledDatabase(db_name, **database_config)` (db_models.py:824-837) → peewee connect_params. pymysql runs `init_command` on every raw connect, including `RetryingPooledMySQLDatabase`'s `close(); connect()`. The session-level READ ONLY survives across transactions. No `DB.lock` user is on the retrieval path. | VERIFIED |
| N13 | Resolved | The proof is now the 6379 denial counter plus the InertRedis log; DBSIZE is dropped. | VERIFIED |

## (2) New findings (v2.1 text, and v2 text it breaks)

| id | severity | v2.1 location | finding | evidence file:line | fix | status |
|---|---|---|---|---|---|---|
| V1 | Medium | L82 | Wrong source field. `rerank_candidates_count` is a `dialog` column (IntegerField, default 64), not an `llm_setting` key. The chat path reads `getattr(dialog, "rerank_candidates_count", 64)`. | vendor/api/db/db_models.py:1496; vendor/api/db/services/dialog_service.py:1266,1526 | Map `dialog.rerank_candidates_count`. Record it as an override when the endpoint's `≥ page×page_size` check forces a change. | VERIFIED |
| V2 | Medium | L43-44, 51 (v2 L135) | No window contract for recording. P4 replays from `L_k`, but P1 (and P2 for P/R) records L with no case boundary, and identical keys cannot identify their matrix case. The driver↔proxy boundary signalling is unspecified. Ordering itself is feasible: one worker, one sequential driver, and the worker finishes all of a request's gateway calls before its result frame. Caches do not change Qdrant sequences: `_doc_exists_cache` skips only the SQL existence read (search.py:1240-1267), and no lru/collection cache exists in qdrant_conn.py or text_lexical_migration.py (the readiness check runs every call). | v2 L135; v2.1 L43-51; vendor/rag/nlp/search.py:1240-1267; vendor/rag/utils/text_lexical_migration.py:631-655 | Give each case a stable id. The driver sends begin(k) to both proxies and waits for an ack, sends exactly one API request, waits for the response, then sends end(k). Traffic outside a window fails the run. Use the same windows in P1, P2 and P4, and persist L/P/R under case ids. | VERIFIED |
| V3 | Medium | L107-114 | The timeout exclusion is tied to the wrong phase. P4 answers instantly, so no P4 call can exceed 10 s, and (d) is unaffected by the 10/60 s difference. The difference affects the live phases: a P2 call over 10 s retries (duplicate bodies in (a)) or swallows a leg (drift). As written, the rule either never fires or drops valid (d) cases without a defined source. | v2.1 L109-112; vendor/rag/utils/qdrant_conn.py:72-80 | Flag from the P1/P2 live attempt records, per case id, including client timeouts and retries. The flag qualifies (a) and drift for that case. Keep (d) unless replay itself fails. Persist the flag set before P4. | VERIFIED |
| V4 | Medium | L87-88 | The digest loses column identity. `CONCAT_WS` skips NULLs and does not escape `#`, so `('a',NULL,'b')` and `('a','b',NULL)` serialize identically, and the tables have nullable text columns. A NULL-shift is unlikely to come from the harness, but the digest is meant to be the proof. | v2.1 L87; MySQL CONCAT_WS semantics (NULL arguments skipped); vendor/api/db/db_models.py (nullable CharField/TextField columns) | Serialize every column with a NULL marker and a length prefix or `JSON_ARRAY(...)`, hash per row, and combine in primary-key order (or `BIT_XOR` over `CRC32(JSON_ARRAY(...))` plus `COUNT(*)`). | VERIFIED |
| R1 | Medium | v2.1 L13-14 together with v2 L47-51 | Production reachability of q1e-model is unproven. q1e-model is now attached only to internal networks (`q1e`, internal per v2 L47; `q1e-egress`, internal), yet v2 still has it publish `127.0.0.1:<port>` for the `--network host` production harness. My understanding is that Docker does not wire host port publishing for a container whose only networks are internal; the existing `model-egress` is `Internal=true`. Codex disagrees: it says loopback publishing works with a host-network harness. Neither of us probed it, and it was latent in v2 as well. If publishing does not work, P2/P4 production model traffic has no path. | v2 L47-51; v2.1 L13-14; `docker network inspect ragflow-go-lab_model-egress` → `true`; Docker 29.1.3 | Make it a Q1-e1 acceptance probe: curl q1e-model from the host loopback with the profile up. If it fails, give q1e-model a third, non-internal bridge used only for the 127.0.0.1 publish, or run the production-side model server as a host process on the same stores. | UNVERIFIED |
| V5 | Low | L101-102 | The citations are swapped: 313 is `score_multimodal` and 332 is `score_visual_query_images`. The conclusion is unchanged. | vendor/api/db/services/llm_service.py:297-313, 322-332 | Swap the two line numbers. | VERIFIED |

## Verified clean
- Topology vs L14: each new forwarder has a single destination, both are on q1e-egress plus rf_ragflow-network, and only q1e-model joins q1e-egress. This is the same pattern as jina-egress. The probe set (api, ingestor, sidecar, q1e-model; profile up and down) covers the change.
- `ro` admit rule: exact method+path admission leaves no body-dependent write path.
- `init_command` placement and the reconnect path (N12 row).
- Per-window replay is feasible under concurrency 1 once V2's boundary contract exists; the worker carries no caches that alter Qdrant sequences.

## Tests touched
None. Plan review only.

## Verdict
SHIP WITH FIXES. No High finding remains. Before Q1-e1, apply V1-V5 as text fixes. Make R1 an explicit Q1-e1 probe with a fallback path.
