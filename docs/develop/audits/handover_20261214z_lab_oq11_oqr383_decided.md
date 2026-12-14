# Handover 2026-12-14z (lab session): OQ11 and OQ-R383 decided; D6 checked

This replaces 14y. Next free register number: **RC-750**. The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## What changed

- **D6** (from `audits/rc649_fix_design_20261211.md`), checked by code read. The task table and the compile scheduler
  share `dao.DB`:
  - ingestor: `ingestor/server.go:120` → `Provision`;
  - API: `InitializePublisher(dao.DB)`, `cmd/ragflow_server.go:616`;
  - completion writes: `ingestion_task_service.go:771, 1056, 1079`;
  - document CRUD: `document_crud.go:162`.

  The citations are recorded in the design's D6 row.
- **Operator decisions:**
  - OQ11 → **(a)**: the compile event is enqueued in the same transaction as the cause.
  - OQ-R383 → a **scripted MinerU stub oracle**.
  - RC-411 is not scheduled. The operator asked why it would be needed: its enumeration was done on 12-04, and only the
    C-trigger census is open.
- Recorded in: the register's 14z paragraph (after the 14y open-B list), ledger 14z, and the RC-649 design §0 and D6
  row.

## Next unit: RC-649 U7 mechanism design under OQ11 (a)

It is a design unit, with no code before review. Design §2.7 lists the members:
- pipeline end: `publishPendingCompileEvent`, `ingestion_service.go:1693`, called after `completeTask` at `:1138`;
- status toggle: `service/document/knowledge_compile_status.go`;
- the corrective status event: `publishKnowledgeCompileStatusEvent` / `revertStatusToggle`;
- document delete: `service/document/document_crud.go`.

Its first step is impact analysis (CodeGraph plus Serena for callbacks) on these symbols:
- `MarkCompleted` and `MarkCompletedIfGeneration`, whose `dao.DB.Transaction` is at `:771`;
- `transition` / `UpdateStatusIfCurrent`;
- `publishEntry` (`knowledge_compile/scheduler.go:313`), whose transaction locks `knowledge_compile_dataset` FOR
  UPDATE;
- `appendQueueEntries`;
- the toggle and delete transactions.

Points the design must settle (constraints already read, with citations):
- **Order, `ingestion_service.go:1134-1138`.** `deleteForkCompileStale` runs before the event, because the consumer
  reads the document's rows. A same-transaction enqueue commits the event with COMPLETED, before that delete: either
  the stale delete moves inside, or the consumer's claim tolerates it.
- **Two completion shapes.** `MarkCompletedIfGeneration` has a `dao.DB.Transaction` (`:771`). `MarkCompleted` →
  `transition` is a bare CAS (`UpdateStatusIfCurrent`, `:1056`/`:1079`) with an idempotent already-terminal early
  return. Does an already-terminal redelivery enqueue? All of this is wrapped in `backoff.Retry` ×3
  (`completeTask`, `:1225`).
- **`publishEntry` opens its own transaction** on the root `s.db`, behind the package-level `Publisher` interface. It
  needs a variant that takes a transaction (`appendQueueEntries` already takes a `tx`), and `s.db == nil` returns nil
  silently.
- **Delete.** The event is published today inside `deleteDocEngineData` (`document_crud.go:663`), after the engine
  sweep and before the MySQL row delete (`deleteDocRecordWithCounters`, `:409`/`:486`). Under (a), it is enqueued in
  the record-delete write. A second delete publisher is `user_delete.go:326`.
- **Toggle cause writes** are bare `UpdateByID` calls on `dao.DB` (`document_dataset_update.go:125`,
  `document_parse.go:1175`), and `revertStatusToggle` emits the corrective event.
- **Lock order.** The task row is locked FOR UPDATE, then the knowledgebase row FOR SHARE (invariant L18). Where does
  the `knowledge_compile_dataset` lock go?
- **`notify` after commit.** It must not run inside the transaction.
- **The STOPPED settle path.** It must not enqueue: U6's hole (see OQ11 (c)).
- **The ingestor's in-memory staging.** `pendingCompileEvents` becomes an input to the completion transaction.

Route: Terra or Sol r1 on the design, then Neon r2.

After that: RC-383's stub-oracle design (P-PARSERS, census-used; the entry is at register line ~14290).

## Carried

These are unchanged from 14y:
- RC-68's deferred live checks at the P-SYNC syncer deploy;
- RC-747's `AgentChatCompletions` access check (only if the agent routes become census-used);
- RC-643 OP1 waits for prod;
- the X8 stale comment in `dropDatasetStoresAfterDelete`, folded into the next `user_delete.go` unit.

Merged worktrees that can be removed: the 14u list and `-rc68r1`. The Neon allowlist path and invocation are in
`handover_20261214y_lab_rc68_merged.md`, under Notes.

## Housekeeping

- `.serena/project.yml` md5 in the main tree: `26876eb1f0c84ef9a0595b7e492d5eee`.
- The operator's `AGENTS.md` change stays unstaged.
