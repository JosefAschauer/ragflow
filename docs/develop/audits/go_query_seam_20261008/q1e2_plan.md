# Gate Q1 — slice Q1-e2 plan: lab oracle window, production harness, driver (2026-10-12)

Builds on `q1e_plan_v2.md` + `q1e_plan_v2_1.md` + `q1e_plan_v2_2.md` (the reviewed design; not reopened here) and on
the committed Q1-e1 servers (`4e5919108`; `q1e1_implementation_report.md`, its "Q1-e2 driver contract (revised in
fix round 3, amended in fix round 4)" is binding). This plan fixes the concrete pieces, their order, and what each
slice must show. Where it says "measure", the implementer measures and records; nothing here is a guess presented
as fact.

## Facts measured for this plan (2026-10-12, read-only)
| Fact | Evidence |
|---|---|
| Production publishes on the host: MySQL `0.0.0.0:3306`, MinIO `9000`, Qdrant `6333`, Redis `6379`, jina runtime `8081→8080`, reranker `8002→8000`. The lab publishes nothing. | `docker ps` ports |
| The lab conf is `/home/jo/rf/config_go/service_conf.go-lab.yaml`: `qdrant.host: qdrant-go`, `http_port 6333`, `timeout 60`; `fork_sidecar.query.endpoints: ["model-egress:18080"]`. Backups follow the `.bak-<date>` pattern. | the file (secrets not read into this plan) |
| The lab's imported model rows: one `tenant_model_instance` `default` (provider HuggingFace) with `extra.base_url = http://model-egress:18080`; the `tenant_model` rows the dataset refs use sit on it. No reranker instance exists in the lab. | `labdata_implementation_report.md` §3 (rows 75-77) |
| The imported datasets belong to production's tenant `18ae692a…`; the lab identity for it is `tcm-copy@lab.invalid` with an API token under `config_go/secrets/identity/` (0600). Lab API callers run in a container with `--network container:ragflow-go-app-api-1` (API at `127.0.0.1:9380`), as `sv_lab_api.py` does. | ledger checkpoint 2026-10-11; `sv_lab_api.py` header |
| Production credentials precedent: `printenv` from `rf-mysql-1`/`rf-minio-1` straight into a 0600 file, deleted after the run; `root@'%'` reaches the published `127.0.0.1:3306`. | `labdata_implementation_report.md` (export section) |
| The goldens generator loads the vendored app offline in the lab image (`--volumes-from ragflow-go-app-ingestor-1`, `/lab-python`), with the auth fixture, `InertRedis`, the storage fake and the Langfuse stub. | `gen_retrieval_goldens.py` header and adapter block |

## Slices
Two slices, each reviewed (`codex-code-reviewer`, gpt-6.1-sol) and committed separately. Q1-e2a never touches
production except the read-only reranker port through `q1e-model` (approved under Q3). Q1-e2b is the only slice
that reads production MySQL, MinIO and Qdrant.

