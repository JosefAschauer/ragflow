# U14 invariant verification, part A: L1-L23 (read-only)

Tree: /home/jo/rf/ragflow_go-wp17, branch wp17/merge-v110, tip b3435a7e5 (BASE 72032afa8, TAG 43ee1ef65).
Document: docs/develop/go_lab_rebase_prompt.md lines 18-1327 (L1-L23); L108 (4878-5116) read as context.
Method: brief /tmp/claude-1000/s/922271093055/scratchpad/verifier_brief.md; format of
audits/vision_critical_path_20261018/d16_invariant_verification.md.

## SUMMARY

BROKEN (1, text-level, behaviour-preserving merge regression):
- L7: the rule sentence "It runs once, in `SetDocumentMetadata`" (line 336) is true at BASE (one call site,
  `72032afa8:internal/service/document/document_metadata.go:64`) and false at the tip: the merge kept the tag's
  `writeDocumentMetadataStore` (its own split, the tag helper `splitCombinedDocumentMetadataValues`,
  `43ee1ef65:internal/service/document/document_metadata.go:603-614`) and pointed it at the lab's fork port
  `common.SplitCombinedMetadataValues` (tip :640; recorded in `inputs/u3/report_layer4b_r4.md:32-34`). Behaviour
  of the L7 purpose holds: the split is the fork port on every path and no path splits twice (callers below).
  SCOPE: line 336 text only ("once per write path: `SetDocumentMetadata` :68, `writeDocumentMetadataStore` :640").

ANCHOR-STALE (3 sections):
- L17 (merge-induced): "the `qdrant` case in `internal/engine/global.go`" (line 838) and the Anchors entry
  `internal/engine/global.go` (line 898) → `internal/engine/backends_default.go:74-87` (`newDocEngine`,
  `//go:build !desktop`); the tag moved engine construction out of global.go. Line 874 ("`InitDocEngine`'s
  `qdrant` case") likewise → `newDocEngine`'s qdrant case. Rule unchanged.
- L18 (pre-existing): "the non-fork `applyDatasetParserConfig`" (line 975) → non-fork branch of
  `DocumentService.ApplyDatasetParserConfig` (document_apply_parser_config.go:43); the recorded lock-order
  exception (knowledgebase before documents) is still true.
- L19 (text): "through the unchanged `docState.apply`: absolute counts (with L16) and the folded metadata delta"
  (lines 1098-1099). Merge part: `apply` is no longer unchanged (the tag added `recordParseVersion` and
  `removeDroppedChunks`, doc_state.go:83-123, and it returns an error the fork run now returns,
  fork_document.go:298-300). Pre-existing part: the metadata never goes through `apply` for a fork run
  (`replayForkMetadata`, fork_document.go:291-295; `forkPipelineResult` carries no `Metadata`), same as L5.

Already flagged in the document for U14, re-confirmed, not counted: L5 body (fork metadata goes through
`replayForkMetadata`, not `apply`/`mergeDocMetadata`); L13 SV-a paragraph (U0 note).

UNVERIFIABLE parts (runtime only): L14 reachability probes; L10 weight hashes; L1 `vendor_tool.py verify` not run
(byte identity to BASE proven by equal tree hashes, below).

Counts: 23 sections; HOLDS 19 (incl. L14 at configuration level); HOLDS with ANCHOR-STALE 3 (L17, L18, L19);
BROKEN 1 (L7, text-level). Pins: 94/94 Go `Test*` names and all 43 Python names/files named in the range exist at
the tip (negative control: a bogus name returns 0 hits).

Observations for the U14 rewrite (not breaks):
- L16/L19: `recordParseVersion` (doc_state.go:200-275) runs for every fork result. In this tree (`!ee`) every call
  in it is a stub (`chunkversion.OpenChunkIDs`/`AppendTombstones`/`AppendEmptyParseBaseline`,
  internal/service/chunkversion/stub.go:35,51,57; `datasetversion.ReserveVersion`/`RecordContentVersion*`/
  `FlushStates`, internal/service/datasetversion/stub.go:44,69,75,88): no write, no tombstone, `(nil, nil)`, so a
  fork run cannot fail there in CE. An `ee` build would run it for fork documents with empty `WrittenChunkIDs`,
  tombstoning every open chunk id of the document (enterprise-merge check, not this tree).
- L5: a fork metadata replay failure is a WARN and the run still succeeds (fork_document.go:293-295).
- New engine-delete sinks since BASE (comm over internal/, cmd/, tools/) outside L23's document paths:
  knowledge_compile/writer.go:1150,1967,1979,2006 and task/knowledge_compiler_wiring.go:635 (compile products),
  task/pipeline_executor.go:967 (upstream canvas pipeline; fork documents never reach it, L19 selector). Owned by
  later sections (compile/L40+), not judged here.

## Global facts

- `git rev-parse 72032afa8:vision_sidecar b3435a7e5:vision_sidecar` both `60d00eb62070f96d0f0d8b2a12946e01d3ec8d1a`
  and unfiltered `git diff --quiet ... -- vision_sidecar` exits 0: the sidecar (vendor tree, manifest,
  canonical*.py, every Python pin) is byte-identical to BASE. Python-only invariants inherit BASE's state.
- Pin files diffed BASE..tip: none loosened. metadata_lock_test.go (context helper only), fork_snapshot_test.go
  (1 line), crud_delete_lockorder_test.go (+4/-1), doc_state_test.go (+163, adds DR cells), fork_document_test.go
  (lost-lease pin widened to both cancel branches plus a user-stop control), ingestion_task_service_test.go
  (+231/-5), metadata_utils_test.go (+76); dao/fork_settings_test.go lost `TestMigrateLockRunsWithoutALockOffMySQL`
  (pinned the removed `withMigrateLock`; replaced by `internal/migration/lock_test.go`
  `TestMigrationLockRunsInOneTransactionOnSQLite`); user_delete_{refusal,lockorder,fork}_test.go are new files at
  the tip carrying the pins that existed at BASE elsewhere. purge_test.go, docengine_test.go,
  utility/metadata_test.go unchanged.
- Every one of the 94 Go `Test*` names cited in lines 18-1327 exists at the tip (`git grep "func <name>"`
  b3435a7e5). Three are new since BASE and are the merge's own (L18 migrate lock:
  `TestMigrateWaitsForTheMigrateLockOnMySQL`, `TestMigrationAppliesNoStepAfterItsLockIsLostOnMySQL`,
  `TestMigrationLockRunsInOneTransactionOnSQLite`; L23: `TestRemoveDroppedChunksKeepsForkProfileRows`).
  Prefix cites (`TestGatewayCheckpointRead*`, `TestFailureDocument…`) match existing functions.
