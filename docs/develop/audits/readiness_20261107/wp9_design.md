# WP9 design v2.1: evaluation, corpus coverage, gold set, citation feedback

v2.1: sol r2 folded; reviews closed (`review_wp9_design_r2.md`, N1-N6, X1, X2, each re-checked against source;
none rejected; coordinator decisions of 2026-11-10 applied).
v2: review r1 (sol) folded (`review_wp9_design_r1.md`, F1-F12, each re-checked against source before folding; none
rejected). Coordinator decisions taken as operator defaults: store host path `/home/jo/rf/ragflow-go-lab/eval-store`
(0:1000, 0750, in the lab backups); R9/R10 need dataset Read, the gold-case PUT needs Update.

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
| H22d | `Pool.Start()` returns nothing: it launches the slots in the background, and a failed spawn is logged and retried with backoff. Only `NewPool` config errors fail API start-up; requests before a worker is ready wait within their own deadline | `pool.go:185-216`; `fork_retrieval.go:163-185` |
| H22e | Per-pool RSS kill caps in the `api` today: query 3072 + admit 2240 + validate 128 + answer 3456 (default) = 8896 MiB, against `mem_limit: 12g` (12288 MiB); `/tmp` (1 GiB) and `logs` (256 MiB) tmpfs pages are charged to the same cgroup | `service_conf.go-lab.yaml:92-125`; `compose.go-app.yml:17-21` |
| H22f | The fork never fails detection on a doc-meta read: `get_flatted_meta_by_kbs` catches every exception and returns `{}`, and `_detect_symbol_domains` also catches and falls through to `None`. `known_domains` are the stems of map files that **parsed** (a load failure is logged and skipped) | `vendor/api/db/services/doc_metadata_service.py:1004-1006`; `vision_pipeline.py:155-166`; `symbol_lexicon.py:378-380,1092-1102` |
| H22g | Every probe-frame decode runs `finite_tree` (non-finite numbers → `boundary`), while R5 bodies decoded with `pyvalue.JSONLoads` accept `NaN`/`Infinity` | `canonical_query.py:88-93`; `pyvalue/json.go:131` |
| H23 | Tests: Go via `bash docker/go-lab-test.sh <pkgs>` with `GO_LAB_BUILD` (offline builder, `--network none`); sidecar per `vision_sidecar/README.md` (host pytest on named files only, pyright lab config, `vendor_tool.py verify`, the lab-image unittest suite) | `docker/go-lab-test.sh:1-30`; `.claude/CLAUDE.md` |

## 2. Impact checked

