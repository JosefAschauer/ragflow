# P-RC267 U6 implementation record (2026-12-07)

Implements `u6_design.md` r2b, including the §7 binding fixes from sol r2, on `prc267/go`. The work started at
`2e833f58b` (U5 done). During the work the lead committed `f5a203a88` (U5 diff-review fixes: `internal/forkquery/`,
two sidecar tests, U5 docs), which shares no file with U6. The final runs in §5 were made on `f5a203a88` plus this
diff. The code is commit `63e07fb09`. Its parent is `d47f7d1d9` (the U7 design), which the lead committed after the
final runs; `git diff --stat f5a203a88 d47f7d1d9` is one file, `u7_design.md`, so the code under test is the
same. The cap pin and M35 (§4) were added in a later commit, on top of `1c4f9bfa3`. Nothing was deployed. No lab data was written, and the lab DB was not migrated. The only shared service
written to is lab Qdrant (`qdrant-go`, reached over its private network), and only with throwaway collections
that each run created and dropped again (§5, "Integration").

## 1. What changed

**L1 `internal/engine/qdrant`**

- `VisionCollectionNames(tenantID, datasetID string, generation int64)`.
- `Client.VisionDocumentImageIDs`, `DeleteVisionDocumentPoints` and `SetVisionDocAvailability` take
  `generation int64` after `datasetID`. A codec error (negative, above `MaxVisionGeneration`) is now returned
  as is, before any request. Before, every error from `VisionCollectionNames` became `ErrScope`. Invalid ids
  still give `ErrScope`.
- `Client.DropVisionCollection(ctx, tenantID, datasetID string, generation int64)`; `VisionStore` follows. The
  legacy name stays unreachable (an empty dataset id is `ErrScope` before any request).
- `Client.ListCollections(ctx) ([]string, error)`: `GET /collections`. A transport error, a non-2xx answer or an
  answer without the `collections` array (missing or null) is an error.
- `Client.DropDatasetVision` is deleted.

**L2-L4 `internal/ingestion/forkrun/purge.go`**

- `VisionLifecycle` now has these methods:
  - the three document methods with the generation;
  - `DeleteLegacyDatasetPoints`, `ListCollections` and `DropVisionCollection` (generation).
  - `DropDatasetVision` is gone from it.
- `EnginePurger.PurgeDocument` keeps its signature.
  - With a vision store it reads `knowledgebase.vision_generation` once (`datasetVisionGeneration`: one statement,
    `WHERE id = ?`, `LIMIT 1`). This happens before anything else, so it also comes before the image-id read and
    the token bump.
  - It then calls the unexported `purgeDocumentAt(…, generation)`, which passes the value to both vision calls.
  - No row or a read error returns the error before any change.
  - Without a vision store there is no read.
- `SetVisionDocAvailability` reads the profile and the generation with `dao.ForkProfileDAO.GetWithVisionGeneration`
  (one statement) and passes the generation. No profile → nil, no call. A read error is returned before any call.
- `forkrun.DropDatasetVision` is replaced by two functions:
  - `DeleteDatasetLegacyVision`: today's gate (vision store and fork profile), then `DeleteLegacyDatasetPoints`.
  - `DropDatasetVisionCollections(ctx, engine, tenantID, kbID) []string`:
    - gated on `engineVision` only;
    - lists, keeps the names `qdrant.OwnsVisionCollection` admits, sorts them;
    - drops each by its parsed generation through `DropVisionCollection`;
    - returns one message per failure in the design's two texts; a failed drop does not stop the loop.

**L4 wiring**

- `internal/service/dataset/crud.go`:
  - `deleteDataset` returns `([]string, error)`.
  - `DeleteDatasetLegacyVision` replaces the old call before the row transaction (same place, under `cleanupCtx`).
  - After the commit, `dropVisionCollectionsAfterDelete` runs first, then the visual-graph wipe and the upstream
    store drop. It runs under `context.WithTimeout(context.WithoutCancel(ctx), 5*time.Minute)`, logs each message
    and returns them.
  - `DeleteDatasets` collects the messages into the success answer's `errors`. That is `[]string{}` when empty,
    capped at 5 (`maxDeleteCleanupErrors`).
  - The batch still returns on the first failed dataset (U6-02 ruling).
