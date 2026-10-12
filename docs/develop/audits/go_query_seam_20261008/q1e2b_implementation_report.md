# Gate Q1 slice Q1-e2b: implementation report (2026-10-12)

Branch `spike/go-qdrant-rc1`, HEAD `e6ed585b4` (Q1-e1 and Q1-e2a committed). Working tree only; nothing committed,
nothing pushed. Plan: `q1e2_plan_v2.md` ("Production harness (Q1-e2b)", "Phases and the full dry run (Q1-e2b)",
"Acceptance"), amended by `q1e2_plan_v2_1.md` and `q1e2_plan_v2_2.md` (with its addendum), on the oracle design
`q1e_plan_v2.md` + `_v2_1.md` + `_v2_2.md`. Driver contract: `q1e1_implementation_report.md` "Q1-e2 driver contract
(revised in fix round 3, amended in fix round 4)", rule 7 with the F2 subtraction. Evidence: `q1e2b/`.

## Outcome

- **Built, tested and mutation-checked.** 158 host tests pass (42 new in `test_q1e_prod.py`). The new mutation check
  killed 40/40 mutants. The Q1-e2a check still kills 65/65 after my edits to the driver.
- **The full dry run ran end to end.** Run `r20261012t142057`: proof before, negative probes, `enter`, P1, P2, P3, P4,
  `probe-rerank`, `leave`, proof after, `compare`. Every phase completed with `ok: true`, and every idle check read
  `active 0` (the 11 stale tasks are known).
- **Production safety.** Proof after equals proof before. The run itself shows 0 refused statements, 0 harness socket
  refusals, 0 `ro` refusals, 0 forwarded writes (index PUTs answered canned) and storage GET only. The only socket
  refusals came from the 8 negative probes. No STOP condition was hit.
- **Lab.** `leave` ran L1–L10. L6 found `D_after == D_before`, the conf is restored (sha256 `fb1828b7…`, 0640 jo:jo, same
  inode), there is no q1e container or network, and api, admin, ingestor and jina-egress are running.
- **Gate outcomes** (detail below):

  | gate | result |
  |---|---|
  | (b) | 12/12 passed |
  | (d) | 4/4 passed; rerank transcripts 2/2 equal |
  | (a), encode bodies | 4/4 passed |
  | (a), Qdrant bodies | **4/4 failed**. Every `points/query` body is equal; the `points/scroll` body differs, because the fork builds it from the preceding live vision-sparse answers |
  | (c) | **4/4 failed**, a measured finding (below) |
  | rerank determinism probe | clean |

- **Not run by me:** the `codex-code-reviewer` diff review. That is the next step in the slice order.

## Files

| file | change |
|---|---|
| `vision_sidecar/harness/q1e_prod_retrieval.py` | new. The production harness: adapters, vendored-source assertions, the long-lived line protocol, `--probe-sockets` |
| `vision_sidecar/harness/q1e_prod_proof.sh` | new. `before\|after --rundir D`; wraps `q1e_driver.py proof` |
| `vision_sidecar/harness/q1e_driver.py` | adds `proof`, `probe-sockets`, `p2`, `p3`, `p4`, `probe-rerank` and `compare`; host-process manager for `ro`/`q1e-model-host`; harness client; conf builder; env mirror; stage extractor; gates. Existing code changed in two places: `Phase.run(cases, prior=None)` (rule 2 across the start-up window), and `occurrences()` now also covers server names other than proxy/model |
| `vision_sidecar/test_q1e_prod.py` | new. 42 tests |
| `vision_sidecar/harness/q1e2b_mutation_check.py` | new. 40 mutants; reuses `q1e2_mutation_check.py`'s run and kill rules |
| `vision_sidecar/README.md` | `test_q1e_prod` added to the suite command, plus the host and mutation commands |
| `docs/develop/go_lab_rebase_prompt.md` | L14 "Q1-e2b amendment": the two host processes on 127.0.0.1, the host-network harness and its allowlist, and the P3 helper in the api namespace |
| `docs/develop/audits/go_query_seam_20261008/q1e2b/` | evidence: test and mutation logs, the P2 rehearsal, the dry run `r20261012t142057/` |

The window script (Q1-e2a code, unchanged) wrote its own evidence for this run to
`q1e2a/r20261012t142057/{window,smoke}/` (preconditions, `pre_p1_check.json`, `d_before`/`d_after`, probes up and
down, smoke, lab smoke). Its archived `state.json` and `journal.json` are copied to `q1e2b/r20261012t142057/window/`.

## The harness (`q1e_prod_retrieval.py`)

It runs in the lab image on the lab runtime (3.13.11) with `--network host --user 0:1000 --read-only --cap-drop ALL
--security-opt no-new-privileges --tmpfs /tmp`. The sidecar and the lab runtime are mounted read-only, the same set
as the ingestor's mounts minus the Go binary and the lab conf. Isolation comes from `canonical_bootstrap.isolate("query")`
(the audit hook as backstop) plus the guards below.

Protocol:
- stdin line 1 is the boot document: the secret-free conf, the mirrored env, the ports, and the secrets;
- `{"ready": ...}` is printed after start-up;
- then one JSON line per request. Each answer carries per-request adapter counter deltas and logs.

Every adapter is checked three ways:
- a **vendored-source assertion**: `VENDORED_ASSERTIONS`, 30 rows, checked before anything is imported (the harness
  refuses to start on any failure);
- a **negative test** in `test_q1e_prod.py`;
- **mutants** in `q1e2b_mutation_check.py`.

| adapter | call sites (vendored) | assertion rows | negative test (mutants) |
|---|---|---|---|
| conf | `common/config_utils.py` `CONFIGS = read_config()`, `get_base_config`; `common/settings.py` `DATABASE = load_database_config(...)`, `MINIO = decrypt_database_config(name="minio")`, `QdrantConnection()`; `qdrant_conn.py` URL from host/port | 6 | `ConfTests` (B1–B4) |
| sockets | every `socket.getaddrinfo` / `socket.socket.connect[_ex]` (requests, httpx, pymysql, minio) | n/a: a process-level patch; the probes and the allowlist are the evidence | `SocketGuardTests` (H1–H3); real-container negative probes |
| MySQL | `db_models.py` `DB = BaseDataBase().database_connection`, `PooledDatabase[...](db_name, **database_config)`, `RetryingPooledMySQLDatabase.execute_sql` → `super().execute_sql` (peewee `Database.execute_sql` guarded; `MySQLDatabase._connect` checked) | 4 | `StatementGuardTests`, `ReadOnlyConnectTests` (H4–H8) |
| Redis | `redis_conn.py` `REDIS_CONN = RedisDB()`; `settings.py` `REDIS_CONN.get_or_create_secret_key(...)` | 2 | `InertRedisTests` (H9, H10) |
| storage | `settings.py` `StorageFactory.create(...)`; `minio_conn.py` `settings.MINIO["user"/"password"]`; minio `_url_open` | 3 | `StorageTests` (H11, H12) |
| usage | `tenant_llm_service.py` `increase_usage_by_id` (`UPDATE ... used_tokens`); `llm_service.py:229, 235, 313, 332, 380` (line-exact) | 7 | `UsageAndLangfuseTests` (H13) |
| Langfuse | `langfuse_service.py` `filter_by_tenant`; `LLM4Tenant.__init__` | 2 | `test_langfuse_keys_are_none` (H14) |
| models | `LLM4Tenant.__init__` `TenantLLMService.model_instance(model_config, ...)`; `model_instance` signature; `chunk_api.py` embedding and rerank `LLMBundle` | 4 | `ModelRewriteTests` (H15, H16) |
| auth | `api/apps/__init__.py` `_load_user` returns `g.user` first; the route `@manager.route("/retrieval", ...)` | 2 | owner check in `main()`; the source rows (H17 pins the line-number check) |

How each adapter works:
- **conf.** The driver builds it from `docker exec ragflow_test cat /ragflow/conf/service_conf.yaml` (PyYAML, in
  memory).
  - Secret keys are dropped at any depth (`password`, `access_key`, `secret_key`, `api_key`, `secret`, `token`, …;
    `text_index_tokenizer` is kept).
  - Only `mysql.host` (`mysql` → `127.0.0.1`; the port was already 3306), `minio.host` (→ `127.0.0.1:9000`),
    `qdrant.host` (→ `127.0.0.1`) and `qdrant.http_port` (6333 → 16333, the `ro` proxy) are rewritten.
  - The builder refuses any other change and refuses a Qdrant `api_key` or `prefer_grpc`. Measured: neither is set.
  - Every other key is kept: qdrant `timeout 10`, `sparse_model token`, `sparse_vocab_size 4294967296`,
    `text_index_tokenizer multilingual`, `grpc_port`, `https false`.
  - Record: `p2/harness_conf_record.json` (dropped key paths only, 4 rewrites) and `p2/harness_conf.yaml`
    (secret-free). Same for P4 under `p4/prod/`.
- **credentials.** `docker exec rf-mysql-1 printenv MYSQL_ROOT_PASSWORD` and `docker exec rf-minio-1 printenv
  MINIO_ROOT_USER|MINIO_ROOT_PASSWORD` are read into driver memory and sent on the harness's first stdin line only.
  The harness puts them into `config_utils.CONFIGS` before `common.settings` is imported, and stderr is scrubbed of
  them before it is logged.
  - The scan after the run checked 13 secret values (conf and stdin) over 425 files: evidence, `vision_sidecar`
    without `vendor/`, the stores, and the rebase prompt. There were 0 hits. The only matching value was the MinIO
    user name, which this report treated as a kept conf value. **Corrected in fix round 1:** it is the access-key half
    of the MinIO pair and was kept in `harness_conf.yaml`; it is now dropped from the conf and was stripped from the
    evidence (finding 2).
