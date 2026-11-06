# VG follow-up slice: unit plan (2026-11-05)

**r1** (`review_vg_unit_plan_r1.md`, gpt-6.1-sol, NEEDS FIXES, plan text only; D-a accepted): all findings folded and
checked against the code (F-A5a/b/c re-read at `purge.go:103-129`, `user_delete.go:85,93`,
`fork_vision_settings.go:166`).

**r2** (`review_vg_unit_plan_r2.md`, the final round under the cap). The reviewer said ACCEPT WITH RECORDED GAPS and
Codex said NEEDS FIXES; all findings are Low and plan text only. R2-1, R2-2, R2-3 and r1's F-Q1b are folded below. The
fold is **unreviewed**: it binds the implementers, and the diff review checks it against the code. Remaining risk: the
four folds, which are a regression only if the code departs from them. The pre-existing gaps are unchanged (design §10,
"Remaining risk").

Input: `vg_followup_design.md` v7.1, precedence **§10.1 > §10 > §9 (rows 7-8) > §8 (rows 3, 4, 5, Notes) > §7 > §6 >
§1-§3**. Handover R68. The plan adds no behaviour; where it has to choose between two readings of the design it says so
under "Plan decisions", for the review to confirm.

## Hard facts (verified this session in `/home/jo/rf/ragflow_go-vg` at c7303d015)

- Worktree `/home/jo/rf/ragflow_go-vg`, branch `feat/vg-followup`, fast-forwarded to c7303d015, CodeGraph re-synced. It is
  **not** bind-mounted into the lab; only the main checkout's `vision_sidecar/` is. Sidecar edits in the worktree are
  safe while ingestion runs.
- Production `/home/jo/rf/ragflow_p1` is read-only. Lab Qdrant `qdrant-go` has no host port; `localhost:6333` is
  production.
- Verification: Go `bash build.sh --test ./path/...`, then the binary's help for each changed mode. Sidecar `python3 -B`
  always, host pytest on named files only, `pyright --project vision_sidecar/pyrightconfig.lab.json`,
  `python3 -B vision_sidecar/vendor_tool.py verify`, the lab image's unittest suite.
- Lookup: CodeGraph CLI first; Serena `find_referencing_symbols` for method values and func fields; grep for literals.
  Impact analysis is each implementer's first step.
- Reviews: Codex **gpt-6.1-sol** only (`TIER: regular`), operator rule 2026-11-05.

Anchors (file:line in the worktree):
- `EnginePurger.PurgeDocument` `forkrun/purge.go:66`. Steps today: inventory read `:69`, image refs `:76-97`, **object
  removal `:102-106` (first change)**, text delete `:107-111`, vision delete `:112-116`, metadata `:117-125`, success
  transaction `:129-137` (task delete `:136`, `task_type IN ('', artifact_enrichment)`). Built at `purge.go:263`,
  `fork_document.go:114` and `admin/user_delete.go:459`, each as `EnginePurger{DB, Engine, Objects}`.
- Purger callers: `runner.go:298` (`Run`, when `Ledger` has rows, `:293-301`), `purge.go:386` (`Guard.Purge`),
  `fork_document.go:382` (`purgeForkDocument`). `Ledger` filters `task_type = ''` (`store.go:38-41`).
- Sweep: `forkPurgeCandidates` `fork_document.go:319` (SQL `:320-326`: ledger row `task_type = ''` JOIN `ingestion_task`
  FAILED/STOPPED; `AND d.id = ?` for the recheck `:328-331`), `sweepForkPurges` `:337`, `purgeForkDocument` `:365`
  (lease `:366`, recheck `:371`), `startForkPurgeSweep` `:288`, tick `forkSweepInterval` 30 s `:261`. Started from
  `ingestion_service.go:282`.
- Leases: `RunLocks` package var `lease.go:33` (the pattern for new lock factories); `hold` `lease.go:67` binds the wait
  and the hold to one context. Kvrocks: `NewLock(key, value, ttl, blockingTimeout)` `kvrocks/redis.go:1040`,
  `AcquireWithin` `:1092` (SET NX polled every 100 ms, no hand-off), `Renew` `:1121`, `Owned` `:1135`, `Release` `:1150`;
  `SetNX`/`Exist` return errors (`:502`, `:364`); `Set`/`Delete` return only bool (`:430`, `:976`).
- `entity.Task` `entity/task.go:22`: `id` varchar(32), `doc_id` varchar(32), `task_type` varchar(32), `progress`,
  `progress_msg`, `retry_count`, `digest`, `chunk_ids` (longtext); `update_time` is `*int64` ms from `BaseModel`. No
  free column for `ended`.
- S6 marker: `MarkEnrichmentDue` `forkrun/enrichment_marker.go:48` (upsert, `chunk_ids = {"revision": uuid}`),
  guarded writes `:149-150,173,187` (`WHERE id = ? AND chunk_ids = ?`), `DueMarkers` `:89`. The VG marker copies this.
- Ingestion-task removal: `IngestionTaskDAO.Delete(ctx, db, taskID, userID)` `dao/ingestion_task.go:101`, delete
  `WHERE id = ? AND status IN (… COMPLETED …)` at about `:146-158`; callers `service/ingestion_task_service.go:557`
  (`Remove`) and `:807` (`rollbackCreatedTask`). This is design R2-2's writer.
- Admin user delete: transaction `user_delete.go:93-95` → `deleteDatabaseRows` `:484`; ingestion-task ids `:576-585`,
  removal `:686`; `task` deletes `:692` (by id), `:695` (by doc_id). `deleteExternalData` `:226` runs **before** the transaction (call `:85`), deleting engine data per dataset.
- Dataset delete `service/dataset/crud.go:487`: `cleanupCtx` 5 min `:500`, guard `:506`, `Guard.Purge` `:511`,
  `deleteDatasetEngineData` only when documents exist `:544-546`, `DropDatasetVision` `:552`, transaction `:556`
  (`task` by id `:559`, by doc_id `:571`, knowledgebase row `:598`). It deletes no `ingestion_task` row.
