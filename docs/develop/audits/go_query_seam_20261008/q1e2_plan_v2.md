# Gate Q1 — slice Q1-e2 plan v2: lab oracle window, production harness, driver (2026-10-12)

Replaces `q1e2_plan.md` (review `review_q1e2_plan.md`: REWORK, 20 findings, all verified; the main session re-checked
#3, #13 and #15 against the files). It builds on the reviewed design `q1e_plan_v2.md` + `_v2_1.md` + `_v2_2.md`
and the committed Q1-e1 servers (`4e5919108`). The "Q1-e2 driver contract (revised in fix round 3, amended in fix
round 4)" in `q1e1_implementation_report.md` is binding.

## Findings disposition
| # | disposition |
|---|---|
| 1, 4 | **One lab window for P1→P4** (Window). P3's lab side and P4 run inside it. |
| 2 | The `enter` smoke sets q1e-model `embed`/`rerank` to `pass` first, then the driver switches to P1's record configs. |
| 3 | L14 `up` probes the ingestor's reach from a stand-in container on the ingestor's exact networks; `down` probes the real ingestor. |
| 5 | Per-side rerank refs (Cases). |
| 6, 7, 8, 18, 20 | `enter`/`leave` rewritten: state file first, task quiescence, ingestor state restored exactly, absolute backup path, lab-wide digests (Window). |
| 9, 17 | `leave` removes the q1e services and both networks and asserts the topology; the lab proxy listens on 6333 and is declared in L14 (Window, L14). |
| 10 | P1 acceptance requires code 0 with chunks and the expected exchanges (Q1-e2a acceptance). |
| 11 | Reranker rows decided: provider `VLLM`; a pre-P1 check against production row 98 (Window). The ref format is fixed by `route/models.go:451-461`. |
| 12, 19 | Harness conf built from production's `service_conf.yaml` (read-only), hosts/ports rewritten and listed as adapters (Harness). |
| 13 | Production credentials go on the harness's stdin, never to a file (Harness). |
| 14 | One shared store root and run-suffixed store ids (Stores). |
| 15 | `q1e_prod_ro.sh` moves into Q1-e2a; both shared runtimes named; production idle = the labdata predicate (Production idle). |
| 16 | The rerank determinism probe has its own path and store (Q1-e2b). |

## Facts (read-only, 2026-10-12)
| Fact | Evidence |
|---|---|
| Production publishes on the host: MySQL 3306, MinIO 9000, Qdrant 6333, Redis 6379, jina runtime 8081→8080, reranker 8002→8000. The lab publishes nothing. | `docker ps` |
| Lab conf `/home/jo/rf/config_go/service_conf.go-lab.yaml`: `qdrant.host qdrant-go`, `http_port 6333`, `timeout 60`; `fork_sidecar.query.endpoints ["model-egress:18080"]`. Both the gateway (`cmd/fork_retrieval.go:75`) and the doc engine (`internal/engine/global.go:72`) read `qdrant.host`; neither sends Qdrant traffic at start-up (reviewer). | the files |
| Lab model rows: one `tenant_model_instance` `default` (provider HuggingFace), `extra.base_url http://model-egress:18080`; embedding and vision models on it. No reranker. The Go shell (`route.go:781-802`) and the worker (`canonical_query.py:271-282`) check embedding, vision and rerank `api_base` against `query.endpoints`; the served `llm_factory` is the provider name (`models.go:188, 371`). | labdata report §3; reviewer |
| Imported datasets belong to tenant `18ae692a…`; lab identity `tcm-copy@lab.invalid`, API token under `config_go/secrets/identity/` (0600); lab API callers use `--network container:ragflow-go-app-api-1` (`sv_lab_api.py`). | ledger 2026-10-11 |
| Production `task` has no status column (`db_models.py:1442-1469`). | vendored models |
| Lab DB backups live in `/mnt/backup/ragflow-go-lab/db-backups/`. Store and case ids match `^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$`. | `ls`; `q1e_common.py:74-75` |
| `/lab-python` resolves under `/root` and needs uid 0 (`.runtime/vision/python` is mode 770). | `ls -ld` |

