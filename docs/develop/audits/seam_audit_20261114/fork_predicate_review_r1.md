Reviewer: codex gpt-6.1-sol (profile: default). Codex exit 0, `git status` showed no tracked changes afterwards. Every finding below was checked against the code; the Source column says who found it (Codex / own).

## Impact checked
- Codex: `codegraph callers|node` on every ForkProfileDAO method, NewForkGuard, ForkGuard, the profile helpers, the lifecycle guards and the marker ops. `codegraph impact` could not resolve the four stored `forkGuard` fields, so Serena find_referencing_symbols covered them and found no extra invocation.
- Own: `codegraph callers` on GuardDocumentsByID, GuardForkDocuments, requireForkSettingsBackfill, forkPurgeCandidates, visualGraphGateRows, MarkVisualGraphDue, AnyForkProfile, leaseForkRun, forkProfileOf, sweepForkEnrichmentMarkers, NewForkGuard, Classify, ProfileConfig(s), SnapshotDocumentConfig, DeleteDocumentConfigs, DeleteByDataset, ForkProfileDAO.Get (--file), hasForkProfile, SetVisionDocAvailability, DropDatasetVision, engineVision, applyForkKB, checkForkKB, PrepareForkReparseWith, CheckReset, BumpPurgeToken, DeleteVisualGraphMarker, DocumentConfigs, GetDocumentConfig, UpdateDocumentConfig, DueMarkers.
- Own greps (non-test Go): `fork_dataset_profile|fork_document_config`, `entity\.(ForkDatasetProfile|ForkDocumentConfig)`, `NewForkProfileDAO()`, `forkGuard(|guardFork(|ForkGuard`, `"qdrant"`/`ForkSettingsMode` spellings, `DOC_ENGINE` in docker/.

## Q1 Enumeration completeness
1. UNIT §2 | VERDICT incomplete (Medium) | Source Codex+own | VERIFIED
   REASON: upstream-owned entry points read fork tables but are missing from the table, so D3 as drafted does not reach them.
   EVIDENCE:
   - file delete: internal/service/file/file_delete.go:73 deleteSingleFile and :154 deleteFolderRecursive call forkrun.GuardDocumentsByID, a raw `JOIN fork_dataset_profile` (internal/ingestion/forkrun/purge.go:469). Process A, role lease.
   - document ingest: internal/service/document/document_ingest.go:158 calls PrepareForkReparseWith (document_reparse.go:39), which calls GuardDocumentsByID. Process A.
   - ingestor task delivery: ingestion_service.go:584 handleAndExecute calls leaseForkRun (fork_document.go:298), which calls forkProfileOf, a profile Get. This is a second per-task read besides row 13 (:1290). Process I.
   - StartParseDocuments (A, and S through sync_document.go:273):
     - document_parse.go:140 checkForkKB (when opts.ApplyKB);
     - :156 applyForkVisionToggle (ProfileConfig on its own tx, fork_document_update.go:663);
     - :174 applyForkKB (its own tx, fork_document_update.go:569).
   - Ingest: document_ingest.go:88 checkForkDocumentRow (ProfileConfig and DocumentConfigs, fork_document_update.go:612/619); :173, :211 and :240 applyForkVisionToggle.
   - dataset metadata config: internal/service/dataset/metadata.go:32 and :128 refuseForkMetadataConfig, which calls ProfileConfig unconditionally (fork_routes.go:765). Process A.
   - ingestor background:
     - ingestion_service.go:292 Start always runs startForkPurgeSweep, so the forkPurgeCandidates join on fork_dataset_profile (fork_document.go:357) runs at startup and every 30 s;
     - :294 startForkVisualGraphSweep (visualGraphGateSQL FROM fork_dataset_profile, fork_visual_graph.go:194) runs only when ingestor.visual_graph_sweep is on;
     - the enrichment-marker sweep (:293) reads only `task` (DueMarkers, enrichment_marker.go:92), so it is not a fork-table read.
   - marker (Low): dao.DeleteDatasetRows deletes the visual-graph marker and build rows from crud.go:653 and user_delete.go:1132. It reads no fork table and deletes nothing when fork mode is off.
   SCOPE: add these rows to §2. Gate the ingestor sweeps at their start boundary, not in their fork-owned bodies. Keep the tx of applyForkVisionToggle and applyForkKB.
2. UNIT §2 cells | VERDICT corrections (Low) | Source Codex+own | VERIFIED
   - row 28: user_delete.go:547 is a dao.DB pluck inside guardForkDocuments, before the delete tx. Its role is lease, not tx. The fork_document_config deletes at :1102 and :1105 are not listed.
   - rows 15, 17 and 24 also run in S. The syncer builds its own DocumentService (internal/syncer/syncer.go:60). Insert rollback calls deleteDocRecordWithCounters (sync_document.go:197); the update reparse reaches StartParseDocuments and clearParseResults (:273). Codex's prune-to-DeleteDocument path for row 15 is not opened: SUSPECTED.
   - row 21 is already engine-gated (crud.go:869 `d.ForkSettingsMode() && len(kbs) > 0`), so ListDatasets reads nothing when the engine is not Qdrant.
   - row 31 misses ForkSettingsMode at crud.go:64 (CreateDataset refusal), crud.go:869, document_dataset_update.go:600 and server/api/fork_models.go:22.
   - Correct as listed: rows 1-10, 12-14, 16, 18-20, 22 (handler/document.go:1349 and :1801 confirmed), 23, 25-27, 29 and 30.
   SCOPE: §2 cells only.
