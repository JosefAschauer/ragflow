# WP9 design v1: evaluation, corpus coverage, gold set, citation feedback

Date 2026-11-10. Branch `spike/go-qdrant-rc1` (HEAD `682f3f8af`). Input: `wp9_enumeration.md` v2 (sol r1 folded,
`review_wp9_enumeration_r1.md`) and its binding operator decisions Q1-Q6 (2026-11-10). Plan row: `readiness_plan.md:55`.
Design only: no code. No container, DB or network was touched; `/home/jo/rf/ragflow_p1` was not read for this design
(the vendored copies are byte-equal per enumeration §5 and are cited instead, as `vendor/...` =
`vision_sidecar/vendor/...`). Review tier for this document: sol. At code time, astra once and narrowly on the wire
diff (U3/U4) and on the job runner's concurrency (U8).

## 1. Hard facts the design rests on (re-verified this session)

| # | Fact | Evidence |
|---|---|---|
| H1 | **The lab's `logs/` is a 256 MiB tmpfs**, per container, in a `read_only: true` container: it is lost on every recreate and is not shared between `api` and `ingestor`. Q2 (runs survive restarts) and Q4 (fork files under `logs/`) cannot be met on it | `docker/compose.go-app.yml:12-19` (x-app: `read_only: true`, tmpfs `/ragflow-go/logs`) |
| H2 | The `api` mounts the operator symbol maps read-only at `/config/symbol_maps`; the `ingestor` has no such mount | `compose.go-app.yml:103-105` |
| H3 | Query workers are API children over one `worker.Pool` (`canonical_query.py`); the pool admits `workers+queue` callers and answers `ErrBusy` beyond. Lab: `query.workers 1, queue 4, timeout 600s`; admit `:102`, validate `:110` are separate long-lived pools with their own blocks | `internal/server/api/fork_retrieval.go:163-180`; `/home/jo/rf/config_go/service_conf.go-lab.yaml:92-98,102-115`; `internal/forkquery/worker/pool.go` (enumeration surprise 3) |
| H4 | `route.Shell` is built only in `startForkRetrieval` (plus tests); `forkGateway` carries `registry`, `port`, `queryPool`, `queryEndpoints`, `queryTimeout`, `shell` | `fork_retrieval.go:51-58,186`; `codegraph callers Shell` |
| H5 | `Shell.Retrieve(ctx, userID, deadline, payload)` and `Serve` share `serve`; `retrieve` builds `RetrieveFrame{Type, RequestID, Token, TenantIDs, KBs, Documents, Models, Params}`, registers a delegation (user, tenants, datasets), calls the worker, then `checkScope` and `Recheck` (no chunk filtering) | `route/route.go:95-148,622-735`; `route/frame.go:72-81` |
| H6 | The worker validates frames by exact key sets (`fields(frame, REQUEST_FIELDS)`, `fields(params, PARAM_FIELDS)`): **a `retrieve` frame with any extra key is already a `boundary` answer in query mode**. `read_start` is shared with answer mode (`canonical_answer.py:329,1013`) | `vision_sidecar/canonical.py:59-61` (`fields`: `set(value) != set(expected)` → `envelope_fields`); `canonical_query.py:233-291`; `codegraph callers read_start` |
| H7 | The worker runs `retrieval(question, …, rank_feature=None, …)` then `retrieval_by_children`, pops `vector`. It sends no `top`; `Dealer.retrieval` sets `knn_top_k = top` only when `knn_top_k is None`, and `top` changes `RERANK_LIMIT` only with a reranker | `canonical_query.py:665-703`; `vendor/rag/nlp/search.py:2646-2706` |
| H8 | Fork evaluation retrieves `(question expanded iff domains, emb, [tenant], [kb], 1, 10, 0.0, 0.3, top=10, None, rerank_mdl=None, highlight=False, rank_feature=label_question(...), symbol_domains=domains)`; coverage the same without expansion/`symbol_domains`. Neither applies `retrieval_by_children`. With `rerank_mdl=None`, `top=10, knn_top_k=None` equals the route frame `knn_top_k=10` (H7); the route's `knn_num_candidates` default is `max(2048, knn_top_k)` = Dealer's 2048 | `vendor/api/apps/restful_apis/evaluation_api.py:172-189`; `coverage_api.py:90-112`; `route.go:477-496` |
| H9 | Route defaults that differ from the fork jobs: `similarity_threshold` default 0.2 (jobs need 0.0), `top_k` default 1024 (jobs need 10). Both must be sent explicitly | `route.go:469` (threshold default 0.2), `:477-481` (`top_k` default 1024) |
| H10 | `get_symbol_lexicon()` is `@lru_cache(maxsize=1)`: the fork loads every map once per process, in `_iter_symbol_map_paths` order, and **overlays** maps with the same stem (`add_domain`). Coverage's `_available_symbol_maps` instead resolves one file per name, later dirs overriding | `vendor/rag/utils/symbol_lexicon.py:356-362,1063,1091-1102`; `coverage_api.py:63-87` |
| H11 | Answer mode already admits the read-only operator maps in the isolation (`_symbol_map_reads`, env `RAGFLOW_SYMBOL_MAP_PATHS`), computed once before the audit hook; query mode admits only the rerank key | `vision_sidecar/canonical_bootstrap.py:73-80,127-151,294,345-350` |
| H12 | The query worker has no SQL and `docStoreConn` is `Closed()`; it reads only through the Go gateway | `vision_sidecar/QUERY.md` "Process", "Settings contract" |
| H13 | `_detect_symbol_domains(kb_ids)`: KB `parser_config.symbol_domain` (str or list, `strip().lower()` ∈ lexicon `known_domains`), else `DocMetadataService.get_flatted_meta_by_kbs(kb_ids)["domain"]` keys, else `None` | `vendor/api/db/services/vision_pipeline.py:112-163`; `doc_metadata_service.py:916-961` |
| H14 | `ground_rank` uses Python `re` `(?<!\w)…(?!\w)` (Unicode `\w`), `casefold()`, and exact match for single non-ASCII chars; the scoring functions are `evaluation_api.py:56-304` (`_gold_docs` … `_score_retrieval`) | `vendor/rag/utils/corpus_coverage.py:108-131`; `evaluation_api.py` |
| H15 | Lab permission checker: dataset resources grant owners Read/Create/Update/Delete/DeleteContent/Share/Run/Use and team members Read/Update/DeleteContent/Run/Use. The sibling thumb route checks chat `Read` then session `Update` | `internal/permission/database_source.go:1052-1073`; `internal/service/chat_session.go:613-632` |
| H16 | Lab community `tenant_id` from auth is `""`; the user id is `user_id` | `internal/service/stub.go:81-83`; `internal/handler/auth.go:222-226` |
| H17 | Lab error envelopes are HTTP 200 (`RespondError` → `Respond(c, 200, …)`); `respondPermissionErrorIf` answers the lab's permission codes (404 "Resource not found" when hidden) | `internal/common/response.go:40-42`; `internal/handler/common.go:42-53`; `permission/response/errors.go:45-66` |
| H18 | `forkHistory` returns the stored messages with each assistant message's own `reference` removed into an ordered list (assistant messages after the first user message that carry one) | `internal/service/chat_fork.go:243-269` |
| H19 | `pyvalue.JSONDumps` is `json.dumps(value, ensure_ascii=False)` with default separators over `JSONLoads` values; `pyvalue` has `JSONLoads`, `ParseInt`, `Strip`, `Lower`, `Str`, `Repr`, `Truthy`, but **no Python `==`** | `internal/pyvalue/json.go:131,442-449`; `pyvalue.go`, `repr.go` |
| H20 | The fork's feedback journal: `O_APPEND`, `flock(LOCK_EX)`, write, `fsync(file)`, `fsync(dir)`; the abstain store uses `<id>.lock` + `flock`, `mkstemp` + fsync + `os.replace`; the managed gold store has no lock, no fsync | `vendor/api/db/services/eval_feedback_service.py:223-244`; `artifact_gold_service.py:89-163`; `gold_set_service.py:88-98` |
| H21 | R9/R10 in the fork: R9 coerces `citation_index` with `int()` under `except (TypeError, ValueError)`; R10 passes it raw into the builder, whose `int()` raises `TypeError` outside the route's `except ValueError` (RC-b). `int(Infinity)` raises `OverflowError` in R9 as well (caught by neither) | `vendor/api/apps/restful_apis/chat_api.py:1468-1540`; `eval_feedback_service.py:186` |
| H22 | The enrich mode (`canonical_enrich.py`, `fork-enrich.v1`) already wraps `load_ordered_chunks_for_enrichment` and `discover_abstain_candidates`, and runs the VLM lane under a call cap with `vlm_dry_run`; the lab chat stub (`chat-stub:18090`) is the scripted model | `vision_sidecar/canonical_enrich.py:16-25,493-527,618-663,704-709`; `service_conf.go-lab.yaml` `chat_stub_url` |
| H22b | A query worker is about 1.5 GiB RSS at `ready` (lab `max_rss_mib` 3072); the `api` container is capped at 12 GiB and already holds the query, answer, admit and validate workers; HEAD `682f3f8af` records a host memory measurement over budget (P5 U2) | `vision_sidecar/QUERY.md` "Process"; `compose.go-app.yml:20-21`; `service_conf.go-lab.yaml:92-98` |
| H22c | `worker.Pool` takes the protocol from its start type (`Protocol()`; `QueryProtocol = "fork-query.v1"`) | `internal/forkquery/worker/pool.go:66-92` |
| H23 | Tests: Go via `bash docker/go-lab-test.sh <pkgs>` with `GO_LAB_BUILD` (offline builder, `--network none`); sidecar per `vision_sidecar/README.md` (host pytest on named files only, pyright lab config, `vendor_tool.py verify`, the lab-image unittest suite) | `docker/go-lab-test.sh:1-30`; `.claude/CLAUDE.md` |

