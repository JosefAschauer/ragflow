# P-RC267 Go plan r2: review round 2 findings (2026-12-05)

Reviewer: codex gpt-6.2-sol (profile: default; codex 0.174.0, read-only, exit 0; tree unchanged afterwards). Each
Codex finding was checked by the reviewing agent against code and plan; findings marked [agent] were found by the
reviewing agent. Severities marked "adjusted" differ from Codex's.
Scope: `git diff ac53108c1 c844211e3 -- docs/develop/audits/prc267_go_plan_20261205/PLAN.md` (r1b -> r2) against
`sol_r1_findings.md` (P1-P11). Round 2 of 2 (cap). Prod reference `55f918263`.

## Impact checked

- Codex (`codegraph` impact/callers/callees): `completeTask`, `completeOrSettle`, `settleToTerminal`, `MarkCompleted`,
  `MarkFailed`, `transition`, `UpdateStatusIfCurrent`, `emitLifecycleEvent`, `runForkDocument`, `createEnrichmentRow`,
  `markTerminalProgress`, `recordTerminalPipelineLog`, `settleMessage`, `install_kb_adapters`, `install_adapters`,
  `Profile`, `PrepareEnrich`, `queueSource`, `planRequest`, `rearmRow`, `settingsGenerationOf`, `Finish`, `release`,
  `VisualGraphInput`, `ArmBuild`, `writeBuild`, `EndBuild`, `checkSettingsGeneration`, `FrameKB`, `frameKB`,
  `FrameKBs`, `DBStore.knowledgebases`, `Registry.build`, `decideForkVision`, `planForkVisionSteps`, `applyInTx`,
  `DropDatasetVision`, `migrateSchema`. The lab index has no `get_vision_generations` symbol (prod-only, as expected).
- Agent (`codegraph callers`): `queueSource` <- `EnrichmentBackfill.Queue` (`enrichment.go:920`), wired live at
  `fork_enrichment.go:343`; `ArmBuild` production caller `fork_visual_graph.go:397` only (rest tests); `writeBuild` <-
  `ArmBuild`, `EndBuild`; `FrameKBs` <- `ChatSessionService.forkTurn` (`chat_fork.go:166`); `DBStore.knowledgebases` <-
  `KnowledgebasesByIDs`, `KnowledgebaseByID`. `SQLStore.Profile` (`store.go:26`) is the shared read behind
  `runner.go:300`, `enrichment.go:901` and `visualgraph.go:103`. `install_kb_adapters` call sites (grep, Python):
  `canonical_query.py:555` (query; probe inherits the query worker) and `canonical_answer.py:342` (answer).
  Serena was not run.

## Findings

### R2-1. P3 lands partially: the backfill read, its plan request and its verdict are unnamed; enrich keeps two name sources [agent + Codex R2-2; adjusted High -> Medium]
- SEVERITY: Medium
- UNIT/DECISION: D2 / D3 (enrich and plan rows) / U3-U4
- VERDICT: SHIP WITH FIXES
- REASON:
  - `EnrichmentBackfill.Queue` reads the profile (`enrichment.go:901`); `queueSource` builds a **plan request** from it
    (`:942-944`; D3 makes `vision_generation` mandatory in the plan request) and writes the G2 verdict with
    `SettingsGeneration: profile.SettingsGeneration` through `Rows.Create` -> `rearmRow` (`:953-955`). P3's SCOPE named
    `queueSource`; r2's D2 list and the U3 pin row omit it. Unwired, the backfill's plan request is either refused by
    name (U4 rule, if the field is a required key) or carries 0 (a plain Go int field), depending on the field shape;
    the zero case names g0 for a dataset at gN, a generation no search reads.
  - "The enrichment attempt start" is listed as a reader of the fenced settings generation, but the attempt takes S
    from the verdict (`enrich.go:206`). D2 says the verdict carries `vision_generation` from the writer's read; D3's
    enrich row says the source is "the attempt's snapshot read". Both orders are fence-safe, but P3's "one stated
    source per mode" is still two candidates.
