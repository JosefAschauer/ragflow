# Review — Gate R plan v3 (2026-10-08)

Reviewer: codex gpt-6.1-sol (profile: default)

Read-only. The Claude reviewer agent checked every Codex finding against the code, merged the
overlapping ones, and added findings 13–16. Codex ran local probes in its read-only sandbox (the limiter
release in `_summarize_texts`, and two invocations under `attempts=2`). Target: `gate_r_plan_v3.md` at
`87a96e1cf`. Anchors: `vendor:` = `vision_sidecar/vendor`, `P1:` =
`git -C /home/jo/rf/ragflow_p1 show HEAD:<path>`, `plan:` = the target. No chat model was called. No file
other than this one was written, and `git status` shows the tree is otherwise unchanged.

## Round-2 disposition

| R2 | v3 | Evidence |
|---|---|---|
| 1 `DocumentService.get_by_id` | Resolved | plan:94-97 returns the fork's view, and `(False, None)` for a missing document. |
| 2 adapter inventory | Partial | Store and chat bindings are named. `_bind_embedding_model`'s lookups are not: finding 6. |
| 3 timeout | Partial | The fact is corrected. The budget is misdescribed and not finite: finding 10. |
| 4 receipt | Resolved | plan:58-60, acceptance 4 (four deliveries). The broker path around the receipt is broken: finding 3. |
| 5 credit column | Resolved | Side table plus an explicit P1 JSON mapping (plan:125-130). Lifecycle gaps: finding 15. |
| 6 delete wire | Partial | Id-delete admission matches the wire. The scrolls before it are refused: finding 2. |
| 7 lifecycle (L24) | Partial | Findings 5, 7, 8. |
| 8 fencing/reclaim | Not resolved | Removing the reclaim deletes helps. The token pre-check and the timeout wait do not fence: finding 4. |
| 9 early 1.0 | Partial | Mirrored and recorded. The replacement admission barrier is not atomic: finding 12. |
| 10 raising `progress_cb` | Partial | Specified. Cancellation then blocks the rollback (finding 1), and the rollback claim is too broad (finding 11). |
| 11 append order | Resolved | The hold on `_summarize_texts` returns is sound (Verified clean). Call matching is unstated: finding 16. |
| 12 `MAX_CONCURRENT_CHATS` | Partial | Named, but `isolate()` clears the environment: finding 9. |
| 13 digest | Resolved (deviation) | No reader of a RAPTOR task's digest exists (Verified clean). |
| 14 pause predicate | Resolved | plan:142-143. |
| 15 `delete_index` wait | Partial | Bounded, with the no-owner case named. Findings 4, 12, 14. |
| 16 FAIL/pause outcomes | Partial | FAIL and crash are mirrored explicitly. The cancel outcome is wrong: findings 1, 11. |
| 17 live checkpoint | Resolved | plan:98. |
| 18 read sites | Partial | Listed, but the scope rule refuses the id-bound scrolls: finding 2. |
| 19 context/progress sources | Resolved | plan:100-104. Port details: finding 13. |

## Findings

| # | Severity | Plan | Issue | Status |
|---|---|---|---|---|
| 1 | High | plan:134-139 | The gateway refuses every mutation after cancellation, so the fork's rollback delete never runs | VERIFIED |
| 2 | High | plan:113-116 | The read scope rule refuses the `{id, kb_id}` scrolls inside every by-id delete | VERIFIED |
| 3 | High | plan:55-58 | A plain `Nak()` redelivers at once, ignoring BackOff, so MaxDeliver runs out while the lease is held | VERIFIED |
| 4 | High | plan:61-66 | A token compare before acting does not fence the SQL or Qdrant write after it | VERIFIED |
| 5 | High | plan:67-75 | Parse runs hold `forkrun_<doc>`, so the per-batch try-acquire fails RAPTOR during ordinary ingestion and refuses purges | VERIFIED |
| 6 | High | plan:86-89 | `_bind_embedding_model`'s three embedding lookups have no adapter | VERIFIED |
| 7 | Medium | plan:67-74 vs 150, 181 | Two contradictory lifecycle outcomes: FAIL vs cancel first | VERIFIED |
| 8 | Medium | plan:67-72 | A reparse that finishes between compute and insert (or between insert and credit) is not caught | VERIFIED |
| 9 | Medium | plan:107-108 | `MAX_CONCURRENT_CHATS` passed through the environment is erased by `isolate()` | VERIFIED |
| 10 | Medium | plan:78-82 | The 7200 s budget is called the fork's bound, but the fork has 2 × 3600 s with a re-run, and the budget is not finite | VERIFIED |
| 11 | Medium | plan:134-136, acc. 4 | The fork does not roll back a cancel detected before a batch | VERIFIED |
| 12 | Medium | plan:45-54, 139-144 | Admission and `delete_index` are not serialized, so "no message waits" and the wipe-race closure are overstated | VERIFIED |
| 13 | Low | plan:101-104 | The progress port omits details acceptance 2 compares | VERIFIED |
| 14 | Low | plan:52-54, 139-141 | `run_index` stays refused after `delete_index` until the old owner notices the cancel | VERIFIED |
| 15 | Low | plan:125-127, 145 | Side-table cleanup and the missing-task credit case are unstated | VERIFIED |
| 16 | Low | plan:165-170 | The replay adapter does not say how a lab call is matched to its recorded position | VERIFIED |