## 2. Impact checked

CodeGraph CLI from `/home/jo/rf/ragflow_go`. Serena was not needed: no symbol the design changes is reached through a
callback or method value (the one setter family, `SetForkRetrieval`, is not extended; the job runner holds its adapter
directly).

| Command | Result | Consequence |
|---|---|---|
| `codegraph callers Shell::Retrieve` | `Adapter.Retrieve` (`retrieval/adapter.go:145`) + 4 tests | the legs entry is a sibling method; `Retrieve` stays as is |
| `codegraph callers Shell::retrieve` | only `serve` (`route.go:617`) | frame building has one site: the `legs` field is added there |
| `codegraph impact Shell::serve` | 22 symbols, all in `route`, `retrieval` and tests | the U4 gate is the existing route goldens |
| `codegraph callers RetrieveFrame` | `retrieve` (instantiates), `assertFrame`, `goldenAnswer`, `PoolWorker.Retrieve`, `answerWith`, `params` (adapter test) | `legs` is `omitempty`, so every existing frame assertion stays byte-identical |
| `codegraph callers Adapter::Retrieve` | tests only (entries reach it through `Retriever`) | not changed: the job calls the probe Shell directly (its chunks must stay `*pyvalue.Dict`, see §3.2) |
| `codegraph callers startForkRetrieval`, `forkGateway`, `wireForkRetrieval` | `startServer` (`server.go:211,336`), `startForkAnswer`, `TestWireForkRetrieval` | the probe pool is built inside `startForkRetrieval` (it needs the gateway port and registry) |
| `codegraph callers CheckResult`, `decodeResult` | `Pool.Call` (`pool.go:286`), `startForkRetrieval`, tests | the probe pool gets its own answer checker; `CheckResult` is unchanged |
| `codegraph callers parseForkSidecarConfig`, `parseForkValidate` | config tests and `parseForkSidecarConfig:335` | the new `probe` block is parsed like `validate` |
| `codegraph callers read_request` / `read_start` / `Worker::handle` (Python) | `read_request`: `Worker.handle` + tests; **`read_start`: query and answer mains** | `read_start` is not changed; the probe entry has its own main and worker subclass |
| `codegraph callers forkHistory` | `forkTurn` only | R9 adds a second reader of the same storage; `forkHistory` itself is unchanged |
| `codegraph callers ListSymbolMaps`, `symbolMapNames` | `GET /symbol_maps` and its pin | R1 is unchanged; U7 adds a resolver next to it |
| `codegraph callers NewRouter`, `NewChatSessionService` | `startServer:367`; the service has 16 test callers | new handlers are injected in `startServer`; R9 is a new `ChatSessionService` method, no constructor change |
| `codegraph callers JSONDumps` | 4 non-test callers | U2 adds `pyvalue.Equal` beside it; `JSONDumps` is reused, not changed |

