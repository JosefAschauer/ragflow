# Gate R — RAPTOR summaries (plan v2, 2026-10-08)

Supersedes v1 after gpt-6.1-sol review (`review_gate_r_plan_v1.md`: DO NOT SHIP, 25 findings; the
load-bearing ones re-verified by the main session: 5, 6, 14, 22, 3). Research: `raptor_map.md`,
`clustering_churn.md`. Rules: L1–L28, Gates V/T, operator: never call the cloud chat model to build
ingestion products for tests; production read-only.

## Facts that shape the plan
- Production never ran RAPTOR; there is no production oracle. The only trigger is the dataset-level
  `POST /datasets/<id>/index?type=raptor` (`P1:dataset_api_service.py:1038-1098`): one `task` row
  (`doc_id=graph_raptor_x`, `task_type=raptor`), `doc_ids` = enabled documents by creation time, in the
  queue message.
- One fork task computes every document's summaries (`run_raptor_for_kb`, `@timeout(3600)`,
  `raptor_service.py:100-212`), then inserts once, cleans stale summaries, persists the graph row and
  credits the whole task's rows and tokens to `doc_ids[0]` with phase `raptor`
  (`task_handler.py:465-522`; `credit_task_chunks` sets per (task, phase) and moves counters by the delta,
  so each new task adds again; `delete_index` never subtracts).
- Clustering is not reproducible (F-R-1, measured) and layers follow completion order (F-R-2); at most 8
  leaves per document never cluster.
- On Qdrant the fork never stores the `raptor_graph` row: the vendored `QdrantConnection.insert` returns
  `missing_dense_vector` for a vectorless row and the caller ignores it (`qdrant_conn.py:883-899`,
  `raptor_service.py:739-825`); the preceding filter delete still runs.

## Outcome
`POST /api/v1/datasets/<id>/index?type=raptor` on a fork-profile dataset queues one fork-shaped RAPTOR
task. One ingestor owns it; one sidecar `raptor` call runs the vendored `TaskHandler._run_raptor` for the
whole task (compute all documents, insert, clean up, graph, credit) with named adapters; every store write
passes the Go gateway; Go settles counts, task state, the operation log and the KB fields as the fork does.
`GET` traces it, `DELETE` pauses or wipes it. Gate R is API-only; the frontend button belongs to the
frontend fork-config gate (its Go-mode guard throws `compileNotSupported`, finding 21).

## Scope
In: scope `file` and absent (as `get_raptor_scope` resolves), builder `raptor`, clustering `gmm`/`ahc`,
`should_skip_raptor`, rerun skip, stale-summary cleanup. Refused by name: scope `dataset`, builder `psi`,
tree output, inline `do_raptor` (unchanged), `type=graph|mindmap`. A non-fork dataset gets a defined
refusal from the same handler (one static route, dispatch on the profile; finding 25).

## Design

### R1 Task, ownership, routes (Go)
- The task is a row of the lab's fork `task` table (`entity.Task`) written as the fork writes it
  (`doc_id=graph_raptor_x`, `from_page=to_page=100000000`, `task_type=raptor`, `priority=0`, digest as
  the fork computes it); `doc_ids` travel in the NATS message as in the fork's queue message, and are
  also stored in a Go side table keyed by task id for recovery. `trace_index` returns `Task.to_dict()`
  shape (pinned against the vendored model). KB `raptor_task_id` set on queue (finding 16).
- Ownership: a task-wide Kvrocks lease, fenced settlement (the document-run fence pattern), held for the
  whole call; dataset tasks have their own NATS subject and dispatch before the unknown-message branch.
  MaxDeliver exhaustion leaves the task in (0,1) and `run_index` refuses until `delete_index`, as the
  fork (finding 8).
- Documents being ingested are not waited for: the fork reads whatever is stored; mirrored, recorded
  (finding 18).
- Config: `raptor` and `llm_id` come from `fork_dataset_profile.parser_config` (L18). The fork's
  default-config write when `use_raptor` is false replaces the whole `raptor` key there (pinned to the
  vendored literal), done by Go before the sidecar call (finding 9).
- `DELETE /datasets/<id>/index?type=raptor` and `DELETE /datasets/<id>/raptor` (both fork routes), with
  `wipe` default true: if a task exists, cancel it first — set the cancel flag, wait for the owner to stop
  its gateway (no upsert commits after), then: wipe → delete the task row and the KB-wide `raptor_kwd=raptor`
  rows (Go filter delete), pause (`wipe=false`) → progress -1 "paused", rows kept; both clear
  `raptor_task_id` and `raptor_task_finish_at`; counts untouched (finding 13, 5).
