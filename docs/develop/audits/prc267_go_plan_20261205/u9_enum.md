<!-- Written 2026-12-07 by a read-only enumerator agent at prc267/go 7d7c5a82d. Not yet reviewed. -->

# U9 enumeration (read-only): worktree /home/jo/rf/ragflow_go-prc267u0, HEAD 7d7c5a82d

**Method.**

- `codegraph callers|node`, run from the worktree.
- `git grep`. Go sweeps exclude `docs/develop/audits` and `vision_sidecar/vendor`. Method values were checked by
  grepping the bare name.
- Reads at HEAD.
- Serena was not used: the worktree has no Serena index.

**How anchors are marked.** Anchors were read at HEAD unless they say "located by grep" (only the grep hit line was
seen), INFERRED or UNVERIFIED. Plan anchors are re-anchored in §0.

## Headline: where HEAD contradicts PLAN D7

1. **Lock order (§3.5).** D7 has the gate take the `knowledgebase` row `FOR SHARE` and then the task row
   `FOR UPDATE`, and calls this "the route's" order.
   - **L18 ranks the other way.** At HEAD it ranks `ingestion_task` **before** `knowledgebase`
     (`docs/develop/go_lab_rebase_prompt.md:903-905`; ranked set pinned at
     `internal/admin/user_delete_mysql_integration_test.go:31-33`).
   - **Two writers lock in L18's order:** admin user delete and the fork apply-parser-config.
   - **The route cannot set the order:** it locks no `ingestion_task` row.
   - **Risk:** D7's order breaks L18. A cycle needs a terminal task row at gate time (INFERRED: narrow, W4).
   - **Alternative (INFERRED):** task `FOR UPDATE` first, then `knowledgebase` `FOR SHARE`. This follows L18 and forms
     no cycle with any path found.
2. **Retry (§1.6).**
   - In `cenkalti/backoff` v5.0.3, `Retry` checks MaxTries **before** it unwraps a `PermanentError`.
   - A `Permanent` on try 3 therefore comes back still wrapped, so `runTask` must match with `errors.Is`.
   - No `backoff.Permanent` is used in the tree today.
3. **Pending slots (§1.4).**
   - The completion-failure branch clears `pendingEnrichment` but not `pendingCompileEvents`
     (`internal/ingestion/service/ingestion_service.go:981-985`).
   - `createEnrichmentRow` is a clear site D7 does not list (`internal/ingestion/service/fork_enrichment.go:30`).
   - The panic path clears nothing (`ingestion_service.go:1079-1110`).
4. **Stamp (§1.3).**
   - `forkrun.Output.VisionGeneration *int32` already exists (`internal/ingestion/forkrun/runner.go:288-292`, set at
     `:465`).
   - A nil stamp is tolerated today (`fork_enrichment.go:34-38`).
   - `runForkDocument` has no check.
5. **Side effects before the gate (§1.2).** `createEnrichmentRow` (row insert) and `docState.apply` run before
   `completeTask`.
   - Clearing the slot only stops the publish.
   - The row goes only with a purge.
6. **U6 purge (§6).**
   - The explicit-generation purge exists only as the unexported `EnginePurger.purgeDocumentAt`. It is a
     whole-document purge, takes `int64` and has one caller.
   - The `Purger` interface carries no generation.
7. **Counts (§7).** The plan's "63 references" to `runDocumentTask` is 57 occurrences at HEAD.

## 0. Plan anchors re-anchored at HEAD

| Plan anchor | HEAD |
|---|---|
| `runner.go:445` (`SettingsGeneration` in `Output`) | struct `internal/ingestion/forkrun/runner.go:276-293`; built at `:465` |
| `runner.go:414-417` (prior-run purge) | `runner.go:419-438` |
| `enrich.go:327` (enrichment fence) | tenant lock `internal/ingestion/forkrun/enrich.go:332`; settings fence `:340-345` |
| `ingestion_service.go:148` | unchanged (`runDocumentTask` field); default bound at `:237` |
| `fork_enrichment.go:45` (`pendingEnrichment`) | field `ingestion_service.go:83-86`; set `fork_enrichment.go:51-53` |
| `ingestion_service.go:944-946`, `:981-984` | `:944-946`; `:981-985` |
| `ingestion_task_service.go:589-590`, `:546-581`, `:172` | `:589-591`; `:546-582`; `:172` |
| `ingestion_service.go:587-597`, `:651`, `:1114-1119` | unchanged |
| `crud.go:546` (guard defer) | `internal/service/dataset/crud.go:563` |
| `vision.go:39` (`CollectionExists`) | `internal/engine/qdrant/vision.go:62` |

## 1. DONE path

### 1.1 Callers of `completeTask` (D7's writer list re-verified)

The claim is confirmed: only the fork parse task reaches `completeTask` for a fork document. Enrichment settles
separately.

- **Callers of `completeTask`** (CodeGraph): `runTask` `ingestion_service.go:981`, and the test
  `complete_task_not_found_test.go:51`.
- **Callers of `runTask`**: the only non-test caller is the `settleMessage` body in `executeTaskWithHeartbeat`
  (`:862-864`).
- **Callers of `executeTaskWithHeartbeat`**:
  - `handleAndExecute` `:653`;
  - `executeTask` `:825`, which has no non-test caller (`git grep executeTask`).
