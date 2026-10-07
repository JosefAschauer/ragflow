# Re-vendoring P1 invariant 170 and the LLM cache (research map, 2026-10-07)

Read-only research. Sources: P1 `/home/jo/rf/ragflow_p1` at HEAD `2d3c63ea4` (read with
`git --no-optional-locks`), the lab tree at `spike/go-qdrant-rc1`. Vendored files are identical
to P1 at `3ce39fb67` (all 1231 manifest entries re-hashed against `git cat-file` blobs of
`3ce39fb67`: 0 mismatches). P1 anchors below are P1 HEAD lines; "vendor" anchors are the vendored
(pre-inv-170) lines.

## Summary

1. Inv-170 is ONE commit, `2d3c63ea4` (P1 `docs/develop/vision_rag_rebase_prompt.md:3495-3531`).
   It is the only commit between vendored head `3ce39fb67` and P1 HEAD. 18 files: 9 code, 5
   tests, 3 docs, 1 script. 14 are allowlisted for vendoring (9 code + 5 tests); 4 modified
   vendored files differ from P1 HEAD by inv-170 only. No other drift exists.
2. It can be re-vendored alone. The closure is internal to the 14 files: no new imports, no new
   modules, no new third-party dependency. The two new tests add 2 manifest entries
   (1231 to 1233) and add no `dynamic_import_files` entry.
3. Re-vendoring BREAKS plan mode as written. `canonical_plan.py:235` requires
   `doc_updates == [{"chunk_num": 0}]` and its `Documents` class has no `reset_chunk_counts`;
   the new `queue_tasks` calls `DocumentService.reset_chunk_counts` (P1 `task_service.py:~722`)
   and has a new zero-range FAIL branch. Plan mode needs an adapter change and re-acceptance.
4. Text path (embed, insert): one observable change. Main-insert checkpoint is now
   `dict.fromkeys`-deduplicated (P1 `chunk_service.py:482`), so a chunk set with duplicate ids
   yields a different `task.chunk_ids` string. Everything else in the text path is byte-equal
   when `append_task_chunk_ids` is False (default).
5. Vision path: `run_vision_sidecar` (`task_executor.py:1511-~1620`, vendor = P1) is untouched;
   vision modules are unchanged (vision_points_map.md:78). Only provenance
   (`source_head`, manifest sha256) changes; Go and replay fixtures pin both.
6. Lab adapters needed: (a) `TaskService.get_by_id` (read the checkpoint) for the append read;
   (b) `DocumentService.credit_task_chunks` replacing the `increment_chunk_num` adapter planned
   in gate_t_plan_v2 T2; (c) plan-mode `reset_chunk_counts`. Gateway: add a scoped `GET
   /task/chunk_ids`; keep `PUT` as replace (the fork writes the merged string itself). No
   Go column or migration is needed: Go applies absolute counts (`forkrun/runner.go:253`,
   `service/fork_document.go:204`) and has no reader of `task.chunk_ids`.
7. LLM cache: key = `xxh64(str(llm_name)+str(system)+str(user_prompt)+str(gen_conf))` hex (16
   chars), no prefix, no tenant; value = the post-regex answer text; TTL 86400 s; shared across
   all tenants and all callers in production's single Redis. Error answers ARE cached (F-T-3,
   verified with json_repair 0.60.1). A Go route can carry opaque key + value; derivation stays
   in vendored Python.
8. Rule conflict: L1 (`go_lab_rebase_prompt.md:18-27`) and `.claude/CLAUDE.md` Boundary say never
   re-copy from `ragflow_p1`. The 2026-10-07 operator decision needs to be recorded as an
   explicit, scoped exception, and `vendor_tool.py` cannot update in place (see section 1.4).
9. Recommended order: record the L1 exception, re-vendor (committed blobs only), repair plan
   mode and repeat the plan acceptance, add the checkpoint GET and credit adapters, then LLM
   cache route, then the TOC work of Gate T on top.
