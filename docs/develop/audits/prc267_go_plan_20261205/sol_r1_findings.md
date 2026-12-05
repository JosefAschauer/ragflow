# P-RC267 Go plan r1b: review round 1 findings (2026-12-05)

Reviewer: codex gpt-6.2-sol (profile: default; codex 0.174.0, read-only, exit 0). Each Codex finding was checked by
the reviewing agent against the code; citations not opened by the agent are marked "Codex-cited". Severities marked
"adjusted" differ from Codex's. Findings
marked [agent] were found by the reviewing agent during verification, not by Codex.
Plan under review: `PLAN.md` at HEAD `ac53108c1`. Prod reference `55f918263`.

## Findings

### P1. ErrVisionGenerationChanged is swallowed by completeTask's backoff retry [agent; Codex F6 names the same need]
- SEVERITY: High
- UNIT/DECISION: D7 / U9
- VERDICT: REVISE
- REASON: `completeTask` wraps `completeOrSettle` in `backoff.Retry(..., WithMaxTries(3))`; cenkalti/backoff v5
  retries every error that is not a `*backoff.PermanentError`. U9 keeps that retry for lock errors but never exempts
  the mismatch from it. If attempt 2 runs `MarkCompleted` first, the FAILED task gives a terminal transition error,
  `settleToTerminal` sees FAILED and returns nil, so `completeTask` returns nil and `runTask` logs "Task completed.",
  writes a DONE pipeline log and publishes the compile and enrichment events: the hooks D7 says are skipped. If the
  gate re-checks first, the outcome depends on how its second FAILED write's transition error is mapped, which the
  plan does not specify.
- EVIDENCE: `internal/ingestion/service/ingestion_service.go:1014-1019` (Retry, 3 tries), `:1025-1032`, `:1064-1065`
  (FAILED -> nil), `:981-990` (nil -> hooks); `~/go/pkg/mod/github.com/cenkalti/backoff/v5@v5.0.3/retry.go:98-101`;
  PLAN.md:264-268, :307.
- SCOPE: D7/U9 text: the mismatch is `backoff.Permanent(...)` (lock errors stay retried); the locking read and the
  task CAS share one SQL transaction (Codex). U9 pin cell: mismatch, then the retry path; no hook published.
- STATUS: VERIFIED (retry semantics and settle path read); attempt-2 behaviour depends on unwritten gate code

### P2. Query and probe have no slot for `get_vision_generations` (Codex F1)
- SEVERITY: High
- UNIT/DECISION: D3 / U4-U5
- VERDICT: REVISE
- REASON: Prod's `Dealer._vision_collection_names` calls `KnowledgebaseService.get_vision_generations(kb_ids)`, a
  separate strict SELECT, not a `KbRow` read. Query and probe install only `get_by_id`/`get_by_ids` over the frame
  rows and deny SQL, so adding the key to `KB_FIELDS` does not answer this call: after R2 every query and probe
  retrieval fails closed. D3's "no adapter for query and probe (they read the frame)" is wrong.
- EVIDENCE: prod `rag/nlp/search.py:283-300` (`:294`); `vision_sidecar/canonical_query.py:529-555`
  (`install_kb_adapters`, shared with answer at `canonical_answer.py:342`); PLAN.md:174.
  The enumeration's own row says so (`prc267_go_enum_20261205/ENUMERATION.md:120`: "`get_vision_generations`: not
  adapted. Query mode denies the DB (`canonical_bootstrap.py:768-770`)"); `configure` (`canonical_query.py:605-615`)
  does not replace the name builder.
- SCOPE: D3 table + U4: a `get_vision_generations` adapter over the bound frame rows (query, probe); a pin for a
  gN retrieval through query and probe. Side effect to state: `install_kb_adapters` is shared with answer mode, so
  adding the adapter there also moves answer off the live column (see P4), which narrows D2's "forced by R2-1d"
  argument to the import mapping and prod parity.
- STATUS: VERIFIED