- `internal/admin/user_delete.go`:
  - Both former `DropDatasetVision` calls are now `DeleteDatasetLegacyVision`.
  - After the row transaction (after `dropDatasetStoresAfterDelete`), `dropDatasetVisionAfterDelete` runs
    `DropDatasetVisionCollections` for each of `data.datasets` under the same detached 5-minute context.
  - Its messages become one `DeletedDetails` line, `"- Warning: " + strings.Join(messages, "; ")`.

**L5 `internal/service/dataset/fork_vision_settings.go`**

- `forkVisionStore.DropVisionCollection` takes the generation.
- `forkVisionSteps` gains `generation`. `planForkVisionSteps` passes `kb.VisionGeneration` from its `kbDAO.GetByID`
  row to `VisionCollectionNames` and stores it in the plan. `runForkVisionSteps` drops at `steps.generation`.
- No other behaviour of the route changed (U7 deletes the drop).

**Tests changed with the signatures (design §0, §7)**

- **qdrant:**
  - `vision_lifecycle_test.go`: generation 0 added to the calls.
  - `TestDropDatasetVisionDropsOwnCollectionAndLegacyPoints` deleted: its legacy half is
    `TestDeleteLegacyDatasetPointsKeepsTheSharedCollectionAndOtherDatasets`, which now also asserts the per-dataset
    collection is untouched. Its drop half is E5/E11.
  - `storage_test.go:373,380`, `conformance_integration_test.go:86`.
- `forksettings/golden_test.go:611` (generation 0).
- **forkrun:**
  - `purge_test.go`:
    - `fakeVision` implements the new interface and records the generation of each call; `vgVision` follows.
    - `forkProfileDB` and the vision-store purge tests seed the `kb1` row (`seedVisionKB`), because the read is
      fail-closed (advisor item 1). Plain `purgeDB` keeps no `knowledgebase` table, which is the E9 carrier.
    - `TestVisionAvailabilityAndDropGateOnForkProfileAndStore` now gates `DeleteDatasetLegacyVision`.
  - `forkmode_off_test.go` is carried to both new functions (sol r1 U6-03).
- `ingestion/service/fork_purge_open_test.go`: `openPurgeVision` signatures.
- **service/dataset:**
  - `crud_vision_delete_test.go` rewritten on 32-hex ids with a real collection list (§7 U6-R2-04).
    `TestDeleteDatasetWithoutForkProfileNeverReachesVision` is replaced by E21, not patched.
  - `forkmode_off_test.go:184` is carried (now also asserts no messages).
  - `fork_vision_settings_test.go` `visionFakes.DropVisionCollection` names through `qdrant.VisionName` at the
    given generation.
  - `fork_vision_settings_integration_test.go:68,82,311`.
  - The 14 other `deleteDataset` test call sites take `_, err` (advisor item 5).
    `crud_visual_graph_delete_test.go`'s helper fails on any message.
- **admin:** `TestDeleteUserDropsOwnedDatasetVision` moved to `user_delete_vision_test.go` on 32-hex ids with a real
  list (§7); the unused imports left `user_delete_test.go`.

## 2. Impact re-check (before any edit)

`codegraph callers` was run on every changed symbol in the worktree. Every result was confirmed by `git grep`
over `*.go`, which also catches method values and interface implementers. Serena could not be called from this
agent. The grep stood in for `find_referencing_symbols`, as in U5.

- `VisionCollectionNames`: `vision_lifecycle.go:128,159,213`, `fork_vision_settings.go:369`; tests
  `golden_test.go:611`, `fork_vision_settings_integration_test.go:68`. These match design §0.
- `DropVisionCollection` (4 definitions):
  - production: `vision.go:16` (`VisionStore`), `vision_lifecycle.go:199` (deleted with `Client.DropDatasetVision`),
    `fork_vision_settings.go:45,486`;
  - tests: `conformance_integration_test.go:86`, `storage_test.go:373,380`,
    `fork_vision_settings_integration_test.go:82,311`, fake `fork_vision_settings_test.go:98`.
  - No other `VisionStore` implementer (grep `VisionStore\b`).
- `DeleteVisionDocumentPoints`, `VisionDocumentImageIDs`, `SetVisionDocAvailability` (client and forkrun),
  `forkrun.DropDatasetVision`, `Client.DropDatasetVision`: as `u6_enum.md` §1. The fakes are `fakeVision` and
  `vgVision` (`purge_test.go`) and `openPurgeVision` (`fork_purge_open_test.go`).
