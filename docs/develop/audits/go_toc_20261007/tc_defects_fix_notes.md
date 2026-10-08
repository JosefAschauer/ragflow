# Gate T defects T-c-1 and T-c-2: fixes (commit 9b6911c63; review fixes below)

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
- Harness defaults (`make_spec.py --chat-base-url`, `lab_chat_setup.py BASE_URL`) and the `docker/compose.chat-stub.yml` comment use
  `http://chat-stub:18090/v1` too (changed in this commit). The LLM-cache key does not include the base URL: the oracle's vendor
  `rag/graphrag/utils.py` `get_llm_cache`/`set_llm_cache` (lines 201-218) key only `llmnm + txt + history + genconf`, and the lab routes through
  Go's cache keyed on the model's bare name. A different base URL between oracle and lab therefore cannot change cache hits.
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

## Review fixes (review_tc_defects.md, findings 1-5 and the fixture loose end; uncommitted)

All five findings re-verified against the code before acting.

### 1. Audit hook: datagram sends and name lookups (`vision_sidecar/canonical_bootstrap.py`)
Event arg shapes (system python3 probe, CPython 3.10; the shapes are the documented ones): `socket.sendto` `(sock, address)` for both the 2-arg and
3-arg call; `socket.sendmsg` `(sock, address)` (event also fires on a connected socket with address `None`); `socket.gethostbyname` `(name,)`
and gethostbyname_ex emits the same event; `socket.gethostbyaddr` `(ip,)`; `socket.getnameinfo` `(sockaddr,)`.
Rules: sendto/sendmsg admitted only when `(_host(addr[0]), _port(addr[1]))` is in `_CONNECT_ALLOW` (same as connect; IPv4 and IPv6 tuples,
bytes host normalised; None/str/short tuples denied). `gethostbyname` admitted only for a name some admitted endpoint uses (`_RESOLVE_ALLOW` hosts,
any port: the event carries no port, and a connection still needs the resolved IP in `_CONNECT_ALLOW`, so this is no wider than getaddrinfo
for that host). `gethostbyaddr` and `getnameinfo`: always denied (reverse lookups ask a resolver about an arbitrary address).
Probe for newly denied needs: the whole sidecar suite in the lab image (Python 3.13.11, `/lab-python`) ran with a recording audit hook installed
via `sitecustomize` (so subprocesses were recorded too), 245 tests OK (1 skipped). Events seen: getaddrinfo 72, connect 94, bind 25,
gethostbyaddr 22, and no gethostbyname, getnameinfo, sendto, sendmsg. All 22 gethostbyaddr events were `('127.0.0.1',)` from
`http.server.HTTPServer.server_bind` (`socket.getfqdn`) in the tests' own local servers, created before any sidecar hook is installed;
none comes from sidecar or vendored code. Grep of `vision_sidecar` (non-test) and of the image's httpx, httpcore, anyio, h11, urllib3, requests,
qdrant_client, pdfplumber, pdfminer, openai: no call of gethostby*/getnameinfo/getfqdn in any request path (urllib3 mentions gethostbyname only
in comments; anyio's `getnameinfo` wrapper and its UDP sendto/sendmsg are unused by httpx/httpcore TCP; grpc's native module
matches only as a binary and is not used in index/canonical/vision/TOC). Hence nothing the fork needs is newly denied.
Pin: `test_canonical_index.py::IndexBoundaryTests::test_audit_hook_decides_datagram_and_name_lookup_events` (direct `audit` calls, denied with
empty allowlists, admitted inside, wrong port/IP/None/str/undecodable bytes/trailing-dot name denied).

### 2. Rebase prompt and ledger
`docs/develop/go_lab_rebase_prompt.md`: L28 Scope amended (Go-stored `general` rows get the TOC; the fork receives its own parser id via
`forkrun.forkParserID` / `entity.LegacyParserID`); new bullet "Parser-id translation" with the anchors (`entity.BuiltinParserAliases`,
`entity.LegacyParserID`, `forkParserID`, `pipeline.builtinAliases`) and the pins; L3 gains a network-events bullet with the bytes-host pin, the
trailing-dot pin and the new datagram/lookup pin. New Go pin `pipeline.TestBuiltinAliasesAreTheEntityTable` (rebase guard for the upstream
`builtin_registry.go`). `go_migration_execution.md`: one line in the Gate T paragraph (T-c-1/T-c-2 fixed); the main session writes the full entry.

### 3. Alias table one-to-one (`internal/entity/dataset.go`)
`LegacyParserID` now reads an inverse map built once at package init (`legacyByCanonical`); new `TestBuiltinParserAliasesAreOneToOne` rejects two
legacy ids sharing a canonical id, a canonical id that is itself a legacy key, a self-alias, and an inverse of a different size.

### 4. Trailing-dot pin
`test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes` now fetches `http://localhost.:<admitted port>/` (denied by exactness alone) plus
a separate `localhost:<port+1>` case.

### 5. These notes
Title, the stale "still IP literals" bullet and the cache-key answer fixed above.

### Mutation table (each applied to the source, the named test run, source restored)
| Mutation | Result |
|---|---|
| remove sendto/sendmsg from the deny set | killed (datagram pin) |
| sendto/sendmsg admit ignores the port | killed |
| sendto/sendmsg admit drops `_host` | killed |
| gethostbyname admit condition made false | killed |
| gethostbyname admits any name | killed |
| gethostbyname admit drops `_host` (bytes name) | killed |
| gethostbyaddr removed from the deny set | killed |
| getnameinfo removed from the deny set | killed |
| `_host` strips a trailing dot | killed (trailing-dot pin on the admitted port; the old `port+1` case could not catch this) |
| `pipeline.builtinAliases()` returns an inline map with an extra alias | `TestBuiltinAliasesAreTheEntityTable` killed |
| entity alias table gains a second legacy id for `general` | `TestBuiltinParserAliasesAreOneToOne` and `TestLegacyParserIDInvertsTheAliasTable` killed |

### Verification (after the fixes)
- Builder `./internal/ingestion/... ./internal/entity/...`: all ok (forkrun, pipeline, entity included).
- Sidecar suite in the lab image: 246 tests OK (1 skipped).

### Loose end: `o1-whole.fixtures.json` 32 vs 31 entries
The committed file is the union of four scenarios rendered from one recording (`scenarios`: happy 31 requests, `batch500:19` 31, `all500` 30,
`levels_error` 31): 30 batch requests (identical across scenarios) plus 2 levels requests (kind `levels`, hashes `00a06196...` and `a45f0040...`).
The second levels request exists because in `batch500:19` one failed batch changes the levels prompt (72 entries instead of 86). The re-render
in the name-a run used the default scenario (happy only), hence 31. So the committed 32 is correct and nothing is stale: the extra entry is the
levels request of the failure-matrix row "one batch 500" (acceptance_t_matrix_lifecycle.md, gv-toc-e, 36 requests = 29 good batches + 6 tries of the failed
batch + the changed levels call). Acceptance (a) harvested 31 and its strict run had 31 hits, 0 misses (`harvest_check`: harvested 31, rendered 32,
missing 0, answer_differs 0); the 32nd entry is simply unused there. Committed file left unchanged. (The recording `/scr/runs/a/...` is gone, so the
re-render was not repeated; the explanation rests on the file's own `scenarios` and `harvest_check` and on render.log in run-a.)