### P3. G2/G5 stamp source and re-stamp writers are incomplete (agent + Codex F5; adjusted to Medium)
- SEVERITY: Medium
- UNIT/DECISION: D2 / D3 / U3
- VERDICT: SHIP WITH FIXES
- REASON: Safety needs the vision value never read earlier than the settings value it is fenced with. The plan names
  only `runner.go:300` (JOIN) and `rearmRow`. Missed:
  - Enrichment's fence value is `EnrichmentVerdict.SettingsGeneration` (JSON in `task.chunk_ids`), written by the
    parse output, by `EnrichmentBackfill.queueSource` from its own profile read, and moved to the live value by
    `EnrichmentRows.Finish` on requeue and by the hold release (`settingsGenerationOf`). D2 stamps G2's column, D3
    says enrich uses "the attempt's snapshot read", and prod names enrichment writes from the queued task's stamp
    (Codex-cited: prod `task_handler.py:763-771`, not re-read). As written (attempt-start read, after the verdict's S
    was taken) the order is safe; the defects are that D2 and D3 disagree, the G2 stamp and `rearmRow`'s re-stamp have
    no consumer, and "under the same rule" has no statement to join (enrichment's S is in the verdict JSON, not a
    profile read). If an implementer instead takes the G2 stamp as the name source, the two requeue paths pair S+1
    with a pre-bump N: the fence passes and group points go to a generation no search reads.
  - G5 is one stable row per dataset re-armed by `ArmBuild`/`writeBuild`; a stamp added only to the insert leaves a
    re-armed build on its old stamp. `VisualGraphInput` takes `SettingsGeneration` from its own profile read while
    the `kb` it receives was read earlier by its caller.
- EVIDENCE: `internal/ingestion/forkrun/enrich.go:48-50,181,206-207,330`; `enrichment_run.go:204-211`;
  `enrichment_hold.go:50-58`; `enrichment.go:296-322,809-821,953-955`; `internal/dao/visual_graph_ledger.go:297-347`;
  `internal/ingestion/forkrun/visualgraph.go:101-122`; PLAN.md:154-162, :171-173.
- SCOPE: D2/D3/U3: one stated source per mode; the full writer list of each fenced value (parse output, queueSource,
  Finish requeue, hold release, rearmRow, ArmBuild insert and re-arm); U3 pin cells for requeue, hold release and VG
  re-arm across a bump.
- STATUS: VERIFIED (sites read); the loss scenario is conditional on a branch the plan does not take

### P4. Answer mode's live generation read can name a generation the registry refused (Codex F2; adjusted High -> Medium)
- SEVERITY: Medium
- UNIT/DECISION: D3 / U5
- VERDICT: SHIP WITH FIXES
- REASON: Answer reads `get_vision_generations` live on the narrowed ORM, while Go registers the name from its own row
  read. A bump between registration and the SELECT makes Python ask for gN+1, which the gateway refuses
  (`RefusalCollection`) before any exists check. D3's "empty result, not an error" holds for query/probe only.
  Adjusted: a bump needs 0 points and no active run, so this is a rare transient turn error, not data loss.
- EVIDENCE: `internal/forkquery/gateway.go:159-163`; `vision_sidecar/canonical_answer.py:342`; prod
  `knowledgebase_service.py:495-500`; PLAN.md:181-182.
- SCOPE: D3/U5: answer reads the generation from the frame (the P2 adapter, shared through `install_kb_adapters`) or
  the plan states and pins the error; a pin for a bump between registration and the answer lookup.
- STATUS: VERIFIED (gateway refusal and live read read; prod `knowledgebase_service.py:493-500` re-read)

### P5. In-place changes must keep updating the vision record (Codex F3; adjusted High -> Medium)
- SEVERITY: Medium
- UNIT/DECISION: D1 / U7
- VERDICT: SHIP WITH FIXES
- REASON: D1 specifies the bump clearing the record and reduces the plan step to "the count and the refusals"; it
  does not say an accepted in-place change (quantization on a non-empty collection, sparse off->on) still writes
  `steps.record = want`. The run compares requested settings to the record, so a literal reading saves the change
  and then refuses every later parse. Adjusted: the plan deletes only `drop`/`wipe`/`quantize`, so this is an
  omission, not a stated deletion.
- EVIDENCE: `internal/service/dataset/fork_vision_settings.go:449-463`; `internal/ingestion/forkrun/sidecar.go:592`;
  PLAN.md:128-137.
- SCOPE: D1/U7 text; U7 pin: quantization change and sparse off->on with points, then a parse succeeds.
- STATUS: VERIFIED (record write and run compare read)

### P6. The bump matrix omits prod's legacy count and the inert branch (agent + Codex F4)
- SEVERITY: Medium
- UNIT/DECISION: D1 / U7
- VERDICT: SHIP WITH FIXES
- REASON: Prod refuses a model change (step 2) and an S2 change (step 3) on current **plus dataset-filtered legacy**
  points; only the bump test (step 4) ignores legacy. The plan speaks of "the exact count of the current generation"
  and has no legacy cell; the lab's legacy sparse wipe being deleted makes this the only guard for legacy points.
  The existing Go count is whole-collection, so the legacy count needs a `kb_id` filter. Prod's step 0
  (`_vision_off_change_is_inert`: vision off before and after, only quantization/stages differ) does nothing; the
  plan bumps there.