10. Largest risk: provenance pins (Go tests and recorded fixtures carry the old fork commit and
    manifest sha) and the plan-mode zero-range behavior change; both are mechanical but must be
    done together with the re-vendor in one reviewed commit.

---

## 1. The commit, its files, drift, closure

### 1.1 Commit
`2d3c63ea42b5af9d77ff2f73c1a30854a5b4ffae` "fix(inv-170): document/task lifecycle bookkeeping
stays true across reruns, failures, deletion and redelivery" (P1 parent `3ce39fb67`, inv-169).
`git log 3ce39fb67..HEAD` lists only this commit. P1 working tree: only `AGENTS.md` modified
(not allowlisted), so HEAD blobs = what is on disk for the allowlist.

Invariant text: `vision_rag_rebase_prompt.md:3495-3531` (a-h). Design:
`docs/develop/document_lifecycle_bookkeeping_DESIGN.md` (not vendorable).

### 1.2 Files (insert/delete counts from `git show --stat`)

| File | Vendored | Vendor == 3ce39fb67 | Differs from P1 HEAD by |
|---|---|---|---|
| `api/db/db_models.py` (+5) | yes | yes | inv-170 only: `Task.chunk_credit` (P1 :1469), `alter_db_add_column(... "task", "chunk_credit" ...)` (:2602) |
| `api/db/services/document_service.py` (+107/-38) | yes | yes | inv-170 only: `_add_chunk_counts` (:1089, undecorated), `reset_chunk_counts` (:1204), `credit_task_chunks` (:1230), settle FAIL purge uses `reset_chunk_counts` (~:1659-1672) |
| `api/db/services/file_service.py` (+4/-2) | yes | yes | inv-170 only: `delete_docs` no longer deletes task rows before `remove_document` (~:767) |
| `api/db/services/task_service.py` (+80/-17) | yes | yes | inv-170 only: `credit_doc_chunking_task` "last" marker (:125), `get_tasks` selects `chunk_credit` (:~375), `queue_tasks` (:585-766), `reuse_prev_task_chunks` (:768), `task_credit_totals` (:815), `_orphaned_mother_ids` (:825) |
| `rag/svr/task_executor.py` (+31/-8) | yes | yes | inv-170 only: legacy `insert_chunks(..., append_task_chunk_ids)` (:2732+), `_maybe_insert_chunks` (:~3096), `credit_task_chunks` calls (:~2374, ~3147, ~3200), `_wait_for_task_schema` (:~3532) |
| `rag/svr/task_executor_refactor/chunk_service.py` (+15/-2) | yes | yes | inv-170 only: `insert_chunks(append_task_chunk_ids)` (:306-344), `_recorded_task_chunk_ids` (:346-351), `_insert_main_chunks(recorded_ids)`, dedup write (:482) |
| `rag/svr/task_executor_refactor/post_processor.py` (+5/-3) | yes | yes | inv-170 only: `insert_toc_chunk` (:121-160) appends and `credit_task_chunks(..., "toc", 1, 0)`; import reorder |
| `rag/svr/task_executor_refactor/task_handler.py` (+6/-4) | yes | yes | inv-170 only: inline RAPTOR append (:~481), `credit_task_chunks` "raptor" (:~522), "chunking" (:~1073). `_build_toc` (vendor :1283-1336) unchanged |
| `rag/svr/task_executor_refactor/dataflow_service.py` (+1/-1) | yes | yes | inv-170 only: `credit_task_chunks` |
| `test/unit_test/api/db/services/test_document_service_purge.py` | yes | yes | inv-170 only |
| `test/unit_test/api/db/services/test_lifecycle_inv170.py` (new, 291) | no (new) | n/a | add |
| `test/unit_test/rag/svr/task_executor_refactor/test_chunk_checkpoint_inv170.py` (new, 128) | no (new) | n/a | add |
| `test/unit_test/rag/svr/task_executor_refactor/test_post_processor.py` | yes | yes | inv-170 only |
| `test/unit_test/rag/svr/test_task_executor.py` (+2) | yes | yes | inv-170 only |
| `docs/develop/document_lifecycle_bookkeeping_DESIGN.md`, `vision_rag_phase1_audit.md`, `vision_rag_rebase_prompt.md` | no (not allowlisted, `vendor_tool.py:25-37`) | | |
| `scripts/verify_vision_rebase.sh` (+15) | no | | |
| Migrations | none as files: the only migration is the one `alter_db_add_column` line in `migrate_db` (P1 `db_models.py:2580,2602`); `migrate_db` runs only in the API server (rebase prompt :3519-3520) | | |

