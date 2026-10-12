# Gate Q1 — slice Q1-e2 plan v2.1: fixes from review round 2 (2026-10-12)

Applies on top of `q1e2_plan_v2.md`. Review: `review_q1e2_plan_v2.md` (REWORK; prior findings: 11 resolved, 9 partial;
new N1–N13). Each item below replaces the v2 text it names. The main session re-checked N3
(`internal/common/constants.go:32-43`), N4 (`q1e_model_server.py:35-39`) and N12 against the sources.

## Facts added (read-only, 2026-10-12)
- Production's `qdrant` conf block has no `api_key`. Its values: `http_port 6333`, `grpc_port 6334`,
  `https false`, `prefer_grpc false`, `timeout 10`, `sparse_model 'token'`, `sparse_vocab_size 4294967296`,
  `text_index_tokenizer 'multilingual'`. The client uses REST, so `ro` (REST) sees every call, and no Qdrant
  credential is needed (N12). Read with `docker exec ragflow_test sed` on `/ragflow/conf/service_conf.yaml`, keys and
  these non-secret values only.
- Lab task statuses still in flight: `common.ActiveTaskStatuses` = CREATED, SCHEDULED, RUNNING, STOPPING
  (`internal/common/constants.go:32-43`) (N3).
- Model-server classes: `embedding`, `visual`, `rerank`. The embed listener routes `/embed` → embedding and
  `/pooling` → visual (`q1e_model_server.py:35-39`) (N4). Psychology has a vision collection (3,165 points;
  `q1e_plan_v2.md` Facts).

## Window (replaces v2 "Window", where named)

### `enter` preconditions (N10, N3, N8)
- api and admin are running.
- No lab `ingestion_task` has a status in `ActiveTaskStatuses`, and no status value is outside the known set (any
  unknown value refuses). This is checked before stopping the ingestor and again after.
- Production is idle, using the production-wide predicate (Shared runtimes below).

### State file and journal (N9)
`state.json` holds an ordered step log. Each entry is `{step, started, done}`, written and fsynced before the step
acts.

`leave` undoes, in reverse order, exactly the steps whose `started` is set; every other step is skipped. So a
`leave` after an early refusal (for example, production busy at the idle check) only removes `state.json`.

DB changes:
- The ids of the reranker rows to insert are chosen up front (new UUIDs).
- Each before-row, and each planned insert id, is journaled and fsynced before its write.
- Undo deletes the rows by those ids and writes the before-rows back.

### Conf writes (N11)
The window conf and the restore are written in place (truncate and write, keeping the same inode). Mode 0640 and
owner jo:jo are asserted, along with the sha256.

### Reranker rows and the pre-P1 check (N5)
- The lab `tenant_model` is stored with row 98's exact `llm_name`, `jinaai/jina-reranker-m0___VLLM`.
- The ref is `jinaai/jina-reranker-m0___VLLM@<instance>@VLLM`.
- The rows belong to the dataset tenant `18ae692a…`, since rerank resolves against `kb.TenantID` (`route.go:530`).
- The check compares `llm_factory`, `llm_name`, `runtime_model_name`, `max_tokens` and `needs_key` (false) between
  the lab's served config and the fork config built from row 98.

### `q1e-lab-proxy` service (N7)
A new service block in `docker/compose.go-egress.yml`, profile `q1e`, with q1e-model's hardening:
- `read_only`, `cap_drop ALL`, `no-new-privileges`, uid `1000:1000` on `/usr/bin/python3`;
- external network `ragflow-go-lab_qdrant-go-private` only;
- the store root bind-mounted at `/stores`;
- command `q1e_qdrant_proxy.py --listen 0.0.0.0:6333 --upstream http://qdrant-go:6333 --control 127.0.0.1:<port>
  --root /stores`, all classes `off` at start.

The implementer records the control port and the exact flags from `q1e_qdrant_proxy.py`. The lifecycle comment and
L14 list the service.

### Smoke (N4)
q1e-model `embedding`, `visual` and `rerank`, and q1e-lab-proxy `qdrant`, are set to `pass`. One Psychology
retrieval must answer code 0 with chunks, and the counters must show:
- q1e-model forwarded ≥ 1 `embedding` and ≥ 1 `visual` exchange;
- q1e-lab-proxy forwarded ≥ 1 `points/query`;
- zero refusals, failures and upstream errors on both.

A code 0 answer alone is not accepted, because the fork can swallow a backend error.