3. UNIT §3 D3 shapes | VERDICT gap (Medium) | Source own | VERIFIED
   REASON: some readers fit none of the four shapes (Scope, Guard, Of, Projection):
   - site 11: forkRoute reads through route store KnowledgebasesByIDs with a LEFT JOIN (forkquery/route/store.go:109; chat_fork.go:74);
   - the raw-JOIN readers: GuardDocumentsByID, forkPurgeCandidates and visualGraphGateSQL.
   So "each returns none without a database call" does not cover them.
   SCOPE: D3 names an early `!forkmode.Enabled()` return for each of them, or adds a fifth shape.

## Q2 Facts F1-F5
4. UNIT F2 | VERDICT wording qualification (Low) | Source Codex, rescoped by own check | VERIFIED
   - The stated rollback order is correct:
     - phase 1 adds rows in the order knowledgebase, profile, document, doc config (importer.go:654-668);
     - rollback deletes them in reverse, row by row, on im.db with no tx (importer.go:1343-1347).
   - No other writer creates a row: SetVisionSettings, WriteVisionState and UpdateConfig only update, and backfillForkDataset skips when the profile is missing (migration.go:1545-1551).
   - Only the sentence "No path adds or removes a profile on a live dataset" (and its echo at document_apply_parser_config.go:184-186) ignores the importer-rollback interval. D4 already accounts for that interval.
   SCOPE: qualify the sentence.
5. UNIT F4 | VERDICT incomplete, and two checks must stay out of D1 (Medium) | Source Codex+own | VERIFIED
   (a) Fork-mode spellings missing from F4:
   - the ForkSettingsMode callers at crud.go:64, :869, document_dataset_update.go:600 and server/api/fork_models.go:22;
   - the VisionStore holder at service/dataset/fork_vision_settings.go:53, the same shape as engineVision.
   (b) Engine-capability checks, not fork-mode signals:
   - checkRename at document_dataset_update.go:895 (the engine cannot rename indexed chunks);
   - dropUserChunkStore at user_delete.go:572;
   - user_delete.go:316, which F4 does list: "the qdrant engine refuses memory messages (L17)". That is a capability of the engine, not the fork.
   D1 must leave these three as engine checks. If they were moved behind forkmode.Enabled(), they would break once the connector goes upstream.
   (c) The signal is Config.DocEngineType(). The DOC_ENGINE environment variable takes precedence over service_conf (config/general_config.go:105-109, environments.go:151). D1 must read the effective value, not only service_conf.
   SCOPE: F4 list and D1 text.
- F1, F3 and F5: no error found. F1 has exactly two creators: fork_routes.go:316 and importer.go:656.

## Q3 D2+D3 exactness
6. UNIT D2 importer clause | VERDICT unsound as written (Medium) | Source own | VERIFIED
   REASON:
   - The importer has no non-test entry point. It runs only as TestManualImportLab (import_manual_test.go, manual tag), configured by env vars and LabTargets, not by service_conf.
   - "Needs Qdrant" refers to its own lab transport (importer.go:516), not to the configured document engine.
   - So "it also refuses when fork mode is off" has no signal to read. If the importer runs while an api, ingestor or syncer that started with fork mode off is up, it creates profiles after their startup check, and a gated "none" is then wrong.
   SCOPE: D2 states where the importer gets fork mode (for example, it reads the same DocEngineType/forkmode key), or makes "stack stopped during import" an explicit precondition.
7. UNIT D2/D3 runtime exactness | VERDICT SUSPECTED gap (Low-Medium) | Source own
   REASON:
   - The check runs once at startup, and each process reads the mode at its own start.
   - The mode can differ between processes:
     - DOC_ENGINE comes from docker/.env:36 and overrides service_conf;
     - a partial restart during an engine change runs processes on mixed configuration.
     In that case a fork-on api can create a profile after a fork-off ingestor passed the check with 0 rows.
   - A backup restore while processes run (F2) has the same effect.
   - I found no lab compose override of DOC_ENGINE per service, so this is operational, not observed.
   SCOPE: D2 states the precondition (all processes on one effective mode; restore and import only with the stack stopped), or adds a cheap cross-process check.
- Migrations: backfillForkDataset creates only fork_document_config rows for existing profiles; it creates no profile. Admin only deletes. No counterexample beyond 6 and 7. Note that requireForkSettingsBackfill (database.go:398) already reads a fork marker at every InitDB, which is a startup read and consistent with D3's "run time" wording.

## Q4 D4/D5/D6
- D4 (Low wording, own, VERIFIED): rows are created by the api and the importer, and removed by the api, the admin, the importer rollback and a restore. The ingestor and syncer write no profile rows. So "three processes plus the importer" overstates it. The conclusion (no process-local cache) holds.
- D5: no flaw. chat_session.go:1267 runs forkRoute, then the upstream branch. A dialog with no kbIDs returns before the read (chat_fork.go:76-78).
- D6: no flaw. Projections fail on a read error today. Once the missing sites in finding 1 are gated, the "no read off fork mode" premise holds.

## Verdict
SHIP WITH FIXES (design only). §2 needs the missing sites from finding 1, and D3 needs a gate for the shapes outside its API (finding 3). D2 needs the importer's mode source or a stated precondition (finding 6). F4 needs the capability/signal split and the DOC_ENGINE precedence (finding 5). Until then, D3's claim that a deployment in upstream's configuration "touches no fork table at run time" is not true. None of these are code regressions; they are gaps in the design.