### 1. High — The fork's cancel rollback is refused by the gateway
- Claim: "Cancel: the fork's rollback by id" (plan:135-136). Acceptance 4 expects "cancel ... during
  insert (rollback, no credit, no done)". Acceptance 6 includes a pause during a run. v3 dropped Go-side
  journal deletes (plan:10-12). R5 says the cancel flag makes "the gateway refuse further mutations at
  once" (plan:139-140).
- Evidence:
  - The fork rolls back only after `has_canceled_func` is already true
    (`vendor:rag/svr/task_executor_refactor/chunk_service.py:464-468`).
  - Every gateway mutation, deletes included, passes `beginMutation`. It refuses once `canceled()` is
    true (`internal/ingestion/forkindex/gateway.go:252-261`), and the caller answers 409 (`:603-606`).
    L15's admission list says "No mutation after cancellation".
  - `checkDelete` (`gateway.go:759-772`) is never reached. Round 2's "verified clean" entry looked only
    at `checkDelete`.
  - The fork logs the failure and continues (`chunk_service.py:507-519`), then `progress_cb` raises.
- Failure: a pause during insert leaves the cancelled attempt's committed batches in Qdrant. The next
  run's skip rule (`raptor_service.py:181-189`) then skips those documents, which keep a partial summary
  set. Acceptance 4 and 6 cannot pass. A wipe hides the problem, because Go deletes `raptor_kwd=raptor`
  afterwards.
- Fix: choose one. (a) After cancellation, admit only deletes whose ids were all journalled by this
  attempt, once forward writes have drained; amend L15 by name and pin it. (b) Keep index mode's Go-side
  compensation of the attempt's journalled ids on cancel, and record that it is stronger than the fork
  (see finding 11). Mutation-check either one.

### 2. High — The read scope rule refuses the scrolls inside every by-id delete
- Evidence:
  - The stale cleanup deletes `{"id": [...]}` (`vendor:rag/svr/task_executor_refactor/raptor_utils.py:94-102`).
    So does the cancel rollback (`chunk_service.py:500-507`).
  - `QdrantConnection.delete` adds only `kb_id` (`qdrant_conn.py:1706-1710`) and scrolls twice through
    `_build_filter`. That turns `id` into a payload `MatchAny` (`qdrant_conn.py:529-575,758-785`), so the
    filter is `{id ∈ …, kb_id}`, with no `doc_id`.
  - plan:113-116 admits only filters that bind `doc_id`.
- Failure: a rerun that migrates a document's summaries to another method reaches the cleanup after
  insert (`task_handler.py:489-493`). The scroll is refused, and `delete` raises
  (`qdrant_conn.py:1740-1745`). The new summaries are already committed: no credit is written, both
  methods' summaries stay, and the task FAILs. The rollback scroll is refused independently of finding 1.
- Fix: admit scrolls bound to an `id` list plus this `kb_id`, but only when the returned payloads pass the
  summary/scope check. Pin both by-id call sites.

### 3. High — A plain `Nak()` redelivers at once, so MaxDeliver runs out while a crashed owner's lease is live
- Claim (plan:56-58): the NAK uses "the broker back-off, which outlasts the TTL well within MaxDeliver".
- Evidence:
  - `NatsMessageHandle.Nack()` calls `Nak()` (`internal/engine/nats/nats.go:482-484`).
  - The client documents that `Nak` "does not adhere to AckWait or Backoff ... and triggers instant
    redelivery" (`nats.go@v1.52.0/jetstream/message.go:60-66`).
  - The server's `processNak` (`nats-server/v2@v2.14.3/server/consumer.go:3176-3216`) puts a delay-less NAK
    straight on the redeliver queue.
  - The `tasks.>` consumer has MaxDeliver 16 (`nats.go:278-286`). `KNOWLEDGE_COMPILE_CONSUMER` has no
    BackOff at all (`knowledgecompile.go:95-104`).
  - The plan names neither the consumer nor the KB lease TTL. The repo's own answer to a held lease is
    `InProgress` (`renewDuplicateHandle`, `ingestion_service.go:555-559,601-609`), not a NAK.