So: no other changes accompany inv-170 in these 12 vendored files. Whole-tree: only these 18
files differ between the vendored commit and P1 HEAD.

### 1.3 Closure
- New code imports nothing new: `Task` and `Knowledgebase` are already imported in
  `document_service.py` (P1 :32); the new tests import only existing modules
  (`api.db`, `api.db.db_models`, `api.db.services.*`, `common.constants`,
  `rag.svr.task_executor_refactor.*`, peewee, pytest).
- `dependencies` block of the manifest is recomputed by `vendor_tool.audit`; expected change:
  none in `missing_local_imports` (currently 3, pinned by `test_vendor.py:test_real_manifest_bytes_and_origins`)
  and none in `dynamic_import_files` (the two new tests contain no `import_module`/`__import__`).
- The behavioral closure within the 14 files: `credit_task_chunks` needs `Task.chunk_credit`
  (db_models) and `_add_chunk_counts` (document_service); `queue_tasks` needs
  `reset_chunk_counts`, `task_credit_totals`, `_orphaned_mother_ids`; `insert_toc_chunk` needs
  `ChunkService.insert_chunks(append_task_chunk_ids)` and `credit_task_chunks`. Taking a subset
  breaks calls (e.g. `post_processor` without `chunk_service` raises TypeError on the new kwarg).
  Take all 14 or none.

### 1.4 Mechanics and rule conflict
- L1 forbids re-copy from P1 (`go_lab_rebase_prompt.md:18-27`; `.claude/CLAUDE.md` Boundary
  "never re-copy from ragflow_p1"). The operator's 2026-10-07 decision (Gate T plan v2 T5 had
  deferred it) is the exception; record it as a new L-entry or an L1 amendment naming the
  commit, scope (these 14 files) and method before copying.
- `vendor_tool.py` cannot update in place: `audit` opens the manifest with mode `"x"`
  (:~170) and `copy` refuses an existing vendor root (:~182). Options: extend the tool with an
  `update` action that verifies the current vendor against the old manifest, writes exactly
  the named blobs read from `git show 2d3c63ea4:<path>` (never the working tree), then
  re-audits; or audit into a scratch manifest and swap. Either way the new manifest's
  `source_head` becomes `2d3c63ea4...` and every `dirty` flag must be false.
- Manifest sha256 and `source_head` flow to results (`canonical_bootstrap.py:~350`
  `provenance`; Go `service/fork_document.go:101`). Pinned copies of the OLD pair
  (`3ce39fb67e23...`, manifest sha `900d5a67...`) to update or regenerate:
  `internal/ingestion/forkrun/runner_test.go:31,213`,
  `internal/ingestion/service/fork_redelivery_test.go:93,155`,
  `internal/ingestion/forkrun/testdata/fork_canonical_docling_outline.json`,
  `forkrun/record_manual_test.go`, `forkrun/vision_replay_manual_test.go`,
  `internal/visioncanonical/validate_test.go`, `vision_sidecar/CANONICAL.md`,
  `docs/develop/go_lab_rebase_prompt.md:21` (L1 text), recorded
  `docs/develop/audits/canonical_transport_20261002/*.json` (historical, leave).

## 2. What the new code does at runtime in the sidecar