### New stores and guards: every writer each reaches

| Store (lab path under the store root, U1) | Writers after WP9 | Lock / durability | Readers |
|---|---|---|---|
| S1 `eval_citation_feedback.jsonl` | W1 R9 handler, W2 R10 handler (both Go, U6). Fork `restore_citation_feedback.py` is not vendored and has no lab caller | the fork's `flock` on the file itself, `O_APPEND`, fsync file then directory (H20); process mutex for ids (§5.3) | U6 gold union (R4, eval job); fork tooling via `EVAL_CITATION_FEEDBACK_PATH` |
| S2 `gold_sets/<safe id>.json` | R5 only (Go, U6) | **new**: `flock` on `gold_sets/<safe id>.lock` + temp file + fsync + rename + fsync dir (fork had none, H20) | U6 union |
| S4 `artifact_gold/<id>.json` | abstain export command (Go, U11) | the fork's `<id>.lock` + `flock`, temp + fsync + replace | R8, A/B command |
| S5 `artifact_gold/<id>.abtest.json` | A/B command (Go, U11) | as S4 | R8 |
| S6/S7 `eval_runs/<safe id>/<user id>.json` (new, Q2) | job runner only (Go, U8): on start (`running`), on finish, and the start-up sweep | `flock` on the run file's `.lock` + temp + fsync + rename | R3, R7 |

No Python process writes any of these. Every writer is a Go handler or command the units below list; a guard that
fails a write fails only that request or job.

## 3. Decisions

### 3.1 Python/Go split (decided per function)

| Function | Where | Why |
|---|---|---|
| Retrieval with the symbol legs (expansion, Dealer alias leg, no `retrieval_by_children`) | probe worker (`retrieve` + `legs`) | Q1; `SymbolLexicon` is Python only |
| `ground_rank`, `_chunk_docs`/`_score_retrieval` (+ helpers) | probe worker, pure frames `ground`, `score` | Unicode `\w`, `casefold` (H14): a Go port cannot be exact |
| `load_symbol_map_probes`, `load_symbol_map_vocabulary_gaps`, name→path (`_available_symbol_maps`) | probe worker, pure frame `coverage_plan` | lexicon parse |
| `_detect_symbol_domains`, `select_symbol_map` | **Go** (U7), golden-pinned against the vendored functions | the worker has no SQL and no doc-meta read in query isolation (H12); selection's 102 messages are on the wire |
| Gold union, managed read/write filter, entry builders, abstain reads (`gold_summary`, `read_ab_result`) | **Go** (U6), golden-pinned | R4/R5/R8/R9/R10 are synchronous; rf-chat history (R4) must not wait behind a coverage job on a one-worker pool |
| Bucketing, failure counting, summary means, persistence, permissions | Go (U8, U9) | RC-a needs failure counts only Go has |
| Abstain export and A/B decisions | sidecar enrich family (U11), writes in Go | H22; Go is the single applier |

Rejected: Go sending map payloads in every frame (filesystem-free worker). It would have to reproduce the loader's
path order and same-stem overlay (H10) in Go; reusing answer mode's admitted-reads mechanism (H11) gets both by
construction.

### 3.2 Q1: the wire (route ↔ probe worker)

- **Probe worker** = new entry `vision_sidecar/canonical_probe.py`, protocol `fork-probe.v1`: its own `main` (start
  frame read with the unchanged `read_start`), `isolate("probe")`, and `ProbeWorker(Worker)`. `canonical_query.py`
  keeps its main and `handle`; its `Worker.retrieve` gains two keyword arguments with today's defaults
  (`symbol_domains=None, by_children=True`).
- `isolate("probe")`: `PROBE_MODE` joins `LONG_LIVED_MODES`; reads = query's reads plus answer mode's
  `_symbol_map_reads(mountinfo, SYMBOL_MAPS)` (H11). Query and answer isolation unchanged.
- **`retrieve` in probe mode**: the query frame plus one required top-level key
  `"legs": {"symbol_domains": null | [non-empty sorted distinct str], "retrieval_by_children": bool}`.
  `read_probe_request` pops and validates `legs`, then calls the unchanged `read_request` on the rest. Empty list,
  non-str, unsorted or duplicate → `boundary` `legs`. The worker passes `set(symbol_domains)` (the fork passes a
  set), expands the question with `_expand_query_with_symbols` iff the list is non-null, and skips
  `retrieval_by_children` when false; `vector` is still popped. `rank_feature` stays `None` (tag datasets are refused
  by the route before the worker, H6/WP3 F10).
- **Query mode** is unchanged in code: a frame carrying `legs` is refused by the existing exact-key check (H6). Pinned.
- **Pure frames (probe mode only)**; query mode answers them `fatal frame_type` as today:
  - `symbol_maps` → `{"maps": [{"name", "sha256"}]}` (the admitted map files, loader order).
  - `coverage_plan {symbol_map}` → `{"probes": [{"concept","queries","terms"}], "vocabulary_gaps": {surface: [owners]}}`,
    or `{"unknown": true}`.
  - `ground {chunks, terms}` → `{"rank", "term", "branch"}` (`ground_rank`).
  - `score {case, chunks}` → the row of `_score_retrieval(case, _chunk_docs(chunks))`.
  Results use the query result envelope (`type`, `request_id`, `ok`, `rerank_fallback: []`, plus one of `plan`,
  `ground`, `score`, `maps`), `error` and `boundary` as in QUERY.md. The scoring and map-resolution functions are
  imported from the vendored modules if `evaluation_api`/`coverage_api` import under `load_query_modules`; otherwise
  they are a digest-pinned copy (`fork_eval_copy.py`) tested statement-equal against the vendored source, the
  `fork_embedding_check.py` pattern. U3 decides by trying the import and records which.
