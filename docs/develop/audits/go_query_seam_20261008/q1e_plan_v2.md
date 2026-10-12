# Gate Q1 — slice Q1-e plan v2: lab vs production retrieval on the imported data (2026-10-11)

Replaces `q1e_plan.md` in full (review `review_q1e_plan.md`: REWORK, 18 findings, all accepted). Applies the reviewed
oracle design (`gate_q1_plan_v2.md` F14–F17, `gate_q1_plan_v2_1.md` R4/R9/R10, `gate_q1_plan_v2_2.md`) to today's data:
the labdata import (prod4: all three datasets with production's ids, vectors and objects) replaces the "export one small
vision dataset" sub-slice. The operator approved production's `jina-reranker-m0` for query-time use (Q3, 2026-10-08).
Operator answers, 2026-10-11: use the real reranker; TCM is in scope now; TCM `document_ids` is on hold (see C9 below).

## Findings disposition

| id | how verified | where in v2 |
|---|---|---|
| C1 | main session (`models.go:150-160`, lab yaml `endpoints: ["model-egress:18080"]`) | Topology |
| C2 | main session (`gen_retrieval_goldens.py:555-700` adapter block; DDL runs only from `ragflow_server.py:117` and `init_data`) | Production harness |
| C3 | main session (`gateway.go:151-178`: GET routes have empty bodies) | Proxies: keying |
| C4 | main session (`qdrant_conn.py:672-755`) | Gate (b) extraction |
| C5 | reviewer evidence | Proxies: admit list |
| C6 | main session (`gateway.go:161-167`) | Gate (a) |
| C7 | reviewer evidence | Request matrix |
| C8 | main session (`models.go:420-438`) | Request matrix |
| C9 | main session (`q1vg_report.md` header; L30 "Visual graph"; `route.go:635`) | Request matrix, TCM `document_ids` block |
| M1 | main session (`tenant_llm_service.py:397-403`: an UPDATE) | Production safety: proof |
| M2 | reviewer evidence (published ports) | Topology: harness socket allowlist |
| M3 | design | Phases |
| M4 | reviewer evidence (ingestor on `model-egress`) | Topology |
| M5 | reviewer evidence; counts not yet measured | Data gates |
| M6 | main session (`cmd/fork_retrieval.go:75`, `internal/engine/global.go:71-80`, `fork_document.go:85-92`: one endpoint) | Lab proxy |
| M7 | reviewer evidence (`search.py:458`, `vision_sparse.py`) | Gate (a), Data gates |
| M8 | reviewer evidence (`/proc/57/environ`, site-packages) | Facts |
| M9 | main session (`llm_service.py:229, 235, 313, 332, 380`) | Facts, Production harness |

## Facts (read-only measurements, 2026-10-11)

| Fact | Evidence | Consequence |
|---|---|---|
| Production runs the vendored query code. `ragflow_test`'s server runs with `PWD=/ragflow-src` and `VIRTUAL_ENV=/ragflow-src/.venv`, and was started 2026-10-08 17:09 UTC. `search.py` and `qdrant_conn.py` are byte-identical to the pin `d0cfeec38`. The only later commit (`26c8d8013`, inv-172) touches ingestion and chunk-edit code only. | env, sha256, `git diff --stat` | No version skew is predicted. |
| Dependency parity. Production's `.venv` has qdrant-client 1.18.0, torch 2.12.1, transformers 5.8.1, sentence-transformers 5.6.0 and numpy 2.4.6, the same as the lab runtime `/lab-python`. The image's own `/ragflow/.venv` (qdrant-client 1.12.1) is **not** used. | site-packages listings | The production harness runs on `/lab-python`. Versions are recorded per run. |
| Vision collections are whole on both sides. The three `_vision` collections have equal counts: music 4,202, Psychology 3,165, TCM 49,996. Import digests are equal. | `points/count exact` | Gate (c) is gateable. |
| The text collection is tenant-wide: production has 541,890 points, the lab 375,306 (exactly the three datasets). | `points/count exact` | Text sparse/lexical IDF differs (R4). Live text fused ranks and their rerank windows are drift. |
| No production drift since the export. The 91 exported documents are unchanged against `snapshot_after`. The 358 other documents in these datasets have `chunk_num=0`, but that is a counter, not proof that they have no points (M5). | `prod_ro.sh` vs manifest | The universe is the manifest's 91 documents. Re-snapshot before and after each run. See Data gates. |
| Production's reranker is `tenant_llm` 98 `jinaai/jina-reranker-m0___VLLM` at `http://jina-reranker-m0:8000` (http). Production model rows are legacy rows with integer ids. The lab resolves provider instances only (`RefuseLegacyModel`). | `prod_ro.sh`; `models.go:420-438` | The lab needs a provider instance for the reranker; refs are mapped (matrix). |
| The fork writes usage through `increase_usage_by_id` (an `UPDATE tenant_llm SET used_tokens=…`). Encode and visual encode write when the config has an `id` and the factory is not Builtin (`llm_service.py:229, 235`). The score/rerank paths (`313, 332, 380`) write whenever the config has an `id`. With legacy row 98, every production rerank writes. | vendored source | Disabled in the harness, with call sites pinned and a guard backstop. |
| Gateway relays query/scroll/by-id bytes unchanged; answers `PUT /index` locally (a collection-info GET instead); re-encodes S25 answers after the F-Q-16 drop. | `gateway.go:161-167, 223-271, 329-378` | Gate (a) scope and deviation rows. |
| The route sets `VisualGraph` from each delegated dataset's `visual_graph_enabled`. Under `document_ids`, the gateway drops neighbours from other documents (F-Q-16, fixed in the lab on 2026-10-09). | L30; `route.go:600-635`; `q1vg_report.md` header | TCM `document_ids` needs no new policy. See the matrix. |

## Topology (C1, M2, M4, M6)
- **Network `ragflow-go-lab_q1e`** (internal). Only `api` and the new **model record/replay container** `q1e-model`
  join it. The ingestor and the index sidecar stay off it.
- **`q1e-model`** joins `q1e`, plus `model-egress` (embeddings through the existing `model-egress:18080` →
  `jina-hf-runtime:8080`), plus `ragflow-go-lab_rerank-egress`. It also publishes one port on `127.0.0.1`, which the
  production harness uses.
- **Rerank forwarder.** A second `golabegress` instance under a compose profile in `docker/compose.go-egress.yml`.
  It has a single destination, `jina-reranker-m0:8000`, joins `rerank-egress` and production's `rf_ragflow-network`,
  and is started only for Q1-e runs. Only `q1e-model` joins `rerank-egress`. **L14 amendment:** during Q1-e, `api`
  reaches the reranker only through `q1e-model`; Q3 decides direct reach later.
- **Lab config, oracle window only.** All of these are backed up first and restored afterwards, then the smoke is
  re-run.
  - `fork_sidecar.query.endpoints` gains `q1e-model:<port>` and keeps `model-egress:18080`.
  - The lab's embedding and vision-retrieval provider instances, and a new `jina-reranker-m0` provider instance, get
    `base_url` → `q1e-model`. The rows are dumped before the change.
  - `needs_key`: decided per instance from the worker contract (the vLLM reranker takes no key). The decision is
    recorded.
- **L14 probes** are repeated with everything in place and again with it stopped:
  - from `api`: `q1e-model` is reachable; production hosts and the internet are blocked;
  - from the ingestor and the index sidecar: `q1e-model` and `rerank-egress` are not reachable, and `model-egress:18080`
    only, as before.
- **Production harness socket allowlist (M2).** The harness runs with `--network host` (G9 precedent) under an
  in-process `guarded_connect`, extended from the goldens' version. Allowed: `127.0.0.1:<ro-proxy>`, `127.0.0.1:3306`
  (guarded MySQL), `127.0.0.1:9000` (through the GET/HEAD storage wrapper), `127.0.0.1:<q1e-model>`. Every other
  address is refused with a counter. Named denials: 6379 (Redis), 6333 (Qdrant, which would bypass the proxy), 8081
  (jina runtime), 8002 (reranker). The Q1-e2 dry run includes one negative probe per named denial.

## Proxies (C3, C5, M6)
- **One program, `q1e_qdrant_proxy.py`**, two deployments, with modes switched at runtime through a control endpoint
  (no recreate):
  - `ro`: on the host for production, forwarding to `127.0.0.1:6333`.
  - lab: a container on `qdrant-go-private`, forwarding to `qdrant-go:6333`. The lab yaml Qdrant endpoint is
    pointed at it (backed up), and `api` is recreated once with the proxy in pass-through.
- **Ingestor stopped** for the whole lab oracle window, because the doc engine and fork ingestion read the same
  endpoint (M6). `admin` shares `api`'s namespace. No other client uses the lab API during the window; the driver
  checks `ingestion_task` RUNNING = 0 before and after.
- **Modes:** `pass` (forward), `record` (forward, then store), `replay` (answer from a store). In replay, an unknown
  request or one past its recorded count fails the run loudly; it never answers empty.
- **Keying:** method + path + raw query string + canonical body (JSON keys sorted; empty body as empty). The store
  keeps the status, content-type and body. Identical keys replay in recorded order: the nth request gets the nth
  answer. The model store uses the same rule.
- **`ro` admit list (C5)** is derived from inventory S1–S25 plus `GET /collections` (startup health loop) and
  `GET /collections/<n>/exists` (`index_exist`). `points/search` and `points/count` are dropped unless a run
  observes them. The core's `PUT …/index` and collection-create calls answer locally (listed canned answers) and are
  logged, never forwarded. Every other method or path is refused, logged and counted. A test pins the list.
- **R9 exact transform:** `params.exact=true` on the top-level `search_params` (keeping the quantization `rescore`)
  and on every prefetch at every depth. It is applied to a copy after the untouched body is stored; both bodies are
  stored.

## Production harness `q1e_prod_retrieval.py` (C2, M1, M9)
It reuses the goldens' adapter block (`gen_retrieval_goldens.py:555-700`) and extends it. The vendored route for
`POST /api/v1/retrieval` runs through the Quart test client with the v2.2 Q-N4 auth fixture. Interpreter:
`/lab-python`. Each adapter is listed in the report with its call sites and pinned by a vendored-source assertion
plus a negative test:
- `cb.isolate` with the endpoint allowlist above, and `guarded_connect` (above).
- **Redis:** `InertRedis` is installed before `import api.apps` and rebound everywhere (`get_or_create_secret_key`
  answers locally).
- **Langfuse:** `TenantLangfuseService.filter_by_tenant` → None, so there is no `auth_check` and no traces.
- **MySQL:** a peewee guard that admits only `SELECT` (plus the session's `SET SESSION TRANSACTION READ ONLY`, issued
  on every pooled connection before use). Every other statement raises and is counted. `SELECT GET_LOCK`-style named
  locks are refused too (session state on production). DDL: `init_database_tables`/`migrate_db` run only from
  `ragflow_server.py:117` and `init_data`, not on the import path. The guard is the backstop, and the run asserts the
  refused-statement counter is 0.
- **Storage:** a wrapper over production MinIO that allows only `get`/`obj_exist` (GET/HEAD). Every call is logged;
  any other method raises and is counted.
- **Usage:** `TenantLLMService.increase_usage_by_id` → no-op that records each call (all five call sites:
  `llm_service.py:229, 235, 313, 332, 380`). The MySQL guard is the backstop.
- **Qdrant:** settings point at the `ro` proxy; the startup `GET /collections` is admitted.
- **Models:** the resolved configs' `api_base` is rewritten to `q1e-model` (the only rewrite of model config).

## Production safety: proof per run (M1)
Before and after each run:
- `CHECKSUM TABLE` of `tenant_llm`, `document`, `knowledgebase`, `dialog`, `task`, `file`, plus sha256 over
  `tenant_llm(id, used_tokens, update_time)` (`prod_ro.sh`);
- Redis `DBSIZE` and secret-key existence (`redis-cli` read commands via `docker exec rf-redis-1` under `timeout`);
- production Qdrant counts (text and three vision).

From the run itself:
- the `ro` proxy's forwarded-write count and refused count, which must be 0 unexpected;
- the MySQL guard's refused count = 0;
- the storage wrapper's log (GET/HEAD only);
- the socket allowlist's refused count = 0 outside the negative probes.

Throughout: concurrency 1, and every command under `timeout N`. Runs happen only with production idle (no RUNNING
`task`), since the jina runtime and the reranker are production's shared GPU.

## Phases (M3)
| phase | lab side | production side | models |
|---|---|---|---|
| P1 lab live | api → gateway → lab proxy `record` (store L) | — | `q1e-model` `record` (store M): forwards to the real runtimes |
| P2 production live | — | harness → `ro` `record` (store P) | embeddings and visual encode `replay` from M (a miss fails; bodies compared under (a) first); rerank `record-on-miss` against the real reranker (production's rerank window differs through text IDF, so its requests are not in M) → store R |
| P3 exact side queries | (b)/(c) bodies sent directly to `qdrant-go` | the same bodies through `ro` | — |
| P4 replay (d) | lab proxy `replay` from L | `ro` `replay` from L (the index exchange answered per Gate (a)) | `replay` from M |

Gate (d) is meaningful only for requests whose (a) passed: the same request bodies, fed the same answers.

## Gates
- **(a) Request bodies equal.** Compared: every `points/query`, `points/scroll` and `points` (by id) body, canonical,
  untouched, production at `ro` against lab at the lab proxy; model request bodies (embedding, visual encode,
  rerank). The query vectors are local in-process encodes for token sparse (`search.py:458`) and the vision SPLADE
  query (`vision_sparse.py`). They sit inside the Qdrant bodies, so (a) compares them. The index exchange is asserted
  separately: production `PUT …/index` answered locally by `ro`; the lab gateway answers it itself and sends a
  collection-info GET.
- **(b) Per-leg ids and scores, exact.** Built from each recorded vision body:
  - stage 1 alone: the nested `vision_global` prefetch with its filter and limit;
  - stage 2: the pooled prefetch with its nested `vision_global` subtree (the outer node carries no filter; only the
    nested one does, `qdrant_conn.py:707-718`);
  - stage 3: the top-level MaxSim query with its full prefetch subtree, `score_threshold` and `search_params`;
  - the text dense prefetch with its filter, threshold and limit.

  Every node keeps its inherited filter, threshold and limit, with `exact=true` everywhere. The bodies go straight to
  `qdrant-go` and through `ro`, never through the gateway. A stage that never occurs in the matrix is marked
  unexercised. Gated where the Data gates show equal candidate sets.
- **(c) Vision SPLADE leg:** the sparse prefetch alone, exact, ids and scores. Gated (whole collections).
- **(d) Core parity on replayed answers:** the lab API response and the harness response must be equal: ranked
  chunk ids, scores, `doc_aggs`, `total`, highlight, and the rerank request transcript.
- **Rerank determinism probe** before any rerank score is gated: the same recorded request is sent to the real
  reranker twice. Rerank bodies are always gated; live rerank scores are drift unless the probe is clean.
- **Drift (reported, not gated):** live text fused ranks and scores; production's live rerank (store R) against the
  lab's (M); approximate-vs-exact recall@k per leg, both sides.
- **Deviation table (asserted):**
  - F-Q-16: S25 answers filtered under `document_ids`;
  - the index exchange (above);
  - "no query-body rewrite by the gateway" (asserted);
  - usage writes: production would write, the harness records the calls, the lab writes none;
  - the legacy `rerank_id` refusal row (matrix);
  - the by-name refusals the matrix crosses (Q1-d goldens);
  - F-Q-4 (mirrored).

## Data gates (M5, M7), measured before P1
- On both sides, per dataset filter: count the points whose `doc_id` is absent or not in the manifest's 91 ids
  (`must_not` match-any), for text and vision. Gate (b)/(c) only where the sets are equal; otherwise list the
  production-only ids as expected-only-in-production and exclude them from the per-leg equality (reported).
- SPLADE and token-sparse inputs: record the sha256 of the SPLADE model files (hf cache) used by the lab worker and by
  the harness. They must be equal.
- The re-snapshot from the manifest (G2 pattern) before and after each phase. Any change aborts the run.

## Request matrix (C7, C8, C9)
The claim is **endpoint parity** for `POST /api/v1/retrieval`, with settings taken from production dialogs where
the endpoint has a field:

| dialog (`dialog`/`llm_setting`) | endpoint field | note |
|---|---|---|
| `kb_ids` | `dataset_ids` | ⊆ the three datasets |
| `similarity_threshold` | `similarity_threshold` | verbatim |
| `vector_similarity_weight` | `vector_similarity_weight` | verbatim |
| `top_k` | `top_k` (the route's `knn_top_k`) | verbatim |
| `top_n` | `page_size` | override label: the dialog path's page size |
| `rerank_id` | `rerank_id` | production legacy ref 98 → the lab's provider-instance ref. Factory, runtime model name and rerank request body are pinned equal under (a). The verbatim legacy ref stays as one refusal row |
| `meta_data_filter` | `meta_data_filter` | `disabled`/absent only (others refused, v2.2) |
| `rerank_window`, `rerank_candidates_count`, `rerank_blend_alpha`, `cross_languages` (Q3), `keyword` | — | excluded: no endpoint field, or deferred/refused |

Overrides on top: highlight on/off, page 1 and 2. Axes: each dataset alone, all three together, rerank off/on,
`document_ids` subsets for music and Psychology.

**TCM `document_ids` block (C9).** The operator's hold on 2026-10-11 rested on a stale premise. The flag is already
per dataset, and the policy is already "drop" (F-Q-16). The block is written into the matrix with F-Q-16 as the
asserted deviation and runs only on the operator's confirmation.

Questions: production's gold-set questions for these datasets (read-only SELECT), ≥ 8 per dataset. If fewer exist,
add questions from chunk headings by a fixed recorded rule. Matrix size and expected wall time (TCM ~10 s per request
warm, ×2 sides, ×4 phases) are reported before P1.

## Slices
- **Q1-e1:** `q1e_qdrant_proxy.py`, `q1e-model` (record/replay/record-on-miss), the rerank forwarder profile, the
  `q1e` and `rerank-egress` networks, and the L14 amendment and probes. Unit tests, each mutation-checked:
  - `ro` write refusal and the admit list;
  - keying collisions (GET paths, repeats, past-count failure);
  - the exact transform at every prefetch depth and in `search_params`;
  - replay unknown-request failure.
- **Q1-e2:** the production harness (adapters, allowlist, proof) and `q1e_driver.py`. Dry run: Psychology, 2
  questions, P1–P4, with the negative socket probes and the full proof set.
- **Q1-e3:** Data gates, full matrix runs, `q1e_report.md` + `q1e_evidence/`, the L30 amendment (result, deviation
  table), the ledger checkpoint, and new F-Q-n entries.
- Each slice: diff review by `codex-code-reviewer` (gpt-6.1-sol), findings verified, then commit. Implementer briefs
  name the CodeGraph-first/Serena rule and link this plan, `review_q1e_plan.md` and the goldens adapter block. The
  work follows the `production-change` skill (independent review, rebase documentation, evidence-backed
  verification).
