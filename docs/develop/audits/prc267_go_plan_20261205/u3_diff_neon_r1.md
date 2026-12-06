The U3 production implementation satisfies the D2 single-statement read rule, enrich name isolation, stamp parity, §3 error-before-write ordering, and collateral invariants; however, two pin gaps (one surviving mutant on P13 and one unpinned §3 failure state on R2 no-row) warrant small test-only additions.

*(Note: shell `git`/`codegraph` commands failed with a sandbox transport reset, so this review inspected the checked-out files directly and used the `codegraph_explore` MCP tool for callers and blast radius. Test execution, MySQL runs, and all-tags compile results are taken from the lead's verified logs.)*

---

## Answers to Review Questions

### 1. D2 read rule
- **All five fenced settings-generation readers/refreshers now read `settings_generation` and `vision_generation` in one joined `SELECT`:**
  - **R1 (run start):** `Runner.Run` ([runner.go:315](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L315)) → `SQLStore.ProfileSnapshot` ([store.go:30-32](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/store.go#L30-L32)) → `ForkProfileDAO.GetWithVisionGeneration` ([fork_profile.go:108-120](file:///home/jo/rf/ragflow_go-prc267/internal/dao/fork_profile.go#L108-L120)), one `SELECT fork_dataset_profile.*, knowledgebase.vision_generation ... INNER JOIN knowledgebase ON knowledgebase.id = fork_dataset_profile.kb_id`.
  - **R2 (enrichment backfill):** `EnrichmentBackfill.Queue` ([enrichment.go:908](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L908)) → `Store.ProfileSnapshot`.
  - **R3 (`VisualGraphInput`):** `Runner.VisualGraphInput` ([visualgraph.go:110](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/visualgraph.go#L110)) → `Store.ProfileSnapshot`.
  - **R4 (`Finish` requeue):** `EnrichmentRows.Finish` ([enrichment_run.go:206](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L206)) → `generationsOf` ([enrichment.go:820-829](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L820-L829)) → `ForkProfileDAO.Generations` ([fork_profile.go:125-140](file:///home/jo/rf/ragflow_go-prc267/internal/dao/fork_profile.go#L125-L140)), one `SELECT fork_dataset_profile.settings_generation, knowledgebase.vision_generation` over the same `INNER JOIN`.
  - **R5 (hold release):** `EnrichmentRows.release` ([enrichment_hold.go:50](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_hold.go#L50)) → `generationsOf` → `ForkProfileDAO.Generations`.
  - `ForkProfileDAO.SettingsGeneration` ([fork_profile.go:85-95](file:///home/jo/rf/ragflow_go-prc267/internal/dao/fork_profile.go#L85-L95)) remains only for `CurrentGeneration` fence checks and `ReadVisionState` (D1).
- **No U3 site reads `entity.Knowledgebase.VisionGeneration` except abstain export:**
  - Verified across all five U3 run-path name sites ([runner.go:1042](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L1042), [enrich.go:206](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L206), [visiongateway.go:59](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/visiongateway.go#L59), [enrichment.go:170](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/enrichment.go#L170), [visualgraph.go:187](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/visualgraph.go#L187)) and all stamp writers.
  - The sole KB-struct reader is `exportDocument` ([command.go:289](file:///home/jo/rf/ragflow_go-prc267/internal/forkeval/abstain/command.go#L289)), matching the explicit G1 exception in `u3_design.md` §1.
  - Deferred sites (`forkquery/registry.go:248`, `labdata/selection.go:29`, `qdrant/vision_lifecycle.go:14`, `qdrant/vision.go:232`) remain at `0`.

### 2. Enrich's name source
- **Yes.** An enrichment attempt takes every vision name solely from `EnrichmentVerdict.VisionGeneration` and performs no snapshot/generation read:
  - `PrepareEnrich` ([enrich.go:109-237](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L109-L237)) calls `r.Store.Profile` (not `ProfileSnapshot`), derives `visionCollection` from `int64(v.VisionGeneration)` ([enrich.go:206](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L206)), and sets `EnrichAttempt.VisionGeneration: v.VisionGeneration` ([enrich.go:211](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L211)).
  - `ProcessSidecar.Enrich` ([enrich.go:307-308](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L307-L308)) copies `VisionGeneration: attempt.VisionGeneration` onto `gatewayAttempt` unconditionally, before `if exists`.
  - `initVision` ([visiongateway.go:59](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/visiongateway.go#L59)) validates `a.VisionCollection` against `qdrant.VisionName(a.TenantID, a.KBID, int64(a.VisionGeneration))`.
  - `initEnrichment` ([enrichment.go:170](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/enrichment.go#L170)) derives `g.visionReadName` from `qdrant.VisionName(a.TenantID, a.KBID, int64(a.VisionGeneration))`.

### 3. Stamps
- **Writers all stamp `task.vision_generation` from the same read as their verdict / run snapshot:**
  - **G1 ledger:** `Runner.run` writes `VisionGeneration: visionGeneration` (R1) on every range row ([runner.go:455](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L455)) and returns `Output.VisionGeneration: &visionGeneration` ([runner.go:465](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L465)) on its sole non-nil `Output` return ([runner.go:534](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L534)).
  - **G2 create:** `EnrichmentRows.Create` writes `VisionGeneration: v.VisionGeneration` ([enrichment.go:260](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L260)); callers populate `v.VisionGeneration` from `*out.VisionGeneration` ([fork_enrichment.go:40](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/service/fork_enrichment.go#L40)) or R2 ([enrichment.go:962](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L962)).
  - **`rearmRow`:** writes `"vision_generation": v.VisionGeneration` alongside `chunk_ids` ([enrichment.go:329](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L329)).
  - **`Finish` requeue:** writes `next.SettingsGeneration, next.VisionGeneration` from R4 ([enrichment_run.go:205-211](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L205-L211)) and adds `updates["vision_generation"] = next.VisionGeneration` only when `t.Requeue` ([enrichment_run.go:228-230](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L228-L230)).
  - **Hold release:** writes `q.SettingsGeneration, q.VisionGeneration` from R5 ([enrichment_hold.go:50,58](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_hold.go#L50-L58)) and `"vision_generation": vision` in the update map ([enrichment_hold.go:95-96](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_hold.go#L95-L96)).
  - **G5 `ArmBuild` create & re-arm:** writes `visionGeneration` on create ([visual_graph_ledger.go:316](file:///home/jo/rf/ragflow_go-prc267/internal/dao/visual_graph_ledger.go#L316)) and re-arm ([visual_graph_ledger.go:351](file:///home/jo/rf/ragflow_go-prc267/internal/dao/visual_graph_ledger.go#L351)); caller `snapshot` passes `in.VisionGeneration` (R3) ([fork_visual_graph.go:397](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/service/fork_visual_graph.go#L397)).
  - **G6 memory:** `buildMemoryTaskRecords` ([memory_message_service.go:311-319](file:///home/jo/rf/ragflow_go-prc267/internal/service/memory_message_service.go#L311-L319)) leaves `VisionGeneration` unset (`0`).
- **Non-writers leave `task.vision_generation` alone:**
  - Non-requeue `Finish` ([enrichment_run.go:227-230](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L227-L230)), exhausted `writeBuild` ([visual_graph_ledger.go:345](file:///home/jo/rf/ragflow_go-prc267/internal/dao/visual_graph_ledger.go#L345)), `EndBuild` ([visual_graph_ledger.go:362-406](file:///home/jo/rf/ragflow_go-prc267/internal/dao/visual_graph_ledger.go#L362-L406)), and `supersede`/`writeTerminal` ([enrichment.go:343-378](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L343-L378)) do not include `vision_generation` in their update maps.

### 4. Failure states (§3)
- **Production ordering is right for every §3 state:** R1 error/no-row returns before `run()` ([runner.go:315-321](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L315-L321)); R2 error/no-row returns before `holdLargeSource`/`queueSource` ([enrichment.go:908-914](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L908-L914)); R3 error/no-row returns from `VisualGraphInput` before `ArmBuild` ([visualgraph.go:110-116](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/visualgraph.go#L110-L116)); R4 error returns before `ensureHolds` and the transaction ([enrichment_run.go:205-211](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L205-L211)); R5 error returns before `PublishTaskMessage` and the transaction ([enrichment_hold.go:50-56](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_hold.go#L50-L56)); nil `Output.VisionGeneration` at `createEnrichmentRow` logs the warning and writes no row ([fork_enrichment.go:36-39](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/service/fork_enrichment.go#L36-L39)).
- **Pin coverage gap:** R2 with no row (`profile == nil` → `setupError(CodeNoForkProfile, ...)`) is not pinned (see Finding 2). R4's pin asserts only `Progress`, not holds/verdict/stamp (see Finding 3). All other §3 failure states are pinned.

### 5. Pins against cells
- Every §4 cell (P1–P19, P9b) has a real pin that can fail, except for the P13 surviving mutants detailed in Finding 1 and the §3 R2 no-row gap in Finding 2 (plus minor coverage notes in Findings 3 and 4).

### 6. Collateral
- **`generationsOf` replacing `settingsGenerationOf`:** `settingsGenerationOf` is completely removed. Its two callers (`Finish` requeue at [enrichment_run.go:206](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L206), and `release` at [enrichment_hold.go:50](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_hold.go#L50) via `SweepRow` at [enrichment.go:786](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L786)) are updated cleanly, and test fixtures (`sweepDB` at [enrichment_test.go:331-339](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_test.go#L331-L339) and MySQL fixtures) seed the `knowledgebase` row.
- **INNER JOIN ("profile without a knowledgebase row" → "no fork profile"):** No working production path breaks. `knowledgebase` and `fork_dataset_profile` are created together in one transaction ([fork_routes.go:342-359](file:///home/jo/rf/ragflow_go-prc267/internal/service/dataset/fork_routes.go#L342-L359)) and deleted together in one transaction on both dataset delete ([crud.go:710-717](file:///home/jo/rf/ragflow_go-prc267/internal/service/dataset/crud.go#L710-L717)) and admin user delete ([user_delete.go:1141-1143,1175-1178](file:///home/jo/rf/ragflow_go-prc267/internal/admin/user_delete.go#L1141-L1178)). R1–R3 already load the `knowledgebase` row before calling `ProfileSnapshot`; R4–R5 run on documents whose dataset deletion removes document tasks atomically with `knowledgebase` and `fork_dataset_profile`.
- **Rules version & `ArmBuild` signature:** `enrichmentRulesVersion` moved to `5` ([enrich_failure.go:149](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich_failure.go#L149)) and `TestEnrichmentRulesDigest` ([enrichment_recovery_test.go:214-233](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_recovery_test.go#L214-L233)) is updated. `ArmBuild` ([visual_graph_ledger.go:299](file:///home/jo/rf/ragflow_go-prc267/internal/dao/visual_graph_ledger.go#L299)) has one production caller ([fork_visual_graph.go:397](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/service/fork_visual_graph.go#L397)) and every test caller across `internal/dao`, `internal/ingestion/service`, and `internal/admin` is updated (confirmed by CodeGraph and the lead's all-tags compile check).

---

## Findings

### Finding 1 — Surviving mutant on P13 (`ProcessSidecar.Enrich` `!exists` wiring & enrichment `initVision` refusal)

- **UNIT:** U3.
- **VERDICT:** should-fix.
- **REASON.** Moving `VisionGeneration: attempt.VisionGeneration` in `ProcessSidecar.Enrich` from the unconditional `gatewayAttempt` literal into the `if exists { ... }` block survives every U3 pin. `TestProcessSidecarEnrichAdmitsTheAttemptsGeneration` only runs with `visionExists: true` and helper mode `"stamp"` (which never hits `/qdrant/collections/{name}/exists`), while `TestEnrichmentVisionReadIsItsGenerations` constructs `forkindex.Attempt` directly and bypasses `ProcessSidecar.Enrich`. Under that mutant, a gN enrichment attempt whose vision collection does not yet exist would derive `visionReadName` for g0 and refuse the sidecar's `exists` probe for gN with 403. Additionally, a second mutant in `initVision` that skips the expected-name mismatch check only when `a.Enrichment != nil` also survives: `TestProcessSidecarEnrichAdmitsTheAttemptsGeneration` checks only that gN is accepted (not that gM/g0 are refused on an enrichment attempt), and `TestVisionAttemptAdmitsItsGenerationsName` has `a.Enrichment == nil`.
- **EVIDENCE:**
  - [enrich.go:307-330](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L307-L330): `gatewayAttempt` sets `VisionGeneration: attempt.VisionGeneration` at `:308`, before `if exists` at `:314`.
  - [vision_generation_test.go:148-167](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/vision_generation_test.go#L148-L167): `TestProcessSidecarEnrichAdmitsTheAttemptsGeneration` uses `visionExists: true`, mode `"stamp"`, and tests only `attempt.VisionCollection = gN`.
  - [tenant_scope_test.go:66-90](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/tenant_scope_test.go#L66-L90): `TestVisionAttemptAdmitsItsGenerationsName` uses `visionAttempt("none")` (`Enrichment == nil`); `TestEnrichmentVisionReadIsItsGenerations` bypasses `ProcessSidecar.Enrich`.
- **SCOPE:** Test-only: extend `internal/ingestion/forkrun/vision_generation_test.go` (and helper mode in `enrich_test.go` if needed) to exercise `ProcessSidecar.Enrich` with `visionExists: false` probing `gN` (200) vs `gM`/`g0` (403) through the gateway, plus `visionExists: true` with mismatched `attempt.VisionCollection` (`gM`/`g0`) refused by `initVision`.

### Finding 2 — Missing pin for §3 failure state "R2 with no row" (`EnrichmentBackfill.Queue`)

- **UNIT:** U3.
- **VERDICT:** should-fix.
- **REASON.** `u3_design.md` §3 specifies "R1 or R2 or R3 with no row: the existing 'no fork profile' error" and requires every failure state to be pinned. `EnrichmentBackfill.Queue` returns `setupError(CodeNoForkProfile, ...)` before taking the gate, planning, creating a row, or publishing when `ProfileSnapshot` returns `(nil, 0, nil)` (including when the `knowledgebase` row is absent under the new INNER JOIN). However, `TestEnrichmentBackfillSnapshotReadErrorWritesNothing` only pins the `err != nil` store-error branch (`*ResourceError`), and `CodeNoForkProfile` has zero test callers across the codebase. A mutant changing line 913 to return `storeError(...)` or `BackfillNothingParsed, "", nil` survives every test.
- **EVIDENCE:**
  - [u3_design.md:177](file:///home/jo/rf/ragflow_go-prc267/docs/develop/audits/prc267_go_plan_20261205/u3_design.md#L177): `- R1 or R2 or R3 with no row: the existing "no fork profile" error.`
  - [enrichment.go:908-914](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment.go#L908-L914): `if profile == nil || profile.Profile != entity.ForkProfileV1 { return "", "", setupError(CodeNoForkProfile, ...) }`.
  - [vision_generation_test.go:401-417](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/vision_generation_test.go#L401-L417): pins only `err != nil` (`*ResourceError`), not `profile == nil` (`*SetupError` / `CodeNoForkProfile`).
- **SCOPE:** Test-only: add a pin in `internal/ingestion/forkrun/vision_generation_test.go` covering `EnrichmentBackfill.Queue` when `ProfileSnapshot` returns `(nil, 0, nil)` (e.g., `knowledgebase` or `fork_dataset_profile` absent) asserting `*SetupError` with `CodeNoForkProfile` and zero plans, rows, and published messages.

### Finding 3 — R4 failure-state pin does not assert unchanged holds, verdict, or stamp

- **UNIT:** U3.
- **VERDICT:** note.
- **REASON.** `TestEnrichmentFinishRequeueWithoutAKnowledgebaseRow` only checks `stored.Progress != 0.01`, whereas `TestEnrichmentReleaseGenerationsReadErrorWritesNothing` checks `Progress`, `ChunkIDs`, `ProgressMsg`, `stampOf`, `holdOf`, and `publisher.messages`. Moving `if t.Requeue { r.generationsOf(...) }` after `ensureHolds(db, keys)` inside `retryLockConflicts` (when `holdKeys` is non-empty) would insert a closed `fork_resource_hold` row before returning the error without failing the R4 pin.
- **EVIDENCE:**
  - [enrichment_run.go:205-220](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrichment_run.go#L205-L220)
  - [vision_generation_test.go:362-377](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/vision_generation_test.go#L362-L377) vs [vision_generation_test.go:424-453](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/vision_generation_test.go#L424-L453)
- **SCOPE:** Test-only: tighten `TestEnrichmentFinishRequeueWithoutAKnowledgebaseRow` in `internal/ingestion/forkrun/vision_generation_test.go` to also assert `ChunkIDs`, `stampOf`, and zero hold-table writes (with a non-empty hold key).

### Finding 4 — Negative `int32` `VisionGeneration` input shape is unpinned at U3 sites

- **UNIT:** U3.
- **VERDICT:** note.
- **REASON.** Every U3 name site converts `int32` to `int64` and propagates `qdrant.VisionName`'s error (which rejects `< 0`, pinned in U2), but no U3 pin exercises a negative `int32` (for example `-1` in `forkindex.Attempt` JSON or in a verdict/snapshot) through the U3 entrypoints. Risk is low because validation is centralized in `qdrant.VisionName`.
- **EVIDENCE:**
  - [runner.go:1042](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/runner.go#L1042), [enrich.go:206](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkrun/enrich.go#L206), [visiongateway.go:59](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/visiongateway.go#L59), [enrichment.go:170](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/enrichment.go#L170), [visualgraph.go:187](file:///home/jo/rf/ragflow_go-prc267/internal/ingestion/forkindex/visualgraph.go#L187).
- **SCOPE:** Test-only (optional): negative-generation case in `internal/ingestion/forkindex/tenant_scope_test.go`.

---

## Impact checked

Shell `codegraph` CLI could not run in this sandbox; all caller and blast-radius checks were run via the `codegraph_explore` MCP tool against the worktree's `.codegraph/` index:

1. `codegraph_explore "ProfileSnapshot GetWithVisionGeneration Generations generationsOf"`
2. `codegraph_explore "VisionName visionAttempt visionReadName initVision VisualGraphInput AbstainExportAttempt"`
3. `codegraph_explore "ArmBuild writeBuild EndBuild createEnrichmentRow EnrichmentVerdict rearmRow SweepRow"`
4. `codegraph_explore "settingsGenerationOf enrichmentRulesVersion VisionGeneration ProfileSnapshot"`
5. `codegraph_explore "ArmBuild internal/dao/visual_graph_ledger.go internal/ingestion/service/fork_visual_graph.go"`
6. `codegraph_explore "AbstainExportAttempt exportDocument internal/ingestion/forkrun/abstain.go internal/forkeval/abstain/command.go"`
7. `codegraph_explore "initEnrichment initVisualGraph internal/ingestion/forkindex/enrichment.go internal/ingestion/forkindex/visualgraph.go internal/ingestion/forkindex/gateway.go"`
8. `codegraph_explore "PrepareEnrich EnrichAttempt internal/ingestion/forkrun/enrich.go internal/ingestion/forkrun/enrichment_run.go internal/ingestion/forkrun/enrichment_hold.go"`
9. `codegraph_explore "qdrant.VisionName internal/engine/qdrant/vision_name.go internal/forkquery/registry.go internal/forkquery/labdata/selection.go internal/engine/qdrant/vision_lifecycle.go internal/engine/qdrant/vision.go internal/service/fork_vision_settings.go"`
10. `codegraph_explore "ForkProfileDAO.Get SQLStore.Profile Store.Profile Profile( internal/ingestion/forkrun/admit.go"`
11. `codegraph_explore "TestVisualGraphArmStampsTheVisionGeneration TestEnrichmentRulesDigest TestCreateEnrichmentRow VisionGeneration test"`
12. `codegraph_explore "TestForkProfileGetWithVisionGenerationOnMySQL TestForkProfileGenerationsOnMySQL generationNames DisallowUnknownFields VisionGeneration"`
13. `codegraph_explore "abstainNamesEnv export_vision TestAbstainExport VisionGeneration internal/forkeval/abstain/command_test.go internal/ingestion/forkrun/abstain_test.go"`
14. `codegraph_explore "entity.Task VisionGeneration memory task G6 P10 internal/dao/memory_task.go internal/service/memory"`
15. `codegraph_explore "SettingsGeneration ForkProfileDAO.SettingsGeneration internal/dao/fork_profile.go internal/ingestion/forkrun/"`
16. `codegraph_explore "ArmBuild internal/admin/user_delete_vg_test.go internal/admin/user_delete_refusal_test.go internal/ingestion/service/fork_visual_graph_test.go internal/dao/visual_graph_ledger_test.go"`
17. `codegraph_explore "buildMemoryTaskRecords queueSaveToMemoryTask VisionGeneration internal/service/memory_message_test.go internal/service/memory_extractor_test.go"`
18. `codegraph_explore "CodeNoForkProfile VisualGraphInput test internal/ingestion/forkrun/"`
19. `codegraph_explore "runForkDocument forkPipelineResult Output VisionGeneration internal/ingestion/service/"`
20. `codegraph_explore "EnrichmentBackfill.Queue internal/ingestion/forkrun/enrichment_review_r1_test.go internal/ingestion/forkrun/large_source_test.go"`
21. `codegraph_explore "DeleteByDataset ForkProfileDAO.Create internal/dao/fork_profile.go internal/service/dataset/ internal/admin/"`
22. `codegraph_explore "deleteDataset DeleteByDataset internal/service/dataset/crud.go internal/service/dataset/fork_routes.go"`
23. `codegraph_explore "DeleteUser ForkDatasetProfile Knowledgebase internal/admin/"`
24. `codegraph_explore "deleteUserData internal/admin/"`

---

## Overall Verdict

**SHIP WITH FIXES** (address test-only Findings 1 and 2; production code needs no changes).
