# RC-649 U7d implementer brief (lead, 2026-12-15, session 15j): the doc_deleted event in the row-delete transaction

This brief covers unit **U7d** of `audits/rc649_u7_enumeration_20261215.md` §4: design B4 (member M6) and the B7 pins
D1-D9 and the L1 document cells of `audits/rc649_u7_design_20261214.md` (B4 `:354-390`, B5 `:392-407`, B7). **The
design is the specification.** This brief adds the hard facts, the placement choices, the cells and the commands. U7d
calls U7a's seam (`EnqueueTx`, `EnqueueOptions{OnlyIfScheduled}`) and uses U7e1's `locktest.rank` entry. It reads
nothing of U7b or U7c except the `rc649Publisher` role U7c added.

The work runs under the scripted-steps workflow. Run the fixed command list in order. Each gate command prints `ok`
lines or one `STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only
the log it names.

**Challenge the brief.** Say so under "Brief challenges" in two cases:
- a hard fact below does not match the code;
- a prescribed assertion would still let a plausible wrong implementation pass.

Fix it if the fix stays inside SCOPE. Otherwise stop and report it. An empty section is a valid answer.

**Code lookup rules.**
- CodeGraph first: run `codegraph explore/node/callers/impact` in the worktree, which is indexed.
- Serena `find_referencing_symbols` for callbacks and method values.
  - **Implementation step 1:** run it on `DocumentService.deleteDocRecordWithCounters`,
    `DocumentService.deleteDocEngineData`, `DocumentService.deleteDocumentFull`,
    `DocumentService.RemoveDocumentKeepFile`, `publishDocumentCleanup` and `knowledge_compile.PublishDeleted`. List
    every caller in the report.
  - Without the Serena tool, say so and give the CodeGraph list; the lead runs Serena at the re-check.
- Grep and Read for literals.

## Hard facts (verified by the lead on `d918ad8d5a`)

- **Worktree.** `/home/jo/rf/ragflow_go-u7`, branch `rc649/u7`.
  - Base: **`d918ad8d5a`**, U7c with its Sol r1 fold (21/21 mutants).
  - The worktree is CodeGraph-indexed and not bind-mounted. It has untracked `.codegraph/` and `.serena/`: stage by
    name, never `git add -A`.
  - U7d ends at **one commit** on `rc649/u7`.
- **The seam (U7a).** `knowledge_compile.EnqueueTx(tx, tenantID, datasetID, entries, opts) (after func(), err error)`
  (`kc/event.go:198`).
  - With no publisher installed it is a no-op (`:199-201`). **Every delete test without a publisher therefore passes
    unchanged**, and U7d must keep it that way. A publisher without the `txEnqueuer` role is an error.
  - `after` is never nil.
  - `mysqlScheduler.EnqueueTx` runs only on `tx`: `FOR UPDATE` on the kc row, then `appendLocked`. A missing row with
    `OnlyIfScheduled` is a no-op: it creates nothing and appends nothing. It holds the gap lock until the caller's tx
    ends (U7a Astra F1). Keep the delete tx as it is: **never** call `EnsureScheduled` in U7d (design B4).
  - `FakeScheduler.EnqueueTx` and `rc649Publisher.EnqueueTx` (`rc649_cleanup_test.go:212`) **ignore `tx` and `opts`**
    and record at once. A pin about rollback, `OnlyIfScheduled` or the row check therefore uses the **sqlite
    scheduler**, never a fake.
  - `BacklogEntry{DocID, EventType, Variants, TaskTypes}` (`kc/scheduler.go:110`); `EventTypeDeleted` (`kc/event.go:51`).
- **M6 today (`internal/service/document/document_crud.go`).**
  - `deleteDocumentFull` (`:363`): resolve; `lockDocumentParse` (in-process); the fork run guard (`forkrun` lease,
    `RunLeaseTTL` 5 min, renewed every minute, `forkrun/lease.go:28-29`: it outlives a 50 s kc wait plus the best
    effort); `recordDocumentRemovalEE`; purge; task cleanup; billing; the variant snapshot
    (`documentKnowledgeCompileTypes`, `:400`); `deleteDocEngineData` (`:406`); `deleteDocRecordWithCounters(…, true)`
    (`:409`); file cleanup.
  - `RemoveDocumentKeepFile` (`:439`): the same with the snapshot first (`:454`), the row delete at `:486`
    (`dropMappings` false), then `recordDeleteVersion`. Its callers (`file/file_delete.go:181`,
    `document/file2document.go:242`) hold no open transaction (lead-read).
  - `deleteDocEngineData` (`:630`): nil engine → return nil (no sweep, no event today). Then: the store set
    (`:637`), bump 1 (`:641`), the first sweep S (`:644`), then detached (`fenceCtx`) bump 2 and the final sweep S2
    (`:647-653`) into `fenceErr`; **the publish** (`:658-666`, only with `len(variants) > 0`, Warn on failure); return
    `fenceErr`; the metadata delete (`:670-674`).
  - `deleteDocRecordWithCounters` (`:724`): one tx: (dropMappings) read and delete `file2document`; delete the
    document row (`result`, `:745`); with `RowsAffected > 0` the knowledgebase counters (`result` is **reassigned** at
    `:752`); `!forkmode.Enabled()` → `return nil` (`:767`); else delete the fork config. Callers:
    `deleteDocumentFull`, `RemoveDocumentKeepFile`, `rollbackAddFileFromKBError` (`:784`), `rollbackSyncInsert`
    (`sync_document.go:215`), and tests (`document_test.go:2886,2922,2927,2956,2999`,
    `document_delete_order_test.go:126`, `fork_snapshot_test.go:198`).
  - `publishDocumentCleanup` (`document_parse.go:616`) **stays**: its other caller is the re-parse cleanup
    `deleteCompiledProducts` (`:578`, design A2: already durable). `PublishDeleted` stays (re-parse and
    `CleanupUserExternal`).
  - `forkmode.Set(enabled) (restore func())` (`internal/forkmode/forkmode.go:57`) switches fork mode in a test.
- **Where the delete tx holds what while it waits on kc** (design B5, RC-767 lesson). Order inside the tx:
  `file2document` (X, by `document_id`), `document` (X), `knowledgebase` (X, counter update), `fork_document_config`
  (X, fork mode), then the kc row. During a kc wait (up to 50 s, behind a consumer `withWriteLock` closure) the
  third-party waiters are listed in `audits/rc649_u7d_third_party_waiters_20261215.md` (explorer sweep, about 23 kb
  writers, about 26 document writers). The kb X is the wide one: every kb-row writer of the same dataset waits, among
  them the metadata PUT (`dao/kb.go:148`), `ApplyDocCounts` (`document_crud.go:189`), `insertDocumentTx`'s `doc_num`
  (`:537`, upload, link, sync), the chunk stats of `AddChunk`/`RemoveChunks` (`chunk.go:2588,2623`), the vision
  generation bump (`kb.go:445`), the parser applies (kb `FOR UPDATE`), and the only kb `FOR SHARE`, the completion
  gate's `VisionGenerationForShare` (`kb.go:433`, ingestor). On the document row, writers not excluded by the
  in-process parse lock (other modes, or no lock) wait too: the status toggle `writeStatusTx`, the ingestor's
  `UpdateRunState`, fork reset commits, enrichment `WriteVersion`. The non-fork `ApplyDatasetParserConfig` locks kb
  before documents, the inverse of the delete's order: the **known** L18 exception (`go_lab_rebase_prompt.md:987-990`),
  pre-existing (InnoDB detects that cycle and picks a victim). U7d widens its window, because the delete holds both
  rows longer while it waits on kc, but adds no new cycle: the kc row is last and no kc holder waits on either row. Non-row holds kept across the wait:
  `lockDocumentParse(docID)` (in-process; also taken by `document_ingest.go:302`, `sync_document.go:165,301,440`,
  `document_parse.go:152`) and the fork run lease. The batch delete, folder delete and syncer prune loop documents
  one by one, so the wait multiplies per document. **This is RC-767's shape and is carried by that entry; it is not a
  finding in this unit.** D10m below observes it once on MySQL.
- **The document package's test DB** (`setupServiceTestDB`, `document_test.go:561`) is a `cache=shared` in-memory
  sqlite with the default pool. Only `tx` goes inside the tx closures. A gorm callback that observes the tx reads
  through its own `*gorm.DB` argument (`db.Session(&gorm.Session{NewDB: true})`, same connection), never through
  `dao.DB`.
- **The sqlite scheduler on the document DB** (U7c precedent, `rc649_u7c_toggle_test.go`): on the seeded `dao.DB`,
  `AutoMigrate(&entity.KnowledgeCompileDataset{}, &entity.KnowledgeCompileBacklog{}, &entity.KnowledgeCompileInflight{})`;
  `knowledge_compile.SetScheduler(nil)`, `knowledge_compile.InitializePublisher(dao.DB, q)`; restore in `t.Cleanup`;
  for a scheduled dataset, `knowledge_compile.EnsureScheduled(ctx, <tenant>, <kb>)` before the delete. `q` nil, or a
  recording `engine.MessageQueue` when the cell counts notifies (`failingNotifyQueue` precedent,
  `rc649_notify_test.go:19-27`).
- **Delete fixture.** `rc649DocDeleteSetup(t)` (`rc649_cleanup_test.go:575`) gives a document with compiled rows
  (snapshot `tree,wiki`), a recording engine double (`rc649DocDeleteEngine`, logs `delete …` and `metadata`) and a
  metadata service on it; the bump seam `bumpWikiDirtyRevision` (`document_parse.go:606`) is replaceable. A U7d cell
  builds on it and swaps `rc649Publisher` for the sqlite scheduler.
- **Lock order.** `locktest.rank` (`dao/locktest/locktest.go:25-33`): `document` 0, `knowledgebase` 2,
  `fork_document_config` 5, `knowledge_compile_docs` 7. `file2document` is not ranked.
- **MySQL tier.** `mysqltest.Open`, `AwaitLockWait` (`mysqltest.go:97`), `DumpLockState` (`:140`). The F1c fixture
  (`rc649_delete_fence_integration_test.go:44`, the real `mysqlScheduler` on the same `db`) is the precedent for a
  delete on MySQL.
- **Qdrant tier.** `rc650_x7_qdrant_integration_test.go` (P72d, P73, P74) and F1c need the lab qdrant-go env
  (`U7IT_QDRANT_URL`, `U7IT_RUN`, the conformance prefix). The gate's `it` key sets it the way `x7_gate.sh` did, so
  these run instead of skipping.
- **Re-map sweep.** `audits/rc649_u7d_remap_sweep_20261215.md` (explorer, HEAD `d918ad8d5a`) lists every delete
  test with a publisher installed. **Its column-7 predictions are not binding**; the lead's re-map table below is.
  Two of its predictions are wrong by the design: F1b "iv sweep" and "i bump 1" are pre-S exits and get **no**
  best-effort D (they stay unchanged and become the negative pins of D4e).
- **Prose.** `docs/develop/go_lab_rebase_prompt.md`:
  - §L109's document-delete bullet (`:5523-5527`): "then `doc_deleted` and the metadata delete … an empty snapshot
    publishes none (register RC-670)" is stale.
  - §L18's writer list: the `deleteDocRecordWithCounters` entry (`:960-962`) has no kc tail.
  - `compile_sites.tsv` has no row for the publish (only the two `sweepDocumentChunks` rows, unchanged).

## Prescribed change

1. **The event type** (new, `document_crud.go`): `type deletedEvent struct { tenantID string; variants, taskTypes
   []string }`.
2. **The row-delete tx.** `deleteDocRecordWithCounters(ctx, doc, kbID, dropMappings, deleted *deletedEvent)
   ([]string, error)`.
   - `removed := result.RowsAffected > 0` right after the document delete, before `result` is reassigned.
   - The fork-mode early return becomes `if forkmode.Enabled() { <the fork config delete> }`, so the tail runs in both
     modes.
   - As the **last** statement group of the tx: when `deleted != nil && removed`,
     `EnqueueTx(tx, deleted.tenantID, kbID, []BacklogEntry{{DocID: doc.ID, EventType: string(EventTypeDeleted),
     Variants: deleted.variants, TaskTypes: deleted.taskTypes}}, EnqueueOptions{OnlyIfScheduled: true})`. **Empty
     variants are allowed** (RC-670, RC-671). An error is wrapped as `DELETE-ENQUEUE-FAILED: %w` and rolls the tx
     back.
   - After the tx committed, run its `after()` before returning (placement choice: nothing between the commit and the
     caller's return needs to precede the notify). On a tx error return `nil, err` with no `after`.
   - Rewrite the doc comment: the event, `OnlyIfScheduled`, the row check, kc last.
3. **Best effort** (new): `func (s *DocumentService) enqueueDeletedBestEffort(ctx context.Context, datasetID, docID
   string, ev deletedEvent)` and `var deleteRetractTimeout = 10 * time.Second` (a variable for tests).
   - `ectx := context.WithTimeout(context.WithoutCancel(ctx), deleteRetractTimeout)`; one
     `dao.DB.WithContext(ectx).Transaction` whose only statement group is the same `EnqueueTx` (`OnlyIfScheduled`).
   - Success: run its `after()`. Failure: Warn `DELETE-RETRACT-PENDING` with `document_id` and the error. It returns
     nothing; the caller returns its own original error.
4. **`deleteDocEngineData`.**
   - Delete the publish block (`:658-666`).
   - The two exits after S that keep the row call `enqueueDeletedBestEffort` once, then return as today:
     - the `fenceErr` exit (bump 2 or S2 failed);
     - the metadata-delete exit.
   - The exits before S (nil engine, store set, bump 1, the first sweep) enqueue nothing.
   - Rewrite the doc comment: D now commits with the row delete; the two exits above enqueue best effort; the pre-S
     exits enqueue nothing (the row and the compiled rows stay; the retry's snapshot still finds them).
5. **The callers.**
   - `deleteDocumentFull`: `ev := deletedEvent{kb.TenantID, variants, taskTypes}`; `deleteDocRecordWithCounters(ctx,
     doc, kb.ID, true, &ev)`; on its error call `enqueueDeletedBestEffort(ctx, kb.ID, docID, ev)`, then return the
     error.
   - `RemoveDocumentKeepFile`: the same with `false`. Fix its doc comment ("published from inside
     deleteDocEngineData" is stale).
   - **Nil engine** (stated choice): `deleteDocEngineData` is a no-op, so no sweep ran; the row-delete tx still
     appends D (an unscoped retraction is idempotent and harmless with no engine rows). A row-tx error there runs the
     best effort too, for the same reason. Base publishes nothing on this path; D2n pins the change.
   - The two rollbacks and every test caller pass `nil`.
6. **L109 / L18** (`go_lab_rebase_prompt.md`):
   - L109, document-delete bullet: replace "then `doc_deleted` and the metadata delete. After the first sweep, bump 2,
     the final sweep and the publish run detached from the request, and the `doc_deleted` is published on every path
     where the first sweep succeeded, provided the callers' variant snapshot (taken before bump 1) is non-empty; an
     empty snapshot publishes none (register RC-670)." with:

     > then the metadata delete; the `doc_deleted` commits with the document row delete (`deleteDocRecordWithCounters`,
     > `EnqueueTx`, `OnlyIfScheduled`, empty snapshot allowed; RC-649 U7d, RC-670 closed). After the first sweep, bump 2
     > and the final sweep run detached from the request. An exit after the first sweep that keeps the row (fence,
     > metadata delete, row-delete transaction) enqueues the `doc_deleted` best effort on its own transaction
     > (`deleteRetractTimeout`; `DELETE-RETRACT-PENDING` on failure). An exit before it enqueues nothing.
   - L109's pin list: add `TestRC649U7cD*` → write `TestRC649U7dD*` and `TestRC649U7dL1d*`.
   - L18, the `deleteDocRecordWithCounters` entry: after "then the document's config;" add "then, with an event, the
     `knowledge_compile_docs` row last (RC-649 U7d);". Add `TestRC649U7dL1d*` to the pinning list.

## Re-maps (lead table; each assertion re-checked against the new behaviour)

| Test | Today | Under U7d | Change |
|---|---|---|---|
| R7 `rc649_cleanup_test.go` (`deleteDocEngineData` direct) | log has `publish doc_deleted` | `deleteDocEngineData` no longer enqueues on success | drop `publish doc_deleted` from the expected log; assert `env.pub.events` empty |
| F1a (`deleteDocumentFull`) | `… S2, publish doc_deleted, metadata` | D comes from the row-delete tx, after `metadata` | expected log: `… metadata, enqueue doc_deleted`; events `doc-1/doc_deleted/tree,wiki` |
| F1b "i bump 1", "iv sweep" | no publish | pre-S exits: no D | **unchanged** (they are D4e's negative pins; check they pass) |
| F1b "ii bump 2", "iii final sweep" | `publish doc_deleted` attempted once, no metadata | best-effort D on the fence exit | expect `enqueue doc_deleted` once in place of `publish doc_deleted`; still no metadata delete |
| F1b "v publish" (`p.err` set) | Warn, delete succeeds | the in-tx enqueue fails → row-delete tx rolls back → best effort fails too | **flips**: rename the subtest `v enqueue`; error contains `DELETE-ENQUEUE-FAILED`; the row is kept; `metadata` ran; two `enqueue doc_deleted` log lines (tx, best effort) |
| F1d (`deleteDocEngineData` direct, detached fence) | whole log ending in `publish doc_deleted` (`:736-738`), one event | success: no event from `deleteDocEngineData` | drop `publish doc_deleted` from the expected whole log; expect zero events; keep the detached-fence assertion |
| P74o, P74p (`rc650_x7_test.go`) | `wantEvents("doc-1/doc_deleted/tree,wiki")` after the retry | unchanged events (the enqueue records the same string) | check by running; adjust only an expectation that compares the whole `log` (STOP rule below) |
| P74s | log filtered by the prefixes `bump`, `R.delete`, `C.delete`, `publish` (`rc650_x7_test.go:471-472`) | `enqueue doc_deleted` after the row delete | replace the `publish` prefix with `enqueue` in the filter; expected order: the final sweep, then `enqueue doc_deleted` |
| P710p, P711 (`deleteDocEngineData` subtest) | no event assertion | no change | none expected |
| P72d (qdrant) | `x.events()` none (never compiled) | the fake ignores `OnlyIfScheduled` and records an empty-variant D | expect `x.events("doc-1/doc_deleted/")` and a comment: the fake ignores `OnlyIfScheduled`, D7 pins the real behaviour |
| P73, P74 (qdrant) | `doc-1/doc_deleted/tree,wiki` | same string | none expected |
| F1c (MySQL + qdrant, real scheduler) | no event assertion | D in the row-delete tx | none expected; it must PASS (cited) |
| `fork_snapshot_test.go:198`, `document_delete_order_test.go:126`, `document_test.go` delete tests, `cleanup_file_key_test.go:49` | `deleteDocRecordWithCounters(…)` | new parameter | pass `nil`; nothing else |

**Deviation from design B7 L1 (stated, review F4).** The design puts the document L1 cells into the existing pins
`fork_snapshot_test.go:198` and `document_delete_order_test.go:126`. This brief keeps those pins on `nil` (their
meaning, the rollback shape and the mappings-first order, is unchanged) and pins the kc tail in the new cell L1d,
which covers the same three sequences (fork mode, fork mode off, already gone). Coverage is equal.

A re-mapped test whose assertion compares a **whole** log and fails on something other than the rows above is a
STOP: report it, do not widen.

## Cells (one pin per cell; test names `TestRC649U7d<cell>_<Words>`)

Files: `internal/service/document/rc649_u7d_delete_test.go` (key `du`),
`internal/service/document/rc649_u7d_delete_mysql_integration_test.go` (`di`, `//go:build integration`),
`internal/ingestion/knowledge_compile/rc649_u7d_retract_test.go` (`kcu`).

