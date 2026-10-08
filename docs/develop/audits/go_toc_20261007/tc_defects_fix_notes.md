# Gate T defects T-c-1 and T-c-2: fixes (uncommitted)

## T-c-1: name-addressed chat hosts denied by the audit hook
- `vision_sidecar/canonical_bootstrap.py`: new `_host()` normalises a bytes host (strict ASCII decode; undecodable bytes or any non-str/bytes
  become `None`, which is never in an allowlist) before the exact-match lookup in `socket.getaddrinfo` and in `socket.connect/connect_ex`.
  The allowlists stay exact `(host, port)` sets; no wildcard.
- Pins (`test_canonical_index.py::test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes`): `localhost` admitted via `allow_endpoint`,
  fetched with `httpx.AsyncClient` (anyio, bytes host; the test asserts a bytes host reached the audit hook) from a local server succeeds;
  `localhost.` on another port and `example.com` stay denied; bytes connect targets outside the allowlist (other port, undecodable) denied.
- Mutations (all in canonical_bootstrap.py, `test_canonical_index`): drop getaddrinfo normalisation -> killed; decode latin-1 -> killed;
  decode returns constant "localhost" -> killed; drop connect normalisation -> survived until a direct bytes-connect pin was added, then killed.
- Config: `/home/jo/rf/config_go/service_conf.go-lab.yaml` (backup `service_conf.go-lab.yaml.bak-tc1`) and
  `docker/config_go/service_conf.go-lab.yaml.tmpl`: `chat_stub_url: http://chat-stub:18090/v1`; tmpl comment updated. Nothing restarted.
- Not changed (still IP literals, harness-only): `vision_sidecar/harness/make_spec.py --chat-base-url` default, `lab_chat_setup.py BASE_URL`
  (the tenant llm instance base_url, used only in cloud mode), a comment in `docker/compose.chat-stub.yml:11`. The main session decides whether
  the oracle seed should use the same URL as the lab (does not matter for the compare unless the LLM-cache key includes the base URL; not verified).
- The change takes effect only after the app image/mount carries the new sidecar and the ingestor is restarted with the new conf.

## T-c-2: parser id the fork sees
Findings:
- Upstream alias table: `builtinAliases()` in `internal/ingestion/pipeline/builtin_registry.go` = `{"naive": "general"}` (legacy -> canonical).
  Go stores a naive dataset's documents as `general` (`internal/service/dataset/crud.go:56`).
- Before: `forkrun/runner.go` sent `in.Doc.ParserID` verbatim in the plan request (`doc.parser_id`, `chunking_config.parser_id`) and the task dict.
- Fork: `FACTORY` (`vendor/rag/svr/task_executor.py:160`, `task_executor_refactor/chunk_builder.py:53`) maps both `"general"` and `"naive"` to the
  naive chunker; `get_parser` lowercases. So chunking is identical. Naive-only keys: `task_handler.py:1003` (and `task_executor.py:3087`) TOC
  predicate `parser_id.lower() == "naive"`; nothing else in the fork's chunk path keys on the string (`resume` queue suffix, `table`, `picture`
  are separate ids). The sidecar's own admission already accepts both (`canonical_plan.py:365`, `canonical.py:135`), but `toc_requested`
  (canonical_index.py:82) copies the fork predicate, so a `general` document never got a TOC.
- Gate D/V: the Gate V smoke (slice5 `seed.json`) and Jung acceptance documents were `general`, and the oracle seed came from `make_spec.py`
  whose `--parser-id` default was `general`, so the replay compare of `parser_id` (a hard key in `vision_replay_manual_test.go`) was general vs general
  and chunks were identical because FACTORY maps both to naive. The Gate T runs (acceptance_t_evidence) used `naive` (SQL) on both sides.
  Goldens `go_vision_index_request.json` and `go_toc_index_request.json` already carry `naive` (unchanged, tests green).
Fix:
- `internal/entity/dataset.go`: the alias table moves here as `BuiltinParserAliases()` (same single entry, `pipeline.builtinAliases()` now
  returns it) plus `LegacyParserID()` (its inverse). (A direct forkrun -> pipeline import is an import cycle in pipeline's tests.)
- `internal/ingestion/forkrun/runner.go`: `forkParserID(in)` used for plan `doc.parser_id`, `chunking_config.parser_id` and the task dict.
  The stored document row is not touched.
- Tests: `TestForkSeesTheLegacyParserIDOfABuiltinAlias` (general/naive/paper/table; plan doc, plan chunking config, every canonical task;
  3 mutations, one per site, each killed), `entity.TestLegacyParserIDInvertsTheAliasTable`, Python
  `test_toc_follows_the_forks_naive_predicate_on_the_parser_id_it_is_sent` (naive/NAIVE -> toc true, general -> false, i.e. why the seam is needed;
  the Go plan toc itself is computed by the sidecar from the request, so the Go-side pin is the request content).
- `harness/make_spec.py --parser-id` default `general` -> `naive`, so new oracle seeds match what the lab now sends.
Effects to re-run: a lab replay against a recorded oracle that was seeded with `general` (Gate V smoke seed) would now report
`task field parser_id differs` (lab naive vs oracle general); re-seed with `--parser-id naive` or accept. Canonical output (chunks, objects)
is unchanged: the fork uses the same chunker for both ids. Only TOC behaviour changes, and only for documents with `toc_extraction`.
Existing lab documents keep `general` rows; they now get the fork's TOC step on re-ingest.

## Verification
- builder: `./internal/ingestion/... ./internal/visioncanonical/... ./internal/service/... ./internal/entity/... ./internal/dao/...` all ok.
- Sidecar suite in the lab image (working tree mounted at /sidecar): 245 tests OK (1 skipped).
- Main session: harness defaults (make_spec.py --chat-base-url, lab_chat_setup.py BASE_URL), the compose.chat-stub.yml comment and the lab tenant model instance afbee063... base_url switched from the IP literal to http://chat-stub:18090/v1 (lab DB write). Historical evidence files keep the IP that ran.