### Q1-e2a — lab oracle window and P1 record
Components:
1. **`q1e-lab-proxy`** service (compose profile `q1e`, `docker/compose.go-egress.yml` or a new
   `docker/compose.go-q1e.yml`; implementer picks one and records why): the Q1-e1 `q1e_qdrant_proxy.py` in the lab
   image as uid 1000 on `/usr/bin/python3`, joined to `ragflow-go-lab_qdrant-go-private` only, upstream
   `qdrant-go:6333`, store root a host directory (git-ignored, under `/home/jo/rf/ragflow-go-lab/q1e-stores/` or the
   implementer's measured choice on the SSD), initial mode `off` for every class. Control is reached with
   `docker exec … ctl`.
2. **`vision_sidecar/harness/q1e_lab_window.sh enter|leave|status`** (host script; every docker/mysql call under
   `timeout N`):
   - `enter` refuses unless lab `ingestion_task` RUNNING = 0 and production `task` has no RUNNING row
     (`q1e_prod_ro.sh`). It then: dumps the lab DB (`db-backups/ragflow_go-pre-q1e-<ts>.sql`); copies the conf to
     `.bak-<ts>-q1e`; stops the ingestor; starts the `q1e` profile (q1e-model, both forwarders, q1e-lab-proxy);
     writes the oracle-window conf (`qdrant.host: q1e-lab-proxy`; `query.endpoints` += `q1e-model:18101`,
     `q1e-model:18102`); writes the lab DB changes (below) with each before-row saved to a journal file; recreates
     `api admin` with `compose.go-app.q1e.yml`; runs `l14_probes.sh up` from the real api (the probe owed by Q1-e1:
     api reaches q1e-model; api/admin reachable from q1e-model is declared in L14; the ingestor is stopped and is
     probed again at `leave`); runs one smoke retrieval through the proxy in `pass`.
   - **Lab DB changes:** the `default` instance's `extra.base_url` → `http://q1e-model:18101`; a reranker for the
     tenant reachable at `http://q1e-model:18102`, in the provider/instance/model shape the lab's model resolution
     accepts for production's `jinaai/jina-reranker-m0___VLLM` (factory, model name and `api_key` empty measured
     from production's `tenant_llm` row 98 and the lab resolver `route/models.go`; `needs_key` false). The new row ids
     are recorded; the ref used by the driver is the lab provider-instance ref.
   - `leave` restores in reverse: the journal's before-rows (and deletes the added reranker rows), the conf from
     `.bak-<ts>-q1e`, recreates `api admin` without the override, starts the ingestor, stops the `q1e` profile, runs
     `l14_probes.sh down` and the lab smoke (all three datasets, as after the import). It verifies the restored rows
     and conf equal the backups (row digest, sha256).
   - Idempotence and failure: `status` prints the window state; `enter` refuses if a window journal exists; `leave`
     is safe to re-run.
3. **`vision_sidecar/harness/q1e_driver.py`** (host process; standard library), first part:
   - `cases <out.json>`: builds the case list (below) for the dry run.
   - `p1 <cases.json> <run dir>`: for each case k, `begin(k)` on q1e-lab-proxy (`qdrant`: `record`, write `L`) and on
     q1e-model (`embed`/`rerank`: `record`, write `M`), one lab API call (`POST /api/v1/retrieval` from a
     `--network container:ragflow-go-app-api-1` helper with the API token from stdin), then `end(k)`, applying the
     driver contract rules 1-6 (failures, counter deltas between `E_k` and `B_{k+1}`, one sequential closer, the
     310 s control timeout, never re-sending `end`). The startup window `begin(startup)` brackets nothing for the lab
     (the api is already up) and is omitted there. Per case it writes the API response, both `end` summaries and the
     counter snapshots to the run dir.
   - The helper container for lab API calls: the lab image with `--network container:ragflow-go-app-api-1`,
     read-only, `--cap-drop ALL`, the token on stdin, never printed.
4. **Dry-run cases (Q1-e2a and Q1-e2b):** Psychology only, 2 questions (production's gold-set questions for the
   Psychology dataset by read-only SELECT; if none, two chunk headings by a fixed recorded rule), each with rerank off
   and rerank on (the lab ref above), page 1, page size 10, highlight off; other parameters from one production
   `dialog` whose `kb_ids` is Psychology (v2/v2.1/v2.2 mapping rows, overrides labelled). 4 cases.

Acceptance (Q1-e2a):
- unit tests for the driver's contract checks (rules 1, 2 and 4 against a stub server: failures fail the case, a
  counter delta fails the run, 409 `end_busy` is never retried, a control timeout fails the run), mutation-checked
  like Q1-e1 (`q1e_mutation_check.py` gains the driver's mutants or a sibling checker; implementer's choice, recorded);
- `enter` → P1 on the 4 cases → `leave`, with logs: every case's `failures == []`, no counter deltas, stores `L/<k>`
  and `M/<k>` written; L14 probes up (from the real api) and down with 0 unexpected; the post-`leave` smoke equal in
  shape to the post-import smoke; restored rows and conf proven equal to the backups;
- the lab DB dump and the journal kept under `db-backups/` (not in git).