- Every Python pin, class and harness file named in the range exists at the tip (git grep over
  vision_sidecar; `entrypoint_pin.py`, `index_trial.py`, `verify_index_readback.py`, `test_pdf_text_layer.py`,
  `test_vendored_inv171.py` present).
- Merge-touched anchors in this range (diff BASE..tip): forkrun (2 files, a comment-digest re-record and a test
  `InitDB` signature), forkindex (1 comment), forksettings (1 comment) are effectively unchanged;
  kvrocks/redis.go +55 adds only `splitIntoBatches` and `Client.DeleteMany` (no lock method changed);
  visioncanonical, metadata_lock.go, python_str.go, kb_prompt.go, fork_profile.go
  (entity, dao), locktest, transient_error.go, compose.go-egress.yml, golabegress, golabforkindex unchanged.
  Heavily touched: document_metadata.go, doc_state.go, ingestion_task_service.go, ingestion_service.go,
  fork_document.go, engine/qdrant (13 files), global.go, doc_engine_config.go, dataset/crud.go,
  document_crud.go, user_delete.go (new file at tip), dao/migration.go, dao/database.go, internal/migration
  (new package), cmd/ragflow_server.go, handler/document.go, document_dataset_update.go.

## Per-section verdicts

### L1 — vendored fork source byte-identical
VERDICT: HOLDS. vision_sidecar diff BASE..tip empty; manifest, vendor tree, `test_vendor.py` pins
(`test_real_manifest_bytes_and_origins`, `test_byte_drift_and_missing_and_unexpected`,
`test_cached_foreign_module_fails`), `LAB_CHANGES`, `CLOSURE_RESIDUE`, `test_pdf_text_layer.py`,
`test_vendored_inv171.py` present. Go pins named in the RC-49 bullet (`TestValidateIndexResultVisionRegionSkips`,
`TestValidateIndexResultAcceptsTheSidecarsVisionResult` in visioncanonical/index_test.go,
`TestPlanAndRangeTasksCarryTheSameConfigs`, `TestRunnerReportsSkippedRegionImages` in forkrun/runner_test.go) exist.
`vendor_tool.py verify` was not run (read-only role); byte identity to BASE is shown by the empty diff.

