# RC-259 to RC-265: lab reach reads, 2026-11-25

Register entry "RC-259 to RC-265" (prod's RC-244 work, 2026-11-24) asked for one reach read per entry. Read against
`spike/go-qdrant-rc1` at `a5a269277`; vendored tree of merge `088ac73e3`. Code reads, CodeGraph callers and grep; no
lab run. The lab serves HTTP in Go, and Python runs only through `vision_sidecar/canonical*.py`. Chunk, index,
enrich and vg modes run one request per process; query, validate, admit, answer and probe are long-lived workers
(`LONG_LIVED_MODES`, `canonical_bootstrap.py:246`) that run successive frames on one loop. Reviewed by gpt-6.2-sol
(regular tier, SHIP WITH CHANGES, F1-F9 applied).

| Entry | Lab verdict | Basis |
| --- | --- | --- |
| RC-259 | No reach for the prod shape; drained on the verified chunk path | below |
| RC-260 | No reach | below |
| RC-261 | No reach | below |
| RC-262 | Go equivalent, no durable effect | below |
| RC-263 | No reach (code vendored) | below |
| RC-264 | No reach (code vendored) | below |
| RC-265 | No reach (code vendored) | below |

## RC-259 (default-gather early resume)

- Enumeration: `gather_ast.py` → `gather_sites.txt` (AST scan of `vendor/**/*.py` without `test/` and `api/apps/`):
  70 sites with default or explicit `return_exceptions=False`, 52 with `True`. `drain.py` → `drain_out.txt`
  classifies the handler around each site. The static import closure of every canonical entry is about 344-348
  modules, so it does not decide reach; reach below comes from read call chains.
- Verified chain (chunk mode): `canonical.py:406` → `canonical_bootstrap.py:511` `ChunkService.build_chunks` →
  `chunk_service.py:202-218` → `chunk_post_processor.py` keyword/question/metadata/tag gathers (`:123`, `:164`,
  `:244`, `:373`) and `chunk_service.py:287` (MinIO upload via `thread_pool_exec`). Each handler cancels the
  siblings and gathers them with `return_exceptions=True` before re-raising (`chunk_service.py:286-293` read), so a
  child raise is drained. Interruptions that bypass `except Exception` are not drained: a child cancel (the lab does
  not cancel `build_chunks` unless `ENABLE_TIMEOUT_ASSERTION` is set, which no lab config sets; grep, running
  containers not checked), the chunk-mode `SIGALRM` deadline that raises `SideEffectDenied`, a `BaseException`
  (`canonical_bootstrap.py:322-326`, `canonical.py:42`), and Go killing the subprocess on its timeout
  (`internal/visioncanonical/caller.go:84-86`). All three end in process exit.
- The prod RC-259 shape (a `finally` that restores state while threaded children still run) sits at
  `chunk_post_processor.py:1286` in `run_document_post_chunking_if_last`; its only caller chain is
  `TaskHandler.handle` (`task_handler.py:357` → `:1017`/`:1131` → `:1161`). Canonical entries construct
  `TaskHandler` (`canonical_index.py:785`) but never call `handle`; enrich and vg call `_run_artifact_enrichment` and
  `_run_visual_graph` only. No reach (CodeGraph callers).
- Tool-call gathers in `chat_model.py` (`:986`, `:1175`, `:3026`, `:3232`) swallow child exceptions in `_exec_tool`,
  so only cancellation could resume the parent early; reached through answer mode (`canonical_answer.py:694`,
  `rag_agent`), chain inferred.
- `drain_out.txt` classifies 67 of the 70 sites; the reviewer ran `drain.py` on the missing three (`t_ocr.py:73`,
  `flow/parser/parser.py:1482`, `sync_data_source.py:2372`): all drained in the handler. `drain.py` misses drains done
  through a helper: `knowlege_compile/runner.py:555` (listed TRY_NO_DRAIN) is drained by `except BaseException:
  await _cancel_pending()` (`runner.py:550-555`, `:457-464`).
- Not classified (no try around the gather; reach to a canonical mode unverified): `structure.py`, `wiki.py`,
  `wiki_incremental.py`, `canvas.py`, `dataset_*`, `pipeline.py:162`, `graphrag/utils.py:145`, `_common.py:884`
  (exact lines in `drain_out.txt`).
- Bounds: in the one-request modes the process exits after the request and `asyncio.run` teardown cancels and gathers
  leftover tasks. In answer mode (long-lived, where the `chat_model` sites run) the bound is the per-turn drain and
  retiring an unclean worker (`canonical_answer.py:404-412`: `tasks.begin_drain()`, `drain(loop)`,
  `tasks.unclean(turn_task)`). Both limit blast radius, not ordering inside a request.

## RC-260 (shared DNS pin)

- `pin_dns_global` callers (CodeGraph): `mcp_api.py` routes (not served), `misc_utils.py:88` (`_stream_one_get` ←
  `download_img` ← `user_api.py:228` route and tests), `agent/tools/crawler.py:79` (agent graph; no canonical entry
  imports `canvas_service`/agent). No canonical path calls `download_img` or `pin_dns_global` (`canonical_answer.py:572`
  imports `thread_pool_exec` from `misc_utils`, which pins nothing).
- Go: `internal/common/http.go:568-602` `AssertHostSafe` validates resolved IPs and returns one for the caller to dial;
  no shared map, so no shared-pin removal. `internal/syncer/connector/rest_api.go:805-812` not read.

## RC-261 (nav lock lease)

- No canonical entry references `dataset_nav`, `delete_nav_node` or `dataset_api_service`. Go owns nav deletion:
  `internal/service/nlp/datasetnav.go:1633` `deleteNavDoc` takes no lease itself. The delete runs under
  `removeNavLocked` → `withWriteLock` (`internal/ingestion/knowledge_compile/consumer.go:1873-1882`, `:351`) →
  `WithDatasetLock` (`scheduler.go:334-349`): a MySQL `SELECT ... FOR UPDATE` row lock held for the transaction, with
  no TTL to expire.

## RC-262 (swallowed cancel in provider verification)

- Python `_run_verification` is not imported by any canonical entry.
- Go equivalent: `internal/service/model_service.go:1451` `verifyProviderModel` never checks `ctx.Err()`; on a
  cancelled request each model's call fails and is recorded as `ModelVerifyFail` (`:1594-1598`), returned as
  "model verification attempts failed". The caller (`:1353-1368`) persists through `updateModelVerifyResults`, whose
  DAO reads use `db.WithContext(ctx)` (`internal/dao/tenant_model_instance.go:125`) with the same cancelled context,
  so the first read fails before any `UpdateByID` and nothing is persisted (a cancel that lands inside the persist loop
  can commit some rows, but those values were computed before the cancel). The effect is an error, or success if one
  type had already passed (`:1601-1621`), to a gone client, plus one "failed to persist" log line. A server-side
  deadline would take the same path. Low; no fix proposed.

## RC-263 and RC-264 (GraphRAG lease)

- Vendored `rag/graphrag/general/index.py` carries `_RenewingLockLease` with the prod ordering (`:769-772`) and the
  skipped `_persistent_store_tracking.__exit__` (`:762-768`; `cancel_and_wait` re-raises a child's exception,
  `common/misc_utils.py:298-336`). RC-263's precedence is described as intended in a docstring of the vendored
  `test/unit_test/rag/graphrag/test_lock_lease.py:234`, not asserted (that test lets renewal succeed; lost
  ownership is asserted only without a concurrent cancel, `:81`, `:172`).
- Reach: the lease runs under `run_graphrag_for_kb`/`generate_subgraph`, called from `TaskHandler.handle` and the
  legacy executor only. No canonical entry calls either (`canonical_index.py:785` constructs `TaskHandler` without
  `handle`; `canonical_vg.py:455` runs `_run_visual_graph`). Go has no GraphRAG builder (task-type bookkeeping only).

## RC-265 (think-log sink)

- `set_think_log_sink`/`reset_think_log_sink` are called only inside `if stream:` of vendored `rag_agent`
  (`dialog_service.py:5597`, `:5642`, `:5737`; read). The lab's only caller, `canonical_answer.py:694`, passes
  `stream=False`, so no sink is set. A future streaming consumer that breaks early would close the generator from the
  loop's finalizer task and hit the swallowed `ValueError`.