### Q1-e2b — production harness, P2-P4, comparison, full dry run
Components:
1. **`vision_sidecar/harness/q1e_prod_retrieval.py`**: the vendored route `POST /api/v1/retrieval` through the Quart
   test client, in the lab image with `--network host`, `/lab-python`, `--read-only`, `--cap-drop ALL`,
   `no-new-privileges`. A long-lived process speaking one JSON line per request on stdin/stdout, so the driver can
   bracket each request with windows. Adapters, each listed in the report with its call sites and pinned by a
   vendored-source assertion and a negative test (v2 "Production harness", v2.1 "Production safety proof", v2.2 R1):
   - auth: `g.user` fixture = production tenant owner (read by SELECT), as the goldens do;
   - `guarded_connect` allowlist: `127.0.0.1:{ro proxy, 3306, 9000, q1e-model-host embed, q1e-model-host rerank}`;
     named denials 6379, 6333, 8081, 8002 with counters;
   - MySQL: pymysql `init_command='SET SESSION TRANSACTION READ ONLY'` in the connect params, a check that
     `SELECT @@session.transaction_read_only` = 1 on every new connection, and the statement guard (single `SELECT`,
     no `;`, no locking clauses, no `GET_LOCK`); refused counter must be 0;
   - Redis `InertRedis` before `import api.apps`; Langfuse `filter_by_tenant` → None;
   - storage wrapper over production MinIO: `get`/`obj_exist` only, every call logged;
   - usage: `TenantLLMService.increase_usage_by_id` → a recording no-op (call sites `llm_service.py:313, 332`
     on this path; the others pinned as not reached);
   - Qdrant settings → the `ro` proxy; model `api_base` → `q1e-model-host` (the only model-config rewrite);
   - credentials: production MySQL/MinIO from a 0600 file written by `printenv` (labdata precedent), mounted
     read-only, deleted after the run; never logged.
2. **`ro` proxy and `q1e-model-host`** as host processes on 127.0.0.1 (Q1-e1 programs; v2.2 R1), started and stopped
   by the driver; `q1e-model-host` serves embed/visual encode in `replay` from M and rerank in `record-on-miss`
   against `127.0.0.1:8002` (store R).
3. **`q1e_prod_proof.sh before|after`**: V4 digests via `q1e_prod_ro.sh` (copied from the SV helper and extended per
   v2.1 N6/N12), production Qdrant counts (text + three vision), Redis secret-key existence (read command under
   `timeout`). `after` must equal `before`, except production activity outside the harness, which aborts the run.
4. **Driver, second part:** `p2` (harness in `begin(startup)` then per case, `ro` `record` P, model-host as above),
   `p3` (gate (b)/(c) bodies from the recorded L/P bodies per v2.1 N4, `exact=true`, sent on the lab side to
   `qdrant-go` through q1e-lab-proxy in `record` (store X_lab; the proxy is the only lab path to `qdrant-go`, reached
   from a helper on `qdrant-go-private`) and on the production side through `ro` in `record` (store X_prod)), `p4` (both sides `replay` from `L/<k>`
   and `M/<k>`, per v2.1 "P4 replay"), the rerank determinism probe, and `compare` (gates (a)-(d), drift, deviation
   table, V3 flags per contract rule 7 including the F2 subtraction).
5. **Full dry run:** `enter` → P1 → `leave` → proof `before` → P2 → P3 → `enter` (proxy only, or a window variant the
   implementer justifies) → P4 → `leave` → proof `after`, with the negative socket probes (one per named denial) and
   the full proof set. Result: a dry-run report section with the gate outcomes on 4 cases. Q1-e3 runs the matrix.

Acceptance (Q1-e2b): adapter negative tests and mutation check; the dry run's proof set clean (0 forwarded writes,
0 refused statements, storage GET/HEAD only, socket refusals only the probes, digests and counts unchanged); every
case has a gate outcome or a recorded reason.

## Order and gates
Q1-e2a first (lab only), committed after review; then Q1-e2b. Each slice: an Opus implementer on disjoint files,
CodeGraph/Serena rule in the brief, `codex-code-reviewer` review, findings verified, the session gate (three
fix-verify cycles per issue). The vision runtime and the reranker are production's shared GPU: runs only with
production idle, concurrency 1.

## Open items the implementer measures and records (not decided here)
- Where the lab proxy's store root lives (SSD path, ownership uid 1000).
- The exact lab provider/instance/model rows for the reranker that the lab resolver accepts (and the route's ref
  format for `rerank_id`).
- Whether P4 needs the full `enter` (DB and model changes) or only the proxy and conf; the minimal correct window.
- The production gold-set source table and the two Psychology questions.