### 2.1 Calls added (all conditional on the append or credit paths; main insert adds none)
- `ChunkService.insert_chunks(..., append_task_chunk_ids=True)` (P1 chunk_service.py:306-344):
  calls `self._recorded_task_chunk_ids(task_id)` (:346-351) = `TaskService.get_by_id(task_id)` and
  splits `task.chunk_ids`; returns `[]` when `write_interceptor` is set. Then
  `_insert_main_chunks` writes `" ".join(dict.fromkeys([*recorded_ids, *chunk_ids]))` via
  `TaskService.update_chunk_ids` (:482 + `_update_task_chunk_ids` :521-531). With
  `append_task_chunk_ids=False` nothing new is called; the write is the deduplicated list.
- `PostProcessor.insert_toc_chunk` (P1 post_processor.py:121-160): passes
  `append_task_chunk_ids=True`; on success (no `write_interceptor`) calls
  `DocumentService.credit_task_chunks(ctx.id, ctx.doc_id, ctx.kb_id, "toc", 1, 0)` (replaces
  vendor :154 `increment_chunk_num(doc, kb, 0, 1, 0)`).
- `credit_task_chunks` (P1 document_service.py:1230-1253), decorated `retry_deadlock_operation`
  + `DB.connection_context`, all inside `DB.atomic()`:
  1. `SELECT id, chunk_credit FROM task WHERE id=? FOR UPDATE`; missing row raises `LookupError`.
  2. `credit = dict(chunk_credit or {})`; phase total set to `[chunk_num, token_num]`;
     `UPDATE task SET chunk_credit=?`.
  3. deltas vs the phase's previous value; duration counted only once per phase.
  4. if any delta: `_add_chunk_counts` = `UPDATE document SET token_num+, chunk_num+,
     process_duration+ WHERE id AND kb_id` then `UPDATE knowledgebase SET token_num+, chunk_num+`;
     0 rows matched raises `LookupError` (:1089-1128).
  Returns `(chunk_delta, token_delta)`.
- `chunk_credit` semantics: JSON `{"phase": [chunks, tokens]}`; phases `chunking`, `toc`,
  `raptor`. Absent (pre-170 rows) is read by `task_credit_totals` (P1 task_service.py:815-822)
  as `len(chunk_ids.split())` chunks and 0 tokens. Migration: nullable JSON column
  (`JSONField(null=True, default={})`, P1 db_models.py:1469), added by the API server's
  `migrate_db` only (:2602); executors wait for it (`_wait_for_task_schema`, task_executor.py:~3532,
  main only).
- `queue_tasks` (P1 task_service.py:585-766) adds: `reset_chunk_counts(doc, sum, sum)` instead of
  `update_by_id(doc, {"chunk_num": ck_num})` (vendor :711); a zero-task early return that FAILs the
  document ("Nothing to parse", before `bulk_insert_into_db`/`begin2parse`); counter seeding
  moved inside the `try` with unqueued rows set `progress=-1`; mother-chunk orphan cleanup
  (reuse path only). These matter for plan mode, not index mode.

### 2.2 Existing lab adapters and what changes
`canonical_index.py:386-424` `install_adapters` patches `DocumentService.get_by_id` and
`TaskService.update_chunk_ids` only; the gateway client is `Gateway.set_chunk_ids`
(`canonical_index.py:185-186`, `PUT /task/chunk_ids {task_id, chunk_ids}`). Go side:
`forkindex/state.go:113-148` `serveCheckpoint` (replace, saves the first prior value for
compensation, `state.go:233-236`), `sql.go:45-73` `SQLTaskCheckpoint` (`ChunkIDs` read exists,
unused by HTTP), `dao/task.go:67-70` `UpdateChunkIDs` (replace).

Needed (index mode):
1. Patch `TaskService.get_by_id` (scoped like `update_chunk_ids`: refuse any task id other than
   `request["task"]["id"]`, `SideEffectDenied("task_scope")`) returning `(True,
   SimpleNamespace(chunk_ids=<gateway value or "">))`. Unpatched it hits peewee and the plan/index
   ORM guard (`peewee.Database.connect = deny`).