### L2 — fork canonical rows never normalized by Go
VERDICT: HOLDS. internal/visioncanonical unchanged BASE..tip (validate.go, json.go). Pins
`TestResultPreservesCanonicalData`, `TestResultContentValidation`, `TestOpenPayloadPropertyNames`,
`TestBoundaryOwnershipFields` in validate_test.go; Python `test_complete_chunks_are_preserved_with_fork_timestamps`
present.

### L3 — sidecar fails closed; processes recorded
VERDICT: HOLDS. canonical.py, canonical_bootstrap.py and visioncanonical/validate.go (`validExecuted`) unchanged.
All nine pins present (`TestExecutedInventoryKept` in validate_test.go; Python pins in vision_sidecar).

### L4 — fork rows reach Qdrant only through index mode
VERDICT: HOLDS. `ApplyForkCanonical`/`objectPut` absent at the tip (git grep empty). Fork rows leave Go only via
forkrun → sidecar index mode → forkindex gateway; `runForkDocument` (internal/ingestion/service/fork_document.go:266)
calls `runner.Run`, `replayForkMetadata`, `docState.apply` only; no `chunkIndexWriter`/`processOutput`/DocEngine
insert on that path. Merge change: `docState.apply` now returns an error and `runForkDocument` returns it
(fork_document.go:298-300); counts only, not rows.

### L5 — PDF outline through upstream's metadata path
VERDICT: HOLDS (pin) / body stale, pre-existing and already flagged in the section ("rewritten in U14").
Pin `TestForkRunOutlineReachesDocumentMetadata` exists (internal/ingestion/service/fork_document_test.go). The
actual path at the tip: `runForkDocument` → `replayForkMetadata` (internal/ingestion/service/doc_state.go:344-362:
`WithDocumentMetadataLock` → `GetDocumentMetadataByID` → `forkrun.ReplayMetadata` → `SetDocumentMetadata`), not
`docStateUpdater.apply` → `mergeDocMetadata`; `forkPipelineResult` (fork_document.go:308-320) carries no
`Metadata`, so `apply`'s merge branch (doc_state.go:93-97) never runs for a fork run. Same as BASE (the replay
existed at BASE; only the `apply` error return changed). For the U14 rewrite: a replay failure is a WARN and the
run still succeeds (fork_document.go:293-295).

### L6 — metadata lock and lease policy
VERDICT: HOLDS. Merge-amended paragraph (lines 293-301) cites tip lines; all checked and correct:
document_metadata.go `GetDocumentMetadataByID` :176-200, lease check :741-747, key-delete :748-752, write
:758-765 (`writeDocumentMetadataStore` at :763), unchanged skip :896-898, failed counts :878-884/:899-905,
`CodeServerError` :928-929; metadata_lock.go fail-open :84-98, `replacementLeaseValid` :103-110. Rule checks:
`SetDocumentMetadata` (:44-87) self-locks and refuses replacement without lease (:73-75); `DeleteDocumentMetadata`
(:92-100) needs the lease; `DeleteDocumentAllMetadata` (:139-173) locks, no lease; `replaceDocumentMetadata`
(:681-704), `mergeDocMetadata` and `applyBuiltInMetadata` (doc_state.go:309-342, :365-400) and
`BatchUpdateDocumentMetadatas` (:879) hold one lock across read and write. Key `doc_metadata_<id>`, 60 s / 30 s
(metadata_lock.go:29-30, :66). `DistributedLock.AcquireWithin`/`Renew`/`Owned` at
internal/engine/kvrocks/redis.go:1111/1140/1154. Merge-introduced metadata writers enumerated (codegraph callers):
`patchDocumentMetadata` ← `BatchUpdateDocumentMetadatas` only (inside the lock, lease check :745);
`writeDocumentMetadataSnapshot`/`clearDocumentMetadataStore` ← `replaceDocumentMetadata` only (own lock, lease check
:695); `replaceDocumentMetadata` ← `UpdateDatasetDocument` (document_dataset_update.go:487) and the fork PATCH
`BeforeWrites` (fork_document_update.go:550). New engine metadata sinks since BASE (comm of sink lines over
internal/, cmd/, tools/) are exactly these three in document_metadata.go. Pins in metadata_lock_test.go, kvrocks/lock_test.go,
lock_integration_test.go, `TestDocStateUpdater_MetadataMergesHoldTheDocumentLock`,
`TestBatchUpdateReadsAndWritesInsideTheLock`, `TestDocumentMetadataLockKeyMatchesFork` present.