- **Go side** (U4): `RetrieveFrame` gains `Legs *FrameLegs \`json:"legs,omitempty"\``. `Shell` gains `Probe bool`.
  New `Shell.RetrieveLegs(ctx, userID, deadline, payload, Legs)` shares `serve`; on a non-probe Shell it fails
  `legs_scope` (lab failure) before any read, and `Retrieve`/`Serve` on a probe Shell fail `legs_required`. `Serve`
  frames carry no `legs`, so every response golden and every frame assertion stays byte-identical (the WP3 gate).
  `RetrieveLegs` answers `LegsAnswer{Chunks []*pyvalue.Dict, Total}`: the job keeps the worker's values in the
  Python value domain, and the `ground`/`score` frames encode chunks and cases with `pyvalue.JSONDumps`, never
  `encoding/json` of `Native` maps (which would turn `1.0` into `1`). The job builds its payload `*pyvalue.Dict` in
  `decodeBody`'s value domain (`*big.Int`, `float64`; the WP3 R-5 lesson); the WP3 adapter is not used and not
  changed. Probe pure frames go through `route.Probe{Pool}` methods (`SymbolMaps`, `CoveragePlan`, `Ground`,
  `Score`) with a strict decoder (`DisallowUnknownFields`, like `decodeResult`) and a probe answer checker for the pool.
- **Job payload** (H8/H9): `dataset_ids [id]`, `question`, `page 1`, `page_size 10`,
  `top_k 10`, `similarity_threshold 0.0`, `vector_similarity_weight 0.3`; nothing else, so `knn_num_candidates`
  2048, `rerank_id` none, `rerank_candidates_count` null, `highlight` false, `include_knowledge_compilation` true,
  `doc_ids` null. `10` and the covered rank are the fork's env defaults, kept as config keys (§3.4).
- **Goldens.** (a) Lab runtime, Python: over `harness/q1_fake_gateway.py` with the golden generator's model stubs, the
  probe worker's ranks equal the fork's own `evaluation_api._retrieve` (with domains and with `None`) and
  `coverage_api._retrieve` for the same requests (`testdata/probe_retrieve_goldens.json`); the pure frames equal the
  vendored functions on `testdata/probe_compute_goldens.json`. (b) Go: the probe Shell's frame for each golden case
  equals the checked-in frame (one shared file, both sides read it: `read_probe_request` accepts it, Go marshals it).

### 3.3 Q3: the probe pool

`fork_sidecar.probe` block (`workers`, `queue`, `startup_budget`, `timeout`, `max_rss_mib`, `endpoints`), parsed
like `validate`; requires `query` enabled (the gateway). Lab values: `workers 1`, `queue 2`, `startup_budget 120s`,
`timeout 120s` per call, `max_rss_mib 3072`, `endpoints ["model-egress:18080"]` (no reranker). Started in
`startForkRetrieval` after the query pool: same executable, `canonical_probe.py`, same gateway URL, registry, store,
catalog; its own start type announcing `fork-probe.v1` (H22c); its own Shell (`Probe: true`, `Endpoints` = probe
endpoints, `Timeout` = probe timeout). Stopped before the gateway. Memory: one more resident worker of about 1.5 GiB
in the `api` (H22b), gap G9. The interactive pool is never used by a job, and the probe pool is never used by a route. With `probe` absent, R2
and R6 answer 102 "lab refused fork_probe: coverage and evaluation need fork_sidecar.probe" (pinned, R-h); R3/R7 still
read persisted runs.

### 3.4 Q2/Q4: store root and persisted runs

- Config `fork_sidecar.eval_store.dir`, independent of `probe` (R4/R5/R8/R9/R10 need only the store). Without it,
  R2-R10 answer 102 "lab refused fork_eval_store: …" and `probe` cannot be enabled. With the fork's three env names as
  optional overrides (`feedback_path`, `gold_set_dir`, `artifact_gold_dir`); defaults
  `<dir>/eval_citation_feedback.jsonl`, `<dir>/gold_sets`, `<dir>/artifact_gold`, plus `<dir>/eval_runs`. The fork's
  tooling reads the layout unchanged with `EVAL_CITATION_FEEDBACK_PATH`, `GOLD_SET_DIR`, `ARTIFACT_GOLD_DIR`.
- Start-up check (U1): the directory exists, is writable, and is **not tmpfs** (`statfs` magic) → otherwise the API
  fails to start with a named error. This refuses H1's layout by name instead of losing data silently.
- Compose: one rw bind of a host directory to `/ragflow-go/eval-store` on `api` and `ingestor` (the abstain command
  writes S4/S5 from the ingestor, U11). Host path: operator question 1.
- Coverage constants as config with the fork's defaults: `coverage_top_k 10`, `coverage_max_queries 0`,
  `coverage_covered_rank 3`, `eval_top_k 10`. Dropped: `COVERAGE_CONCURRENCY`, `EVAL_CONCURRENCY` (pool capacity
  replaces them) and both TTLs (runs persist).
- Runs: one file per (dataset, user), `{"coverage": {<map>: run}, "evaluation": {<mode>: run}}`, each run the fork's
  job fields (`status`, `done`, `total`, `symbol_map`|`mode`, `started_at`, `finished_at`, `result`|`error`) plus
  `user_id`, which stays in the file and never reaches the R3/R7 answer. A new run for a key replaces the old one, as the fork's dict entry is replaced. At API start, every
  persisted `running` run becomes `error` "interrupted by a server restart" (no resume).

### 3.5 Q6: permissions and identity

| Route | Check (lab checker, H15) | Denial answer | Fork |
|---|---|---|---|
| R2 POST coverage, R6 POST evaluation | dataset `Use` (as the WP3 entries); the seam's `AccessibleE` runs again inside every retrieval (L29) | 102 "You don't own the dataset {id}." | `accessible` |
| R3 GET coverage, R7 GET evaluation | dataset `Read`, then the caller's own key | as above | none (own key only) |
| R4 GET gold_cases, R8 GET abstain_eval | dataset `Read` | as above | `accessible` |
| R5 PUT gold_cases | dataset **`Update`** (Q6 "gold writes") | as above | `accessible` |
| R9 POST citation_feedback | chat `Read`, session belongs to chat, session `Update` (the sibling thumb route) | 109 "No authorization." / 102 "Session not found!" | owner-only `_ensure_owned_chat` |
| R10 POST eval/citation_feedback | dataset `Read` (assumption, operator question 2) | 102 "You don't own the dataset {id}" (fork text, no period) | `accessible` |