### L14 probes `up` (N6, N13)
Each probe lists its targets in exact `--expect`/`--block` lists (the implementer writes them out in the script and
in L14):
- **api:** expect `q1e-model:18101`, `q1e-model:18102` and `q1e-lab-proxy:6333`; block production hosts and the
  internet.
- **q1e-model:** expect the two forwarders, plus api `:9380` and admin `:9381` (declared in L14; `l14_probes.sh`
  already expects them); block `model-egress`, the lab stores, production hosts and the internet.
- **q1e-lab-proxy:** its `qdrant-go-private` peers are reachable as declared (qdrant-go, mysql-go, kvrocks, minio,
  nats). Block production hosts, the q1e networks' peers and the internet. The admit rule is its functional limit,
  asserted by the Q1-e1 tests.
- **stand-in ingestor** (on the ingestor's networks): `q1e-lab-proxy:6333` is reachable, because it sits on `lab`;
  this is declared in L14 and the ingestor is stopped during the window. Block `q1e-model` and both forwarders.
- The P3 lab helper runs with `--network container:ragflow-go-app-api-1`, so no new container joins
  `qdrant-go-private` (N13).

### `leave` order (N1, N2)
1. Restore the DB from the journal.
2. Restore the conf (in place).
3. Recreate `api admin` without the override.
4. Run `docker compose -p ragflow-go-egress -f docker/compose.go-egress.yml --profile q1e rm -sf q1e-model
   q1e-embed-egress q1e-rerank-egress q1e-lab-proxy`, naming those services explicitly.
5. Run `docker network rm ragflow-go-lab_q1e ragflow-go-lab_q1e-egress`.
6. Start the ingestor if it ran before.
7. Topology assertion:
   - both networks are gone and no q1e container exists;
   - `jina-egress` is running;
   - api and admin are on their default networks.
8. L14 probes `down`: from the real ingestor, or the stand-in if the ingestor was not running, and from the real
   api. Both block the former `q1e-lab-proxy` and `q1e-model` IPs, which are recorded in `state.json`.
9. `D_after == D_before`, then the lab smoke on all three datasets.
10. Remove `state.json`.

### What D does not cover (acceptance note)
`D` covers every lab table and the lab Qdrant counts, but not Qdrant payloads or MinIO objects:
- For Qdrant, the api's traffic in the window goes through q1e-lab-proxy, which admits reads only and answers the
  index call canned (Q1-e1). The proxy's refused and forwarded counts per route are part of the proof.
- For MinIO, the retrieval route only reads, and the fork worker gets no storage writer. The implementer cites the
  route's storage calls in the report, or adds a MinIO object-count digest of the lab bucket to D.

## Shared runtimes and production idle (replaces v2's predicate) (N8)
**Production-wide, no dataset filter**, read with `q1e_prod_ro.sh`. These must all be 0:
- `SELECT COUNT(*) FROM task WHERE progress >= 0 AND progress < 1 AND update_time > <now_ms − 3,600,000>`
  (1 h window in ms, as labdata uses);
- the same predicate for dataset-level tasks (`doc_id` values such as `graph_raptor_x`; `statements.go:35-38`). It
  is folded into the query above, because that query does not join `document`.

The check runs and is recorded before every phase (proof `before`, `enter`, P1, P2, P3, P4, probe-rerank).

Interactive production queries (chat or retrieval traffic on the shared runtimes) cannot be observed from the
database. That limit is recorded in the report. The comparison's model calls are few, sequential and short.

## Driver (amends v2 "Driver")
- P1: q1e-model `embedding`, `visual` and `rerank` record into `M.<run>`.
- P2 and P4: `embedding` and `visual` replay from `M.<run>`.
- After the last case of each phase, the driver performs contract rule 2's settle read, and reads the late lists
  (rule 6) of every server, before any server is stopped or the window is left.

## Acceptance (amends v2)
### Q1-e2a
- `M.<run>/<k>` holds the `/pooling` (visual) exchange and the `/embed` exchange, plus the rerank exchanges on the
  rerank-on cases. `L.<run>/<k>` holds the `points/query` exchanges.
- The crash-safety tests, or the recorded manual walk, cover these cases:
  - `leave` after an early `enter` refusal;
  - the `leave` order (the network removed only after the api is detached);
  - `jina-egress` still running after `leave`;
  - each of the four active statuses refusing `enter`;
  - an unknown status refusing `enter`.

### Q1-e2b
Each gate reports exercised counts, and keeps "unexercised" separate from "failed".