CodeGraph CLI from `/home/jo/rf/ragflow_go`. Serena was not needed: no symbol the design changes is reached through a
callback or method value (the one setter family, `SetForkRetrieval`, is not extended; the job runner holds the probe
Shell directly). The r1 reviewer additionally ran Serena on the `CheckResult` callback assignment
(`fork_retrieval.go:177`): the probe pool's own checker is a new assignment there, `CheckResult` is untouched.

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
| S1 `eval_citation_feedback.jsonl` | W1 R9 handler, W2 R10 handler (both Go, U6). Fork `restore_citation_feedback.py` is not vendored and has no lab caller | the fork's `flock` on the file itself, `O_APPEND`, fsync file then directory (H20); process mutex for ids (D6) | U6 gold union (R4, eval job); fork tooling via `EVAL_CITATION_FEEDBACK_PATH` |
| S2 `gold_sets/<safe id>.json` | R5 only (Go, U6) | **new**: `flock` on `gold_sets/<safe id>.lock` + temp file + fsync + rename + fsync dir (fork had none, H20) | U6 union |
| S4 `artifact_gold/<id>.json` | abstain export command (Go, U11); **a human label editor** editing the file by hand (the fork's documented labelling path, enumeration §3 S4; `set_label` has no caller) | export: the fork's `<id>.lock` + `flock` held from reading the prior records, through the worker's discovery and merge, to the replace (D14, D15); temp + fsync + replace. The human editor takes no lock (fork alike); nothing can enforce a window against a text editor, so "edit labels only while no export runs for that dataset" is a **runbook rule** (U11), and an edit saved inside an export's window can be lost, as in the fork | R8, A/B command |
| S5 `artifact_gold/<id>.abtest.json` | A/B command (Go, U11) | as S4 | R8 |
| S6/S7 `eval_runs/<safe id>/<user id>.json` (new, Q2) | job runner only (Go, U8): on start (`running`), on progress checkpoints, on finish, and the start-up sweep. Jobs for different maps or modes of one user and dataset share the file | `flock` on the run file's `.lock` around **read-modify-write of one entry** (sibling entries are re-read under the lock, never overwritten from memory) + temp + fsync + rename | R3, R7 |

No Python process writes any of these. Every program writer is a Go handler or command the units below list; the one
human writer is S4's label editor. A guard that fails a write fails only that request or job.

## 3. Decisions

### 3.1 Python/Go split (decided per function)

| Function | Where | Why |
|---|---|---|
| Retrieval with the symbol legs (expansion, Dealer alias leg, no `retrieval_by_children`) | probe worker (`retrieve` + `legs`) | Q1; `SymbolLexicon` is Python only |
| `ground_rank`, `_chunk_docs`/`_score_retrieval` (+ helpers) | probe worker, pure frames `ground`, `score` | Unicode `\w`, `casefold` (H14): a Go port cannot be exact |
| `load_symbol_map_probes`, `load_symbol_map_vocabulary_gaps`, name→path (`_available_symbol_maps`) | probe worker, pure frame `coverage_plan` | lexicon parse |
| `_detect_symbol_domains`, `select_symbol_map` | **Go** (U7), golden-pinned against the vendored functions; `known_domains` and the available map names come **from the probe worker** (`symbol_maps` frame), never from Go's file listing | the worker has no SQL and no doc-meta read in query isolation (H12); selection's 102 messages are on the wire; an unparsable map file is a file but not a domain (H22f) |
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
  `read_probe_request` pops and validates `legs` (exact keys), then calls the unchanged `read_request` on the rest.
  `symbol_domains` empty, non-str, unsorted or duplicate, or `retrieval_by_children` not a JSON bool (`0`, `"false"`,
  `null`) → `boundary` `legs`. The worker passes `set(symbol_domains)` (the fork passes a
  set), expands the question with `_expand_query_with_symbols` iff the list is non-null, and skips
  `retrieval_by_children` when false; `vector` is still popped. `rank_feature` stays `None` (tag datasets are refused
  by the route before the worker, H6/WP3 F10).
- **Query mode** is unchanged in code: a frame carrying `legs` is refused by the existing exact-key check (H6). Pinned.
- **Pure frames (probe mode only)**; query mode answers them `fatal frame_type` as today:
  - `symbol_maps` → `{"maps": [{"name", "sha256"}], "available": [names], "known_domains": [sorted]}`: the admitted
    map files in loader order, the fork's `_available_symbol_maps()` names (files, later dir wins), and
    `get_symbol_lexicon().known_domains` (maps that parsed). Go's detection and R2's name check use these two lists.
  - `coverage_plan {symbol_map}` → `{"probes": [{"concept","queries","terms"}], "vocabulary_gaps": {surface: [owners]}}`,
    or `{"unknown": true}`.
  - `ground {chunks, terms}` → `{"rank", "term", "branch"}` (`ground_rank`).
  - `score {case, chunks}` → the row of `_score_retrieval(case, _chunk_docs(chunks))`. Go sends only the fields the
    scorer reads: `case = {question, gold_citations, negatives}`, **each citation projected to `{doc, page, region}`**,
    and per chunk the keys `_chunk_docs` reads (`docnm_kwd`/`document_name`, `doc_id`/`document_id`,
    `page_num`/`page_num_int`/`page`, `positions`/`position_int`, `image_id`/`img_id`; U3 fixes the list from the
    source). A stored case can carry `NaN`/`Infinity` (R5 decodes with `JSONLoads`, H22g). Go normalises the three
    citation fields with the conversions `_gold_citations` applies (`evaluation_api.py:66-88`), so the frame stays
    finite and the scorer sees the same values: a **NaN page** → `null` (the fork's `int(nan)` `ValueError` → `None`);
    a **non-finite doc or region** → its Python `str()` form (`"inf"`, `"-inf"`, `"nan"`), which the fork then lower-
    cases and scores. Only a **±Infinity page** short-circuits: `int(inf)` raises `OverflowError`, which
    `_gold_citations` does not catch, so the fork's row is `{question, error: "cannot convert float infinity to
    integer"}` whatever the chunks are; Go records that row without sending a frame. Golden cells W15a-W15d.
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

Phase A review r1 (2026-11-11, recorded in `wp9_mutation.md` "Review r1"): `probe.workers` is at most 1, refused above
at config parse; the §3.3a cache tags an answer with the generation of the worker that gave it, which names that
worker only in a one-worker pool. Raising it needs the cache keyed per worker first.

`fork_sidecar.probe` block (`workers`, `queue`, `startup_budget`, `timeout`, `max_rss_mib`, `endpoints`), parsed
like `validate`; requires `query` enabled (the gateway). Lab values: `workers 1`, `queue 2`, `startup_budget 120s`,
`timeout 120s` per call, `max_rss_mib 2048`, `endpoints ["model-egress:18080"]` (no reranker). Started in
`startForkRetrieval` after the query pool: same executable, `canonical_probe.py`, same gateway URL, registry, store,
catalog; its own start type announcing `fork-probe.v1` (H22c); its own Shell (`Probe: true`, `Endpoints` = probe
endpoints, `Timeout` = probe timeout). Stopped before the gateway. The interactive pool is never used by a job, and
the probe pool is never used by a route except through the detached `symbol_maps` fetch R2 and R3 share (§3.3a). With `probe` absent, R2
and R6 answer 102 "lab refused fork_probe: coverage and evaluation need fork_sidecar.probe" (pinned, R-h); R3/R7 still
read persisted runs.

**Memory budget (F11).** The caps are RSS kill thresholds, not reservations. With the probe at 2048 MiB the caps sum
to 8896 + 2048 = 10944 MiB (H22e), leaving 1344 MiB of the 12288 MiB `mem_limit` for the Go API process and charged
tmpfs pages (up to 1280 MiB if both tmpfs were full). The probe cap is set at 2048, not the query's 3072, because a
probe worker serves no reranker and only 10-chunk pages; U3 records its `ready` RSS and U13 its peak. **U13 measures**
the api cgroup's peak (`memory.peak`) during A-cov with one interactive `/retrieval` and one stub chat turn in flight.
Failure state: a peak above 11264 MiB (`mem_limit` − 1 GiB) or any OOM kill → U13 red against U5; the operator then
chooses between raising the api `mem_limit` and lowering pool caps (operator question 1). Gap G9 is owned by U13.

### 3.3a Probe readiness (F3)

The pool starts asynchronously (H22d), so a probe worker that never becomes ready does not fail API start-up. The
design does not add an API start gate (the store routes must stay up); it gates **each use**, and it never queues a
gate behind a running probe (N1):
- **Cached `symbol_maps`.** A probe worker's admitted map files and its lexicon are fixed for the life of its process
  (H10, H11, G4). U5 gives the probe pool a **worker generation** counter, incremented each time a worker reaches
  `ready`. Go caches the last `symbol_maps` answer with the generation it was fetched under, and fetches again only
  when the generation has changed (or nothing is cached). R2 and job start read the cache; with a valid cache they make
  no probe call at all, so a job holding the one worker never delays them.
- On a cache miss the fetch goes through the pool like any frame. `worker_busy` is **transient everywhere**: the
  fetch retries it (backoff 1 s, 2 s, 4 s, …) until its own deadline, never answering "not ready" because of it.
  Bounds: the probe `startup_budget`, both for the job gate's fetch and for the detached, single-flight fetch that R2
  and R3 share (`SymbolMapsCache.Await` / `RefreshAsync`, run on the probe pool's lifetime and never on a request
  context, RC-237 (c)). A request that ends while a probe call is in its exchange would kill the pool's only worker.
  R2 waits up to 30 s for that fetch.
- **Job start:** when the fetch's deadline passes without an answer (`worker_start`, `worker_deadline`, or only
  `worker_busy` until the deadline), the run ends `error` "probe workers not ready: <last code>" before any retrieval,
  with `done 0`; no concept is bucketed.
- **R2:** waits up to 30 s for the detached fetch (it joins one in flight); when the fetch fails, or is still running at 30 s, 102 "lab refused fork_probe: probe workers not ready" and no job is
  created. The fork's order (maps → detection → name check → running key, `coverage_api.py:216-258`) is kept: with
  a valid cache, a second POST for a running key answers that job's progress at once. R6 starts its job and lets the
  job's own gate decide.
- **Mid-job worker loss (N6):** once any worker has been ready, the pool answers each call only at its own deadline
  (`pool.go:330-353`), so a dead, non-respawning worker costs two probe timeouts per query. The runner therefore
  **aborts a run after 5 consecutive transport failures** (`worker_deadline`, `worker_start`, `worker_memory`,
  `worker`, `worker_busy` after its retries; any success resets the count): the run ends `error` "probe workers
  unavailable: <last code>", keeping no partial buckets (a run with unknown remaining concepts is not `done`).
Pins R-i (R2 miss), R-j (R2 while a job holds the worker), J10 (second POST, cached), J18 (job gate), J19 (abort),
separate from the config error of R-h.

### 3.4 Q2/Q4: store root and persisted runs

- Config `fork_sidecar.eval_store.dir`, independent of `probe` (R4/R5/R8/R9/R10 need only the store). Without it,
  R2-R10 answer 102 "lab refused fork_eval_store: …" and `probe` cannot be enabled. The fork's three env names map
  to optional overrides (`feedback_path`, `gold_set_dir`, `artifact_gold_dir`), **confined under the root** (F2): each
  is a relative path, cleaned, that must stay inside `dir` (no absolute path, no `..` escape, no symlink leaving the
  root); anything else is a config error at start. Defaults `<dir>/eval_citation_feedback.jsonl`, `<dir>/gold_sets`,
  `<dir>/artifact_gold`, plus `<dir>/eval_runs` (not overridable). Confinement keeps one filesystem for all stores and
  one view for `api` and `ingestor`. The fork's tooling reads the layout unchanged with `EVAL_CITATION_FEEDBACK_PATH`,
  `GOLD_SET_DIR`, `ARTIFACT_GOLD_DIR` pointed at the same places.
- Start-up check (U1): the root exists, is writable, and is **not tmpfs** (`statfs` magic); every effective path
  (the journal's directory and the three directories) resolves inside the root and is checked the same way. Otherwise
  the API (and the abstain command) fails to start with a named error. This refuses H1's layout by name instead of
  losing data silently. Pins C1-C3.
- Compose: one rw bind of `/home/jo/rf/ragflow-go-lab/eval-store` (owned 0:1000, mode 0750, in the lab backups;
  coordinator default 2026-11-10) to `/ragflow-go/eval-store` on `api` and `ingestor` (the abstain command writes
  S4/S5 from the ingestor, U11).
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
| R9 POST citation_feedback | chat `Read`, session belongs to chat, session `Update` (the sibling thumb route), **then, when `citation_index` is set, dataset `Read` on the cited chunk's dataset** (`kb_id`/`dataset_id` of the resolved chunk, F1), checked after the entry is built and before the append | 109 "No authorization." / 102 "Session not found!" / 102 "You don't own the dataset {id}" | owner-only `_ensure_owned_chat`, no dataset check |
| R10 POST eval/citation_feedback | dataset `Read` (coordinator default 2026-11-10) | 102 "You don't own the dataset {id}" (fork text, no period) | `accessible` |

R9 without `citation_index` (verdict `missing`) writes `citation: {}` and joins no dataset's gold set (enumeration §3),
so no dataset check applies. A cited chunk with an empty dataset id joins no gold set either and is appended as the
fork does.

- Denials keep the fork's code and text (HTTP 200): Q6 changes the predicate, not the wire WP10 and rf-chat read.
  The lab's `NormalizeHidden` envelope (H17) was the alternative; it would change the codes WP10 reads and still not
  fix rf-chat (HTTP 200 either way, enumeration surprise 8).
- Identity: `permission.UserIDFromContext`. Jobs are keyed `(user_id, dataset_id, symbol_map|mode)`; the auth
  `tenant_id` (`""`, H16) is never part of a key.
- Journal entries record `provenance.user_id` (the caller) and `provenance.tenant_id` = the **resource's** tenant
  (R10: the dataset row's; R9: the chat's), never the auth tenant. `captured_cases_for_dataset` does not copy
  provenance into cases, so R4 is unchanged by the two keys.

### 3.6 RC-a and RC-b (not inherited)

- **RC-a.** Each probe retrieval's outcome falls into one of three classes (F5):
  - **Transient, retried** (3 attempts, backoff 1 s, 2 s): the lab transport failures `worker_busy`, `worker_start`,
    `worker_memory`, `worker`; `worker_deadline` (2 attempts, so one probe costs at most two probe timeouts; G1); and
    **a retrieval exception inside the worker** (the result frame's `error`, rendered by the route as code 100: an
    embedding call, a Qdrant read through the gateway, a vision call). After the last attempt the query counts as
    failed.
  - **Identical for every probe, ends the job** `error` with the message, never retried (N2): every answer the route
    produces before the worker (validation 102, `Dataset not found!`), every route **refusal** (`tag_kb_ids`,
    `model_endpoint`, …), a `gateway` failure (a delegation or scope refusal), and a request/config `boundary`
    (`kb_scope`, `object_scope`, `vision_model_ref`, `tenant_order`, `legs`, `request_invalid`, … — the frame or the
    delegation, not the data).
  - **Data-dependent, counted per probe** (N2): an output boundary of one retrieval (`output_nonfinite`,
    `output_encoding`, `output_type`, `output_limit`, QUERY.md "result"). Coverage counts it as a failed query (no
    retry: it is deterministic for that query); evaluation records the case's `{question, error: "lab boundary
    <code>"}` row, as the fork records a per-case error. Neither ends the run.
  - Success.
  U3 lists every boundary code the probe worker can emit in one of the two boundary classes (PROBE.md table); an
  unlisted code is treated as identical-for-every-probe (fail closed), pinned.
  Buckets per concept: `covered` if some successful query grounded at rank ≤ covered rank (definitive, failures
  elsewhere do not matter); `weak` if every query ran successfully and the best rank is > covered rank; `absent` if
  every query ran successfully with no grounding; **`unprobed`** otherwise (some query failed and no covered hit; its
  best successful rank, if any, stays in the row). Rows gain `failed_queries`; the result gains `summary.unprobed`,
  `buckets.unprobed` (sorted by concept) and `failed_queries` (total). Terminal predicate (F6): the job ends `error`
  "every probe failed: <first failure>" **only when no probe query of the whole run succeeded**; otherwise it ends
  `done` with the partial buckets, so R3 shows the ranks and failure counts.
- **RC-b.** R10 coerces `citation_index` exactly as R9 does (Python `int()` semantics through `pyvalue.ParseInt` for
  strings, truncation for floats, bool as int) and answers 102 "citation_index must be an integer" for a list,
  object, unparsable string, NaN or ±Infinity. R9 gets the same for ±Infinity (H21's `OverflowError`).
- Evaluation keeps the fork's per-case `{question, error}` rows (an error was never scored as a miss there); the same
  three classes apply to its retrievals (transient retried, deterministic ends the job).
- Evaluation `cases` order (F10): the fork's `sorted(rows, key=recall, None → 1)` ascending (worst first), with ties
  in case order instead of the fork's completion order (D9). Pin J17.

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
I/O replaced at the crossing). Go takes the dataset's `<id>.lock` **before** reading the prior records and holds it
through the worker's call and the replace (F7), so no concurrent export or A/B command can interleave. Because one
sidecar call returns both the candidates and the merged list, the lock spans candidate discovery as well (D15; the
fork locks only `persist_export`, after discovery); and a second command finding the lock held is **refused**
(`abstain_busy`) instead of waiting as the fork's `flock(LOCK_EX)` does (D14), so an operator command never blocks for
a whole discovery. A human editing the JSON by hand takes no lock (fork alike, S4
row in §2): the runbook says to edit labels only while no export runs for that dataset; an edit saved during an
export's window can be lost, as in the fork. `ab` runs `adjudicate_decisions_for_eval` and the metric and returns decisions and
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
| D9 | Eval `cases` sorted by `recall` ascending (missing → 1) as the fork, ties in case order (fork: completion order); means summed in case order | determinism (F10) |
| D10 | Tag datasets: coverage and evaluation end `error` with the route's `tag_kb_ids` refusal (fork serves them) | WP3 scope, gap G2 |
| D11 | The stores live under `/ragflow-go/eval-store` (bind mount), not under the container's `logs/`, because `logs/` is a tmpfs (H1); the fork's relative layout and env names are kept | Q4 with H1; coordinator default store path |
| D12 | R9 also requires dataset `Read` on the cited chunk's dataset (fork: none) | Q6, F1 |
| D13 | Transient retrieval exceptions are retried (fork: logged and skipped); answers identical for every probe end the job; output boundaries count per probe/case | Q3, F5, N2 |
| D14 | A second abstain command on a dataset whose `<id>.lock` is held is refused `abstain_busy` (fork: `LOCK_EX` waits) | X1/N5, coordinator |
| D15 | The abstain export's lock spans candidate discovery, the merge and the replace (fork: only `persist_export`), because one sidecar call returns both | X1/N5, coordinator |
| D16 | A run aborts after 5 consecutive probe transport failures with "probe workers unavailable" (fork: each failed query logged and skipped) | N6, coordinator |

## 4. Units

Each implementer brief opens with the hard facts above, starts with CodeGraph impact on the symbols it changes, and
uses `GO_LAB_BUILD=… bash docker/go-lab-test.sh <pkgs>` for Go and the README commands for the sidecar. Pins are
mutation-tested per §5.

| Unit | Job | Input | Output | Failure state |
|---|---|---|---|---|
| **U1** store root + config + compose | `fork_sidecar.eval_store` and `fork_sidecar.probe`/`abstain` parse (strict, like `parseForkValidate`); store-root check (exists, writable, not tmpfs); compose rw bind on api and ingestor; lab config values | H1-H3 | config + compose diff, config tests | tmpfs, missing or unwritable root, or an override outside the root → API start fails with `eval_store` named error; a config test fails → stop U5/U8 |
| **U2** `pyvalue.Equal` | Python `==` over `JSONLoads` values (`1 == 1.0 == True`, dicts by key set, lists elementwise, big ints, NaN ≠ NaN) | H19 | pyvalue diff + table test | a cell disagrees with CPython → U6 does not start |
| **U3** probe worker (Python) | `canonical_probe.py`, `isolate("probe")`, `read_probe_request`, `Worker.retrieve` keyword args, the four pure frames, `PROBE.md` (QUERY.md gains a pointer), manifest entries for any copy; goldens (a) and the shared frame file | §3.2, H6-H14 | sidecar diff, goldens, tests | a golden differs from the vendored function → stop (no Go unit consumes the contract); query-mode suites must stay green unchanged |
| **U4** route legs + probe client (Go) | `FrameLegs`, `Shell.Probe`, `RetrieveLegs` (`LegsAnswer` with `*pyvalue.Dict` chunks), `legs_scope`/`legs_required`, `route.Probe` frames (JSONDumps encoding) + checker, probe start type | U3 frame file | `route`, `retrieval` diff | **gate**: `TestGoldens`/`TestGoldenClassification`/`TestAuthGoldens` byte-identical and all `assertFrame` users green; else stop |
| **U5** probe pool wiring | second `worker.Pool` + Shell in `startForkRetrieval`; `forkGateway.probe`; stop order; the pool's worker-generation counter and the `symbol_maps` cache (§3.3a) | U1, U4 | server diff | probe enabled without query, or a `NewPool` config error → API start fails; a worker that never becomes ready does **not** fail start-up (H22d): it is handled per use by §3.3a (R-i, J18) |
| **U6** stores (Go, `internal/forkeval/store`) | S1 append, R9/R10 builders (+RC-b), S2 read/write, gold union, abstain reads, run store + start-up sweep; Python-generated goldens (`vision_sidecar/harness/wp9_store_goldens.py` → `testdata/wp9_store_goldens.json`, a Python test re-derives it from the vendored functions) | U1, U2 | package + goldens | a golden cell differs → that function goes back alone |
| **U7** symbol scope (Go) | `DetectSymbolDomains(kb, knownDomains)` (parser_config, then the doc-meta `domain` read through Go's Qdrant client on the tenant's `ragflow_doc_meta_<tenant>`, the S27 shape), `SelectSymbolMap(domains, available)` with the fork's messages (Python list repr via `pyvalue.Repr`); `knownDomains` and `available` are the `symbol_maps` frame's lists (F12) | H10, H13, H22f, U3's `symbol_maps` contract | package + golden from the vendored functions over the fake gateway's doc-meta fixture | fork parity for both reads (N4): a KB-row read error is swallowed like `get_by_id`'s `(False, None)` (`common_service.py:306-318`) and detection falls through to doc meta; a doc-meta read error yields `{}` and so `None` (F4). Both are logged. R2 then answers the fork's 102 "No symbol map resolves for this dataset. …" (R2's own dataset read runs first and answers its own error), and evaluation runs without symbol legs |
| **U8** job runner (`internal/forkeval/jobs`) | registry keyed `(user, dataset, map\|mode)`, one running per key; server-lifetime context (never the request's); scheduler capped at probe capacity; readiness gate (cached `symbol_maps` at job start, §3.3a); 5-consecutive-transport-failure abort; coverage loop with the RC-a classes and terminal predicate; eval loop (domains once per run, recall-ordered cases); persistence via U6 | U4, U5, U6, U7 | package | a job's own failure → that run `error`, other jobs continue; scheduler or store failure → the run `error` with the cause |
| **U9** routes | handlers + router for R2-R10 (R1 exists); bodies decoded with `pyvalue.JSONLoads` (Python `json.loads` value domain, as the route's `decodeBody`); §3.5 checks; R9 as a `ChatSessionService` method | U4 (`symbol_maps` client and cache), U6, U7, U8 | handler/router/service diff | per-route pins; a handler never answers code 0 on a refused write |
| **U10** abstain enumeration | crossings of `export_abstain_candidates.py` and `run_abstain_ab.py` (fork) against the enrich adapters: reads, model resolution, writes, label carry-over, `lane_off` | fork scripts, H22 | enumeration doc, reviewed by sol | a crossing without an adapter → named in the doc as a decision for U11 |
| **U11** abstain producers | vendor the two scripts; `fork-abstain.v1` one-shot mode; `--fork-abstain export\|ab`; endpoint guard; S4/S5 writes | U10 reviewed, U1, U6 | sidecar + cmd + forkeval diff | endpoint not allowed → refused before any call; worker failure → no write, lock released; `<id>.lock` held by another export → refused |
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
| W6b | `legs.retrieval_by_children` = `0`, `"false"`, `null`; `legs` with an extra key | truthiness used instead of a JSON bool check; extra key ignored |
| W7 | job payload through the real `Shell.RetrieveLegs` with a fake Worker → frame: page 1, size 10, threshold 0.0, weight 0.3, knn_top_k 10, candidates 2048, rerank null, rcc null, highlight false, compilation true, doc_ids null | threshold left at the 0.2 default; `top_k` left at 1024 |
| W8 | `RetrieveLegs` on the interactive Shell; `Retrieve` on the probe Shell | either accepted |
| W8b | `Serve` on the probe Shell (a valid `POST /retrieval` request) → `legs_required`, no worker call | probe Shell serves an HTTP request without legs |
| W9 | pure frames on a query worker | answered instead of `fatal frame_type` |
| W10 | `ground`: ASCII word boundary (`"yin"` in `"yin-yang"`, not in `"yinyang"`), casefold (`"ß"`/`"SS"`), single non-ASCII exact (`"Ω"` vs `"ω"`), multi-char non-ASCII, content key precedence, branch fallback | Go-side or ASCII-only `\w` |
| W11 | `score`: the vendored page-scoring test cases (page span, wrong page, region, unpaged, negatives) | scoring on doc only |
| W12 | `coverage_plan`: same-stem overlay vs later-dir override, `max_queries` 0/2, vocabulary gaps, unknown map | override applied to the lexicon (or overlay to the file resolution) |
| W13 | `symbol_maps` with one admitted file that does not parse: the name is in `available`, not in `known_domains` (vendored lexicon) | `known_domains` built from file stems |
| W14 | a chunk with `1.0`, a big int and non-ASCII text sent to `ground`/`score`: the frame bytes equal `JSONDumps` of the worker's values | `encoding/json` of `Native` maps (float kind lost) |
| W15a | `score`: a case whose citation carries `Infinity` in an unread key and a chunk with unread keys → sent projected, scored as the fork | whole citation or chunk sent (worker `boundary`) |
| W15b | `gold_citations[0].page` = `Infinity` (and `-Infinity`) → row `{question, error: "cannot convert float infinity to integer"}`, no frame | frame sent; page dropped |
| W15c | `page` = `NaN` → sent as `null`, full row equals the fork's (vendored scorer golden) | NaN short-circuited to an error row |
| W15d | `doc` or `region` = `Infinity`/`NaN` → sent as `"inf"`/`"nan"`, full row equals the fork's | value dropped or `boundary` |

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
| S11 | one user, one dataset: a coverage job (map A), a coverage job (map B) and an evaluation run concurrently, each checkpointing and finishing: the file ends with all three entries, each its own final state | entry written from an in-memory copy of the whole file (sibling lost); lock not held across read-modify-write |

### Store root (U1)

| Pin | Input shape | Mutant |
|---|---|---|
| C1 | root on tmpfs; root missing; root read-only → start fails, named | check removed |
| C2 | each override (`feedback_path`, `gold_set_dir`, `artifact_gold_dir`) absolute (`/ragflow-go/logs/x`), `../x`, and a symlink pointing at tmpfs → start fails, named | only the root checked |
| C3 | overrides inside the root (`sub/fb.jsonl`) → served at that path; defaults when absent | override ignored |

### Symbol scope (U7)

| Pin | Input shape | Mutant |
|---|---|---|
| D1 | `symbol_domain` `"TCM "`, `["tcm","music"]`, unknown, non-str, list with non-str; a domain whose map file is present but unparsable (absent from `known_domains`) → not resolved | lower/strip dropped; unknown kept; file stems used as known domains |
| D2 | no KB domain; doc meta `domain` str and list values | meta fallback skipped |
| D3 | nothing resolves → `None` | `[]` or all maps |
| D4 | selection one/none/several: exact fork messages incl. Python list repr | message text differs |
| D5 | R2 name check against the `symbol_maps` frame's `available` list: unknown name → 102 "Unknown symbol_map '…'. Available: [...]"; `coverage_plan` for a name in both dirs → later dir's file (W12) | Go's file listing used |
| D6 | doc-meta read fails → `None`; KB-row read fails → falls through to doc meta (fork parity, H22f, N4; goldens from the vendored functions with each read failing); R2 then answers the fork's "No symbol map resolves…" 102 | either read failure turned into an error; KB-row failure skipping the doc-meta fallback |

### Jobs (U8)

| Pin | Input shape | Mutant |
|---|---|---|
| J1 | hit at rank 2 on the first query | further queries still run |
| J2 | all queries succeed, best rank 7 → `weak` | |
| J3 | all succeed, no hit → `absent` | |
| J4 | one query fails after retries, others no hit → `unprobed`, `failed_queries 1` (RC-a) | failure bucketed `absent` |
| J5 | one query fails, another hits at 2 → `covered` | covered demoted |
| J5b | one fails, another hits at 7 → `unprobed` with `best_rank 7` kept in the row | `weak` |
| J5c | **every** concept has the J5b shape → job `done` with all `unprobed` (some query succeeded, F6) | job `error` "every probe failed" |
| J6 | `worker_busy` twice then success → normal bucket | busy counted as failure without retry |
| J6b | `worker_deadline` twice → failed query (no third attempt); `gateway` once → job `error` | deadline retried 3×; gateway retried |
| J7 | worker `error` frame (retrieval exception, code 100) twice then success → normal bucket; three times → failed query | exception not retried (F5) |
| J7b | route validation answer (102) or a request boundary (`kb_scope`) → job `error` at once, no retry; an unlisted boundary code → job `error` (fail closed) | retried or counted as a gap |
| J7c | coverage: one query answers `output_nonfinite` → that query failed, run continues (`done`); eval: one case answers `output_encoding` → its `{question, error: "lab boundary output_encoding"}` row, other cases scored | output boundary ends the run (N2) |
| J8 | refusal `tag_kb_ids` → job `error` with the message | probes continue |
| J9 | no probe query of the run succeeds → job `error` "every probe failed: …" | `done` with all `unprobed` |
| J10 | second POST for a running key **while that job holds the only probe worker** (cache valid) → the job's progress at once, no probe call, no second job | second job started; R2 queues behind the probe or answers "not ready" (N1) |
| J11 | request context cancelled after POST → job continues | job bound to the request ctx |
| J12 | eval: retrieval failure → `{question, error}`, counted in `n`, not in means | error scored 0 |
| J13 | eval: no positive cases; turns-only cases → the fork's two notes | |
| J14 | eval: domains detected once per run (detector call count 1) | per case |
| J15 | means with a `round(…, 3)` tie (0.0625 → 0.062) | half-up rounding |
| J16 | scheduler: two jobs never exceed probe capacity in flight | uncapped |
| J17 | eval rows with recall 1.0, 0.0, error (None), 0.5, 0.0 in case order → `[0.0 (first), 0.0 (second), 0.5, 1.0, error]` | case order kept without the recall sort; error rows sorted as 0 |
| J18 | job start, cache empty: `symbol_maps` answers `worker_start` until the budget → run `error` "probe workers not ready: worker_start", `done 0`, no retrieval sent; `worker_busy` twice then an answer → run proceeds | job waits forever or buckets concepts; `worker_busy` treated as not ready |
| J18b | generation changes (worker restarted) → next use refetches; same generation → no refetch (call count) | cache never refreshed; fetched per use |
| J19 | 5 consecutive `worker_deadline` → run `error` "probe workers unavailable: worker_deadline"; 4 then a success then 4 → run continues | no abort (hours-long tail); counter not reset by success |

### Routes (U9)

| Pin | Input shape | Mutant |
|---|---|---|
| R-a | each route × {allowed, denied} per §3.5 (R5 with a Read-only user denied; R3/R7 non-reader denied; R9 chat denied → 109) | check removed or wrong operation |
| R-a9 | R9: chat `Read` and session `Update` pass, the cited chunk's dataset is private to another tenant → 102 "You don't own the dataset {id}", nothing appended; same with verdict `missing` and no index → appended (no dataset) | cited-dataset check missing (F1); check applied to `citation {}` |
| R-b | two users, same dataset, same map → two jobs | key by tenant `""` |
| R-c | R2 body: none, invalid JSON (silent → `{}`), `""`, unknown, known | invalid JSON answers 400 |
| R-d | R3 without map → the caller's most recently started run (memory or persisted) | another user's run |
| R-e | R6 `mode` `"x"` → 102 "Only mode='retrieval' is available so far." | |
| R-f | R9: session of another chat → 102 "Session not found!"; reference by message id with and without prologue = fork arithmetic | index arithmetic |
| R-g | R10: `dataset_id` missing → 102 "`dataset_id` is required." | |
| R-h | `probe` absent → R2/R6 named refusal, R3/R7 serve persisted runs; `eval_store` absent → every WP9 route refuses | job started without a pool; routes write to a default path |
| R-i | R2 with an empty cache while the probe pool has no ready worker (`symbol_maps` → `worker_start`) → 102 "lab refused fork_probe: probe workers not ready", no job created; R6 in the same state → job created and ends per J18 | R2 hangs past the request deadline or creates a job |
| R-j | R2 for a new key while another job holds the only probe worker (cache valid) → the fork's answer (job started, `status running`) with no probe call; with an empty cache, `worker_busy` retried in the detached fetch within `startup_budget`, R2 waiting up to 30 s for it (RC-237 (c)) | "probe workers not ready" while the worker is healthy (N1) |

### Abstain producers (U11)

| Pin | Input shape | Mutant |
|---|---|---|
| A1 | `--fork-abstain ab` with a model whose endpoint is not in `fork_sidecar.abstain.endpoints` → refused `abstain_model_endpoint`, **zero** model calls (recording stub), no S5 write | guard after the first call; guard skipped |
| A2 | export: lock held from the prior-records read to the replace (fs seam records the order lock → read → worker call → replace → unlock) | lock taken only around the write (F7) |
| A2b | a second export or A/B while the lock is held → refused `abstain_busy` at once, no worker call (D14) | waits; runs unlocked |
| A3 | export with prior records whose labels match by full descriptor → labels carried over (vendored `persist_export` golden) | carry-over dropped |
| A4 | A/B on scripted stub decisions → S5 payload equals the vendored `save_ab_result` shape; all `lane_off` → logged "not a real result" | metric fed raw `lane_off` as abstain without the log |
| A5 | worker failure mid-export → no S4 write, lock released | partial write; lock leaked |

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
- **A-mem (F11):** during A-cov, one interactive `/retrieval` and one stub chat turn in flight; record the api
  cgroup's `memory.peak` and each worker's peak RSS. Pass when the peak is ≤ 11264 MiB and no OOM kill or RSS-cap kill
  is logged; otherwise U13 red against U5 (§3.3 budget).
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
6. R9 can answer 102 "You don't own the dataset {id}" when the cited chunk's dataset is not readable (fork: never).
7. R2 can answer 102 "lab refused fork_probe: probe workers not ready"; R2/R6 answer 102 "lab refused fork_probe: …"
   without a probe pool; a run can end `error` "probe workers not ready: …" or "probe workers unavailable: …".
   An evaluation case can carry `error: "lab boundary <code>"`.
8. A coverage run with partial failures ends `done` with `unprobed` rows that keep their best successful rank.
Everything else keeps the fork's fields, codes and messages, including the evaluation's worst-first case order.

## 9. Gaps (binding on the next step)

- **G1** Capacity: one probe worker serialises a coverage run (hundreds of retrievals); duration unmeasured. Size in
  U13 and WP14.
- **G2** Tag datasets are not evaluated or probed (D10) until the route serves `tag_kb_ids`.
- **G3** Register sweep (same session as U12): RC-a and RC-b go to `production_bug_register.md` with prod fix steps;
  also rf-chat caches refused R10 verdicts and shows empty history on a refused R4 because it reads only the HTTP
  status (enumeration surprise 8; fork and lab alike).
- **G4** A map file added after the probe workers start is not admitted (as answer mode): R1 (Go's listing) shows it,
  while R2 answers it as unknown from the worker's `available` list until the pool restarts. The fork itself caches
  the lexicon per process (H10).
- **G5** Stored reference keys (`display_image_id` vs `image_id`, A2 97) are unverified on a lab row; A-r9 checks one.
- **G6** `_resolve_kb_embedding_model_config` (fork evaluation's model resolution) is assumed equal to the route's
  `kbEmbedding` (WP3); U3's goldens use the route's resolution, and U13 compares one probe against `/retrieval`.
- **G7** The fork's own `test/benchmark` answer evaluation (LLM judge) stays out of WP9 (enumeration surprise 9).
- **G9** Memory: the probe pool adds about 1.5 GiB resident to the `api` (H22b). Budget in §3.3 (caps 10944 of
  12288 MiB); owned by U13's A-mem cell. The host-level measurement of `682f3f8af` (P5 U2) is a separate budget this
  design does not re-measure. The `busy` retry path is pinned with fakes only (J6); no acceptance cell can force it
  while the scheduler caps in-flight calls at pool capacity.
- **G8** The 94 production feedback events are not migrated (recorded decision); copying the file into the store
  root is an ops step.

## 10. Open questions (operator decisions only)

v1's two questions are closed by coordinator defaults (2026-11-10): the store host path
`/home/jo/rf/ragflow-go-lab/eval-store` (0:1000, 0750, in the lab backups), and dataset `Read` for R9/R10 with
`Update` for the gold-case PUT.

1. **Only if A-mem fails:** raise the api `mem_limit`, or lower pool caps (which pool, by how much). Not needed before
   U13 measures.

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
U3 ──► U7 ────────────────────────────┘               │
U10 ──(reviewed)──► U11 ◄── U1, U6 ───────────────────┘
```

- In parallel from the start: U1, U2, U3, U10. U7 starts from U3's `symbol_maps` contract (it reads
  `known_domains`/`available` from it; its tests use a fake answer).
- U4 reads U3's frame file; U5 reads U1's config and U4's Shell; U6 reads U1 (paths) and U2 (`Equal`).
- U8 reads U4/U5 (probe Shell and client), U6 (stores), U7 (domains, selection).
- U9's R2 reads U4's `symbol_maps` client (§3.3a).
- U9 reads U6 (R4/R5/R8/R9/R10), U7 (R2 selection), U8 (R2/R3/R6/R7).
- U11 reads U10 (reviewed), U1 (store root, abstain block), U6 (S4/S5 locking helpers).
- U12 reads U3-U9 and U11; U13 runs after deploy.