- Denials keep the fork's code and text (HTTP 200): Q6 changes the predicate, not the wire WP10 and rf-chat read.
  The lab's `NormalizeHidden` envelope (H17) was the alternative; it would change the codes WP10 reads and still not
  fix rf-chat (HTTP 200 either way, enumeration surprise 8).
- Identity: `permission.UserIDFromContext`. Jobs are keyed `(user_id, dataset_id, symbol_map|mode)`; the auth
  `tenant_id` (`""`, H16) is never part of a key.
- Journal entries record `provenance.user_id` (the caller) and `provenance.tenant_id` = the **resource's** tenant
  (R10: the dataset row's; R9: the chat's), never the auth tenant. `captured_cases_for_dataset` does not copy
  provenance into cases, so R4 is unchanged by the two keys.

### 3.6 RC-a and RC-b (not inherited)

- **RC-a.** A probe query is retried only for lab transport failures: `worker_busy`, `worker_start`,
  `worker_memory`, `worker` (3 attempts, backoff 1 s, 2 s) and `worker_deadline` (2 attempts, so one probe costs at
  most two probe timeouts; G1). A fork error answer (code 100/102) is not retried; it counts as a failed query. A
  route **refusal** (for example `tag_kb_ids`, `model_endpoint`) and a `gateway` failure (a delegation or scope
  refusal, identical for every probe) end the job `error` with the message. Buckets per
  concept: `covered` if some successful query grounded at rank ≤ covered rank (definitive, failures elsewhere do not
  matter); `weak` if every query ran successfully and the best rank is > covered rank; `absent` if every query ran
  successfully with no grounding; **`unprobed`** otherwise (some query failed and no covered hit). Rows gain
  `failed_queries`; the result gains `summary.unprobed`, `buckets.unprobed` (sorted by concept) and
  `failed_queries` (total). Every concept `unprobed` → job `error` "every probe failed: <first failure>".
