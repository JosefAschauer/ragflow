# U6 design sol r1 findings (2026-12-07)

Reviewer: codex gpt-6.2-sol (profile: default; Codex app 0.174.0, read-only; 122,748 tokens). The reviewer agent
opened every cited file:line at `63c2da8ac` except where a finding says SUSPECTED; severities adjusted where noted.
Codex verdict: REVISE. Reviewer-agent verdict: APPROVE WITH CHANGES (see the end). Scope:
`u6_design.md` r1, `u6_enum.md`, PLAN §2 D7, §3/§4 row U6, §5.

## Impact checked

| Symbol | Tool | Callers (production) |
|---|---|---|
| `qdrant.VisionCollectionNames` | `codegraph callers` | `DeleteVisionDocumentPoints` (vision_lifecycle.go:128), `VisionDocumentImageIDs` (:159), `Client.SetVisionDocAvailability` (:213), `planForkVisionSteps` (fork_vision_settings.go:369); tests `forksettings/golden_test.go:611`, `fork_vision_settings_integration_test.go:68` |
| `DropVisionCollection` (4 defs) | `codegraph callers` | `Client.DropDatasetVision` (vision_lifecycle.go:199), `runForkVisionSteps` via `forkVisionStore` (fork_vision_settings.go:486); tests storage_test.go:373,380, conformance_integration_test.go:86, fork_vision_settings_integration_test.go:82,311 |
| `EnginePurger.PurgeDocument` (purge.go:78) / `Purger` (runner.go:162) | `codegraph callers` | `Runner.run` (runner.go:435), `purgeForkDocument` (fork_document.go:450), `Guard.Purge` (purge.go:493) |
| `Guard.Purge` | `codegraph callers` | deleteDataset crud.go:547; deleteExternalData user_delete.go:347; deleteDocumentFull document_crud.go:297; RemoveDocumentKeepFile :362; deleteConnectorDocumentChunks connector.go:1304; Reset fork_document_update.go:405; clearParseResults document_parse.go:459 (seven, as design §0) |
| `forkrun.DropDatasetVision` / `Client.DropDatasetVision` | `codegraph callers` | deleteDataset crud.go:602; deleteExternalData user_delete.go:455,471; tests purge_test.go:495-532, forkmode_off_test.go:63, vision_lifecycle_test.go:232 |
| `forkrun.SetVisionDocAvailability` / client method | `codegraph callers` | BatchUpdateDocumentStatus document_dataset_update.go:146, revertStatusToggle :217, updateDocumentStatusOnly document_parse.go:1019 |
| `CreateVisionCollection` (recreate question) | `codegraph callers` + grep | no production Go caller; collections are created by the sidecar through the forkindex gateway (`checkVisionCreate`, visiongateway.go:168) under a run or enrichment attempt, both holding the document run lease (fork_enrichment.go:128) |

Design §0 and u6_enum.md §1-§2 caller lists confirmed. One §0/L2 claim refuted (U6-04). Design §4's literal-0
claim depends on U5 (U6-06).

## Findings

### U6-01 High (Codex) / Medium (reviewer agent) — UNIT U6 L4, user delete — VERIFIED
- Q2 answer: **yes**, on user delete a write path can recreate a per-dataset vision collection after the drop.
- VERDICT: user delete has a late-document path that can recreate a per-dataset vision collection after the post-commit list-and-drop.
- REASON: user delete guards and deletes only its snapshot documents (user_delete.go:231-241, guard targets :566, rows by `data.documentIDs` :1047). Its row transaction has no `kb_id` locking recheck (dataset delete has one, crud.go:680-692). A document inserted after the snapshot is not leased; its run's gateway admits the vision `PUT` and forwards it without a row check, so the collection can appear after the post-commit list. U6 narrows the window (today the drop is before the commit), so not a regression; the severity split is only that classification. The creators are the run and enrichment attempts through the gateway create route (gateway.go:660-661, journal and forward :998-1005); a visual-graph attempt is refused any non-visual-graph path (gateway.go:435-437). The lab importer (`labdata/importer.go:1090`) creates collections directly but is an operator-run lab tool, not a server write path.
- D7 impact: D7 says the delete half closes RC-479 B1/B2 for dataset and user delete. For user delete it closes only up to this late-document residual, which D7 does not record.
- EVIDENCE: user_delete.go:231, :566, :779-800 (locks task ids only), :1047; crud.go:680-692; PLAN.md:296-299 (W4 residual).
- SCOPE: record the residual in u6_design.md L4 and against D7's RC-479 claim (operator decides whether user delete needs dataset delete's locking recheck); register entry for the pre-existing user-delete late-document gap.