## Shared runtimes and production idle
P1 uses production's `jina-hf-runtime` (through `q1e-embed-egress`) and `jina-reranker-m0` (through
`q1e-rerank-egress`); P2 uses `jina-reranker-m0` (through `q1e-model-host`, record-on-miss). Both are production's
shared GPU services. Every run starts only when production is idle by the labdata predicate (`selectActiveTasks`:
`SELECT COUNT(*) FROM task t JOIN document d ON d.id = t.doc_id WHERE d.kb_id IN (<the three datasets>) AND
t.progress >= 0 AND t.progress < 1 AND t.update_time > <now − 24 h>` = 0), checked again before each phase.
Concurrency 1.

`vision_sidecar/harness/q1e_prod_ro.sh` (copied from the SV helper; rejects `;`, `for update`, `for share`, `lock in
share mode`; READ ONLY session; `timeout` on every call) is part of **Q1-e2a**, because Q1-e2a already reads
production MySQL (the idle check, the gold-set questions, the dialog settings, row 98).

## Stores
One store root for all four servers: `/home/jo/rf/ragflow_go/.runtime/q1e/stores` (git-ignored, uid 1000, the root
Q1-e1 uses), bind-mounted into `q1e-model` and `q1e-lab-proxy` and used by the host processes `ro` and
`q1e-model-host`. Store ids carry the run id, `<store>.<run>` (for example `L.r1`, `M.r1`, `P.r1`, `R.r1`,
`XL.r1`, `XP.r1`, `D.r1`), so a later run never collides with a store that is never overwritten.

## Window (Q1-e2a): `vision_sidecar/harness/q1e_lab_window.sh enter|leave|status`
A host script; every docker and mysql call runs under `timeout N`. Its state lives in
`/home/jo/rf/ragflow-go-lab/q1e-window/state.json` (0600), written before the first change.

**`enter`**
1. Refuse if `state.json` exists. Write it: the run id, the original conf sha256, the ingestor's and api's running
   state, the image ids, and an empty step log. Every later step appends to the log before acting.
2. Production idle (above) and lab quiescence: no lab `ingestion_task` in CREATED, QUEUED or RUNNING (the status
   values measured from `internal/entity` and recorded).
3. Stop the ingestor if it runs, then check quiescence again.
4. Lab DB dump to `/mnt/backup/ragflow-go-lab/db-backups/ragflow_go-pre-q1e-<run>.sql` (0600). Lab-wide digest
   `D_before`: V4 digests (`COUNT(*)`, `BIT_XOR(CRC32(JSON_ARRAY(...)))`) of every lab table, plus lab Qdrant collection
   point counts.
5. Copy the conf to `service_conf.go-lab.yaml.bak-<run>-q1e`, then write the oracle-window conf: `qdrant.host
   q1e-lab-proxy` (port unchanged, 6333); `query.endpoints` += `q1e-model:18101`, `q1e-model:18102`.
6. Lab DB changes, each before-row saved to `q1e-window/journal.json`:
   - the `default` instance's `extra.base_url` → `http://q1e-model:18101`;
   - a reranker for the tenant: provider `VLLM`, one instance with `extra.base_url http://q1e-model:18102` and an
     empty `api_key`, one `tenant_model` for `jinaai/jina-reranker-m0` (model type rerank). The implementer derives
     the row shapes from the lab's model resolution (`route/models.go`) and records the ids.
   - **Pre-P1 check:** the lab reranker's served config (`llm_factory`, model name, runtime model name) equals the
     fork config built from production `tenant_llm` row 98 (`q1e_prod_ro.sh`). Any difference stops `enter`.
7. Start the `q1e` profile: `q1e-model`, both forwarders, and `q1e-lab-proxy` (all classes `off`).
8. Recreate `api admin` with `compose.go-app.q1e.yml`.
9. L14 probes `up`: from the real api (reaches `q1e-model`, `q1e-lab-proxy:6333`; production hosts and the internet
   blocked); from `q1e-model` (only the two forwarders); from `q1e-lab-proxy` (only `qdrant-go:6333`); and from a
   **stand-in container** for the ingestor and its index sidecar, on exactly the ingestor's networks (`lab`,
   `model-egress`, `chat-stub`), which must not reach `q1e-model`, the forwarders or `q1e-lab-proxy` except as the
   ingestor would (`qdrant-go-private` peers stay reachable, as declared). Every probe exits 0.