**`du` fixture:** `rc649DocDeleteSetup` plus the sqlite scheduler on the seeded `dao.DB`; the dataset ensured unless
the cell says "unscheduled". `full` = `deleteDocumentFull`, `keep` = `RemoveDocumentKeepFile`. **Observation `obs`:** a
`Before("gorm:delete")` callback on the `document` table that counts `knowledge_compile_docs_backlog` rows through
the callback's own `*gorm.DB` (`Session(&gorm.Session{NewDB: true})`) and records the count.

| Cell | Key | Input | Expected | Label |
|---|---|---|---|---|
| D1 | du | `full` and `keep` (subtests), snapshot `tree,wiki` | row gone; backlog exactly one `doc_deleted` with variants `tree,wiki` and the snapshot's task types; `obs` saw 0 | RED (base publishes before the row delete: `obs` 1) |
| D2 | du | `full`, document with **no** compiled rows (empty snapshot) | backlog exactly one `doc_deleted`, nil variants and task types | RED (RC-670) |
| D2n | du | `full` with `s.docEngine = nil` | row gone; backlog exactly one `doc_deleted` | RED (base: no event) |
| D4a | du | (a) `full`, (b) `keep`: the backlog insert fails **once** (a `Before("gorm:create")` callback on the backlog table, one-shot) | error contains `DELETE-ENQUEUE-FAILED`; document row kept; kb `doc_num` unchanged; then backlog exactly one `doc_deleted` (the best effort) | RED (base deletes the row) |
| D4b | du | `full`, the metadata delete fails | error returned; row kept; backlog exactly one `doc_deleted` | GUARD (base published D earlier) |
| D4c | du | `full`: (i) bump 2 fails; (ii) S2 fails (subtests) | error returned; row kept; no metadata delete; backlog exactly one `doc_deleted` | GUARD |
| D4d | du | D4a(a) with the backlog insert failing on every try | `DELETE-RETRACT-PENDING` logged naming `doc-1`; the returned error contains `DELETE-ENQUEUE-FAILED` (the original); row kept; backlog empty | NEW |
| D4e | du | `full`: (i) store set fails; (ii) bump 1 fails; (iii) the first sweep fails (subtests) | error returned; row kept; backlog empty | GUARD |
| D5 | du | (a) `rollbackAddFileFromKBError`, (b) `rollbackSyncInsert`, scheduled dataset | row gone; backlog empty | GUARD |
| D6 | du | D1(`full`) with `forkmode.Set(false)` | backlog exactly one `doc_deleted`; `obs` saw 0 | RED (base: `obs` 1; design: GUARD, review F8) |
| D7 | du | **unscheduled** dataset, document with compiled rows, `full` | row gone; backlog empty; **no** kc dataset row created | RED (base: `publishEntry` creates the row) |
| D8 | du | `deleteRetractTimeout` = 2 s; `full` with `metadataSvc = nil` (as F1d; the metadata double returns `ctx.Err()`, review F2); the first-sweep double cancels the request ctx; the row-delete tx then fails on it | the returned error is the row-delete tx's (a context error, not a metadata error); row kept; backlog exactly one `doc_deleted`; a `Before("gorm:create")` callback on the backlog table saw a ctx with `Err() == nil` and a deadline ≤ call start + 2 s + 1 s | NEW (design: GUARD; the ctx assertion is new, review F8) |
| D9 | du | `deleteDocRecordWithCounters` direct with an event, the document row already deleted | returns nil; backlog empty | NEW |
| D12 | du | the sqlite scheduler with a recording queue; `full` succeeds | exactly 1 notify; at the notify the document row is gone (read through `dao.DB`) | NEW |
| L1d | du | `locktest.Record` on `dao.DB`; (a) `full` in fork mode; (b) `full` with fork mode off; (c) D9's already-gone row in fork mode | (a) `AssertSequence(t, "document", "knowledgebase", "fork_document_config", "knowledge_compile_docs")` for the row-delete tx; (b) `"document", "knowledgebase", "knowledge_compile_docs"`; (c) no `knowledge_compile_docs` | NEW |
| D3 | kcu | consumer with a fake writer (precedent `TestRC649R6RetractionDeletesNoDocumentRows`); batch `doc_deleted` for `d1`, unscoped vs scoped (`tree,wiki`), `d2` present | identical writer calls for `d1` in both; nothing of `d2` touched | GUARD |
| D3l | kcu | the dataset-log harness (precedent `dataset_log_test.go`); a delete-only batch for `d1`, unscoped vs scoped (`tree,wiki`) | the unscoped batch writes no dataset-log row; the scoped one writes its row (design B7 D3, "separately") | GUARD |
| D10m | di | MySQL, the real scheduler on that DB, kb ensured; a second connection holds the kc row (`SELECT … FOR UPDATE` in an open tx); `full` in a goroutine | `AwaitLockWait` sees the delete wait. While it waits, the U7b P7 query (`internal/service/rc649_u7b_completion_mysql_integration_test.go:66-78`: `performance_schema.data_locks` joined to `data_lock_waits` on the requesting transaction) counts the waiting tx's GRANTED X record locks on `document` and, separately, on `knowledgebase`; each must be > 0 (on 0: `DumpLockState`, then fail). After the holder commits, the delete returns nil with one `doc_deleted` in the backlog; no 1213 | NEW |