### L7 — metadata merge and split follow the fork
VERDICT: BROKEN by letter (one sentence; merge regression; behaviour-preserving). See SUMMARY; the bullets below
are the evidence. Callers (codegraph): `writeDocumentMetadataStore` ← `patchDocumentMetadata` (:763),
`writeDocumentMetadataSnapshot` (:675) ← `replaceDocumentMetadata` (:701) only; `SetDocumentMetadata` calls neither.
The tag's own split helper is not used; the lab port is (record `inputs/u3/report_layer4b_r4.md:32-34`).
- `utility.UpdateMetadataTo` is still the fork port; the merge only swapped `dedupeStrings`'s body for
  `common.Deduplicate` (first-occurrence order kept; internal/common/idenfication.go:24-39) with a nil→`[]string{}`
  guard: same result.
- The tag's split in doc_state.go (`43ee1ef65:internal/ingestion/service/doc_state.go:304`) was not taken: no
  `SplitCombinedMetadataValues` in doc_state.go at the tip.
- Stale text: "It runs once, in `SetDocumentMetadata`" (line 336). At the tip it is called in
  `SetDocumentMetadata` (document_metadata.go:68) and in the tag's `writeDocumentMetadataStore` (:640), which the
  replace (`writeDocumentMetadataSnapshot`, :655-679) and batch-patch (`patchDocumentMetadata`, :763) paths use.
  Each path splits once (no path reaches both), so no double split; correction: "once per write path:
  `SetDocumentMetadata` (:68) and `writeDocumentMetadataStore` (:640)". Merge-introduced text drift, not a
  behaviour regression.
- Pins `TestSplitCombinedMetadataValues`, `TestPythonStr`, internal/utility/metadata_test.go present.

### L8 — delimiter parent/child rows fail closed
VERDICT: HOLDS. `delimiterChild` (internal/visioncanonical/validate.go:423-427, applied at :390) and
`serialize_result` (vision_sidecar/canonical.py) unchanged. Pins `TestResultRejections` and
`test_result_carries_metadata_writes_and_rejects_delimiter_children` present.

### L9 — sidecar runs the fork worker's default chunking path
VERDICT: HOLDS. Sidecar-only; `load_chunk_service` at vision_sidecar/canonical_bootstrap.py:580 unchanged;
manual pin `docs/develop/audits/go_applier_20261003/entrypoint_pin.py` present (not run: manual, isolated container).

### L10 — Docling with production-identical weights
VERDICT: HOLDS. `LOCAL_LAYOUT_PARSERS` (canonical.py:31), `canonical_workdir` (canonical_bootstrap.py:271), `/lab-hf`
(:205, :303, :336) unchanged; Go side `canonicalWorkdir` (internal/ingestion/forkrun/runner.go:654) and
`Runner.canonicalRange` (:577) unchanged. Pins `CanonicalWorkdirTests`, `test_local_layout_parsers_admitted`,
`TestCanonicalWorkdirIsRemovedAfterTheChildOnEveryOutcome`,
`TestProcessSidecarCanonicalPassesTheWorkdirOnACopyOfTheCommand` (forkrun/lookahead_test.go) present. Weight hashes
are a runtime property (not re-hashed here).

### L11 — every lab invariant serves full fork parity
VERDICT: HOLDS (goal statement; no code anchor or pin to check).

### L12 — structural metadata never a rendered attribute
VERDICT: HOLDS. `StructuralMetadataKeys`/`DocumentAttributes` at internal/common/metadata_utils.go:674-685;
`AttachDocMetaToChunks` applies `DocumentAttributes` (internal/service/metadata.go:445); `formatChunkEntry` renders
attributes only (internal/service/kb_prompt.go:120; file unchanged). Merge change in metadata.go: the tag's
`FetchDocMetaByKB` now batches one `SearchMetadata` with `kb_id` as a list; the Qdrant metadata reader accepts a
string-list `kb_id` (`parseMetadataCondition`, internal/engine/qdrant/docengine.go:809-831), so the reader still
works on qdrant. Pin internal/service/structural_metadata_test.go present.

