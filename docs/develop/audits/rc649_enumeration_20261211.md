# RC-649 enumeration (2026-12-11, lab session)

Enumeration only. No code was changed. Tree: `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, HEAD
`619894b37d`. Paths are relative to the repository root unless they start with `ragflow_p1/` (production, read
only). Short names: `sched` = `internal/ingestion/knowledge_compile/scheduler.go`, `cons` =
`internal/ingestion/knowledge_compile/consumer.go`, `kc/` = `internal/ingestion/knowledge_compile/`.

Every claim is **lead-read** (the cited lines were read in this session) unless it is marked **SUSPECTED**.
"Lead-read" means the code was read. No scenario in this document was run; the runtime column of §2 is
therefore SUSPECTED throughout, and §5 lists the pins that would prove it.

## Corrections 2026-12-11 (lead; binding on the design)

The lead verified §2.3 by reading code (register entry RC-649). Sol r1 reviewed this document
(`rc649_enumeration_review_sol_r1.md`, REVISE), and its findings override the text below wherever they conflict.
There is no second prose round; the design carries the corrections.

- **a0 is not redundant for re-parse (F1, lead-verified).** `deleteDocumentGeneratedChunks` deletes only
  `available_int: 0` (`internal/service/document/wiki_refresh.go:200-212`), and the source-chunk loader skips
  `compile_kwd` rows (`:153-159`). So an enabled document's final compiled rows survive the re-parse cleanup.
  - a0 holds only if re-parse first deletes every compiled row of the document, and no source chunk, synchronously.
  - The engines have no portable "is a compiled row" filter: `exists`/`must_not` support differs per engine, and
    `internal/engine/types/compilation.go` recognises older shapes with an empty `compile_kwd`.
  - The portable route is to scan by `doc_id`, classify with the `types` compilation helpers, and delete by id, as
    the availability-toggle loader does. The design verifies this on the bounded fork engine too, or narrows a0.
- **§2.6 "inversions closed" is narrowed.** Opposite status toggles can publish out of commit order with no failed
  batch (RC-653), and contribution commits are not fenced (RC-652).
- **W4/W11:** a failed row can leave `failed` through the restore lease and cancel (enterprise only), not only
  through a publish (F4).
- **"Merged products stay at their last good state" is false:** `StripMergedSources` commits before a later step
  fails (F6).
- **Q3 is incomplete (F5).**
  - A heartbeat error keeps the token.
  - The rebuild pause and the failed Ack are further exits.
  - A failed Ack never calls `SetError`.
  - Automatic publishes (pipeline end, the wiki dirty refresh) re-arm a failed dataset.
- **Inventory (F7) and parity (F8)** are as in the review.
- **RC-654:** the completion event fires after a STOPPED settle, and a failed publish is lost.
- **Sequencing:** RC-649 is a hard prerequisite of RC-650 shape X (`rc650_enumeration_review_sol_r1.md` U7).

## 0. Hard facts (re-verified)

| # | Fact | Evidence | Status |
|---|---|---|---|
| H1 | A failed batch is not acked. `processClaim` logs, calls `SetError`, writes a FAIL dataset log and returns. | `cons:291-311` | confirmed |
| H2 | Three more exits leave the batch in inflight without an error: shutdown (`:271-278`), lost heartbeat (`:279-286`), `errClaimSuperseded` (`:295-297`). A fourth is the local rebuild pause (`:225-230`), and a fifth is a failed `Ack` after a successful merge (`:312-320`). | `cons` | new |
| H3 | `TryClaim` step 1 claims any dataset with backlog and no live lease; step 2 (`reclaimOne`) runs only when step 1 found nothing in any dataset. | `sched:632-670`, `:675-685`, `:691-733` | confirmed (`TryClaim` ends at `:670`, not `:663`) |
| H4 | `claimRow` clears the error on every claim. | `sched:383` (`row.ErrorMsg = ""`; the register says `:384`) | confirmed, line drift |
| H5 | No attempt counter and no terminal state exist. The row has `state` in `idle/pending/running/completed` only. | `internal/entity/knowledge_compile_doc.go:23-28`, `:36-60` | confirmed |
| H6 | Tables: `knowledge_compile_docs` (PK `dataset_id`), `knowledge_compile_docs_backlog`, `knowledge_compile_docs_inflight`. The two queue tables share one embedded entry type, have **no primary key**, and one non-unique index `(dataset_id, queue_position)`. | `internal/entity/knowledge_compile_doc.go:36-87`; lab DDL (`SHOW CREATE TABLE`, this session) | confirmed |
| H7 | Scheduler implementations: `mysqlScheduler` (`sched:172`), `FakeScheduler` (`sched:807`, tests), and the test wrapper `recordingClaimer` (`kc/restore_lock_test.go:32-64`). There is **no NATS-backed scheduler**. NATS carries only the wake-up (`sched:45`, `:737-756`; `internal/engine/nats/knowledgecompile.go:243`). | grep of `TryClaim(`/`SubscribeNotify(` definitions | new |
| H8 | The lab ingestor uses `mysqlScheduler`: `Provision` builds it with a 2 min lease and installs it (`kc/service.go:157-165`); the ingestor calls `Provision`, then builds the consumer on `DefaultClaimer()` and starts `kcConcurrency` loops (`internal/ingestion/service/ingestion_service.go:536-573`). The API process installs a publisher-only instance of the same type (`cmd/ragflow_server.go:616`, `kc/service.go:124-128`). | as cited | new |
| H9 | The retry cadence is the lease: nothing releases the lease after a failure, so the next claim waits for `claim_expires_at` (lease 2 min, `kc/service.go:161`; heartbeat 20 s extends by the consumer ttl of 2 min, `cons:120-121`, `:251`). | as cited | new |
| H10 | "The error is visible only until the next claim" holds for `knowledge_compile_docs.error_msg`. It does **not** hold for the dataset log: each failed claim finalizes a `pipeline_operation_log` row keyed by claim token and task type with status FAIL and the message (`kc/dataset_log.go:63-66`, `:199-216`, `:248-280`; `cons:306`). An endless retry therefore also writes one FAIL log row plus events per task type per attempt, without bound. | as cited | new |
| H11 | No sidecar Peewee model names these tables (`grep -rl knowledge_compile_docs vision_sidecar`, vendor tree included: no hit). They are Go-only, so no shared-index work applies. | grep | new |
| H12 | Lab data now: 3 scheduling rows, all `completed`, no error, no claim; backlog 0; inflight 0. | lab MySQL SELECT, this session | new |
| H13 | Prod Go carries an **older generation** of this scheduler: 226 differing lines, and its entity still keeps the queues as two text columns on the row (`ragflow_p1/internal/entity/knowledge_compile_doc.go:49-50`). It has the same error clear (`ragflow_p1/internal/ingestion/knowledge_compile/scheduler.go:358`), `findClaimableID` (`:633`) and `reclaimOne` (`:650`), and no attempt counter (no match for `attempt`). That its retry loop behaves the same is SUSPECTED: the file was not read. Prod does not serve compiles from it (§4). | full `diff`, greps | partly SUSPECTED |

## 1. State machine

### 1.1 What an entry carries

One queue row: `dataset_id, doc_id, queue_position, event_type, variants, task_types`
(`internal/entity/knowledge_compile_doc.go:69-76`). There is no event id, no timestamp, no sequence that survives a
move, and no generation. `queue_position` is allocated per table as `MAX+1` under the dataset row lock
(`sched:186-200`), so it is renumbered on every move (backlog to inflight at `:367`, inflight to backlog at
`:214-217`).

| Event | Publisher | Carries |
|---|---|---|
| `doc_completed` | pipeline end (`internal/ingestion/service/ingestion_service.go:1675`); wiki dirty refresh (`internal/ingestion/task/knowledge_compiler_wiring.go:452`); `RebuildDataset` (`cons:456`, no caller) | variants and task types the compile produced |
| `doc_deleted` | re-parse cleanup, **same document id** (`internal/service/document/document_parse.go:529`); document delete (`internal/service/document/document_crud.go:655`); user delete (`internal/service/user_delete.go:301`, passes nil variants, so `PublishDeleted` drops it at `kc/event.go:128`: a dead call) | variants and task types read from the store before the rows were deleted; dropped when empty |
| `doc_enabled` / `doc_disabled` | availability toggle (`internal/service/document/knowledge_compile_status.go:49-51`) | variants and task types read from the store; not published when empty (`:44-46`) |

### 1.2 `mysqlScheduler`

Row fields that make the state: `claim_owner, claim_token, claim_expires_at, state, error_msg`, plus the two
queues. "Live lease" is `claim_owner != "" AND claim_expires_at > now` in `claimRow` (`sched:348`) and
`CancelInflight` (`:588`), but only `claim_expires_at` in `findClaimableID` (`:680`) and `reclaimOne` (`:696`,
`:709`).

```
                 Publish (:252-300): append backlog; state=pending unless running; whole-row Save
                              |
   [no row] --FirstOrCreate--> PENDING(backlog>0, no live lease)
                              |
   Claim(id) (:400-418) or TryClaim step 1 (:643-652) --> claimRow (:338-398):
       refuses a live lease (:348-351) or an empty backlog (:358-360)
       moves <=32 backlog rows to inflight (:352-373)   [does NOT look at existing inflight]
       new token, owner, expires=now+ttl, state=running, error_msg="", progress=0 (:378-386)
                              |
                           RUNNING(live lease, inflight>0)
            |                 |                    |                         |
     TouchClaim (:607)   UpdateProgress (:543)   SetError (:492)        WithDatasetLock (:315)
     extends expiry      token-checked           token-checked,         row lock; hands the
     by token            whole-row Save          error_msg only         current token to fn
                              |
   success: Ack (:420-480) token-checked; deletes inflight rows by (doc_id,event_type) (:434-443);
       clears claim_* only when inflight is then empty (:448-452);
       state = pending if backlog>0 else completed + last_completed_at (:459-465)
                              |
   failure / shutdown / lost heartbeat / superseded: no write to the queues. The row stays
       RUNNING with its token until claim_expires_at passes  ==> EXPIRED(inflight>0)
                              |
   EXPIRED + backlog>0  --TryClaim step 1--> claimRow: a NEW batch from the backlog is appended to
       inflight NEXT TO the failed one; new token. The failed rows stay in inflight.
   EXPIRED + no claimable dataset anywhere --TryClaim step 2--> reclaimOne (:691-733):
       requeueInflight (:204-225) copies ALL inflight rows to the backlog TAIL (position + MAX),
       clears claim_*, state=pending, then claimRow claims the head batch.
   CancelInflight (:573-605): live lease only; same tail requeue; clears claim_*; state=pending.
   BeginRestoreLease (kc/restore_lease.go:89-138): tail requeue whatever the lease; sets a restore
       owner/token/expiry; state untouched. EndRestoreLease (:164-207): state idle or pending.
```

Consequences read from these lines:

- **S1. Failed rows are overtaken.** After a failure the next claim takes later events and leaves the failed ones
  in inflight (`sched:352-373`).
- **S2. Ack reports `completed` over a non-empty inflight.** When the later batch succeeds, `Ack` keeps `claim_*`
  because inflight still holds the failed rows (`:448-452`) and still writes `state=completed` with
  `last_completed_at` (`:459-465`). The status API then shows a completed dataset whose failed events wait in
  inflight. The kept lease also makes `claimRow` refuse a notify-driven `Claim` for that dataset until the old
  expiry passes (`:348-351`).
- **S3. Entries have no identity.** `Ack` deletes by `(doc_id, event_type)` (`:439`), so acking a later batch also
  removes an older failed row with the same pair. A failed `doc_deleted` for `d1` is silently acked by a later
  successful `doc_deleted` for `d1`, but not by a later `doc_completed`.
- **S4. Requeue goes to the tail and uses an explicit column list** (`:214-217`). A per-entry column would have to
  be added to that list or it resets on every requeue.
- **S5. The in-memory tombstone decides nothing.** `c.tombs` is written at `cons:652-656` and cleared at `:721`,
  `:799`, `:1216`; its only read (`:663`) decides whether to stage a clear. No path skips an event because of it.
  Cross-batch order has no fence at all.
- **S6. Reclaim needs a quiet system.** Step 2 runs only when no dataset has claimable backlog (`:643-663`), so on
  a busy ingestor failed rows wait an unbounded time, and on a quiet one they retry every lease period.

### 1.3 `FakeScheduler`

Mirrors the above with slices under one mutex: publish `sched:843-864`, claim `:866-895` (same clear of
`errorMsg` at `:890`, same append to a non-empty inflight at `:883`), ack `:897-918` (pair-based removal via
`removeEntries` `:768-784`; does not set a completion time), touch `:920-930`, set error `:932-941`, cancel
`:984-1001`, reclaim `:1008-1023` (tail append), try-claim `:1027-1048`. Differences: reclaim iterates a Go map
(random dataset order), and `TryClaim` releases the mutex between the scan and the claim. Any state change has to
be made twice, here and in `mysqlScheduler`; `kc/scheduler_sql_test.go` drives `mysqlScheduler` on sqlite and
`kc/scheduler_integration_test.go` on MySQL.

### 1.4 Where an attempt counter can live

| Place | Fits | Problem |
|---|---|---|
| `knowledge_compile_docs` row | The retry unit is the claim of a dataset, and every claim already rewrites this row under its lock (`sched:378-387`). One column, written where the token is written. | Counts attempts of "the head batch of this dataset", not of one event. Enough only if failed rows are retried first (§3). |
| inflight row | Would follow the failed rows. | Rows have no identity (S3), are renumbered on every move, and requeue's column list drops unknown columns (S4). `processBatch` returns one error for the whole batch (`cons:593`), so there is no per-event attribution to count. |
| backlog row | Same as inflight after a requeue. | Same. |

## 2. Ordering hazard

**Verdict: real.** Two of the four same-document inversions are destructive, and the worst one deletes rows the
consumer does not own. Ordered retry alone does not close it; it takes ordered retry **and** removing the
consumer's document-row delete (§2.6). All of it is read from code; none of it was run.

### 2.1 What the fences cover

`withWriteLock` (`cons:353-360`) runs a destructive step under the dataset row lock and compares the worker's
token with the row's current token; a mismatch returns `errClaimSuperseded` (`cons:346`). That fences a **stale
claim**: a worker whose lease was taken over or cancelled. It does not fence a **stale event**. A requeued event
is claimed again with a fresh token, the comparison passes, and the event applies. There is no generation on the
entry, the tombstone map decides nothing (S5), and "last event wins" is computed inside one batch only
(`cons:629-644`).

### 2.2 What a replayed `doc_deleted` does

For each `doc_deleted` winner the consumer runs, in this order and each in its own locked section:
`DeleteDocLevelForDocs` (`cons:751-754`), `StripMergedSources` (`:765-767`), `DeleteStructureForDocs`
(`:776-778`), `removeNavLocked` (`:785`).

`DeleteDocLevelForDocs` deletes with the filter `{"doc_id": [ids]}` and nothing else (`kc/writer.go:1285-1298`).
Its comment argues the filter "can only match the per-document products of the deleted docs" because merged rows
carry `doc_id == kb`. That overlooks the document's **source chunks**: they carry the same `doc_id` (document
delete removes them with the identical filter, `internal/service/document/document_crud.go:621`), and the
re-parse cleanup, which knows the difference, restricts its own compiled-row delete with `available_int: 0`
(`internal/service/document/wiki_refresh.go:205-209`). So a `doc_deleted` event applied to a document that exists
again deletes its compiled rows **and its source chunks**. (Filter: lead-read. Matching source chunks at
runtime: SUSPECTED, not run.)

Re-parse publishes `doc_deleted` for the **same document id** that the re-parse then fills again
(`internal/service/document/document_parse.go:510-529`), and publishes `doc_completed` when the pipeline ends
(`internal/ingestion/service/ingestion_service.go:1675`). So the pair "delete d1, then re-add d1" is ordinary
re-parse traffic, not a corner case.

### 2.3 Concrete interleaving (failure path)

Dataset `K`, document `d1` with compiled products, one worker. `T1..T3` are claim tokens.

1. The user re-parses `d1`. `clearParseResults` deletes the old rows and publishes `(d1, doc_deleted)`
   (`document_parse.go:529`).
2. The worker claims `B1 = [(d1, doc_deleted)]` with `T1`. `DeleteDocLevelForDocs` and `StripMergedSources`
   succeed; a later step fails deterministically. The batch stays in inflight (`cons:294-311`).
   Today's known instance: `DeleteStructureForDocs` returns `errDatasetStructureUnsupported` on Qdrant for every
   retracting batch (`kc/writer.go:1037-1043`, `:364-377`). RC-644 removes that instance, not the class.
3. The re-parse finishes and publishes `(d1, doc_completed)`. Queues: inflight `[(d1, deleted)]`, backlog
   `[(d1, completed)]`.
4. `T1` expires. `TryClaim` step 1 finds backlog and no live lease, and `claimRow` claims
   `B2 = [(d1, completed)]` with `T2` (`sched:643-652`, `:352-373`). The merge of the fresh `d1` succeeds.
   `Ack(T2)` removes only the `(d1, doc_completed)` pair (`sched:439`); `(d1, doc_deleted)` stays, and the row
   says `completed` (S2).
5. `T2` expires. Nothing is claimable, so `reclaimOne` moves `(d1, doc_deleted)` to the backlog and claims it
   with `T3` (`sched:653-663`, `:691-733`).
6. `processBatch` sees a deletion winner for `d1`. `withWriteLock` compares `T3` with `T3` and passes.
   `DeleteDocLevelForDocs` deletes every row of the fresh `d1` (§2.2); `StripMergedSources` removes `d1` from
   the merged products just written in step 4.
7. If the deterministic failure is still there, step 2 repeats and the loop runs every lease period: the
   destructive steps before the failing one re-run on **every** retry. The stale delete does not need to
   succeed to do damage, and the damage is not limited to one replay.

The document row in MySQL still says parsed, with its chunk count; the store holds nothing for it.

A shorter variant needs no second batch: while `B1` loops (step 2 repeating every lease period before step 3),
each retry deletes whatever the running re-parse has already written for `d1`.

### 2.4 Variants without a failing batch

- **Race at reclaim (delay-overlay cell).** An expired inflight `[(d1, deleted)]` exists (from a crash, a
  shutdown at `cons:271-278`, or a lost heartbeat). `TryClaim` step 1 reads "nothing claimable"; before
  `reclaimOne` locks the row, `(d1, completed)` is published and committed; `requeueInflight` appends the old
  delete **after** it (`sched:204-217`); the claim returns `[(d1, completed), (d1, deleted)]` in one batch and
  "last event wins" picks the delete (`cons:634-644`). The transaction is READ COMMITTED on purpose so the queue
  reads after the lock see that publish (`sched:638-639`, `:665`). SUSPECTED at runtime.
- **Cancel and restore.** `CancelInflight` and `BeginRestoreLease` requeue to the tail with a non-empty backlog
  by design; `kc/scheduler_sql_test.go:118-121` pins "cancel must append inflight after backlog". Neither has a
  caller **in this tree**: a plain-name grep over `internal/` and `cmd/` finds only the definitions of
  `RebuildDataset`, `WithDatasetRewriteLock` and the three restore-lease functions, and `CancelInflight` is
  called only from those two (`cons:404`, `kc/restore_state.go:60`). `kc/restore_lease.go:33-38` names its
  caller as `internal/service/datasetcontent`, a package that does not exist here, and `kc/stub.go` describes
  this as the build without dataset versions. The callers are probably in the downstream enterprise repository,
  which cannot be read from here (§6, X13). Reach unknown, not "none".
- **Busy dataset, no failure at all.** A `doc_deleted` waits in the backlog behind a long batch while the
  re-parse already writes new rows for `d1`. If it is claimed before `doc_completed` is published, it deletes
  the rows written so far. SUSPECTED: the timing was not measured, and it is outside RC-649 (it needs no failed
  batch). It follows from §2.2 alone and is listed in §6.

### 2.5 All four inversions

| Stale event replayed after | Effect of the replay | Verdict |
|---|---|---|
| `doc_deleted d1` after `doc_completed d1` (re-parse) | deletes all rows of the fresh `d1`, strips it from merged products (§2.3) | **real, destructive, repeats** |
| `doc_disabled d1` after `doc_enabled d1` | strips `d1` from merged products, structure and navigation (`cons:743-792`) while the document is enabled; document-level rows are kept (`cons:733-734`), so a later event for `d1` restores it | **real**, dataset products wrong until the next event for `d1` |
| `doc_completed d1` after `doc_deleted d1` (document removed) | the completion is a recompute from the store: it loads the document's rows by `doc_id` (`cons:705`, `kc/wiki_contribution.go:366`), finds none, merges nothing | benign by construction (SUSPECTED for the wiki contribution baseline it commits at `cons:1207`) |
| `doc_enabled d1` after `doc_disabled d1` | treated as a completion (`cons:669-670`); loads the document-level rows, which a disable keeps, and merges them back although the document is disabled. The loads filter on `doc_id` only (`kc/reader.go:194-198`), not on the document's status | **real** (SUSPECTED: the batch load `LoadDocProductsByDocs` was not read to its end) |

### 2.6 What closes it

The fences cannot be extended to cover this: the stale event holds a valid token. Two things close it:

1. **Order.** A failed or interrupted batch is retried **before** any later event of that dataset, at the head,
   in its original order. Then a later event for the same document lands in the same batch or a later one, and
   "last event wins" (`cons:634-644`) is correct again. This is the rule the consumer comment already assumes
   ("Queue positions preserve the backlog's append order", `cons:625-627`).
2. **No automatic replay after later events ran.** Whatever a terminal state does with the failed rows, it must
   never apply them after later events of the same dataset were applied.
3. **The consumer stops deleting document rows.** Order alone is not enough. It only helps when the delete and
   the re-add meet in one batch, where "last event wins" drops the delete. A `(d1, doc_deleted)` that is retried
   **alone**, in perfectly correct order, after the re-parse has refilled `d1` and before `(d1, doc_completed)`
   is published (the shorter variant of §2.3, the busy-dataset case of §2.4, or a completion that falls behind
   the 32-entry boundary) still runs `DeleteDocLevelForDocs` on the fresh rows.
   That call is redundant for both live publishers: each deletes the document's rows itself, synchronously,
   **before** it publishes, and returns its error instead of publishing when the delete fails. Re-parse:
   `internal/service/document/document_parse.go:514-522` (compiled rows, chunk images, source chunks), publish at
   `:529`. Document delete: `internal/service/document/document_crud.go:621-633`, publish at `:655`; its comment
   says so directly: "the synchronous deletion above already removed the source/per-doc chunks, so the consumer
   only owns merged-product cleanup" (`:649-650`). The third publisher never enqueues (§6, O5).
   `DeleteDocLevelForDocs` has one call site (`cons:753`; interface `kc/writer.go:50`, implementation `:1285`).
   Without it a replayed delete only retracts `d1` from the merged, structure and navigation products, and the
   in-order completion that follows puts the new `d1` back.

With 1 and 3 together the destructive inversions of §2.5 are closed: the stale delete can no longer touch
document rows, and no stale retraction can run after the event that supersedes it. With 1 alone, shape (a) would
still allow up to N-1 wipes of a re-parsed document per re-arm.

Narrowing the filter of `DeleteDocLevelForDocs` to compiled rows instead of removing the call would not do: the
fresh compiled rows would still go.

## 3. Fix shapes

### 3.0 Constraints every shape meets

- **C-a. The retry unit is a batch.** Up to 32 mixed events of one dataset (`sched:182`, `:355`).
  `processBatch` returns one error for all of them (`cons:593`); retractions run as one call over all deleted
  documents (`cons:752-754`) and the merge is dataset-wide. There is no per-event attribution today.
- **C-b. Errors are not classifiable today.**

  | Error | Origin | Sentinel? | Nature |
  |---|---|---|---|
  | `errDatasetStructureUnsupported()` | `kc/writer.go:381-387` | no, a fresh `fmt.Errorf` each call | deterministic |
  | `errEngineNotConfigured` | `cons:48` | yes | deterministic (wiring) |
  | deduper unavailable | `cons:805-818` | no; the cause is flattened to a string (`:815-817`) | deterministic until the model config changes |
  | reader lacks wiki loading | `cons:846-849` | no | deterministic |
  | `qdrant.ErrStoreMissing` | `internal/engine/qdrant/chunkstore.go:49`, wrapped with `%w` at `:382` | yes at its origin | deterministic (RC-644 design §5) |
  | `qdrant.ErrUnsupported` | `internal/engine/qdrant/connector.go:28`, `%w` at its sites | yes at its origin | deterministic |
  | LLM, embedding, `DecideBatch`, `RouteTopic`, store I/O, MySQL in the locked sections | several | not traced | mixed |

  Whether the two Qdrant sentinels keep their chain up to the return of `processBatch` is SUSPECTED (the writer
  paths between were not traced). A classifier would be a list of error values that goes stale with every new
  engine path. No shape below depends on one.
- **C-c. The kind-scoped status blanks what it cannot count.** With a `kind`, the status API resets state, error
  and progress when neither queue holds an entry of that kind
  (`internal/service/dataset/compilation_status.go:84-90`), and the web hook always passes a kind
  (`web/src/hooks/use-dataset-generate.ts:108`). A terminal error whose entries left both queues would be
  invisible in the UI.
- **C-d. No user retry exists in this tree.** `RebuildDataset` has no caller here (`cons:382`; codegraph
  callers: 0; plain-name grep: only the definition; enterprise reach unknown, X13). The UI rejects a manual generate (`web/src/hooks/use-dataset-generate.ts:178-193`). What a
  user can do today is re-parse a document or toggle its availability, both of which publish events.
- **C-e. Two implementations.** Every scheduler change is made in `mysqlScheduler` and `FakeScheduler`, and
  `kc/restore_lock_test.go:32-64` implements `Claimer` too, so an interface change reaches it.

### 3.1 Shape (a): attempt cap, terminal FAILED, ordered retry (recommended)

Four parts. a0 and a1 are what make the other two safe (§2.6).

**a0. The consumer no longer deletes document rows.** Remove the `DeleteDocLevelForDocs` step (`cons:751-761`)
and, with its only call site gone, the interface method and its implementation (`kc/writer.go:50`,
`:1285-1298`) and the test doubles that implement `Writer`. Evidence that it is redundant: §2.6 item 3. No
schema. This also settles O1.

**a1. Ordered retry.** `claimRow` folds a dataset's leftover inflight rows back to the **head** of its backlog, in
their original order, before it selects the batch. The lease check before it is unchanged, so this only runs when
no live lease exists. Effects: failed rows are never overtaken (S1), inflight holds one batch at most, so `Ack`
cannot report `completed` over leftovers (S2) or remove a foreign row by pair (S3), and a later event for the same
document lands behind the failed one, where "last event wins" is right (§2.6). No column is needed:
`queue_position` is a signed `bigint` (lab DDL), so the fold can shift the inflight positions below the current
backlog minimum; `appendQueueEntries` keeps allocating `MAX+1` (`sched:190-198`).
a1 by itself does not fix S6: a failed batch with an empty backlog is still found only by step 2, which runs
only when no dataset anywhere has backlog. The candidate query has to become "no live lease AND (backlog OR
leftover inflight)" (`sched:677-683`), which makes `reclaimOne` redundant as a separate step.
Scope decision for the design: `requeueInflight` has three callers (`reclaimOne` `sched:712`, `CancelInflight`
`:592`, `BeginRestoreLease` `kc/restore_lease.go:123`). The last two have no caller in this tree (X13) and a
test pins their tail order (`kc/scheduler_sql_test.go:118-121`). Either all three move to the head (one rule, one changed
test) or the fold is a second function and the two stay (§6, Q2).

**a2. Attempt counter on the dataset row.** New column `claim_attempts` on `knowledge_compile_docs`. Incremented
by `claimRow` when it stamps the lease; reset to 0 by a successful `Ack`. With a1 the head batch is always the
one that failed, so a row-level counter counts the right thing (§1.4). Counting at claim, not at failure, also
caps a batch that kills the process, which is what production's receipt counter does (§4). The three clean exits
that are not failures (shutdown `cons:271-278`, lost heartbeat `:279-286`, superseded `:295-297`) would each use
up an attempt; the design decides between giving the attempt back there (one more token-checked write, which can
also end the lease at once) and accepting it (§6, Q3).

**a3. Terminal state.** New value `failed` for `state` (fits `varchar(16)`,
`internal/entity/knowledge_compile_doc.go:49`). When `claimRow` would start attempt N+1 it claims nothing: it
folds inflight back (a1), clears `claim_*`, sets `state=failed` and keeps `error_msg`. If `error_msg` is empty at
that point (the attempts were used up by crashes or clean exits, which never call `SetError`), the transition
writes its own message, so a failed dataset never shows an empty error. The entries **stay in the
backlog**: nothing is dropped, the kind-scoped status still counts them (C-c), and order is kept.
`findClaimableID` and `reclaimOne` exclude `failed` rows. That exclusion is not optional: `findClaimableID`
returns one id, ordered by `priority DESC, updated_at ASC` (`sched:679-683`), so a failed row that `claimRow`
refuses would be picked on every poll and **starve every other dataset**.
`error_msg` is cleared by a successful `Ack`, no longer by `claimRow` (`sched:383`).

**Retry semantics.** Transient and deterministic failures get the same N attempts, one per lease period (2 min
today, H9), in order. N = 3 matches production (§4). A transient failure clears on a later attempt and `Ack`
resets the counter. A deterministic one reaches `failed` after about three lease periods instead of never.

**How a FAILED dataset is retried.** By the next published event for that dataset: `publishEntry` already moves
any non-running state to `pending` (`sched:286-288`); under this shape it also resets `claim_attempts`. That is
the user's re-parse or availability toggle (C-d), it needs no new endpoint or UI control, and it is bounded
(N attempts per published event, at the same cadence as today). Because of a1 the re-armed claim takes the old
failed rows first and the new event behind them, in one batch when they fit, so a re-parse that follows a failed
delete of the same document resolves to the completion. An explicit retry or rebuild endpoint is a separate
decision (§6, Q1).

**What FAILED leaves behind.** Nothing is applied out of order and nothing is skipped. The cost is that one
poison event blocks all later compile work of that dataset, across kinds (a structure failure blocks wiki), until
an event re-arms it and the cause is gone. The dataset's merged products stay at their last good state, and the
status shows `failed`, the error and the waiting backlog count.

#### Schema and migration

| Change | Where | Note |
|---|---|---|
| `claim_attempts int NOT NULL DEFAULT 0` | `knowledge_compile_docs`; field on `entity.KnowledgeCompileDataset` (`internal/entity/knowledge_compile_doc.go:36-60`) | a fresh database gets it from the baseline model list (`internal/dao/database.go:614`) |
| value `failed` | `state` | no DDL; constant next to `internal/entity/knowledge_compile_doc.go:23-28` and the aliases at `sched:49-54` |
| migrate step | new idempotent step called from `MigrateForkSteps` (`internal/dao/fork_steps.go:19-31`), on the pattern of `migrateForkSettingsGeneration` (`internal/dao/migration.go:1520-1532`: table and column guard, `ALTER TABLE`, duplicate-column tolerance) | runs on every `--migrate`, under the migrate lock (`internal/migration/README.md`, last paragraph) |
| readiness check | one more `require…` function in the list of `ForkStepsReady` and its sentinel in the `errors.Is` chain (`internal/dao/fork_steps.go:37-41`) | this is what makes servers refuse to start while the column is missing |
| deploy | stop api, ingestor and admin; `--migrate`; start | binary and column must arrive together: the new `claimRow` selects the column |

No index changes. No sidecar model (H11). The queue tables are untouched.

#### Writers (every writer of a touched column or row)

`state` (the new guard is "`failed` is left only by a publish"):

| # | Writer | Lines | Writes | Reaches a `failed` row? | Disposition |
|---|---|---|---|---|---|
| W1 | `publishEntry` | `sched:286-289` | `pending` unless `running`; whole-row `Save` | yes | in scope: the re-arm; also resets `claim_attempts` |
| W2 | `claimRow` (from `Claim` `:400`, `TryClaim` `:646`, `:657`) | `sched:378-387` | `running`, new token, clears error | yes, through `Claim(id)` on a notify (`cons:186`, `:201`) | in scope: refuse `failed`; count; go terminal at the cap; stop clearing the error |
| W3 | `Ack` | `sched:459-466` | `pending` or `completed` | no: token-checked (`:431`), and a failed row has no token. An empty token would match an unclaimed row; every caller passes the claim's token (`cons:312`) | in scope: reset `claim_attempts`, clear `error_msg` |
| W4 | `CancelInflight` | `sched:595-599` | `pending`, clears `claim_*` | no: live lease only (`:587-591`) | unchanged, unless Q2 moves its requeue; callers only `cons:404` and `kc/restore_state.go:60` (X13) |
| W5 | `reclaimOne` | `sched:719-723` | `pending`, clears `claim_*` | no once a3 clears `claim_expires_at` (its query needs it non-null, `:696`); add the state filter anyway | in scope |
| W6 | `EndRestoreLease` | `kc/restore_lease.go:184-193` | `idle` or `pending` by backlog | **yes**: a restore over a failed dataset ends in `pending` | no caller in this tree, enterprise reach unknown (X13); the design either keeps `failed` here or records the gap as binding |
| W7 | `BeginRestoreLease` | `kc/restore_lease.go:123-129` | requeue (tail), restore owner/token/expiry; whole-row `Save` keeps `state` | yes: it takes a lease on a failed row | as W6 |
| W8 | `UpdateProgress` | `sched:562-565` | progress fields; whole-row `Save` | no: token-checked (`:559`) | unchanged |
| W9 | `WithDatasetLock` | `sched:321-328` | creates a missing row (default `idle`) | no | unchanged |
| W10 | `SetError` | `sched:500-502` | `error_msg` only, token-scoped | no | unchanged (or merged into a3's failure write) |
| W11 | `TouchClaim`, `TouchRestoreLease` | `sched:611-613`, `kc/restore_lease.go:152-154` | `claim_expires_at` only, token-scoped | no | unchanged |
| W12 | `FakeScheduler` twins | `sched:856-858`, `:885-893`, `:907-916`, `:939`, `:996-999`, `:1014-1018` | the same transitions in memory | yes | in scope, each one |
| W13 | user delete | `internal/service/user_delete.go:1188`, `:1312` | deletes the scheduling row; **not** the queue rows | n/a | unchanged; orphan queue rows are §6, O3 |
| W14 | `migrateKnowledgeCompileQueues` | `internal/dao/knowledge_compile_queue_migration.go:41-160`, called at `internal/dao/database.go:794` | splits two legacy columns into the queue tables; runs with producers and workers stopped (`:36`) | n/a | unchanged |

`error_msg`: W2 (clear, to be removed), W10, W3 (new clear), W12. `wiki_dirty.go:142-152` and `:243-251` write
`error_msg` of `wiki_document_dirty`, a different table.

`claim_attempts` (new): W1 (reset), W2 (increment, cap), W3 (reset), the optional hand-back of Q3, W12. Every
whole-row `Save` of the row also writes it: `sched:289`, `:387`, `:466`, `:565`, `:599`, `:723` and
`kc/restore_lease.go:129`. Each of them read the row `FOR UPDATE` in the same transaction, so each writes back the
value it read.

Queue rows: `appendQueueEntries` (`sched:186-200`; callers `:279`, `:367`), `requeueInflight` (`:204-225`; callers
`:592`, `:712`, `kc/restore_lease.go:123`), the backlog delete in `claimRow` (`:370-372`), the inflight delete in
`Ack` (`:439-440`), W14.

#### Readers

| Reader | Lines | Reads | Effect of the shape |
|---|---|---|---|
| status service | `internal/service/dataset/compilation_status.go:60-92`; type comment `:18-36` | `state`, `error_msg`, progress fields, both queue counts | returns `failed`; the comment "Error is NOT a fifth state" (`:21-24`) and the JSON doc (`:27`) change |
| handler, route | `internal/handler/dataset.go:1137-1150`, `internal/router/router.go:395` | passes through | none |
| web query | `web/src/hooks/use-dataset-generate.ts:87-127` | polls while `pending` or `running` | polling stops at `failed`. Today a permanently failing dataset polls forever |
| web status mapping | `web/src/hooks/use-dataset-generate.ts:209-224` | error first, then state | `failed` with an empty error would map to Start; map `failed` to Failed. With the error now kept across retries, decide whether "running with a previous error" shows Running or Failed (§6, Q4) |
| web views | `web/src/pages/dataset/compilation/nav-tree-left-panel.tsx:123-126`, `compile-progress-board.tsx:33` | `compilationError` | none |
| scheduler queries | `findClaimableID` `sched:679-683`, `reclaimOne` `:695-697` | `claim_expires_at`, queue existence | add the state filter (a3) |
| wiki dirty worker | `kc/wiki_dirty.go:189-193` | `claim_owner`, `claim_expires_at` (restore leases only) | none |
| dataset log | `internal/service/dataset/ingestion.go:229`, `:393`; `internal/dao/pipeline_operation_log.go:88` | `pipeline_operation_log`, not the scheduling row | none; the per-attempt FAIL rows (H10) are now bounded by N per re-arm |

### 3.2 Shape (b): per-event poison handling

Isolate the poison event and set only it aside: after a failed batch, retry with a batch size of 1 until an event
fails alone, count attempts per event, then move that event to a dead-letter table (or mark it) and continue.

- Schema: an attempt column on both queue tables, added to the explicit column list of `requeueInflight`
  (`sched:214-217`) and carried through `BacklogEntry` (`sched:70-75`, `:365`), plus a dead-letter table or a
  status column, plus an entry identity (S3: `Ack` deletes by pair today).
- Writers: everything in shape (a) plus every queue writer above, and the consumer's batch construction.
- Readers: the status API needs a third count and a per-entry error.
- Retry: the user would retry one dead event. Replaying it is exactly the stale-event replay of §2 unless it is
  re-derived from current state.
- What it leaves behind: a skipped `doc_deleted` or `doc_disabled` leaves the document's contributions in the
  merged products; a skipped `doc_completed` leaves the document unmerged. The dataset then reports progress on
  later events while its products are silently wrong.
- Isolation by single-event batches is only as good as C-a allows: a failure that depends on the combination, or
  on dataset state rather than on the event, is attributed to whichever event is at the head.

Not recommended: more schema, more writers, and it trades a visible halt for a hidden inconsistency.

### 3.3 Shape (c): others considered

| Shape | What it is | Why not |
|---|---|---|
| c1. Fail on the first error | no counter; `state=failed` at the first batch error | no schema change at all, and closest to production's exception path (§4). But a transient LLM or store error then needs a user action, and a process-killing batch still loops (nothing counts receipts). Viable as a fallback if the column is unwanted; it still needs a1 and a3 |
| c2. Backoff only | grow the lease gap after each failure, keep the error | still endless, still writes a FAIL log row per attempt (H10), still replays stale events |
| c3. Dead-letter the whole batch and continue | move the failed batch aside at the cap | drops up to 32 events, innocents included (C-a), with the leftovers of shape (b) |
| c4. a0 + a1 alone | no document-row delete, ordered retry, no cap | closes §2, leaves RC-649 itself (endless retry) |
| c5. a1 + a2 + a3 without a0 | the cap and the order, keeping the consumer's delete | leaves up to N-1 wipes of a re-parsed document per re-arm (§2.6) |

### 3.4 Recommendation

**Shape (a), all four parts, in one unit.** a0 and a1 are required by the ordering verdict whatever else is
chosen; a2 and a3 are RC-649 proper and are only safe on top of them, because the re-arm on publish makes a
retried delete more likely, not less (a re-parse's own delete event re-arms a failed dataset). Schema impact:
one integer column on `knowledge_compile_docs`, one new `state` value, one migrate step with its readiness
check. Not in the unit: an error classifier (C-b), a retry endpoint (Q1).

## 4. Production reference

Production does not run this scheduler for compiles. A dataset compile is a `task` row consumed from Redis by the
Python executor; the wiki branch is `ragflow_p1/rag/svr/task_executor_refactor/task_handler.py:316-346`, which
calls `run_wiki_incremental`.

| Question | Production | Evidence |
|---|---|---|
| What ends a failing compile? | The first exception. `handle_task` catches it, writes `progress = -1` with `[Exception]: <message>`, and the message is then acknowledged, so it is not redelivered. | `ragflow_p1/rag/svr/task_executor.py:3600-3608`, `:3629` |
| Partial wiki failure | Also terminal: `progress(-1, "Wiki incomplete: N page(s) failed; retry required.")` | `ragflow_p1/rag/svr/task_executor_refactor/dataset_wiki_generator.py:1281-1283` |
| Is there a cap? | Yes, on receipts, not on failures. Every `get_task` increments `task.retry_count`; at 3 the task is abandoned with `progress = -1` and "ERROR: Task is abandoned after 3 times attempts." | `ragflow_p1/api/db/services/task_service.py:397-409`, docstring `:205-208`; column `ragflow_p1/api/db/db_models.py:1471` |
| Does the abandon touch the document? | Not for a dataset-level task: only the task row is failed. | `ragflow_p1/api/db/services/task_service.py:422-437` |
| Is the error kept? | Yes. It is appended to `task.progress_msg` and stays until the task row is replaced. | same lines |
| What causes a second receipt? | A message that was delivered but never acknowledged (the executor died mid-task) is read again from the consumer's pending list. | `ragflow_p1/rag/svr/task_executor.py:358-367` (SUSPECTED: only these lines of the collector were read) |
| How does the user retry? | By starting the compile again, which creates a new task. | SUSPECTED: the trigger path was not read |
| Can a stale event replay? | The wiki run recomputes from the dataset's current documents (`_wiki_eligible_docs` `:304`, `_wiki_delete_deleted_doc_state` `:394` of `dataset_wiki_generator.py`) instead of applying queued per-document events. | SUSPECTED: the function bodies were not read |

Mapping to shape (a): production's "terminal on failure, message kept, user re-runs" is a3; its receipt counter
at 3 is a2 with N = 3 counted at claim. Production has no automatic retry of a failed compile at all; shape (a)
keeps the upstream Go design's retry and bounds it. Production has no counterpart to a1 because it has no event
queue to reorder.

## 5. Pins for shape (a)

One row per cell. "sqlite" means `mysqlScheduler` on the in-memory database of `kc/scheduler_sql_test.go:15-30`;
"fake" means `FakeScheduler`. Both are unit tier (no service). "MySQL" is the integration tier
(`//go:build integration`, as `kc/scheduler_integration_test.go:1`). N is the cap.

Input shapes against code paths: {leftover inflight: none, failed, interrupted} x {backlog: empty, later event
same document, later event other document} for the order cells; {attempt < N, attempt = N} x {failure, success,
clean exit} for the counter cells; {state: failed} x {claim by id, claim by poll, publish, status read, restore}
for the terminal cells.

### Order (a1)

| Pin | Tier | Input | Expected | Mutant that must fail it |
|---|---|---|---|---|
| P1 | unit, sqlite + fake | inflight `[(d1,deleted)]` with an expired lease, backlog `[(d1,completed)]`; claim | one batch `[(d1,deleted),(d1,completed)]` in that order; inflight holds exactly that batch; backlog empty | fold to the tail (today's `requeueInflight`); no fold (claim returns only the completion) |
| P2 | unit, consumer + fake + recording writer | P1's queues; run the claim through `processBatch` | `DeleteDocLevelForDocs` and `StripMergedSources` are not called with `d1`; the completion path runs for `d1` | fold to the tail |
| P2b | unit, same harness, store double that holds rows for `d1` | `(d1,deleted)` retried **alone** (the completion is not published yet) after `d1` got fresh rows | every row with `doc_id = d1` is still there; `d1` is retracted from the merged products only | put the `DeleteDocLevelForDocs` step back (a0). P2 cannot catch this: it covers the same-batch case only |
| P3 | unit, same harness | inflight `[(d1,disabled)]` expired, backlog `[(d1,enabled)]` | `StripMergedSources` not called with `d1` | fold to the tail |
| P4 | unit, sqlite | inflight of 3 (two share `doc_id` and `event_type`), backlog of 2; fold; then publish one more | claim order = the 3 in their order, then the 2, then the new one; all 6 rows survive; positions strictly increase | shift by an offset that collides with the backlog minimum; fold that deduplicates |
| P5 | integration, MySQL | P4 on MySQL, including a second fold that drives positions to zero and below | the same order from `ORDER BY queue_position` | as P4 |
| P6 | integration, MySQL, **delay overlay** | expired inflight `[(d1,deleted)]`, empty backlog; worker A enters `TryClaim` and is held between the candidate read (`sched:643`) and the row lock; `(d1,completed)` is published and commits during the hold; A resumes | A's batch is `[(d1,deleted),(d1,completed)]` | fold to the tail: A gets `[(d1,completed),(d1,deleted)]`, which is the §2.4 race. Without the overlay the publish never lands in the window, so a plain repeat count proves nothing |
| P7 | unit, sqlite + fake | P1, then `Ack` of the batch | inflight 0; `claim_*` empty; state `completed` | no fold: leftovers keep `claim_*` while state says `completed` (S2) |
| P8 | unit, sqlite | leftover inflight, **live** lease; `Claim(id)` | not acquired; queues untouched | fold before the lease check |
| P8b | integration, MySQL | dataset A: expired lease, leftover inflight, empty backlog; dataset B: a steady supply of backlog | A is claimed within a bounded number of `TryClaim` calls | candidate query on backlog only (today's `findClaimableID`): A waits as long as B has work (S6) |

### Counter (a2)

| Pin | Tier | Input | Expected | Mutant |
|---|---|---|---|---|
| P9 | unit, sqlite + fake | claim; expire; claim; `Ack` | attempts 1, then 2, then 0 | no increment; no reset in `Ack` |
| P10 | unit, sqlite + fake | `Ack` with a stale token after 2 attempts | `ErrClaimTokenMismatch`; attempts still 2 | reset before the token check |
| P11 | unit, sqlite | attempts = 2; `UpdateProgress` with the live token; `CancelInflight` | attempts still 2 after each | a whole-row `Save` from a struct that was not read under the lock |
| P12 | integration, MySQL | two workers call `TryClaim` on one ready dataset at the same time | one acquires; attempts = 1 | increment outside the row lock |
| P13 | unit, consumer + fake | the three clean exits (shutdown, lost heartbeat, superseded) | whatever Q3 decides, one cell per exit | the opposite decision |

### Terminal (a3)

| Pin | Tier | Input | Expected | Mutant |
|---|---|---|---|---|
| P14 | unit, sqlite + fake | N claims without `Ack`, each with `SetError("e<i>")`; expire; claim again | not acquired; state `failed`; `error_msg = "eN"`; `claim_*` empty; inflight 0; backlog holds the entries in their original order | cap off by one (claim N+1 succeeds); terminal that deletes the entries; terminal that clears the error |
| P14b | unit, sqlite + fake | N claims without `Ack` and without `SetError` (crashes or clean exits); expire; claim again | state `failed`; `error_msg` non-empty and names the cap | terminal that leaves the field as it found it |
| P15 | unit, sqlite + fake | `SetError("e1")` at attempt 1; expire; claim | `error_msg` is still `"e1"` after the claim | put `ErrorMsg = ""` back into `claimRow` (`sched:383`) |
| P16 | unit, sqlite + fake | a failed attempt, then a successful one with `Ack` | `error_msg` empty | no clear in `Ack` |
| P17 | unit, sqlite + fake | `Claim(id)` on a failed dataset (the notify path) | not acquired; state `failed`; attempts unchanged | no state guard in `claimRow` |
| P18 | integration, MySQL | dataset A `failed` with backlog, higher priority and older `updated_at`; dataset B ready | `TryClaim` returns B's batch | `findClaimableID` without the state filter: it picks A, `claimRow` refuses, B is never claimed (starvation) |
| P19 | unit, sqlite + fake | publish on a failed dataset; claim | state `pending` then `running`; attempts 0 then 1; `error_msg` kept until the `Ack`; batch = old entries first, new entry last | no reset in publish (the claim goes terminal again at once) |
| P20 | unit, sqlite + fake | publish while attempts = 2 and state is `pending` or `running` | attempts still 2 | reset on every publish: a steady stream of events would defeat the cap |
| P21 | unit, consumer + fake + writer that fails at `DeleteStructureForDocs` | let the loop run past N lease expiries | `DeleteDocLevelForDocs` called exactly N times; dataset FAIL log rows = N per task type; state `failed` | cap removed |
| P22 | unit, status service (`internal/service/dataset/compilation_status_test.go` harness) | failed row, wiki entries in the backlog; read with `kind=wiki`, then with a kind that has no entries | `failed` + error + backlog count; then `idle` without error | a terminal that moves the entries out of both queues (C-c: the error goes blank) |
| P23 | web, jest | status `failed` with an error; `failed` with an empty error | Failed in both; `refetchInterval` is false | mapping that falls through to Start; polling on `failed` |
| P24 | integration, MySQL | database without `claim_attempts` | `ForkStepsReady` false; `MigrateForkSteps` adds the column; a second run changes nothing; ready is true | no readiness check (ready without the column); an `ALTER` that fails on the second run |
| P25 | unit, both implementations | P1, P9, P14-P20, P14b from one table-driven helper over the `Publisher` + `Claimer` pair | identical results | any of the mutants applied to `FakeScheduler` only |

Each pin is mutation-tested before it counts: the listed mutant is applied, the pin goes red, the mutant is
reverted.

### Existing tests the unit touches

| Test | Lines | Why |
|---|---|---|
| `TestSQLSchedulerCancellationAndExpiredLeaseRecovery` | `kc/scheduler_sql_test.go:102-138` | pins the tail order of `CancelInflight` (`:118-121`): changes only if Q2 moves it. It claims three times without an `Ack` in between, so it sits exactly at N = 3 |
| `TestFakeSchedulerReclaimsInterruptedClaim` | `kc/scheduler_test.go:37-58` | reclaim path; should stay green |
| `TestMySQLSchedulerQueues_Integration` | `kc/scheduler_integration_test.go:23` | queue moves on MySQL |
| `recordingClaimer` | `kc/restore_lock_test.go:32-64` | implements `Claimer`; breaks to compile if the interface gains a method (Q3) |
| status service and handler tests | `internal/service/dataset/compilation_status_test.go:128-142`, `internal/handler/compilation_status_test.go:173` | assert "error is not a fifth state" on a running row |
| web tests | `web/src/hooks/__tests__/use-dataset-generate-status.test.tsx`, `web/src/pages/dataset/compilation/nav-tree-left-panel.test.tsx:130-152` | status mapping |

## 6. Open and SUSPECTED

### Questions for the design (operator or lead)

- **Q1. Explicit retry.** Shape (a) re-arms on the next published event. Is that enough for go-live, or is a
  retry/rebuild control wanted? `RebuildDataset` (`cons:382-468`) is the natural body but has no caller, and its
  `CancelInflight` does nothing without a live lease (`sched:587-591`), so on a failed dataset it would leave the
  old entries in the backlog; with a1 they run before the republished completions, which is the safe order.
- **Q2. One requeue rule or two.** Move `CancelInflight` and `BeginRestoreLease` to the head as well (one rule;
  `kc/scheduler_sql_test.go:118-121` changes), or leave them (no caller in this tree, enterprise reach unknown,
  X13; the inversion of §2.4 stays for whoever calls them).
- **Q3. Clean exits.** Count shutdown, lost heartbeat and superseded claims as attempts, or hand the attempt back
  (one more token-checked scheduler method, which reaches `FakeScheduler` and `recordingClaimer`). Three restarts
  of the ingestor during one long batch would otherwise end in `failed`.
- **Q4. UI while retrying.** With the error kept across retries, `useGenerateStatus` shows Failed during attempts
  2..N because it tests the error first (`web/src/hooks/use-dataset-generate.ts:216-218`). Show Failed only for
  `state = failed`?
- **Q5. N.** 3 is production's number (§4). At a 2 min lease that is about 6 minutes to `failed`.
- **Q6. Migration mechanism.** A fork step (as assumed here) or a numbered step (`internal/migration/README.md`).
  The table is upstream's; a numbered id could collide with upstream's next one. SUSPECTED as a judgment.

### SUSPECTED cells

| # | Cell | What was read | What is missing |
|---|---|---|---|
| X1 | Every interleaving of §2.3-§2.4 at runtime | all cited code | no run; P1-P6 are the proof |
| X2 | `DeleteDocLevelForDocs` removes source chunks | the filter (`kc/writer.go:1294-1297`), the identical filter of document delete (`document_crud.go:621`), the narrower filter of re-parse (`wiki_refresh.go:205-209`) | the engine's condition parser; a run |
| X3 | Busy-dataset delete race with no failed batch (§2.4, third bullet) | publish points and the claim rule | timing; whether the re-parse writes rows before it publishes |
| X4 | Stale `doc_enabled` merges a disabled document (§2.5) | `cons:669-670`, `kc/reader.go:194-198` | `LoadDocProductsByDocs` to its end; any status filter upstream of it |
| X5 | Stale `doc_completed` after a delete is benign (§2.5) | `cons:705`, `kc/wiki_contribution.go:355-378` | the baseline commit at `cons:1207` for a document with no rows |
| X6 | The Qdrant sentinels reach `processBatch` with their chain | their origins | the writer paths between |
| X7 | Prod Go's older scheduler loops the same way (H13) | the full diff count, its entity, greps for the clear, the two finders and a counter | the file itself |
| X8 | Production: source of a second receipt; the user's re-run path; the wiki run being state-based (§4) | the lines cited in §4 | the function bodies |
| X9 | Head fold by position arithmetic works on MySQL and sqlite | signed `bigint` in the lab DDL; `MAX+1` allocation | a run (P4, P5) |
| X10 | Dataset delete leaves the scheduling row and queue rows | no deleter found except user delete (grep over `internal/`) | the dataset delete path itself |
| X11 | Model-side failures inside a compile | none | not traced (also open in the RC-644 design §5) |
| X13 | `RebuildDataset`, `WithDatasetRewriteLock`, the restore-lease functions and therefore `CancelInflight` have no caller | plain-name grep over `internal/` and `cmd/`: definitions only | the downstream enterprise repository, which `kc/restore_lease.go:33-38` points at and which is not readable here |
| X14 | `DeleteDocLevelForDocs` is redundant (a0) | both live publishers delete first and publish only on success (§2.6 item 3); one call site | whether an enterprise publisher relies on the consumer's delete (X13); a run (P2b) |
| X12 | `KCCompileEvent` (`kc/event.go:55-61`, with a timestamp) is not what the queue stores | the queue entity | its users were not traced |

### Findings outside RC-649 (reported, not investigated further)

- **O1. `DeleteDocLevelForDocs` filters on `doc_id` alone** (`kc/writer.go:1285-1298`), so a `doc_deleted` event
  applied to a living document removes its source chunks too (X2). Engine-independent, upstream-authored file.
  **Not outside the unit after all:** part a0 removes the call (§2.6 item 3). It is listed here because it also
  bites with no failed batch (X3), which is a reason to register it under its own id.
- **O2. Until RC-644 lands, the lab has a live trigger for §2.3 on Qdrant:** every retracting batch fails at
  `kc/writer.go:1041-1043`, after `cons:752-754` and `:765-767` already ran. A re-parse of a compiled document
  in such a dataset would loop and delete that document's rows each lease period. Lab reach today: none (H12, no
  backlog, no dataset with compile work pending).
- **O3. User delete removes the scheduling row but not its queue rows**
  (`internal/service/user_delete.go:1188`, `:1312`); no other path deletes any of the three tables (X10). Queue
  rows without a scheduling row are inert (`findClaimableID` starts from the row, `sched:679-680`), but a deleted
  dataset whose row and backlog survive would be claimed and is a candidate deterministic failure.
- **O4. The wiki dirty worker retries without a cap as well** (`kc/wiki_dirty.go:240-251`: back to `pending` with
  a new `run_after`). It keeps its error, so it is the milder sibling.
- **O5. `CleanupUserExternal` publishes deletions with nil variants** (`internal/service/user_delete.go:301`),
  which `PublishDeleted` drops (`kc/event.go:128`). The call never enqueues anything.
- **O6. `Ack` with an empty token matches an unclaimed row** (`sched:431`). No caller passes one.
- **O7. The tombstone map is dead state** (S5): written and cleared, never used for a decision
  (`cons:77`, `:609-663`, `:721`, `:799`, `:1216`).
- **O8. A claim made while the local rebuild pause is set is dropped without an ack** (`cons:225-230`); only
  `RebuildDataset` sets the pause, and it has no caller.