### U6-02 Medium — UNIT U6 L4, dataset delete reporting — VERIFIED
- VERDICT: in a multi-dataset delete, a later dataset's failure discards the earlier committed datasets' drop messages.
- REASON: `DeleteDatasets` returns `nil, code, err` on the first `deleteDataset` error (crud.go:509-513); messages collected for datasets already committed are lost from the answer (they remain only in the log). Prod continues and answers success with `errors[:5]` when any dataset was deleted (dataset_api_service.py:718-727). L4 defines only the all-success shape; E16 is single-dataset.
- EVIDENCE: crud.go:508-520; handler/dataset.go:942-950.
- SCOPE: L4 states the mixed outcome (at least: the messages are logged; whether the batch answer carries them is a decision), and a pin if the answer carries them. The early-return itself is pre-existing.

### U6-03 Medium — UNIT U6 L4 + pins — VERIFIED
- VERDICT: no caller-level pin proves the post-commit drop runs for a dataset without a fork profile; the fork-mode gate is implicit.
- REASON: L4 gates on the vision store only (profile gone after commit). A mutant that gates on the pre-commit `forkProfile != nil` survives E14-E16 if they use a fork-profile dataset. The design also does not say that the gate stays `engineVision` (nil off fork mode, purge.go:66-68), which the existing off-mode pins require (service/dataset/forkmode_off_test.go:153-170, forkrun/forkmode_off_test.go:57-66); those pins must be carried to the new functions, not deleted with `DropDatasetVision`.
- EVIDENCE: u6_design.md:64-69, :124-127; purge.go:65-76.
- SCOPE: add a pin (dataset delete of a profile-less dataset on a fork-mode Qdrant engine with an owned collection → dropped after the commit); state the `engineVision` gate in L4 and list the two off-mode tests as carried.

### U6-04 Low — UNIT U6 L2 (Q1) — VERIFIED (U9 note SUSPECTED)
- VERDICT: the "every caller has the row" argument is wrong in detail, the conclusion holds.
- REASON: `GuardForkDocuments` reads the profile and copies caller ids (purge.go:337-358), user delete builds targets from earlier reads (user_delete.go:540-570): neither joins `knowledgebase`. No production caller purges after the row is legitimately gone (dataset/user delete purge before their row transaction; the sweep re-checks its INNER JOIN under the lease, fork_document.go:433-441; the runner has read the row), so no retry loop wedges; a stale snapshot fails closed. One generation read per purge is correct for the prior-run purge (D7: current generation) and leaves U9's stamped purge to the explicit-generation body.
- EVIDENCE: purge.go:337-358; user_delete.go:540-570; fork_document.go:381-394, :433-441; runner.go:419-422.
- D1 timing: at the tip no non-test code writes `knowledgebase.vision_generation` (grep of writers finds only task-row and attempt fields), so between U6 and U7 every read returns 0 and L2 is trivially safe. L2's "a bump needs 0 points in the current generation" argument therefore binds U7: U7's bump must keep that refusal, or L2's single read becomes unsafe.
- SCOPE: correct the L2 sentence; add the U7 binding to L2. SUSPECTED, outside U6: U9 reaches the purger through the `Purger` interface (runner.go:161-163), so its explicit-generation entry may need an interface extension or a type assertion.