2. Gateway: new `GET /task/chunk_ids?task_id=...` served from `g.tasks.ChunkIDs` (scoped to
   `g.attempt.TaskID`, no mutation fence, returns `{"chunk_ids": str|null}`). Keep `PUT` as replace:
   the fork computes the merged string itself, so no server-side append is needed (and a server
   append would double-apply on redelivery, defeating `dict.fromkeys`). Optionally harden `PUT`
   to refuse a value that does not start with the attempt's last written value except on the
   first write (monotone within an attempt); not required for parity.
3. Replace the planned `increment_chunk_num` adapter (gate_t_plan_v2 T2) with a
   `DocumentService.credit_task_chunks(task_id, doc_id, kb_id, phase, chunk_num, token_num,
   duration=0)` adapter: scope-check ids, record `phase -> [chunks, tokens]` in the index result,
   return `(delta_chunks, delta_tokens)` (the TOC call ignores the value). Go applies it only when
   the TOC insert succeeded, as plan v2 says. Because `credit_task_chunks` is keyed by phase, a
   redelivered/duplicate TOC credit cannot double count in the adapter (assert one `toc` entry
   per range attempt).
4. Go row/ledger: no new column. Go's counts are absolute per run (`runner.go:253-254`,
   `fork_document.go:195-205`), the same property `chunk_credit` provides to Python, and nothing
   in Go reads `task.chunk_ids` (only `forkindex` touches it). If the operator wants the Go
   `entity.Task` to mirror the schema anyway: `internal/entity/task.go:22-37` has no
   `chunk_credit`; per AGENTS.md "Shared database schema", add it as a plain nullable longtext
   JSON column (a column, not an index, so name derivation does not apply) and note that only
   the API server's `migrate_db` adds it on the Python side; do not rely on a Go-only migration
   for a column Peewee also owns without adding the matching Peewee line (already present in the
   vendor after re-vendor, but the vendor is not a runtime owner of the lab DB). Recommendation:
   do not add it.

Needed (plan mode, `canonical_plan.py`): add `reset_chunk_counts(doc_id, chunk_num=0,
token_num=0)` to `PlanRecorder.install()`'s `Documents` (scope check, append to `doc_updates` as a
distinct tagged record); change `ranges()` check at `:235` from
`doc_updates == [{"chunk_num": 0}]` to the tagged reset `(0, 0)`; handle the zero-task branch
(fork now FAILs the document with `Nothing to parse` via `update_by_id`, no `bulk_insert`, no
`begin2parse`): the recorder must report it as an explicit plan outcome instead of
`BoundaryError("plan_record")`, and Go must produce the same FAIL text/state for a document with
no ranges. Also update the `task_service.py:NNN` line comments in `canonical_plan.py` (they cite
vendor lines; queue_tasks grows from 578-732 to 585-766).

## 3. Does re-vendoring change what Gates D and V verified?

- Chunk building (`canonical build_chunks`, `chunk_service.build_chunks`): no change (diff in
  `chunk_service.py` is confined to insert methods).
- Embedding (`EmbeddingService.embed_chunks`): not in the 14 files; unchanged.
- Insert (index mode): `ChunkService.insert_chunks` main path changes only by the dedup at
  `chunk_service.py:482`. Chunk ids are `xxh64(content + doc_id)`; chunks with equal content
  produce equal ids, and `chunk_count` is already computed as `len({c["id"]})`
  (`canonical_index.py:~495`), i.e. duplicates are possible. Effect: `task.chunk_ids` has each
  id once. Qdrant points are unaffected (insert unchanged). Repeat: Gate D index trial
  (`go_applier_20261003/index_trial.py` with `verify_index_readback.py`) and any oracle compare
  that includes the checkpoint string; add a duplicate-id fixture to pin both behaviors.
