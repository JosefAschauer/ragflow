# Gate Q1 — slice Q1-e plan v2.1: amendments after review round 2 (2026-10-11)

On top of `q1e_plan_v2.md`; review `review_q1e_plan_v2.md` (REWORK, narrower: N1, N2, N7 High; N3–N13). Each item
replaces the v2 text it names. Main-session verification: N1 (`docker/compose.go-app.yml`: the ingestor is on
`[lab, model-egress, chat-stub]`), N7 (`canonical_index.py:582-598`: `object.__new__`, `check_compatibility=False`),
N10 (production `/ragflow/conf/service_conf.yaml` qdrant `timeout: 10`; worker `conn.timeout = 60`). N11 applies to an
older copy of `prod_ro.sh`; the copy used for this plan
(`…/7640e619-…/scratchpad/sv/acc/prod_ro.sh`) already rejects `;` and opens a `SET SESSION TRANSACTION READ ONLY`
session. Q1-e copies that helper into the harness as `q1e_prod_ro.sh` and extends it (N6, N12 below). The rest were
accepted on the reviewer's cited evidence.

## Topology (N1; replaces the `q1e-model` and rerank-forwarder bullets)
- `q1e-model` joins only `ragflow-go-lab_q1e` (with `api`) and a new internal network `ragflow-go-lab_q1e-egress`. It
  does **not** join `model-egress`.
- `q1e-egress` holds two single-destination `golabegress` instances under one compose profile (`q1e`):
  - `q1e-embed-egress` → `jina-hf-runtime:8080`;
  - `q1e-rerank-egress` → `jina-reranker-m0:8000`.

  Each also joins `rf_ragflow-network`, and nothing else joins `q1e-egress`. Both start only for Q1-e runs and stop
  afterwards.
- L14 amendment and probes:
  - from `api`: `q1e-model` reachable;
  - from the ingestor and the index sidecar: `q1e-model` and both new forwarders unreachable, `model-egress:18080` as
    before;
  - from `q1e-model`: only the two forwarders, with production hosts and the internet blocked.

  The probes are repeated with the profile running and with it stopped.
- New provider instances keep an empty `api_key` (`needs_key` false; vision refuses keyed instances,
  `vision.go:131-134`).

## Gate (a) and phases (N2; replaces the rerank parts of "Gates (a)" and "Phases")
- **Live (P1/P2):** gated are the Qdrant bodies and the encode bodies (embedding, visual encode, and the in-process
  sparse vectors inside the Qdrant bodies). Rerank bodies are not gated live: production's rerank window follows its
  text fusion, which IDF changes (R4).
- **P4:** rerank transcripts are gated in P4 only, as part of (d). Both sides get the same Qdrant answers there, so
  their rerank requests must equal M's.
- Production's live rerank (store R) against the lab's (M) is drift, reported.
- (d) covers every request whose P4 Qdrant and encode bodies are equal, rerank cases included.

## P4 replay on the production side (N7; replaces P4's production cell)
- The harness starts with `ro` in `pass` mode. Its start-up requests are forwarded read-only and recorded in P:
  `GET /` (the client compatibility probe) and `GET /collections` (`qdrant_conn.py:65-95`).
- The driver then runs the matrix in **request windows**. Before request k, it sets `ro` to `replay` from `L_k`, the
  slice of L recorded for lab request k, with a cursor per window.
- Within a window:
  - `PUT …/index` answers with the canned local answer (the lab gateway answers it itself);
  - `GET /` and `GET /collections` answer from P's start-up records;
  - every other request must be in `L_k`, otherwise the run fails.
