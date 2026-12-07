# WP17 step 2 pin table (read-only, HEAD 5df5bd9ce vs v1.1.0)

Data: /tmp/claude-1000/s/451195747235/scratchpad/wp17s2_pins.tsv (103 L rows, then M1..M6d rows). Columns: id, title, anchors, in_conflict, pins, pin_status, tier, conflict_files, missing_pins.

## Method and limits

- Sections parsed from go_lab_rebase_prompt.md headings `## L<n>` (L59, L61, L62, L63 do not exist: 103 invariants, L1..L107).
- Anchors: paths in the section's "Anchors" bullet (whole section if none), basenames resolved via `git ls-files`. 19 sections name no code path (L4,L11,L15,L23,L35,L42,L44-L55,L95,L97); for these I added anchors from the functions named in the text (INFERRED, listed in the TSV). A directory anchor (trailing /) matches any conflict/both file beneath it.
- in_conflict: CONFLICT if any anchor is in conflict_map.tsv; else BOTH if in both.txt (both.txt also lists the conflict files, so BOTH = both-sides-clean); else none. Doc-prose paths outside the Anchors bullet are not counted (only L17, L18 had extra, already CONFLICT).
- Pins: regex `Test[A-Z_]\w*` / `test_\w*` / `*_test.go` / `*.test.ts(x)` over the whole section; checked with grep of `func Test...` / `def test_...` in internal cmd vision_sidecar. `Name*` = a documented prefix group (e.g. `TestMove_*`), matched by prefix. `FILE x` = a named test file. Tier = `//go:build` line in first 15 lines (none = unit); Python = pytest, web = jest (not run here).
- pin_status: EXISTS (all named pins found), PARTIAL (some named pins absent at HEAD, listed in missing_pins), MISSING (named, none found), NO-PIN (section names no test). A PARTIAL/NO-PIN verdict means the DOC names no pin; an unnamed pin may exist (e.g. L83 has a unit pin the doc does not name, L60 pins by prose file glob chunkstore_*_test.go).
- A green name-existence check says nothing about whether the pin bites; no test was run.

## Counts

- Invariants total: 103
- Touching CONFLICT files: 39 (BOTH-only: 14; none: 50)
- With no existing pin: 7 (NO-PIN 6, MISSING 1); none of them touches a CONFLICT file. Partial (some documented pin names absent): 11, of which CONFLICT: 5.

## CONFLICT invariants
L6, L7, L12, L17, L18, L19, L24, L27, L30, L32, L33, L34, L36, L38, L39, L42, L45, L46, L47, L48, L49, L50, L52, L53, L54, L55, L57, L65, L75, L79, L83, L84, L88, L95, L99, L100, L101, L102, L104