10. Smoke: q1e-model `embed`/`rerank` and q1e-lab-proxy `qdrant` set to `pass`; one Psychology retrieval through
    the lab API answers code 0 with chunks. Then all three are set back to `off`.

**`leave`** (driven by `state.json`; safe to re-run; each step skipped once logged done)
1. Stop and remove the q1e services (`docker compose … --profile q1e rm -sf`, the lab proxy included), then
   `docker network rm ragflow-go-lab_q1e ragflow-go-lab_q1e-egress`.
2. Restore the DB from the journal (before-rows written back; the added reranker rows deleted).
3. Restore the conf from `.bak-<run>-q1e`; check its sha256 equals `state.json`'s original.
4. Recreate `api admin` without the override.
5. Start the ingestor only if `state.json` says it ran.
6. Topology assertion: no container on either q1e network, both networks gone, the api on its default networks.
   L14 probes `down` from the real ingestor (if running; otherwise the stand-in) and the real api. Every probe exits 0.
7. Lab-wide digest `D_after` equals `D_before` (tables and Qdrant counts). Lab smoke on all three datasets, as
   after the import.
8. Remove `state.json` only when every step succeeded.

**`status`** prints `state.json` and the live topology.

**L14 and the rebase prompt**: the amendment adds `q1e-lab-proxy` (on `qdrant-go-private` only, listens on 6333,
upstream `qdrant-go:6333`, oracle window only), the stand-in probe, and the network removal at `leave`. The
compose lifecycle comment lists it.

## Cases (dry run, both slices)
Psychology only, 2 questions from production's gold set for that dataset (read-only SELECT; if none exist, two
chunk headings by a fixed recorded rule), each with rerank off and on: 4 cases. Page 1, page size 10, highlight
off, other parameters from one production `dialog` whose `kb_ids` is Psychology (v2/v2.1/v2.2 mapping rows,
overrides labelled). Each case has two payloads: the lab payload with the lab reranker's provider-instance ref, and
the production payload with legacy ref 98 (v2's mapping row). Everything else is byte-equal.

## Driver: `vision_sidecar/harness/q1e_driver.py`
A host process, standard library only. It applies contract rules 1-7 to every server and every case: failures
fail the case; counter deltas between `E_k` and `B_{k+1}` fail the run; one sequential closer; a 310 s control
timeout; `end` is never re-sent. Lab API calls go through a helper container (lab image, `--network
container:ragflow-go-app-api-1`, read-only, `--cap-drop ALL`, token on stdin, never printed). Per case, the run
directory holds the API response, every `end` summary and the counter snapshots.

- **Q1-e2a:** `cases`, `p1`. In P1, q1e-lab-proxy `qdrant` is `record` → `L.<run>`, and q1e-model `embed`/`rerank`
  is `record` → `M.<run>`.
- **Q1-e2b:** `p2`, `p3`, `p4`, `probe-rerank`, `compare`.

## Production harness (Q1-e2b): `vision_sidecar/harness/q1e_prod_retrieval.py`
The vendored `POST /api/v1/retrieval` runs through the Quart test client in the lab image with `--network host`,
`/lab-python`, `--user 0:1000`, `--read-only`, `--cap-drop ALL` and `no-new-privileges`. The process is long-lived:
the first stdin line carries the credentials, then one JSON line per request in and one out. Each adapter is listed
in the report with its call sites, a vendored-source assertion and a negative test.
- **Conf:** built from production's `/ragflow/conf/service_conf.yaml` (read-only `docker exec ragflow_test cat`,
  secrets dropped). Only hosts and ports are rewritten: MySQL → `127.0.0.1:3306`, MinIO → `127.0.0.1:9000`, Qdrant →
  the `ro` proxy. Every other key is kept (qdrant `timeout`, `sparse_model`, `sparse_vocab_size`,
  `text_index_tokenizer`, …), and the diff is recorded. The production server's environment variable names the
  vendored code reads are measured (names only) and mirrored or recorded as absent.
- **Credentials:** the driver pipes `docker exec rf-mysql-1 printenv MYSQL_ROOT_PASSWORD` and the MinIO pair into
  the harness's first stdin line. They are never written to disk or logged.
- **Auth:** the `g.user` fixture is the production tenant owner, read by SELECT.
- **`guarded_connect`** allows only `127.0.0.1:{ro, 3306, 9000, q1e-model-host embed, q1e-model-host rerank}`. Named
  denials (6379, 6333, 8081, 8002) are counted.