- EVIDENCE: `internal/ingestion/forkrun/enrichment.go:901`, `:942-955`; `internal/ingestion/service/fork_enrichment.go:28-33`
  (parse-output verdict), `:343`; `internal/ingestion/forkrun/enrich.go:200-207`; PLAN.md:174-184, :191-192, U3 row,
  §4 U3 pins.
- SCOPE: D2 list + U3: add the backfill profile read, its plan request and its verdict (or put the JOIN in
  `SQLStore.Profile`/`ForkProfileDAO.Get`, shared by all three readers, and say so); D3 enrich row: one name source.
  U3 pins: a gN backfill; an attempt whose queued S differs from the live one.
- STATUS: VERIFIED. Regression of the plan fix (incomplete), over pre-existing code paths.

### R2-2. The one-transaction gate is not implementable through `MarkCompleted` as named; a retry after the FAILED commit still completes [Codex R2-1 + agent; adjusted High -> Medium]
- SEVERITY: Medium
- UNIT/DECISION: D7 / U9 (P1, P11)
- VERDICT: SHIP WITH FIXES
- REASON:
  - `MarkCompleted` -> `transition` reads and CASes on the global `dao.DB` and emits the "completed" lifecycle event
    inline (`emitLifecycleEvent`). Codex: wrapping it leaves the CAS outside the transaction. The agent finds no bump
    that slips in that case (the gate transaction's `FOR SHARE` is still held while the CAS autocommits, and the
    route's `FOR UPDATE` waits), so that half is SUSPECTED and is the reason for the severity adjustment. The verified
    half: if the CAS is moved into the transaction as the plan asks, the inline event fires before the commit, so a
    rollback or failed commit has already announced completion. The U9 pins (bump before the gate, EXPLAIN) do not
    catch it.
  - `backoff.Permanent` covers only the mismatch returned directly. `MarkCompleted` returns nil for an
    already-FAILED task before any transition (`:589-590`; r2's "settles it through `settleToTerminal`" is not even
    the path). If the mismatch's FAILED write commits and the closure still returns a transient error (commit reply
    lost, or a later step such as the stamped purge placed inside the retried closure), the next try returns nil and
    `runTask` logs "Task completed" and publishes the hooks.
  - P11's carrier: `runDocumentTask` returns only an error (`ingestion_service.go:943`), so "runTask takes the stamp
    from the fork run's Output" needs named plumbing.
- EVIDENCE: `internal/service/ingestion_task_service.go:172-191`, `:584-597`, `:842-860`;
  `internal/ingestion/service/ingestion_service.go:943`, `:981-990`, `:1014-1019`;
  `~/go/pkg/mod/github.com/cenkalti/backoff/v5@v5.0.3/retry.go:92-101`; PLAN.md D7 "The check", "The retry".
