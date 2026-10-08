# Review — Gate R plan v2 (2026-10-08)

Reviewer: codex gpt-6.1-sol (profile: default)

Read-only. Codex findings were re-verified against the code by the Claude reviewer agent, which
corrected Codex 4 (rollback is admissible today), downgraded Codex 3, and added findings 12–19.
Target: `gate_r_plan_v2.md` at `196343198`. `bac52b7fe` (`preflight_isolation.md`) landed after
the target; it is used only as evidence for round-1 finding 20. Anchors: `vendor:` =
`vision_sidecar/vendor`, `P1:` = `git -C /home/jo/rf/ragflow_p1 show HEAD:<path>`, `plan:` = the
target. Production was read only (source plus one `docker exec ragflow_test printenv`). No model was
called, and no file other than this one was written.

## Findings

### 1. High — R2 has no adapter for `DocumentService.get_by_id`, which `_collect_doc_info` calls for every document
- Claim (plan:76-80): each document's skip fields "come from the request"; "any other ORM access denied".
- Evidence: `vendor:rag/svr/task_executor_refactor/raptor_service.py:146-160` calls
  `DocumentService.get_by_id(doc_id)` for each doc id. The index-mode adapter
  (`vision_sidecar/canonical_index.py:540-545`) admits only `scope.doc_id` and returns only
  `id/kb_id/status`.
- Failure: a multi-document task is denied before generation, or reusing the index adapter loses
  `name/type/parser_id/parser_config`, which `_should_skip_raptor` and the doc-name fallback read.
- Fix: name a `DocumentService.get_by_id` adapter for the task's doc ids that returns the fork's view
  (`name`, `type`, `parser_id`, `parser_config` from `fork_document_config`) and returns `(False, None)`
  for a missing document, as the fork does. Pin it.
- Status: VERIFIED.

### 2. High — The adapter inventory is missing the model and store bindings `_run_raptor` needs
- Evidence:
  - `resolve_model_config(tenant, CHAT, kb_parser_config.llm_id or ctx.llm_id)`
    (`vendor:.../task_handler.py:427,459`). Gate T installs it separately
    (`canonical_index.py:705-708`, `install_chat_resolver`).
  - The `LLMBundle` constructor needs the `model_instance` unwrap and the Langfuse stub
    (`canonical_index.py:564-567`).
  - The embedding model and `vector_size` are arguments to `_run_raptor`. The fork builds them in
    `_bind_embedding_model` with an `encode(["ok"])` probe (`task_handler.py:363-415`). The plan does
    not say who builds them.
  - `settings.retriever` is `Closed()` in the bootstrap (`canonical_bootstrap.py:286`), and
    `chunk_list` runs through it (`raptor_service.py:312`). It must be rebound to a `Dealer` over
    the gateway connection.
  - `QdrantConnection.insert` runs the migration-state seams (`_assert_text_lexical_ready`,
    `qdrant_conn.py:1553-1564`). Index mode adapts them in `install_adapters`.
  - `settings.DOC_BULK_SIZE` sets both the insert batch (`chunk_service.py:331`) and the checkpoint
    cadence `256 // doc_bulk_size` (`:456`). Index mode takes it from the request
    (`canonical_index.py:571`). The plan does not name it.
- Failure: denied lookups before the first stub request, or `chunk_list` calls a closed store.
- Fix: list every adapter by name, including the index-mode ones R2 reuses, and pin each.
- Status: VERIFIED.

### 3. High — The 3600 s "fork timeout" is not enforced in production
- Claim (plan:13, 65-67, acceptance 4): `@timeout(3600)` bounds the task. The sidecar runs "under the
  fork's own 3600 s timeout", and acceptance 4 tests it.