### L13 — index-mode seam runs the fork's own index path
VERDICT: HOLDS. Sidecar unchanged. Go side: no `chunk_credit` in internal/entity; `QdrantTextSparse` is set in
fork_document.go:149 and sent from forkrun/runner.go:1007, enrich.go:195, visualgraph.go:125 and the query workers
(internal/server/api/fork_retrieval.go:195, :320); `ProductionQdrant` absent. Merge change in fork_retrieval.go: a
wiring helper `wireForkRetrievalEntries` (+8 lines), no settings change. Pins (`TestGatewayCheckpointRead*`,
`TestGoTaskTableHasNoChunkCredit`, `TestForkQdrantTextSparseConfig`, `TestTOCIndexRequestIsWhatTheSidecarReads`,
`TestVisionIndexRequestIsWhatTheSidecarReads`, the Python classes) present. The U0 note (lines 486-489) already
marks the SV-a paragraph stale for U14; not re-judged here.

### L14 — model egress single-destination forwarder
VERDICT: HOLDS at configuration level; runtime probes UNVERIFIABLE in a read-only pass.
docker/compose.go-egress.yml and tools/golabegress unchanged BASE..tip; the forwarders named in the section are in
compose.go-egress.yml (`chat-cloud-egress` :144, `answer-chat-egress` :178, `answer-xai-egress` :247,
`answer-litellm-egress` :299, `q1e-lab-proxy` :433). compose.go-app.yml changed only the admin command line
(`--init-superuser` dropped, R16/L33), no network change. Probe scripts and `egress-negative-probes.log` present.
Reachability is a runtime property for the U13 deploy.

### L15 — validating gateway for every fork index mutation
VERDICT: HOLDS. internal/ingestion/forkindex changed by one comment line (enrichment.go header); tools/golabforkindex
unchanged. `textFilterIndexes` has the 10 fields of RC-40 (forkindex/gateway.go:753-757), `visionFilterIndexes` the
six (:758-759). Pins `internal/ingestion/forkindex/*_test.go` incl. `TestRollbackDeleteKeepsInFlightUpsertInJournal`
present. (Pre-existing wording: `scripts/ensure_qdrant_filter_indexes.py` lives at
`vision_sidecar/vendor/scripts/ensure_qdrant_filter_indexes.py`; the section says "vendored", so not counted stale.)

### L16 — a new run takes its document's counts out of the knowledge base
VERDICT: HOLDS. `resetDocumentForRun` (internal/service/ingestion_task_service.go:439-466): document row
`FOR UPDATE`, counters zeroed, knowledgebase `chunk_num`/`token_num` decremented with a clamp at 0, one transaction;
called from `PrepareValidatedRun` (:473-479). The merge rewrote much of the file (+410/-111) but not this rule. The
rerun path `clearDocumentAndKBCountersForRerun` remains (internal/service/document/document_parse.go:535, called
:493). Pins `TestPrepareValidatedRunTakesDocumentCountsOutOfKnowledgebase`,
`TestForkRedeliveryAfterCountsDoesNotDoubleCount` present. `ApplyDocCounts` (document_crud.go:161-195) takes the
same order: document row `FOR UPDATE` (:164), then the knowledgebase (:189). The fork run's `docState.apply` now
runs `recordParseVersion` and returns its error (doc_state.go:117-121; fork_document.go:298-300); in this `!ee`
tree every call in it is a stub returning nil (SUMMARY observations), so it cannot fail a fork run here.

### L17 — Qdrant is a registered DocEngine with a per-method contract
VERDICT: HOLDS, ANCHOR-STALE.
- Stale (merge-induced): "the `qdrant` case in `internal/engine/global.go`" (line 838). The tag moved engine
  construction out of global.go (`InitDocEngine` now calls `newDocEngine`); the qdrant case is at
  `internal/engine/backends_default.go:74-87` (`//go:build !desktop`; the `desktop` build links Infinity only,
  backends_desktop.go:35-40). The case still builds `newQdrantEngine(client, forkindex.TextWriteFence(...))`. Same
  correction for the Anchors line (line 898: `internal/engine/global.go` → `internal/engine/backends_default.go`).
- Config: qdrant section with fork keys/defaults (internal/server/config/doc_engine_config.go:133-156, defaults
  host `qdrant`, 6333, timeout 10, `url`/`https`); `DOC_ENGINE=qdrant` accepted (environments.go:158);
  `GetAllConfigs` case (internal/server/config.go:249-250).
- Every method of the tip `DocEngine` interface (internal/engine/engine.go:44-) is named in
  internal/engine/qdrant/COVERAGE.md (scripted check, no miss); the tag added no interface method.
- `DropChunkStore(index, "")` refused (qdrant/docengine.go:636-639); router keeps fork datasets on the bounded
  engine (internal/engine/fork_qdrant_router.go:197-206).
