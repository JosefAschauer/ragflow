# Gate R — RAPTOR summaries (plan v3, 2026-10-08)

Supersedes v2 after review round 2 (`review_gate_r_plan_v2.md`: DO NOT SHIP, 19 findings; the two
factual corrections re-verified by the main session: `@timeout` arms only with
`ENABLE_TIMEOUT_ASSERTION` (`common/connection_utils.py:64-80`), receipt counts retries and abandons at 3
(`task_service.py:321-350`)). Background: `raptor_map.md`, `clustering_churn.md`,
`preflight_isolation.md`, round 1 `review_gate_r_plan_v1.md`.

## Principle for this gate
Where the fork keeps, loses or races data, the lab mirrors it and records a fork defect, unless
mirroring would let one lab task destroy another task's or a document's data; only those cases deviate,
each named. This replaces v2's crash-reclaim deletes (unsafe, finding 8) with the fork's own outcome.

## Facts
- Production never ran RAPTOR (no oracle). Trigger: `POST /datasets/<id>/index?type=raptor`; one `task`
  row (`doc_id=graph_raptor_x`, `task_type=raptor`, `from_page=to_page=100000000`, `priority=0`,
  `begin_at` at queue time, `digest` from `queue_raptor_o_graphrag_tasks`), `doc_ids` = enabled documents
  by creation time, in the queue message. The receipt join takes `name`, `parser_id`, `parser_config`,
  `language`, `pagerank`, `embd_id`, `kb_parser_config` from `doc_ids[0]` and its KB
  (`task_service.py:231-274`).
- Every delivery runs `_receive_task`: appends "Task has been received.", progress `random()/10`,
  `retry_count += 1`, abandons at `retry_count >= 3` with -1; a durably stopped task (progress < 0) is acked
  without running (`task_executor.py:326-375`).
- `_run_raptor` computes all documents (`run_raptor_for_kb`; its `@timeout(3600)` is inert in production:
  `ENABLE_TIMEOUT_ASSERTION` unset in `ragflow_test`), inserts in `DOC_BULK_SIZE` batches with periodic
  `chunk_ids` checkpoints, deletes stale summaries (by id list after a scroll), never stores the graph row
  on Qdrant, credits `len(chunks)`/tokens to `doc_ids[0]` per (task, phase `raptor`) by delta, then
  progress 1.0. Progress already reaches 1.0 at the end of compute (`raptor_service.py:209`); the row keeps
  the maximum (`task_service.py:191-197`), so `run_index` admits a second task during insert.
- On failure after some batches the fork keeps them (`chunk_service.py:473-476`); a cancel during insert
  rolls back by id (`:495-519`) through `set_progress` raising `TaskCanceledException`
  (`task_executor.py:259-283`). A rerun skips documents that have summaries (`raptor_service.py:181-189`).
- Clustering is not reproducible (F-R-1) and layers follow completion order (F-R-2); 2–8 leaves per
  document give exactly one summary, no clustering.

## Outcome and scope
As v2: API-only (`POST|GET|DELETE /datasets/<id>/index?type=raptor`, `DELETE /datasets/<id>/raptor`),
one static route per verb dispatching on the fork profile, a defined refusal otherwise; scope `file`/absent,
builder `raptor`, `gmm`/`ahc`; refused by name: scope `dataset`, `psi`, tree output, inline `do_raptor`,
`type=graph|mindmap`. The frontend button belongs to the frontend fork-config gate.

## Design

### R1 Queue, receipt, ownership (Go)
- Queue: the API writes the fork-shaped `task` row and KB `raptor_task_id` after the fork's checks
  (`progress not in [-1, 1]` refusal, enabled documents, accessible KB), and publishes `{task_id, doc_ids}`
  on a dataset-task NATS subject; `doc_ids` also go to a side table `fork_task_doc_ids` for recovery and
  delete paths. Digest: no consumer reads a RAPTOR task's digest (per-document reuse matches on the real
  `doc_id`, `task_service.py:792`; the fake id never matches), and `queue_raptor_o_graphrag_tasks` has no
  pure hashing function to call; the lab stores `""`, records the deviation, and the trace compare excludes
  `digest` (finding 13).