- SCOPE: D7/U9 text: a tx-aware read + CAS, the lifecycle event after commit; the mismatch's FAILED write and purge
  outside the retried closure (or FAILED is not success on the gate's retry); the stamp plumbing named. U9 pins: a
  bump between the locking read and the CAS (blocks, then completes on the old value or refuses), rollback emits no
  completion event, a transient error after the FAILED commit publishes nothing.
- STATUS: VERIFIED (code read); trigger of the retry residual is rare. Incomplete plan fix over pre-existing code.

### R2-3. The mismatch branch records no FAIL pipeline log [Codex R2-3]
- SEVERITY: Medium
- UNIT/DECISION: D7 / U9
- VERDICT: SHIP WITH FIXES
- REASON: D7 routes the mismatch to `runTask`'s `completeTask`-error branch (`:981-984`), which only logs, clears the
  pending enrichment and returns false. The generic pipeline-failure branch (`:973-977`) calls `markFailed` and
  `recordTerminalPipelineLog` (FAIL with the reason), the run-scoped event Go uses for the human-readable text
  (`:994-996`). `settleMessage` acks on the DB's FAILED, so no redelivery fills it in: the user never sees prod's
  "vision settings changed during this parse; re-parse" in the run log. (Document run-state handling on this path is
  not verified; `markTerminalProgress` runs only on the cancel/timeout branches.)
- EVIDENCE: `internal/ingestion/service/ingestion_service.go:966-984`, `:994-1006`, `:1114-1120`; PLAN.md D7 "On a mismatch".
- SCOPE: D7/U9: the mismatch branch writes the FAIL pipeline log with the text; assert it in the U9 mismatch cell.
- STATUS: VERIFIED. Gap in the plan fix (pre-existing branch reused).

### R2-4. U7 pins contradict step 0 and miss the legacy boundary [Codex R2-4 + agent; adjusted Medium -> Low]
- SEVERITY: Low
- UNIT/DECISION: D1 / U7 pins (P6)
- VERDICT: SHIP WITH FIXES
- REASON: The first U7 cell still says "each V7 input on 0 points bumps", while the new step-0 cell requires no bump
  for a vision-off quantization/stages change. Prod counts current + legacy only for the model and S2 refusals and
  bumps on `not current_points`; no cell pins current = 0, legacy > 0: model/S2 refused, another non-inert V7 change
  bumps. An implementation feeding legacy into the bump test passes every listed cell.
- EVIDENCE: PLAN.md §4 U7 row (diff line 147); prod `55f918263:api/apps/services/dataset_api_service.py:413-446`.
- SCOPE: U7 pin cells only.
- STATUS: VERIFIED. Plan regression (pin matrix).

### R2-5. U5 pins cover query only and expect an empty result where legacy points remain [Codex R2-5; adjusted Medium -> Low]
- SEVERITY: Low
- UNIT/DECISION: D3 / U5 pins (P2, P4)
- VERDICT: SHIP WITH FIXES
- REASON: D3 says the post-registration bump is "pinned for all three modes"; U5 names a multi-KB query and a generic
  race cell. The cell expects "an empty result for that dataset", but `_vision_collection_names` always appends the
  legacy collection and r2 now allows a bump with legacy points (current = 0), so legacy results remain.
- EVIDENCE: PLAN.md:194-205, §4 U5 row; prod `rag/nlp/search.py:294-305`; `vision_sidecar/canonical_answer.py:342`.
- SCOPE: U5 pins: mixed generations and the bump race through query, probe and answer; assert the registered per-KB
  name and preserved legacy results.
- STATUS: VERIFIED. Plan pin gap.

### R2-6. Unit order: U11 records before the deploy and the gN e2e; the rollback precondition is unchecked after start [agent + Codex R2-6; adjusted Medium -> Low]
- SEVERITY: Low
- UNIT/DECISION: §3 order / U11 / U11b / U12 (P7)
- VERDICT: SHIP WITH FIXES
- REASON: Order `… → U11 → U12 → U11b`, U12 needs `U0-U11`, yet U11 needs "all" and writes the ledger checkpoint and
  RC statuses, so the register records fixes before the deploy and before U11b observes gN. U11b's failure state
  assumes "no other dataset has bumped", but after U12's start the settings route is open; nothing checks it before
  the rollback.
- EVIDENCE: PLAN.md §3 U11, U11b, U12 rows and the Order line; `internal/service/dataset/fork_routes.go:482` (Codex-cited).
- SCOPE: Order `… → U12 → U11b → U11` (or split U11); U11b failure: verify `MAX(vision_generation)` = 0 outside the
  throwaway dataset before restoring the old binary.
- STATUS: VERIFIED (plan text). Plan regression.

### R2-7. D1 still says the plan step keeps only the count and refusals; the record decision lives there [Codex R2-7]
- SEVERITY: Low
- UNIT/DECISION: D1 / U7 (P5)
- VERDICT: SHIP WITH FIXES
- REASON: `steps.record` is decided in the plan step (`fork_vision_settings.go:453-464`); PLAN.md:143 says the plan
  step keeps "only the count and the refusals", contradicting the new :135 bullet. The new pin checks the record write
  but not P5's "then a parse succeeds" for quantization and sparse off->on.
- EVIDENCE: `internal/service/dataset/fork_vision_settings.go:449-464`; `internal/ingestion/forkrun/sidecar.go:592`;
  PLAN.md:135-143, §4 U7.
- SCOPE: D1 text; two U7 cells (each in-place change, then a parse).
- STATUS: VERIFIED. Plan regression (text) + pin gap.

### R2-8. U1 pins do not assert the column type [Codex R2-8]
- SEVERITY: Low
- UNIT/DECISION: U1 (P9)
- VERDICT: SHIP WITH FIXES
- REASON: The tag now names `INT`; the U1 pin row is unchanged and does not assert `INT NOT NULL DEFAULT 0` on both
  columns after a second migrate, which P9's SCOPE asked for (AutoMigrate drift).
- EVIDENCE: PLAN.md §4 U1 row; prod `api/db/db_models.py:1322,1480`.
- SCOPE: one U1 cell.
- STATUS: VERIFIED. Pin gap.

### R2-9. The `get_vision_generations` adapter's missing-id contract is unstated [agent]
- SEVERITY: Low
- UNIT/DECISION: D3 (query/probe/answer row) / U4
- VERDICT: SHIP WITH FIXES
- REASON: "answered from the frame rows, as `get_by_ids` is": `kb_get_by_ids` raises `kb_scope` for an id outside
  the frame; prod's `get_vision_generations` drops empty ids and omits absent rows (no per-KB name, no error). Reach
  is probably nil (the same ids pass `get_by_ids` first), but the contract should be a decision with a pin.
- EVIDENCE: `vision_sidecar/canonical_query.py:529-550`; prod `api/db/services/knowledgebase_service.py:495-500`.
- SCOPE: D3 text + one U4 cell (empty id, absent id).
- STATUS: VERIFIED (semantic difference); reach SUSPECTED.

## Verified clean (r2 fixes that land)

- P2/P4: answer installs the shared adapter (`canonical_answer.py:342`) and binds frame rows through `cq.read_kbs` /
  `cq.KbRow` (`:435-447`), so `KB_FIELDS` + the adapter reach query, probe (query worker) and answer.
- P6: the filtered legacy count and step 0 match prod `_vision_off_change_is_inert` / `_vision_save_decision`
  (refusals on current + legacy; bump on current only) - text correct, pins see R2-4.
- P7: U4 owns `FrameKB`, U5 names `DBStore.knowledgebases` (`store.go:104`, the single source for chat `FrameKBs`
  and the query route), U6 needs U1; U11b runs on the migrated stack.
- P8, P9 (tag), P10, P11 (rules) land as requested. `backoff.Permanent` is unwrapped by v5 `Retry`
  (`retry.go:98-101`), so `errors.Is(err, ErrVisionGenerationChanged)` holds at the caller.

## Verdict

SHIP WITH FIXES (Codex: REVISE; adjusted because no finding reverses a decision: R2-1 to R2-3 are specification
completions with the fix stated, R2-4 to R2-9 are pin and order edits). Round 2 was the cap.

Remaining risk if merged with these as binding gaps on the implementation: U9 could pass its pins with the completion
CAS outside the gate transaction or with a "completed" event emitted before commit (R2-2); backfill enrichment fails
until its plan request carries the generation (R2-1); a gate mismatch is invisible in the run log (R2-3).

Codex's own verdict was REVISE with two Highs (its R2-1 = this R2-2, its R2-2 = this R2-1); the lead and operator
decide between the two.

Each item, regression of the plan or pre-existing in code:
- R2-1: regression of the plan (incomplete P3 fix; the backfill path itself is pre-existing code).
- R2-2: regression of the plan (incomplete P1 fix); the idempotent nil of `MarkCompleted` on FAILED is pre-existing code.
- R2-3: regression of the plan (the reused failure branch is pre-existing and lacks the log by design for transient errors).
- R2-4: regression of the plan (pin matrix).
- R2-5: regression of the plan (pin gap).
- R2-6: regression of the plan (order/rollback text).
- R2-7: regression of the plan (text + pin gap).
- R2-8: regression of the plan (pin gap left from P9).
- R2-9: regression of the plan (unstated adapter contract).
