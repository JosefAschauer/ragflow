# Gate Q1 — slice Q1-e plan: lab vs production retrieval on the imported data (2026-10-11)

Applies the reviewed oracle design (`gate_q1_plan_v2.md` "Oracle (F14–F17)", `gate_q1_plan_v2_1.md` "Oracle (R4, R9,
R10)", `gate_q1_plan_v2_2.md` corrections) to today's data state. It does not redesign the oracle. Two things changed
since v2.1: (1) the "export one small vision dataset" sub-slice is replaced by the labdata import (prod4, all three
datasets with production's ids, vectors and objects; `lab_test_data_import_plan_v2_1.md`); (2) the operator approved
production's `jina-reranker-m0` for query-time tests (Q3, 2026-10-08).

## Facts measured for this plan (read-only, 2026-10-11)

| Fact | Evidence | Consequence |
|---|---|---|
| Production runs the vendored query code. `ragflow_test`'s server has `PWD=/ragflow-src`, `PYTHONPATH=/ragflow-src:/ragflow` (`/ragflow-src` = the ragflow_p1 worktree), started 2026-10-08 17:09 UTC. `rag/nlp/search.py` and `rag/utils/qdrant_conn.py` are byte-identical to the vendored pin `d0cfeec38`. The one later commit (`26c8d8013`, inv-172, 15:26 UTC that day) changes only ingestion and chunk-edit code (`sparse_source_text`, `_attach_chunk_sparse_vector`, the structure merger). | `docker exec` env/ps, sha256 of both files, `git diff --stat d0cfeec38 HEAD` | No version skew is predicted for gate (a). A body difference is a defect, unless it appears in the deviation table below. |
| Vision collections are whole on both sides. Per-dataset `_vision` collections hold equal point counts: music `fb3d6b9e…` 4,202 = 4,202; Psychology `119fa2d4…` 3,165 = 3,165; TCM `415b04a6…` 49,996 = 49,996. The import digests were equal. | `points/count exact` on `qdrant` and `qdrant-go` | Gate (c), the vision SPLADE leg, is gateable: IDF is equal. |
| The text collection is tenant-wide and differs. Production `ragflow_18ae692a…` holds 541,890 points; the lab holds 375,306 (exactly the three datasets: 3,311 + 16,119 + 41,750 + 314,126 visual-graph rows). | `points/count exact` | Text `sparse`/`text_lexical` IDF differs (R4). Live text fused ranks and the rerank windows built from them are reported as drift, not gated. |
| There is no production drift since the export. All 91 exported documents have the same `run`, `progress`, `chunk_num` and `update_time` as the manifest's `snapshot_after` (2026-10-11T08:08Z). Production has 358 more documents in these datasets: Psychology 37 and TCM 320 with `run=0`, plus TCM 1 with `run=4`, all with `chunk_num=0`. | `prod_ro.sh` SELECT vs `manifest.json` | The comparison universe is the manifest's 91 documents. Before and after every run, re-snapshot both sides (G2 pattern) and abort on any change. Also count `doc_id`-less TCM text rows on both sides: 4 such rows were added in production after the import (SV report). |
| Production's reranker is local http. `tenant_llm` 98 `jinaai/jina-reranker-m0___VLLM`, `api_base http://jina-reranker-m0:8000`. Today's forwarder reaches only `jina-hf-runtime:8080` (L14). | `prod_ro.sh` | Real rerank needs a second single-destination forwarder (an L14 amendment plus probes). The worker reaches http endpoints only, which this endpoint satisfies. |
| Production model rows are legacy `tenant_llm` rows with integer ids. The lab resolves provider-instance refs only and refuses legacy refs by name. | `tenant_llm` rows; `route/models.go` `byTypeAndName` | Usage accounting differs: the fork writes usage counters for a legacy id with a non-Builtin visual encode (`llm_service.py:224-236, 297-332`). The production harness must never write, so it disables those writes and records the adapter (below). The model request bodies are still compared. |

## Production safety (all steps)
- Production is touched only by reads. MySQL uses one read-only session with the SELECT-only guard. Qdrant goes
  through the **read-only proxy** (below), which refuses every write method and path and answers locally the
  `PUT`/create calls the core issues; every forwarded request is logged. MinIO allows `GET`/`HEAD` only.
- Positive proof per run: the proxy log shows 0 forwarded writes; production's collection point counts are recorded
  before and after (text 541,890; the three vision counts above); a production MySQL row-count snapshot of `tenant_llm`
  and the touched tables is recorded before and after.
- Concurrency is 1. Every command runs under `timeout N`. The jina runtime and `jina-reranker-m0` are production's
  shared GPU services: run when production is idle (no RUNNING task in `task`), as with the export.
- The production-side harness runs in the pinned app image with `--network host`, as the export did (G9), not in the
  host Python.

## Components (new code in `vision_sidecar/harness/`, oracle-only; no Go runtime change)
1. **`q1e_qdrant_proxy.py`**: an HTTP proxy in front of a Qdrant. Modes:
   - `ro`: production. Admits only the read shapes the core issues (`points/query`, `points/search`,
     `points/scroll`, `points/count`, `points` by id, collection info GET). Every other method or path answers locally
     (refused or a canned success for the core's idempotent create/index calls, listed) and is logged; it is never
     forwarded.
   - `rw-lab`: the lab, pass-through.
   - Options on both: `--record` (a transcript of the canonical request body and the response); `--exact` (the R9
     transform: sets `params.exact=true` on every dense/multivector query and every nested `prefetch`, applied after
     the untouched body is recorded; the transformed body is recorded too); `replay` (answers from a transcript by
     the canonical body hash; an unknown body answers an error that fails the run, never an empty result).
   - On the lab side it sits between the Go read gateway and `qdrant-go`. The lab yaml's Qdrant URL is pointed at it
     for oracle runs only: back up the config, recreate `api`, restore it afterwards and re-run the smoke. The
     gateway's output is what reaches it. Whether the gateway rewrites a body (filters, limits) is read from
     `internal/forkquery/gateway.go`; any rewrite enters the deviation table.
2. **`q1e_model_replay.py`**: an HTTP server for the embedding and rerank endpoints. `record` forwards to the real
   runtime and stores canonical request → response; `replay` answers from the store (an unknown request fails the
   run). Query vectors are recorded once (from the lab side through the forwarder) and replayed to both sides, so
   neither side's encode call enters the comparison. Rerank answers are recorded the same way for gate (d).
3. **`q1e_prod_retrieval.py`**: the production side. It runs the vendored fork route for `POST /api/v1/retrieval` with
   the Quart test-client generator and the auth fixture adapter of `gen_retrieval_goldens.py` (v2.2 Q-N4), against
   production MySQL (read-only), production Qdrant through the `ro` proxy, MinIO read-only, the model replay server,
   Langfuse stubbed and no Redis. Adapters, each listed in the report with the call sites it replaces: auth fixture;
   usage-accounting no-op for exactly the three counting call sites (v2.2 Q-N3: `encode_visual_query`,
   `score_visual_query_images`, `score_multimodal`); model `api_base` → replay server. Nothing else is patched;
   a vendored source pin asserts the call sites.
4. **`q1e_driver.py`**: builds the request matrix and runs it against the lab API (`ragflow-api:9380`, API token) and the
   production harness. It collects the proxy and model transcripts per request and writes the comparison. It
   re-snapshots both sides before and after.
5. **Rerank egress**: a second `golabegress` instance under a compose profile in `docker/compose.go-egress.yml`, single
   destination `jina-reranker-m0:8000`, started only for Q3/Q1-e rerank runs. A lab provider instance for
   `jina-reranker-m0` points at it (a lab DB write, backed up and recorded). The L14 probes are repeated from the API
   container with it running and stopped. L14 is amended.

## Gates (verbatim from v2.1, scoped to today's data)
- **(a)** Request bodies equal: the fork's untouched Qdrant bodies on both sides (production at the `ro` proxy; lab at
  the lab proxy, after the gateway), canonicalized (key order), with no transform. Model request bodies (embedding,
  rerank) are equal too.
- **(b)** Per-leg dense and vision-MaxSim ids and scores: oracle-only side queries on both sides with `exact=true`,
  built from the recorded bodies' legs (each prefetch leg alone). Text dense is gated (dense is IDF-free); vision
  MaxSim and `vision_global` are gated.
- **(c)** The vision collections' SPLADE leg: ids and scores, gated (whole collections, equal IDF).
- **(d)** Core parity on replayed backend answers: the lab worker and the production harness each receive the same
  recorded Qdrant and model answers (`replay` mode on both proxies and the model server). Their responses must be equal:
  ranked chunk ids, scores, `doc_aggs`, `total`, highlight, and rerank request transcripts.
- **Drift, reported and not gated:** live fused ranks and scores on the text collection; live rerank transcripts
  downstream of text fusion; approximate-vs-exact recall@k per leg on each side.
- **Deviation table (asserted, not pair-equal):** F-Q-16 (the lab drops the cross-document visual neighbour on
  document-scoped TCM requests); every by-name refusal the matrix crosses (codes and messages per the Q1-d goldens);
  F-Q-4 (multi-dataset vision settings disagreeing → text-only, code 0, mirrored); gateway body rewrites, if any;
  usage writes (production would write, the harness and the lab do not).

## Request matrix
Settings come from production, copied verbatim: every production `dialog` whose `kb_ids` ⊆ the three datasets
contributes its retrieval parameters (`similarity_threshold`, `vector_similarity_weight`, `top_n`, `top_k`,
`rerank_id`, `meta_data_filter` method, highlight). TCM's copied `parser_config` stays as imported (import review F1:
do not change it to avoid the visual-graph expansion). Axes on top: single dataset (each of the three), all three
together, `document_ids` subset (music, Psychology; TCM per operator question 1), rerank off / `jina-reranker-m0`,
`highlight` on/off, page 1 and 2 at `page_size` 10. Questions: production's gold-set questions for these datasets
(read-only SELECT), ≥ 8 per dataset. If fewer exist, take questions from the datasets' own chunk headings by a fixed
rule, with the list recorded in the report. Size and the expected wall time (TCM ~10 s per request warm) go in the
report before the run.