- Failure: the owner crashes with the lease live. The next delivery spends 16 deliveries in moments and
  the message is dropped without a receipt. The task keeps the dead owner's progress. If that was below
  1, `run_index` refuses until `delete_index`, which is round-2 finding 4's stuck state.
- Fix: name the subject and consumer, and state the TTL. Use `NakWithDelay` with at least the remaining
  TTL, or the `InProgress` pattern. Pin it with a test that counts deliveries. Keep the InProgress
  heartbeat during execution: AckWait is normalized to 5 s, so a lapse redelivers to a live owner too,
  which plan:56 says cannot happen.

### 4. High — A token compare before acting does not fence the write after it
- Claim (plan:61-66): a Kvrocks compare before each mutation and SQL write, and a new owner waits "the
  gateway's bounded Qdrant request timeout".
- Evidence:
  - The compare and the MySQL write are separate operations.
  - Lease-loss detection is asynchronous (`forkrun/lease.go:89-101`).
  - The forward is `http.Client.Do` (`gateway.go:667`) under a 120 s client timeout
    (`internal/ingestion/service/fork_document.go:92`). A client timeout leaves the server-side outcome
    unknown: a `wait=true` upsert can still be applied after the disconnect. `Gateway.Stop`
    (`gateway.go:266-275`) already tells an observed drain from a timeout.
  - The delay does not cover work that stalled after the compare but before the forward, or SQL writes.
- Failure: a stalled old owner passes the compare and then writes after the new owner's receipt. A stale
  progress value (e.g. 0.85) passes the monotonic predicate over the receipt's `random()/10`. A stale
  credit overwrites the new owner's total in `fork_task_credit`. A late upsert lands after a takeover or
  after a `delete_index` wipe.
- Fix: check an ownership generation inside the SQL transaction (a token on the side table, compared
  under `FOR UPDATE`). For Qdrant, stop the old owner's writes on its lease-lost context
  (`ttl - renewEvery`). Make takeover wait for an observed drain. If the drain is not observed, treat the
  unresolved forwards as a barrier that needs reconciliation, not as an elapsed timeout.

### 5. High — Parse runs hold `forkrun_<doc>`: RAPTOR fails on ordinary ingestion, and purges are refused
- Claim (plan:67-75): "lifecycle operations already hold" the lease, and "Not waited for: documents being
  ingested".
- Evidence:
  - The lease is "held by its run and by every purge" (`internal/ingestion/forkrun/lease.go:24-27`).
  - Every fork-profile parse delivery holds it for the whole run (`ingestion_service.go:550-566`,
    `fork_document.go:245-260`). The sweep holds it too (`fork_document.go:343`).
  - A purge that finds it held fails with "document ... is busy" (`forkrun/purge.go:291-297`).
  - A refused upsert is retried `ATTEMPT_TIME = 2` times with `sleep(1)` (`qdrant_conn.py:54,1572-1582`).
    `insert` then returns the error, and `insert_chunks` calls `progress_cb(-1)` and raises
    (`chunk_service.py:473-476`). The claimed FAIL path is real.
- Failure:
  - A reparse of any task document that is running when its batch arrives fails the whole task. The
    committed batches stay uncredited (the F-R-8 path). This contradicts plan:75 and changes fork
    behaviour.
  - A user's document delete that lands during the gateway's brief hold is refused as "busy", an
    unrecorded deviation the user can see.
- Fix: separate destructive lifecycle exclusion from runs, for example a purge marker or a document
  generation check. Otherwise record both outcomes and test them.

### 6. High — `_bind_embedding_model`'s embedding lookups have no adapter
- Claim (plan:88-89): the embedding model is built "by the vendored `_bind_embedding_model` ... from the
  request's `model_config`".
- Evidence:
  - The function calls `get_model_config_by_id` (with `tenant_embd_id`), embedding
    `resolve_model_config`, or `get_tenant_default_model_by_type`
    (`vendor:.../task_handler.py:373-405`). All three read the ORM.
  - The reused resolver refuses non-chat types (`vision_sidecar/canonical_index.py:632-636`,
    `chat_model_type`).
  - Index mode builds the bundle directly instead (`canonical_index.py:746-748`).