- **The only writer that moves an ingestion task to COMPLETED** is `MarkCompleted`
  (`internal/service/ingestion_task_service.go:592`, `transition` → COMPLETED).
  - CodeGraph finds one non-test caller: `completeOrSettle` `ingestion_service.go:1026`.
  - None of the other `UpdateStatusIfCurrent` sites targets COMPLETED: `ingestion_task_service.go:563` (STOPPED),
    `:943` (CREATED → caller's status), `:963` (SCHEDULED). `:831` and `:854` are the generic `transitionFrom` and
    `transition`.
- **Enrichment dispatch.**
  - `handleAndExecute` routes `TaskTypeForkEnrichment` to `handleForkEnrichment` and returns (`:559-562`), before
    the ingestion state machine.
  - Enrichment settles through `EnrichmentRows.Finish` (`fork_enrichment.go:173`; `enrichment_run.go:202`, located
    by grep) under its own tenant lock and settings fence (`enrich.go:332-345`).
- **What a missed site would look like:** a method value `e.completeTask`, a `MarkCompleted` call, or a COMPLETED
  status write. `git grep -w` for each found none.

### 1.2 Chain

1. `handleAndExecute` `ingestion_service.go:517`:
   - `GetTask` `:576`;
   - `leaseForkRun` `:587` (released by the `defer releaseRun()` at `:597`);
   - `TransitionTaskToRunning` `:599`;
   - `ReloadAndValidateRunIdentity` `:622`;
   - `claimTask` `:644`;
   - `PrepareValidatedRun` `:650`;
   - `NewTaskContextForScheduling(runCtx, …)` `:651`;
   - `executeTaskWithHeartbeat` `:653`.
2. `executeTaskWithHeartbeat` `:830`: per-task cancel context `:841`, then `settleMessage(…, runTask)` `:862`.
3. `runTask` `:913`: `runDocumentTask` `:944` is a func field (`:148`). Its only non-test call is `:944`.
4. `defaultRunDocumentTask` `:1283`: a dataset with a fork profile goes to `runForkDocument` (`:1293-1296`).
5. `runForkDocument` `fork_document.go:264`. All of the following run **before** the gate:
   - `runner.Run` `:277`;
   - `createEnrichmentRow` `:283`, which inserts the row at `fork_enrichment.go:42`;
   - `replayForkMetadata` `:286`;
   - `stagePendingCompileEvent` `:290`;
   - `docState.apply` `:291`.

   On a gate mismatch, clearing the slot only prevents `publishPendingEnrichment`. The unpublished row is deleted only
   by a purge: `purgeDocumentAt` deletes `task` rows of `EnrichmentTaskType` (`purge.go:195-196`). If the stamped
   purge fails, the fate of the row (sweep publish or purge) is UNVERIFIED.
6. `completeTask` `:1014` → `completeOrSettle` `:1025` → `MarkCompleted`. A terminal-transition error goes to
   `settleToTerminal` `:1051`:
   - STOPPING → `markStopped` `:875` (`RequestStop` then `MarkStopped`);
   - COMPLETED, STOPPED or FAILED → nil;
   - any other status → error.
7. `settleMessage` `:1076` settles by the database status (`safeGetTerminal` `:1116-1118`, `:1129-1138`):
   - Ack if terminal, else Nack (`ackOrNack` `:1143`);
   - a panic is recovered, then `markFailed`, a FAIL log, and `terminal = false` (`:1079-1110`).
8. `markFailed` `:900` runs on a detached context with a 5 s timeout.
9. `leaseForkRun` `fork_document.go:322-334`:
   - no `dao.DB` → `e.ctx`, no lease;
   - no profile → no lease;
   - otherwise `forkrun.HoldRunLease`, Kvrocks key `forkrun_<doc_id>` (`forkrun/lease.go:33-49`).

### 1.3 `forkrun.Output` at HEAD

- **Fields** (`runner.go:276-293`): `ChunkCount`, `TokenCount`, `MetadataWrites`, `Enrichment`,
  `SettingsGeneration int64`, `VisionGeneration *int32` ("Nil is a run that reported none").
- **Where the stamp comes from:** `runner.go:465` sets it to `&visionGeneration` from `ProfileSnapshot` (`:317`). That
  is `GetWithVisionGeneration`, one SELECT joining `knowledgebase` (`internal/dao/fork_profile.go:108-120`).
- **Returns:** the only success return is `runner.go:534`. Every other path returns `nil, err`. `ErrNothingToParse`
  is at `:448`.
- **Ledger rows** carry the same value (`runner.go:455`).
- **Current users:** only `createEnrichmentRow` (`fork_enrichment.go:34-41`). A nil stamp there only skips the row.

### 1.4 `pendingEnrichment` and `pendingCompileEvents`: every set and clear site

| Map | Set | Cleared or consumed |
|---|---|---|
| `pendingEnrichment` (`ingestion_service.go:83-86`, made `:225`) | `fork_enrichment.go:51-53` | `clearPendingEnrichment` (`fork_enrichment.go:60-64`) is called at `fork_enrichment.go:30`, `ingestion_service.go:946` and `:983`. `publishPendingEnrichment` (`fork_enrichment.go:69-80`, delete `:72`) consumes it at `ingestion_service.go:988` |
| `pendingCompileEvents` (`:76`, made `:224`) | `stagePendingCompileEvent` `:1363`, only with `CompiledVariants` | It is deleted when there are none (`:1359-1361`). `clearPendingCompileEvent` (`:1370-1374`) is called at `:945` only. `publishPendingCompileEvent` (`:1376-1390`) consumes it at `:987` |

- **Completion-failure branch** (`:981-985`): clears `pendingEnrichment` only. A non-fork task's compile entry leaks
  there today (pre-existing).
- **Fork tasks:** they never hold a compile entry. `forkPipelineResult` sets no `CompiledVariants`
  (`fork_document.go:308-309`).
- **Panic path and early branch:** the panic path (`:1079-1110`) clears neither map. The early cancel branch
  (`:914-927`) runs before anything is staged.
- **Where a new `pendingVisionStamp` should be cleared:** `:946`, `:983`, the mismatch branch, and the start of the
  fork run (as `fork_enrichment.go:30` does). The panic path is a shared gap (INFERRED).

### 1.5 The retry around completion

- **The call:** `backoff.Retry(ctx, completeOrSettle, backoff.WithMaxTries(3))` (`ingestion_service.go:1014-1019`).
- **The library:** `github.com/cenkalti/backoff/v5` v5.0.3 (`go.mod:29`; import `:42`).
- **`backoff.Permanent`:** used nowhere (`git grep`).

### 1.6 What the library does

Read in the module cache, `retry.go` of v5.0.3. The loop:

1. Return `err` as-is when `numTries >= MaxTries`.
2. Otherwise, if `errors.As` finds a `PermanentError`, return `permanent.Unwrap()`.
3. Then the context cause.
4. Then the backoff.

So a `Permanent` on try 3 is returned wrapped. `errors.Is(err, ErrVisionGenerationChanged)` still holds (INFERRED
from `Unwrap`). D7's "(unwrapped from `backoff.Permanent`)" holds for tries 1-2 only.

## 2. Task-service primitives (`internal/service/ingestion_task_service.go`)

| Primitive | Anchor | DB handle and shape |
|---|---|---|
| `MarkCompleted` | `:584-598` | `GetTask` (`dao.DB`); terminal → nil (`:589-591`). Then `transition(…, COMPLETED)` and an inline `emitLifecycleEvent`. The CAS autocommits on `dao.DB` |
| `transition` | `:842-863` | `GetTask`, then `validateTransition` (`:782-806`), then `UpdateStatusIfCurrent(ctx, dao.DB, …)`. A lost CAS becomes `newTaskStatusConflictError` (`:808-819`, which re-reads) |
| `transitionFrom` | `:821-840` | the same, with a list of statuses, on `dao.DB` |
| `InvalidTaskTransitionError` | `:90-98` | `{TaskID, From, To}`; STOPPING allows only STOPPED (`:796-799`) |
| `TaskStatusConflictError` | `:100-105`, `:119-121` | `{TaskID, ExpectedFrom, AttemptedTo, ActualCurrent}` |
| `isTerminalTransitionError` | `internal/ingestion/service/ingestion_service.go:1039-1043` | `errors.As` for both types |
| `stopUnstartedTask` | `:546-582` | own `dao.DB.WithContext(ctx).Transaction`: `GetByIDForUpdate(ctx, tx, …)` `:550`, `UpdateStatusIfCurrent(ctx, tx, …)` `:563`. The conflict error is built after the transaction. No event; its caller emits after the commit (`:487`) |
| `GetByIDForUpdate` (task) | `internal/dao/ingestion_task.go:236-243` | passed `db`, `clause.Locking{Strength:"UPDATE"}`, `Take` |
| `UpdateStatusIfCurrent` | `internal/dao/ingestion_task.go:64-75` | passed `db`, `RowsAffected == 1` |
| `emitLifecycleEvent` (unexported) | `:172-191` | reads the document, task and log on `dao.DB` (`:178`, `:182`, `:188`), so it must run after the commit |
| `MarkFailed` / `markFailed` | `:604-626` | terminal → nil; `transition` → FAILED; event |
| `MarkStopped` | `:631-645` | → STOPPED |
| `RequestStop` → `stopActiveTask` | `:389-430` | RUNNING → STOPPING via `transition` (autocommit), plus the Kvrocks cancel flag (`:423-425`) |
| `GetTask` | `:725-741` | `dao.DB`, with a nil-DB guard |

- The service has a `kbDAO` field (`:127`, `:142`).
- The Ingestor field is the concrete `*servicepkg.IngestionTaskService` (`ingestion_service.go:119`). There is no
  interface.

## 3. Lock survey

### How the sweep was run

- **Locking reads:** `git grep -E 'FOR UPDATE|FOR SHARE|LOCK IN SHARE MODE|clause\.Locking|GetByIDForUpdate\('` over
  non-test Go.
- **Lock helpers followed:**
  - `readProfileConfig`, `LockProfileConfig`, `UpdateConfig`, `SnapshotDocumentConfig`, `UpdateDocumentConfig`;
  - `lockAccessibleDatasetForUpdate`, `NewLockingDatabaseChecker`.
- **Plain writes:**
  - `Model(&entity.Knowledgebase{})` and `Delete(&entity.Knowledgebase{})`;
  - every `IngestionTaskDAO` writer method and its callers;
  - `Save(`, and `Model(<var>)` on task values;
  - raw `UPDATE/DELETE` and `Table("ingestion_task"|"knowledgebase")`.
- **Kvrocks:** `IndexLockKey(`, `.Exclusive(`, `.Shared(`, `tenantLock(`, `holdTenant(`, `forkSettingsLock(`,
  `HoldRunLease(`, `GuardForkDocuments(`, `VGLocks(`, `VGFenceLocks(`, `VGDetachLocks(`.
- **What a missed site would look like:**
  - a lock suffix in a raw SQL string outside these forms;
  - a kb write through a generic helper whose `db` is a transaction under another name. This was checked only for
    `kbDAO.*(ctx, tx…)`; the residual is UNVERIFIED.

### 3.1 `knowledgebase`

| # | Site | Transaction and locks before it | After it, and waits |
|---|---|---|---|
| K1 | `lockAccessibleDatasetForUpdate` `internal/service/dataset/update.go:641-664`. FOR UPDATE at `:643`. The locking checker's `loadDatasets` repeats the FOR UPDATE on the same row (`internal/permission/database_source.go:1020-1023` via `update.go:654`) | Fork update pass tx `fork_routes.go:581` or upstream update tx `update.go:186-187`. Nothing is held before it | Profile FOR UPDATE (`fork_routes.go:601` → `fork_profile.go:325`), document configs (`fork_vision_settings.go:511`), `task` upserts. No Kvrocks acquisition inside the transaction (§3.6) |
| K2 | fork apply `internal/service/document/fork_apply_parser_config.go:95` | Own tx `:44`; documents FOR UPDATE `:49`; **`ingestion_task` FOR UPDATE `:82`** | Profile `:104`, configs `:146`. It refuses a non-terminal task before `:95` (`:86-91`) |
| K3 | non-fork apply `internal/service/document/document_apply_parser_config.go:53` | Own tx `:51`; first statement | Documents `:98`, then **`ingestion_task` `:113`** (kb before task). This is L18's "known exception" (`go_lab_rebase_prompt.md:934-938`); non-fork datasets only |
| K4 | `ensureKBFolder` `internal/service/document/document_upload.go:285` | Own tx `:282`; first statement | File rows |
| K5 | Plain kb writes in a transaction (X lock). Preceding locks are in the next column | `ingestion_task_service.go:352`: document FOR UPDATE `:333` first (`resetDocumentForRun`). `internal/service/document/document_crud.go:188`: document FOR UPDATE `:163`. `document_crud.go:426` (`InsertDocument` `:400-441`): document insert `:418`, then kb, then profile FOR UPDATE `:441`. `crud.go:727`: File `:670`, documents `:701`. `internal/admin/user_delete.go:1164`, `:1189`: `ingestion_task` `:813`. `internal/dao/connector.go:369`: documents `:353`. `fork_routes.go:353` (create). `fork_routes.go:759`, `update.go:470`, `fork_vision_settings.go:427`: kb already held. `document_crud.go:556`, `document_parse.go:596`, `internal/service/chunk/chunk.go:1874`, `:1909`: predecessors not read; INFERRED document → kb (`go_lab_rebase_prompt.md:928-929`) | None waits on Kvrocks |

### 3.2 `ingestion_task`

| # | Site | Transaction and locks before it | Then |
|---|---|---|---|
| T1 | `GetByIDForUpdate` ← `stopUnstartedTask` `ingestion_task_service.go:550` | own tx; nothing before | CAS `:563` |
| T2 | `GetByIDForUpdate` ← `ensureRunIdentity` `:1084` | own tx `:1079`; document FOR UPDATE `:1080` | log insert and `UpdatePipelineLogID(ctx, tx, …)` `:1115`; no kb |
| T3 | user delete `user_delete.go:813` (`lockDeletedTasks`, called at `:1082`) | row tx `:166`, retried on 1213 and 1205 (`:161`); documents deleted first (`:1070`) | Task delete `:1092`, then **kb DELETE `:1164` and counter UPDATE `:1189`** (L18 comment `:1073-1081`). A RUNNING or STOPPING task is refused after every batch is locked (`:819-820`, `:830-831`); the refusal reads kb names without a lock (`:673-674`) |
| T4 | fork apply `fork_apply_parser_config.go:82` | documents `:49` | **kb FOR UPDATE `:95`** |
| T5 | non-fork apply `document_apply_parser_config.go:113` | kb `:53`, documents `:98` | — |
| T6 | `IngestionTaskDAO.Delete` `internal/dao/ingestion_task.go:102-180` | own tx; unlocked read `:121` | `DELETE … WHERE status IN …` `:157-159`, then `MarkVisualGraphDue` (unlocked profile read, then `task` upsert, `visual_graph_ledger.go:164-177`); no kb |

**Completeness: every other `ingestion_task` write autocommits on `dao.DB`.** Every non-test caller of an
`IngestionTaskDAO` writer method passes `dao.DB`, except `:563` (T1) and `:1115` (T2):

- `ingestion_task_service.go:686`, `:831`, `:854`, `:898`, `:924`, `:943`, `:954`, `:963`, `:1261`;
- `document_parse.go:106`, `:551`.

No `Save(` or `Model(<task var>)` write was found. No raw-SQL write to `ingestion_task` was found.

**Outside runtime:** the lab-data importer writes `ingestion_task` rows inside its import transaction
(`internal/forkquery/labdata/importer.go:700-704`, located by grep), and a migration deletes rows
(`internal/dao/migration.go:403`, located by grep).

**Every runtime transaction that locks or writes an `ingestion_task` row is T1-T6, user delete's `:1092`, or the two
applies.**

**Stops run outside any transaction and reach the autocommits:**

- `internal/service/document/document_parse.go:821`, `:905`;
- `internal/service/document/document_ingest.go:32`.

CodeGraph listed only test callers of `RequestStopScoped`. The production call at `document_parse.go:821` was found
by grep (a CodeGraph miss).

### 3.3 `fork_dataset_profile`, `fork_document_config`, `task`

- **Profile FOR UPDATE** (`readProfileConfig` `fork_profile.go:241-260`, lock at `:244`):
  - `UpdateConfig` `:325` ← `fork_routes.go:601` (after K1) and migration `migration.go:1567`;
  - `LockProfileConfig` `:276` ← `fork_apply_parser_config.go:104` (after K2);
  - `SnapshotDocumentConfig` `:361` ← `InsertDocument` `document_crud.go:441` and migration `migration.go:1585`;
  - migration FOR UPDATE `migration.go:1545`.
- **Profile writes:**
  - `WriteVisionState` `fork_profile.go:208` (route tx);
  - `SetVisionSettings` `:73` (§4);
  - `DeleteByDataset` `:467-474` (after the kb DELETE, `crud.go:727-731`).
- **Document config FOR UPDATE** (`UpdateDocumentConfig` `fork_profile.go:396`), called from:
  - `fork_vision_settings.go:511` (route, after the profile);
  - `fork_apply_parser_config.go:146`;
  - `internal/service/document/fork_document_update.go:526` (`dao.DB`), `:584` and `:685`.
- **`task` locks:**
  - `task` FOR UPDATE `internal/ingestion/forkrun/enrichment_hold.go:68`, then `fork_resource_hold` FOR UPDATE
    (`enrichment_run.go:322-325`);
  - user delete `task` FOR SHARE `user_delete.go:1222` (last).
  - `task` is last in L18. No path was found that locks `task` and then `knowledgebase` or `ingestion_task`.
- **Not these tables:** the `knowledge_compile/scheduler.go` FOR UPDATE sites (`:290`, `:343`, `:359`, `:446`, `:574`,
  `:598`, `:721`) lock `knowledge_compile_dataset`.

### 3.4 Kvrocks locks

**Tenant index lock** `forkindex_ragflow_<tenant>` (`IndexLockKey` `forkrun/sidecar.go:117`; `SlotLock` in
`forkrun/slot_lock.go`):

- **Acquire.**
  - `Shared` `:52-79`: one slot is `hold` on the base key `:57`; more slots try them `:61` through `trySlot`
    `:85-103`, under the intent key.
  - `Exclusive` `:111-113` → `exclusiveSplit` `:118-159`: intent, then slots 0..MaxSlots-1 `:145-153`, then the
    intent is dropped `:154`.
- **Renew.** `lockSet.renew` `:187-217` (`Renew` `:204`; lapse at ttl − renewEvery → `errLeaseLost` `:209-212`).
- **Release.** `drop` `:237-247`; `release` `:251-265`, in reverse order.
- **Acquisition sites:**
  - Index call `sidecar.go:290` → `holdTenant` `:401-419` (Shared `:404`/`:408`, Exclusive `:417`). The order is the
    run lease, the large-source gate, the vision runtime lease (`:259-260`), then the tenant lock (`:72-80`).
  - Enrichment `enrich.go:332` (Exclusive), under the run lease taken at `fork_enrichment.go:128`.
  - Visual-graph `vgLease.acquire` `forkrun/visualgraph.go:360-405` (`exclusiveSplit` `:384`). It is handed to the
    gateway as the callback `Acquire: lease.acquire` (`:202`). The gateway invokes it from its HTTP handler; the
    callback chain is INFERRED.
  - Dataset update route `fork_vision_settings.go:268` (Exclusive, `forkSettingsLock` `:77-83`, 5 s wait
    `sidecar.go:122`), released by the `defer` at `:275`.

**Run lease** `forkrun_<doc>` (`lease.go:33-49`; `hold` `:67` → `holdSplit` `forkrun/vg_lease.go:149-189`):
acquire `:150`, renew `:173`, lapse → `errLeaseLost` `:175-176`, release `:182-187`. Sites:

- `leaseForkRun` `fork_document.go:333`;
- purge sweep `:434`;
- enrichment `fork_enrichment.go:128`, `:296`;
- marker `forkrun/enrichment_marker.go:151`;
- `GuardForkDocuments` `forkrun/purge.go:426`, `:493`, called from:
  - `crud.go:559`;
  - `internal/service/connector.go:1300`;
  - `document_crud.go:292`, `:357`;
  - `document_parse.go:436`;
  - `fork_document_update.go:303`;
- user delete through `HoldGuard` (`user_delete.go:582`).

**Per-dataset visual-graph keys** (`vg_lease.go:13-20`):

- `forkvg_<kb>`, the build lease: `VGLocks` `:56-62`; taken at `internal/ingestion/service/fork_visual_graph.go:280`
  (located by grep).
- `forkvg_fence_<kb>`, the publication fence: `vgFenceLock` `:77-83` via `VGFenceLocks` `:67`. Taken by:
  - `BumpPurgeTokenUnderFence` `purge.go:219`, followed by a new tx `:233`;
  - the sweep `fork_visual_graph.go:363`, `:469`, then a tx;
  - `crud.go:817`;
  - build mutations `vgBuildFenceLocks` `visualgraph.go:475`, under the tenant lock, then a read-only tx `:493-499`.
- `forkvg_detach_<kb>`, the detach mutex: `VGDetachLocks` `:87-93`, taken in `detachUnderMutex` `purge.go:267-268`
  inside every document purge (`:171`).
- `forkvg_bump_pending_<kb>`: a counter, not a lock (`:95-122`).

### 3.5 Does any path take `ingestion_task` before `knowledgebase`?

**Yes, two:**

1. **Admin user delete:** T3 `user_delete.go:813` → `:1164`/`:1189`.
2. **Fork apply-parser-config:** T4 `fork_apply_parser_config.go:82` → K2 `:95`.

Both follow L18 (`go_lab_rebase_prompt.md:903-905`; `fork_apply_parser_config.go:33-36`;
`user_delete.go:1073-1081`). No third runtime path was found (completeness basis in §3.2).

**Against D7's gate** (kb `FOR SHARE`, then the task `FOR UPDATE`):

- **A cycle needs:** the gate holds kb S and waits on the task X, while the other side holds the task X and waits on
  kb X.
- **Both paths refuse** a RUNNING or STOPPING task before their kb statement (T3 `:819-831`; K2 `:86-91`). So a cycle
  forms only when the gate's task row is already terminal: D7 table row 1.
- **Reachability (INFERRED):**
  - a running fork task becomes terminal under another writer only through a duplicate delivery after a run-lease
    lapse (W4), e.g. `TransitionTaskToRunning` STOPPING → STOPPED (`ingestion_task_service.go:302-318`) or a second
    worker's `markFailed`;
  - InnoDB breaks the cycle with 1213;
  - the gate retries through `backoff`;
  - user delete retries (`user_delete.go:161`);
  - the fork apply returns the error.
- **The non-fork apply** (K3/T5, kb before task) would cycle with a task-first gate only on the same kb row. It runs
  on non-fork datasets. INFERRED disjoint; it is the known L18 exception.
- **Task-first is L18's order (INFERRED).**
  - The fork route never locks `ingestion_task`. `refuseActiveForkRuns` is an unlocked count on `dao.DB`
    (`fork_vision_settings.go:245-254`).
  - `ensureRunIdentity` locks no kb.

**Per path named in the brief:**

- **Dataset update route.** Lock sequence:
  1. the first-pass tx: kb X `fork_routes.go:582`, then profile `:601`, then rollback `:778-780`;
  2. tenant lock `fork_vision_settings.go:268`;
  3. pass txs `:283` and `:293`, each with the same kb → profile → configs (`:511`) → `task` sequence.

  No `ingestion_task` lock.
- **Dataset delete** (`crud.go:540-765`). Lock sequence:
  1. run leases `:559`;
  2. purges `:564` (each takes `forkvg_fence_` and `forkvg_detach_`);
  3. fence bump `:577`;
  4. tx `:667`: File `:670` → documents `:701` → kb DELETE `:727` → profile `:731` → `task` `:739-751`.

  No `ingestion_task` statement, no tenant lock.
- **Ingestor run.** Sequence:
  1. run lease `ingestion_service.go:587`;
  2. `TransitionTaskToRunning` (autocommit) `:599`;
  3. `PrepareValidatedRun` `:650` → `resetDocumentForRun` tx: document `ingestion_task_service.go:333` → kb `:352`;
  4. `runner.Run`: `Index` `runner.go:1028` with no tx open;
  5. completion `:981`.
- **Enrichment.** Run lease `fork_enrichment.go:128` → `Claim` `:140` (its transactions inside the function,
  INFERRED) → tenant lock `enrich.go:332` → `Finish` `:173`. Its locks are `task` → `fork_resource_hold` only.
- **Visual graph.** Tenant lock (`vgLease`) → `forkvg_fence_` → read-only tx (`dao.ReadFence`: unlocked `findTask`,
  unlocked kb `Count`, `visual_graph_ledger.go:202-215`).
- **Task stop.** Autocommit only (§3.2).

### 3.6 Does any path hold a `knowledgebase` row lock while waiting for the tenant lock? (u7_design R4 open item)

**No path found.** At each tenant-lock acquisition there is no open MySQL transaction:

- **Route.** The first pass's transaction rolls back at `fork_routes.go:778-780` before `fork_vision_settings.go:268`.
- **Index.** `Runner.run` (`runner.go:352-534`) opens no transaction across `Index`. `CreateLedger`'s transaction
  (`forkrun/store.go:55-60`) is closed before it.
- **Enrichment.** `Claim` returns before `runForkEnrichment` `fork_enrichment.go:157` → `enrich.go:332` (INFERRED,
  §3.5).
- **Visual graph.** `vgLease.acquire` is a gateway callback (INFERRED, §3.4). The VG fence transaction opens after the
  tenant lock and reads kb without a lock.
- **The DONE gate** takes no Kvrocks lock.

**Residual UNVERIFIED:**

- the gateway's own SQL writes under the tenant lock (`forkindex.SQLStateStore`, `SQLTaskCheckpoint`);
- the gateway's call path to `vgLease.acquire`;
- the full body of `Claim`.

### 3.7 Other waits on the gate's locks (INFERRED; no cycle)

- **kb `FOR SHARE` against kb X.**
  - The gate waits while a route transaction holds the kb row. That transaction includes `EmbeddingModelID`,
    `renameDatasetFolder` and connector links (`fork_routes.go:715-777`).
  - K5 counter writes of the same dataset queue behind the gate's S lock.
  - 1205 → `backoff`.
- **SQLite drops the lock.** Unit tests run on SQLite (`internal/ingestion/testutil/helpers.go:29`, `:55-62`;
  `glebarez/sqlite`). Its `FOR` builder drops `clause.Locking` (`glebarez/sqlite@v1.11.0/sqlite.go:115-119`). A
  raw-SQL lock string would reach SQLite as written. Lock pins need MySQL.

## 4. RC-544: writers of `fork_dataset_profile.vision_settings`

**The fence** is `checkSettingsGeneration` (`sidecar.go:454-468`). It is called:

- before the tenant lock (vision ranges, `:274`, re-checked at `:283`);
- under the tenant lock (`:297`);
- in enrichment (`enrich.go:340-345`);
- in the visual-graph lease (`visualgraph.go:194-197`, `:392`).

**`visionSettingsGate`** (`sidecar.go:541-568`) records at `:554-555`. It does not re-check the fence.

**DSN** at HEAD (`internal/dao/database.go:331`): `charset`, `parseTime=True`, `loc=Local` only. There is no
`clientFoundRows`.

| # | Writer | Caller chain | Generations at the call site | Tenant lock |
|---|---|---|---|---|
| V1 | `SetVisionSettings` `fork_profile.go:68-81` (UPDATE by `kb_id` only; 0 rows means "no fork profile" `:77-79`), via `SQLStore.RecordVisionSettings` `forkrun/store.go:105-107` | **Index:** `runner.go:509` → `indexRange` → `visionAttempt` `:1040-1064` (`Record` closure `:1061-1063`) → `Sidecar.Index` `sidecar.go:237` → `newGateway` `:507` → `visionSettingsGate(vision)` `:536` → gateway hook `forkindex/visiongateway.go:234` (located by grep) | `IndexAttempt.SettingsGeneration`, `VisionGeneration` (`runner.go:57-79`, set `:1005-1009`). `newGateway` has `attempt` in scope, but the gate closure gets only `*VisionAttempt` (`sidecar.go:548`), which has no generation field (`runner.go:101-117`) | Held. A record happens only for an absent collection (`:554`). A shared hold needs `collectionReady`, which requires the collection and a record (`:440-449`). So a record runs exclusive or under the single-slot lock (`:403-405`, `:417`) |
| V1b | same | **Enrichment:** `enrich.go:210-215` (`Record` `:213-215`) → `VisionAttempt` `:329` → `visionSettingsGate` `:356` | `EnrichAttempt.SettingsGeneration` `:216`, `VisionGeneration` `:211` (from the verdict) | Exclusive `:332`; fence `:340` |
| V2 | `WriteVisionState` `fork_profile.go:200-210` (record and `settings_generation` in one UPDATE) | `applyInTx` `fork_vision_settings.go:444` ← `fork_routes.go:618` (second pass, `held != nil`) | Writes the next settings generation `:443`; may bump `vision_generation` `:426-434` in the same transaction | Exclusive `:268`, plus kb and profile X |
| V3 | `SetVisionSettings` | Lab-data importer `labdata/importer.go:655-661`, phase-1 transaction | none (import) | none |

- **No other non-test Go write** of the column (`git grep '"vision_settings"'`; the other hits are wire structs).
- **Migrations:** none write it. The column exists through the entity tag (`internal/entity/fork_profile.go:27`,
  AutoMigrate).
- **Visual graph:** binds no `Record`.

## 5. RC-545: `knowledgebase.pagerank` in Go

**Writers:**

| Writer | Anchor | Notes |
|---|---|---|
| Fork update `Updates(updates)` | `fork_routes.go:744-756`, `:759` | In the transaction under kb X (K1). The change is detected against the locked row (`:749`). `forkExtColumns` (`:388-406`) carries only `similarity_threshold` and `vector_similarity_weight` |
| Fork write-back | `fork_routes.go:840-861` | Autocommit after the commit, on a detached context with `forkPagerankWriteBackTimeout` (5 s, `:831`, `:841-843`). The statement is `UPDATE knowledgebase SET pagerank = old WHERE id = ? AND pagerank = <saved value>` (`:860`). It compares only the saved value; 0 rows logs "newer value stays" (`:849-851`) |
| Upstream update | `update.go:355-364`, `:470` | In transaction `:186`, under kb X |
| Lab-data import | `labdata/columns.go:218` (located by grep) | Creation |

`kbDAO.UpdateByID` with a map has one caller: `internal/service/dataset/metadata.go:175`, which writes `parser_config`
only.

**Store calls:**

- fork route `fork_routes.go:811-817`;
- upstream route `update.go:518-519`;
- both after their transaction returns, through `writeDatasetPagerankChunks` (`update.go:609-616`, 30 s bound).

**Does the store call run under any per-dataset serialisation?**

- **kb row lock (K1).** Spans the transaction only (`fork_routes.go:581-790`). No.
- **Tenant index lock.** Partial, and per tenant rather than per dataset.
  - It is held across the store call only on the vision path: `:268` to the `defer` at `:275`, around pass `:293`,
    which contains `fork_routes.go:814`.
  - It is not held on the non-vision path (`fork_routes.go:532`).
- **Per-dataset Kvrocks keys** `forkvg_<kb>`, `forkvg_fence_<kb>` and `forkvg_detach_<kb>` (`vg_lease.go:13-20`).
  The route takes none of them. No.
- **`knowledge_compile` `WithDatasetLock`** (`scheduler.go:334-350`, a row lock on `knowledge_compile_dataset`). Not
  used. No.
- **Run leases** are per document. No.

**Related (INFERRED, pre-existing):** a fork run stamps `in.KB.Pagerank`, read at run start, into each range's task
(`runner.go:1139`).

## 6. U6 purge

- **Explicit generation.**
  - `EnginePurger.purgeDocumentAt(ctx, tenantID, kbID, docID string, generation int64)` (`purge.go:114-198`) is
    unexported.
  - Its one caller is `PurgeDocument` (`:88-98`), which reads the current generation (`datasetVisionGeneration`
    `:102-112`; no row is an error).
- **What it deletes:** the whole document:
  - objects;
  - text rows;
  - vision points at `generation` plus the legacy points (`DeleteVisionDocumentPoints`
    `internal/engine/qdrant/vision_lifecycle.go:127-156`);
  - metadata;
  - the ledger, enrichment and purge-open rows (`purge.go:188-197`).
- **Locks it takes:** `forkvg_bump_pending_` and `forkvg_fence_` through `BumpPurgeTokenUnderFence` (`:152`, `:209-236`),
  and `forkvg_detach_` (`:171`, `:267-268`). It must run outside the gate transaction.
- **The `Purger` interface** has only `PurgeDocument(ctx, tenantID, kbID, docID)` (`runner.go:162`). The ingestor
  reaches it through `runner.Purger` (`fork_document.go:450`). U9 needs an exported entry with a generation
  (INFERRED).
- **Other explicit-generation calls:**
  - `VisionDocumentImageIDs` `vision_lifecycle.go:162`;
  - `SetVisionDocAvailability` `:209`;
  - `DropVisionCollection` `vision.go:354`;
  - `ListCollections` `vision.go:43`.
- **Prior-run purge at run start:** `runner.go:419-438` → `r.Purger.PurgeDocument` (current generation) when there is
  a prior ledger (`:424`) or a purge-open row (`:430`).

## 7. Tests U9 will touch

Counts are `git grep -o -h -w <name>` over `internal/**/*_test.go` (occurrences). Per-file numbers are
`git grep -c -w` (lines).

- **`runDocumentTask`: 57 occurrences**, all in `internal/ingestion/service`:
  - `run_task_test.go` 11, `execute_task_ack_test.go` 8, `ingestor_lifecycle_test.go` 7;
  - `execute_task_test.go` 5, `handle_and_execute_test.go` 5, `worker_dispatcher_integration_test.go` 5
    (`//go:build integration`);
  - `fork_admission_test.go` 4, `fork_document_test.go` 3, `redelivery_counter_test.go` 3;
  - `execute_memory_task_panic_test.go` 2, `real_consumer_pipeline_test.go` 2;
  - `nil_database_guard_test.go` 1, `worker_dispatcher_burst_test.go` 1.
- **`completeTask`: 10 occurrences.**
  - Per file: `complete_task_not_found_test.go` 3, `fork_enrichment_test.go` 4, `fork_redelivery_test.go` 2,
    `internal/ingestion/forkrun/enrichment_test.go` 1.
  - CodeGraph finds one call: `complete_task_not_found_test.go:51`. The rest are names or comments, not
    individually classified (UNVERIFIED).
- **`MarkCompleted`: 18 occurrences.**
  - Calls: `internal/service/ingestion_task_service_test.go:651`, `:673`, `:734`, `:1945`, and
    `internal/ingestion/task/pipeline_e2e_test.go:321` (`//go:build e2e`).
  - Comments only: `run_task_test.go`, `redelivery_counter_test.go`, `fork_enrichment_test.go`,
    `ingestor_lifecycle_test.go`, `execute_task_ack_test.go`.
- **No test references** these by name: `pendingEnrichment`, `pendingCompileEvents`, `clearPendingEnrichment`,
  `publishPendingEnrichment`, `stagePendingCompileEvent`, `completeOrSettle`, `settleToTerminal`.
- **DB:** `testutil.SetupTestDB` (SQLite) via `ReplaceDBForTest` (`run_task_test.go:17-18`). Lock clauses are no-ops
  there (§3.7).

## 8. INFERRED / UNVERIFIED

**INFERRED:**

- The reachability of the §3.5 cycle (it needs a terminal task row, i.e. W4).
- That the non-fork apply and the gate touch disjoint datasets.
- The task-first recommendation.
- That `errors.Is` sees through the wrapped `PermanentError` (§1.6).
- That a new stamp slot leaks on the panic path.
- The run-start `Pagerank` stamping (§5).
- The need for an exported purge entry with a generation (§6).
- The kb lock predecessors at `document_crud.go:556`, `document_parse.go:596` and `chunk.go:1874`/`:1909`.
- That `Claim`'s transactions are scoped inside the function.
- The gateway as the caller of `vgLease.acquire`.

**UNVERIFIED:**

- The gateway's SQL writes under the tenant lock.
- kb writes through generic helpers on a transaction under another name.
- Raw-SQL lock suffixes outside the forms swept.
- What happens to an unpublished enrichment row after a failed stamped purge.
- The classification of the `completeTask` test occurrences.
- Anchors marked "located by grep".
- No query was EXPLAINed and no test was run.

## Review r1 corrections (Neon, 2026-12-07; record `u9_enum_neon_r1.md`; ACCEPT WITH CHANGES)

These lines take precedence over the text above where they differ. The lead verified the load-bearing items in code.
- **§3.5 cycle precondition (Neon F2.1; lead-verified):** admin user delete refuses only RUNNING or STOPPING
  (`user_delete.go:819`), not CREATED or SCHEDULED. `createAndEnqueueWithKBCache` moves a FAILED or STOPPED row back to
  CREATED (`ingestion_task_service.go:892-894`). A run that was moved out of RUNNING and then reused by a retry can
  therefore meet user delete on a CREATED or SCHEDULED row, not only on a terminal one (INFERRED, W4-gated). This does
  not change the conclusion: the gate must lock the task row first, then `knowledgebase` (L18; the canonical rank
  table is `internal/dao/locktest/locktest.go:23-31`, enforced at `:166-172`).
- **§3.5 / §5 route passes (F2.2, F6.2; lead-verified):** pass `fork_vision_settings.go:283` runs with `held = nil`. It
  takes kb → profile → optional `MarkVisualGraphDue` (`fork_routes.go:628`), not `fork_document_config` or the
  enrichment mark. Only pass `:293` runs `applyInTx`. The tenant lock (`:268`) covers both passes. When the vision
  change disappears before pass 2, pass `:283` commits and runs the PageRank store call (`fork_routes.go:814`) and its
  write-back (`:815`, `:840`) under the lock.
- **§3.3 writers added (F1):** `ForkProfileDAO.Create` (`fork_profile.go:38`; via `fork_routes.go:357`,
  `labdata/importer.go:657`); `UpdateConfig`'s update (`fork_profile.go:347`); the user delete deletes
  (`user_delete.go:1199`, `:1208`, `:1211`); `DeleteByDataset` (`fork_profile.go:474`, via `crud.go:731`);
  `DeleteDocumentConfigs` (`fork_profile.go:478`, via `document_crud.go:572`, `connector.go:380`); and the second
  `task` → `fork_resource_hold` transaction `EnrichmentRows.Finish` (`enrichment_run.go:221-246`, `lockHolds` `:324`).
  None takes `knowledgebase` or `ingestion_task` after these tables (Neon, INFERRED).
- **§3.1 / §3.2 (F3):** K1 also re-locks the held kb row through `update.go:201` and `:221`. K5 adds `kbDAO.Create`
  (`fork_routes.go:344`) and upstream `CreateDataset` (`crud.go:278`). `TaskDAO.DeleteIngestionTasksByDocIDs`
  (`dao/task.go:99-105`) has no caller. The importer's task insert is `labdata/importer.go:710`.
- **§3.6 / §8 residuals closed by Neon (F3.3, not re-verified by the lead):** `EnrichmentRows.Claim` opens no
  transaction; `vgLease.acquire` is reached from `serveVisualGraphLease` with no open transaction; the gateway's SQL
  under the tenant lock is autocommit and touches neither `knowledgebase` nor `ingestion_task`.
- **§1.2 (F4):** once `markFailed` sets FAILED, `parseOutcome` (`forkrun/enrichment.go:434-443`) abandons an
  unpublished enrichment row instead of publishing it.
- **Anchors:** the §4 V1 hook call is `forkindex/visiongateway.go:241` (via `gateway.go:964`); `:234` is the nil
  guard. The §5 upstream update starts at `update.go:354`.
- Neon F7 (re-stamp the HEAD) is not applied: the file was written at `7d7c5a82d`, and `3fca0169e` only adds it. Neon
  matched the anchors at `3fca0169e`.