- U10 error text (merge-amended, lines 881-896): `StatusError` carries method, path, code and `http.StatusText`
  only (qdrant/connector.go:47-60); `RequestError` text is the fixed class (:78-89), classes at :186-237,
  errno tokens via `connectionClass` (:65-73); `send` is the only `http.Do` in the package (:182). Oversize and
  byte-limit returns plain (:191-201).
- Pins docengine_test.go, send_errors_test.go, internal/syncer/qdrant_transient_test.go,
  `TestTextWriteFenceFollowsTheFork`, `TestQdrantConfigUsesTheForksKeys`, `TestDocEngineQdrantLive`,
  `TestDeleteUserOnQdrantDropsPerDataset`, `TestDeleteUserOnQdrantRefusesMemoriesBeforeTouchingStorage` present.

### L18 — fork profile and configuration in fork-owned tables
VERDICT: HOLDS, ANCHOR-STALE (one pre-existing name).
- Merge-amended cites, all checked at the tip and correct: `autoMigrateModels` registers `ForkDatasetProfile`,
  `ForkDocumentConfig` (internal/dao/database.go:623-624); `deleteDocRecordWithCounters`
  (internal/service/document/document_crud.go:678-726: file2document read+delete first (:682-697, DA), document row,
  knowledgebase counters, fork config); `deleteDataset` ingestion tasks `FOR UPDATE` in id order with their logs
  (internal/service/dataset/crud.go:763-781); `migration.Migrate` (internal/migration/runner.go:78-90; baseline
  :104-116; `migrateForkSteps` :88); `withMigrationLock` lock.go:41, lock name :36, 30 min :19, timeout error :27,
  `raiseSingleConnectionPool` :67, SQLite one transaction :44-54, Postgres `pg_try_advisory_lock` :152-179;
  `MigrateLegacy` database.go:719; `migrateForkSteps` internal/migration/fork_steps.go:21, `forkStepsReady` :38,
  `RequireEnrichmentVerdictsMigrated` :42; `dao.MigrateForkSteps` (dao/fork_steps.go:19-21),
  `ForkStepsReady` :38-51; start refusal cmd/ragflow_server.go:551-566 (message :562), standalone refused under
  fork mode :544-546; scripts/restart_ingestor.sh:34; forksettings/create_test.go:85-93.