- **RC-b.** R10 coerces `citation_index` exactly as R9 does (Python `int()` semantics through `pyvalue.ParseInt` for
  strings, truncation for floats, bool as int) and answers 102 "citation_index must be an integer" for a list,
  object, unparsable string, NaN or ±Infinity. R9 gets the same for ±Infinity (H21's `OverflowError`).
- Evaluation keeps the fork's per-case `{question, error}` rows (an error was never scored as a miss there); retries
  apply to its retrievals too.

### 3.7 R9 lookup

The lab stores each answer's reference on its own assistant message (H18). R9 finds the assistant message by id and
indexes that message's `reference.chunks`, instead of the fork's `conv["reference"][(i-1)//2]`. On the two regular
layouts (with and without a prologue message) both select the same reference (pinned); on an irregular history
(deleted messages) the fork's arithmetic would pick another turn's reference. Named deviation D5. The question is the
nearest preceding user message, as the fork's builder does. R9 works on any chat stored in the lab's conversation
tables, fork or upstream.

### 3.8 Q5: abstain

R8 is ported (U6). The export and the A/B producer are ported as **operator commands** like the fork's scripts:
`ragflow_server --fork-abstain export --dataset <id>` and `--fork-abstain ab --dataset <id> --model <ref>`, run with
`docker exec` in the ingestor (it has the enrich gateway and sidecar runtime, H22). A new one-shot sidecar mode
`fork-abstain.v1` reuses the enrich adapters: `export` returns the candidates with previews for the dataset's DONE
documents and the merged record list computed by the vendored `persist_export` over the records Go sends (its file
I/O replaced at the crossing); `ab` runs `adjudicate_decisions_for_eval` and the metric and returns decisions and
`ab_result`. Go writes S4/S5 under the fork's lock. The VLM endpoint must be in `fork_sidecar.abstain.endpoints`
(lab: the chat stub only), else the command refuses `abstain_model_endpoint` before any call: no paid run is
reachable from lab config. The two scripts are vendored byte-equal (manifest). **U10 enumerates the crossings of both
scripts first** (reads, model resolution, writes, label carry-over); U11 is not briefed before that enumeration is
reviewed. Trigger surface (command, not route) is a reversible assumption: the fork has no route either.

### 3.9 Deviations from the fork (each named on the wire or in behaviour)

| # | Deviation | Decided by |
|---|---|---|
| D1 | Lab checker predicates (team members pass; R3/R7 now check Read; R5 needs Update; R9 team semantics) | Q6 |
| D2 | Runs persist and survive restarts; an interrupted run reads `error` (fork: `none`) | Q2 |
| D3 | Coverage `unprobed` bucket, `failed_queries`, all-failed → `error` | Q3/RC-a |
| D4 | R10 malformed `citation_index` → 102; R9/R10 ±Infinity → 102 | RC-b |
| D5 | R9 reference by message id | §3.7 |
| D6 | Journal ids unique per process (`fb-<ms>`, bumped to last+1 under the append mutex); entries carry `provenance.user_id`/`tenant_id` | Q6; restore-script id conflicts |
| D7 | Managed gold write locked and fsynced; JSON written without `indent=2` | durability (enumeration surprise 6) |
| D8 | Probe concurrency = probe pool capacity (fork: 8/4 per job, unbounded across jobs) | Q3 |
| D9 | Eval rows sorted stably in case order (fork: completion order); means summed in case order | determinism |
| D10 | Tag datasets: coverage and evaluation end `error` with the route's `tag_kb_ids` refusal (fork serves them) | WP3 scope, gap G2 |

## 4. Units

Each implementer brief opens with the hard facts above, starts with CodeGraph impact on the symbols it changes, and
uses `GO_LAB_BUILD=… bash docker/go-lab-test.sh <pkgs>` for Go and the README commands for the sidecar. Pins are
mutation-tested per §5.

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| **U1** store root + config + compose | `fork_sidecar.eval_store` and `fork_sidecar.probe`/`abstain` parse (strict, like `parseForkValidate`); store-root check (exists, writable, not tmpfs); compose rw bind on api and ingestor; lab config values | H1-H3 | config + compose diff, config tests | tmpfs or missing dir → API start fails with `eval_store` named error; a config test fails → stop U5/U8 |
| **U2** `pyvalue.Equal` | Python `==` over `JSONLoads` values (`1 == 1.0 == True`, dicts by key set, lists elementwise, big ints, NaN ≠ NaN) | H19 | pyvalue diff + table test | a cell disagrees with CPython → U6 does not start |
| **U3** probe worker (Python) | `canonical_probe.py`, `isolate("probe")`, `read_probe_request`, `Worker.retrieve` keyword args, the four pure frames, `PROBE.md` (QUERY.md gains a pointer), manifest entries for any copy; goldens (a) and the shared frame file | §3.2, H6-H14 | sidecar diff, goldens, tests | a golden differs from the vendored function → stop (no Go unit consumes the contract); query-mode suites must stay green unchanged |
| **U4** route legs + probe client (Go) | `FrameLegs`, `Shell.Probe`, `RetrieveLegs` (`LegsAnswer` with `*pyvalue.Dict` chunks), `legs_scope`/`legs_required`, `route.Probe` frames (JSONDumps encoding) + checker, probe start type | U3 frame file | `route`, `retrieval` diff | **gate**: `TestGoldens`/`TestGoldenClassification`/`TestAuthGoldens` byte-identical and all `assertFrame` users green; else stop |
| **U5** probe pool wiring | second `worker.Pool` + Shell in `startForkRetrieval`; `forkGateway.probe`; stop order | U1, U4 | server diff | probe enabled without query → start error; pool start failure → API start fails (as the query pool) |
| **U6** stores (Go, `internal/forkeval/store`) | S1 append, R9/R10 builders (+RC-b), S2 read/write, gold union, abstain reads, run store + start-up sweep; Python-generated goldens (`vision_sidecar/harness/wp9_store_goldens.py` → `testdata/wp9_store_goldens.json`, a Python test re-derives it from the vendored functions) | U1, U2 | package + goldens | a golden cell differs → that function goes back alone |
| **U7** symbol scope (Go) | `DetectSymbolDomains(kb)` (parser_config, then the doc-meta `domain` read through Go's Qdrant client on the tenant's `ragflow_doc_meta_<tenant>`, the S27 shape), `SelectSymbolMap` with the fork's messages (Python list repr via `pyvalue.Repr`), name→path with later-dir override | H10, H13 | package + golden from the vendored functions over the fake gateway's doc-meta fixture | doc-meta read error → detection error (job `error`), never `None` |
| **U8** job runner (`internal/forkeval/jobs`) | registry keyed `(user, dataset, map\|mode)`, one running per key; server-lifetime context (never the request's); scheduler capped at probe capacity; `symbol_maps` check at job start against Go's names; coverage loop with RC-a; eval loop (domains once per run); persistence via U6 | U4, U5, U6, U7 | package | a job's own failure → that run `error`, other jobs continue; scheduler or store failure → the run `error` with the cause |
| **U9** routes | handlers + router for R2-R10 (R1 exists); bodies decoded with `pyvalue.JSONLoads` (Python `json.loads` value domain, as the route's `decodeBody`); §3.5 checks; R9 as a `ChatSessionService` method | U6, U7, U8 | handler/router/service diff | per-route pins; a handler never answers code 0 on a refused write |
| **U10** abstain enumeration | crossings of `export_abstain_candidates.py` and `run_abstain_ab.py` (fork) against the enrich adapters: reads, model resolution, writes, label carry-over, `lane_off` | fork scripts, H22 | enumeration doc, reviewed by sol | a crossing without an adapter → named in the doc as a decision for U11 |
| **U11** abstain producers | vendor the two scripts; `fork-abstain.v1` one-shot mode; `--fork-abstain export\|ab`; endpoint guard; S4/S5 writes | U10 reviewed, U1, U6 | sidecar + cmd + forkeval diff | endpoint not allowed → refused before any call; worker failure → no write |
| **U12** pins, docs, invariant | §5 mutation pass; L43 in `go_lab_rebase_prompt.md`; ledger entry; register sweep (G3) | U3-U9, U11 | docs + mutation record | a pin surviving its mutant → the owning unit goes back alone |
| **U13** acceptance (integration, lab) | §6 cells after deploy | U12, lab idle | recorded run | lab busy → wait; a red cell → UNIT/VERDICT record against its unit |

## 5. Pin table (one pin per input-shape cell; each mutation-tested)

### Wire and probe worker (U3, U4)

| Pin | Input shape | Mutant it must kill |
|---|---|---|
| W1 | every existing route golden (`Serve`) and every `assertFrame` frame | `legs` emitted with defaults (`omitempty` dropped) |
| W2 | query worker + frame with `legs` | query mode accepts `legs` |
| W3 | probe worker + `retrieve` without `legs` | missing legs defaulted |
| W4 | `legs {null, false}` vs fork `coverage_api._retrieve` (golden) | `retrieval_by_children` still applied; expansion applied on null |
| W5 | `legs {["d"], false}` vs fork `evaluation_api._retrieve` with `{"d"}` (golden) | expansion skipped; `symbol_domains` not passed (alias leg off) |
| W6 | `legs.symbol_domains` = `[]`, unsorted, duplicate, non-str | accepted |
| W7 | job payload through the real `Shell.RetrieveLegs` with a fake Worker → frame: page 1, size 10, threshold 0.0, weight 0.3, knn_top_k 10, candidates 2048, rerank null, rcc null, highlight false, compilation true, doc_ids null | threshold left at the 0.2 default; `top_k` left at 1024 |
| W8 | `RetrieveLegs` on the interactive Shell; `Retrieve` on the probe Shell | either accepted |
| W9 | pure frames on a query worker | answered instead of `fatal frame_type` |
| W10 | `ground`: ASCII word boundary (`"yin"` in `"yin-yang"`, not in `"yinyang"`), casefold (`"ß"`/`"SS"`), single non-ASCII exact (`"Ω"` vs `"ω"`), multi-char non-ASCII, content key precedence, branch fallback | Go-side or ASCII-only `\w` |
| W11 | `score`: the vendored page-scoring test cases (page span, wrong page, region, unpaged, negatives) | scoring on doc only |
| W12 | `coverage_plan`: same-stem overlay vs later-dir override, `max_queries` 0/2, vocabulary gaps, unknown map | override applied to the lexicon (or overlay to the file resolution) |
| W13 | `symbol_maps` names ≠ Go's names | job runs anyway |
| W14 | a chunk with `1.0`, a big int and non-ASCII text sent to `ground`/`score`: the frame bytes equal `JSONDumps` of the worker's values | `encoding/json` of `Native` maps (float kind lost) |

### Stores (U6)

| Pin | Input shape | Mutant |
|---|---|---|
| S1 | one entry with non-ASCII text, a float page, a big-int page: the line equals `json.dumps(entry, ensure_ascii=False)` | `encoding/json` (sorted keys, HTML escapes) |
| S2 | 32 concurrent appends | duplicate ids; interleaved lines |
| S3 | append: flock taken, file fsynced, dir fsynced (fs seam) | either fsync removed |
| S4 | R9 builder: verdict `" Wrong "`; `missing` without index (`citation {}`); index missing for `wrong`; out of range; index `true`/`3.7`/`" 3 "`/`"3.0"`/`[1]`/`Infinity`; figure label only/both; `correct` with/without doc; page from `page_num` list, `"12"`, positions; excerpt `[ID:2]` and `[2]` lines; truncation at 800/2000 code points | each branch dropped or reordered |
| S5 | R10 builder: `citation_index` `[1]`, `{}` → 102 (RC-b); question `"  "`; page `{"x":1}` stored verbatim; `dataset_id` absent | TypeError path answers 100; page normalized |
| S6 | both builders record `user_id` and the resource tenant | auth tenant `""` recorded |
| S7 | union: managed only; captured only; both (managed wins scalars, lists unioned, `{"page": 1}` vs `{"page": 1.0}` deduplicated); `turns` key; corrupt managed → `[]`; partial journal line skipped; other dataset's event; `missing` with `citation {}`; `correct` without doc | Go `==` instead of `pyvalue.Equal`; managed loses on scalars |
| S8 | R5 write: `source` stripped, keyless case dropped, id `"../x"` → `x`, `""` → `unknown`; lock + rename | path not sanitised; write without lock |
| S9 | R8: no files → zeros/null; invalid label counted; corrupt S4 or S5 → code 100 with the fork's message | corrupt read as empty |
| S10 | runs: write/read per user; `running` at start-up → `error` "interrupted…"; two users isolated | sweep skipped; key by auth tenant |

### Symbol scope (U7)

| Pin | Input shape | Mutant |
|---|---|---|
| D1 | `symbol_domain` `"TCM "`, `["tcm","music"]`, unknown, non-str, list with non-str | lower/strip dropped; unknown kept |
| D2 | no KB domain; doc meta `domain` str and list values | meta fallback skipped |
| D3 | nothing resolves → `None` | `[]` or all maps |
| D4 | selection one/none/several: exact fork messages incl. Python list repr | message text differs |
| D5 | name in both dirs → later dir's file; unknown name → 102 "Unknown symbol_map '…'. Available: [...]" | earlier dir wins |
| D6 | doc-meta read fails | treated as `None` |

### Jobs (U8)

| Pin | Input shape | Mutant |
|---|---|---|
| J1 | hit at rank 2 on the first query | further queries still run |
| J2 | all queries succeed, best rank 7 → `weak` | |
| J3 | all succeed, no hit → `absent` | |
| J4 | one query fails after retries, others no hit → `unprobed`, `failed_queries 1` (RC-a) | failure bucketed `absent` |
| J5 | one query fails, another hits at 2 → `covered` | covered demoted |
| J5b | one fails, another hits at 7 → `unprobed` | `weak` |
| J6 | `worker_busy` twice then success → normal bucket | busy counted as failure without retry |
| J6b | `worker_deadline` twice → failed query (no third attempt); `gateway` once → job `error` | deadline retried 3×; gateway retried |
| J7 | fork error 100 → not retried, counted | retried |
| J8 | refusal `tag_kb_ids` → job `error` with the message | probes continue |
| J9 | every concept fails → job `error` | `done` with all `unprobed` |
| J10 | second POST for a running key → progress, no second job | second job started |
| J11 | request context cancelled after POST → job continues | job bound to the request ctx |
| J12 | eval: retrieval failure → `{question, error}`, counted in `n`, not in means | error scored 0 |
| J13 | eval: no positive cases; turns-only cases → the fork's two notes | |
| J14 | eval: domains detected once per run (detector call count 1) | per case |
| J15 | means with a `round(…, 3)` tie (0.0625 → 0.062) | half-up rounding |
| J16 | scheduler: two jobs never exceed probe capacity in flight | uncapped |

### Routes (U9)

| Pin | Input shape | Mutant |
|---|---|---|
| R-a | each route × {allowed, denied} per §3.5 (R5 with a Read-only user denied; R3/R7 non-reader denied; R9 chat denied → 109) | check removed or wrong operation |
| R-b | two users, same dataset, same map → two jobs | key by tenant `""` |
| R-c | R2 body: none, invalid JSON (silent → `{}`), `""`, unknown, known | invalid JSON answers 400 |
| R-d | R3 without map → the caller's most recently started run (memory or persisted) | another user's run |
| R-e | R6 `mode` `"x"` → 102 "Only mode='retrieval' is available so far." | |
| R-f | R9: session of another chat → 102 "Session not found!"; reference by message id with and without prologue = fork arithmetic | index arithmetic |
| R-g | R10: `dataset_id` missing → 102 "`dataset_id` is required." | |
| R-h | `probe` absent → R2/R6 named refusal, R3/R7 serve persisted runs; `eval_store` absent → every WP9 route refuses | job started without a pool; routes write to a default path |

## 6. Acceptance cells (integration tier, lab, after deploy; no paid call)

Throwaway fork dataset with one parsed PDF; local Jina embedding through the egress forwarder; no reranker; scripted
chat stub for any LLM.

- **A-cov:** an operator test map with two concepts, one present in the PDF and one absent; `POST`/`GET coverage`
  until `done`: present concept `covered`, absent concept `absent`, `failed_queries 0`; API log shows probe-pool calls
  only, no interactive-pool call.
- **A-eval:** one managed gold case (R5) and one captured `correct` verdict (R10); `POST`/`GET evaluation`: both cases
  scored, `mean_doc_recall` 1.0 on the present document.
- **A-restart:** recreate the API after A-eval; `GET evaluation` returns the persisted `done` run; the journal and
  gold file survive (store on the bind mount).
- **A-r9:** one stub-bound chat turn over the dataset, then R9 `correct` on citation 0: the journal line names the
  turn's document and the caller.
- **A-abstain:** export on the dataset (record count = candidates), one label edited, A/B with the stub as IMAGE2TEXT:
  S5 written, R8 shows both.
- Post-deploy smoke (CLAUDE.md): one `/retrieval` per test dataset; log scan `byte drift|traceback|panic`.

## 7. Rebase invariant L43 (or the next free number) and docs

L43: fork evaluation, coverage and feedback.
- Jobs retrieve only through the probe pool (`canonical_probe.py`, `fork-probe.v1`) via `Shell.RetrieveLegs`; the
  interactive pool and `Serve` never carry `legs`, and query-mode code paths are unchanged.
- The legs are the fork evaluation's: expansion + `symbol_domains` iff domains resolved, no `retrieval_by_children`.
- Fork stores live under `fork_sidecar.eval_store.dir` (never tmpfs) in the fork's layout; Go is their only writer.
- RC-a: a failed probe never reads as `absent`/`weak`.
- Rule for upstream changes: an upstream evaluation feature (EE `evaluation_*` tables) stays unused for fork datasets
  (Q4).

Docs: `PROBE.md` (new), pointer in `QUERY.md`, `CANONICAL.md` mode list, `vision_sidecar/README.md` test list, ledger;
`go_lab_rebase_prompt.md:2257` lists `LONG_LIVED_MODES` inside an existing invariant and gains `PROBE_MODE`.

## 8. Wire changes WP10 must know (enumeration §8 is otherwise the contract)

1. Coverage result: `summary.unprobed`, `buckets.unprobed[]`, row `failed_queries`, top-level `failed_queries`.
2. R3/R7 after a restart answer the persisted run; an interrupted run answers `status: "error"`.
3. R3/R7 refuse a non-reader with 102 (fork: no check).
4. R10 malformed `citation_index` answers 102 (fork: 100).
5. Coverage/evaluation of a tag dataset answers `status: "error"` with the route's refusal text.
Everything else keeps the fork's fields, codes and messages.

## 9. Gaps (binding on the next step)

- **G1** Capacity: one probe worker serialises a coverage run (hundreds of retrievals); duration unmeasured. Size in
  U13 and WP14.
- **G2** Tag datasets are not evaluated or probed (D10) until the route serves `tag_kb_ids`.
- **G3** Register sweep (same session as U12): RC-a and RC-b go to `production_bug_register.md` with prod fix steps;
  also rf-chat caches refused R10 verdicts and shows empty history on a refused R4 because it reads only the HTTP
  status (enumeration surprise 8; fork and lab alike).
- **G4** A map file added after the probe workers start is not admitted (as answer mode); the `symbol_maps` check
  turns it into a job error until the pool restarts. The fork itself caches the lexicon per process (H10).
- **G5** Stored reference keys (`display_image_id` vs `image_id`, A2 97) are unverified on a lab row; A-r9 checks one.
- **G6** `_resolve_kb_embedding_model_config` (fork evaluation's model resolution) is assumed equal to the route's
  `kbEmbedding` (WP3); U3's goldens use the route's resolution, and U13 compares one probe against `/retrieval`.
- **G7** The fork's own `test/benchmark` answer evaluation (LLM judge) stays out of WP9 (enumeration surprise 9).
- **G9** Memory: the probe pool adds about 1.5 GiB resident to the `api` (H22b); not sized against the 12 GiB limit
  or the host measurement of `682f3f8af`. The `busy` retry path is pinned with fakes only (J6); no acceptance cell can
  force it while the scheduler caps in-flight calls at pool capacity.
- **G8** The 94 production feedback events are not migrated (recorded decision); copying the file into the store
  root is an ops step.

## 10. Open questions (operator decisions only)

1. **Store host path.** The bind source for `fork_sidecar.eval_store.dir` (proposed
   `/home/jo/rf/ragflow-go-lab/eval-store`, owned `0:1000`, mode 0750, backed up with the lab data).
2. **R10 and R9 permission level.** Q6 says "gold writes need dataset write permission". This design reads R5 as the
   gold write and the feedback routes as capture: R10 needs dataset `Read`, R9 chat `Read` + session `Update`. Captured
   verdicts do enter the dataset's gold set (enumeration §3). Require dataset `Update` on R10 (and on the cited
   dataset for R9) instead? Recommendation: `Read`, because rf-chat's end users flag through one service key and
   every entry now records the user.

## 11. Review route

- This design: sol (operator rule 2026-11-05: plans and other prose go to the standard reviewer, never astra). Two
  rounds maximum; round two ends with the remaining risk.
- U10 (enumeration): sol.
- Code: sol per unit diff; **astra once, narrowly**, on (a) the U3+U4 wire diff (legs, probe frames, Serve
  byte-identity) and (b) the U8 runner (scheduler, retries, server-lifetime context, run-file locking). Every brief
  carries the hard-facts block and requires an "Impact checked" section.

## 12. Unit dependency graph

```
U1 ─────────────┬──────────────► U5 ──┐
U2 ──► U6 ──────┼──────────────────── ├──► U8 ──► U9 ──┐
U3 ──► U4 ──────┴──► U5               │               ├──► U12 ──► U13
U7 ───────────────────────────────────┘               │
U10 ──(reviewed)──► U11 ◄── U1, U6 ───────────────────┘
```

- In parallel from the start: U1, U2, U3, U7, U10.
- U4 reads U3's frame file; U5 reads U1's config and U4's Shell; U6 reads U1 (paths) and U2 (`Equal`).
- U8 reads U4/U5 (probe Shell and client), U6 (stores), U7 (domains, selection).
- U9 reads U6 (R4/R5/R8/R9/R10), U7 (R2 selection), U8 (R2/R3/R6/R7).
- U11 reads U10 (reviewed), U1 (store root, abstain block), U6 (S4/S5 locking helpers).
- U12 reads U3-U9 and U11; U13 runs after deploy.