- Dataset update (fork): `UpdateForkDataset` (`service/dataset/fork_routes.go`) → `updateForkDatasetPass` (update transaction `:481`,
  `UpdateConfig` callback `:501`) → `decideForkVision` (defined `fork_vision_settings.go:166`, called `fork_routes.go:510`) → `forksettings.VisionKeysChanged` (`forksettings/dataset.go:194`, key set
  `visionParserConfigKeys` `parser_config.go:183`). **No `visual_graph_*` key is compared anywhere today.**
  `markDatasetEnrichmentDue` (`fork_vision_settings.go:482`) runs inside the vision step's transaction.
- `visual_graph_enabled` in Go: read only by `forkquery/route/datasets.go:85`. The refusal is the sidecar's
  `admission()` (`vision_sidecar/canonical_plan.py:372`, `:431-432`); `admit_integration_test.go:82-110` expects it.
- Gateway: one `Attempt` per call (`forkindex/gateway.go:100`), route table matched in `serveQdrant` `:702`, route flag
  `enrichment` + `attempt.Enrichment` gate `:721`, mutations under `beginMutation` and `journalIntent`, forwarded by
  `forward` `:827`. Enrichment's lease route: `forkindex/enrichment.go:466,512`; its Python stand-in `GatewayLease` /
  `make_gateway_lease` `canonical_enrich.py:290-333`. Index call: `ProcessSidecar.Index` `forkrun/sidecar.go:158`
  (`CollectionLock` hold `:201`, settings fence `:206`). Sidecar budgets `canonical_bootstrap.py:219`, schema dispatch
  `canonical.py:490-494`, `check_source_name` `canonical.py:173`.