- Admission (deviation, closes candidate fork defect F-R-7): besides the fork's `progress not in [-1, 1]`
  rule, `run_index` refuses while the KB lease `forkraptor_<kb>` is held — a second task during the first
  one's insert would write the same summary ids concurrently. So no message waits for the lease.
- One RAPTOR writer per KB: a Kvrocks lease `forkraptor_<kb>` with a fencing token, taken **before** the
  receipt. It can be found held only after an owner crash before TTL expiry (admission refused new tasks
  while it was held); the message is then NAKed with the broker back-off, which outlasts the TTL well
  within MaxDeliver (pinned: TTL vs the back-off schedule). Under the lease Go runs the fork's receipt verbatim (port of
  `_receive_task` for KB-level tasks: message, progress, `retry_count`, abandonment at 3, ack of a stopped
  task), pinned (finding 4). MaxDeliver only bounds broker retries.
- Fencing (new infrastructure, slice R-d: `forkrun/lease.go` has no token today): every gateway mutation,
  every SQL write of the task (progress, checkpoint, credit, settle) checks the token is still the lease value in one Kvrocks round trip before acting (compare script); a
  lost lease stops the gateway. A new owner may take the lease only after TTL expiry, and before acting
  waits the gateway's bounded Qdrant request timeout so an in-flight write of the old owner has landed or
  failed (finding 8). Serializing writers per KB means no two tasks write the same summary ids
  concurrently.
- Document lifecycle (L24): lifecycle operations already hold the document's `forkrun_<doc>` lease. The
  gateway try-acquires the run leases of the documents in each summary upsert batch for the duration of
  the forward and checks that each document row still exists; a held lease or a missing document refuses
  the batch, the fork's `insert_chunks` raises, and the task takes the fork's own FAIL path (committed
  batches kept, F-R-8); the deleted or reparsed document's rows go with its purge. Cost: one lifecycle
  operation fails the running task, but does not roll back other documents' committed summaries (a cancel
  would). Recorded deviation: the fork does not coordinate (candidate fork defect F-R-6: summaries of a
  deleted document can be written after its purge) (finding 7).
- Not waited for: documents being ingested (the fork reads what is stored).

### R2 Sidecar `raptor` mode (`fork-raptor.v1`), one call per task
Runs `TaskHandler._run_raptor(embedding_model, vector_size, mark_done=True)` unchanged. Process budget:
production has no compute bound (`@timeout(3600)` with `attempts=2` is inert without
`ENABLE_TIMEOUT_ASSERTION`); the lab arms the fork's declared bound, 7200 s for the computation, plus the
insert, as the mode's budget (recorded deviation, L22 budget list amended), with a budget-kill test
(finding 3). Adapters, each named and pinned (index-mode
adapters reused are named as such):
- Pre-import of `raptor.py`: `get_llm_cache`/`set_llm_cache` (Gate T Go route), `get_embed_cache`/
  `set_embed_cache` (in-process dict, empty per task; recorded deviation), `has_canceled` (cancel probe).
- Models: `resolve_model_config` via Gate T's `install_chat_resolver` for the KB `llm_id` falling back to
  the tenant's (`task_handler.py:427,459`); `LLMBundle` with the index-mode `model_instance` unwrap and
  Langfuse stub; the embedding model and `vector_size` built by the vendored `_bind_embedding_model`
  (`task_handler.py:363-415`, its `encode(["ok"])` probe included) from the request's `model_config`.
- Store: `settings.docStoreConn` = the vendored `QdrantConnection` over the gateway (index mode);
  `settings.retriever` rebound from `Closed()` to a vendored `Dealer` over that connection; the
  migration-state seams of `insert` as index mode's `install_adapters`; `settings.DOC_BULK_SIZE` from the
  request (index mode) (finding 2).