- Rules: `NeedsMigration` is true on an unversioned/older database or a pending lab step, independent of
  `--not-check-database` for the lab step (runner.go:53-73); `docker/entrypoint.sh` (rewritten by the tag) still has
  no migrate step (`exec bin/ragflow_server "$@"`, :45). Admin user delete (new file internal/service/user_delete.go,
  the tag's `DeleteTx`): blocked-task refusal in the pre-stage before any external delete (:209-214) and again under
  the row locks (`lockDeletedTasks`, comment :1122; the row order of `deleteDatabaseRows` was confirmed from its
  comments :1114-1122 and the lock-order pins, not read statement by statement); row transaction alone retried via `dao.RetryLockConflicts`
  (:170-180; 1213/1205, `lockConflictAttempts = 3`, internal/dao/lock_conflict.go:37,41). The STOPPING sweep cited
  (purge sweep every 30 s) exists (`sweepForkStoppingTasks`, internal/ingestion/service/fork_document.go, added by
  the merge, DZ). Every document insert goes through `InsertDocument`/`insertDocumentTx` (`DocumentDAO.Create` has
  no caller; codegraph: `insertDocumentTx` ← `InsertDocument` (document_crud.go:515), `copyDocumentToDataset`
  (document_upload.go:226; itself ← `linkDatasetFile`, file2document.go:440) and `insertLinkedDocument`
  (file2document.go:326); the tag's `UploadEmptyDocument` path is document_upload.go:292), so the single-creator
  rule stands. The only other `Create(doc)` writers are the lab-data importer (forkquery/labdata/importer.go:716,
  copies production rows, as the section says) and a test helper.
- Stale (pre-existing; the name did not exist at BASE either): "the non-fork `applyDatasetParserConfig`" (line 975)
  → the non-fork branch of `DocumentService.ApplyDatasetParserConfig`
  (internal/service/document/document_apply_parser_config.go:43; it still locks the knowledgebase row (:64-66)
  before the documents (:111-126), so the recorded exception is still true).
- All 30+ pins named exist (list in Global facts); the three migrate-lock pins are new with the merge.

### L19 — fork-profile documents run the fork's parse path in upstream's lifecycle
VERDICT: HOLDS, ANCHOR-STALE (text, lines 1098-1099: "the unchanged `docState.apply` ... and the folded metadata
delta"; see SUMMARY). Selector `forkProfileOf` → `runForkDocument` is the only fork branch in `defaultRunDocumentTask`
(internal/ingestion/service/ingestion_service.go:1524-1530), before any pipeline executor. `refuseCustomPipeline`
(forkrun/admit.go:147) is the first check of `Runner.Run` (forkrun/runner.go:311) and of admission (admit.go:257).
No `/datasets/:id/index` route at the tip (router.go has only `skills` `/index`). S6 marker writers
`forkrun.MarkEnrichmentDue` called from the document PATCH (`WriteParserConfig`,
internal/service/document/fork_document_update.go:532) and the dataset update
(internal/service/dataset/fork_vision_settings.go:469); `DueMarkers` read by the ingestor pass
(internal/ingestion/service/fork_enrichment.go:345-350). forkrun unchanged by the merge. All pins named
(Go and Python) present.

### L20 — parse-task split is the fork's `queue_tasks`
VERDICT: HOLDS. internal/visioncanonical/plan.go and vision_sidecar/canonical_plan.py unchanged. Pins
`TestValidatePlanResult`, `TestManualPlanThroughTheRealSidecar` (manual tag), `PlanRecordTests` present.

### L21 — one ledger row per range; objects inventoried before stored
VERDICT: HOLDS. forkrun/runner.go and store.go unchanged by the merge; `forkrun.ReplayMetadata` (forkrun/metadata.go:147)
applied once under the metadata lock by `replayForkMetadata` (doc_state.go:344-362). All eight pins present. The
coverage gap the section records (reversed fold not caught) is pre-existing and unchanged.

### L22 — ingestor runs the sidecar as a local child process
VERDICT: HOLDS. forkrun/sidecar.go, lease.go and visioncanonical/caller.go unchanged; `MAX_SOURCE` in canonical.py
unchanged. Pins `TestLostLeaseIsNotAUserStop`, `TestProcessFailureReportsOnlyABoundaryCode`, `TestFailureDocument…`,
`TestRangeFailureCarriesTheForksMessage`, `ResourceLimitTests`, `DoclingBoundaryTests` present.

### L23 — the fork purge
VERDICT: HOLDS. Merge-amended cites correct: vision image references read at internal/ingestion/forkrun/purge.go:162-179,
points deleted at :195-199; `removeDroppedChunks` deletes nothing for a fork profile or an unreadable profile
(internal/ingestion/service/doc_state.go:134-147; pin `TestRemoveDroppedChunksKeepsForkProfileRows`). Every upstream
delete/rerun path purges through a `forkrun.Guard` before its rows: `clearParseResults` (document_parse.go:461, :484;
`clearDocumentParseResults` delegates to it, :395-397), `deleteDocumentFull` (document_crud.go:374, :385),
`RemoveDocumentKeepFile` (:461, :466; codegraph: `deleteDocEngineData` ← only these two, at :406 and :481, after
the purge), the tag's `deleteDocumentChunkImages` (← `clearParseResults` only, document_parse.go:517, after the
purge at :484), dataset delete (dataset/crud.go:611, :616), connector rebuild
(internal/service/connector.go:1367-1371), plus file delete/folder paths (file_delete.go:110, :221;
file_folder.go:716) and user delete (user_delete.go:230). No other `Delete(&entity.Document{})` writer
(`DocumentDAO.Delete` has no caller). Engine delete errors are returned (dataset/crud.go:1262-1267,
connector.go:1382-1385); dataset delete passes metadata as `{"id": docIDs}` (:1265). Pins present.

## Failures in fixed shape

- UNIT L17 | VERDICT ANCHOR-STALE | REASON qdrant engine construction moved by the tag | EVIDENCE
  internal/engine/global.go has no qdrant case (`git diff 72032afa8 b3435a7e5 -- internal/engine/global.go`);
  internal/engine/backends_default.go:74-87 | SCOPE go_lab_rebase_prompt.md lines 838, 874 and 898 only.
- UNIT L7 | VERDICT BROKEN (text-level; merge regression: true at BASE, false at tip; behaviour-preserving) |
  REASON a second split call site (tag's store writer, re-pointed at the lab port) | EVIDENCE document_metadata.go:68,
  :640; `git grep SplitCombinedMetadataValues` at 72032afa8 (one site) and b3435a7e5 (two) | SCOPE
  go_lab_rebase_prompt.md line 336 only.
- UNIT L19 | VERDICT ANCHOR-STALE | REASON `apply` changed by the tag; fork metadata never went through it |
  EVIDENCE doc_state.go:83-123, fork_document.go:291-300 | SCOPE go_lab_rebase_prompt.md lines 1098-1099 only.
- UNIT L18 | VERDICT ANCHOR-STALE (pre-existing) | REASON symbol name never existed | EVIDENCE
  `git grep applyDatasetParserConfig 72032afa8 b3435a7e5` empty; document_apply_parser_config.go:43 | SCOPE
  go_lab_rebase_prompt.md line 975 only.

## Impact checked

Read-only commands, all in /home/jo/rf/ragflow_go-wp17:
- `git diff 72032afa8 b3435a7e5 --stat -- vision_sidecar` (empty); `git diff -U0 ... -- docs/develop/go_lab_rebase_prompt.md`
  (hunk map: merge-amended spans in range 293-301, 881-896, 909-1089, 1301-1303, 1318-1320).
- `git diff --shortstat 72032afa8 b3435a7e5 -- <each anchored path>` (list in Global facts); full diffs of forkrun,
  forkindex, forksettings, fork_document.go, metadata_utils.go, utility/metadata.go, service/metadata.go,
  engine/global.go, engine/engine.go, qdrant/docengine.go, fork_retrieval.go, compose.go-app.yml.
- Pin existence: `git grep -l -E "func <Name>" b3435a7e5|72032afa8 -- '*.go'` for all 94 names; `git grep -E
  "(def|class) <name>" b3435a7e5 -- vision_sidecar` for 43 Python names.
- Symbol existence: `git grep -n -E "func (\(...\) )?<sym>\(" b3435a7e5` for 24 L18 symbols; `git grep -n
  SplitCombinedMetadataValues` at BASE, TAG, tip; `git grep applyDatasetParserConfig` at BASE and tip.
- `git rev-parse 72032afa8:vision_sidecar b3435a7e5:vision_sidecar`; `rtk proxy git diff --quiet ... -- vision_sidecar`.
- CodeGraph CLI (`codegraph callers <sym>`): writeDocumentMetadataSnapshot, writeDocumentMetadataStore,
  clearDocumentMetadataStore, patchDocumentMetadata, replaceDocumentMetadata, insertDocumentTx,
  copyDocumentToDataset, deleteDocumentChunkImages, deleteDocEngineData.
- Sink diff: `git grep -h -E "\.(UpdateMetadata|DeleteMetadataKeys|DeleteMetadata|DeleteChunks|InsertMetadata)\(|
  Delete\(&entity\.Document\{\}\)|\.Create\(doc\)|SetDocumentMetadata\(" <rev> -- internal cmd tools ':!*_test.go'`
  at BASE and tip, whitespace-stripped, `sort -u`, `comm -13` (9 new lines, each classified above).
- Pin-file diffs `git diff --numstat 72032afa8 b3435a7e5 -- <pin files>` and the deleted lines of each.
- Stub reads: internal/service/chunkversion/stub.go, internal/service/datasetversion/stub.go (`//go:build !ee`).
- Other caller/writer sweeps (grep):
  `forkrun.Guard*`/`.Purge()` callers in internal/service; `.DeleteChunks(`/`.DeleteDocument(` in
  internal/service, handler, syncer; `Delete(&entity.Document{})` and `DocumentDAO.Delete` callers;
  `InsertDocument(`/`insertDocumentTx` and `Create(doc)` writers; `MarkEnrichmentDue(`/`DueMarkers(` callers;
  `QdrantTextSparse` readers; `refuseCustomPipeline` callers; DocEngine interface methods vs qdrant/COVERAGE.md
  (scripted, no miss); `.http.Do` in internal/engine/qdrant.
- Reads at tip: document_metadata.go, metadata_lock.go, doc_state.go, fork_document.go, ingestion_service.go
  (1516-1564), ingestion_task_service.go (430-500), qdrant/connector.go, docengine.go (636-642, 809-860, 990-1040),
  backends_default.go, backends_desktop.go, doc_engine_config.go, migration/{runner,lock,fork_steps}.go,
  dao/fork_steps.go, cmd/ragflow_server.go (538-570), user_delete.go (140-312), dataset/crud.go (755-785,
  1250-1269), document_crud.go (674-728), document_parse.go (390-440), purge.go (155-202), connector.go (1362-1388).