- Failure: every task hits `SideEffectDenied` and runs `progress_cb(-1, "Fail to bind embedding model")`
  before any generation.
- Fix: name request-backed adapters for all three branches, scoped to the tenant and model, or choose
  index mode's direct construction and keep the `encode(["ok"])` probe. Pin it.

### 7. Medium — Two contradictory lifecycle outcomes
- Evidence: R1 says a lifecycle operation does not cancel. The next batch is refused, the task FAILs, and
  committed batches are kept; "a cancel would" roll back (plan:67-74). The invariant list says "L24
  (lifecycle cancels RAPTOR first)" (plan:150). Acceptance 6 says "document delete during a run
  (cancelled first)" (plan:181).
- Fix: pick one, and align R1, L24 and acceptance 6. Cancel first also needs findings 1 and 4 resolved.

### 8. Medium — A reparse between compute and insert, or between insert and credit, is not caught
- Claim (plan:70-72): "the deleted or reparsed document's rows go with its purge".
- Evidence: the gateway only try-acquires the lease and checks that the row exists. A reparse purges at
  its start and releases the lease at its end, and the row survives. The leaves were read during compute
  (`raptor_service.py:300-330`). Credit runs after insert (`task_handler.py:519-522`).
- Failure: either way the result is F-R-6 for reparse, which the plan says it closes.
  - Summaries built from pre-reparse chunks, with dangling `source_chunk_ids`, are inserted after the
    purge and survive.
  - A reparse after the last upsert purges the summaries and resets the counts, and then the credit
    lands on the reset document.
- Fix: bind each document to a generation read at compute time and re-check it per batch and at credit.
  Otherwise limit the closure claim to delete and record reparse as mirrored.

### 9. Medium — `MAX_CONCURRENT_CHATS` from the environment is erased by `isolate()`
- Evidence: `isolate()` runs `os.environ.clear()` and rebuilds a fixed set without it
  (`vision_sidecar/canonical_bootstrap.py:193-201`). `chat_limiter` reads the variable at import, with a
  default of 10 (`vendor:rag/graphrag/utils.py:44`).
- Failure: the mode runs at 10, not 32, which changes the completion order (F-R-2) and breaks
  acceptance 2/3's like-for-like premise.
- Fix: set the validated value after `isolate()` and before the limiter module is imported. Pin the
  limiter's actual capacity.

### 10. Medium — The 7200 s budget is misdescribed and not finite
- Evidence:
  - `@timeout(3600)` has `attempts=2` (`vendor:common/connection_utils.py:29`). When armed, it allows 3600 s
    per attempt and the second attempt re-runs the whole KB (`:64-73`). There is no declared 7200 s bound:
    a 4000 s computation passes one 7200 s window but fails both 3600 s attempts.
  - "Plus the insert" has no figure. The mode budget is a fixed `BUDGETS[mode]` alarm and CPU limit
    (`canonical_bootstrap.py:182-192`), and L22 requires a bounded runner.
  - Arming through `ENABLE_TIMEOUT_ASSERTION` would also arm the 20 s embedding and 20 min chat timeouts
    (`raptor.py:209,233,374,814`).
- Fix: state one finite number covering compute, insert and teardown, as a lab bound, and do not call it
  the fork's. Keep `ENABLE_TIMEOUT_ASSERTION` unset, as production does. Note that a task that always
  overruns runs three times before it is abandoned.

### 11. Medium — The fork does not roll back a cancel detected before a batch
- Evidence: a cancel seen at the start of a batch calls `progress_cb(-1)`, which raises, with no rollback
  (`chunk_service.py:458-460`). Only a cancel seen after a batch's insert rolls back (`:464-468`).
- Failure: acceptance 4's blanket "cancel during insert → rollback" does not match the unchanged fork.
  Earlier committed batches stay. This is a candidate fork defect.
- Fix: give the outcome for each detection point, or adopt Go-side compensation as a recorded stronger
  policy (finding 1, option b).

### 12. Medium — Admission and `delete_index` are not serialized, so the closure claims are overstated
- Evidence:
  - P1 checks progress, queues and writes `raptor_task_id` as separate steps
    (`P1:api/apps/services/dataset_api_service.py:1062-1095`). The lab's added lease check (plan:52-54)
    does not reserve the KB, and `delete_index` clears the KB fields unconditionally (`:1543`).
