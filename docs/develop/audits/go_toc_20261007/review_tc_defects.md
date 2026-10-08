# Review: commit 9b6911c63 (Gate T defects T-c-1, T-c-2)

Reviewer: codex gpt-6.1-sol (profile: default), every finding re-verified in-model against the code (2026-10-08).
Read-only; no tests run against vision_sidecar, no containers, no LLM/cloud. One stdlib CPython probe (system python3 -I)
confirmed the socket audit-event shapes.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (pre-existing code, in the requested check (1)) | vision_sidecar/canonical_bootstrap.py:102-112 | The hook decides only `socket.getaddrinfo`, `socket.connect`, `socket.connect_ex`, `socket.bind`. `socket.sendto` / `socket.sendmsg` (address carried in args[1]) and `socket.gethostbyname` / `gethostbyname_ex` / `gethostbyaddr` / `getnameinfo` fall through and are admitted. Probe: `sendto(b'x', ('127.0.0.1', 9))` emits `socket.sendto (('127.0.0.1', 9),)` with no getaddrinfo/connect event; `gethostbyname('localhost')` emits only `socket.gethostbyname`. In index mode (L22, sidecar runs as a child in the ingestor container with lab, model-egress and chat-stub networks) fork code could send UDP to any reachable IP or resolve any name, which L3 ("denied ... network") says cannot happen. | Deny `socket.sendto`/`socket.sendmsg` unless `(_host(addr[0]), _port(addr[1]))` is in `_CONNECT_ALLOW` (addr = args[1] for sendto, args[2]/address for sendmsg), and deny the gethostby*/getnameinfo events outright (or admit only `_RESOLVE_ALLOW` hosts through `_host`). Pin each with a direct `b.audit(...)` call. | VERIFIED |
| 2 | Medium | docs/develop/go_lab_rebase_prompt.md:940-943 (L28 Scope); no invariant for the translation | L28 still says "`general` with `toc_extraction` gets the fork's page-size effect and no TOC", but the lab now sends `naive` for every Go-stored `general` row, so Go-API documents do get a TOC. No invariant names `forkParserID`/`entity.BuiltinParserAliases` as anchors or the new pins. Rebase hazard: `builtin_registry.go` is an upstream file; a conflict resolution that restores upstream's inline `{"naive": "general"}` (or upstream adding a second alias there) leaves `entity.BuiltinParserAliases` stale, and `TestForkSeesTheLegacyParserIDOfABuiltinAlias` stays green because it only exercises the entity table. Same gap for the bytes-host normalisation under L3 (pin `test_endpoint_allowlist_admits_a_name_httpx_resolves_as_bytes` not listed). The commit also leaves `go_migration_execution.md` and the seam RFC untouched (project rule: pin + rebase prompt + ledger in the same commit). | Amend L28 Scope (fork predicate on the id Go sends; Go sends `entity.LegacyParserID(doc.parser_id)`), add anchors `internal/entity/dataset.go`, `forkrun/runner.go:forkParserID`, `pipeline.builtinAliases` must return `entity.BuiltinParserAliases()`, and the pins; add the bytes-host pin to L3. Optionally pin in pipeline tests that `builtinAliases()` equals `entity.BuiltinParserAliases()`. | VERIFIED |
| 3 | Low (latent) | internal/entity/dataset.go:76-83 | `LegacyParserID` inverts by ranging a map; if the table ever gains two legacy ids for one canonical id, the result depends on Go map iteration order (non-deterministic per call), and `TestLegacyParserIDInvertsTheAliasTable` would fail only intermittently rather than reject the table. Today's single entry is deterministic. | Make the inverse explicit and checked: build it once, and add a test asserting the alias table is injective (no two legacy ids share a canonical id, no canonical id is itself a legacy key). | VERIFIED (latent, no current failure) |
| 4 | Low (test strength) | vision_sidecar/test_canonical_index.py:385 | The "trailing dot stays denied" case uses `localhost.` on `port + 1`, so it is denied by the port mismatch alone and does not pin trailing-dot exactness (the notes claim it does). | Use `http://localhost.:%d/` on the admitted `port`, keep a separate other-port case. | VERIFIED |
| 5 | Low (doc accuracy) | docs/develop/audits/go_toc_20261007/tc_defects_fix_notes.md:1, 71-73 | Title says "(uncommitted)"; the "Not changed (still IP literals)" bullet lists make_spec.py/lab_chat_setup.py/compose comment, which this same commit changed (line 108 says so). Its open question (does the LLM-cache key include the base URL?) is answerable on the oracle side: `get_llm_cache`/`set_llm_cache` (vendor/rag/graphrag/utils.py:201-218) hash only `llmnm + txt + history + genconf`, so the base URL does not enter the key (the lab routes through Go's LLMCache keyed on the model's bare name). | Drop "(uncommitted)", delete the stale bullet, record the cache-key answer. | VERIFIED |

Codex also noted (not a defect): the Python pin `test_toc_follows_the_forks_naive_predicate_on_the_parser_id_it_is_sent` documents the fork
predicate and would survive a revert of the Go fix; the Go pin is the regression pin for the translation. The notes say this.

## Verified clean