- `EnginePurger.PurgeDocument`: codegraph listed 20 of 23 test callers, the 13 `Purger` fakes (unchanged), and
  the production callers `runner.go:435`, `fork_document.go:450` and `purge.go:493`.
- `EnginePurger{` construction sites (grep): `user_delete.go:578`, `fork_document.go:140`,
  `vision_replay_manual_test.go:413` and the test sites. Only the test sites set `Vision`.
- `deleteDataset`: production caller `crud.go:510` (`DeleteDatasets`); 14 test call sites (grep, listed in §1).
  codegraph listed 9 of them.
- `deleteUserData`: `admin/service.go:339`. `planForkVisionSteps` and `runForkVisionSteps`: `fork_vision_settings.go:289,293`.
- `DeleteDatasets`: `handler/dataset.go:942`, which returns the map as is (`RespondSuccess`). That is how `errors`
  reaches the answer.

**Writers the fail-closed generation read reaches** (method step 3; the read can fail a purge, which fails the
caller's write). These are the ten production paths of design L2, re-verified with `codegraph callers Guard.Purge`
and `git grep '\.Purge()'`:

1. `Runner.run` (`runner.go:435`);
2. `purgeForkDocument` (`fork_document.go:450`, the sweep);
3. `Guard.Purge` (`purge.go:493`), from:
   - `deleteDataset` (`crud.go:547`);
   - `deleteExternalData` (`user_delete.go:347`);
   - `deleteDocumentFull` (`document_crud.go:297`);
   - `RemoveDocumentKeepFile` (`document_crud.go:362`);
   - `deleteConnectorDocumentChunks` (`connector.go:1304`);
   - `Reset` (`fork_document_update.go:405`);
   - `clearParseResults` (`document_parse.go:459`).

Each holds the dataset's row at the purge:
- every guard purge runs before its own row transaction, under the guard;
- the sweep re-reads its joined candidate under the lease and skips a stale one (`fork_document.go:443-445`);
- the runner has just read `ProfileSnapshot`.

The read only happens when a vision store exists (fork mode on a Qdrant engine).

**§0 exit check:**
- `git grep` for `VisionName(`, `VisionCollectionNames(` and `DropVisionCollection(` outside tests: the only
  literal 0 left is U10's `forkquery/labdata/selection.go:29`. U5's `registry.go:253` now passes
  `ds.VisionGeneration`.
- `codegraph callers VisionName` still lists `vision.go:232`. Its index has not caught up with the edit, so the
  grep is the evidence (U5 G5 class).

## 3. Shape table (cell × pin)

| Cell | Row shape × code path | Pin (file) |
|---|---|---|
| E1 | generation 0, 17, −1, max+1 × `VisionCollectionNames` | `TestVisionCollectionNamesTakeTheGeneration` (qdrant `vision_generation_lifecycle_test.go`) |
| E2 | g0, g3, g17 and legacy all hold doc-1 × `DeleteVisionDocumentPoints` at 17 | `TestDeleteVisionDocumentPointsActsOnItsGenerationOnly` |
| E3 | same world × `VisionDocumentImageIDs` at 17 | `TestVisionDocumentImageIDsReadsItsGenerationOnly` |
| E4 | same world × `SetVisionDocAvailability` at 17 | `TestSetVisionDocAvailabilityWritesItsGenerationOnly` |
| E5 | same world × `DropVisionCollection` at 17; empty dataset id (the legacy name) refused before any request | `TestDropVisionCollectionDropsItsGenerationOnly` |
| E1b | −1 and max+1 × each of the four methods: error, request counter 0 | `TestVisionLifecycleRefusesABadGenerationBeforeAnyRequest` |
| E20 | g17 absent, legacy holds doc-1 × image ids (U6-R2-01), point delete, availability | `TestVisionLifecycleWithoutItsGenerationStillHandlesLegacy` (3 subtests) |
| E6 | names; non-2xx; no array; null array; boolean envelope; transport error × `ListCollections` | `TestListCollections` |
| E7 | row at 17; a callback bumps it to 18 after the first read × `PurgeDocument`. Both calls at 17, one read, statement `SELECT \`vision_generation\` FROM \`knowledgebase\` WHERE id = ? LIMIT 1` (the DryRun-equivalent probe) | `TestPurgeDocumentReadsTheGenerationOnce` (forkrun `vision_lifecycle_generation_test.go`) |
| E8 / E8b | no row; failing query callback × `PurgeDocument`. Error, no vision call, no removal, no text/metadata delete, no token, no purge-open row | `TestPurgeDocumentFailsClosedWithoutTheGeneration` (2 subtests) |
| E9 | no vision store, no `knowledgebase` table × `PurgeDocument`: 0 reads | `TestPurgeDocumentWithoutVisionReadsNoGeneration` |
| E10 / E10b | profile with the row at 17; no profile; failing read × `forkrun.SetVisionDocAvailability`. g17 + legacy requests; none; the error and none | `TestVisionAvailabilityTakesTheRowsGeneration` |
| E11 | 32-hex list: own g0/g3/g17/g18, another dataset's g17, another tenant's g0, legacy, text × `DropDatasetVisionCollections`. Exactly the four own names, sorted | `TestDropDatasetVisionCollections/own_names_only,_sorted` |
| E12 | E11 with the first sorted drop failing: all four attempted, one message naming it | `…/first_drop_fails` |
| E13 | E11 with the listing failing: no drop, one message | `…/listing_fails` |
| E21 (forkrun) | no profile, vision store: one listing; no store: nil; legacy delete sends neither list nor DELETE | `TestDatasetVisionDeleteGates`, `…/no_vision_store` |
| E21 (off mode, carried) | fork mode off × legacy delete + collections drop (forkrun); × dataset delete | `TestGuardsAndVisionOffForkModeReadNothing`, `TestDeleteDatasetOffForkModeNeverReachesVision` |
| E14 | fork dataset × `deleteDataset`. Legacy points/delete sees the row, both own drops see it gone, sorted; another dataset's g0 and legacy kept | `TestDeleteDatasetDropsVisionData` (service/dataset `crud_vision_delete_test.go`) |
| E14 (failure) | legacy exists probe fails: delete fails, row kept, no list, no drop | `TestDeleteDatasetLegacyVisionFailureChangesNoRow` |
| E15 | row transaction failed (knowledgebase delete callback) or refused (late document, `ErrDatasetChanged`): no list, no drop | `TestDeleteDatasetFailedRowsDropNoCollection` (2 subtests) |
| E21 | no fork profile, vision store × `deleteDataset`: listing and both drops after the commit, no legacy delete | `TestDeleteDatasetWithoutForkProfileListsAndDropsAfterTheCommit` |
| U6-R2-03 (dataset) | request context cancelled inside the post-commit listing: both drops done, no message | `TestDeleteDatasetDropsAfterTheCommitUnderACancelledRequest` |
| E16 | drop failure; listing failure × `DeleteDatasets`: `success_count` 1, one `errors` entry, row gone | `TestDeleteDatasetsReportsVisionDropFailures` (2 subtests) |
| E16 (cap) | six own collections, every drop failing × `DeleteDatasets`: five `errors`, six attempts | `TestDeleteDatasetsCapsTheReportedErrorsAtFive` |
| E16 (empty) | no failure: `errors` is a non-nil empty list | `TestDeleteDatasetsAnswersNoErrorsWithoutAFailure` |
| E17 | owned + team fork datasets (32-hex) × `DeleteUser`. Legacy deletes see the user row; three own drops see it gone; another team dataset and both legacy kept | `TestDeleteUserDropsOwnedDatasetVision` (admin `user_delete_vision_test.go`) |
| E17 (failure) | drop failure; listing failure: one `- Warning: …` line, user deleted | `TestDeleteUserReportsVisionDropFailures` (2 subtests) |
| E15u | user delete callback fails the transaction: no list, no drop | `TestDeleteUserFailedRowsDropNoCollection` |
| U6-R2-03 (user) | request context cancelled inside the first post-commit listing: all three drops done | `TestDeleteUserDropsAfterTheCommitUnderACancelledRequest` |
| E18 | settings route, row at 17, g17 and g0 exist, vision off, no chunks: exists/state/drop on g17 only, g0 kept | `TestUpdateForkDatasetVisionStepsAtTheRowsGeneration` (`fork_vision_settings_generation_test.go`) |
| E19 | lab Qdrant: own g0, g1, another dataset's g0, legacy (32-hex ids from the prefix) × `ListCollections` + `DropDatasetVisionCollections` | `TestDropDatasetVisionCollectionsOnLabQdrant` (forkrun `vision_lifecycle_integration_test.go`, `integration`) |

## 4. Mutants (on the final pin set; one control run)

Each mutant is a file copy under `/tmp/claude-1000/s/342827060962/scratchpad/u6mut/<M>/`, overlaid read-only with
`BUILDER_EXTRA`. Every run uses the whole final pin set (29 top-level pins) on the four packages
`engine/qdrant`, `ingestion/forkrun`, `service/dataset` and `admin`. The unmutated control run had rc=0 with 29
`--- PASS` and 0 `--- FAIL`. Each failure below is the pin's own `t.Fatalf` line, not a build or setup error.
M14's first copy did not build, because `generation` became unused. It was rebuilt with `_ = generation` and
re-run.

| Mutant | Cells | Failing pins |
|---|---|---|
| M01 `VisionCollectionNames` builds at 0 | E1-E4 | E1, E2, E3, E4, E1b, E10, E18 |
| M02 purge reads image ids at 0 | E7 | E7 |
| M03 purge deletes points at 0 | E7 | E7 |
| M04 purge re-reads the generation for the delete (second read sees the bump to 18) | E7 | E7 |
| M05 missing row returns nil (generation 0) | E8 | E8 `/no_row` |
| M06 read error returns nil | E8b | E8 `/read_error` |
| M07 reads the generation without a vision store | E9 | E9 |
| M08 `OwnsVisionCollection` matches the dataset alone | E11 | E11, E12 (the other tenant's name) |
| M09 matches the tenant alone | E11 | E11, E12, E14, E21, U6-R2-03 dataset, E17, U6-R2-03 user |
| M10 admits the legacy name | E11 | as M09 |
| M11 drop loop stops at the first error | E12 | E12 |
| M12 `ListCollections` takes a missing array as empty | E6 | E6 |
| M13 availability read error returns nil | E10b | E10 |
| M14 availability passes 0 | E10 | E10 |
| M15-M18 a request (`CollectionExists` on the legacy name) is sent before the encode check, in each of `VisionDocumentImageIDs`, `DeleteVisionDocumentPoints`, `SetVisionDocAvailability`, `DropVisionCollection` (U6-R2-02) | E1b | E1b (each); M17 also E10, M18 also E5 |
| M19 absent g17 skips legacy in `VisionDocumentImageIDs` (U6-R2-01) | E20 | E20 `/image_ids` |
| M20 same in `DeleteVisionDocumentPoints` | E20 | E20 `/point_delete` |
| M21 same in `SetVisionDocAvailability` | E20 | E20 `/availability` |
| M22 dataset post-commit drop moved before the row transaction | E14, E15 | E14, E15 `/failed` and `/refused`, E21, U6-R2-03 dataset |
| M23 `deleteDataset` drops the messages | E16 | E16 `/drop`, `/listing` |
| M24 dataset drop gated on the pre-commit `forkProfile != nil` | E21 | E21 |
| M25 dataset drop under the request context | U6-R2-03 | U6-R2-03 dataset |
| M26 dataset legacy delete error swallowed | E14 failure | `TestDeleteDatasetLegacyVisionFailureChangesNoRow` |
| M27 user-delete drop moved before its transaction | E15u, E17 | E17, E15u, U6-R2-03 user |
| M28 user-delete warning not appended | E17 failure | E17 failure `/drop`, `/listing` |
| M29 user-delete drop under the request context | U6-R2-03 | U6-R2-03 user |
| M30 settings plan at 0 | E18 | E18 |
| M31 settings drop at 0 | E18 | E18 |
| M32 (added) collections drop bypasses `engineVision`'s fork-mode gate | E21 off mode | `TestGuardsAndVisionOffForkModeReadNothing`, `TestDeleteDatasetOffForkModeNeverReachesVision` |
| M33 (added) legacy delete without the profile gate | L4 legacy gate | `TestVisionAvailabilityAndDropGateOnForkProfileAndStore`, E21 |
| M34 (added) `errors` nil when empty | E16 empty | `TestDeleteDatasetsAnswersNoErrorsWithoutAFailure` |

| M35 (added after the advisor check) the five-error cap removed | E16 cap | `TestDeleteDatasetsCapsTheReportedErrorsAtFive` (`crud_vision_delete_test.go:390`, errors 6) |

All 35 mutants are killed.
- M01-M34 ran on the 29-pin set. Adding the cap pin cannot un-kill them.
- M35 ran on the 30-pin set, with a fresh control: rc=0, 30 PASS.
- No log has a `panic`. Every failing line is an assertion in a pin body, after the action under test.

Failing assertion lines per mutant:
- M01: `vision_generation_lifecycle_test.go:54,74,97,113,184`, `vision_lifecycle_generation_test.go:222`,
  `fork_vision_settings_generation_test.go:28`.
- M02-M04: `vision_lifecycle_generation_test.go:78`.
- M05, M06: `:121`.
- M07: `:142`.
- M08: `:292,300`.
- M09, M10: `:292,300`, `crud_vision_delete_test.go:228,303,322`, `user_delete_vision_test.go:198,286`.
- M11: `:300`.
- M12: `vision_generation_lifecycle_test.go:242`.
- M13: `vision_lifecycle_generation_test.go:235`.
- M14: `:222`.
- M15, M16: `vision_generation_lifecycle_test.go:184`.
- M17: `:184`, `vision_lifecycle_generation_test.go:222`.
- M18: `vision_generation_lifecycle_test.go:157,184`.
- M19: `:199`. M20: `:207`. M21: `:217`.
- M22: `crud_vision_delete_test.go:228,282,299,319`.
- M23: `:353`. M24: `:299`. M25: `:319`. M26: `:249`.
- M27: `user_delete_vision_test.go:198,270,283`. M28: `:244`. M29: `:286`.
- M30, M31: `fork_vision_settings_generation_test.go:28`.
- M32: `forkmode_off_test.go:68,71` (forkrun), `:187` (dataset).
- M33: `crud_vision_delete_test.go:306`, `purge_test.go:545`.
- M34: `crud_vision_delete_test.go:371`.

## 5. Done criteria (u6_design.md §4)

All Go runs go through `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
`LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision` under `flock …/build-u2adm/.unit.lock`.

- **Pins and mutants:** §3, §4. Control rc=0 with 29 PASS, then 30 PASS with the cap pin. All 35 mutants are
  killed.
- **Narrow:** `bash docker/go-lab-test.sh ./internal/engine/qdrant/... ./internal/ingestion/... ./internal/service/...
  ./internal/admin/...` gave rc=0 with 41 `ok`.
- **Unit:** `bash docker/go-lab-test.sh ./internal/... ./tools/... ./cmd/...` on the tree of `63e07fb09` gave rc=0
  with 168 `ok`, equal to the U5 tip baseline of 168. The cap pin's package (`service/dataset`) ran green in the
  control2 run.
- **Integration (lab Qdrant):**
  - Setup for every run: `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private` and
    `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333
    -e QDRANT_CONFORMANCE_PREFIX=<prefix>"`, one package per run, each with its own prefix.
  - E19 (`-run TestDropDatasetVisionCollectionsOnLabQdrant ./internal/ingestion/forkrun/`, prefix
    `ragflow_conformance_u6e19run1x7q`): `--- PASS: TestDropDatasetVisionCollectionsOnLabQdrant (0.25s)`.
  - `-run TestVisionStoreQdrant119 ./internal/engine/qdrant/` (`…u6confqd1a2b`): `--- PASS: TestVisionStoreQdrant119
    (0.55s)`.
  - `-run Qdrant ./internal/service/dataset/` (`…u6setds3c4d5`):
    - `--- PASS: TestIntegrationForkVisionStoreStepsOnQdrant (0.28s)`;
    - `--- PASS: TestIntegrationForkVisionStageStepOnQdrant (0.67s)`;
    - `--- PASS: TestCreateDataset_QdrantEngineWritesForkProfile`.
  - Each script run exits 1 only because of the `internal/deepdoc/native` integration tests. Their fixtures are
    gitignored and absent in a worktree (U5 G4).
  - Read-only check after the runs (`GET /collections` on the `qdrant-go` container IP `172.20.0.2`): 16
    collections, none named with the E19 tenant hash or the `u6`/`conformance` prefixes.
- **All-tags compile:** `BUILDER_EXTRA="-e RAGFLOW_GO_TAGS=integration,e2e,manual" … -run '^$' ./internal/...
  ./tools/... ./cmd/...` failed only on `internal/ingestion/task/pipeline_e2e_test.go:75:44` and `:99:39` (RC-497).
- **LLD 20 build:**
  - `bash build.sh --go` in `ragflow-go-lab-builder:local`, worktree read-only, `bin` at `build-u2adm/bin-prc267`,
    gave rc=0. `readelf -p .comment` shows `Linker: Ubuntu LLD 20.1.8`.
  - `ragflow_server` sha256 is `69f653c885ea195edaa7d0fc7edfd01ee9e215d181194ddcb3b0e18825924422`.
  - `ragflow-cli` sha256 is `78adf45a…bb327e`, unchanged.
  - Help in the app image via `--entrypoint`: `--api`, `--admin`, `--ingestor` and `--syncer` each gave rc=1 with
    their `Usage:` line. `ragflow-cli --help` gave rc=0.
  - Not deployed.
- **U2 grep pin:** `TestNoVisionNameOutsideTheCodec` is in the qdrant package, `ok` in the unit run.
- **§0 exit check:** holds (§2).
- **gofmt:** `gofmt -l` on every changed and new Go file listed nothing.

## 6. Deviations (for the lead to rule on)

- **D1: availability without a knowledgebase row.** `GetWithVisionGeneration` joins `knowledgebase`. A dataset with
  a profile row but no knowledgebase row now gets no vision call, where it used to get a call at g0. Every caller
  has just read the dataset row (`document_dataset_update.go:146,217`, `document_parse.go:1019`), so the case does
  not arise there.
- **D2: codec errors pass through.** The three client document methods return the codec's error for a refused
  generation. Before, every `VisionCollectionNames` error became `ErrScope`. Invalid ids still give `ErrScope`
  (from `VisionCollectionNames`), and an empty doc id still gives `ErrScope`.
- **D3: E19 placement and ids.**
  - E19 lives in `forkrun` (`vision_lifecycle_integration_test.go`), not `qdrant`. The list-and-drop is
    `forkrun.DropDatasetVisionCollections`, and the qdrant package's tests cannot import forkrun (import cycle).
  - Its tenant and dataset ids are the first 32 hex digits of `sha256(prefix + "/role")`, because
    `OwnsVisionCollection` needs 32-hex ids. The collection names therefore do not start with the conformance
    prefix.
  - The endpoint and prefix guard is the conformance one.
  - Safety: each name is checked absent before anything is created, only names this test created are deleted, and
    a read-only listing confirmed nothing was left.
- **D4: post-commit order in `deleteDataset`.** The vision drop runs first, then the visual-graph wipe, then the
  upstream store drop. The design says "next to"; the steps are independent.
- **D5: the user-delete warning is not capped.** All messages are joined into one `DeletedDetails` line. The design
  caps only the dataset-delete answer.
- **D6:** `TestDropDatasetVisionDropsOwnCollectionAndLegacyPoints` (qdrant) is deleted rather than migrated. Its
  legacy half duplicated `TestDeleteLegacyDatasetPointsKeepsTheSharedCollectionAndOtherDatasets`, which took over
  its assertions. Its drop half is E5/E11.
- **D7:** mutants M32-M34 were added beyond the design's list.

## 7. Gaps and binding notes

- **G1 (pre-existing, ruled record-only):** the U6-01 user-delete late-document residual and U6-02's first-failure
  batch semantics, both still in place. They go to the register at U11.
- **G2:** the generation read is pinned on SQLite only. The statement is checked exactly (E7), but
  `go-lab-mysql-it.sh` was not run, because design §4 asks for the Qdrant integration tier only. The `Pluck`/`id = ?`
  form is the one `dao.ForkProfileDAO.SettingsGeneration` already runs on MySQL.
- **G3:** E19 exercises the list-and-drop on real Qdrant, but not through `deleteDataset` or `DeleteUser` end to
  end. Those wirings are pinned on fake HTTP (E14-E17).
- **G4 (environmental):** the `internal/deepdoc/native` integration fixtures are missing in a worktree, so every
  integration script run exits 1 (U5 G4).
- **G5:** Serena was not callable, so `git grep` stood in for `find_referencing_symbols`. codegraph's index was
  stale after the edits (§2).
- **G6 (deploy order):** with U6, every purge on a vision store fails closed without
  `knowledgebase.vision_generation`, and the lab DB lacks U1's migration. This binary must not reach the lab
  before the one `--migrate` with the app stopped.
- **G7:** the tagged tiers were compiled (all-tags check), not run, except the Qdrant integration tests in §5.
  `git grep "VisionStore() \*qdrant.Client"` finds no build-tagged test that drives a dataset or user delete.
- **G8 (stale prose, not fixed):** `DropDatasetVision` is still named in `docs/develop/go_lab_rebase_prompt.md:1771`
  and `docs/develop/production_bug_register.md:7318,7327,8172` (RC entries; the lab session owns the register).
- **Binding on U7** (from the design, restated): the bump keeps the "0 points in the current generation" refusal.
  The purge's single read relies on it.
- **Binding on U9:** the stamped purge's exported entry is U9's to add. `purgeDocumentAt` is its body.

## 8. Reproduction

- **Mutants:** `/tmp/claude-1000/s/342827060962/scratchpad/u6mut/run.sh <label> <copy>:<repo path>`. The pin regex
  is `pins.txt` and the 34 copies are listed in `plan.txt`, both in the same directory. Each mutant is one textual
  replacement of the final code (table in §4).
- **Unit:** `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision
  flock /home/jo/rf/ragflow-go-lab/build-u2adm/.unit.lock bash docker/go-lab-test.sh ./internal/... ./tools/... ./cmd/...`
- **E19:** the same, plus `GO_LAB_TEST_NETWORK=ragflow-go-lab_qdrant-go-private BUILDER_EXTRA="-e
  RAGFLOW_GO_TAGS=integration -e QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333 -e
  QDRANT_CONFORMANCE_PREFIX=ragflow_conformance_<fresh 12-24 a-z0-9>"` and `-v -run
  TestDropDatasetVisionCollectionsOnLabQdrant ./internal/ingestion/forkrun/`. Never against `localhost:6333`.
- **Build:** go-lab-test.sh's `docker run` with `bin` mounted from `build-u2adm/bin-prc267` and the command
  `bash build.sh --go`. The help checks are in §5.
- **Review:** the diff review of design §5 (sol, `u6_diff_sol_r1.md`) has not been run.

## 9. Lead rulings and diff review (2026-12-07)

- **§6 deviations D1-D7: accepted as recorded** (D1: a toggle on a profile without a knowledgebase row makes no
  vision call; D5: the user-delete warning line has no cap). U6-01 record-only and U6-02 first-failure batch stand.
  The generation read is pinned on SQLite only (G2), a recorded gap.
- **sol r1** (`u6_diff_sol_r1.md`, on `c1af5a6f1`): **SHIP WITH FIXES**, no production defect.
  - U6-DIFF-02 (Low, record): closed by this section.
  - **U6-DIFF-01 (Low, test-only): CLOSED (2026-12-07, next lead session).** Both U6-R2-03 pins cancelled the
    request inside the first post-commit listing, so a mutant that returns early on `ctx.Err() != nil` before
    `WithoutCancel` passed both.
    - Fix, test-only: `testutil.CancelAtCommit` (`internal/ingestion/testutil/commit.go`) wraps the test DB's
      connection pool. It cancels the request right after `Commit` returns for the transaction that ran the row
      delete (``DELETE FROM `knowledgebase` `` and ``DELETE FROM `user` ``, the latter with a trailing space), so
      before the post-commit drop starts.
      Both pins (`TestDeleteDatasetDropsAfterTheCommitUnderACancelledRequest`,
      `TestDeleteUserDropsAfterTheCommitUnderACancelledRequest`) also assert `ctx.Err() != nil` after the call, so the
      cancel is proven to have fired. The listing hook `onList` is gone from both fake worlds.
    - Mutants on the U6 pin set (control: 30 pass, 0 fail):
      - M36: an entry check `if ctx.Err() != nil { return nil }` in `dropVisionCollectionsAfterDelete`. Killed by
        the dataset pin at `crud_vision_delete_test.go:322` (`drops []`).
      - M37: the same check in `dropDatasetVisionAfterDelete`. Killed by the user pin at
        `user_delete_vision_test.go:287` (`drops []`).
      - M25 and M29 (the drop under the request context) were re-run against the rewritten pins. Both are still
        killed: `:316` reports "could not be listed … context canceled", and `:287` reports `drops []`.
    - Unit run: `./internal/service/dataset/ ./internal/admin/ ./internal/ingestion/...`, rc 0 (31 `ok`), re-run
      after `gofmt -w` and the licence header.
    - Diff review `u6_diff01_sol_r1.md` (sol): SHIP. R1-01 (the escaped backticks in this record) was fixed. The
      helper's two limits are recorded there and not reached here: `tx.DB()` inside a wrapped transaction, and a
      `PrepareStmt` database.
- **Deploy order (G6):** every vision-store purge fails closed without `knowledgebase.vision_generation`; this
  binary must not reach the lab before U1's `--migrate` (U12's order).