D3l is the design's dataset-log half of D3 (B7 lists it under D3's Expected; B4 says it is stated separately: here it
is its own cell, review F5). It pins unchanged consumer code and has no mutant. If the harness cannot express a
delete-only batch without a new seam, stop and report it under "Brief challenges"; do not add a seam.

The cited tests (gate `CITED`, PASS by name):
- `du`: `TestRC649R7DocumentDeleteKeepsItsDocIDDelete`, `TestRC649F1aDocumentDeleteOrder`,
  `TestRC649F1bDocumentDeleteFailureStates`, `TestRC649F1dFenceRunsDetachedAfterTheSweep`,
  `TestRC650X7P74o_RouterSweepsFirst`, `TestRC650X7P74p_CompileSweepFailureKeepsTheVariants`,
  `TestRC650X7P74s_FinalSweepCoversTheCompileStore`, `TestRC650X7P710p_OneStorePerPassOnASingleEngine`,
  `TestRC650X7P711_StoreSetFailsBeforeBump1`, `TestInsertAndDeleteDocumentFollowTheL18LockOrder`,
  `TestDeleteDocRecordDropsTheMappingsFirst`, `TestRC649R8dCleanupOrder`, `TestRC649R3CompiledDeleteFailureAfterPublishThenRetry`.