- Vision: `run_vision_sidecar` (`task_executor.py:1511-~1620`) has no call into any changed
  function and the module hunks all start at :2374 (vision_points_map.md:78). Gate V's
  vision acceptance does not need re-running for behavior, but because `source_head` and the
  manifest sha change, its recorded `provenance` and any golden request/result that embeds
  them must be regenerated; re-run the Gate V D-1 live check once as a smoke (the manifest
  hash is part of the Go trust path, `fork_document.go:101`).
- Plan mode (Gate P/canonical plan): changed, see 2.2. Repeat the plan acceptance (ranges for no
  pages, one pages entry, several entries, plus a zero-range document) and the
  `test_canonical_plan.py` pins.
- Unit tiers to repeat: `vision_sidecar/test_vendor.py`, `test_canonical*.py`,
  `internal/ingestion/forkrun`, `internal/ingestion/service`, `internal/visioncanonical` tests,
  `internal/ingestion/forkindex` tests.
- The oracle (production container, P1 code) already runs inv-170 if it runs HEAD; the vendored
  lab was the lagging side, so re-vendoring reduces oracle drift.

## 4. The fork's LLM cache

### 4.1 Derivation (identical for read and write; `rag/graphrag/utils.py`, vendor = P1)
`get_llm_cache(llmnm, txt, history, genconf)` (:201-210) and `set_llm_cache(llmnm, txt, v,
history, genconf)` (:213-218):
```
hasher = xxhash.xxh64()
hasher.update((str(llmnm) + str(txt) + str(history) + str(genconf)).encode("utf-8"))
k = hasher.hexdigest()        # 16 lowercase hex chars, no prefix, no separator between fields
```
Value read: `REDIS_CONN.get(k)`; empty/None is a miss (`if not bin: return None`). Value write:
`REDIS_CONN.set(k, v.encode("utf-8"), 24 * 3600)` (bytes; `RedisDB.set` :210-217 calls
`REDIS.set(k, v, exp)`, so `ex=86400`). The client uses `decode_responses=True`
(`redis_conn.py:131`), so reads return `str`. `RedisDB.get/set` swallow errors (return
None/False, `redis_conn.py:182-217`).

### 4.2 Use on the TOC path
`_build_toc` (vendor `task_handler.py:1283-1336`) calls `run_toc_from_text`
(`rag/prompts/generator.py:1990`), which makes only `gen_json` calls:
- batches: `gen_toc_from_text` (:1954-1967) `gen_json(system, user, chat_mdl,
  gen_conf={"temperature": 0.0, "top_p": 0.9})`;
- levels: `assign_toc_levels` (:1943-1946) `gen_json(TOC_LEVELS, str(toc_secs), chat_mdl,
  {"temperature": 0.0, "top_p": 0.9})`.
`gen_json` (:1459-1479): `get_llm_cache(chat_mdl.llm_name, system_prompt, user_prompt, gen_conf)`
first, with a late import inside the function (so patching the module attributes works); on a
hit returns `json_repair.loads(cached)`. Otherwise up to `max_retry=2` model calls; the answer
`ans` after the regex that strips `</think>` prefix and code fences is cached right after
`json_repair.loads` succeeds: `set_llm_cache(llm_name, system_prompt, ans, user_prompt,
gen_conf)` (note the argument order: `v=ans`, `history=user_prompt`). Key inputs:
`llm_name` = `model_config["llm_name"]` (`tenant_llm_service.py:714`, the bare model name),
`system_prompt`, `user_prompt`, and `str(gen_conf)` (Python dict repr, for example
`{'temperature': 0.0, 'top_p': 0.9}`). Because the key is built by the vendored Python on the
sidecar side from identical inputs, a Go route never recomputes it.