- The fork's build lease: `rag/visual_graph.py:1774-1800` (`RedisDistributedLock(f"visual_graph_build:{kb}",
  timeout=…, blocking_timeout=0)`, `acquire()`, `lock.lock.extend(ttl, replace_ttl=True)`, `lock.lock.owned()`);
  entry `run_visual_graph_for_kb` `:1970`; `TaskHandler._run_visual_graph` `task_handler.py:627`.
- Importer: `assertNoLabWork` `labdata/importer.go:1244` checks `ingestion_task`, `pipeline_operation_log`, `document`,
  `knowledgebase`; not `task`. Only caller `:1193`.
- Ingestor config: `IngestorConfig` `server/config/ingestor_config.go:40`, defaults `:107-110`, reads `:125`. No bool
  toggle exists yet.

## Plan decisions (for the review)

- **D-a `ended` lives in the build row's verdict JSON, not in a new column.** `task` is a shared table with no free
  column, and a column needs a `--migrate` with the app stopped. The verdict (`chunk_ids`) already carries
  `{due_revision, purge_token, snapshot_ms, owner}`. Adding `ended` and `built_through_ms` there changes nothing in
  §9 row 8 / §10: arming reads the row and writes it with `WHERE id = ? AND chunk_ids = <read>` (the S6 compare-and-set),
  so "reads and clears it in the same statement" holds as a compare-and-set. Every writer of the build row (arm, end,
  shutdown, stale reclaim) changes `chunk_ids` and writes with that compare-and-set. An arm whose count reaches
  `MaxRetries` writes the counted `retry_count` and `ended: exhausted` in the same compare-and-set and refuses; an arm
  that finds `ended: exhausted` counts nothing and refuses until new evidence resets the row (r1 F-Q1a). If the review rejects this, U1 adds the
  column and the deploy gains one `--migrate` step.
- **D-b R2-2's writer is `IngestionTaskDAO.Delete`**, inside its transaction, when the deleted row was COMPLETED and
  its dataset has a fork profile. The design's `dao/ingestion_task.go:139-149` is that delete.
- **D-c The VG-key compare is new code** (marker writer (c)): a `VisualGraphKeysChanged(stored, next)` beside
  `VisionKeysChanged`, over the `visual_graph_*` keys the fork's `parser_config` carries. It writes the marker in the
  update's transaction. It does not join the vision step: a VG-key change takes no tenant settings lock.
- **D-d The admin user delete stays in one unit (U7)**, the dataset-level row delete (P5) together with the R3-2 marker,
  because both edit `deleteDatabaseRows`. `deleteExternalData` runs before the transaction and deletes each deleted
  dataset's engine rows by dataset (`DropChunkStore`, review r1), so the `vg1` rows go with them and U7 needs no U3
  wipe; P5 pins that 0 `vg1` rows remain.
- **D-e Lease-route wire contract** (fixed here, so U8, U9 and U10 run in parallel). Paths are under the gateway's
  non-Qdrant prefix, as `lease` is for enrichment:
  - `POST vg-lease/acquire`: Go waits for `CollectionLock` within the request context (≤ `IndexBudget`); then the
    settings fence. 200 `{"acquired": true}`; 409 `{"reason": "contended"}` on a wait timeout; 409
    `{"reason": "settings"}` when the fence fails. The fork then raises; the outcome is recorded by U10.
  - `POST vg-lease/extend`: 200 while the KB lease and the `CollectionLock` hold are alive, else 409.
  - `GET vg-lease/owned`: 200 `{"owned": bool}`.
  - `POST vg-lease/release`: releases the `CollectionLock` hold; 200, idempotent.
  - The stand-in's HTTP timeout is `IndexBudget + 5 min` (R2-4).
  - Result of `fork-vg.v1` (U9 writes it, U10 reads it): `{"schema", "status": "ok"|"error", "error"?,
    "rows_by_family": {family: n}, "lease_lost": bool, "image_encodes": n}`.
- **D-f The sweep flag** is `IngestorConfig.VisualGraphSweep` (`ingestor.visual_graph_sweep`, default false). Only U11
  reads it. With the flag off nothing builds; purges still bump the token and detach, and markers still accrue.

- **D-g (amendment after U2, 2026-11-06) The build-mutation fence is a hook U10 supplies to the gateway.** `forkrun`
  imports `forkindex`, so U8's gateway cannot import U2's factories. U8 defines `VisualGraph.Fence func(ctx
  context.Context, forward func(context.Context) error) error` and calls it around each build mutation's forward; U8's
  pins use a fake hook (refusal ⇒ not forwarded and `superseded` recorded; a backend error ⇒ 502). U10 implements the
  hook: bump-pending > 0 ⇒ refuse; take the fence lock; `dao.ReadFence` in a new transaction (token == P, KB row
  exists); forward with a 90 s deadline; release. The gateway-side pins that need the real keys (bump-pending ⇒
  refused; the §10.1 row 4 mutation side; P25d's gateway half) move to U10. U8 no longer reads U2; U10 still does.
- **U4 lowers bump-pending right after the bump transaction commits** (step 4), not at the end of the purge, so the
  priority holds only across the wait it exists for (§10.1 row 1).
- **Done so far:** U1 `0204592df`; U2 `61f1e827c`, `4243f6b6e`, `f39689808` (`hold` delegates to `holdSplit`); U3
  `f61fd7682`, `61e9676b6`; U14 `4f16d929c`; U4 `569648b26`; U9 `1f0f026b4`, `9cc465678`.
- **Handed on by U9 (binding on U8 and U10):**
  - The request carries `task = {id (the build row), tenant_id, kb_id, task_type: "visual_graph", language,
    kb_parser_config}` beside D-e's fields; U10 builds it.
  - The vision slot is present exactly when `visual_graph_align_k > 0` or `visual_graph_text_vision_budget > 0`. TCM
    has `align_k` 8 and budget 2000, so it needs the slot. TCM's vision points are in the per-KB collection (49,996
    points); there is no legacy collection.
  - The result does not separate `contended` from `settings`: U10 records the 409 reason it sent.
  - Beyond D-e, U8 serves `/state/*` (the text-lexical fence the fork's insert and delete check), the per-KB and legacy
    vision collection-exists GETs, and the `settings.retriever` search after the delete.
  - Golden `internal/ingestion/forkindex/testdata/vg_point_fields.json`, 9 families. All entity families share one
    field set and all relation families share another, so U8 tells families apart by their discriminators
    (`knowledge_graph_kwd`, `visual_graph_kwd`, `available_int`, `entity_type_kwd` / `important_kwd`).
  - A dataset with `visual_graph_harvest` truthy ends the process with `visual_graph_harvest`; TCM has it unset.
- **Handed on by U6 (binding on U11):** dataset delete bumps the token under the fence and wipes `vg1` before its
  transaction removes the KB row. A build that arms on the new token in that window and finishes its last write
  before the KB row goes is demoted by `EndBuild` to `superseded` (dataset gone), and nothing else wipes its rows.
  Rule: when U11's `EndBuild` writes `superseded` and `ReadFence` reports the KB row missing, U11 calls
  `WipeVisualGraph` for that dataset (verify 0). Pin in U11. A fence refusal of dataset delete surfaces as HTTP 500,
  as any other cleanup failure does (§10 dropped the 409 contract).
- **Done since:** U5 `c52349ebd`; U12 `7410ac2ec`, `9315e22de`; U13 `d6cd4c228`; U6 `e87ed3839`, `2125ef4d5`
  (`forkrun.BumpPurgeTokenUnderFence` is the shared fenced bump); arch whitelist `a0e651993`.
- **U7 `b1a10b3f3`; lock-order fix `4c130e10f`.**
  - The visual-graph `task` writes come after every L18-ranked row, in admin delete and in dataset delete. Dataset delete
    first had them before the knowledgebase row, which inverted against the fork update (knowledgebase, profile, then
    marker). Both are pinned.
  - `IngestionTaskDAO.Delete` now refuses a task that completed between its read and its delete ("status changed"),
    so the marker cannot be lost in that race. For the diff review.
  - The VG key list is the fork `ParserConfig`'s 11 `visual_graph_*` fields, pinned against the vendored class.
- **U8 `fc5c2df51`, `3bf43c1c1`.**
  - Its API for U10 is in the U8 commit (`VisualGraphAttempt{KB, Token, Documents, Fence, Acquire, Extend, Owned,
    Release}`, `ErrVisualGraphSuperseded`, `Mutated()`, `Superseded()`).
  - Cross-check, read-only, on lab Qdrant (2026-11-06): all 314,126 production-built TCM `vg1` rows match the goldens
    exactly (field set, discriminators, `source_id` a list of non-empty strings, all three vectors present). The five
    families TCM holds: relations `adjacent`, `visually_similar`, `textually_similar`; entities `text_chunk`, `figure`.
    U8's fail-closed refusals of `""` sources and of vector-less rows therefore match no real row.
- **Open for the operator:** `visual_graph_neighbor_k` is read only at retrieval (`rag/nlp/search.py`), yet a change to
  it marks the dataset due, which means a 16 h rebuild for nothing. Design (c) says any `visual_graph_*` key, and the
  slice keeps that; narrowing it is a one-line change to the key set.
- **Handed on by U4:** every purge now writes the dataset's `visual_graph_due` row. U6 (dataset delete) and U7 (admin
  user delete) pin that it is gone afterwards.
- **U10 `dd5e0225d`, `9ed74ef8a`; U11 `1138c77e6`; U15 (contract and invariant text, rebase invariants L39, L40).**
  U11 reclassified two U10 outcomes as `superseded` (no retry, still due): a mutation refused while a purge waits to
  bump, and acquire's `settings` refusal. Stale reclaim: see the "As built" note under U11.

## Units

Each unit: one job, its input, its output, its failure state (what the unit does when its own step fails or comes back
partial), its pins (design cell → test), and the files it may touch. A dependency is drawn only where a unit reads
another's output.

### U1 VG ledger rows (`dao`, `entity`)
- **Job:** the three `task` row kinds and every function that writes or reads them.
  - Constants: `visual_graph_due`, `visual_graph`, `visual_graph_purging`; ids `xxh64("<kb>:visual-graph-due")`,
    `xxh64("<kb>:visual-graph")`, `xxh64("<doc>:visual-graph-purging")`.
  - `MarkVisualGraphDue(tx, kbIDs)`: the shared marker writer (R3-2). New revision; it writes only for datasets with a
    fork profile and never touches `digest`.
  - `BumpPurgeToken(tx, kb, docID)`: marker upsert with a new revision and a new `digest` token, plus the purge-open
    upsert on its stable id (R2-3, R3-6), in the caller's transaction.
  - `ReadFence(tx, kb) (token, kbExists, error)`.
  - `Due(db, kb)`: the marker exists, or a COMPLETED `ingestion_task` of the dataset has `update_time >
    built_through_ms`; no build row ⇒ due (R2-1).
  - `OpenPurges(tx, kb)`: purge-open rows of the dataset's documents (`doc_id IN (SELECT id FROM document WHERE kb_id = ?)`).
  - `ArmBuild(tx, kb, token, snapshotMs, owner)`: arm-time counting (§9 row 8 as §10 amends it). It counts the previous
    attempt retry + 1 when `ended` is empty or `failed`, clears `ended`, resets to 0 on new evidence (a marker revision or
    a completion after the last snapshot), **counts before it checks exhaustion** (§10.1 row 5), and refuses at
    `MaxRetries 3`. Compare-and-set on `chunk_ids` (D-a).
  - `EndBuild(tx, kb, owner, ended, progress)`: the terminal write, owner-guarded, in a transaction the caller opens
    **after** taking the fence lock (U11). **Publication fence:** a `success` is published only if the token still
    equals the armed `purge_token` and the KB row exists; otherwise it is written as `superseded` (r1 F-Q2d). On a
    published success it sets `built_through_ms = snapshot_ms` and deletes the marker iff its revision equals the armed
    `due_revision`.
  - `DeleteDatasetRows(tx, kbIDs)`: both dataset rows.
- **Input:** design §1, §6 R2-1/R2-3, §7 R3-2/R3-5, §8 row 3, §10 "Kept and amended", §10.1 row 5.
- **Output:** the functions above, used by U4-U7 and U11.
- **Failure state:** each function runs in the caller's transaction or in one of its own and returns its error. Nothing
  is written partly. A lost compare-and-set returns a typed `ErrBuildRowChanged`.
- **Pins:** P6's DAO half (`Due` true for a completion after `built_through_ms` with no marker), P21 (all cells: 3 shutdowns ⇒ not exhausted; crash ⇒ +1 once; `contended`/`superseded`/`success` ⇒ no
  retry; `failed` ⇒ +1 once; the third crash makes the next arm exhausted; an exhausted arm does not count again; new
  evidence resets), P22's DAO half, the marker-delete-iff-revision cell (P8's DAO half), P25a's DAO half (token moved
  ⇒ `EndBuild(success)` writes `superseded`, `built_through_ms` unchanged).
- **Touches:** a new file in `internal/dao/` and its test. No schema change (D-a).

### U2 VG Kvrocks keys (`forkrun`)
- **Job:** lock factories as package vars (the `RunLocks` pattern):
  - the KB lease `forkvg_<kb>` (`RunLeaseTTL`/`RunLeaseRenew`);
  - the fence lock `forkvg_fence_<kb>` (TTL 2 min);
  - the detach mutex `forkvg_detach_<kb>` (`blockingTimeout` 2 min, independent of the caller's deadline, §10.1 row 2);
  - the bump-pending key `forkvg_bump_pending_<kb>`: a **counter**, not an owner value, so two concurrent purges of
    one dataset cannot clear each other's priority (r1 F-Q1b). A purge does `IncrBy +1` and refreshes the 3 min TTL
    before it waits, and `IncrBy -1` when it is done or has failed. The gateway refuses while the value is > 0. A dead
    purge's increment lapses with the TTL. Errors are surfaced (`IncrBy`, `kvrocks/redis.go:674`).
  - A wait/hold-split lease helper, `holdSplit(waitCtx, holdCtx, lock, …)`: the wait is bound to `waitCtx`, renewal and
    cancellation (with `errLeaseLost`) to `holdCtx` (§8 row 5). `hold` stays as it is.
- **Input:** §2 V5, §8 row 5, §10 (2), §10.1 rows 1-2.
- **Output:** the factories and `holdSplit`, used by U4, U6, U8, U10 and U11.
- **Failure state:** a Kvrocks error is returned, never read as "free" or "absent". A missing client is an error, as
  `RunLocks` treats it.
- **Pins:** `holdSplit`: the wait ends with `waitCtx`; after acquisition, cancelling `waitCtx` keeps the hold; a lost
  renewal cancels the hold context with `errLeaseLost` (the P16 renewal cell's primitive half). Bump-pending: an `Exist`
  error is an error.
- **Touches:** a new file in `internal/ingestion/forkrun/` and its test.

### U3 Qdrant VG primitives (`engine/qdrant`)
- **Job:**
  - `DetachDocumentOwner(ctx, index, kbID, docID)`: the fork's detach, field for field
    (`document_service.py:951-1020`, read-only in ragflow_p1). It scrolls `kb_id ∧ field ∋ doc` (1,000 per page), then
    rewrites the remaining owners or deletes, **always through a filter `kb_id = kb ∧ id ∈ ids`** (the
    `connector.go:576` form, §10.1 row 3), then verifies the count per field.
  - `WipeVisualGraph(ctx, index, kbID)`: delete `kb_id ∧ visual_graph_kwd = vg1` and verify 0. `parseChunkCondition`
    does not accept `visual_graph_kwd`, so this is its own filter, not a widened condition. Used by dataset delete (R2-5,
    P4) and by the build's wipe (P10, P17).
  - Both are reached by type assertion, as `engineVision` is (V6).
- **Input:** §2 V6, §10.1 row 3, R2-5.
- **Output:** the two methods, used by U4, U6 and U10.
- **Failure state:** a scroll or write error returns before verification. A non-zero verification is an error. Both are
  idempotent and safe to re-run.
- **Pins:** P1, P2, P3 (primitive level, against the in-memory or recorded Qdrant test double the package already
  uses); §10.1 row 3: a wipe between the scroll and the rewrite ⇒ the row stays deleted; wipe verification 0.
- **Touches:** `internal/engine/qdrant/` (a new file and its test).

### U4 `PurgeDocument` reorder (`forkrun/purge.go`)
- **Reads:** U1, U2, U3.
- **Job:** the new step order.
  1. Reads first: inventory and image references (they change nothing).
  2. Increment bump-pending (U2).
  3. Take the fence lock, waiting at most 2 min (`blockingTimeout`).
  4. In a **new** transaction: `BumpPurgeToken`, then **commit**, then release the fence lock and decrement
     bump-pending (§10.1 rows 1, 4, 6).
  5. Object removal, text delete, vision delete.
  6. `DetachDocumentOwner` under the detach mutex, when the tenant collection exists.
  7. Metadata.
  8. The success transaction, which also deletes `visual_graph_purging` (R3-6).
  - `EnginePurger` gains no field: locks come from U2's package vars, as `RunLocks` does.
- **Input:** §10 (1)-(2), §10.1 rows 1-4 and 6, §6 R2-3, §7 R3-6.
- **Output:** the new `PurgeDocument`. Callers are unchanged.
- **Failure state:**
  - A fence-wait timeout, a bump-pending write error, or a failed `BumpPurgeToken` transaction (rolled back) releases
    the fence, decrements bump-pending and returns **before any change**.
  - Any later step's error returns with the purge-open row kept, so U5's sweep re-runs the purge.
  - A detach-mutex timeout is such a later error.
- **Pins:**
  - Change order: the bump + purge-open commit comes before the first object removal and the first engine delete.
  - P23: the fence wait fails ⇒ objects, rows and ledger unchanged; the vision delete fails after the text delete ⇒ the
    purge-open row stays.
  - P2b / P25b: concurrent purges of A and B on a shared row `[A, B]` (scripted interleaving) ⇒ the row is gone and
    neither owner comes back. Mutation check: without the mutex the pin fails.
  - P25c: the mutex is held past the deadline, with a deadline and with a deadline-free context ⇒ the purge fails and
    the purge-open row stays (the sweep half is U5's).
  - P25d: purge-side cells (bump-pending incremented before the wait; two concurrent purges keep it > 0 until
    both are done; the holder dead ⇒ TTL; the wait times out ⇒ an error and nothing changed).
  - P12: a VG-off dataset ⇒ the token still moves.
  - Existing `purge_test.go` cases updated to the new order.
- **Touches:** `forkrun/purge.go`, `forkrun/purge_test.go`.

### U5 Purge-open re-run (`service/fork_document.go`, `forkrun/runner.go`)
- **Reads:** U1 (the row type constant), U4 (its pins need U4's purge-open write and its success-transaction delete; r1
  F-Q3a).
- **Job:**
  - `forkPurgeCandidates` gains an **OR branch**: documents of fork-profile datasets that have a `visual_graph_purging`
    row, next to the existing ledger ∧ FAILED/STOPPED condition, not ANDed into its join (§10 / r6-8). The recheck at
    `:371` uses the same function.
  - `Runner.Run` purges when `Ledger` has rows **or** a purge-open row exists for the document (§8 row 4).
- **Input:** §8 row 4, §9 row 7 as amended by §10, §10.1 row 5.
- **Output:** the changed query and condition.
- **Failure state:** a query error leaves the sweep pass empty, as today. A vanished row ⇒ skipped, nothing changed.
- **Pins:**
  - r6-8: a failed delete-purge of a COMPLETED document, then the sweep ⇒ purged, row gone.
  - A purging row that vanished before the recheck ⇒ skipped, nothing changed.
  - §8 row 4: a purge fails on a document with no fork output, then a parse succeeds ⇒ the row is gone; the sweep then
    leaves counts and chunks unchanged.
  - P23's extension: a failed purge, then the sweep ⇒ the row is gone.
  - P25c's sweep half: after the mutex timeout, a sweep completes the purge and the row is gone.
  - P7: a failed tail, then the sweep purge ⇒ marker written, token moved.
  - `TestEnrichmentRowNeverMakesAPurgeCandidate` still passes.
- **Touches:** `service/fork_document.go`, `forkrun/runner.go` and their tests.

### U6 Dataset delete (`service/dataset/crud.go`)
- **Reads:** U1, U2, U3.
- **Job:** after the per-document purges (`:511`), even with no documents:
  1. under the fence lock, `BumpPurgeToken` with no document (marker only);
  2. `WipeVisualGraph`;
  3. in the existing transaction (`:556`), `DeleteDatasetRows` plus any purge-open row (R2-5, M4).
- **Input:** §6 R2-5, §2 "Dataset delete", §10.1 row 5's last cell.
- **Output:** the changed `deleteDataset`.
- **Failure state:** a fence or wipe error returns before the transaction. The dataset survives and a retry repeats the
  idempotent steps, as a failed `Guard.Purge` does today.
- **Pins:** P4 (with documents, with none, with a `vg1` row owned by no document); a dataset delete while a purge of one
  of its documents runs ⇒ refused before any change (the run lease, existing guard).
- **Touches:** `service/dataset/crud.go` and a test there.

### U7 Marker writers and the admin dataset-row delete (`dao/ingestion_task.go`, `admin/user_delete.go`, dataset update)
- **Reads:** U1.
- **Job:**
  - R2-2: `IngestionTaskDAO.Delete` calls `MarkVisualGraphDue` in its transaction when the deleted row was COMPLETED
    (D-b).
  - R3-2: `deleteDatabaseRows` calls it for every surviving dataset that loses a COMPLETED `ingestion_task`, and calls
    `DeleteDatasetRows` for the deleted datasets (P5, D-d).
  - (c): `VisualGraphKeysChanged` plus `MarkVisualGraphDue` in the fork dataset update's transaction (D-c).
- **Input:** §1 marker writers, §6 R2-2, §7 R3-2, §8 Notes.
- **Output:** three writer sites.
- **Failure state:** the marker write fails the enclosing transaction, so the delete or update does not commit and
  returns its error. That is the existing contract of each site.
- **Pins:** P5 (dataset rows gone, 0 `vg1` rows), P22, P24; (c): a `visual_graph_*` change ⇒ marker; an unrelated key ⇒ no marker; a non-fork-profile
  dataset ⇒ no marker.
- **Touches:** `dao/ingestion_task.go`, `admin/user_delete.go`, `service/dataset/fork_routes.go` (or
  `fork_vision_settings.go`), `forksettings/dataset.go`, and their tests.

### U8 Gateway `VisualGraph` attempt kind (`forkindex`)
- **Reads:** U1 (`ReadFence`), U2 (fence lock, bump-pending), U9 (the golden field sets).
- **Job:**
  - The attempt carries `VisualGraph{KB, Token, Documents}`.
  - Reads: index-mode reads on the tenant text collection, on the per-KB and the legacy vision collections, and
    `points/query/batch` on those.
  - Schema: index mode's checked routes, unchanged.
  - Delete: `points/delete {"points": ids}` only, where every id is retrieved and must be `kb_id = kb ∧
    visual_graph_kwd == "vg1"`.
  - Upsert: `kb_id = kb`, `vg1`, no `doc_id`, `source_id` ⊆ the documents, and a field set equal to one golden family.
  - Every vision-collection write is refused.
  - **Every build mutation:**
    1. refuse while bump-pending is > 0;
    2. take the fence lock;
    3. in a new transaction, `ReadFence`: the token equals P and the KB row exists;
    4. forward with a 90 s deadline, cancelled with the client;
    5. release.
    A token mismatch marks the attempt `superseded`. A forward that times out counts as a mutation and as a refusal.
  - It exposes `Mutated()` and `Superseded()` to U10.
  - The `vg-lease/*` routes call handler funcs that U10 supplies (D-e), as `LeaseAlive` does for enrichment.
- **Input:** §2 V9, V5 "Fence lock", §10.1 rows 1 and 4.
- **Output:** the attempt kind, its checks and routes.
- **Failure state:** a Kvrocks or SQL error during the fence check is a backend failure (502, recorded, not admitted).
  It never forwards on an unknown state.
- **Pins:**
  - P15 (every refusal), P15b (the fork's real delete with the graph populated and empty, the real upsert per family,
    schema with the collection existing and missing).
  - Bump-pending set ⇒ refused.
  - P25a's gateway half: token moved ⇒ refused and `superseded`.
  - P10's gateway half: a purge between two batches ⇒ the later batch is refused.
  - §10.1 row 4, mutation side: the token read runs in a transaction opened after the fence lock (the gate-side P11
    cell is U11's).
  - P25d's gateway half: back-to-back mutations ⇒ a pending purge gets the fence within one mutation.
- **Touches:** a new `forkindex/visualgraph.go` and its test; route-table entries in `gateway.go`.

### U9 Sidecar `fork-vg.v1` mode and the point goldens (`vision_sidecar/`)
- **Reads:** nothing Go-side (D-e fixes the wire).
- **Job:**
  - `canonical_vg.py`: the request (index mode's model slots; the vision retrieval model when `align_k > 0` or
    `text_vision_budget > 0`; scope `{tenant, kb}`; `gateway_url`; `settings`). Dispatch in `canonical.py`.
    `BUDGETS["visual_graph"] = 24 h`.
  - It runs `TaskHandler._run_visual_graph` → `run_visual_graph_for_kb`, unmodified.
  - It replaces `rag.utils.redis_conn.RedisDistributedLock` with a stand-in that admits only `visual_graph_build:{kb}`,
    with the surface `acquire()`, `release()`, `.lock.extend(ttl, replace_ttl=True)` and `.lock.owned()` over
    `vg-lease/*`, and an HTTP timeout of `IndexBudget + 5 min`.
  - Result per D-e.
  - First, check where TCM's vision points live (per-KB or legacy collection): read-only, lab Qdrant via its container IP.
  - **Goldens:** capture the per-family field sets from `_build_rows` → `_make_point` in the lab image (figure, text and
    cluster entities, each relation type) into one golden file under `internal/ingestion/forkindex/testdata/`, tested on
    both sides (the cross-boundary golden rule).
- **Input:** §2 V3, V8, V9 (goldens), R2-4.
- **Output:** the mode, the stand-in, the golden file.
- **Failure state:** a stand-in 409 raises in the fork as a failed `acquire()`/`extend`. An unknown lock key raises
  `SideEffectDenied`. Any exception becomes `status: error` with its text. The mode never retries.
- **Pins:** the stand-in refuses a foreign key; `acquire()` 409 ⇒ the fork's own raise; `owned()` false after a 409
  `extend`; budget entry present; the golden round trip (Python half).
- **Touches:** `vision_sidecar/canonical_vg.py`, `canonical.py` (dispatch), `canonical_bootstrap.py` (`BUDGETS`), a new
  `test_canonical_vg.py`, `CANONICAL.md` (the mode's section), the golden file.

### U10 Go coordinator `ProcessSidecar.VisualGraph` (`forkrun`)
- **Reads:** U2 (`holdSplit`), U3 (`WipeVisualGraph`), U8 (attempt kind, `Mutated`/`Superseded`, route hooks), U9 (the
  mode and its result).
- **Job:**
  - The call under the KB lease context the caller passes. `VisualGraphBudget = 24 h + 1 min`.
  - `vg-lease/acquire`: `holdSplit(requestCtx, buildLeaseCtx, CollectionLock(collection))`, then
    `checkSettingsGeneration` under it.
  - `owned`/`extend`: false once the hold context ends; the gateway then refuses writes (`sidecar.go:212` behaviour).
  - `release`, and release at the call's end.
  - Outcome:
    - `success`;
    - `superseded` (token moved);
    - `contended` (acquire timeout);
    - `failed`;
    - lease lost;
    - shutdown (the ingestor context ends). U10 only returns it; U11 writes `ended: shutdown` through `EndBuild`
      before it releases the lease (r1 F-Q3c).
  - The wipe rule: after `Mutated()` with any outcome except success, lease lost and shutdown, call `WipeVisualGraph`
    and verify 0; without mutations, no wipe.
  - No vision runtime lease (V10).
- **Input:** §2 V3, V4, V8, V10; §8 row 5; §7 R3-3; the state diagram in §1.
- **Output:** `VisualGraph(ctx, request, attempt) (Outcome, error)` for U11.
- **Failure state:**
  - A wipe failure is reported as `failed` with the wipe error, and the dataset stays DUE.
  - The sidecar process failing to start is `failed` with no mutation and no wipe.
  - A lost lease does no terminal wipe (another holder may be writing).
- **Pins:**
  - P16: released within the wait ⇒ proceeds; timeout ⇒ `contended`; held after `acquire()` returned, with the fence
    run under it; renewal lost ⇒ the next write is refused.
  - P17: a failure after the first mutation ⇒ wiped and verified 0; a lost lease ⇒ no wipe.
  - P9: a purge during the compute ⇒ first mutation refused, `superseded`.
  - P10's coordinator half: wipe, verify 0, no row names A.
- **Touches:** a new `forkrun/visualgraph.go` and its test; constants in `sidecar.go`.

### U11 Gate and sweep (`service`), behind the flag
- **Reads:** U1, U2, U4 (its P25a cell runs a real purge), U10.
- **Job:**
  - Own goroutine and ticker in the ingestor, started next to `startForkPurgeSweep` only when `VisualGraphSweep` is on.
  - Keyset cursor over the datasets with a fork profile.
  - The gate (§1): due, `visual_graph_enabled`, no active `ingestion_task`, no queued or running enrichment row, no
    unresolved S6 marker, then the KB lease.
  - Then the snapshot: under the fence lock, in a **new** transaction, no open purge (`OpenPurges`), `ReadFence`, then
    `ArmBuild`. Otherwise it releases the lease, logs the open purge and stays DUE.
  - Run U10, then `EndBuild`. For `success` only, it first takes the fence lock and opens a new transaction (the
    publication fence is U1's). Every other `ended` is written without the fence. The shutdown write runs on
    `context.WithoutCancel(ctx)` bounded to 10 s, because the ingestor context is already cancelled at shutdown
    (r2 R2-3).
  - VG off with the lease free, or the dataset gone ⇒ delete the marker.
  - Stale reclaim at budget + 1 h.
    **As built (U11, `1138c77e6`):** there is no timed reclaim. A row whose end was never written stays armed with
    `ended` empty; once the dead holder's KB lease `forkvg_<kb>` lapses (`RunLeaseTTL`), the next pass takes the lease
    and `ArmBuild` counts that empty end (+1), as for a crash. A live holder renews the lease, so no reclaim can race it.
  - Config field and default (D-f).
- **Input:** §1 gate and diagram, §2 V11, §6 R2-1, §7 R3-5, §8 row 3, §10 (1), §10.1 row 4.
- **Output:** the sweep.
- **Failure state:** any error before `ArmBuild` leaves the dataset DUE and untouched; it is logged, and the next tick
  retries. After arming, by U10's outcome:
  - `success`, `superseded`, `contended`, `failed` (any other error included) ⇒ `EndBuild` with that `ended`;
  - shutdown ⇒ `EndBuild(ended: shutdown)` before the lease is released;
  - lease lost ⇒ **no terminal write** (another holder may be writing); `ended` stays empty and the next arm counts it;
  - a crash ⇒ nothing written; the same.
  If `EndBuild` returns `ErrBuildRowChanged`, the row was re-armed or deleted: nothing more is written and it is
  logged. Any other `EndBuild` failure (rolled back on an unchanged row) is logged; the row stays armed and the stale
  reclaim counts it (r1 F-Q4a, r2 R2-2).
- **Pins:** P6's sweep half (a build starts), P8, P11 (open purge ⇒ no snapshot, logged; after success ⇒ snapshot),
  the §10.1 row 4 gate cell (a gate transaction opened before the fence is acquired is not reused; the reads run after
  the purge's commit and see the row; r1 F-Q2c), P25a's publication cell (token moved during the build ⇒ `superseded`,
  DUE), P25a's graph clause (the token moves after the build's last write: U10 returns success with no wipe,
  `EndBuild` writes `superseded`, and the graph holds no row owned only by the purged document; r2 R2-1), 3 graceful
  restarts on the real shutdown path ⇒ not exhausted, lease lost ⇒ no terminal write, P13 (each gate condition), P14,
  P21 end-to-end with a fake U10, flag off ⇒ no goroutine.
- **Touches:** a new `service/fork_visual_graph.go` and its test, `ingestion_service.go` (start), `ingestor_config.go`.

### U12 `source_name` (V12) (`vision_sidecar/canonical.py`)
- **Job:** `check_source_name` admits `/`. `\`, NUL, control characters, `.`/`..` and names over 255 bytes stay refused.
  Trace the Docling `/tmp/docling` basename-collision claim and record it (INFERRED → traced or refuted).
- **Input:** §2 V12. **Output:** the check and the trace note. **Failure state:** none beyond the test.
- **Pins:** P19. **Touches:** `canonical.py`, its test.

### U13 Admission and the moved sample refusal
- **Job:**
  - `admission()` no longer refuses `visual_graph_enabled` (P20); update `admit_integration_test.go:82-110`.
  - Move the Go tests that use `visual_graph` as the sample refusal to `raptor` (the E4 list plus N4,
    `chunk_reparse_test.go:172,234`).
- **Input:** §3 P20 and the paragraph below §3. **Output:** the changed refusal set and tests. **Failure state:** none.
- **Touches:** `vision_sidecar/canonical_plan.py`, its test, the Go tests named.
- **Note:** this is what lets VG datasets parse. It ships only with the whole slice (U4 must be live first); deploy
  order is the merge, not this unit.

### U14 Importer `assertNoLabWork` (F7)
- **Job:** add `task` with `doc_id IN <kbs> OR doc_id IN <docs>`. **Pins:** P18. **Failure state:** refusal, nothing
  deleted (as today). **Touches:** `labdata/importer.go` and its test.

### U15 Contract and invariant text (last)
- **Reads:** every unit's merged code.
- **Job:**
  - `CANONICAL.md:314` (and the stale `:1654`).
  - `go_lab_rebase_prompt.md:1144,1300,1477,1743,2116`.
  - The stale comment at `purge.go:32-37`.
  - Register entries for the pre-existing defects: the fork's detach race; a partial graph after a lost lease (M7);
    the nav cascade gap (N2). Check RC-116/RC-117 first so nothing is entered twice.
  - Each line describes the merged code, so this unit runs last.
- **Touches:** docs, plus the comment at `forkrun/purge.go:32-37` (r1 F-Q2g).

## Dependencies and order

```
U1 ─┬─> U4, U5, U6, U7, U8, U11
U4 ───> U5, U11
U2 ─┼─> U4, U6, U10, U11
U3 ─┴─> U4, U6, U10
U9 ───> U8 (goldens), U10
U8 ───> U10 ───> U11
U12, U13, U14: no dependency
all ──> U15
```

Waves: **W1** U1, U2, U3, U9, U12, U13, U14 → **W2** U4 before U5; U6, U7, U8 → **W3** U10 → **W4** U11 → **W5** U15.

Execution rule: Go units run **one at a time** in `/home/jo/rf/ragflow_go-vg`, because concurrent `build.sh` runs share
the build tree. Sidecar units (U9, U12 and the Python half of U13) also run one at a time, because U9 and U12 both edit
`vision_sidecar/canonical.py` (r1 F-Q3b). One sidecar unit may run at the same time as one Go unit; those files are
disjoint. Each unit commits on `feat/vg-followup` before the next one starts. A unit that fails goes back
alone with its UNIT / VERDICT / REASON / EVIDENCE / SCOPE record; passed units are not redone.

## Implementer brief (each unit)

Open with the hard-facts block above, then:
1. impact analysis of every symbol the unit changes (CodeGraph impact/callers; Serena for method values), listed in
   the report;
2. the unit's design cells;
3. pins first, then each pin mutation-checked: break the code and show that the pin fails;
4. the verification commands;
5. a report with "Impact checked", the pins and their mutation results, and the commands' output.

No unit changes code outside its "Touches".

## After the units

1. Diff review (sol, `TIER: regular`), including §10.1 against the code.
2. Deploy with the flag off. No `--migrate` is needed under D-a.
3. §4 acceptance (CollectionLock hold ≤ 1 h; a timed-out Qdrant write does not land after `verify 0`; 0 image encodes;
   counts by family vs 317,399).
4. The flag-on test: the throwaway dataset first, then one TCM document.
5. P5 from A0.

## Impact checked (this session)

CodeGraph callers in the worktree: `PurgeDocument` (10 call sites: 9 tests, `runner.go:298`; plus `Guard.Purge`
`purge.go:386`, `purgeForkDocument` `fork_document.go:382`), `forkPurgeCandidates` (sweep, recheck, 2 tests),
`purgeForkDocument` (sweep), `assertNoLabWork` (`rollback`), `deleteDatasetEngineData` (`deleteDataset`, 1 test),
`deleteDatabaseRows` (`deleteUserData`, 1 test), `hold` (`HoldRunLease`, `HoldLease`, `Index`, `Enrich`, 2 tests),
`IngestionTaskDAO.Delete` (`Remove`, `rollbackCreatedTask`, 2 tests), `MarkEnrichmentDue` (`WriteParserConfig`,
`markDatasetEnrichmentDue`), `NewLock` (5 production sites). `checkDelete`/`checkUpsert` have no static callers (route
table method values); U8 runs Serena on them first.

## Diff review (2026-11-06, sol, two rounds; operator rule: at most two)

- **Round 1** (`review_vg_diff_A_r1.md` purge/ledger, `review_vg_diff_B_r1.md` build path): SHIP WITH FIXES. Fixed, one
  commit each, every pin mutation-checked; full `./internal/...` 148 packages pass:
  - B-F1 (High): a build armed on the empty purge token was refused by the gateway, so a never-purged dataset (TCM)
    could never build. `e5b3136d3`.
  - B-F2: a build mutation now waits 15 s for the fence and has one 40 s deadline for the token read and the forward
    (55 s, below the fork client's 60 s, pinned against the Python literal). This replaces the 90 s in U8/U10 above.
    `ba44a351d`.
  - A-F2/A-F3: every fenced transaction is bounded at 30 s. `957715d5d`.
  - A-F1: admin user delete locks the ingestion tasks it deletes before reading their statuses. `37c866947`.
  - A-F4: dataset delete wipes `vg1` again under the fence after its commit. `0347fc9dc`.
- **Round 2** (`review_vg_diff_r2.md`, final): SHIP WITH RECORDED GAPS. Recorded, binding on the next step, not fixed:
  - R2-1 (pre-existing remainder): the 30 s bound does not cover the MySQL COMMIT. L39's wording is corrected.
  - R2-2 (small regression from B-F2): the 15 s + 40 s split is fixed rather than adaptive. A forward that takes
    40-55 s on a free fence now fails, and a 15 s wait behind a stalled purge bump ends `failed` (retry + 1, wipe),
    not `superseded`. Liveness only.
  - R2-3: if the post-commit wipe of a deleted dataset fails, it is logged and never retried. The orphaned `vg1`
    rows are not served.
  - R2-4 (suspected): a member parse that completes while admin delete holds its row lock updates 0 rows, so the
    surviving dataset gets no marker although its chunks landed. Lab VG behaviour, not a production defect.
- **Also recorded:**
  - A pre-existing lab lock-order inversion: `ensureRunIdentity` locks document, then ingestion_task
    (`internal/service/ingestion_task_service.go:932-936`); user delete takes them the other way. MySQL detects the
    deadlock (1213).
  - No caller-level fence-refusal tests for connector rebuild, reparse, document delete, keep-file delete or PATCH
    Reset.
  - Dataset delete can take about 2.5 min more after its commit when the fence is contended.