## No named pin
- L4 (none) NO-PIN: Fork rows reach Qdrant only through the sidecar's index mode (rewritten 2026-10-
- L5 (none) MISSING: The PDF outline goes through upstream's metadata path (2026-10-03)
- L9 (none) NO-PIN: The sidecar runs the fork worker's default chunking path (2026-10-03)
- L11 (none) NO-PIN: Every lab invariant serves full fork parity (operator goal, 2026-10-03)
- L14 (none) NO-PIN: Model egress is a single-destination raw TCP forwarder (operator decision, 2026-
- L60 (none) NO-PIN: Upstream datasets on the qdrant engine live in one collection per dataset, writt
- L69 (BOTH) NO-PIN: The lab web is a separate nginx project on 127.0.0.1:13000 (W6 f1, operator deci

## Stale or renamed pin names (documented, absent at HEAD)
- L5 (none): FILE internal/ingestion/service/fork_canonical_chain_test.go
- L8 (none): test_result_carries_metadata_delta_and_rejects_delimiter_children
- L13 (none): test_the_query_tokenises_in_english_whatever_the_datasets_language
- L18 (CONFLICT): TestCreateDatasetStoresTheForksFullConfig
- L19 (CONFLICT): TestEnrichmentMarkerLeavesAFailedRow
- L21 (none): TestFoldEqualsApplyingEachRangeInTurn
- L25 (none): TestUpdateForkDatasetVisionStoreSteps
- L28 (BOTH): TestDocumentStatusToggleLeavesTheTOCRowAvailableAfterDisableAndEnable, TestRefusedVisionBodyRecordsNoRegionStamp, TestTOCProvenanceEqualsTheSourceChunksRegionUnit, TestTOCProvenanceMayBePresentOrAbsentButNeverOffShape
- L33 (CONFLICT): TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin
- L38 (CONFLICT): TestApplyDatasetParserConfigRefusesForkDatasets
- L41 (none): TestRenameNameLimitFollowsTheEngine, TestUploadNameRefusalFollowsTheEngine
- L53 (CONFLICT): TestLinkDatasetFileKeepsTheObjectWhenTheRollbackFails

Candidate current names seen: TestBootstrapPasswordFileWriteFailureRefusesTheAdmin (internal/admin/bootstrap_test.go:372, L33), TestLinkDatasetFileKeepsTheTargetObject (internal/service/document/file2document_copy_test.go:291, L53). For the others no candidate was looked up. L5 names fork_canonical_chain_test.go, which does not exist.

## Must-keeps M1..M6 (full cells in the TSV)

- M1 NO-PIN, and a bigger finding. HEAD internal/handler/dataset_artifact.go:501-515 DeleteDocumentGraph gates only through datasetOwner (:53), which checks permission.OperationRead on the dataset. The file is in neither conflict_map nor both.txt, so the merge takes upstream's version wholesale. v1.1.0's DeleteDocumentGraph (handler:795-826) does GetUser, loads the kb, then calls checkDocumentGraphWrite, which is a stub returning nil under `//go:build !ee` (v1.1.0:internal/handler/dataset_artifact_permission_stub.go). It no longer calls datasetOwner. So after a clean merge a !ee build has no dataset/document permission check on that DELETE (any authenticated user who knows ids). The same stub file also makes checkDatasetArtifactWrite/artifactWriteAllowed/readableArtifactSources permissive. No test names the route or DeleteDocumentGraph at HEAD or at v1.1.0 (only dataset_artifact_topn_test.go, GET topn).
- M2 EXISTS, unit: TestAddFileFromKBRequiresTheDatasetFolder (internal/service/document/add_file_from_kb_lock_test.go:16) and dao twin (internal/dao/file_object_test.go, call at :370), TestLockParentFolderRequiresAFolder (:389). They assert ErrParentFolderGone on sqlite, i.e. the LockParentFolder call exists and refuses; they do not prove row-lock blocking. document_upload.go and dao/file.go are CONFLICT.
- M3: L6 EXISTS unit (metadata_lock_test.go, doc_state_test.go, kvrocks/lock_test.go) + 1 integration (kvrocks/lock_integration_test.go); document_metadata.go and doc_state.go are CONFLICT. L24 EXISTS unit (19 names, fork_document_test.go, document_test.go, forkrun tests). L48 PARTIAL: UploadFile/space/addFileFromKB/LockParentFolder pinned; CreateFolder (file_folder.go:509, CONFLICT) has tests in file_folder_test.go but none named for the parent lock or ErrParentFolderGone. L83: 3 documented pins are MySQL integration only; unit order pins exist but are unnamed in the doc (TestDeleteDatasetLocksTheFolderThenTheDocuments crud_delete_late_document_test.go:162, ...RefusesALateDocument:80, ...KeepsALockConflict:186). No unit pin found for the commit-head re-read or delete ErrFileLinked beyond the integration test (INFERRED: not searched beyond L83 names).
- M4 PARTIAL, unit. v1.1.0 adds engine.ChunkGrouper (engine/group.go) and types.RowWalker (engine/walk.go uses `docEngine.(types.RowWalker)`); only ES and Infinity implement them, qdrant does not. HEAD router (internal/engine/fork_qdrant_router.go) lists methods explicitly, 3 fields, no embedding. TestRouterCoversTheBoundedMethodSet (fork_qdrant_router_test.go:~445) forces every exported method of *qdrant.DocEngine onto the router (or routerWithheld, currently empty) and bans embedding, so it fails if qdrant gains GroupChunks/WalkRows without routing. No test asserts the router does NOT implement ChunkGrouper/RowWalker, and none routes such methods like Search. WalkRows on the router currently falls back to offset paging through Search (v1.1.0 walk.go:64) and no pin covers that fallback on fork datasets.
- M5 PARTIAL, unit: fork route pinned by TestUpdateForkDatasetRenamesTheFolderAfterTheDatasetLock (internal/service/dataset/fork_rename_folder_test.go:137, records a FOR-locking read on knowledgebase before the file update, same tx). Upstream UpdateDataset (update.go:187) has no test referencing lockAccessibleDatasetForUpdate. update.go is BOTH; fork_routes.go none.
- M6: AsyncChat guard EXISTS unit (chat_fork_test.go:52,76; feature_gate_test.go:57,89; fork_visible_answer_test.go:149,260; chat_pipeline.go CONFLICT). Dataset delete purge/vision/VG EXISTS unit (crud_delete_test.go:120, crud_vision_delete_test.go:216, crud_visual_graph_delete_test.go:231, forkmode_off_test.go:113; crud.go CONFLICT). withMigrateLock PARTIAL: function pinned (fork_settings_test.go:526 unit, migrate_lock_name_test.go:13 unit, migrate_lock_mysql_integration_test.go:299 integration), but no test found that InitDB (dao/database.go:379, CONFLICT) calls it. Flags EXISTS unit: cmd/fork_abstain_test.go:23,75; cmd/repair_linked_files_test.go:20,140 (ragflow_server.go CONFLICT).

## Search notes
Pin lookup used `git grep`/grep on `func Test<Name>` across internal, cmd, vision_sidecar. A missed pin would be a test with a renamed function or a subtest `t.Run` name, so "stale" entries are doc-name drift, not proof of no coverage. Jest pins (web) are checked by file existence only.


## COUNTS
invariants total: 103; touching CONFLICT files: 39; with no existing pin: 7 (named-pin-less 6 + MISSING 1); partial: 11