### 4.3 Error answers (F-T-3): cached, confirmed
Model errors are returned as text, not raised: `Base._exceptions_async` returns
`"**ERROR**: {code} - {detail}"` (`chat_model.py:493-507`), `async_chat` returns it as the answer
(:968-970), and `LLMBundle.async_chat` passes it through (`llm_service.py:577-616`). In
`gen_json`, `json_repair.loads` does not raise on it: with json_repair 0.60.1 (the locked
version, vendor `uv.lock:3596`; run from the lab's `.runtime/vision/site-packages`),
`loads("**ERROR**: RATE_LIMIT_EXCEEDED - boom")` returns `''`, and
`loads('**ERROR**: ... - Error code: 500 - {"error": {"message": "x"}}')` returns the dict
`{'error': {'message': 'x'}}`. `set_llm_cache` therefore stores the error text for 24 h, and the
next call returns `json_repair.loads(cached)` (`''` or the dict) without calling the model.
Consequences for the plan: (i) a transient provider error poisons that exact request for a day;
(ii) a levels call that returns an error string yields `''`, so `run_toc_from_text` returns `[]`
(no TOC) and the task SUCCEEDS; only a raised exception fails it. gate_t_plan_v2 "Failure
semantics" and acceptance 3 ("level call failing, task fails") must use an exception-raising
stub (HTTP-level failure that exhausts `LLM_MAX_RETRIES` still returns an error string in the
Base class, so check which path the stub triggers) and state the cached-error behavior.
A lab equivalent that keeps parity stores the error text too; refusing to store `**ERROR**`
values is a deliberate deviation (and a real fix) that must be recorded as such, not slipped in.

### 4.4 Tenant sharing
Not tenant-scoped: the key has no tenant, factory, base url or user. The Redis is the fork's
single instance (also used by GraphRAG extractor/search, RAPTOR, chunk post-processing:
`graphrag/general/extractor.py:747,854`, `graphrag/search.py:41`,
`advanced_rag/knowlege_compile/raptor.py:212,223`, `chunk_post_processor.py:104-364`). Any tenant
using the same bare model name with identical system prompt, user text and gen_conf hits the
same entry. Same-text collisions across tenants return the same model output, so the leak
surface is "someone with the exact prompt text", but a tenant on a different provider with the
same model name shares results. Also fields are concatenated without separators, so
`("a","bc")` and `("ab","c")` collide (fork behavior, not to fix here).

### 4.5 Byte-compatible Go-owned Kvrocks equivalent (gateway route)
- Key string: the 16-hex `xxh64` digest exactly as above (validate `^[0-9a-f]{16}$` at the
  gateway). Store under the lab Kvrocks. Byte compatibility with production's Redis keys matters
  only if a store is ever shared or dumped, which the boundary forbids; so a lab namespace prefix
  such as `forkllm:` is safe and recommended (Go's other caches use `kc:`, `chunkcache.go:~60`),
  provided the prefix is applied in Go and never leaks into the key the sidecar computes.
  If the operator wants literal key equality, store the bare 16-hex key (no collision with
  Go's prefixed keys).
- Value: the raw UTF-8 bytes of `ans` as a string (no JSON wrapping, no length prefix); read
  returns the same string; an empty string is a miss (`if not bin`).
- TTL: 86400 s set by the gateway on every write (the sidecar does not choose it); the fork
  resets TTL on every `set`, never on `get`. `kvrocks.Client.Set(ctx, key, value, exp)` and `Get`
  exist (`internal/engine/kvrocks`, `chunkcache.Store` interface).
- Route shape: `GET /llm_cache?key=<hex>` -> `{"value": "<str>"|null}`; `PUT /llm_cache
  {"key","value"}` -> `{"ok":true}`, strict-object parsing like the other routes
  (`readStrictObject`), size cap on value (not a fork rule; choose and record, a TOC answer is
  small), UTF-8 validity check. Writes run under `g.beginMutation()`/`endMutation()` so a stopping
  or cancelled attempt does not write (L24); the cache is not covered by purge or ledger
  compensation and needs neither, because it is TTL-bound and content-keyed.
- Sidecar side: patch `rag.graphrag.utils.get_llm_cache` and `set_llm_cache` by name (review
  finding 13) to call the gateway; return `str` on hit and `None` on miss or gateway error
  (mirrors `RedisDB.get`'s swallow), and `True/None` on set. These run synchronously inside
  `asyncio.run` in a worker thread (`_build_toc` is `to_thread`); the sync `httpx.Client`
  usage is the same blocking pattern as the fork's Redis calls.
- The oracle side (production) must have its Redis flushed per recording (finding 25), or runs
  are not comparable; the lab cache must be flushed (key prefix delete) per acceptance run too.

## 5. Risks and recommended order

### Risks
1. L1/Boundary conflict: re-copy from P1 is forbidden unless explicitly excepted; do it only
   from committed blobs (`git show 2d3c63ea4:<path>`), never the P1 working tree (which has
   unrelated untracked files and a modified `AGENTS.md`).
2. Plan mode regression (section 2.2): must be fixed in the same change as the re-vendor, or
   plan acceptance fails closed (`Closed` raises on `reset_chunk_counts`).
3. Zero-range documents: fork FAILs with "Nothing to parse"; Go and the plan adapter must agree
   (message, state, no task rows, no counter seed). This is a parity behavior change visible to
   users.
4. Dedup of `chunk_ids` changes the checkpoint bytes for duplicate-id chunk sets. Low impact (Go
   never reads it) but it is an observable difference from the Gate D oracle if the oracle was
   recorded pre-inv-170.
5. Provenance pins: Go tests and replay fixtures embed old `fork_commit` and manifest sha;
   miss one and tests fail or, worse, a stale fixture is accepted.
6. `get_by_id` is a side effect the ORM guard denies; forgetting the adapter makes the TOC
   insert fail only on the append path (after the main insert succeeded), leaving chunks inserted
   and the checkpoint un-appended; the attempt then compensates through the existing
   failure path.
7. Cached errors (F-T-3) can make Gate T acceptance flaky across runs unless the cache is
   flushed per run; stubs keyed by request hash must not rely on the cache being cold in only
   one side.
8. TTL/size abuse: the gateway cache route accepts content from the sandboxed sidecar; keep
   key and size validation strict so it cannot be used as a general store.
9. Redelivery of the credit adapter: the Go side applies absolute counts, so no double count;
   verify with the existing redelivery test (`fork_redelivery_test.go`) extended to a TOC range.

### Order
1. Record the L1 exception (scope: the 14 files at `2d3c63ea4`, committed blobs only, method,
   reviewer) in `go_lab_rebase_prompt.md` L1 and the ledger.
2. Extend `vendor_tool.py` with a verified in-place update (or an equivalent reviewed step);
   re-vendor the 14 files; regenerate `manifest.json` (`source_head`, 1233 files, deps block
   unchanged); run `test_vendor.py`.
3. Repair plan mode (`canonical_plan.py`: `reset_chunk_counts`, `ranges()` check, zero-range
   outcome, line comments) with mutation-checked pins; align Go for the zero-range document.
4. Update provenance pins and regenerate replay fixtures; run Go unit tiers for
   `forkrun`, `service`, `visioncanonical`, `forkindex` through `bash build.sh --test <pkgs>`.
5. Add the index-mode adapters: `TaskService.get_by_id` and `credit_task_chunks`; gateway
   `GET /task/chunk_ids`; pins for append (main replace, TOC append, redelivered TOC appends
   once, ids not duplicated), credit (once per range) and scope refusal.
6. Repeat the Gate D index trial and the plan acceptance; one Gate V smoke (section 3).
7. Add the gateway LLM-cache route plus sidecar patch (section 4.5) with its own pins
   (key validation, TTL, error-text parity, cancelled-attempt refusal).
8. Then Gate T's TOC steps (T2-T7) on the re-vendored fork, updating plan v2: T5 becomes
   "inv-170 vendored, append and credit pinned", the T2 cache bullet becomes the Go-owned
   route, and acceptance 3 reflects 4.3.
9. Review: gpt-6.1-sol on the plan delta first (steps 1-3 and 5-7 are behavior changes), then
   on the diff.
