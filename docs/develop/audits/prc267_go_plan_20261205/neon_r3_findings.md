# Neon r3 findings (agy gemini-4-neon-high, round 3, operator-authorised beyond the cap; 2026-12-05)

Run: default mode + read-only allowlist, `--sandbox`, about 9 minutes; tree unchanged. Brief: r2→r3b delta of PLAN.md at `54f21089c`. Verbatim output below; the lead re-read every finding (PLAN.md §7, neon r3).

Round 3 review of the r2→r3b delta ([plan_r2_to_r3b.diff](file:///tmp/claude-1000/s/477244659073/scratchpad/neon_r3/plan_r2_to_r3b.diff)) against [PLAN.md](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md), [sol_r2_findings.md](/docs/develop/audits/prc267_go_plan_20261205/sol_r2_findings.md), and HEAD source. No files were modified and no tests/scripts were run; all runtime/behavioral claims below are marked **INFERRED**.

**Summary by review question:**
- **R2-4, R2-5, R2-7, R2-8, RC-480 removal, and `narrow_models` (`information_schema.columns`)**: resolved cleanly and verified against HEAD ([canonical_answer.py:44,171-207](/vision_sidecar/canonical_answer.py#L44), [fork_vision_settings.go:453-465](/internal/service/dataset/fork_vision_settings.go#L453-L465)).
- **Q1a (U9 `MarkCompletedIfGeneration`, R2-2/R2-3):** `markFailed` + `recordTerminalPipelineLog` ([ingestion_service.go:974-977](/internal/ingestion/service/ingestion_service.go#L974-L977)) and DB-truth message settlement in `settleMessage`/`safeGetTerminal` ([ingestion_service.go:1114-1119,1129-1138](/internal/ingestion/service/ingestion_service.go#L1114-L1119)) match HEAD. However, the named signature `MarkCompletedIfGeneration(tx, ...)` cannot emit its lifecycle event after commit (Finding 1), and U9 still carries a stale r2 retry sentence, an unclosed stamped-generation purge gap on `markFailed` failure/redelivery, and a non-nilable `(Output, error)` plumbing signature (Finding 2).
- **Q1b & Q1c (Backfill & enrich single name source, R2-1):** D2 and D3 were updated, but §3 U3 still names "enrichment attempt" instead of "enrichment backfill", §4 U3 still omits both R2-1 pins, D2's "makes no read of its own" is contradicted by `PrepareEnrich` reading shared `SQLStore.Profile` and `in.KB`, and D3 omits the parse run as the primary G2 verdict writer (Finding 3).
- **Q1d (r3b D2 consistency):** No other section of `PLAN.md` still claims D2 is forced (`§1:32-34`, `D2:162`, `§7:472` align). One minor factual slip remains inside D2's new text on the importer writing default `0` (Finding 7).
- **Other r3/r3b gaps:** R2-9 left D3 contradicting the new pin (Finding 4), R2-6 left a circular `Needs: U0-U11` in U12 (Finding 5), and r3b's RC-377 PageRank F-E port is missing from §3 U8 and targets a helper shared with non-fork `UpdateDataset` (Finding 6).

---

### 1. `MarkCompletedIfGeneration(tx, ...)` cannot emit its lifecycle event after commit, and leaves non-RUNNING task handling unstated [High]
- UNIT: D7 / U9 (`PLAN.md:310-321`, `:378`, `:415`)
- VERDICT: REVISE
- REASON:
  - D7 names `MarkCompletedIfGeneration(tx, taskID, kbID, stamp)` as a transaction-scoped variant that "emits its lifecycle event only **after** the commit" and "writes nothing on a mismatch: the transaction rolls back and the task stays RUNNING".
  - `IngestionTaskService` ([ingestion_task_service.go](/internal/service/ingestion_task_service.go)) and `Ingestor` ([ingestion_service.go](/internal/ingestion/service/ingestion_service.go)) live in different Go packages, and `emitLifecycleEvent` ([ingestion_task_service.go:172](/internal/service/ingestion_task_service.go#L172)) is unexported on `*IngestionTaskService`.
  - **INFERRED:** If `MarkCompletedIfGeneration` accepts a caller-owned `tx *gorm.DB`, `tx` has not committed when `MarkCompletedIfGeneration` returns: calling `s.emitLifecycleEvent` inside it repeats R2-2's pre-commit emission bug, while `completeOrSettle` in `internal/ingestion/service` cannot call unexported `emitLifecycleEvent` after committing `tx`. By contrast, `IngestionTaskService` already owns its transactions internally on `dao.DB` (see `stopUnstartedTask` at [ingestion_task_service.go:555-590](/internal/service/ingestion_task_service.go#L555-L590)): taking `(ctx, taskID, kbID, stamp)` instead of `tx` lets `MarkCompletedIfGeneration` run `FOR SHARE` + status validation/CAS inside one `dao.DB.WithContext(ctx).Transaction(...)` and call `s.emitLifecycleEvent` strictly after `Transaction` returns `nil`.
  - The specification also omits what `MarkCompletedIfGeneration` returns when the task row inside the transaction is already terminal (`COMPLETED`/`STOPPED`/`FAILED`) or `STOPPING` (concurrent user cancel). `MarkCompleted` ([ingestion_task_service.go:589-592](/internal/service/ingestion_task_service.go#L589-L592)) returns `nil` on already-terminal tasks and delegates `STOPPING` through `transition` (`InvalidTaskTransitionError`) so `completeOrSettle` ([ingestion_service.go:1025-1033](/internal/ingestion/service/ingestion_service.go#L1025-L1033)) can call `settleToTerminal`. **INFERRED:** If the generation check runs before any terminal/status short-circuit, a mismatch always rolls back with `ErrVisionGenerationChanged`; on a matching generation, preserving `InvalidTaskTransitionError`/`TaskStatusConflictError` for `STOPPING` keeps concurrent stop settlement intact, while returning `nil` without emitting on an already-terminal row preserves idempotency (or explicitly stating non-RUNNING returns a conflict error if already-terminal should not re-emit).
- EVIDENCE:
  - [PLAN.md:310-321](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L310-L321)
  - [ingestion_task_service.go:172-191](/internal/service/ingestion_task_service.go#L172-L191), [ingestion_task_service.go:555-598](/internal/service/ingestion_task_service.go#L555-L598), [ingestion_task_service.go:842-863](/internal/service/ingestion_task_service.go#L842-L863)
  - [ingestion_service.go:1014-1067](/internal/ingestion/service/ingestion_service.go#L1014-L1067)
- SCOPE: D7 "The check" (`PLAN.md:310-321`) and §3 U9 (`:378`): change signature to `MarkCompletedIfGeneration(ctx, taskID, kbID, stamp)` owning the `dao.DB` transaction and emitting only after commit; state the check order and return error for `STOPPING`/already-terminal rows.

### 2. U9 mismatch path: stale r2 retry rationale, stamped-generation purge gap on `markFailed` failure/redelivery, and non-nilable `(Output, error)` plumbing [Medium]
- UNIT: D7 / U9 (`PLAN.md:307-309`, `:318`, `:322-338`, `:341-346`)
- VERDICT: SHIP WITH FIXES
- REASON:
  - **Stale retry rationale (`PLAN.md:322-324`):** "The retry" still says `completeTask`'s 3-try retry "otherwise runs again, finds the task FAILED and settles it through `settleToTerminal` with nil." That contradicts r3b's `:314-316` (the gate writes nothing on a mismatch; the task stays RUNNING) and HEAD ([ingestion_task_service.go:589-590](/internal/service/ingestion_task_service.go#L589-L590) returns `nil` before `settleToTerminal`). **INFERRED:** `backoff.Permanent(ErrVisionGenerationChanged)` is still necessary to prevent 2 wasted retries and to prevent a concurrent stop/fail between tries from turning retry 2–3 into a `nil` completion, so the rationale should state the actual r3b reason.
  - **Stamped-generation purge on `markFailed` failure/redelivery (`PLAN.md:334-338`, `:341-342`):** r3b states that if `markFailed` fails, the task stays RUNNING, `settleMessage` Nacks ([ingestion_service.go:1114-1119](/internal/ingestion/service/ingestion_service.go#L1114-L1119), `safeGetTerminal` at [:1129-1138](/internal/ingestion/service/ingestion_service.go#L1129-L1138)), and redelivery runs a fresh fork run (`TransitionTaskToRunning` at [ingestion_task_service.go:319-320](/internal/service/ingestion_task_service.go#L319-L320) → `handleAndExecute` at [ingestion_service.go:621-653](/internal/ingestion/service/ingestion_service.go#L621-L653), **INFERRED**) which "purges the prior output and takes a new snapshot (`runner.go:414-417`)." However, `:341` specifies that `runner.go:414-417`'s prior-run purge targets only the **current** generation plus legacy, NOT the failed run's **stamped** generation. **INFERRED:** If the mismatch branch gates the stamped-generation purge on `markFailed` succeeding, a failed `markFailed` skips the stamped purge and the redelivered run then deletes the ledger ([purge.go:158-159](/internal/ingestion/forkrun/purge.go#L158-L159)) while leaving the old generation's points behind. State explicitly that the mismatch branch runs the stamped-generation purge regardless of `markFailed`'s outcome (or record a failed `markFailed` alongside `:344-346`'s orphan gap).
  - **Plumbing signature mismatch (`PLAN.md:308`, `:312`, `:318`):** `:318` specifies "`runDocumentTask` returns `(Output, error)` instead of `error`", which contradicts `:308` ("Non-fork tasks pass nil, and no gate runs for them. A fork run that returns no stamp is an error before completion"): a non-pointer `forkrun.Output` value cannot be `nil`, and its zero `VisionGeneration` (`0`) collides with gen-0 and non-fork tasks. It must carry a pointer (e.g., `(*int32, error)` or `(*forkrun.Output, error)` with a `*int32` stamp, distinguishing fork vs non-fork). Additionally, `:308` still writes `completeTask(ctx, taskID, stamp *int32)` without `kbID` (`task.DatasetID`), which `MarkCompletedIfGeneration` requires (`:312`). Note also that `Ingestor.runDocumentTask` ([ingestion_service.go:148](/internal/ingestion/service/ingestion_service.go#L148)) is a func field overridden ~45 times across 12+ test files in `internal/ingestion/service/`.
- EVIDENCE:
  - [PLAN.md:307-346](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L307-L346)
  - [ingestion_service.go:148](/internal/ingestion/service/ingestion_service.go#L148), [:621-653](/internal/ingestion/service/ingestion_service.go#L621-L653), [:944-992](/internal/ingestion/service/ingestion_service.go#L944-L992), [:1114-1138](/internal/ingestion/service/ingestion_service.go#L1114-L1138)
  - [ingestion_task_service.go:319-320](/internal/service/ingestion_task_service.go#L319-L320), [:589-590](/internal/service/ingestion_task_service.go#L589-L590)
  - [runner.go:414-418](/internal/ingestion/forkrun/runner.go#L414-L418), [purge.go:128-160](/internal/ingestion/forkrun/purge.go#L128-L160)
- SCOPE: D7 (`PLAN.md:307-346`): fix `:322-324` retry text; clarify stamped-generation purge ordering vs `markFailed` failure; change `(Output, error)` to a nilable carrier (e.g., `(*int32, error)` or a pending-stamp slot matching `pendingEnrichment`) and add `kbID` to `completeTask`.

### 3. R2-1 incomplete in §3 U3 and §4 U3 pins; `PrepareEnrich` live-read nuance and D3 primary G2 writer omission [Medium]
- UNIT: D2 (`PLAN.md:190-198`), D3 (`:207`), §3 U3 (`:372`), §4 U3 (`:409`)
- VERDICT: SHIP WITH FIXES
- REASON:
  - **§3 U3 contradicts D2/D3 and omits backfill:** `PLAN.md:372` was not updated in r3/r3b and still reads `Every settings-generation reader and refresher of D2 (run start, enrichment attempt, Finish requeue, hold release, VisualGraphInput) reads vision_generation in the same statement`. It still names **"enrichment attempt"** instead of **"enrichment backfill"** and omits wiring the backfill's profile read ([enrichment.go:901](/internal/ingestion/forkrun/enrichment.go#L901)), plan request ([enrichment.go:942-943](/internal/ingestion/forkrun/enrichment.go#L942-L943); note `:942` builds `scope` and `:943` sends `planRequest`), and verdict write ([enrichment.go:953-955](/internal/ingestion/forkrun/enrichment.go#L953-L955)).
  - **§4 U3 pins still omit both R2-1 pins:** [sol_r2_findings.md:48](/docs/develop/audits/prc267_go_plan_20261205/sol_r2_findings.md#L48) requested `U3 pins: a gN backfill; an attempt whose queued S differs from the live one`. Neither pin was added to `PLAN.md:409`.
  - **Enrich single-source hazard on `PrepareEnrich`'s existing reads:** D2 (`:196`) states "**An enrichment attempt makes no read of its own.**" At HEAD, `PrepareEnrich` *does* call `r.Store.Profile(ctx, kb.ID)` ([enrich.go:110](/internal/ingestion/forkrun/enrich.go#L110)) for `PlanConfigs`, and `prepareForkEnrichment` calls `LoadFromIngestionTask` ([fork_enrichment.go:202](/internal/ingestion/service/fork_enrichment.go#L202)) which loads `docCtx.KB`. Because `SQLStore.Profile` ([store.go:26](/internal/ingestion/forkrun/store.go#L26)) is shared with `runner.go:300`, `enrichment.go:901`, and `visualgraph.go:102`, adding the `knowledgebase` JOIN to `Profile` puts live `vision_generation` values on both `profile` and `in.KB` inside `PrepareEnrich`. **INFERRED:** Unless U3 explicitly states that `PrepareEnrich` makes no *generation* read and must ignore both `profile` and `in.KB`, an implementer can accidentally source `vision_generation` from `profile`/`in.KB` at one of enrich's collection-naming sites — `scope` ([enrich.go:181](/internal/ingestion/forkrun/enrich.go#L181)), `forkTask` ([enrich.go:182](/internal/ingestion/forkrun/enrich.go#L182)), `attempt.VisionCollection` ([enrich.go:201](/internal/ingestion/forkrun/enrich.go#L201)), and via `forkindex.Attempt` into `g.visionReadName` ([forkindex/enrichment.go:170](/internal/ingestion/forkindex/enrichment.go#L170), used even when the vision collection does not yet exist per [enrich.go:300-320](/internal/ingestion/forkrun/enrich.go#L300-L320)) and `initVision` ([visiongateway.go:57](/internal/ingestion/forkindex/visiongateway.go#L57)) — breaking pairing with `v.SettingsGeneration` ([enrich.go:206](/internal/ingestion/forkrun/enrich.go#L206)).
  - **D3 enrich row omits the primary G2 verdict writer:** `PLAN.md:207` says `the G2 verdict (written by the backfill, Finish requeue or hold release from one D2 read)`, omitting the parse run itself (`runner.go:300,445` → `createEnrichmentRow` at [fork_enrichment.go:28-35](/internal/ingestion/service/fork_enrichment.go#L28-L35)), which writes the G2 verdict for normal parses.
- EVIDENCE:
  - [PLAN.md:190-198](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L190-L198), [:207](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L207), [:372](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L372), [:409](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L409)
  - [enrichment.go:901,942-955](/internal/ingestion/forkrun/enrichment.go#L901), [enrich.go:110,181-207,300-320](/internal/ingestion/forkrun/enrich.go#L110), [fork_enrichment.go:28-35,202](/internal/ingestion/service/fork_enrichment.go#L28-L35), [forkindex/enrichment.go:170](/internal/ingestion/forkindex/enrichment.go#L170), [visiongateway.go:57](/internal/ingestion/forkindex/visiongateway.go#L57), [store.go:26](/internal/ingestion/forkrun/store.go#L26)
- SCOPE: D2 (`:190-198`), D3 (`:207`), §3 U3 (`:372`), §4 U3 (`:409`): replace "enrichment attempt" with "enrichment backfill" in U3 and wire backfill's plan request (`:942-943`) + verdict (`:953-955`); add the parse run to D3's G2 verdict writers; qualify D2's "no read of its own" to "no generation read of its own" (explicitly ignoring `profile`/`in.KB` in `PrepareEnrich`); add both R2-1 pins to §4 U3.

### 4. r3b RC-377 PageRank F-E port is omitted from §3 U8 and targets a helper shared with non-fork `UpdateDataset` [Medium]
- UNIT: D6 (`PLAN.md:273-279`), §3 U8 (`:377`), §4 U8 (`:414`)
- VERDICT: SHIP WITH FIXES
- REASON:
  - r3b added prod's F-E PageRank port (`ErrIndexNotFound` at `update.go:603-607`, retry skip at `fork_routes.go:691`, write-back on failure) to D6 (`:273-279`) and §4 U8 pins (`:414`), but **§3 U8 (`PLAN.md:377`) was not updated** and still lists only `D6: post-commit converge, strict reader, D3 texts, RC-377 suffix`.
  - CodeGraph shows `updateDatasetPagerankChunks` ([update.go:594-609](/internal/service/dataset/update.go#L594-L609)) has **two callers**: `UpdateForkDataset` ([fork_routes.go:746](/internal/service/dataset/fork_routes.go#L746)) and non-fork `UpdateDataset` ([update.go:519](/internal/service/dataset/update.go#L519)). Unlike the planned fork path, non-fork `UpdateDataset` ([update.go:518-522](/internal/service/dataset/update.go#L518-L522)) performs no `pagerank` write-back on failure. **INFERRED:** Removing the `ErrIndexNotFound` swallow in shared `updateDatasetPagerankChunks` without isolating it to the fork route (or adding write-back to `UpdateDataset`) silently breaks non-fork `UpdateDataset` on datasets with no text index yet and leaves their saved `pagerank` un-reverted.
  - Minor factual wording at `:274`: `fork_routes.go:746` already runs the PageRank store write *after* the row transaction commits ([fork_routes.go:731](/internal/service/dataset/fork_routes.go#L731)); what is missing is the strict `ErrIndexNotFound` error, the `kb.Pagerank` write-back on failure (matching prod [dataset_api_service.py:1096-1102](file:///home/jo/rf/ragflow_p1/api/apps/services/dataset_api_service.py#L1096-L1102)), and D3's committed-save response text.
- EVIDENCE:
  - [PLAN.md:273-279](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L273-L279), [:377](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L377), [:414](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L414)
  - [update.go:518-522,594-609](/internal/service/dataset/update.go#L518-L522), [fork_routes.go:691-698,731-749](/internal/service/dataset/fork_routes.go#L691-L698)
  - Prod reference: [dataset_api_service.py:1084-1102](file:///home/jo/rf/ragflow_p1/api/apps/services/dataset_api_service.py#L1084-L1102)
- SCOPE: D6 (`:273-279`) and §3 U8 (`:377`): add the PageRank F-E port to U8's job cell and state whether the strict `ErrIndexNotFound` behavior + write-back is fork-route-only (leaving non-fork `UpdateDataset` untouched) or applied to both callers.

### 5. R2-9 incomplete: D3 still says `get_vision_generations` behaves "as `get_by_ids` is" (contradicting the pin), and the pin is placed in U5 without the empty-id case [Low]
- UNIT: D3 (`PLAN.md:210`), §4 U4/U5 (`:410-411`)
- VERDICT: SHIP WITH FIXES
- REASON:
  - D3 (`PLAN.md:210`) was left unchanged and still says ``install_kb_adapters` (`canonical_query.py:529`, shared by query, probe and answer) gains `get_vision_generations` answered from the frame rows, as `get_by_ids` is.`
  - `kb_get_by_ids` ([canonical_query.py:532-541](/vision_sidecar/canonical_query.py#L532-L541)) **raises `SideEffectDenied("kb_scope")`** for any id absent from the frame, directly contradicting the new R2-9 pin (`PLAN.md:411`: "omits it, as prod does (not a raise)").
  - The adapter lives in **U4** (`PLAN.md:373`), not U5 (`:374`), and the pin omits the empty-id (`""`) case that prod filters out ([knowledgebase_service.py:497](file:///home/jo/rf/ragflow_p1/api/db/services/knowledgebase_service.py#L497)) and that R2-9's SCOPE explicitly named.
- EVIDENCE:
  - [PLAN.md:210](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L210), [:373](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L373), [:411](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L411)
  - [canonical_query.py:529-550](/vision_sidecar/canonical_query.py#L529-L550), [knowledgebase_service.py:495-500](file:///home/jo/rf/ragflow_p1/api/db/services/knowledgebase_service.py#L495-L500)
  - [sol_r2_findings.md:152-161](/docs/develop/audits/prc267_go_plan_20261205/sol_r2_findings.md#L152-L161)
- SCOPE: D3 (`:210`) and §4 U4/U5 (`:410-411`): state the omit-absent / drop-empty contract in D3 (removing "as `get_by_ids` is" for missing-id behavior) and move/add the empty-id + absent-id pin under U4.

### 6. R2-6 incomplete: U12 `Needs` still lists `U0-U11`, creating a circular dependency with the reordered U11 [Low]
- UNIT: §3 U11 / U12 / Order (`PLAN.md:380-385`)
- VERDICT: SHIP WITH FIXES
- REASON:
  - r3 moved `U11` after `U12 → U11b` on the Order line (`PLAN.md:384`), and U11's `Needs` is `all` (`:380`), but U12's `Needs` column (`:382`) was left as `U0-U11, reviews`, leaving a cycle (`U12` needs `U11`, `U11` needs `U12` and `U11b`).
- EVIDENCE:
  - [PLAN.md:380-385](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L380-L385)
- SCOPE: §3 U12 `Needs` cell (`:382`): change `U0-U11, reviews` to `U0-U10, reviews`.

### 7. r3b D2 carrier rationale inaccurately says the lab-data importer writes default `0` [Low]
- UNIT: D2 (`PLAN.md:166`, `:170-171`)
- VERDICT: NOTE
- REASON:
  - Q1d check: no other section of `PLAN.md` still claims D2 is forced (`§1:32-34`, `D2:162`, `§7:472` are consistent).
  - Inside D2's new r3b prose, `:170-171` states that the whole-struct `Knowledgebase` writers ("two creates and the importer") are "all writing the default 0". The two creates write `0`, but the importer ([importer.go:644,654](/internal/forkquery/labdata/importer.go#L644) via `mapKnowledgebase`) writes prod's `vision_generation` value (which can be `gN > 0`, as D2 `:166` and U10 `:379,416` themselves state).
- EVIDENCE:
  - [PLAN.md:166-171](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L166-L171), [:379](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L379), [:416](/docs/develop/audits/prc267_go_plan_20261205/PLAN.md#L416)
  - [importer.go:644-654](/internal/forkquery/labdata/importer.go#L644-L654)
- SCOPE: D2 (`:171`): change "all writing the default 0" to "the two creates writing 0 and the importer copying prod's value".

---

## Impact checked
Checked via MCP `codegraph_explore` (verbatim source, callers, dynamic-dispatch links, and blast radius) before judging claims:
- `internal/ingestion/service/ingestion_service.go`: `Ingestor`, `runTask`, `runDocumentTask` (dynamic field + `defaultRunDocumentTask`), `completeTask`, `completeOrSettle`, `settleToTerminal`, `markFailed`, `settleMessage`, `safeGetTerminal`, `recordTerminalPipelineLog`, `handleAndExecute`
- `internal/service/ingestion_task_service.go` & `internal/dao/ingestion_task.go`: `MarkCompleted`, `MarkFailed`, `markFailed`, `stopUnstartedTask`, `TransitionTaskToRunning`, `transition`, `emitLifecycleEvent`, `UpdateStatusIfCurrent`
- `internal/ingestion/service/fork_document.go` & `internal/ingestion/service/fork_enrichment.go`: `runForkDocument`, `createEnrichmentRow`, `prepareForkEnrichment`, `sweepForkEnrichmentMarkers`
- `internal/ingestion/forkrun/`: `Runner.Run`, `Runner.PrepareEnrich`, `EnrichmentBackfill.Queue`, `queueSource`, `EnrichmentRows.Create`, `rearmRow`, `EnrichmentRows.Finish`, `EnrichmentRows.release`, `EnrichmentVerdict`, `settingsGenerationOf`, `VisualGraphInput`, `SQLStore.Profile`, `SQLStore.SettingsGeneration`, `PurgeDocument`
- `internal/ingestion/forkindex/`: `Gateway.initVision`, `Gateway.initEnrichment` (`visionReadName` verified via grep across `internal/ingestion/forkindex/`)
- `internal/dao/`: `ArmBuild`, `writeBuild`, `ForkProfileDAO.Get`, `ForkProfileDAO.SettingsGeneration`, `migrateForkSettingsGeneration`, `requireForkSettingsBackfill`
- `internal/service/dataset/`: `UpdateForkDataset`, `updateForkDatasetPass`, `updateDatasetPagerankChunks`, `planForkVisionSteps`, `updateForkDatasetVision`, `applyInTx`, `runForkVisionSteps`
- `internal/forkquery/labdata/`: `mapKnowledgebase`
- `vision_sidecar/`: `narrow_models`, `MaskedColumn`, `install_kb_adapters`

---

APPROVE WITH CHANGES