- Host normalisation (canonical_bootstrap.py:80-88, 105-110): strict ASCII; undecodable bytes and non-str/bytes become `None`, which no
  allowlist holds. Punycode/IDNA A-labels are ASCII and decode to the same str; U-labels cannot reach the allowlist (canonical_index.py:72
  restricts hosts to `[A-Za-z0-9.-]`). Case: `urlsplit().hostname` (allowlist) and httpx/anyio (resolver) both lowercase, so they agree;
  trailing dot and case otherwise stay exact (fail-closed). Connect: IPv4 `(host, port)` and IPv6 `(host, port, flow, scope)` both read
  `[0]`/`[1]` (probe-confirmed shapes; CPython accepts bytes hosts for AF_INET, so normalising connect is correct, not wider);
  AF_UNIX str/bytes paths are not tuples and are denied. `_CONNECT_ALLOW` holds only resolved IP strings, so a bytes or str name on connect
  never matches. Allowlists remain exact sets; nothing wider is admitted. `bind` always denied.
- Parser-id translation: `entity.BuiltinParserAliases` is the only alias table in internal/ (other `naive`/`general` literals are a
  default-config map `common/parser_config.go:63`, a valid-id set `document_dataset_update.go:630`, a migration filter that already lists
  both, the dataset creation default `crud.go:56`, and unrelated tool/agentic labels). Every fork-bound id goes through `forkParserID`:
  plan `doc`, plan `chunking_config`, `forkTask` (canonical calls and `IndexRequest.Task`, runner.go:478-496), and the manual
  plan/record/replay tests use `planRequest`/`Runner`. Vision requests, `internal/visioncanonical` and the gateway `internal/ingestion/forkindex` read no parser id (grep of non-test files empty), so no consumer compares the translated task id with the stored row. The stored row is not
  written (`in.Doc.ParserID` read only; pinned in the new test).
- Chat config coherence: Go attaches `chat_model_config` from the sidecar's `plan.TOC` (runner.go:265-269), computed from the translated
  request, and index mode re-decides `toc_requested` on the same translated task, so `toc_inputs` cannot trip on the translation.
- Fork behaviour for `naive` vs `general`: FACTORY maps both to the naive chunker (chunk_builder.py:53-54, task_executor.py:160-161,
  `get_parser` lowercases). Other parser_id consumers key on `table`/`resume`/`one`/`knowledge_graph` (post_processor.py:69,
  raptor_utils.py:187, task_service.py:642/671, document_service.py:2053, infinity create_idx) or ignore the value (qdrant `create_idx`);
  `recording_context` is the Null context in the sidecar. Canonical chunks/objects for existing Gate D/V documents are unchanged; only
  the TOC step changes, and only with `toc_extraction`.
- Side effects that do change: the fork's task digest hashes `chunking_config` (task_service.py:673-684, includes parser_id), so
  plan range digests for `general` rows change; Go stores them only in the ledger row (runner.go:274-276), `ledgerID` excludes the digest,
  and the replay does not compare it. Replays against oracles seeded with `general` now fail the hard `parser_id` key
  (vision_replay_manual_test.go:183), as the notes state: re-seed with `make_spec.py --parser-id naive`.
- Goldens `vision_sidecar/testdata/go_vision_index_request.json` and `go_toc_index_request.json` already carry `naive`; `testInput()` uses
  `naive`. Harness defaults (`make_spec.py --parser-id naive`, `--chat-base-url` and `lab_chat_setup.py BASE_URL` = `http://chat-stub:18090/v1`)
  match the conf template; the stub service has network alias `chat-stub` on `ragflow-go-lab_chat-stub`, joined by go-app and the oracle.
  No IP literal `172.24.0.2` remains outside the audit evidence.
- Pins real: removing `forkParserID` at any of the three sites fails `TestForkSeesTheLegacyParserIDOfABuiltinAlias` (general -> naive asserted
  at plan doc, chunking config and every task); dropping either `_host` call fails the bytes-host test (anyio getaddrinfo with bytes; direct
  bytes connect to the admitted IP); latin-1 decode fails on the `b"\xff"` assertions. Mutation claims assessed from source, not re-run.
- Codex left the tree unchanged (`git status --short`: only untracked .codegraph/, .serena/).

## Evidence gap

The combination this commit creates (task `naive`, stored row `general`) has not run end-to-end: every Gate T acceptance run set the
rows to `naive` by SQL (slice_tc_notes.md). "Existing lab documents now get the fork's TOC step on re-ingest" is asserted, not observed.
Observing it needs a lab re-ingest of a `general` row with `toc_extraction` (outside this review). `bash build.sh --test` for
./internal/entity, forkrun, pipeline could not run on this host (office_oxide native library missing under ~/ragflow-native-libs);
the commit reports green runs in the builder.

## Tests touched

internal/entity/dataset_parser_alias_test.go (new), internal/ingestion/forkrun/runner_test.go (`planCalls` capture + new test),
vision_sidecar/test_canonical_index.py (bytes-host test), vision_sidecar/test_canonical_plan.py (fork-predicate test). Not re-run here.

## Verdict

SHIP WITH FIXES. No functional defect introduced by the commit. Fix #2 (rebase prompt L28/L3 anchors and pins) in the same slice; #1 is
a pre-existing L3 hole in the hook this commit edits and should be closed next; #3-#5 are low.