- Failure:
  - Two concurrent POSTs both pass the check and queue two tasks. One message then meets the other's
    lease, which contradicts "So no message waits for the lease".
  - A POST admitted during a `delete_index` has its summaries wiped and its `raptor_task_id` cleared while
    it keeps running.
  - Both are fork races. The plan's principle allows mirroring them, but plan:54 and plan:143-144 claim
    they are closed.
- Fix: either serialize admission and delete/pause under one KB reservation, and clear the KB fields
  only for the task being deleted, or record both races as mirrored and correct the claims.

### 13. Low — The progress port omits details acceptance 2 compares
- Evidence:
  - Callbacks that pass only a value (`raptor_service.py:178,190,209`) reach `set_progress` with its
    default `msg="Processing..."` (`task_executor.py:246`; `task_context.py:283-288`).
  - `msg=""` writes no line and no timestamp (`chunk_service.py:470-471`; `task_executor.py:267-268`;
    `task_service.py:529`).
  - `respect_stopped=True` is set whenever a value is given, so even 1.0 needs
    `progress != -1 and prog > progress` (`task_service.py:184-191`).
  - `process_duration` is written even when the progress write is skipped (`:542-545`).
- Fix: list these in the port and pin them.

### 14. Low — `run_index` stays refused after `delete_index`
- Evidence: `delete_index` does not wait for the owner (plan:139-141). The owner keeps `forkraptor_<kb>`
  until it notices the cancel. A chat in flight delays that without bound, because the per-chat timeout
  is inert. The fork admits a new task right after the delete (`dataset_api_service.py:1062-1070`).
- Fix: record this window and its response message under the F-R-7 deviation, and test it.

### 15. Low — Side-table cleanup and the missing-task credit case are unstated
- Evidence: `credit_task_chunks` raises `LookupError` when the task row is gone, e.g. after a wipe during
  the run (`vendor:api/db/services/document_service.py:1238-1241`). R4 does not mirror that. R5 removes
  side-table rows only in `delete_index`. Dataset delete and admin user delete are "as v2", and v2
  predates the side tables.
- Fix: state both rules and pin them.

### 16. Low — The replay adapter does not say how a lab call is matched to its recorded position
- Evidence: plan:165-170 holds each return "until its predecessors returned". Nothing says how a lab
  call is identified.
- Fix: key the record by (layer, cluster index under the replayed labels), assert that the cluster texts
  match, and fail the run on any call that does not match.

## Verified clean
- The `_summarize_texts` hold argument holds:
  - The `return` is inside `async with chat_limiter`, so the limiter is released at return. The `None`
    path is outside the block, and cancellation unwinds it.
  - `summarize` appends with no await after the return (`raptor.py:374-418,826-839`). The decorator
    wrapper adds no suspension (`connection_utils.py:64-73`).
  - Codex probes confirmed the release on success, on a swallowed error, and on both kinds of
    cancellation.
- The FAIL path after a refused upsert is real: `insert` → error list → `progress_cb(-1)` → raise
  (`qdrant_conn.py:1572-1582`, `chunk_service.py:473-476`).
- The digest has no reader:
  - P1 selects it only by a real `doc_id` (`task_service.py:373,398,792`).
  - The memory readers use it for memory tasks (`memory_api_service.py:313-314`,
    `internal/service/memory.go:2019-2044`).
  - `web/` declares it only in the `ITraceInfo` type (`use-dataset-generate.ts:56`) and never reads it.
- The P1 wipe filter is exactly `raptor_kwd=["raptor"]` within the KB
  (`dataset_api_service.py:1513-1516`), and v3 keeps it. The pause predicate and the clearing of the KB
  fields match (`:1424-1429,1543`).
- The queued row's default progress of 0 makes the fork's `not in [-1, 1]` rule cover the window between
  queueing and receipt for sequential requests.
- The receipt port matches `_receive_task` (`task_service.py:320-350`): the check uses the previous
  `retry_count`, and a KB-level abandonment does not stamp the document.
- The credit semantics are set-and-delta per (task, phase) (`document_service.py:1228-1253`).

## Tests touched
None. This is a plan review. No chat model was called.

## Verdict
DO NOT SHIP. v3 resolves the document adapter, the receipt, the credit storage, the delete wire shape,
the replay hold and the digest. Five gaps still break the plan's own safety and parity claims:
- The cancel rollback is blocked (finding 1), and so are the by-id delete scrolls (finding 2).
- A plain NAK drops a task's message after an owner crash (finding 3).
- The fencing does not fence (finding 4).
- The run-lease guard fails RAPTOR on ordinary ingestion (finding 5).
- Every task fails at the embedding bind (finding 6).
