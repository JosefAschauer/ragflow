# Gate T slice T-c notes: chat stub, lab wiring, oracle acceptance, failure matrix, lifecycle (2026-10-07/08)

Not committed. Code under test: HEAD `2699a4d7d` (T-b + review fixes + TOC commit equality / settings-first vision upserts).
Lab server (`ragflow_server`, `ragflow-cli`) and `forkrun-record.test` were built at that HEAD (the second with the
uncommitted edit of `vision_replay_manual_test.go` below) through the pinned builder, LLD 20.1.8 (`ld.lld --version` in the
builder, `.comment` of the binary: clang 20.1.8), `--help` of `--api/--admin/--ingestor/--syncer` printed usage, then
`docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate api ingestor admin`
(no lab ingestion_task RUNNING). Evidence: `acceptance_t_oracle.md`, `acceptance_t_matrix_lifecycle.md`,
`acceptance_t_topology.md`, raw files in `acceptance_t_evidence/`. No cloud call; the forwarder was never started.
Production: one read-only Qdrant scroll (O1's TOC chunk, titles and levels kept in `toc_fixtures/toc_prod_o1_shape.json`).

## What was built

| Item | Where |
|---|---|
| Chat stub (OpenAI-compatible, strict fixtures keyed by sha256 of the canonicalised request body, per-run transcripts, record mode for harvesting, failure rules `http500` / `error_text` by batch first-chunk or levels) | `vision_sidecar/harness/chat_stub.py`; unit tests `vision_sidecar/test_chat_stub.py` (8 tests, 5 mutations killed) |
| Fixture renderer (runs the fork's own `run_toc_from_text` over the recorded canonical chunks, sorted as `_build_toc` sorts; scenarios happy / `batch500:N` / `all500` / `levels_error`; `--harvest` proves every harvested hash is rendered with the same answer) | `vision_sidecar/harness/render_toc_fixtures.py`; fixtures `toc_fixtures/{o1-whole,o1-two-ranges,o1-toc-vision}.fixtures.json`, shape `toc_fixtures/toc_prod_o1_shape.json` |
| Stub service (one shared definition for lab and oracle; internal network `ragflow-go-lab_chat-stub`) | `docker/compose.chat-stub.yml` |
| Lab wiring | `docker/compose.go-app.yml` (ingestor joins the stub network), live conf `/home/jo/rf/config_go/service_conf.go-lab.yaml` (backup `.bak-20261007`; `chat_model: stub`, `chat_stub_url: http://172.24.0.2:18090/v1`), template `docker/config_go/service_conf.go-lab.yaml.tmpl` |
| Oracle wiring | `docker/compose.gate-v-oracle.yml` (runner joins the stub network); `oracle_run.py` (multi-range, chat rows, stub bracket, Redis flush record, client-bounds evidence), `oracle_export.py` (per-range objects and task dicts), `make_spec.py`, `oracle.sh` (stub preflight) |
| Cloud forwarder | `docker/compose.go-egress.yml` profile `cloud-chat`, service `chat-cloud-egress`: defined, NOT started, documented in the file (static IP 172.31.250.2 on `ragflow-go-lab_cloud-chat`, `extra_hosts` for the ingestor, key secret, L14 probes). `docker compose up -d --dry-run` of the file still touches only `jina-egress`. |
| Replay test | `internal/ingestion/forkrun/vision_replay_manual_test.go`: chat resolver, `ChatMode/ChatStubURL/LLMCache` (a copy of the service's `kvrocksLLMCache`), per-range task dicts, plan must agree with the recording on vision and TOC |
| Lab helpers | `lab_chat_setup.py`, `lab_llm_cache.py`, `lab_doc_state.py`, `lab_doc_ctl.py`, `egress_probe.py`, `chat_env_probe.py` (all under `vision_sidecar/harness/`) |

## Lab writes (all lab-owned, recorded)

1. Chat model through the Go API (`lab_chat_setup.py create`): provider `OpenAI-API-Compatible` (`56f06f8b...`), instance `chat-stub`
   (`afbee063...`, base_url first `http://chat-stub:18090/v1`, later `http://172.24.0.2:18090/v1` by SQL after defect T-c-1), model
   `lab-chat-stub` (`3da06601...`, type 1, `max_tokens` 32768).
2. `UPDATE tenant SET llm_id='lab-chat-stub@chat-stub@OpenAI-API-Compatible' WHERE id='b6d5c4fe...'` (was empty).
3. Datasets `gv-toc-a` `0633edd5...`, `gv-toc-b`, `gv-toc-c`, `gv-toc-d` `8e0efbbf...`, `gv-toc-e`, `gv-toc-f`, `gv-toc-g`, one O1 copy each
   (name = location = the D6 O1 name, sha256 `7486eb7e...`), fork profile + `fork_document_config` by SQL (`mkcfg_toc.py` logic),
   `UPDATE document SET parser_id='naive'` (see defect T-c-2). An orphan dataset `gv-toc-a-03c8d136` (`c2e58ece...`) was created by a
   failed first setup (state file permission), holds no document. Dataset `gv-toc-d`'s document was deleted by the lifecycle run.
   No Gate D or existing gv-* dataset was touched.
4. Kvrocks `forkllm:*` flushed before each recording (counts before each flush: 0, then 11, 31, 31, 30 and so on in `runs/*/cache-flush-*.json`; the oracle Redis is
   fresh per stack and its flush is recorded in each `oracle_seed_evidence.json`: `keys_before 0, keys_after 0`).

## Production configuration of run (a)

`prod-oracle-config.md` row 2 (O1) over the fork's naive defaults. Differences from production, each deliberate: `llm_id` key dropped from
`parser_config` (admission `llm_extras`; the tenant's `llm_id` carries the chat model instead), `graphrag.use_graphrag` false and
`raptor.use_raptor` false, `visual_graph_enabled` / `artifact_enrichment_enabled` false, `enable_vision_rag` false for (a), (b) (true with
the O2 vision settings for (c)), `pages` as given ((a) `[[1,1024]]` -> range (0,38]), embedding model row = the lab's `jina-runtime`.
`task_page_size`, `mineru_*`, `entity_types`, `image_table_context_window` are kept (admitted; the plan check passed).

## Design decisions

- **Fixture circularity.** A record-mode oracle run (stub answers from the same `answer_for`, harvests full bodies) yields the canonical
  chunks and the observed bodies; `render_toc_fixtures.py` then renders independently from the chunks with the fork's own batching,
  prompt templates, title filter and levels prompt and must reproduce every harvested hash and answer (done for a, b, c). Acceptance
  runs use strict mode only.
- **Request body** (observed): `{messages: [system, user], model, temperature, top_p}`; the model row is plain (`OpenAI-API-Compatible`,
  no `___`, no tools). `max_tokens` 32768 on both sides, so the batch budget is 1024 tokens (`run_toc_from_text`).
- **Answers** are shaped like production O1's TOC: a chunk "has" a heading when a production title occurs in it; levels from the
  production list (default 2). Not the production TOC itself (86 entries here, 52 in production).
- **Failure answers.** HTTP 500 is retried 6 times by the fork (5 retries, back-off up to 77.5 s) and the stub counts every try; the
  resulting `**ERROR**` text parses to nothing useful, so no second prompt appears (checked with `json_repair`).
- **Task identity.** The oracle uses the lab's ledger-id formula per range ordinal, so ids in the TOC payload are comparable.

## Defects and observations

- **T-c-1 (blocking for any DNS-named chat host).** `vision_sidecar/canonical_bootstrap.py:95` admits `socket.getaddrinfo` only when
  `(args[0], port)` is in `_RESOLVE_ALLOW`, whose hosts are `str`; the chat client is httpx/anyio, which resolves with the host **encoded
  to bytes** (`anyio/_core/_sockets.py:641`, `encoded_host = host.encode("ascii")`). Observed: `DENIED socket.getaddrinfo (b'chat-stub', 18090, 0, 1, 0)`, boundary code
  `side_effect_denied`, the replay failed after embedding with zero stub requests (first replay, 23:52 UTC). The Jina client
  (`requests`/urllib3) passes `str`, so the embedding path works; IP-literal hosts never call getaddrinfo, which is why the T-a/T-b loopback
  tests passed. Consequence: a chat endpoint by name fails closed, including the https cloud host behind the forwarder.
  Not patched. **Workaround used for this acceptance (configuration only, no code change):** the stub is addressed by its IP literal
  `172.24.0.2:18090` (first container on its network; the compose network has no pinned subnet yet, so this address is an observed
  value, not a guarantee). Fix: compare `args[0].decode()` when it is bytes (and add a pin with a non-literal host). The same hook line
  also decides `connect`, which matches IPs and is unaffected.
- **T-c-2 (parity gap).** Upstream Go stores a `naive` dataset's documents as `parser_id = 'general'` (`builtin_registry.go:141`
  alias); the plan's predicate is `parser_id.lower() == 'naive'` (`task_handler.py:1003`), so a document created through the Go API never
  gets a TOC. The acceptance documents were set to `naive` by SQL. Production's documents carry `naive`. A migration or an API path that
  keeps `naive` is needed before TOC works for ordinary lab datasets.
- **T-c-3 (host exposure, pre-existing).** From a container on the internal lab networks the docker bridge gateways answer on TCP 22
  (`172.20.0.1`, `172.23.0.1`, `172.24.0.1`): the host's sshd (`0.0.0.0:22`) is reachable. The Gate D probe list never tried port 22
  on gateways. Control from the old topology reproduces it (`acceptance_t_evidence/probe_control.log`). No production container is
  reachable (221 blocked targets).
- Rerun of a COMPLETED document replaces its ingestion_task row (`POST /documents/ingest` with `delete: true`); `parse` on a completed
  document is a no-op.
- The oracle runs a document's ranges in turn inside one `asyncio.run` (the executor's limiters are created once).

## Verification of the changed code

- `builder-test.sh ./internal/server/config/... ./tools/golabinfra/... ./tools/golabegress/... ./internal/ingestion/forkrun/...`: ok.
- `python3 -m unittest test_chat_stub`: 8 tests OK; mutations (miss served as hit, failure rule ignoring the batch name, unsorted hash,
  unscoped request served, second concurrent run allowed): all killed. Writing the test found and fixed a stub bug (unscoped-request
  log written to a missing directory).
- Harness Python compiles; the manual-tier replay test compiled and ran (all six replays/lifecycle runs below).
- The vendored purge tests: 12 of 12 passed against the oracle stack's throwaway MySQL, including the 7 that needed a database
  (`acceptance_t_evidence/purge_tests.log`).
- Not run: the full sidecar suite (no sidecar code changed), `toc_enhance`, a cloud-mode run (by instruction).

## Files changed (uncommitted)

`docker/compose.chat-stub.yml` (new), `docker/compose.go-app.yml`, `docker/compose.go-egress.yml`, `docker/compose.gate-v-oracle.yml`,
`docker/config_go/service_conf.go-lab.yaml.tmpl`, `internal/ingestion/forkrun/vision_replay_manual_test.go`,
`vision_sidecar/harness/{chat_stub,render_toc_fixtures,lab_chat_setup,lab_llm_cache,lab_doc_state,lab_doc_ctl,egress_probe,chat_env_probe}.py`
(new), `vision_sidecar/harness/{oracle_run,oracle_export,make_spec}.py`, `oracle.sh`, `vision_sidecar/test_chat_stub.py` (new),
`docs/develop/audits/go_toc_20261007/{toc_fixtures/,acceptance_t_*.md,acceptance_t_evidence/,slice_tc_notes.md}` (new). Outside the repo:
`/home/jo/rf/config_go/service_conf.go-lab.yaml` (+ `.bak-20261007`), the lab DB rows above, containers `ragflow-go-chat-stub-chat-stub-1`
(running) and the recreated api/ingestor/admin. `review_slice_tb.md` untouched.