- `kcu`: `TestRC649R6RetractionDeletesNoDocumentRows`.
- `di`: `TestRC650X7P72d_NoCompileStoreIsCreated`, `TestRC650X7P73_DeleteClearsBothStores`,
  `TestRC650X7P74_RemoveKeepFileClearsBothStores`, `TestRC649F1cDocumentDeleteFenceOnTheRealConsumer`,
  `TestRC649R1CleanupOnTheUpstreamChunkStore`.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-u7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/u7d-evidence`, `G="bash $S/u7d_gate.sh"`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT d918ad8d5a $S/u7d_anchors.txt`; then the step-1 references (Code lookup rules) | no `DONE` line |
| 2 | Stubs: `deletedEvent`, the new parameter (ignored), `enqueueDeletedBestEffort` as a no-op, `deleteRetractTimeout` declared; the re-maps; then every cell. Run `$G unit du`, `$G unit kcu`, `$G it di` and copy the FAIL lines. RED is expected on D1, D2, D2n, D4a, D4d, D6, D7, D8, D12, L1d, D10m and on the re-mapped R7, F1a, F1b, F1d, P74s and P72d. D4b, D4c, D4e, D5, D9, D3 and D3l may pass. A STOP that names only these expected REDs is expected: go on | an existing (non-re-mapped) test fails: fix (three cycles at most), then stop |
| 3 | The production change and the L109/L18 edits; then `$G go`, `$G unit` (all keys), `$G it` | any STOP: fix, rerun 3 |
| 4 | Commit, staged by name, subject "fix(document): RC-649 U7d the doc_deleted event in the row-delete transaction". The body names `deletedEvent`, the in-tx `EnqueueTx` with `OnlyIfScheduled` and empty snapshots, the row check, the fork-mode restructure, `enqueueDeletedBestEffort` and its three exits, `deleteRetractTimeout`, the nil-engine change and the re-maps. Trailers below | the worktree is not clean after the commit |
| 5 | Write the mutants (table below; `git -C $WT diff > $EV/mutants/<id>.patch; git -C $WT checkout -- .`). `$G mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 3-5 |
| 6 | Report | none |

Every commit ends with these trailers:

```
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
```

**Stop rule.**
- At most three fix-and-rerun cycles on one step. Then stop and report in the fixed shape: UNIT, VERDICT, REASON,
  EVIDENCE (log lines), SCOPE.
- Never edit the gate script. Never merge or push.
- Never touch the main checkout, the production containers, the lab app containers or `localhost:6333`.
- `$G mutants` needs a clean HEAD; amending the U7d commit is allowed. Commit every pin file first.
- A test that hangs or deadlocks is reported with the statement it waited on, not retried.

## Mutants (ids are the gate's `MUT_CELLS`; one per site or form; each must make every listed cell fail)

Sites counted in the code: one in-tx append; three best-effort call sites (the fence exit, the metadata exit, and the
row-tx error in each of the two callers, so four); two rollback callers.

| id | Mutation | Cells |
|---|---|---|
| `du-u7d-publish-in-engine-data` | the base publish stays in `deleteDocEngineData` and the tx appends nothing | D1 |
| `du-u7d-append-after-commit` | the append runs in its own tx after the row-delete tx committed | D4a |
| `du-u7d-append-error-swallowed` | the tx logs the enqueue error and commits | D4a |
| `du-u7d-scoped-rule-kept` | the append runs only with `len(variants) > 0` | D2 |
| `du-u7d-nil-engine-no-event` | `deleteDocumentFull` passes a nil event when `s.docEngine == nil` | D2n |
| `du-u7d-row-created` | `EnsureScheduled` first and no `OnlyIfScheduled` | D7 |
| `du-u7d-append-in-fork-branch` | the append stays inside the fork-mode branch | D6 |
| `du-u7d-append-without-row-check` | the append ignores `removed` | D9 |
| `du-u7d-kc-before-document` | the append is the tx's first statement group | L1d |
| `du-u7d-notify-dropped` | the row-delete tx's `after()` is never run | D12 |
| `du-u7d-no-besteffort-fence` | the `fenceErr` exit returns without the best effort | D4c |
| `du-u7d-no-besteffort-metadata` | the metadata exit returns without the best effort | D4b |
| `du-u7d-no-besteffort-full-rowtx` | `deleteDocumentFull` returns the row-tx error without the best effort | D4a |
| `du-u7d-no-besteffort-keep-rowtx` | `RemoveDocumentKeepFile` returns the row-tx error without the best effort | D4a |
| `du-u7d-besteffort-pre-sweep` | `deleteDocEngineData` runs the best effort on every error exit, the pre-S ones included | D4e |
| `du-u7d-besteffort-request-ctx` | the best effort runs on the request ctx | D8 |
| `du-u7d-besteffort-unbounded` | the best effort runs on `context.WithoutCancel(ctx)` with no timeout | D8 |
| `du-u7d-besteffort-error-returned` | a failed best effort returns its own error instead of the original, with no `DELETE-RETRACT-PENDING` | D4d |
| `du-u7d-rollback-add-event` | `rollbackAddFileFromKBError` passes an empty event | D5 |
| `du-u7d-rollback-sync-event` | `rollbackSyncInsert` passes an empty event | D5 |
| `di-u7d-kc-before-document` | as `du-u7d-kc-before-document`, on MySQL | D10m |
| `kcu-u7d-unscoped-skips-retraction` | the consumer skips the retraction of a `doc_deleted` with no variants | D3 |

## Scope

The gate's `ALLOW` list (`u7d_gate.sh`):
- production:
  - `internal/service/document/document_crud.go`
- new pin files:
  - `internal/service/document/rc649_u7d_*_test.go`
  - `internal/ingestion/knowledge_compile/rc649_u7d_*_test.go`
- re-maps:
  - `internal/service/document/rc649_cleanup_test.go`
  - `internal/service/document/rc650_x7_test.go`
  - `internal/service/document/rc650_x7_qdrant_integration_test.go`
  - `internal/service/document/document_test.go`, `document_delete_order_test.go`, `fork_snapshot_test.go`,
    `cleanup_file_key_test.go` (the new parameter only)

One docs file changes as well: `docs/develop/go_lab_rebase_prompt.md` (§L109 and §L18 only). The gate's scope check
skips `docs/`. A needed change elsewhere (for example `sync_document.go` for the rollback's `nil`) is expected only
for the new argument: `internal/service/document/sync_document.go` is allowed for that one line. Every other file
stays unchanged; a needed change elsewhere is a design change, so stop and report it. The regression keys run whole
packages; a red test there is a STOP, not a fix.

## Report

- A failure goes in the fixed shape.
- Otherwise report:
  - the commit id;
  - the step-1 reference lists;
  - the RED lines of step 2;
  - the gate's `ok` lines of step 3, verbatim;
  - the mutant table;
  - "Brief challenges";
  - trial numbers: tool calls, wall time, pins and cells, mutants, STOPs.

## Dry run

To do by the lead before the implementer. Run `CHECK_NAMES=0` on `go`, `unit du`, `unit kcu` and `it di` at
`d918ad8d5a` and record the result here. Expected: every cited test PASS by name, none skipped (the `di` qdrant env
opens P72d, P73, P74, F1c and R1).

**Result (lead, 2026-12-15, `build-wp17/u7d-dryrun/dryrun.out`, base `d918ad8d5a`):**
- `wt_setup.sh`: clean; already at `d918ad8d5a`; codegraph synced; anchors 26/26.
- `go`: ok (touched none).
- `unit du`: package ok, 13/13 cited PASS.
- `unit kcu`: package ok, 1/1 cited PASS.
- `it di` (mysql + lab qdrant-go): package ok, 5/5 cited PASS. Only 3 SKIPs remain, the fork validator goldens
  (`TestIntegrationForkDocumentPatchGoldensWithTheRealValidator`, `TestIntegrationForkPatchWithTheRealValidator`,
  `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet`); none is a cell or a cited test. U7c's run without
  the qdrant env had 19.

As expected.

## Review record

Terra r1 (`audits/rc649_u7d_brief_review_terra_r1.md`), REWORK. Codex gpt-6.1-terra high, through the
`codex-code-reviewer` agent, which checked each finding against `d918ad8d5a`. Q1 (B4 implemented exactly, no exit
after S escapes), Q2 (re-map set complete but for F1) and Q5 (both stated choices fine) were clean. All folded by the
lead; F1 and F3 were re-read against the code:
- F1 (BLOCKER): `cleanup_file_key_test.go:49` calls `deleteDocRecordWithCounters`. It is added to the re-map table,
  Scope and the gate's `ALLOW`.
- F2: D8 runs with `metadataSvc = nil` and asserts the row-tx exit.
- F3 (MAJOR): D10m now counts the waiting tx's GRANTED X locks on `document` and `knowledgebase` (the U7b P7 query),
  so `di-u7d-kc-before-document` is killed.
- F4: the L1 placement deviation is stated.
- F5: the dataset-log half of D3 is its own GUARD cell, D3l (this resolves the design's B4/B7 wording without an
  operator decision).
- F6, F7: the F1d and P74s rows are corrected.
- F8: the D6 and D8 label differences from the design are noted in the rows.

No round 2: this is prose. The step-2 RED lines and the diff review are the next checks.