- Entries of `L_k` that production never consumes (the gateway's collection-info GET) are allowed; full consumption
  of L is not asserted.
- The lab proxy in P4 uses the same windows.

## `ro` admit rule (N3, N9; replaces the "admit list")
- `ro` admits read endpoints by method and path, whatever the body:
  - `GET /`, `GET /collections`, `GET /collections/<n>`, `GET /collections/<n>/exists`;
  - `POST /collections/<n>/points/query`, `…/points/scroll`, `…/points` (by id).
- `PUT …/index` and collection-create calls answer locally with listed canned answers. Every other method or path is
  refused and counted.
- `GET /` is admitted and recorded (production sends it too). The P3 promoted stage bodies therefore pass `ro`. S-shape
  checks belong to the gateway, which P3 bypasses by design.
- A test pins the rule: every write route refused, every listed read admitted.

## Gate (b) extraction (N4; replaces the stage list)
Every structure `qdrant_conn.py` can emit, each node promoted with its own filter, `score_threshold`, `limit` and
params, `exact=true`:
- **Text body** (`617-631`): the dense prefetch alone; the sparse prefetch alone (drift for text, R4).
- **Vision, `dense_expr` branch** (`695-704`): the dense prefetch alone; the top-level MaxSim with it.
- **Vision, 2-stage pooled** (`725-733`, the pooled prefetch carries the filter): the pooled prefetch alone; the
  top-level MaxSim with it.
- **Vision, 3-stage** (`711-724`):
  - the nested `vision_global` alone (filter there);
  - the pooled node with its nested subtree;
  - the top-level MaxSim with the full subtree, keeping `score_threshold` and `search_params`.
- **Each vision sparse sibling** (`735-743`): alone (gate (c)).

A structure the matrix never produces is marked unexercised.

## Matrix mapping (N5; replaces two rows, adds one)
| dialog | endpoint | note |
|---|---|---|
| `top_k` | `top_k` | **override**: the endpoint's `top_k` sets `knn_top_k` and leaves `top` at 1024; the dialog path uses `top_k` as `top` (`dialog_service.py:1525`, `chunk_api.py:495-516`) |
| `llm_setting.rerank_candidates_count` | `rerank_candidates_count` | an endpoint field (validated, passed through, `chunk_api.py:508-516`); mapped with the dialog path's page × size rule; recorded per case |
| `rerank_window`, `rerank_blend_alpha`, `cross_languages`, `keyword` | — | excluded (unchanged) |

## Production safety proof (N6, N11, N12, N13; replaces the MySQL and Redis items)
- **MySQL digests** come from SELECT statements through `q1e_prod_ro.sh`:
  `SELECT COUNT(*), BIT_XOR(CRC32(CONCAT_WS('#', <all columns>)))` per table (`tenant_llm`, `document`,
  `knowledgebase`, `dialog`, `task`, `file`), plus sha256 over `tenant_llm(id, used_tokens, update_time)`.
- **`q1e_prod_ro.sh`** rejects `;`, `for update`, `for share` and `lock in share mode`, keeps the read-only session and
  runs every call under `timeout`.
- **Harness MySQL guard:**
  - Read-only is set at connection level: the pymysql `init_command='SET SESSION TRANSACTION READ ONLY'` in the
    database's connect params, so every new or re-established connection carries it (including
    `RetryingPooledMySQLDatabase`'s `close(); connect()` path, `db_models.py:346-401`).
  - The statement guard admits a single `SELECT` without `;`, without locking clauses and without `GET_LOCK` (no
    `DB.lock` user is on the retrieval path: reviewer, `task_service.py:433,533`).
- **Redis proof:** the 6379 socket-denial counter (0) plus the InertRedis call log. `DBSIZE` is dropped; production's
  executors move it.

## Facts correction (N8; replaces the usage row)
On the retrieval path, usage is written by `score_visual_query_images` (`llm_service.py:313`) and `score_multimodal`
(`332`). Each writes whenever the config has an `id`, which is true for production's legacy rerank row 98 on vision
rerank. Text `encode_queries`/`similarity` never write. `229` is `encode_visual_pages` and `380` is
`describe_with_prompt_and_logprobs`, neither on this path. The adapter still no-ops `increase_usage_by_id` as a whole;
the report lists which call sites fired.

## Deviation row (N10; added)
The Qdrant client timeout is 10 s in production (`/ragflow/conf/service_conf.yaml`, the file `RAGFLOW_CONFIG` names)
and 60 s in the lab worker (`canonical_index.py:594`). Both proxies log per-call latency. A call above 10 s:
- is flagged;
- its request is excluded from the (d) parity count and listed (production would have retried or swallowed);
- is reported.

L30 is not changed in Q1-e. If calls above 10 s occur, the report brings the timeout question to the operator.

## M6 note (from the round-2 status)
With the ingestor stopped, the api sends no background Qdrant traffic: the doc engine's `Ping` runs per request only
(`internal/admin/service.go:835`, `internal/service/system.go:135,346`). The driver sends no health or status requests
during P4.