## Slices
- **Q1-e1**: proxy, model replay server, rerank forwarder (compose profile, lab provider instance, L14 probes, L14
  amendment). Unit tests for the proxy's write refusal, the exact transform on nested prefetches and the replay's
  unknown-body failure, each mutation-checked.
- **Q1-e2**: production harness and driver; a dry run on Psychology with 2 questions (production touches proven
  read-only by the proxy log and counts).
- **Q1-e3**: full runs (live record → exact side queries → replay), `q1e_report.md` + `q1e_evidence/`, L30 amendment
  (comparison result, deviation table), ledger checkpoint, fork defects found (new F-Q-n entries).
- Each slice: diff review by `codex-code-reviewer` (gpt-6.1-sol), findings verified, then commit.

## Operator questions (block only the cases named)
1. **TCM `document_ids` + visual graph** (`q1vg_report.md` open questions 1–2). Today every `Vision` delegation admits
   S24/S25, and `document_ids` with a cross-document neighbour is refused or dropped (F-Q-16). Should the route set
   `VisualGraph` from the first vision dataset's `parser_config` (`visual_graph_enabled` and
   `visual_graph_neighbor_k > 0`)? And which policy applies for TCM `document_ids` requests: refuse, drop, or wait
   for a production fix? Until answered, TCM runs without `document_ids`.
2. **Reranker for the gated runs**: real `jina-reranker-m0` (approved; the rerank answers are recorded once and
   replayed for (d)) or the deterministic stub. Recommendation: real, with transcripts hashed.
3. **TCM now or later**: TCM text and vision without `document_ids` now (recommended), or music and Psychology
   first (import review F1 option b).
