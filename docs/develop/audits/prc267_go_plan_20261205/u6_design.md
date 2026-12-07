# P-RC267 U6 design: the vision lifecycle at an explicit generation (2026-12-07, r2b: sol r1 U6-01..08 applied; sol r2 SHIP WITH FIXES, binding fixes in §7)

This design implements PLAN.md (r3c, operator-approved 2026-12-05) §2 D7 ("Delete"; the stamped purge's U6 half),
§3 row U6 and §4 row U6. It was written at `prc267/go` `6cbddc28d`. The caller enumeration is `u6_enum.md` (same
directory; its UNVERIFIED items are closed in §0 below). U6 does not depend on U5 and shares no file with it.

## 0. Impact (from `u6_enum.md`, CodeGraph `callers`; the lead closed its UNVERIFIED items)

- **Literal-0 sites U6 removes:** `VisionCollectionNames` (`qdrant/vision_lifecycle.go:14`) and
  `Client.DropVisionCollection` (`qdrant/vision.go:232`). After U6 the only non-test literal 0 is U10's
  `labdata/selection.go:29`.
- **Production reach** (enumeration §1-§2):
  - `EnginePurger.PurgeDocument` (`forkrun/purge.go:78`) through `Purger` (`runner.go:162`): `Runner.run`
    (`runner.go:435`), `purgeForkDocument` (`ingestion/service/fork_document.go:450`) and `Guard.Purge`
    (`purge.go:493`), whose seven callers are dataset delete, user delete, document delete (two), connector
    delete, `Reset` and `clearParseResults`.
  - `forkrun.SetVisionDocAvailability` (`purge.go:278`): three document-status callers.
  - `forkrun.DropDatasetVision` (`purge.go:293`): `deleteDataset` (`crud.go:602`) and `deleteExternalData`
    (`user_delete.go:455`, `:471`).
  - the settings route: `planForkVisionSteps` (`fork_vision_settings.go:369`) and `runForkVisionSteps` (`:486`,
    through `forkVisionStore`).
- **Closed UNVERIFIED items:**
  - `forkPurgeCandidates` (`fork_document.go:377-394`) selects `doc_id, kb_id, tenant_id, process_duration` with an
    INNER JOIN on `knowledgebase`: no generation, and a candidate always has its row.
  - `EnginePurger` is built in production at `user_delete.go:578`, `purge.go:369` and `fork_document.go:140`, never
    with `Vision` set: production always takes `engineVision` (the `*qdrant.Client`).
  - User delete's row transaction is `user_delete.go:161-169` (`RetryLockConflicts` → `Transaction`), after
    `deleteExternalData` (`:154`). `dropDatasetStoresAfterDelete` (`:172`, `:591-600`) already runs after it.
- **Test fakes that change with the signatures:** `fakeVision` (`purge_test.go:331-347`), `vgVision` (`:707`),
  `openPurgeVision` (`fork_purge_open_test.go:75-78`), `visionFakes` (`fork_vision_settings_test.go:98`). The 13
  `Purger` fakes do **not** change (§1 L2 keeps `Purger`'s signature).
- **Test callers that change with the signatures (sol r1 U6-08):** `forksettings/golden_test.go:611`,
  `qdrant/storage_test.go:373,380`, `qdrant/vision_lifecycle_test.go` (every method), `forkrun/purge_test.go:492-532`,
  `forkrun/forkmode_off_test.go:57-66`, `service/dataset/forkmode_off_test.go:153-170`,
  `conformance_integration_test.go:86`, `fork_vision_settings_integration_test.go:68,82,311`. The two fork-mode-off
  tests are **carried** to the new functions (they pin the `engineVision` gate), never deleted (sol r1 U6-03).

## 1. Sites and decisions

- **L1 `qdrant` names take the generation.**
  - `VisionCollectionNames(tenantID, datasetID string, generation int64)`.
  - `Client.VisionDocumentImageIDs`, `DeleteVisionDocumentPoints` and `SetVisionDocAvailability` gain
    `generation int64` after `datasetID`. `VisionLifecycle` follows.
  - `Client.DropVisionCollection(ctx, tenantID, datasetID string, generation int64)`; the `VisionStore` and
    `forkVisionStore` interfaces follow. The legacy-name refusal stays.
  - Every encode error (negative, above the maximum) returns before any request.
- **L2 the purge reads the current generation once.** `EnginePurger.PurgeDocument(ctx, tenantID, kbID, docID)`
  keeps its signature. When it has a vision store, it reads `knowledgebase.vision_generation` for `kbID` once,
  before the image-id read, and passes that value to both `VisionDocumentImageIDs` and
  `DeleteVisionDocumentPoints`. The body moves to an unexported `purgeDocumentAt(ctx, tenantID, kbID, docID,
  generation)`. U9 adds the exported entry for its stamped purge; U6 adds no unused export.
  - **Why here and not at each caller:** the ten production callers reach `PurgeDocument` through `Purger` and
    `Guard`; none holds the generation (enumeration §2). One read inside the purge serves all of them and leaves
    the 13 `Purger` fakes unchanged.
  - **Why the read is safe:** a bump needs 0 points in the current generation (D1). A bump between the read and
    the delete therefore leaves the read generation empty, and the purge loses nothing it should delete. Until U7
    nothing writes the column, so every read returns 0. **Binding on U7:** its bump keeps the "0 points in the
    current generation" refusal, or this argument fails (sol r1 U6-04).
  - **No row:** the purge returns an error before any change (fail closed). No production caller legitimately
    purges after the row is gone (sol r1 U6-04 corrects r1's reason):
    - the guard targets (`GuardForkDocuments`, `purge.go:337-358`; user delete's targets, `user_delete.go:540-570`)
      are **not** joined to `knowledgebase`, but every guard purge runs before its row transaction, under the guard;
    - the sweep's candidates are joined (`fork_document.go:390`) and re-checked under the lease (`:433-441`), so a
      stale candidate fails closed and is not selected again once the row is gone;
    - the runner has just read the row (`ProfileSnapshot`).
  - **U9 (SUSPECTED, not U6's):** U9 reaches the purger through `Purger` (`runner.go:161-163`); its stamped entry
    may need an interface method or a type assertion. U9's design decides.
  - Without a vision store there is no read, as today.
- **L3 availability.** `forkrun.SetVisionDocAvailability` replaces `hasForkProfile` (`forkprofile.Of`) with
  `dao.ForkProfileDAO.GetWithVisionGeneration` (one statement, U3). No profile → nil, as today. The value read is
  passed to the client.
- **L4 delete: legacy points before, collections after the commit (D7).**
  - `forkrun.DropDatasetVision` is replaced by two functions with one job each:
    - `DeleteDatasetLegacyVision(ctx, engine, tenantID, kbID) error`: today's gate (vision store and fork profile)
      and `DeleteLegacyDatasetPoints`, before the row transaction, failing the delete as today (PLAN D7: Go stays
      the stricter side).
    - `DropDatasetVisionCollections(ctx, engine, tenantID, kbID) []string`: after the row transaction commits.
      It lists the collections, drops every name for which `qdrant.OwnsVisionCollection(tenantID, kbID, name)`
      holds, in sorted order, and returns one message per failure (the listing, or a drop). It is gated on the
      vision store only (`engineVision`, nil off fork mode, `purge.go:66`), not on the profile (sol r1 U6-03): the profile row is gone after the commit, and prod gates on
      `DOC_ENGINE_QDRANT` alone (`dataset_api_service.py:582`). A dataset without a profile owns no vision
      collection, so the list finds none.
  - `qdrant.Client.ListCollections(ctx) ([]string, error)`: `GET /collections`, every name; a transport error,
    a non-2xx answer or a missing `collections` array is an error.
  - `Client.DropDatasetVision` is deleted (its two halves are the functions above).
  - **Dataset delete** (`crud.go`): `:602` calls `DeleteDatasetLegacyVision`. After the commit (`:736`), for a
    dataset whose `forkProfile` was non-nil or not (any dataset, L4 gate), `DropDatasetVisionCollections` runs next
    to `wipeVisualGraphAfterDelete`, under the guard (released by the `:546` defer). Its messages are logged and
    **reported**: `deleteDataset` returns them, and `DeleteDatasets` puts them in the success response's `errors`
    (today always `[]`), at most five, as prod (`dataset_api_service.py:727`). The dataset counts in
    `success_count`.
  - **User delete** (`user_delete.go`): `:455` and `:471` call `DeleteDatasetLegacyVision`. The collections drop
    for each of `data.datasets` runs after the row transaction, next to `dropDatasetStoresAfterDelete` (`:172`).
    Its messages are logged and reported as one warning line in `DeletedDetails`, as the publish warning is
    (`:198-200`).
  - **Context** (sol r1 U6-07): the post-commit drop runs under `context.WithTimeout(context.WithoutCancel(ctx),
    5*time.Minute)`, as its neighbours (`crud.go:759`, `:778`; `user_delete.go:592`), never under `cleanupCtx` or the
    request context, so a client disconnect does not orphan a collection.
  - **A batch of datasets** (sol r1 U6-02): `DeleteDatasets` keeps returning on the first failed dataset
    (`crud.go:509-513`). A post-commit drop message of an earlier, committed dataset then reaches only the log, not
    the error answer. Prod carries on and answers success with `errors[:5]`. This difference in batch semantics is
    pre-existing and recorded, not changed by U6.
  - **User delete residual** (sol r1 U6-01, ruled record-only): user delete leases and purges only the documents it
    read at its start (`user_delete.go:231`, `:566`), and its row transaction locks task ids only (`:779-800`);
    dataset delete's `kb_id` locking document recheck (`crud.go:679-692`) has no user-delete twin. A document
    inserted after the snapshot is not leased, so its run can create a per-dataset vision collection after the
    post-commit list. U6 narrows the window (today's drop runs before the commit) but does not close it. D7's
    "closes RC-479's delete half" therefore holds for dataset delete and holds for user delete only up to this
    residual. It is pre-existing and goes to the register (U11), not into U6.
  - **Message text** (no sweep exists in Go; PLAN §5): "Vision collections of dataset <kb> could not be listed
    (<err>); they stay orphaned" and "Vision collection <name> of dataset <kb> was not dropped (<err>); it stays
    orphaned".
  - **A refused or failed row delete** returns before the post-commit step, so nothing is dropped.
- **L5 the settings route** (`fork_vision_settings.go`). U7 deletes its drop, stage drop and wipe. Until then U6
  only keeps it compiling at the right generation: `planForkVisionSteps` passes `kb.VisionGeneration` from its
  `kbDAO.GetByID` read (`:361`) to `VisionCollectionNames`, and the plan carries the value to
  `runForkVisionSteps`' `DropVisionCollection`. No behaviour of the route changes at generation 0.

## 2. Failure states

- **L2 generation read error or no row:** `PurgeDocument` returns the error before the token bump and before any
  delete. The caller fails as on any purge error today (the guard fails the delete; the runner fails the run; the
  sweep retries).
- **L3 read error:** returned to the caller before any write, as `hasForkProfile`'s error is today.
- **L1 encode refused:** an error before any request.
- **L4 legacy delete error:** the delete fails before the row transaction, as today.
- **L4 listing or drop error after the commit:** logged and reported (dataset delete: the response's `errors`; user
  delete: a `DeletedDetails` warning). The dataset stays deleted. The collection is an orphan no later delete sees
  (PLAN §5 gap).
- **An absent current collection** is skipped, as today (`CollectionExists` false).

## 3. Pins (one per cell, written first, each mutation-checked; the cell × mutant table is recorded)

N = 17, decoy M = 3.

| # | Cell | Tier |
|---|---|---|
| E1 | `VisionCollectionNames` at 0 → the unsuffixed name (unchanged bytes); at 17 → `…_g17_vision`; −1 → error | unit (qdrant) |
| E2 | `DeleteVisionDocumentPoints` at 17 deletes in `…_g17_vision` and the legacy collection only; `…_vision` (g0) and `…_g3_vision` hold the document's points and keep them | unit (qdrant, fake HTTP) |
| E3 | `VisionDocumentImageIDs` at 17 reads `…_g17_vision` and legacy, not g0 or g3 | unit (qdrant) |
| E4 | `SetVisionDocAvailability` at 17 writes `…_g17_vision` and legacy, not g0 or g3 | unit (qdrant) |
| E5 | `DropVisionCollection` at 17 drops `…_g17_vision` only; the legacy name is still refused | unit (qdrant) |
| E6 | `ListCollections`: names returned; transport error, non-2xx and a body without `collections` → error | unit (qdrant) |
| E7 | `PurgeDocument` with the dataset row at 17: image ids and point deletes both at 17 (a recording `VisionLifecycle`), from one generation read | unit (forkrun, SQLite) |
| E8 | `PurgeDocument` without the knowledgebase row → error, no token bump, no delete | unit (forkrun) |
| E8b | `PurgeDocument` with a generation read error (a failing DB callback) → the error, no token bump, no delete (sol r1 U6-05) | unit (forkrun) |
| E9 | `PurgeDocument` with no vision store → no generation read (a counting DB callback or a missing table), as today | unit (forkrun) |
| E10 | `forkrun.SetVisionDocAvailability` with the row at 17 passes 17; no profile → nil, no client call | unit (forkrun) |
| E10b | `forkrun.SetVisionDocAvailability` with a read error → the error, no client call (sol r1 U6-05) | unit (forkrun) |
| E1b | each lifecycle method (`VisionDocumentImageIDs`, `DeleteVisionDocumentPoints`, `SetVisionDocAvailability`, `DropVisionCollection`) at −1 → error and no HTTP request (sol r1 U6-05) | unit (qdrant) |
| E20 | `DeleteVisionDocumentPoints` and `SetVisionDocAvailability` at 17 with `…_g17_vision` absent → skipped, the legacy collection still handled (sol r1 U6-05) | unit (qdrant) |
| E11 | `DropDatasetVisionCollections` (ids 32-hex, as `OwnsVisionCollection` requires): the list holds `…_<kb>_vision`, `…_<kb>_g3_vision`, `…_<kb>_g17_vision`, `…_<kb>_g18_vision` (a generation above the row's last value), another dataset's `…_<kb2>_g17_vision`, another tenant's `…_<t2>_<kb>_vision`, the legacy `…_vision` and a text collection → exactly the four own names are dropped, sorted | unit (forkrun or qdrant) |
| E12 | E11 with a drop failure on the **first** name in sorted order → the other three are dropped, one message names the failed collection (sol r1 U6-05) | unit |
| E13 | E11 with a listing failure → no drop, one message | unit |
| E14 | dataset delete: the legacy points delete runs before the row transaction and its failure fails the delete with no row change and no collection drop; the collection drop runs only after the commit (an ordering spy) | unit (service/dataset) |
| E15 | dataset delete: a refused or failed row transaction → no collection drop | unit (service/dataset) |
| E15u | user delete: a failed row transaction → no collection drop (sol r1 U6-05) | unit (admin) |
| E21 | dataset delete of a dataset **without** a fork profile, with a vision store: the post-commit list-and-drop runs (kills a profile-gated mutant); fork mode off: no list, no drop (the carried off-mode tests) (sol r1 U6-03) | unit (service/dataset) |
| E16 | dataset delete: a post-commit drop failure → `success_count` 1 and the message in `errors`; a listing failure → its message in `errors` through the same response path (sol r1 U6-05) | unit (service/dataset) |
| E17 | user delete: the same three facts (legacy before, drop after the commit, failure → a `DeletedDetails` warning) | unit (admin) |
| E18 | settings route at generation 17: the names it plans and the drop it runs are `…_g17_vision` (until U7 deletes the drop) | unit (service/dataset) |
| E19 | on lab Qdrant (`qdrant-go`, container IP): `ListCollections` and a list-and-drop of a throwaway dataset's g0 and g1 collections, leaving the legacy collection and another dataset's collection | integration |

**Mutants (at least):** `VisionCollectionNames` ignores the parameter (E1-E4); `PurgeDocument` passes 0 to one of
the two calls (E7); the generation read moves after the image-id read and reads a different value (E7: a DB
callback bumps the row between two reads, so a second read is visible); the missing-row branch returns nil (E8);
the ownership test matches the dataset id alone (E11: the other tenant's name) or the tenant alone (E11: the other
dataset's name), or admits the legacy name (E11); the drop loop stops at the first error
(E12); the post-commit call moved before the transaction (E14, E15); the messages not returned (E16, E17);
`ListCollections` treats a missing array as empty (E6). Added in r2: the post-commit drop gated on the pre-commit `forkProfile != nil` (E21); the read-error branch returns nil (E8b, E10b); a lifecycle method builds its request before the encode check (E1b); an absent gN collection returns early and skips the legacy step (E20); the user-delete drop moved before its transaction (E15u).

## 4. Done criteria

- Every cell is pinned and its mutant killed, with the table in the implementation record.
- `bash build.sh --test` for `./internal/engine/qdrant/... ./internal/ingestion/... ./internal/service/...
  ./internal/admin/...` (through `go-lab-test.sh`) green; then `./internal/...` with no failure against the tip's
  baseline.
- The integration tier: E19 and the existing Qdrant integration tests that call the changed methods
  (`conformance_integration_test.go`, `fork_vision_settings_integration_test.go`).
- The all-tags compile check shows no new failure (RC-497 known).
- The build in `build-u2adm/bin-prc267` links with LLD 20, and every mode's help runs.
- U2's grep pin passes; `codegraph callers VisionName` shows only U10's literal 0 left, plus U5's `registry.go:248`
  if U5 has not landed yet (sol r1 U6-06).
- Commits on `prc267/go`, staged by explicit path.

## 5. Review

- **This design:** one sol pass (`TIER: regular`), findings to `u6_sol_r1_findings.md`.
- **The diff:** sol, findings to `u6_diff_sol_r1.md`.

## 6. Review record

- **sol r1** (gpt-6.2-sol, `u6_sol_r1_findings.md`, on r1 `63c2da8ac`): Codex REVISE, reviewer APPROVE WITH CHANGES;
  U6-01..08. The lead re-read U6-01 (`crud.go:679-692` against `user_delete.go:779-800`). All are applied in r2,
  each marked "(sol r1 U6-nn)".
- **Lead rulings:** U6-01 record-only (pre-existing, narrowed by U6; a register entry at U11). U6-02 keeps Go's
  first-failure batch semantics, recorded as a difference from prod.
- **sol r2** (gpt-6.2-sol, `u6_sol_r2_findings.md`, on r2 `5eb49d635`): **SHIP WITH FIXES**. U6-01..04 and U6-08
  closed; U6-05..07 partial; U6-R2-01..04 new. The two-round cap is reached; §7 binds the implementer.

## 7. Binding fixes from sol r2 (on the implementer)

- **U6-R2-04 (Medium): three existing tests break, and they must not be made green by weakening the gate.**
  - `service/dataset/crud_vision_delete_test.go:97` `TestDeleteDatasetDropsVisionData` and
    `admin/user_delete_test.go:459` `TestDeleteUserDropsOwnedDatasetVision` use non-hex ids (`tenant-1`/`kb-1`,
    `user-1`/`own-kb`, `team`/`team-kb`). `OwnsVisionCollection` accepts only 32-hex ids. Their fakes answer
    `GET /collections` with `{"result":true}`, which L4 treats as a listing error. Move both to 32-hex ids and give
    their fakes a real collection list.
  - `crud_vision_delete_test.go:120` `TestDeleteDatasetWithoutForkProfileNeverReachesVision` asserts the old
    profile gate. It is **replaced** by E21, not patched.
  - The E11, E15u, E17 and E21 fixtures use 32-hex ids.
  - Gating on the profile, or loosening `OwnsVisionCollection`, to keep an old test green is the E21 or E11 mutant,
    and is refused.
- **U6-R2-01 (Medium):** E20 also covers `VisionDocumentImageIDs`: with `…_g17_vision` absent, a legacy point
  carrying an `img_id` is still returned (the purger removes its object, `purge.go:101-113`).
- **U6-R2-02:** the E1b mutant reads "sends a request before the encode check" (a request counter observes it).
- **U6-R2-03:** the context comparison is `crud.go:759` and `user_delete.go:592` only (the visual-graph wipe at
  `crud.go:778` uses `VGFencedTxTimeout`). Add a pin: with the request context already cancelled when the row
  transaction commits, the post-commit drop still runs (dataset delete and user delete).
- **U6-06 rest:** §0's "only U10's literal 0" also allows U5's `registry.go:248` if U5 has not landed (as §4 says).
- **L2 wording:** the sweep skips a stale candidate (`fork_document.go:443-445`) rather than failing closed; the
  outcome is the same.