- Evidence: `vendor:common/connection_utils.py:64-80`. `async_wrapper` applies `asyncio.wait_for` only
  when `ENABLE_TIMEOUT_ASSERTION` is set. When it is set, `attempts=2` re-runs the whole function, so
  the KB is computed a second time and the bound becomes 7200 s. `docker exec ragflow_test printenv`:
  `ENABLE_TIMEOUT_ASSERTION` is unset. The same applies to `_chat`, `_summarize_texts` and `summarize`
  (`@timeout(60*20)`) and `_embedding_encode` (`@timeout(20)`). The lab sidecar does not set it either
  (no match in `vision_sidecar/*.py` or `docker/`). Round-1 finding 6's "a KB the fork times out at
  1 h" was also wrong.
- Failure: acceptance 4 tests a bound production does not have, or the lab arms one silently. Either
  way the lab deviates without a record. The sidecar process bound "3600 s plus insert time" is not
  finite either (Codex 11).
- Fix: correct the fact. Then either mirror production (no compute bound, plus a finite process budget
  recorded like L22's) or arm a recorded deviation with a stated bound. Amend L22's budget list.
  Replace the timeout case in acceptance 4 with a budget-kill case: no partial settlement, then
  reclaim.
- Status: VERIFIED.

### 4. High — R1 misstates the fork's redelivery outcome; receipt and abandonment are not mirrored
- Claim (plan:47-49): "MaxDeliver exhaustion leaves the task in (0,1) and `run_index` refuses until
  `delete_index`, as the fork". This repeats round-1 finding 8's claim.
- Evidence: every fork delivery runs `TaskService.get_task(id, doc_ids)` → `_receive_task`
  (`vendor:api/db/services/task_service.py:321-350`). It appends "Task has been received.", sets
  progress to `random()/10`, and increments `retry_count`. At `retry_count >= 3` it writes progress -1
  "ERROR: Task is abandoned after 3 times attempts." and returns None. `collect` then settles the row
  at -1 (`vendor:rag/svr/task_executor.py:333-375`). A task stopped durably (progress < 0) is acked
  without running (`:326-330`). After the abandonment, `run_index` is allowed again.
- Failure: the lab leaves a task stuck where the fork abandons it after the fourth delivery.
  `trace_index` (`progress_msg`, `retry_count`) differs, and acceptance 2's "task row equal" cannot pass.
- Fix: mirror the receipt (message, progress, `retry_count`, abandonment at 3, ack of a durably
  stopped task) in Go's dataset-task dispatch. MaxDeliver then only bounds broker retries. Pin it.
- Status: VERIFIED (receipt, abandonment, and redelivery of the unacked PEL at startup plus the
  dead-consumer reaper, `task_executor.py:302,3345-3410`). The reaper's timing was not traced.

### 5. High — R4 requires a `chunk_credit` column the lab does not have and its pins forbid
- Claim (plan:106-110): task row `chunk_credit["raptor"]` set, credited by the delta. Plan:44-45:
  `trace_index` returns `Task.to_dict()`.
- Evidence: `internal/entity/task.go:21-36` has no `ChunkCredit`. `go_lab_rebase_prompt.md:291,386`
  (L13, L16) say Go keeps no `chunk_credit`, pinned by `TestGoTaskTableHasNoChunkCredit`. The fork's
  `Task` has `chunk_credit = JSONField` (`vendor:api/db/db_models.py:1469`), and `to_dict()` returns
  the raw `__data__` (`:248-249`). `entity.Task` also uses `omitempty` on `begin_at`, `progress_msg`,
  `digest`, `chunk_ids` and the timestamps, so it cannot serialize the fork's shape directly. The plan
  amends L16 prose only.
- Failure: R4 cannot be implemented as written. Storing the credit elsewhere breaks the promised
  `to_dict()` shape.
- Fix: decide where the credit lives. Either add the column, amend L13 and L16 and retire or rewrite
  `TestGoTaskTableHasNoChunkCredit`, or use a side table plus an explicit mapping for `to_dict()`.
  Pin the JSON wire form P1 returns, not the Peewee model.
- Status: VERIFIED.

### 6. High — The delete admission rule does not match what reaches the gateway
- Claim (plan:83-86): `delete_raptor_chunks` and the graph row's filter delete go to a `raptor/delete`
  route that Go executes only as `{kb_id, doc_id ∈ task, raptor_kwd or compile_kwd=raptor_graph,
  extra.raptor_method}` filters.
- Evidence:
  - `QdrantConnection.delete` (`vendor:rag/utils/qdrant_conn.py:1706-1745`) never sends a filter. It
    scrolls with the condition, deletes by storage ids, then scrolls again to verify. The gateway
    accepts only id lists (`internal/ingestion/forkindex/gateway.go:774-783`).
  - The fork's actual conditions are:
    - stale cleanup with `keep_method`: `{"id": [...]}` of rows from earlier tasks
      (`vendor:.../raptor_utils.py:73-105`);
    - `keep_method=None`: `{"doc_id", "raptor_kwd": ["raptor","raptor_tree"]}` (`:58-70`), used for
      `graph_raptor_x` when dataset-level summaries exist (`raptor_service.py:211-213`);
    - graph: `{"compile_kwd": "raptor_graph", "doc_id": [d]}` (`:801-806`). Its scroll finds nothing on
      Qdrant, so no delete is ever sent.
  - No fork condition uses `extra.raptor_method`.
  - Correction to Codex: the cancel rollback (`chunk_service.py:464-468,495-519`, `{"id": ids}` of this
    attempt's rows) is already admitted by `checkDelete` (`gateway.go:759-772`), because R3 journals
    those ids.
- Failure: if `delete_raptor_chunks` is not replaced by name, the `raptor/delete` route is never
  reached, and a stale-id delete is refused as "a point this attempt did not write". If it is
  replaced, R2 does not name the adapter.
- Fix: choose one. (a) REST passthrough: admit id deletes when each id's stored payload is a summary
  (`raptor_kwd` in `{raptor, raptor_tree}`) of a task doc or `graph_raptor_x` in this KB, and admit the
  scroll reads. (b) A named adapter for `delete_raptor_chunks` that sends the fork's exact condition to
  a Go route. Fix the rule text to the fork's real predicates.
- Status: VERIFIED.

### 7. High — The task lease does not exclude document lifecycle operations (L24)
- Evidence: purge, reparse and delete take `forkrun_<doc>` (`internal/ingestion/forkrun/lease.go:24-38`,
  L24 at `go_lab_rebase_prompt.md:610-640`). The RAPTOR lease is task-wide (plan:46). Nothing makes
  one wait for the other. R5 deletes summaries by `doc_id` but does not coordinate with a running task.
- Failure: a document is deleted or reparsed while RAPTOR is computing. Its summaries are purged, then
  RAPTOR inserts new ones for the deleted or reset document. If that document is `doc_ids[0]`, the
  credit lands on a missing row, or on a reset document whose counts it then inflates.
- Fix: state the coordination. Lifecycle guards can cancel and drain affected RAPTOR attempts first, or
  the RAPTOR attempt can take the run leases of its documents for the insert phase. Record any
  deviation from the fork, which does not coordinate either, as a candidate fork defect. Amend L24.
- Status: VERIFIED.

### 8. High — The journal reclaim is unsafe against an expired owner, and the task-keyed journal can delete another task's points
- Evidence:
  - Lease loss is detected asynchronously (`forkrun/lease.go:75-95`). The gateway admits a mutation on
    a local flag (`beginMutation`, `gateway.go:252-261`), not on an ownership generation. The plan
    fences only settlement (plan:46, 113-116). No code calls this "the document-run fence pattern".
  - Summary ids depend only on content and doc (`rag/utils/raptor_utils.py:147-149`), so two tasks can
    write the same ids.
  - The fork reports progress 1.0 at the end of compute (`raptor_service.py:209`: `(x+1)/len(doc_ids)`
    for the last document), and `run_index` admits a new task once progress is 1
    (`P1:dataset_api_service.py:1063-1070`).
- Failure:
  1. A stalled owner outlives its TTL. The new owner deletes the unsettled journal ids and reruns. The
     old owner then commits an upsert.
  2. Task A reaches progress 1 before inserting, so task B starts. A and B write identical summary
     ids. B settles, A crashes, and A's reclaim deletes B's settled points.
- Fix: make the ownership generation part of journal admission, of every mutation, and of progress and
  settlement. Drain or prove the earlier owner's admitted writes before the reclaim deletes anything.
  Either serialize RAPTOR writers per KB until settlement, or exclude ids that another settled task
  owns from the reclaim.
- Status: VERIFIED (mechanism). The stall timing is SUSPECTED, not reproduced.

### 9. High — Forwarding progress contradicts atomic DONE settlement
- Evidence: the fork emits progress 1.0 at the end of compute (`raptor_service.py:209`), then about
  0.8 during insert (`chunk_service.py:470-471`), then 1.0 "RAPTOR done" (`task_handler.py:524-526`).
  `update_progress` writes a value only when it exceeds the stored one (`set_progress` passes
  `respect_stopped`; `task_service.py:191-197`). The row therefore holds 1.0 from the end of compute,
  through insert and credit (`:522`). R5 promises credit, DONE and the journal in one
  transaction, while R2 says `progress_cb` is "forwarded to Go, which writes task progress".
- Failure: `trace_index` shows 1.0, and `run_index` admits a new task, before insert, credit or
  settlement. A crash then leaves a task that looks DONE but has no credit. A late progress write can
  also overwrite a pause.
- Fix: say which progress values Go writes before settlement. Either mirror the fork's 1.0 and record
  the fork defect (F-R candidate: `run_index` admits a second task mid-insert), or hold terminal
  progress for settlement as a recorded deviation. Fence every SQL write, progress included, against
  cancellation.
- Status: VERIFIED.

### 10. Medium — `progress_cb` must raise on cancel as the fork's `set_progress` does
- Evidence: the fork's `set_progress` raises `TaskCanceledException` whenever the task is cancelled
  (`vendor:rag/svr/task_executor.py:259-283`). Cancellation during insert therefore aborts
  `_run_raptor` from inside `progress_cb(-1, "Task has been canceled.")` (`chunk_service.py:416-425,458-468`)
  before cleanup and credit. Index mode's `ProgressRecorder` never raises
  (`canonical_index.py:404-423`). If `progress_cb` does not raise, `insert_chunks` returns False and
  `_run_raptor` continues to cleanup, graph and `credit_task_chunks(len(chunks))`, then reports
  "RAPTOR done" (`task_handler.py:478-526`).
- Failure: a run cancelled during insert credits rows it rolled back and reports done.
- Fix: the progress adapter raises `TaskCanceledException` when the attempt's cancel probe is set, and
  only then. Pin it with a cancel-during-insert case. Acceptance 4 has only "cancel mid-layer".
- Status: VERIFIED.

### 11. High — Ordered stub answers do not fix the order summaries are appended in (round-1 finding 17 stays open)
- Claim (plan:139-143): the stub releases answers in the recorded order, and labels are replayed
  through a wrapper.
- Evidence:
  - A summary is appended after `_embedding_encode` returns (`raptor.py:398-405,826-839`), inside the
    `chat_limiter` block (`:382`).
  - The embed cache differs: Redis in the oracle, an in-process dict in the lab (plan:69). Hit or miss
    changes the latency between the chat answer and the append.
  - `chat_limiter` is `MAX_CONCURRENT_CHATS`: 32 in production (`printenv`), default 10 in the lab
    (`vendor:rag/graphrag/utils.py:44`). It governs which requests are even in flight.
  - The stub logs a request when it decides, before replying (`harness/chat_stub.py:251-258`).
  - `clustering` is a method (`raptor.py:319`, called at `:873`). Replaying labels means replacing it
    at runtime. That is not a vendored byte change (L1 holds), but it substitutes computation, which
    L13 ("only side effects are adapted") does not cover.
- Failure: B's embedding finishes before A's, so the next layer's inputs are permuted. The replayed
  labels then group different summaries, and prompts and rows diverge. Holding answers for a request
  that the limiter has not yet admitted can deadlock.
- Fix: record and replay order at the append, for example a test-only wrapper around
  `summarize`/`_summarize_texts` that releases completions in the recorded order. Use the same
  `MAX_CONCURRENT_CHATS` and an empty embed cache on both sides, and name the setting. Declare the
  clustering and append replay as a test-only adapter with an L13 note. Keep the claim at "same
  clustering outcome ⇒ same rows".
- Status: VERIFIED.

### 12. Medium — `MAX_CONCURRENT_CHATS` is not pinned for the raptor mode
- Evidence: production sets 32. The sidecar sets nothing, so the default is 10
  (`rag/graphrag/utils.py:44`). The limiter also spans each summary's embedding call (`raptor.py:382-405`).
- Failure: different concurrency gives a different completion order (F-R-2) and different load on the
  embedding runtime. Any acceptance against the fork's settings is off.
- Fix: carry production's value into the raptor-mode environment, or record the deviation. Pin it.
- Status: VERIFIED.

### 13. Medium — The digest "as the fork computes it" needs Python `str()` of the first document's chunking config
- Evidence: `queue_raptor_o_graphrag_tasks` (`vendor:api/db/services/document_service.py:2070-2099`,
  identical in P1) hashes `str(v)` for every key of `DocumentService.get_chunking_config(doc_ids[0])`
  (`:1357-1380`: document `parser_config`, `size`, `content_hash`, KB `language`/`embd_id`, tenant
  model ids). It then hashes doc_id, the pages and the type. `str()` of `parser_config` is a Python
  dict repr: quote choice, `True`/`None`, float repr. The lab's `document.parser_config` is upstream's,
  not the fork's (L18).
- Failure: Go's digest differs from the fork's for the same inputs, or is fed the wrong
  `parser_config`.
- Fix: name the inputs (which table supplies each field) and compute the digest with Python
  semantics. Either compute it in the sidecar or pin it against recorded digests. Otherwise record that
  no consumer reads a RAPTOR task's digest and drop the parity claim.
- Status: VERIFIED.

### 14. Medium — The pause branch must keep the fork's conditional update
- Evidence: `P1:dataset_api_service.py` `delete_index` sets progress -1 with the paused message only
  `where progress >= 0 and progress < 1`. Plan:58 states the change without that condition.
- Failure: `wipe=false` on a DONE or FAILED task rewrites it as paused.
- Fix: keep the predicate. Clear the KB fields in both branches.
- Status: VERIFIED.

### 15. Medium — `delete_index` "waits for the owner" is an unrecorded deviation with no bound
- Evidence: the fork sets the cancel flag, deletes the task row and runs the wipe immediately
  (`P1:dataset_api_service.py` `delete_index`, raptor branch), so a running executor can insert after
  the wipe (a fork race). Plan:56-57 waits for the owner to stop its gateway. A chat in flight is not
  interrupted. `_check_task_canceled` runs only between steps, and the per-chat timeout is inactive
  (finding 3). With no owner (crashed, or queued but never started) there is nothing to wait for.
- Failure: the HTTP request blocks for minutes, or hangs when no owner exists.
- Fix: record the deviation and its reason (the fork race, as a candidate fork defect). Bound the
  wait. Define the response when the bound expires, and the case with no live owner (lease absent:
  proceed).
- Status: VERIFIED (fork behaviour). The latency is SUSPECTED.

### 16. Medium — An unsettled journal survives a pause or a failure; only reclaim cleans it
- Claim (plan:113-116): only a reclaim deletes unsettled journalled ids.
- Evidence:
  - Pause keeps the rows (plan:58-59), and no reclaim follows a progress of -1.
  - An insert error raises after earlier batches committed (`chunk_service.py:473-476`). In the fork
    those rows stay, and a rerun skips the document (`raptor_service.py:181-189`).
- Failure: a later task skips documents whose summaries were never settled or credited. The plan
  neither mirrors this nor deviates from it explicitly.
- Fix: state the outcome of FAIL and pause for unsettled ids. Either mirror the fork (keep them,
  recorded as an F-R candidate) or delete them before the terminal state as a recorded deviation.
  Test both.
- Status: VERIFIED.

### 17. Low — The checkpoint goes only into the final result
- Evidence: the fork writes `task.chunk_ids` periodically during insert (`chunk_service.py:478-487,521-536`).
  Index mode forwards each write live (`canonical_index.py:547-550`). Plan:79-80 returns it in the
  result only.
- Failure: `trace_index` shows no `chunk_ids` until settlement. The durable journal already covers
  recovery.
- Fix: forward live through the fenced checkpoint route, or record the difference.
- Status: VERIFIED.

### 18. Low — Admitted reads are incomplete
- Evidence: besides `chunk_list` and `_get_raptor_chunk_methods`, the vendored path reads:
  - the summary search in `_persist_raptor_graph_to_es` (`raptor_service.py:752-770`);
  - `get_raptor_chunk_field_map` in the `keep_method` cleanup (`raptor_utils.py:35-55`);
  - both scrolls inside `QdrantConnection.delete` (`qdrant_conn.py:1714,1727`);
  - the collection probes in `insert` (`:1554-1564`).
- Failure: a refused read is swallowed in the graph path, which diverges silently, and fails the
  cleanup path.
- Fix: state the read rule as a scope rule (filters bound to this KB and to task doc ids or
  `graph_raptor_x`) and pin each read site.
- Status: VERIFIED.

### 19. Low — The receipt join and `begin_at` source the `TaskContext` fields
- Evidence: `_task_view_rows` (`task_service.py:231-274`) joins on `doc_ids[0]`, so `name`,
  `parser_id`, `parser_config`, `language`, `pagerank`, `embd_id` and `kb_parser_config` come from that
  document and its KB. `begin_at` is set at queue time (`document_service.py:2089`), and every progress
  update sets `process_duration = now - begin_at` (`task_service.py:542-545`), which is what
  `raptor_task_finish_at` adds.
- Go's progress writer must also mirror the fork's formatting and predicate. `set_progress` adds a
  `[ERROR]` prefix, a ` [Canceled]` suffix and an `HH:MM:SS ` prefix (`task_executor.py:248-270`).
  `update_progress` appends to `progress_msg`, trims it to `TASK_MAX_LOG_LENGTH` lines and applies the
  monotonic predicate (`task_service.py:191-197,522-536`). Without them, acceptance 2's "task row
  equal" fails on `progress_msg`.
- Fix: name these sources in the `TaskContext` and settlement adapters. Plan:72-77 lists the fields
  but not where they come from.
- Status: VERIFIED.

## Round-1 disposition

| R1 | v2 | Evidence |
|---|---|---|
| 1 shape | Resolved | R3 matches the summary row (`raptor_service.py:429-462`) and `_make_point` (`qdrant_conn.py:858-907`). |
| 2, 3 digest rule | Resolved | Rule removed. The trust boundary is recorded (plan:101-103). |
| 4 bound | Resolved | Layers shrink strictly. Above 8 there are at most (n−1)+…+8+1 summaries, and at most 1 for n ≤ 8 (`raptor.py:851-928`). That is ≤ n(n−1)/2+1. n = rows with a vector (`raptor_service.py:313-317`), which matches. |
| 5 counting | Resolved in fact | Not implementable as written: finding 5. |
| 6 boundary/timeout | Partial | Compute-all is kept. The timeout fact is wrong: finding 3. |
| 7 recovery | Partial | Journal added. Unsafe: findings 8, 16. |
| 8 ownership | Not resolved | Wrong fork claim mirrored (finding 4). Fencing incomplete (finding 8). |
| 9 config table | Resolved | plan:52-54. |
| 10 read/delete split | Partial | Delete rule does not match the wire: findings 6, 18. |
| 11 seam unit | Partial | `_run_raptor` chosen. Adapters missing: findings 1, 2, 10. |
| 12 import binding | Resolved | `raptor.py:25,29-35`. |
| 13 delete_index | Partial | Findings 14, 15. |
| 14 graph row | Resolved | No graph delete reaches the wire (finding 6). |
| 15 completion writes | Resolved | Sources: finding 19. |
| 16 task row | Partial | `chunk_credit` and the `omitempty` shape: finding 5. |
| 17 clustered acceptance | Not resolved | Finding 11. |
| 18 no wait | Resolved | plan:50-51. |
| 19 amendments | Partial | L22 (budget), L24 (lifecycle) and L13 (pin, replay adapter) are missing: findings 3, 5, 7, 11. |
| 20 preflight | Resolved | `preflight_isolation.md` (bac52b7fe, after the target): clustering ran under `isolate()` with no new allowance. |
| 21–25 | Resolved | plan:29-30, 93-94, 117-119, 120, 36. |

## Verified clean
- Factual anchors: `P1:dataset_api_service.py:1038-1098` (`run_index`), `task_handler.py:465-522`,
  `qdrant_conn.py:883-899`, `raptor_service.py:739-825`, `task_executor.py:3309-3321`,
  `pipeline_operation_log_service.py:140-230`, `rag/utils/raptor_utils.py:147-149` (strict UTF-8).
  `MAXIMUM_TASK_PAGE_NUMBER` = 100000000 (`common/constants.py:390-391`).
- The only trigger: `queue_per_doc_raptor_task` has no caller in the vendored tree or in P1. Its
  docstring's auto-trigger claim is stale.
- The live executor is `TaskHandler._run_raptor`: `TE_RUN_MODE` is unset in production, which selects
  the refactored path (`task_executor.py:3269-3283`).
- The graph row is never stored on Qdrant: `_make_point` raises for a vectorless non-graph-kwd row, and
  `insert` returns the error (`qdrant_conn.py:1565-1570`).
- `credit_task_chunks` sets per (task, phase) and adds the delta (`document_service.py:1230-1253`).
- The cancel rollback's by-id delete is admissible under the existing journal (`gateway.go:759-772`).
- 2 to 8 leaves give exactly one summary (`raptor.py:853`). One leaf gives none (`while end - start > 1`,
  `:851`). At 9 leaves, clustering returns 9 clusters and the layer collapses (`clustering_churn.md`).
- The one call per task covers what the invoker asked about. `_run_raptor` runs insert, stale cleanup,
  graph and credit (`task_handler.py:478-526`). The receipt and the `finally` operation-log write are
  outside it and stay with Go (R1).
- `increment_chunk_num` is only the `write_interceptor` label. The live path is
  `credit_task_chunks` (`task_handler.py:519-522`).
- `_apply_document_availability` returns early for `graph_raptor_x` (`chunk_service.py:359`), so
  summaries are never stamped. This is the L15 exception the plan records at plan:96.
- `has_canceled_func` is checked before and after every insert batch (`chunk_service.py:458-468`),
  and R2 lists it.

## Tests touched
None. This is a plan review. No chat model was called by either reviewer.

## Verdict
DO NOT SHIP. v2 fixes the shape, the trust boundary, the bound, the counting fact, the config table
and the small corrections. It still states two fork behaviours wrongly: the 3600 s timeout
(finding 3) and abandonment after redelivery (finding 4). It also has gaps that would fail a normal
multi-document task before generation (findings 1, 2), a delete rule that does not match the wire
(finding 6), unsafe ownership and recovery (findings 7–9, 16), a credit design that needs a column the
lab forbids (finding 5), and a clustered acceptance that does not control completion order
(finding 11).