### U6-05 Medium — UNIT U6 pins (Q4) — VERIFIED (static; no mutant run)
- VERDICT: several §2 failure states and mutants are not pinned or can survive.
- REASON:
  - L2 read error (not just no row) → error before the token bump: no pin (E8 is no-row only).
  - L3 read error → returned before any write: no pin (E10 covers no profile only).
  - L1 "encode refused → error before any request": E1 checks only the name helper; no lifecycle method pin with an out-of-range generation and a request-counting fake.
  - E12 survives "stop at first error" if the failing name is last in sorted order: fail the first sorted name and assert the later two dropped.
  - §2 "an absent current collection is skipped": no pin at gN (absent `…_g17_vision`, legacy collection still read/written/deleted) for E2-E4.
  - E11 has no owned generation above the row's former value (Codex). Kept as a cheap cell: the row is gone after the commit, so a cutoff needs a pre-commit read, but nothing forbids an implementation from carrying one.
  - E17 lacks the refused/failed user-delete row transaction → no drop case (E15's twin); no response-path pin for a listing failure (E13 is helper-level).
- EVIDENCE: u6_design.md:92-103, :109-137; PLAN.md:467.
- SCOPE: pins only.

### U6-06 Low — UNIT U6 §4 done criteria — VERIFIED
- VERDICT: "`codegraph callers VisionName` shows only U10's literal 0 left" fails if U6 lands before U5.
- REASON: `forkquery/registry.go:248` (`VisionName(tenant, ds.ID, 0)`) is U5's (u5_design.md S4); U6 is declared independent of U5.
- EVIDENCE: registry.go:248; labdata/selection.go:29; u6_design.md:9-11, :149.
- SCOPE: the criterion names both remaining sites or is checked after U5.

### U6-07 Low — UNIT U6 L4 (reviewer agent) — VERIFIED
- VERDICT: the post-commit drop's context is unspecified.
- REASON: the neighbouring post-commit steps detach from the request (`dropUpstreamStoreAfterDelete` crud.go:759 and user_delete.go:592 use `context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)`; `wipeVisualGraphAfterDelete` crud.go:778). If the implementation reuses `cleanupCtx` (bounded from before the purges, crud.go:536) or the request context, a client disconnect or an elapsed bound after the commit turns into a listing error and an orphan.
- EVIDENCE: crud.go:536, :754-760, :778; user_delete.go:591-593.
- SCOPE: L4 names the detached, bounded context for both deletes; one pin (cancelled request context after the commit still drops).

### U6-08 Low — UNIT U6 §0 (reviewer agent) — VERIFIED
- VERDICT: §0 lists the fakes but not the test callers of the deleted and re-signed functions.
- REASON: `Client.DropDatasetVision` and `forkrun.DropDatasetVision` are deleted; test callers include vision_lifecycle_test.go:232, purge_test.go:495-532, forkrun/forkmode_off_test.go:63, forksettings/golden_test.go:611, storage_test.go:373,380 and the two integration files. Compile catches them; the risk is that off-mode and gate pins are deleted instead of carried (see U6-03).
- EVIDENCE: codegraph callers output above.
- SCOPE: §0 list.

## Verified clean
- L5: keeping the settings route at `kb.VisionGeneration` from its `GetByID` read (fork_vision_settings.go:361) and carrying it to the drop is correct and minimal until U7 deletes the drop/stage drop/wipe (PLAN.md:431); at generation 0 the bytes are unchanged.
- L4 for dataset delete: the guard (crud.go:546 defer) is still held after the commit; the locking document recheck (crud.go:680-692) refuses late documents; run and enrichment attempts (the gateway creators; enrichment lease fork_enrichment.go:128) hold the document run lease, so no recreate after the drop except the PLAN W4 residual.
- L4 reporting shapes: dataset delete success map already carries `errors: []string{}` (crud.go:517-520) and the handler passes it through (handler/dataset.go:942-950); user delete appends warning lines to `DeletedDetails` (user_delete.go:198-200).
- `OwnsVisionCollection` requires 32-hex ids (vision_name.go:30, :109); dataset ids are 32 lowercase hex: created by `common.GenerateToken()` (crud.go CreateDataset `kbID := common.GenerateToken()`, fork_routes.go:318; token.go:139-141 strips the dashes of `uuid.New()`), and the delete route normalizes ids through `uuid.Parse` (helpers.go:259-268); tenant ids come from `common.GenerateToken()` (service/user.go:146, admin/service.go:223). E11 fixtures must use 32-hex ids or the pin cannot match.
- L3 `GetWithVisionGeneration` is one INNER JOIN statement; no profile → nil as today (fork_profile.go:108-120); off fork mode `engineVision` returns first.

## Verdict
Codex: REVISE. Reviewer agent: APPROVE WITH CHANGES. U6-02, U6-03, U6-05, U6-07, U6-08 are design text and pins.
U6-01 qualifies D7's RC-479 delete-half claim for user delete (a pre-existing residual, not a U6 regression): it needs
the operator's call between recording it and adding a locking recheck to user delete.