- **env.** Mirrored: the production names (read from server PID 57's environ, names only) that the vendored code
  reads, minus secrets and the recorded exclusions. Values are read only for the mirrored names, filtered inside the
  container.
  - Mirrored (11): `DOC_ENGINE`, `DOTNET_SYSTEM_GLOBALIZATION_INVARIANT`, `MAX_CONCURRENT_CHATS`,
    `MAX_CONCURRENT_PROCESS_AND_EXTRACT_CHUNK`, `MAX_CONCURRENT_TASKS`, `MAX_CONTENT_LENGTH`, `SANDBOX_ENABLED`,
    `VISION_RETRIEVAL_FACTORY`, `VISION_RETRIEVAL_MODEL`, `VISION_SPARSE_MODE`, `VISION_SPARSE_MODEL`.
  - Not mirrored: `DEVICE` (cpu by isolation, as in the lab worker), `HF_*`, `RAGFLOW_CONFIG`, `GOLD_SET_DIR`,
    `EVAL_CITATION_FEEDBACK_PATH`, `MCP_CONFIG_PATH`, `DEFAULT_SUPERUSER_EMAIL`, the secrets, and
    `RAGFLOW_SYMBOL_MAP_PATHS` (production's operator symbol-map paths, which neither the lab worker nor the harness
    can read; a recorded deviation).
  - Record: `p2/env_mirror.json`.
- **sockets.** `SocketGuard` admits only `127.0.0.1:{16333, 3306, 9000, 18111, 18112}`. The named denials (6379, 6333,
  8081, 8002) and everything else are refused before resolve or connect, and counted.
- **MySQL.**
  - pymysql runs with `init_command='SET SESSION TRANSACTION READ ONLY'`.
  - Each new connection is checked with `SELECT @@session.transaction_read_only` = 1.
  - `StatementGuard` admits one SELECT; it refuses `;`, comments, FOR UPDATE/FOR SHARE/LOCK IN SHARE MODE, GET_LOCK,
    RELEASE_LOCK and INTO OUTFILE/DUMPFILE.
- **Redis.** `InertRedis` is installed before `import api.apps` and rebound everywhere. Calls seen: `is_alive` ×2 and
  `get_or_create_secret_key` ×1, all at start-up. The fork logged "Realtime synonym is disabled, since no redis
  connection"; production's Redis has no `kevin_synonyms` key (read-only EXISTS = 0), so production loads nothing
  there either.
- **storage.** Only `get` and `obj_exist` are admitted; the minio client admits HTTP GET/HEAD only.
- **usage.** `increase_usage_by_id` is a recording no-op that returns 1. Fired in P2: `llm_service.py:313`
  (`score_multimodal`) ×2, model 98, 39,551 and 38,145 tokens. Lines 229, 235, 332 and 380 did not fire.
- **Langfuse.** `filter_by_tenant` returns None (10 calls per phase).
- **models.** `api_base` is rewritten on a copy by host: `jina-hf-runtime:8080` → `127.0.0.1:18111` (8 rewrites in P2),
  `jina-reranker-m0:8000` → `127.0.0.1:18112` (2). Any other base is refused. The bundle keeps the original config,
  whose `id` drives usage. The vLLM `/score` routing is unchanged (`127.0.0.1` counts as "local vLLM", like the
  dotless production name).
- **auth.** `g.user` is production's `user` row for the tenant, read by SELECT, after checking the `user_tenant` row
  has role `owner`.

## Driver (Q1-e2b part)

- **`ro` and `q1e-model-host`** are host processes on the system python3, started and stopped per phase.
  - `ro`: `127.0.0.1:16333`, control `16399`, upstream `127.0.0.1:6333`.
  - `q1e-model-host`: `127.0.0.1:18111`/`18112`, control `18198`. Embedding upstream none; rerank upstream
    `127.0.0.1:8002`.
  - Each start checks its ports are free and waits a bounded time for control.
- **P2.**
  - `ro` records into `P.<run>`. The harness starts inside `ro`'s `startup` window, and that window's E snapshot
    seeds rule 2 for the first case.
  - Host classes: `embedding`/`visual` replay from `M.<run>`; `rerank` is record-on-miss into `R.<run>`.
  - A case fails on any adapter refusal. The phase fails on any refusal in the start-up counters or the stats, and on
    any non-2xx occurrence.
- **P3.** The stage bodies follow v2.1 N4 (`extract_stages`), extracted from `L.<run>`. `exact=true` comes from the
  proxies' R9 transform.
  - Lab side: q1e-lab-proxy records into `XL.<run>`. The sender is a helper in the api's namespace.
  - Production side: `ro` records into `XP.<run>`.
  - One window per case on each side.
- **P4.**
  - Lab side: proxy and model replay from `L`/`M`, with served logs `T4L`/`T4M`.
  - Production side: a fresh harness. Start-up replays from `P.<run>/startup` (log `T4P`). Each case then replays
    from `L.<run>`, with the `GET /`/`GET /collections` fallback to `P.<run>/startup`; the host replays from `M`
    (log `T4H`).
- **probe-rerank.** The first rerank exchange of the two rerank-on cases in `M.<run>` is sent twice each through host
  `record` into `D.<run>`.
- **Contract.** Rules 1, 2, 4 and 6 apply through `Phase` to every server and window of every phase. Rule 7 (V3 with
  F2) is computed in `compare`.

## Tests and mutation

```
$ cd vision_sidecar && python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window test_q1e_prod
Ran 158 tests in 99.655s
OK
```
(`q1e2b/tests_host.log`). The 42 new tests cover:
- every adapter's refusal path;
- the vendored assertions (holds on the tree; a shifted usage line and a missing file are reported);
- the conf build (secrets dropped at every depth and absent from text and record; only hosts and ports change; Qdrant
  `api_key`/gRPC refused);
- env decisions;
- the harness client (secrets on stdin; stderr and stdout scrubbed; the container flags);
- the production phase against the real Q1-e1 servers with a fake harness: a clean run writes `P/startup` and every
  case; an adapter refusal fails the case and the phase; a start-up refusal fails the phase; a straggler between
  `end(startup)` and `begin(k1)` fails the run (rule 2);
- the stage extraction for every structure (with filter, threshold and limit on the right node);
- gates (a) (multiset; order-only annotation; per route), (a)-encode, (b)/(c), (d), rerank transcripts;
- V3 (F2 subtraction; slow, candidate, client_gone and retry flags; canned and replayed occurrences ignored);
- compare on a synthetic run (exercised and unexercised kept apart; a production replay `unknown` makes a gate (d)
  mismatch);
- rerank determinism.

Mutation (`q1e2b/mutation.log`): baseline green (34 pinning tests), **40/40 KILLED** (H1–H17 adapters, B1–B23
driver), `live tree unchanged: True`. Q1-e2a regression (`q1e2b/mutation_q1e2a_regression.log`): baseline green,
65/65 killed, live tree unchanged. `bash -n q1e_prod_proof.sh` OK. `test_q1e_prod` also passes in the lab runtime
(3.13.11 container, `--network none`): `Ran 42 tests` / `OK` (`q1e2b/tests_lab_runtime.log`).

## Rehearsals before the dry run (production read-only)

1. **Harness start-up only** (scratchpad, not kept): `ro` in `pass`; the start-up forwarded `GET /` and
   `GET /collections`, and ran 2 SELECTs plus 1 read-only check. No refusals; proof after == before.
2. **P2 rehearsal on the earlier P1 stores** (`L`/`M.r20261012t131053`), writing new stores `PREH.`/`RREH.r20261012t131053`
   (evidence `q1e2b/rehearsal_p2/`, proof before == after).
   - All 4 cases answered code 0 with 10 chunks; there were no refusals.
   - Production called the reranker twice.
   - This rehearsal surfaced the gate (a) scroll difference before the real run.

## The dry run `r20261012t142057` (evidence `q1e2b/r20261012t142057/`)

| step | result | evidence |
|---|---|---|
| idle + proof before | idle `active 0`, `stale_known 11`. 6 table digests; tenant_llm usage sha256 `d6a90c67…`; Qdrant 541,890 / 4,202 / 3,165 / 49,996; secret key exists (string) | `proof_before.json`, `prod_idle.jsonl` |
| negative probes | 8/8 refused by the guard (6379, 6333, 8081, 8002, each by resolve and by connect); `socket.denied_named` 8, 2 per port; no connection | `probes/sockets.json`, `probe_sockets.log` |
| `enter` | all ten steps done (idle in `preconditions`, pre-P1 check passed with the `needs_key` deviation, dump `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-q1e-r20261012t142057.sql`, L14 `up` probes, smoke) | `window_enter.log`, `q1e2a/r20261012t142057/window/` |
| P1 | `ok`: 4/4 code 0 with 10 chunks (3.5–4.4 s); no store problems or non-2xx | `p1/`, `p1.log` |
| P2 | `ok`: 4/4 code 0 with 10 chunks (1.4–2.4 s); refusals none. Start-up window clean (`ro` forwarded 2). `ro` forwarded 50, canned 4 (`PUT …/index`), refused 0. Host: `/embed` and `/pooling` replayed from M on every case; rerank forwarded 2 (production's window ≠ M) | `p2/`, `p2.log` |
| P3 | `ok`: 20 stage bodies per side (5 per case), all 2xx | `p3/`, `p3.log` |
| P4 | lab `ok` and prod `ok`: 8/8 code 0 with 10 chunks. Prod `ro` replayed 50, canned 4, forwarded 0; no replay miss on either side | `p4/`, `p4.log` |
| probe-rerank | 2 requests × 2 sends, all 200. Scores equal within each pair and equal to M's (`max_abs_diff 0.0`). Bytes differ (the answer body is not byte-stable) | `probe_rerank/` |
| `leave` | L1–L10 done; L6 `equal: true`; L8 api on `model-egress` + `qdrant-go-private`; L9 lab smoke OK | `window_leave.log`, `window/state.json` |
| proof after | `equal_to_before: true` | `proof_after.json` |
| compare | written | `compare/compare.json`, `compare.log` |

The production idle check ran and was recorded before each phase: proof-before, `enter` (in `preconditions.json`), P1,
P2, P3, P4, probe-rerank and proof-after. Each read `active 0`.

### Gate outcomes (unexercised kept separate from failed)

| gate | exercised | passed | failed | unexercised |
|---|---|---|---|---|
| (a) Qdrant bodies, per case | 4 | 0 | 4 | 0 |
| (a) encode bodies (embedding + visual), per case | 4 | 4 | 0 | 0 |
| (b) per stage | 12 (text_dense, vision_dense_expr_stage1, vision_dense_expr_maxsim × 4) | 12 | 0 | structures never produced on Psychology: vision_pooled_stage1/maxsim, vision_3stage_global/pooled/maxsim, vision_maxsim_bare |
| (c) vision SPLADE leg | 4 (vision_sparse × 4) | 0 | 4 | vision_sparse_sibling (never produced) |
| (d) P4 parity, per case | 4 | 4 | 0 | 0 |
| (d) rerank transcripts, rerank-on cases | 2 | 2 | 0 | 0 |

**Gate (a), Qdrant bodies.** Per route:
- `points/query`: equal on every case (3 bodies per case, including the dense vector, the token-sparse vector and the
  vision multivectors and SPLADE vector);
- `points/scroll`: differs on every case;
- by-id: not sent.

The scroll is `_fetch_text_chunks_by_ids` (`search.py:2333-2341`), built from the vision and sparse candidates' source
chunk ids in answer order. Those candidates come from the preceding live vision-sparse answer, which differs between
lab and production (overlap 24/24, 24/24, 23/24, 23/24).
- On `psy-q1-*` the scroll carries the same id set in a different order (`differ_only_in_match_any_order: true`).
- On `psy-q2-*` one id differs.
- In P4, where both sides get the same answers, production's scroll matched `L` exactly: no replay miss.

The outcome stays **failed**, as the plan gates every live scroll body. A gate on query bodies only, or on scroll
bodies only where the preceding answers are equal, is a plan decision for the operator.

**Gate (c): finding.** The exact vision-sparse leg (`params.exact=true`, the same untouched body on both sides)
returns different ids and scores. Example from `psy-q1-r0`: lab top score 33.59341, production 34.278126. Score
multisets differ; id overlap is 24/24, 24/24, 23/24, 23/24. Both collections declare the sparse vector with
`modifier: "idf"`, and their point counts are equal (3,165), but their internal statistics differ (read-only
`GET /collections/<n>`):
- production: 8 segments, 10,831 indexed vectors;
- lab: 3 segments, 9,495 indexed vectors.

The score difference is consistent with Qdrant computing different IDF statistics on the two collections. I inferred
this from the `idf` modifier and the segment and indexed-vector counts; I did not read the IDF values. Either way,
equal point counts do not make the IDF-weighted vision sparse leg gateable. This
refutes the v2 premise "Gate (c) … Gated (whole collections)" for this collection. It is an operator question, like R4
for text. Options include treating the vision SPLADE scores as drift, or rebuilding or optimizing the lab collection so
the IDF statistics match. I did neither. Text sparse alone (not gated, R4) differs too: overlap 976–987/1024.

**Gates (b) and (d).** (b) passed: exact text dense (1,024 points), vision dense stage 1 (128) and vision MaxSim with
its prefetch (20) are identical in ids and scores (`max_abs_score_diff 0.0`). (d) passed: on replayed inputs the lab
API answer and the harness answer are equal in http/code, `total`, `doc_aggs`, the ranked chunk ids, `similarity`,
`vector_similarity`, `term_similarity` and highlight, with no other chunk-field differences. Rerank transcripts
(`T4M` vs `T4H`) are equal.

### Drift (reported, not gated)
- **Text live** (the fused answer to the same body): overlap@10 9/10/10/10, overlap@100 97/97/99/99; top-1 equal on all
  four cases.
- **Approximate vs exact recall@k:** 1.0 for vision MaxSim (k 20) and vision sparse (k 24), on both sides and every
  case.
- **Rerank live:**
  - production's two rerank requests in P2 were not in M (R entries: forwarded 2, replayed 0), because production's
    rerank window follows its own text fusion;
  - the probe is clean, so live rerank scores could be compared; `compare` reports only the counts.

### V3 flags (contract rule 7 with F2)
No slow call, no timeout candidate, no `client_gone`, no retry after a failure or a ≥ 8 s call. All four cases are
**flagged by the per-key count rule**, and only for the `points/scroll` key:
- each side has one scroll occurrence, with different keys, because the bodies differ (above);
- it is not a retry;
- the F2 subtraction worked as intended: the gateway's extra collection-info GET did not flag.

Per V3 this flag qualifies those cases' (a) result. Because a case is flagged, the plan asks the report to take the
timeout question to the operator. No call came near 10 s, so the flag here reflects the scroll body difference, not
a timeout.

### Deviation table (from `compare.json`)

| row | status | evidence |
|---|---|---|
| Index exchange: production `PUT …/index` canned by `ro`; the lab gateway sends a collection-info GET | asserted | per case: 1 canned PUT in P; the lab has 2 collection-info GETs of the text collection and production 1 |
| No query-body rewrite by the gateway | asserted | every `points/query` body equal under gate (a) |
| Usage writes (production would write; the harness records; the lab writes none) | recorded | harness sites `llm_service.py:313` ×2 (model 98); lab `D_after == D_before` (L6) |
| F-Q-16 (S25 answers under `document_ids`) | unexercised | no `document_ids` case in the dry run (deferred to Q1-e3) |
| Legacy `rerank_id` refusal row | unexercised | not among the 4 cases |
| By-name refusals (Q1-d goldens) | unexercised | not among the 4 cases |
| F-Q-4 (mirrored) | unexercised | one vision model on Psychology |
| Reranker `needs_key` (operator ruling) | recorded | row 98: production `needs_key` true, lab false (`pre_p1_check.json`) |
| Qdrant client timeout 10 s vs 60 s (V3) | flagged | count-rule flags on the scroll key only, see V3 |
| `RAGFLOW_SYMBOL_MAP_PATHS` not mirrored | recorded | `env_mirror.json` |

### Proof set

| check | result |
|---|---|
| Proof before == after | **true**: 6 table V4 first-form digests, tenant_llm(id, used_tokens, update_time) sha256, 4 Qdrant exact counts, Redis secret key EXISTS 1 / TYPE string |
| Forwarded writes | 0. `ro`'s admit rule forwards only reads; P2 forwarded 50 reads and canned 4, P3 forwarded 20, P4 forwarded 0 (replayed 50, canned 4). `refused` 0 in every phase |
| Refused statements | 0 (`sql.refused` absent in the P2 and P4 stats; `sql.admitted` 62 per phase, `sql.read_only_checked` 1) |
| Storage | `storage.get` 42 and HTTP GET 43 per phase; no HEAD, no other operation, `storage.refused` 0 |
| Socket refusals | 0 in P2 and P4 (stats and the start-up counters); the 8 refusals are the negative probes only |
| Model rewrites refused | 0 |

Production's two V4 forms: the second, order-defined form (`SHA2(GROUP_CONCAT(... ORDER BY pk))`) needs
`SET SESSION group_concat_max_len`, which `q1e_prod_ro.sh` refuses (SELECT only). In this dry run all six tables used
the first form only, plus a host-side sha256 over `tenant_llm(id, used_tokens, update_time)`. **Corrected in fix round
1:** V4 allows the first form alone only for `document`, `file` and `task`; `tenant_llm`, `knowledgebase` and `dialog`
need the ordered form, which this dry run's proof did not have. Fix round 1 adds it (host-side sha256 over every
column's `JSON_ARRAY` row ordered by primary key; see "Fix round 1", finding 6).

### Production's shared runtimes in this session (all with idle `active 0`)
- **Reranker `jina-reranker-m0`:**
  - P1: 2 calls through `q1e-rerank-egress`;
  - P2: 2 calls through `q1e-model-host`;
  - probe: 4 calls;
  - P2 rehearsal: 2 calls.
- **`jina-hf-runtime`:**
  - P1: 4 × (`/embed` + `/pooling`);
  - the `enter` smoke: 1 × each;
  - the L9 lab smoke (through `model-egress`): 3 query encodes.
- The production harness never reached either runtime directly.
- Interactive production use cannot be observed from the database (the plan's recorded limit). The operator stated
  production is idle (M2).

## Final state
- **Lab.** `state.json` is absent; it is archived under `/home/jo/rf/ragflow-go-lab/q1e-window/runs/r20261012t142057/`.
  - api, admin, ingestor and jina-egress are running; there is no q1e container or network.
  - The conf sha256 is `fb1828b7…094c` (0640 jo:jo, inode 44046078).
  - The lab DB is restored by L1 and the digest is equal (L6).
- **Production.** Unchanged: proof after equals proof before. No harness, `ro` or model-host process is left
  (`docker rm -f` on the harness name in `finally`; the host processes terminated and returned).
- **Stores** (git-ignored, `.runtime/q1e/stores`):
  - this run wrote `L`, `M`, `SMOKEL`, `SMOKEM`, `P`, `R`, `XL`, `XP`, `T4L`, `T4M`, `T4P`, `T4H` and `D`
    `.r20261012t142057`;
  - the rehearsal wrote `PREH`/`RREH.r20261012t131053`;
  - nothing was overwritten.

## Not done, deviations, not verified
- **No codex review** of this diff (next step). The fix-round-2 code of Q1-e2a is exercised here again but was not
  re-reviewed by me.
- **Stores beyond the plan's list.** `T4L`/`T4M`/`T4P`/`T4H` are the P4 served-request logs (the replay write store of
  Q1-e1), needed for the gate (d) rerank transcripts. `PREH`/`RREH` are rehearsal-only.
- **P4 start-up replays from `P.<run>/startup`** instead of `ro` in `pass` (v2.1 N7 said `pass`; v2.2 V2's recorded
  start-up window makes replay possible). So P4 sends nothing to production Qdrant.
- **The negative probes run the harness's isolation and guard in `--probe-sockets` mode** (same container, same
  `SocketGuard`), not inside a full harness process, so that the probes add no refusal to P2's counters.
- **Gate (b)'s data-gate precondition** (equal candidate sets, `q1e_plan_v2.md` "Data gates") belongs to Q1-e3 and was
  not measured. (b) is reported as observed equality.
- **The vision SPLADE model files' sha256** (lab worker vs harness; both read the same `/lab-hf` cache here) is a
  Q1-e3 data gate and was not recorded.
- **Gate (a) and the rule-7 count flags fail on the scroll body for a reason upstream of the gateway**, as reported. I
  changed neither the gate nor the rule.
- **Not verified:** the IDF values themselves (gate (c) cause is an inference, see above).

## Fix round 1 (2026-10-12)

Review: `review_q1e2b.md` (12 findings). I re-read the code behind every finding before changing it; all 12 hold as
stated (minors 4-12 included: `points_of` maps unparsable answers to `[]`; the proof ignores Redis `rc`; all six tables
used the first V4 form; `scrub` has a 4-char floor and rewrites stdout in `read_line`; gate (d) reads only `end.ro.json`;
env mirroring is a deny regex applied after `isolate()`; `prior` carries `ro` only; `main()`'s install steps are
untested; `compare` records but never evaluates the acceptance conditions). None skipped. Evidence: `q1e2b/fix1/`.
Nothing committed.

### Finding → change → test / mutant → evidence

| # | change | tests (test_q1e_prod) | mutants (q1e2b_mutation_check) |
|---|---|---|---|
| 1 | `ProcessGuard` (harness, not `canonical_bootstrap`): an audit hook refuses every process event (`subprocess.Popen`, `os.system`, `os.posix_spawn`, `os.fork`, `os.forkpty`, `os.exec`, `os.spawn`) except a `subprocess.Popen` of exactly `uname -p` or `/sbin/ldconfig -p`; `multiprocessing.util.spawnv_passfds` is a refusal; `_posixsubprocess.fork_exec` admits those two argv only (`subprocess` is imported first so 3.13 binds the original). (Superseded in fix round 2, N1: admission bound to cwd, env and the resolved program, a one-shot token, aliases rebound; Python level only.) `process.refused` is a refusal counter on both sides (`REFUSAL_COUNTERS`, driver `REFUSALS`). `canonical_bootstrap.executed()` is in the ready frame and in `stats`. `--probe-sockets` adds one attempt per route (subprocess, fork, posix_spawn, mp spawn); `probe_ok` requires all 4 refused and counted. Rebase prompt L14 Q1-e2b amendment: "refused before any packet" qualified as in-process, plus the process guard | `ProcessGuardTests` (6, incl. a real child interpreter: 6 routes refused, `uname -p` created with `subprocess` first imported after the install), `ProbeAndAcceptanceTests.test_probe_ok_*` | H18-H23, H41-H45, B48, B49 |
| 2 | `CREDENTIAL_CONF_PATHS = (("minio","user"),)`: dropped from the harness conf and recorded in `dropped_secret_keys`; `main()` sets it from stdin. **Evidence stripped first** (before any code change): the `minio.user` line removed from `r20261012t142057/p2/harness_conf.yaml`, `r20261012t142057/p4/prod/harness_conf.yaml` and `rehearsal_p2/harness_conf.yaml` (the three files holding it) | `ConfTests.test_secrets_are_dropped_*` (no `minio.user`, `mysql.user` kept) | B24 |
| 3 | `gate_bc` pairs each stage with the n-th recorded entry of its request key (`stage_request_key`: the untouched body, as the proxies key it) per side; a stage without a 2xx answer on a side is `failed`; `unexercised` only when neither P3 store exists. `recall_live_vs_exact` pairs by key too. `compare` surfaces `p2_ok`, `p3_ok`, `p4_ok` | `GateTests` (key pairing, a missing answer fails only its stage, record order irrelevant, repeated bodies), `CompareTests.test_every_phase_ok_is_surfaced` | B33-B35, B43 |
| 4 | `points_of` returns None for an unparsable or result-less answer → `failed`; both empty → `vacuous` (`gate_counts` counts it apart; `exercised` = passed + failed + vacuous) | `GateTests.test_gate_bc_unparsable_fails_and_both_empty_is_vacuous` | B36, B37 |
| 5 | `parse_redis_read`: the proof aborts unless the password source and both reads exit 0 (`EXISTS && TYPE`), EXISTS is 0/1 and TYPE is present; `cmd_proof` catches `DriverAbort` (exit 4, nothing written). Limit (stated in the docstring): one key's existence and type; a key a write would create elsewhere is not seen | `ProofTests.test_a_failed_redis_read_aborts_the_proof`, `test_cmd_proof_*` | B38 |
| 6 | V4: every table keeps the first form; `tenant_llm`, `knowledgebase`, `dialog` add `ordered_sha256` = sha256 over the raw `--batch` bytes of `SELECT JSON_ARRAY(<all columns>) ... ORDER BY <primary key>` (pk from `SHOW KEYS`), through `q1e_prod_ro.sh`, in memory, never written; the row count must equal COUNT. The old `tenant_llm(id, used_tokens, update_time)` sha256 is subsumed and removed. Raw bytes, because production rows are not all valid UTF-8 (the first attempt failed on decoding, nothing written). Report V4 sentence corrected above | `ProofTests` (ordered digest only for the three; a changed non-UTF-8 row changes it while the first form does not; row-count mismatch aborts) | B39, B40 |
| 7 | `secret_forms`: literal, JSON-escaped and repr-escaped, no length floor; stderr scrubbed of every form of every secret. Stdout is never rewritten: a line carrying `mysql_password` or `minio_password` is withheld (an error answer that fails the case, `secret_in_stdout` counted; in the ready line a `DriverAbort`); the phase fails on any `harness_stdout_secret_hits`. The MinIO user is not checked on stdout (a common word, and no longer in the conf); it is scrubbed from stderr | `HarnessProtocolTests` (3 new) | B28-B31 |
| 8 | `p4_replay_failures`: `unknown`/`past_count` from `p4/lab/<k>/end.proxy.json`, `end.model.json`, `p4/prod/<k>/end.ro.json`, `end.host.json`; a missing end file is a failure; any → gate (d) row failed with a `replay` diff naming the server | `CompareTests.test_a_lab_model_replay_miss_or_a_missing_end_file_*` | B21, B41, B42 |
| 9 | Driver: `ENV_MIRROR_ALLOWED` (the 11 measured names); every other name recorded with its reason (secret by `PASSWORD|PASS|PWD|KEY|SECRET|TOKEN|AUTH|CRED|DSN`, the exclusions, `set by the isolation` (`ISOLATION_ENV`, pinned to `canonical_bootstrap.isolate()`'s `os.environ.update` keys by an AST test), `not on the allowlist`); values read only for allowlisted names. Harness: `env_conflicts` refuses any boot env name already in `os.environ` after `isolate()` | `ConfTests` (3 new), `OwnerAndEnvTests.test_env_names_the_isolation_set_are_refused` | B25-B27, H37 |
| 10 | `prod_harness_phase` reads `host.server.counts()` after `host.start()`, before the harness starts, and passes it as `prior["host"]`: any q1e-model-host request during the harness start-up or before `begin(k1)` fails rule 2. (Stricter than "after start-up": that would miss a request during the start-up itself.) | `ProdPhaseTests.test_a_model_host_request_during_start_up_fails_the_run` | B32 |
| 11 | `main()`'s crossings moved into `install_adapters(counters, secrets, ports, importer)` (order documented and asserted), plus `wrap_model_instance`, `load_owner`, `install_owner_fixture`, `env_conflicts`. Proof functions take injectable selects; `probe_ok` and `parse_redis_read` factored out; `env_mirror` takes `ro_exec` | `InstallTests` (fake vendored modules: config secrets + `init_command`, statement guard, read-only connect, `_url_open`, InertRedis all in place when `api.apps` is imported; rebind of Redis and storage; usage, Langfuse, `model_instance`), `OwnerAndEnvTests` (non-owner and missing rows refused; fixture sets `g.user`), `SocketInstallAndRebindTests`, `ProofTests`, `ConfTests.test_env_mirror_reads_*` | H24-H40 (one per install line, the order, owner role, comment rule H38, socket install, rebind skip) |
| 12 | `acceptance_conditions` in `proof_set.acceptance`: `usage_sites_only_313_332` (zero calls = vacuous, not pass), `zero_forwarded_writes` (P/XP/T4P entries forwarded upstream outside `ro`'s admitted reads), `ro_refused_zero`, `storage_get_head_only`, `socket_refusals_only_from_probes` (stats and start-up counters), `process_refusals_zero`, `all_pass` | `ProbeAndAcceptanceTests` (clean run passes; each violation fails its field) | B44-B47 |
| diag. | gate (b)/(c) rows carry `overlap_max_abs_score_diff`, `overlap_ids_score_differs`, `overlap_score_diffs` (non-zero only), `only_lab`, `only_prod`. `gate-c-vectors`: read-only retrieve-by-id of the (c) answer ids' sparse vectors from production (127.0.0.1:6333, `timeout`+`curl`) and lab `qdrant-go` (a helper in the api network namespace), compared per id | `GateTests.test_gate_bc_compares_*`, `GateCVectorTests` | B50 |

Driver additions for the real run: `prod-rerun p2|p4 --run R --label X` (the production side of P2/P4 outside the window,
reading R's stores, writing only `P<X>/R<X>.R` or `T4P<X>/T4H<X>.R`; idle check, `stores_absent`, the read stores must
exist); `compare --out` (never overwrites). Both are in the driver docstring.

### Finding 1: why an allowlist, not "refuse every child" (two failed cycles)

The review's fix refuses every child. Run as such, the harness never became ready:
- `p2_fx1` (cycle 1): refused `subprocess.Popen uname` at `import rag.utils.redis_conn` → `common.settings` →
  `azure.identity` user agent → `platform.platform()` → `platform`'s processor probe `uname -p`.
- `p2_fx2` (cycle 2, with that probe pre-answered): refused `/sbin/ldconfig` from `ctypes.util.find_library("pthread")`
  (trio, under `httpx`/`ollama` at `import api.apps`).
Both aborted inside the harness start-up before any production read (`startup/end.ro.json`: forwarded 0); each left a
start-up-only store (`PFX1`, `PFX2`), kept.

I then measured the whole import path offline (`fix1/process_inventory_offline/`: lab image, `--network none`, the
secret-free conf, `init_settings` and Redis stubbed so `api.apps` with its route modules and the retrieval core's lazy
imports complete): exactly `uname -p` ×1 and `/sbin/ldconfig -p` ×3, nothing else. Under the real guards
(`q1e_prod_retrieval.isolate`) the same path admits those 4 and refuses 0. The fix therefore admits exactly those two
argv, only through `subprocess.Popen`, for the process lifetime; every other event or argv is refused and counted. This
is a deliberate narrowing of the review's fix. Children of `/sbin/ldconfig` (a shell wrapper in the image) are not
seen by the hook.

### Real run (production read-only, no lab window: `fix1/prodrun/`)

| step | result |
|---|---|
| idle | `active 0` before every step (`prod_idle.jsonl` in each step dir) |
| proof before | first attempt failed on decoding the ordered rows (no file written); after the bytes fix: written, 6 tables (tenant_llm 101, knowledgebase 25, dialog 22 with `ordered_sha256`), 4 Qdrant counts (541,890 / 4,202 / 3,165 / 49,996), Redis rc 0 / source rc 0 / exists 1 / string |
| probe-sockets | `ok`: 8 socket refusals (2 per port) and 4 process refusals (subprocess, fork, posix_spawn, mp spawn), `process.refused` 4 |
| P2 production side, label FX3 (`p2_fx3/`) | `ok`: 4/4 code 0, 10 chunks; refusals none; `process.admitted` 4 (start-up only: `uname -p` ×1, `/sbin/ldconfig -p` ×3), 0 at request time; `sql.admitted` 62, `sql.read_only_checked` 1; storage `get` 42 / HTTP GET 43; usage `llm_service.py:313` ×2 (model 98); ro forwarded 50, canned 4, refused 0; host replayed 8, rerank forwarded 2 (to production's reranker, sequential); stdout secret hits 0, stderr scrubbed 0 |
| P4 production side, label FX3 (`p4_fx3/`) | `ok`: 4/4 code 0, 10 chunks; ro replayed 50, canned 4, forwarded 0; host replayed 10; same harness counters as P2. Gate (d) against the dry run's lab P4 answers and against its production P4 answers: equal on all 4 (`p4_fx3_gate_d.json`) |
| proof after | `equal_to_before: true` |

Lab: not touched (no window). Conf sha256 `fb1828b7…`, 0640 jo:jo, inode 44046078; no `state.json`; no q1e container,
network, host process or listening port; api, admin, ingestor and jina-egress running.

### Compare re-run (`fix1/compare/compare.json`, the dry run's stores)

Gate outcomes unchanged by the key pairing: (a) Qdrant 0/4, (a) encode 4/4, (b) 12/12, (c) 0/4 failed, (d) 4/4,
rerank transcripts 2/2; 0 vacuous. `p2_ok`, `p3_ok`, `p4_ok` true. Acceptance: all six conditions pass
(usage sites {313}, 4 calls over P2+P4; 128 recorded entries checked, 0 forwarded writes; ro refused 0 in P2/P3/P4;
storage `get`/HTTP GET only; no harness socket refusal; no process refusal). **Corrected in fix round 2 (N2):** the
dry run had no process guard and its probe file predates the process probes, so "no process refusal" and the probe
verdict were not evaluated passes; fix round 2's acceptance reports both as `vacuous` for the dry run.

### Gate (c) diagnostic (for the operator ruling)

- Per-id scores over the overlap: every overlapping id scores differently on the two sides: 24/24 on `psy-q1-*`
  (max |Δ| 1.2259), 23/23 on `psy-q2-*` (max |Δ| 1.3377; one id only on each side).
- Stored vectors (`q1e2b/gate_c_vectors.json`, read-only): the sparse vectors of all 98 ids of the four exact (c)
  answers (union of both sides) are **equal** in production and in the lab collection (0 differ, 0 missing, 0 empty;
  252–505 non-zeros each).
- So the divergence is not in the stored data: with the same query body and the same stored vectors, the two Qdrant
  instances score differently. This fits per-collection IDF statistics (`modifier: idf`; production 8 segments /
  10,831 indexed vectors, lab 3 / 9,495) but I did not read the IDF values.

### Tests and mutation

- Host: `python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window test_q1e_prod` → Ran 195, OK
  (`fix1/tests_host.log`; `test_q1e_prod` 79). Lab runtime (3.13.11, `--network none`): `test_q1e_prod` Ran 79, OK
  (`fix1/tests_lab_runtime.log`).
- `q1e2b_mutation_check.py`: baseline green, **95/95 killed** (40 earlier + 55 new), live tree unchanged
  (`fix1/mutation.log`). `q1e2_mutation_check.py`: 65/65 killed (`fix1/mutation_q1e2a_regression.log`).
  Not mutated: `import subprocess` first in `ProcessGuard.install` (its effect exists only on 3.13; the lab-runtime test
  run and the real start-up exercise it).
- Secret scan (`fix1/secret_scan.json`, file names and counts only): 16 values (every secret-keyed conf value plus the
  3 stdin credentials, each in literal/JSON/repr form) over 512 files (all `q1e2b/` evidence, `q1e2a/r20261012t142057/`,
  this report, the review, the rebase prompt, the `*FX*` stores, `vision_sidecar` without `vendor/`). 0 hits for the
  MySQL and MinIO passwords and every other conf secret. Hits only for: the chat/embedding `api_key` (a 1-letter
  placeholder, matching ordinary text) and the MinIO user (a common word; in each `harness_conf.yaml` only the `admin:`
  section key and the kept `os.username`, no `minio.user` line).

### Not done / caveats

- No `codex-code-reviewer` re-review of this fix round.
- Stores written this round (git-ignored): `PFX1`, `PFX2` (start-up only, failed cycles), `PFX3`, `RFX3`, `T4PFX3`,
  `T4HFX3` `.r20261012t142057`. `gate_c_vectors.json` was written twice: the first version lacked the empty-vector and
  non-zero counts, so I deleted it and re-ran the same read-only script.
- The dry run's `probes/sockets.json` predates the process probes; `compare`'s acceptance read its `ok` as written then
  (fixed in fix round 2: `probe_ok` is recomputed and an older probe set is `vacuous`).


## Fix round 2 (2026-10-12)

Review: `review_q1e2b_fix1.md` (N1-N7; prior findings 1, 3, 7 and 12 partial). I re-checked each finding against the
code before changing it, and all hold as stated:
- N1 (a): the audit check ignored `cwd`/`env` and bare `uname` went through PATH. (b): the wrapper checked argv only,
  never the executable list. (c): 3.13's `subprocess._fork_exec` kept the original.
- N2: the stored probe `ok` was trusted; `process_refusals_zero` passed on a run without a guard; missing counters
  read as `{}`; a missing store was skipped.
- N3: there was no refused-statement field.
- N4: the scrub ran in secret order.
- N5: compare branched on entry truthiness.
- N6: the layout was hard-coded to the windowed run.
- N7: checked in the lab runtime. It lacks `POSIX_SPAWN_CLOSEFROM` (below).
None was skipped. Evidence is in `q1e2b/fix2/`. Nothing was committed.

### Finding → change → test / mutant → evidence

| # | change | tests (test_q1e_prod) | mutants |
|---|---|---|---|
| N1 (a) | `PROCESS_ALLOWED` is `{argv: env}`: `uname -p` with env None, and `/sbin/ldconfig -p` with exactly `{"LC_ALL": "C", "LANG": "C"}`. A `Popen` is admitted only when cwd is None, the env matches, and the executable is None or argv[0]. Programs are resolved once, at install, under the isolation's PATH (`resolve_program`; lab image: `/usr/bin/uname`, `/sbin/ldconfig` → realpath `/usr/sbin/ldconfig`). The result is recorded as `process_guard` in the ready frame, the stats and the probe doc. **Deviation from the brief's "env None":** ctypes itself passes that env (`ctypes/util.py` `_findSoname_ldconfig`, read in the lab runtime), so env None would refuse the start-up again (the p2_fx2 failure) | `ProcessGuardTests.test_only_the_stdlib_probes_are_admitted_by_full_argv_cwd_and_env_and_only_through_popen` (env, cwd and executable cases; a refusal leaves no token), `test_programs_resolve_at_install_under_the_given_path` | H41-H43, H45, H51, H52, H58, H61 |
| N1 (b) | The `fork_exec` wrapper refuses unless every existing candidate in the executable list has the realpath of the resolved program and at least one exists. It then execs the resolved program alone (`(program,)`), so neither a PATH change nor a planted symlink chooses the binary. It also refuses any argv, cwd (`args[4]`) or env list (`args[5]`) other than the admitted ones. `process.admitted` now counts children the wrapper actually creates | `test_fork_exec_refuses_an_executable_list_that_is_not_the_resolved_program` (`/bin/echo`, a planted symlink to `/bin/echo` ahead of the real program, a missing program), `test_fork_exec_needs_the_admitted_popen_token_and_runs_the_resolved_program` (argv, cwd and env mismatches; only the resolved program is passed on) | H44, H53, H54, H59, H60 |
| N1 (c) | The audit admission sets a one-shot per-thread token, and the wrapper consumes it. A call without it is refused. This covers a direct `_posixsubprocess.fork_exec` and every alias, because `install` rebinds every module binding of the original to the wrapper (`rebind`; 3.13's `subprocess._fork_exec`). Every process event clears the token first | `test_fork_exec_needs_the_admitted_popen_token_…` (direct call refused; one-shot), `test_install_rebinds_every_module_alias_of_fork_exec` (a fake alias module, so the host 3.10 run covers it too) | H55, H56, H57 |
| N1 routes | `probe_routes` (shared by `--probe-sockets` and the real-process test) adds `fork_exec_direct`, `fork_exec_alias`, `uname_env`, `uname_executable` and `uname_planted` (a `/tmp` symlink to `/bin/echo` first on `os.environ`'s PATH). `PROBE_PROCESSES` is these 9 routes, and `probe_ok` requires all 9 to be refused and counted | `test_a_real_process_cannot_create_a_child_once_installed`: a child interpreter runs every probe route plus `os.system`/`execv`. Each is refused (3.10 has no alias: `AttributeError`). `uname -p` and `ctypes.util.find_library("c")` are created, `admitted` 2 | H62, B48 |
| N1 text | The rebase prompt's L14 Q1-e2b amendment and the harness docstring now say what is enforced and what is not: native code (ctypes, C extensions) and the children of the two probes (`/sbin/ldconfig` is a shell script) are not seen, and audit hooks are not a sandbox. The sentences "admits no other child" and "admits those two argv only" are gone | | |
| N2 | `acceptance_conditions(layout, root, cases)`. Each harness phase is checked by `phase_evidence`: the result is present and not aborted, `harness_stats` is present, and the start-up `ready.json` counters are present. Otherwise every harness field is `vacuous`. `process_refusals_zero` is `vacuous` when the start-up has no process inventory (it predates the guard). The probe verdict is recomputed with `probe_ok(rc, doc)`, and a probe set lacking any current route is `vacuous` (it predates the current guard). Every listed store/case must exist (missing → `vacuous`). Missing ro counters → `vacuous`. `all_pass` holds only when every field is `pass`. Report sentences corrected above | `ProbeAndAcceptanceTests.test_missing_aborted_or_stale_evidence_is_never_a_pass` and the rewritten clean/violation tests | B52-B59 |
| N3 | `sql_refused_zero`: `sql.refused` and `sql.read_only_check_failed` must both be 0 in the stats and in the start-up counters. It is `vacuous` if a phase admitted no statement; `read_only_checked` is reported alongside | `test_refused_statements_fail_their_own_condition` | B60, B61 |
| N4 | `scrub` marks every byte covered by any occurrence of any form, found on the original bytes, and replaces each covered run once. The result does not depend on order. `scrub_forms` is also sorted longest first, as asked | `HarnessProtocolTests.test_scrub_redacts_overlapping_secrets_without_a_remainder` (`admin` inside `admin_s3cr3t`; a secret inside another; two overlapping secrets where neither contains the other) | B51 |
| N5 | compare branches on store existence (`load_store(...) is None` for both XL and XP). Existing empty stores fail every stage ("no 2xx answer"); only absent stores are `unexercised`. This matches the fix-1 record | `CompareTests.test_existing_empty_p3_stores_fail_their_stages_and_only_absent_ones_are_unexercised` | B63 |
| N6 | `dry_run_layout(rundir, run)` and `rerun_layout(rundir, run, label, phases)` (result `<phase>_<x>/result.<phase>_<x>.json`, start-up `<phase>_<x>/startup/ready.json`, stores `P<X>`/`T4P<X>`, probes `probes/sockets.json`). New subcommand `acceptance --cases --rundir --run [--label X --phases p2,p4] --out FILE` (never overwrites) | `test_a_prod_rerun_directory_is_evaluated` | B62 |
| N7 | `fix2/n7_lab_runtime.json` (lab image python 3.13.11, read-only, `--network none`): `os.POSIX_SPAWN_CLOSEFROM` absent, `_HAVE_POSIX_SPAWN_CLOSEFROM` False, `_USE_POSIX_SPAWN` True. So `/sbin/ldconfig -p` (`close_fds=True`) takes `fork_exec`, and `uname` (no dirname) never takes `posix_spawn`. On a runtime that has the flag, ldconfig would raise the refused `os.posix_spawn` event and the start-up would fail closed. No code change; the dependency is pinned | `test_this_runtime_sends_ctypes_ldconfig_through_fork_exec` (explicit) and the real-process test (`find_library` created), both run in the lab runtime | |

### Operator rulings 2026-10-12, implemented in compare

**Gate (c): recorded drift.**
- **Rule (`gate_c_ruling`).** A (c) stage whose ids or scores differ becomes `recorded_drift` only when all of these
  hold:
  - compare got `--gate-c-vectors FILE`;
  - the document's `run` is this run;
  - the document has a row for the stage's (case, stage, collection);
  - every id of both answers (`ids`, now in each (b)/(c) row) is `equal` there.

  Otherwise the stage stays `failed` with `vector_check` saying why ("not run for this stage", or the ids that are not
  equal or not checked). So a future run still fails (c) when the vectors are unequal or the check was not run.
- **Kept in the row:** the per-id score differences (`overlap_score_diffs`, `overlap_max_abs_score_diff`) and the
  vector evidence (`vector_check`).
- **Counting:** `recorded_drift` counts as exercised.
- **Tests:** `test_gate_c_differences_are_recorded_drift_only_with_equal_stored_vectors` (equal → drift; no
  evidence, a differing id, another run, another stage, or an unchecked id → failed).
- **Mutants:** B64-B66.

**Gate (a): downstream bodies.** `gate_a_qdrant` pairs differing bodies (same route, n-th with n-th in record order).
`input_attribution` then attributes each pair from the evidence:
- **inputs** = the multiset of (route, request, answer `result`) of the gated POST entries before the body on its own
  side;
- **inputs equal → `failed`** (gated fully);
- **inputs differ and the body's differing string values all occur in its own side's preceding answers →
  `downstream`** ("downstream of a (b)/(c) difference"). `body_difference` gives the differing string values, with all
  members of a differing list of strings. A numeric or structural difference is never drawn from the answers;
- **otherwise, and for an unpaired body → `failed`.**

So nothing is hard-coded to the scroll path. The first query of a case has empty inputs on both sides and is always
gated. compare adds `a_qdrant_p4` (T4L against T4P). There both sides were fed L's answers, so the inputs are equal and
the gate is full.
- **Tests:** `GateAAttributionTests` (downstream with differing answers, including order-only lists; equal inputs fail;
  a value not drawn from the answers, a numeric change and an unpaired body fail; the first query fails),
  `CompareTests.test_p4_bodies_are_gated_fully`.
- **Mutants:** B67-B71. B14 and B36 anchors were moved.

### Compare re-run (`fix2/compare/compare.json`, the dry run's stores, `--gate-c-vectors q1e2b/gate_c_vectors.json`)

**Gates:**

| gate | result |
|---|---|
| (a) Qdrant, P2 | **4/4 downstream**, 0 failed. One scroll pair per case: inputs unequal (the preceding vision answers differ); differing values drawn from the answers (psy-q1: 36/36, order only; psy-q2: 26/25) |
| (a) Qdrant, P4 | **4/4 passed** (equal inputs) |
| (a) encode | 4/4 |
| (b) | 12/12 |
| (c) | **4/4 recorded_drift**: vectors equal for 24, 24, 25, 25 ids; max per-id \|Δ\| 1.2259 (psy-q1) and 1.3377 (psy-q2) |
| (d) | 4/4 |
| rerank transcripts | 2/2 |

`p2_ok`, `p3_ok` and `p4_ok` are true.

**Acceptance (dry run):** `all_pass` **false**:
- `usage_sites_only_313_332`, `zero_forwarded_writes`, `ro_refused_zero`, `storage_get_head_only` and
  `sql_refused_zero` pass;
- `socket_refusals_only_from_probes` is `vacuous`: the dry run's probe set predates the process probes;
- `process_refusals_zero` is `vacuous`: the dry run had no process guard.

This is the correct verdict for that run, not a regression.

### FX3 evaluated (N6, `fix2/acceptance_fx3.json`, `acceptance --rundir fix1/prodrun --label FX3 --phases p2,p4`)
- **Pass (6 fields):** `usage_sites_only_313_332`, `zero_forwarded_writes` (108 entries in `PFX3`/`T4PFX3`, cases and
  start-up, none missing), `ro_refused_zero`, `storage_get_head_only`, `sql_refused_zero` (62 admitted and 1
  read-only check per phase, 0 refused), `process_refusals_zero`.
- **Vacuous:** `socket_refusals_only_from_probes`. FX3's probe set lacks the 5 new routes.
- **all_pass:** false.

### Real run (production read-only, no lab window: `fix2/prodrun/`)

| step | result |
|---|---|
| idle | `active 0` before the proof, before the probes and before P2 (`prod_idle.jsonl`, `p2_fx4/prod_idle.jsonl`) |
| proof before | written. 6 tables (tenant_llm 101, document 11,229, knowledgebase 25, dialog 22, task 5,961, file 11,263); Qdrant 541,890 / 4,202 / 3,165 / 49,996; Redis rc 0, exists 1, string |
| probe-sockets | `ok`, rc 0. 8 socket refusals (2 per port) and 9 process refusals: subprocess, fork, posix_spawn, mp spawn, direct fork_exec, the `subprocess._fork_exec` alias ("no admitted subprocess.Popen before it"), uname with an env, uname with `/bin/echo` as executable, uname via a planted PATH symlink ("executable list does not resolve to /usr/bin/uname"). `process_guard` recorded `/usr/bin/uname` and `/sbin/ldconfig` |
| P2 production side, label FX4 (`p2_fx4/`) | `ok`: 4/4 code 0, 10 chunks each. Refusals none. `process.admitted` 4 at start-up only (`uname -p` ×1, `/sbin/ldconfig -p` ×3, each audited and then created through the wrapper from the resolved program); `sql.admitted` 62, `read_only_checked` 1; storage `get` 42 / HTTP GET 43; usage 2 calls; ro forwarded 50, canned 4, refused 0; stdout secret hits 0, stderr scrubbed 0. Stores written: `PFX4`, `RFX4` `.r20261012t142057` (new, nothing overwritten) |
| proof after | `equal_to_before: true` |
| acceptance (`fix2/acceptance_fx4.json`, `--label FX4 --phases p2`) | **all 7 fields pass, `all_pass` true**: usage {313} 2 calls; 54 entries of `PFX4` checked, 0 forwarded writes; ro refused 0; storage get/GET only; sql refused 0; probes recomputed `ok` with no harness socket refusal; process refused 0 under the guard |

Before touching production, two offline checks ran in the lab image with `--network none`:
- the fix-1 import inventory under the new guard (`fix2/process_inventory_offline/`): every import ok, 4 admitted,
  0 refused;
- a `--probe-sockets` run: all 17 refused, `probe_ok` true (`fix2/process_inventory_offline/probe_offline.json`).

### Tests, mutation, secret scan
- **Host tests:** `python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window test_q1e_prod`: Ran 210,
  OK (`fix2/tests_host.log`; `test_q1e_prod` has 94).
- **Lab runtime tests:** 3.13.11, `--network none`: `test_q1e_prod` Ran 94, OK (`fix2/tests_lab_runtime.log`; this run
  covers the real `subprocess._fork_exec` alias).
- **`q1e2b_mutation_check.py`:** baseline green, **128/128 killed** (95 from earlier rounds, 33 new: H51-H62,
  B51-B71), live tree unchanged (`fix2/mutation.log`).
  - H44 first survived because the executable check shadowed the argv check. I added a `uname -a` case with the right
    executable, and it is killed.
  - H42 is killed only by a synthetic 4-argument `os.exec` event: real non-Popen events carry 3 arguments, so the
    event check is otherwise redundant with the length check.
- **`q1e2_mutation_check.py`:** 65/65 (`fix2/mutation_q1e2a_regression.log`).
- **Secret scan** (`fix2/secret_scan.json`, file names and counts only, value lengths not recorded): 16 values
  (literal, JSON and repr forms) over 564 files, which add `fix2/`, `review_q1e2b_fix1.md` and the `*FX4` stores to
  the fix-1 scope.
  - **0 hits:** the MySQL and MinIO passwords and every other conf secret.
  - **Hits only for:** the 1-character `api_key` placeholder, and the MinIO user (a common word).
  - **Where the MinIO user hits are:** document text in stores, prose and code. In the 8 `harness_conf.yaml` files
    there is no `minio` user line.

### Final state
- **Lab** (`fix2/final_state.txt`):
  - conf sha256 `fb1828b7…094c`, 0640 jo:jo, inode 44046078;
  - no `state.json`;
  - no q1e container, network, host process or listening port;
  - api, admin, ingestor and jina-egress running.
- **Production:** unchanged (proof after equals before).

### Not done / caveats
- **No `codex-code-reviewer` re-review of this round.**
- **Python level only.** The process guard does not see native code or the probes' own children (stated in L14).
- **Rebind covers module dicts.** A reference to the original `fork_exec` captured before install inside a closure or
  an object would not be rebound. None exists in the measured import path: the guard installs before any vendored
  import, and every admitted child went through the wrapper.
- **Leftover token.** A token left by a Popen that fails between its audit event and `fork_exec` can only be consumed
  by the same argv, cwd and env and the resolved program. The next process event clears it.
- **FX4 covers P2 only.** P4's production side was not re-run under the new guard; FX3 covers it with the fix-1 guard.
- **Planted probe link.** The `uname_planted` probe leaves its symlink in the harness container's `/tmp` tmpfs, which
  is discarded with `--rm`.

## Fix round 3 (2026-10-12, final cycle)

Review: `review_q1e2b_fix2.md` (F1-F7). Each finding was re-checked against the code first; all seven hold as stated
(F1, F3 and F4 were also confirmed by the main session). None was skipped. Evidence: `q1e2b/fix3/`. Nothing committed.

### Operator rulings applied
- **A (process guard).** F3 and F4 are closed in this cycle, and the guard work stops here. L14, the harness docstring
  and this report state that the guard is Python-level and best-effort against the unmodified vendored code. Any
  further route a later review finds is recorded as a limit, not fixed.
- **B (gate (a)).** The reviewer's tighter attribution, plus F1's type-strict comparison. P4 is still gated fully.
  Trade-off (recorded in compare's `rulings.a`): a shared id dropped by a score difference fails.

### Finding → change → test / mutant → evidence

| # | change | tests (test_q1e_prod) | mutants |
|---|---|---|---|
| F1 | `body_difference` compares lists with `strict_equal` (`json.dumps(sort_keys=True)`), so false/0, true/1 and 1/1.0 inside a list fall through to the element walk, which is type-strict | `GateAAttributionTests.test_a_type_change_inside_a_list_is_never_a_string_difference` (each pair inside `must`, next to a drawn id difference → `failed`) | B72 |
| F2 | `input_attribution`: `unique` = the multiset difference of the preceding (route, request, answer) per side. A pair is `downstream` only when (1) the body difference is in string values, (2) every value present on one side only (string lists: the members whose count differs, per list) occurs in the answers of that side's unique inputs, (3) none of them occurs in any of the other side's preceding answers, and (4) a pure reordering has unique inputs on both sides. The failing check is named in `reason`. `differing_values` adds `reordered` and the row adds `unique_inputs`. Given (3), check (2) is the same as "drawn from its own side's answers" (shared answers are on both sides), so no separate mutant can tell them apart; B73 pins (3), the re-anchored B68 pins (2) | `test_a_value_not_unique_to_its_sides_answers_fails` (reviewer probe 1: drawn from an equal answer; probe 2: values on both sides' answers; Codex's dropped shared id; a real-shaped body with reordered shared members stays `downstream`, counting only b/c), `test_a_reordering_needs_unique_answers_on_both_sides`; the existing downstream, equal-input, not-drawn and unpaired tests unchanged | B68 (re-anchored), B73, B74, B75; B67 re-anchored |
| F3 | Re-creating `_posixsubprocess` or `_imp` (`REIMPORT_REFUSED`) is refused in two places: the `import` audit event, and wrappers over `_imp.create_builtin` and `_imp.create_dynamic`. **Deviation from the brief's wording (audit event only):** the route survey (`fix3/f3_reimport_routes.txt`, 3.13.5 and 3.10) shows that `del sys.modules[...]` plus `importlib.import_module` (the reviewer's own probe) and `module_from_spec` raise **no** `import` event; only `__import__` does. All three create the builtin through `_imp.create_builtin`, so that is the choke point. A fresh `_imp` (via `module_from_spec`) carries the original `create_builtin`, so `_imp` is refused too. `importlib.reload` keeps the wrapper (survey r4). `install(addaudithook, mp_util, posixsubprocess, imp, popen)` takes `_imp` and `subprocess.Popen` explicitly, so the unit tests pass fakes and never wrap the test interpreter's own | `test_re_creating_posixsubprocess_or_imp_is_refused` (the audit event for both names; both create functions for both names and a non-string name; `_json` passes through); real child process: routes `reimport_import_module`, `reimport_dunder`, `reimport_spec`, `reimport_imp_spec` refused | H69-H74 |
| F4 | `FORK_EXEC_LAYOUT = {(3, 10): (21, 20), (3, 13): (23, 21)}`, read read-only from each runtime's `subprocess.py` (lab 3.13.11 lines 1921-1930: `preexec_fn` is argument 21 of 23, then `_USE_VFORK`; host 3.10: 21 arguments, `preexec_fn` last). The wrapper refuses another argument count, an unknown runtime (fail closed), any non-None `preexec_fn`, and any callable argument in any position. The signature carries no other callable (the rest are ints, bools, tuples, bytes and None). `subprocess.Popen._execute_child` (where the audit event is raised) is wrapped so that its `finally` clears the token: a Popen that fails after its audit event (the reviewer's bad `pass_fds`) leaves nothing for a later direct call | `test_fork_exec_refuses_a_preexec_fn_any_callable_and_another_layout` (callable and non-callable preexec_fn, a callable in another slot, short, long, keyword, unknown layout); `test_a_popen_failing_after_its_audit_event_leaves_no_token` (failing and returning `_execute_child`); real child process: routes `uname_preexec_fn` and `leftover_token` refused. Existing fake-module tests now pass full-layout argument tuples (`fe`) | H63-H68; H44 re-anchored |
| F5 | `phase_evidence` keys `guard` on `process_guard` in the start-up ready frame, which only the fix-2+ guard writes | `test_missing_aborted_or_stale_evidence_is_never_a_pass`: the FX3 shape (`processes` without `process_guard`) → `vacuous` | B76 |
| F6 | `cmd_compare` refuses an existing `compare.json` with or without `--out` | `OutputFileTests.test_compare_never_overwrites_its_output_with_or_without_out` | B77 |
| F7 | `write_json` uses `os.path.dirname(path) or "."` | `OutputFileTests.test_write_json_takes_a_bare_file_name` | B78 |
| routes | `probe_routes` and the driver's `PROBE_PROCESSES` add 6 routes: `uname_preexec_fn`, `leftover_token`, `reimport_import_module`, `reimport_dunder`, `reimport_spec`, `reimport_imp_spec` (15 in all). The direct calls use a full-layout tuple with the child's stdio on /dev/null (fd 1 is the protocol stream in `--probe-sockets` mode) and reap any child. The re-import probes restore `sys.modules` in a `finally` | the real child-process test now asserts its route set equals `PROBE_PROCESSES` (plus `system`, `execv`) | B79, H62 re-anchored, H74 |

### Stated limits of the process guard (L14, harness docstring)
It is enforced at the Python level only, and it is best-effort against the unmodified vendored code, not against code
written to evade it. Not seen:
- process creation by native code (ctypes, C extensions);
- the children of the two admitted probes (`/sbin/ldconfig` is a shell script);
- references to an original `fork_exec` or `create_builtin` taken before install, or reached through the guard object
  itself (gc, the wrapper's attributes);
- a spec object whose `name` changes between reads, or a `str` subclass with its own `__eq__`/`__hash__` (both need
  evasion code).

Audit hooks are not a sandbox. Under ruling A, anything further is recorded here, not fixed.

### Compare re-run (`fix3/compare/compare.json`, the dry run's stores, `--gate-c-vectors q1e2b/gate_c_vectors.json`)

| gate | result |
|---|---|
| (a) Qdrant, P2 | **4/4 downstream under the tighter rule** (not tuned). psy-q1 r0/r1: reordering only, 3 unique inputs per side; psy-q2 r0/r1: 2 lab-only and 1 production-only value, all from that side's unique answers and absent from the other side's. This matches the reviewer's read-only dry run |
| (a) Qdrant, P4 | 4/4 passed |
| (a) encode | 4/4 |
| (b) | 12/12 |
| (c) | 4/4 recorded_drift |
| (d) | 4/4; rerank transcripts 2/2 |

`p2_ok`, `p3_ok` and `p4_ok` are true.

### Real run (production read-only, no lab window: `fix3/prodrun/`)

Two offline checks ran first, in the lab image with `--network none` (`fix3/process_inventory_offline/`):
- the import inventory under the fix-3 guard: all 19 imports ok, `process.admitted` 4 (uname ×1, ldconfig ×3),
  0 refused. So start-up is unaffected by the `create_builtin`/`create_dynamic` wrappers, the import-event check and the
  `_execute_child` wrapper;
- `--probe-sockets`: 23/23 refused by the guard, `probe_ok` true.

| step | result |
|---|---|
| idle | `active 0` before the proof, the probes, P2 and the proof after (`prod_idle.jsonl`, `p2_fx5/prod_idle.jsonl`) |
| proof before | 6 tables (tenant_llm 101, document 11,229, knowledgebase 25, dialog 22, task 5,961, file 11,263); Qdrant 541,890 / 4,202 / 3,165 / 49,996; Redis rc 0, exists 1, string |
| probe-sockets | `ok`, rc 0. 8 socket refusals (2 per port), 15 process refusals, including `preexec_fn set`, the leftover-token direct call ("no admitted subprocess.Popen before it"), `import re-import of _posixsubprocess`, and `_imp.create re-creation of _posixsubprocess` / `of _imp` |
| P2 production side, label FX5 (`p2_fx5/`) | `ok`: 4/4 code 0, 10 chunks each; refusals none. `process.admitted` 4 (start-up only), `sql.admitted` 62, `read_only_checked` 1, storage get 42 / HTTP GET 43, usage 2 calls (site 313), ro forwarded 50 / canned 4 / refused 0; stdout secret hits 0, stderr scrubbed 0. Stores written: `PFX5`, `RFX5` `.r20261012t142057` (new) |
| proof after | `equal_to_before: true` |
| acceptance (`fix3/acceptance_fx5.json`, `--label FX5 --phases p2`) | **all 7 fields pass, `all_pass` true**. 54 `PFX5` entries checked, 0 forwarded writes; probes recomputed `ok`, no harness socket refusal; process refused 0 under `process_guard` |

Earlier runs under the current driver (for the record):
- `fix3/acceptance_fx4_current_driver.json`: FX4's probe set lacks the 6 new routes, so `socket_refusals_only_from_probes`
  is `vacuous`.
- `fix3/acceptance_fx3_current_driver.json`: FX3 has no `process_guard`, so `process_refusals_zero` is now `vacuous`
  too (F5).

Neither verdict changes: both `all_pass` were already false or are superseded by FX5.

### Tests, mutation, secret scan
- **Host:** `python3 -B -m unittest test_q1e_servers test_q1e_driver test_q1e_window test_q1e_prod`, Ran 218, OK
  (`fix3/tests_host.log`; `test_q1e_prod` 102).
- **Lab runtime** (3.13.11, `--network none`): `test_q1e_prod`, Ran 102, OK (`fix3/tests_lab_runtime.log`).
- **`q1e2b_mutation_check.py`:** baseline green, **148/148 killed** (20 new: H63-H74, B72-B79; B68 replaced; H44, H62
  and B67 re-anchored), live tree unchanged (`fix3/mutation.log`).
- **`q1e2_mutation_check.py`:** 65/65 (`fix3/mutation_q1e2a_regression.log`).
- **Secret scan** (`fix3/secret_scan.json`, file names and counts only, run on the final tree): 16 values over 640 files. The scope adds
  `fix3/`, `review_q1e2b_fix2.md` and the `*FX5` stores. 13 values have 0 hits. Hits remain only for:
  - the 1-character `api_key` placeholder;
  - the MinIO user, a common word. The new file names are two `PFX5` stores (document text), `fix2/final_state.txt` and
    `fix3/final_state.txt` (a container name), and the FX5 `harness_conf.yaml`, which is byte-identical to FX4's and has no MinIO user key (`minio`: bucket,
    host, prefix_path).

### Final state (`fix3/final_state.txt`)
- **Lab:**
  - conf sha256 `fb1828b7…094c`, 0640 jo:jo, inode 44046078;
  - no window `state.json`;
  - no q1e container, network, host process or listening port;
  - api, admin, ingestor and jina-egress running.
- **Production:** unchanged (proof after equals before).

### Not done / caveats
- **No `codex-code-reviewer` re-review of this round.**
- **FX5 covers P2 only**, as FX4 did. P4's production side was not re-run under the fix-3 guard.
- **The harness module docstring** (the `processes` paragraph) was reworded after the production run. The change is
  documentation only. The host suites, the lab-runtime suite, both mutation checks and the secret scan were re-run on
  the final tree; the logs in `fix3/` are from those re-runs.
- **`vision_sidecar/` is live-mounted into the lab ingestor.** Only `harness/` and the test files changed; the ingestor
  does not import them.