- Completion (DONE and FAIL): the operation-log dataset row (`document_id=graph_raptor_x`,
  `referred_document_id=doc_ids[0]`) and `raptor_task_finish_at = begin_at + process_duration`
  (`task_executor.py:3309-3321`, `pipeline_operation_log_service.py:140-230`; finding 15).

### R2 Seam: sidecar `raptor` mode (`fork-raptor.v1`), one call per task
Runs `TaskHandler._run_raptor(embedding_model, vector_size, mark_done=True)` unchanged, under the fork's
own 3600 s `run_raptor_for_kb` timeout; the sidecar process bound is that plus insert time (stated as a
limit like L28's). Adapters, each named and pinned:
- Before `raptor.py` is first imported: `get_llm_cache`, `set_llm_cache` (Gate T Go cache route),
  `get_embed_cache`, `set_embed_cache` (in-process dict; recorded deviation: production's 24 h embed cache),
  `has_canceled` (the attempt's cancel probe). A pin asserts each name in `raptor.py`'s namespace is the
  adapter (finding 12).
- `TaskContext` adapter with every field `_run_raptor`/`RaptorService` read: `id`, `tenant_id`, `kb_id`,
  `doc_id=graph_raptor_x`, `doc_ids`, `name`, `language`, `pagerank`, `llm_id`, `kb_parser_config`,
  `kg_limiter` (a local limiter), `has_canceled_func`, `progress_cb` (forwarded to Go, which writes task
  progress), `write_interceptor=None`, `recording_context`, and the `raw_task.type`/`parser_id`/
  `parser_config` fallbacks of `_should_skip_raptor`; each document's skip fields come from the request
  (finding 11).
- `KnowledgebaseService.get_by_id` → the request's KB view; `update_by_id` denied (Go did the default
  write); `DocumentService.credit_task_chunks` → the result's `credit` block; `TaskService.update_chunk_ids`
  (insert checkpoint) → the result's `chunk_ids`; any other ORM access denied.
- Store: the vendored `QdrantConnection` over the gateway as in index mode. Reads: `chunk_list` and
  `_get_raptor_chunk_methods` searches are admitted as reads of the task's `doc_ids` and `graph_raptor_x`
  in this KB only (finding 10). Writes: summary upserts (R3); `delete_raptor_chunks` and the graph row's
  filter delete go to a gateway route `raptor/delete` that Go executes only as `{kb_id, doc_id ∈ task,
  raptor_kwd or compile_kwd=raptor_graph, extra.raptor_method}` filters. The graph row never reaches the
  gateway (fork's own connector refuses it, finding 14; candidate fork defect F-R-5).
- Preflight: `umap`/`numba` import and one `clustering()` call inside the real sidecar bootstrap with the
  audit hook, thread caps and RLIMITs on; any needed allowance (numba cache dir in the tmpfs) named and
  pinned (finding 20). First slice.

### R3 Gateway admission (the Qdrant-point shape)
Pinned against recorded fork REST bodies (finding 1): each summary point's storage id maps from
`id == xxh64((content + doc_id).encode("utf-8"))` (`raptor_utils.py:147-149`, strict UTF-8; a lone
surrogate fails as in the fork, finding 22) with `doc_id ∈ task doc_ids`; payload `kb_id` the KB (string),
`raptor_kwd == "raptor"`, `extra == {"raptor_method": "raptor"}`, `raptor_layer_int >= 1`,
`available_int == 1` always (the fork never stamps summaries; L15 exception, finding 1), `pagerank_fea`
absent or the KB's pagerank, lexical marker and `text_lexical` as `_make_point` builds them, no
`page_num_int`/`position_int`/`top_int`, vector names and dimension the collection's. Per document, at
most `n(n−1)/2 + 1` summary points where `n` = leaves with vectors that Go served to the sidecar for that
document (finding 4). Ids journalled durably (R5) before forwarding.
Trust boundary, recorded (finding 2, 3): the gateway proves scope, shape and id binding; it does not prove
that the content is the model's answer or that the vector embeds the content — the sidecar runs fork code
and is trusted for computation, as for canonical text. No answer-digest rule.

### R4 Counting (mirrored, finding 5)
Go applies the result's `credit` block as `credit_task_chunks` does: task row `chunk_credit["raptor"]`
set, `doc_ids[0]` and KB counters moved by the delta; a new task adds again; `delete_index` does not
subtract; a reparse of `doc_ids[0]` resets that document. Recorded as fork defect candidate F-R-4 (counts
drift from stored summaries). L16 amended: RAPTOR credit is per task onto `doc_ids[0]`, not an absolute
per-document count.

### R5 Crash recovery and lifecycle
- Durable journal: the gateway writes each summary id to a SQL journal (task id, doc id, point id) before
  forwarding. On reclaim, before the sidecar runs, Go deletes every journalled id of the task that was not
  settled, so the rerun-skip rule cannot see orphans (finding 7). Settlement (credit + task DONE + journal
  marked settled) is one transaction under the fence.
- Purge, reparse, document delete delete by `doc_id` (summaries go). Dataset delete and admin user delete
  also remove the dataset's `task` rows with `doc_id=graph_raptor_x`, their journal and side-table rows, and
  the KB raptor fields (finding 23).
- Toggle: both fork toggles flip summaries; Go's loader does; pinned, no change (finding 24).
- Rerun skip mirrored.

## Invariants (rebase prompt, same commit as the code)
L29 (new): RAPTOR runs as one sidecar `raptor` call per fork-shaped dataset task under a task lease;
adapters as R2; admission as R3; credit as R4; durable journal as R5; chat stub by default.
Amended: L4 (fork rows also reach Qdrant through the raptor mode), L15 (summary ids outside the
canonical set; `available_int` 1 on disabled documents; Go-executed RAPTOR filter deletes), L16 (RAPTOR
credit per task onto `doc_ids[0]`), L21 (a dataset task ledger beside the per-range one) (finding 19).

## Acceptance
1. Unit tier + sidecar tests, every pin mutation-checked; shared golden `fork-raptor.v1` request/result
   both sides; the preflight (R2) inside the real bootstrap.
2. Exact oracle without clustering: a task over two documents with 2–8 leaves each (Docling, DeepDOC),
   fixture stub; the unadapted fork on throwaway stores vs the lab through the Go route: points equal
   except timestamps, vectors by tolerance after a text-embedding calibration; counts, task row, operation
   log, KB fields equal.
3. Clustered documents (about 30 and 120 leaves): the fork's output is not reproducible (F-R-1/F-R-2), so
   parity of clustering itself is not claimed. What is proven: given the same clustering outcome, the lab
   produces the fork's rows. Method: the oracle run records, at the sidecar-equivalent boundary, each
   layer's clustering labels and the completion order (a recording wrapper around the vendored
   `clustering` and the stub's answer log, no vendored change); the lab replays the labels through the same
   wrapper and the stub releases answers in the recorded order (`ordered fixture` mode). Then exact compare
   as in 2. The invariant checker (layer shrink, id recompute, counts) is supporting evidence only
   (finding 17). Exact parity of clustering waits for F-R-1/F-R-2 in production and a re-vendor.
4. Failure matrix: chat errors up to and past `RAPTOR_MAX_ERRORS`, embedding failure, the 3600 s timeout
   (shortened via the stub's delay and a test-only bound, recorded), cancel mid-layer, no leaves, >1024
   leaves, TOC chunk as leaf, a document disabled after queueing (summaries `available_int` 1).
5. Gateway refusals: forged id, foreign doc id, wrong `raptor_kwd`/`extra`, positions, `available_int` 0,
   over the bound, a filter delete outside the rule, a read of another KB.
6. Lifecycle live: rerun skip, delete-index wipe and pause (with an attempt in flight), document delete,
   dataset delete, toggle, crash after commits then reclaim (orphans purged, regenerated, credited once).
7. Non-use of the cloud: forwarder down, setting `stub`, stub transcripts cover every call.
8. Review: gpt-6.1-sol on this plan, then each slice diff.

## Slices
R-a preflight + bootstrap of the raptor mode (no store); R-b sidecar mode with adapters and golden, unit
tests on fake gateway; R-c Go gateway admission, journal, raptor/delete; R-d Go task, routes, lease,
settlement, lifecycle; R-e stub kinds + acceptance 2–7; ledger entry.

## Operator decisions
- F-R-1/F-R-2 fixes in production would make clustered parity exact after a re-vendor; Gate R does not wait.
- Production never ran RAPTOR; the gate implements it for parity (L11) unless the operator says otherwise.