- EVIDENCE: `trace_lock_and_prod_bump.md:36-41`; prod `dataset_api_service.py:413-477`;
  `internal/service/dataset/fork_vision_settings.go:369,441-448`; `internal/engine/qdrant/vision.go:214`;
  PLAN.md:113-118, :338.
- SCOPE: D1/U7 text and pins: current=0 with legacy>0 for model and S2 (refused), another V7 input (bumps);
  vision off->off quantization-only (no bump).
- STATUS: VERIFIED against trace A1 and `vision.go:214` (unfiltered exact count); prod `dataset_api_service.py`
  Codex-cited, not re-read

### P7. Unit edges and the U11b environment (Codex F8)
- SEVERITY: Medium
- UNIT/DECISION: §3 (U4, U5, U6, U11b, U12)
- VERDICT: SHIP WITH FIXES
- REASON:
  - U11b runs the worktree binary against the lab stack before U12's `--migrate`; U1's start-time `require...`
    refuses an unmigrated DB, and the lab stack binds the main checkout's `vision_sidecar`, not the worktree's.
    U11b cannot run as written.
  - U4 owns the cross-boundary frame golden but `FrameKB` is U5's; the producer and consumer must land together.
  - `DBStore.knowledgebases` uses an explicit SELECT list; without `k.vision_generation` both query carriers get 0
    silently. U5 does not name it.
  - U6 reads the current generation from the row but its Needs column omits U1 (the order line hides it).
- EVIDENCE: `internal/forkquery/route/store.go:104-110`; `docker/compose.go-app.yml:36,116`; PLAN.md:299-313.
- SCOPE: §3 table: U11b's environment (migrated DB, matching sidecar mounts) or its move after a migrate step; merge
  or re-edge U4/U5 for `FrameKB`; name the projection in U5 with a gN pin; U6 needs U1.
- STATUS: VERIFIED (projection and mounts read; U1's require is the plan's own text)

### P8. A crash after the FAILED commit leaves stamped points without a cleanup path (Codex F6; adjusted High -> Low)
- SEVERITY: Low
- UNIT/DECISION: D7 / U9 / U6
- VERDICT: SHIP WITH FIXES (record the gap)
- REASON: If the process stops after FAILED commits, or the stamped purge fails, later purges use the current
  generation and the next run deletes the old ledger, so D7's "that case already purged them" is false. Adjusted:
  generations only increase and searches name only the current one, so the residue is an unsearched leak that
  dataset delete's list-and-drop removes; the same class as the D6 W4 gap.
- EVIDENCE: `internal/ingestion/service/fork_document.go:387`; `internal/ingestion/forkrun/purge.go:147`;
  PLAN.md:269-275.
- SCOPE: D7 text (correct the claim; list the residue under §5), or purge before the FAILED write.
- STATUS: VERIFIED (purge candidates and ledger delete read)

### P9. U1's GORM type differs from prod's DDL (Codex F7; adjusted Medium -> Low)
- SEVERITY: Low
- UNIT/DECISION: U1
- VERDICT: SHIP WITH FIXES
- REASON: Prod declares both columns `IntegerField` (MySQL `INT`); U1's untyped `int64` maps to `BIGINT`, so the
  plan's "same name and DDL as prod" is not what the tag produces, and AutoMigrate owns the shared entities.
- EVIDENCE: prod `api/db/db_models.py:1322,1480`; PLAN.md:154, :299; precedent `internal/dao/migration.go` (the
  settings_generation ALTER uses `bigint`, a Go-only column).
- SCOPE: U1 tag (`type:int`) and ALTER agree; a U1 pin on type, nullability and default after a second migrate.
- STATUS: VERIFIED (prod model lines read); the AutoMigrate type-drift effect is Codex-cited

### P10. The failure branch the gate reuses leaves the pending compile event behind [agent]
- SEVERITY: Low
- UNIT/DECISION: D7 / U9
- VERDICT: SHIP WITH FIXES
- REASON: On a `completeTask` error `runTask` clears only the pending enrichment; `clearPendingCompileEvent` runs
  only on the pipeline-error path. Every gate mismatch then leaves an entry in `pendingCompileEvents` for the life of
  the process (pre-existing for transient errors).