- **MySQL:** pymysql `init_command='SET SESSION TRANSACTION READ ONLY'`, and `SELECT @@session.transaction_read_only`
  = 1 checked on every new connection. The statement guard admits a single `SELECT` with no `;`, no locking clause
  and no `GET_LOCK`. Its refused counter must be 0.
- **Other stores:** `InertRedis` is installed before `import api.apps`. Langfuse `filter_by_tenant` → None. The
  MinIO wrapper allows `get`/`obj_exist` only and logs every call.
- **Usage:** `increase_usage_by_id` is a recording no-op (`llm_service.py:313, 332` on this path; the others pinned as
  not reached).
- **Models:** `api_base` → `q1e-model-host`, the only model-config rewrite.

`ro` and `q1e-model-host` run as host processes on 127.0.0.1 (v2.2 R1), started and stopped by the driver.

## Phases and the full dry run (Q1-e2b)
1. Production proof `before` (`q1e_prod_proof.sh`: V4 digests of `tenant_llm`, `document`, `knowledgebase`,
   `dialog`, `task`, `file` via `q1e_prod_ro.sh`; production Qdrant counts, text and the three vision; Redis
   secret-key existence by a read command). The negative socket probes run here, one per named denial.
2. Lab `enter`.
3. **P1** (Q1-e2a's command).
4. **P2:** the harness, `ro` `record` → `P.<run>` (start-up requests in `begin(startup)`). `q1e-model-host` serves
   embed/visual `replay` from `M.<run>` and rerank `record-on-miss` against `127.0.0.1:8002` → `R.<run>`.
5. **P3** (gates (b)/(c), v2.1 N4 extraction, `exact=true`). Lab side: from a helper on `qdrant-go-private` through
   q1e-lab-proxy in `record` → `XL.<run>`. This deviates from v2's "straight to qdrant-go": the proxy forwards the
   bytes unchanged and records them. Production side: through `ro` `record` → `XP.<run>`.
6. **P4:** both sides `replay` from `L.<run>`/`M.<run>`, per v2.1 "P4 replay" (lab proxy windows and `ro` windows
   per case).
7. **`probe-rerank`:** each of two recorded rerank requests goes twice through `q1e-model-host` in `record` →
   `D.<run>` (upstream 8002); the answers are compared.
8. Lab `leave`.
9. Production proof `after`, equal to `before`. Production activity outside the harness aborts and is reported.
10. `compare`: gates (a)-(d), drift, the deviation table, and V3 flags per contract rule 7 (with the F2
    subtraction).

## Acceptance
**Q1-e2a**
- Unit tests for the driver's contract checks against a stub server, mutation-checked: a failure fails the case, a
  counter delta fails the run, `end_busy` is never retried, and a control timeout fails the run.
- `enter` crash-safety tests in a dry mode, or a recorded manual walk: a second `enter` refuses; `leave` after each
  failed step restores.
- A real `enter` → P1 on the 4 cases → `leave`:
  - every case answers code 0 with chunks;
  - `L.<run>/<k>` holds the case's `points/query` exchanges;
  - `M.<run>/<k>` holds the embedding exchange, plus rerank exchanges on the rerank-on cases;
  - `failures == []` and no counter deltas;
  - L14 `up` and `down` probes all exit 0;
  - `D_after == D_before`, the conf sha256 is restored, and the post-`leave` smoke is OK.

**Q1-e2b**
- Adapter negative tests, mutation-checked.
- The full dry run with a clean proof set: 0 forwarded writes, 0 refused statements, storage GET/HEAD only, socket
  refusals only from the probes, and the before/after digests and counts equal.
- Every case has a gate outcome or a recorded reason. A dry-run section goes in the Q1-e2b report.

## Order
Q1-e2a first; it is reviewed and committed, then Q1-e2b follows the same way. Each slice gets an Opus implementer on
disjoint files, with the CodeGraph/Serena rule in its brief, a `codex-code-reviewer` review with every finding
verified, and the session gate.

## Open items the implementer measures and records
- The lab `ingestion_task` status values for "not finished".
- The exact reranker row shapes the lab resolver accepts.
- The production gold-set source and the two Psychology questions.
- The production environment variable names the vendored retrieval path reads.