- ORM: `KnowledgebaseService.get_by_id` → the request's KB view; `update_by_id` denied (Go did the
  default-config write, L18 table); `DocumentService.get_by_id` for the task's doc ids → the fork's view
  (`id`, `kb_id`, `name`, `type`, `parser_id`, `parser_config` from `fork_document_config`, `status`),
  `(False, None)` for a missing one (finding 1); `credit_task_chunks` → a fenced Go credit route;
  `TaskService.update_chunk_ids` → the fenced checkpoint route, live as index mode (finding 17); all other
  ORM access denied.
- `TaskContext`: fields as v2, sourced from the receipt join on `doc_ids[0]` (finding 19), with
  `kg_limiter` a local limiter and `progress_cb` → Go's port of `set_progress`/`update_progress`
  (`[ERROR]` prefix, ` [Canceled]` suffix, `HH:MM:SS ` prefix, append and trim to `TASK_MAX_LOG_LENGTH`,
  monotonic predicate, `process_duration = now - begin_at`), which **raises `TaskCanceledException`
  when the cancel flag is set** (finding 10). Progress values are mirrored, including the early 1.0;
  the fork's admission of a second task during insert (candidate fork defect F-R-7) is not mirrored: the
  lab API refuses while the KB lease is held (R1) (finding 9).
- `MAX_CONCURRENT_CHATS` from a lab setting defaulting to production's 32, passed into the mode's
  environment, pinned (finding 12).

### R3 Gateway
- Summary upserts: v2's shape rules (verified against `_make_point` in round 2) and the bound
  `n(n−1)/2 + 1` per document, `n` = leaves with a vector the gateway served for that document.
- Reads (scope rule, finding 18): searches and scrolls whose filter binds `kb_id` = this KB and `doc_id`
  to task doc ids or `graph_raptor_x`, plus collection probes; each vendored read site pinned
  (`chunk_list`, `_get_raptor_chunk_methods`, the graph-row search, `get_raptor_chunk_field_map`, the two
  scrolls inside `QdrantConnection.delete`, the insert probes).
- Deletes (the wire is an id list after a scroll, finding 6): admitted when every id is either journalled
  by this attempt (cancel rollback, existing `checkDelete`) or a stored point whose payload Go reads
  before forwarding and finds `raptor_kwd ∈ {raptor, raptor_tree}`, `kb_id` this KB, `doc_id` a task doc or
  `graph_raptor_x`. No filter delete reaches Qdrant.
- Trust boundary unchanged from v2 (scope, shape and id binding proven; content and vector trusted to fork
  code).