- EVIDENCE: `internal/ingestion/service/ingestion_service.go:981-984` vs `:935-936`, `:1370-1374`.
- SCOPE: U9: clear it on that branch; one assertion in the hook-spy cell.
- STATUS: VERIFIED

### P11. U9 does not name the stamp's carrier to completeTask or a no-stamp rule [agent]
- SEVERITY: Low
- UNIT/DECISION: D7 / U9 / §4
- VERDICT: SHIP WITH FIXES
- REASON: `completeTask(ctx, taskID)` sees no `forkrun.Output`; run-to-completion hand-offs today go through per-task
  maps. The pins have "a non-fork document is untouched" but no cell for a fork document whose run left no stamp;
  without a rule the gate either fails open or fails a good run. D2's last bullet also says the gate "reads the run's
  G1 ledger stamps" while D7 says it selects no `task` rows; one of them is stale.
- EVIDENCE: `internal/ingestion/service/ingestion_service.go:930-990,1014`; `fork_enrichment.go:49-61`;
  PLAN.md:251-253, :340.
- SCOPE: D7/U9 text (and D2 :164) and one U9 pin cell.
- STATUS: VERIFIED (plumbing absent today); the failure mode is SUSPECTED until U9 picks the carrier

## Verified clean

- D1 removals: deleting the empty-collection drop, the stage-raise drop and the sparse wipe matches prod at
  `55f918263` (trace A1; Codex re-read prod). The paired `settings_generation` increment suffices for the index,
  enrichment and VG fences (`sidecar.go:274-299`, `enrich.go:330`, `visualgraph.go:190`) given the read-order rule in
  P3 and the tenant lock held across each sidecar call; it cannot stop an in-flight store request after a lease lapse
  (the W4 case U9 exists for).
- "Only the fork parse task reaches completeTask for a fork document": true. `completeTask`'s only production caller
  is `runTask` (`:981`), reached only for `TaskTypeIngestionTask`; enrichment dispatches to `handleForkEnrichment`
  (`:559`) and never enters the ingestion state machine.
- Lock order: the gate (knowledgebase S, then the ingestion_task row) does not invert the route, which locks the
  knowledgebase row FOR UPDATE first (`fork_routes.go:524` -> `update.go:634-636`) and then the profile
  (`fork_vision_settings.go:509`); the route locks no ingestion_task row (`CountActiveByDatasetID` is a plain read).
- A FAILED parse makes the enrichment sweep abandon the run's unpublished G2 row (`parseOutcome`,
  `enrichment.go:428-437`), provided P1 is fixed.
- Answer narrowing is computed from `information_schema` at start (`canonical_answer.py:170-206`), so U1's column
  unmasks after `--migrate`.

## Verdict

REVISE. P1 and P2 are design defects (the gate as specified can publish the hooks it suppresses; query and probe
miss the `get_vision_generations` slot, which the enumeration recorded and D3 dropped). P3-P11 are plan text, edge
and pin additions.

## Impact checked

CodeGraph initialized at `ac53108c1`. Codex: `node`/`callers`/`impact` on `decideForkVision`, `planForkVisionSteps`,
`VisionCollectionState`, `applyInTx`, `updateForkDatasetPass`, `checkSettingsGeneration`, `Runner.run`,
`SQLStore.Profile`, `CreateLedger`, `EnrichmentRows.Create`, `rearmRow`, `queueSource`, `PrepareEnrich`,
`VisualGraphInput`, `ArmBuild`, `writeBuild`, `DBStore.knowledgebases`, `FrameKBs`, `FrameKB`, `Registry.build`,
`runTask`, `completeTask`, `completeOrSettle`, `MarkCompleted`, `MarkFailed`, `settleMessage`, `PurgeDocument`,
`migrateSchema`. Agent (`codegraph callers`): `Ingestor.completeOrSettle` <- `completeTask` only;
`Ingestor.completeTask` <- `runTask` (:981) + one test; `checkSettingsGeneration` <- `Index` (sidecar.go:274,283,297),
`Enrich` (enrich.go:330), `VisualGraph` (visualgraph.go:190); `EnrichmentRows.settingsGenerationOf` <- `Finish`
(enrichment_run.go:206), `release` (enrichment_hold.go:50); `rearmRow` <- `EnrichmentRows.Create` (:243) + one test;
`EnrichmentRows.Create` non-test caller `queueSource` (enrichment.go:955) found by grep (CodeGraph listed only
tests). Serena was not run.