### R4 Counting
The fork's credit mirrored without a `task.chunk_credit` column: a side table `fork_task_credit(task_id,
phase, chunk_num, token_num)` gives the per-(task, phase) set-and-delta rule, applied to `doc_ids[0]` and
the KB in one fenced transaction. `TestGoTaskTableHasNoChunkCredit` stays (the `task` table is
unchanged); L13/L16 amended to name the side table. `trace_index` serializes the task with an explicit
mapping to P1's JSON wire form (all `Task` fields incl. `chunk_credit` from the side table, no
`omitempty` gaps), pinned against a recorded P1 response (finding 5). F-R-4 as v2.

### R5 Outcomes and lifecycle (mirrored unless stated)
- FAIL after committed batches: rows kept, uncredited, a rerun skips their documents — mirrored, candidate
  fork defect F-R-8 (finding 16). Crash: the same outcome as the fork's executor crash (rows of committed
  batches kept); the redelivery runs a receipt and a rerun under the skip rule. Cancel: the fork's
  rollback by id.
- Completion (DONE, FAIL): operation-log dataset row and `raptor_task_finish_at = begin_at +
  process_duration`, as v2.
- `delete_index` (both routes): set the task's cancel flag (the gateway refuses further mutations at
  once), wait the bounded in-flight Qdrant timeout (no wait for the owner; none if no lease is held), then
  wipe → delete the task row, its side-table rows and the KB's summaries (by `kb_id` + `raptor_kwd=raptor`
  as the fork's filter, executed by Go); pause (`wipe=false`) → progress -1 paused **only where
  `0 <= progress < 1`**; both clear `raptor_task_id`/`raptor_task_finish_at` (findings 14, 15). The fork
  wipes while its executor may still insert; the lab closes that race (deviation, F-R-6 entry).
- Purge, reparse, document delete, dataset delete, admin user delete, toggle: as v2.

## Invariants
L29 (new) as v2 plus: KB lease with fencing on every mutation and task write; receipt port; mirrored
outcomes; `raptor` mode budget. Amended: L4, L13 (side table; test-only replay adapter, below), L15, L16,
L21, L22 (budget), L24 (lifecycle cancels RAPTOR first).

## Acceptance
1. Unit + sidecar tests, every pin mutation-checked; golden `fork-raptor.v1` both sides; the isolation
   preflight as a sidecar test.
2. Exact oracle without clustering: a task over two documents with 2–8 leaves each (Docling, DeepDOC),
   fixture stub, the unadapted fork on throwaway stores (embed cache flushed, `MAX_CONCURRENT_CHATS=32`)
   vs the lab through the Go route: points equal except timestamps, vectors by tolerance after a text
   embedding calibration; credit, operation log and KB fields equal; the final task row (trace JSON) equal
   after normalizing timestamps, the `HH:MM:SS ` prefixes of `progress_msg` and the receipt's random
   progress, excluding `digest`; mid-run progress is not compared.
3. Clustered documents (about 30 and 120 leaves): claim limited to "same clustering outcome and the same
   completion order ⇒ same rows". A test-only adapter (L13 note: it substitutes computation, only in
   acceptance runs; enabled only by a lab-only request field `replay` naming a fixture under `/tmp`,
   which Go sets only when the lab setting `fork_sidecar.raptor_replay` names a fixture; a pin asserts a
   request built from production settings never carries it) wraps `clustering` (record labels on the oracle, replay in
   the lab) and `_summarize_texts` (record the return order on the oracle; in the lab hold each return
   until its predecessors returned; returns of `None` from a swallowed cluster error are recorded and
   replayed like any other return, so no predecessor is missing). `_summarize_texts` releases `chat_limiter` before returning and the
   append follows its return with no await (`raptor.py:375-405,826-839`), so the hold controls the append
   order and cannot deadlock the limiter. Same `MAX_CONCURRENT_CHATS`, empty embed cache both sides. Then
   exact compare as in 2. Clustering parity itself is not claimed until F-R-1/F-R-2 are fixed in production
   and re-vendored.
4. Failure matrix: chat errors to and past `RAPTOR_MAX_ERRORS`; embedding failure; insert failure after
   one batch (rows kept, uncredited, rerun skips); cancel mid-layer and during insert (rollback, no credit,
   no "done"); budget kill (no settlement, redelivery receipt); no leaves; >1024 leaves; TOC chunk as leaf;
   a document disabled after queueing; four deliveries → abandoned at -1.
5. Gateway refusals: forged id, foreign doc, wrong `raptor_kwd`/`extra`, positions, `available_int` 0,
   over the bound, a delete of a non-summary id, a read outside the scope rule, a mutation with a stale
   token.
6. Lifecycle live: rerun skip, delete-index wipe and pause during a run, pause on a DONE task (no change),
   document delete during a run (cancelled first), dataset delete, toggle, owner killed then reclaimed.
7. Non-use of the cloud: forwarder down, setting `stub`, transcripts cover every call.
8. Review: gpt-6.1-sol on this plan, then each slice diff.

## Slices
R-a raptor mode bootstrap + preflight test; R-b adapters, golden, fake-gateway tests; R-c gateway reads,
upserts, deletes, fencing; R-d Go queue, receipt, lease, progress port, credit, settle, routes,
lifecycle; R-e stub + test-only replay adapter + acceptance 2–7; ledger entry and rebase prompt.

## Operator decisions
- F-R-1/F-R-2 production fixes (exact clustered parity after a re-vendor); Gate R does not wait.
- Production never ran RAPTOR; implemented for parity (L11) unless the operator says otherwise.
