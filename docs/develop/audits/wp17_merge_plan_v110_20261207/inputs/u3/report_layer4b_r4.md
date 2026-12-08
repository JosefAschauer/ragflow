# U3 layer 4, round 4: enumeration of the document/file failures (fresh implementer, saved by the lead)

**Outcome.** No worktree change (index tree `f045c0b8f`). The re-run matches round 3: 33 `--- FAIL` lines (28 leaf
rows + 5 parents). Root causes proven with read-only overlays unless marked INFERRED. Logs and overlay copies:
`/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l4/r4/` (`t1.log`, `pB.log`, `pA.log`, `probeX/pX.log`, `probeX/pX2.log`,
`pY.log`, `pZ.log`). The joint overlay pX (A1, A2-file, A3, B, C) clears 24 of 33; pX2 (sync membership) clears the
sync row.

## Categories
- **A1, no identity** (fixture): the tag's `PrepareDocumentWriteCheck` in `BatchUpdateDocumentMetadatas`
  (`document_metadata.go:855-861`; none at HEAD) refuses a bare `t.Context()`. The tag's helper is
  `documentTestContext` (`document_test.go:59`; used by the tag's `document_metadata_test.go:45`). Sites:
  `fork_batch_metadata_lease_test.go:46` (P-L6b's 3 lease-held controls), `metadata_lock_test.go:215`, the Q7 port.
- **A2, identity present, refused under D8** (behaviour): `file/access.go` equals v1.1.0; `checkFileAccessForOwner`
  (`:66`) refuses when `FileOwnerUserID(file) != actor`. HEAD resolved the file through `CheckResource` at tenant level.
  Fixtures act as `tenant-1` on files `CreatedBy:"user-1"`: `document_test.go:5818,5918,6085`, `forkmode_off_test.go:231`.
  Sync: the tag's `CheckDocumentWrite(…OperationRun)` in `IngestDocuments` (`document_ingest.go:61`; none at HEAD)
  refuses `connector-owner`, not a tenant member (`sync_document_test.go:1414`).
- **A3, 500 "incomplete resource authorization facts"** (fixture): `documentResource`
  (`permission/database_source.go:1028-1032`) needs `document.UserID` or `CreatedBy`; `reparseFixture.document`
  (`document_reparse_test.go:294`) sets neither. Production writers set one (`document_upload.go:615`,
  `file2document.go:376`, sync via `newDatasetDocument`, labdata `columns.go:292`), INFERRED fixture-only. Risk: sync
  sets `CreatedBy` only when `kb.CreatedBy` is set (`sync_document.go:152`).
- **B, SQLite re-migrate of `user`** (fixture): the tag's `setupServiceTestDB` moved from `":memory:"` to a shared DSN
  keyed by `t.Name()` (`v1.1.0 document_test.go:512-521`). A second `AutoMigrate(&entity.User{})` on the same DB
  rebuilds `user__temp` with the columns only up to `timezone`, then `CREATE INDEX` fails (pB). Trigger INFERRED:
  glebarez `ddlmod.go:15` treats `\t` as a quote separator and `User.Timezone`'s default holds a tab. 7 lab tests set
  up twice under one name.
- **E/L34** (expectation, F-R3-3): behind B, `document_dataset_update_r7_test.go` cells at :48 (5), :117 (2), :166 (1)
  and `document_test.go:3397/3412` (1). `" naive"`/`"naive "` are now accepted (`Registry.IsValid` trims,
  `builtin_registry.go:219`).
- **C, list type** (expectation): `writeDocumentMetadataStore` → `common.SplitCombinedMetadataValues` returns
  all-string lists as `[]string` (L7 contract, `metadata_utils.go:587-596`); the tag's local helper returned `[]any`.
  `document_metadata_test.go:55`.
- **D, replace path** (G2b): G2b's reviewed resolution (`res_G2b.md:175`) took the tag's `writeDocumentMetadataSnapshot`
  in `replaceDocumentMetadata`, dropping HEAD's second lookup inside `SetDocumentMetadata`. P-M3e
  `TestReplaceDocumentMetadataStopsWhenTheSecondLookupFails` (RC-510, `existence_probe_test.go:454`) pins that second
  lookup; `TestForkPatchRenameOnQdrant/indexed_after_the_probe` (`fork_document_update_test.go:547`) sees one fewer
  `…/exists` request. pY (HEAD's pair, proof only) clears both.
- **F-R3-4 trace** (pZ): two intended probes on a free-name move: (1) destination key, `MoveFiles` → `moveIntoFolder`
  (:742) → `folderObjectKey` (:797 → :924) = false; (2) source release after commit, `releaseFileObjects` (:827 → :674)
  → `dao.ReleaseFileObject` (`dao/file_object.go:195`) → `releaseFileObjectTx` (:227) = true. The tag's "1 probe" assumed
  `Storage.Move`, not taken (C9/C10).
- **Q7, measured red:** with identity, `stale_search_metadata_test.go:54`: `author should be preserved, got
  {"category":"paper"}`. The `Engine` interface has no by-id metadata read; a by-id read means a new method on 9
  engines plus `fork_qdrant_router.go` and the fakes.

## Impact checked (CodeGraph)
Batches 1-5 change no production code. `replaceDocumentMetadata` ← `BeforeWrites` (`fork_document_update.go:550`),
`UpdateDatasetDocument` (`document_dataset_update.go:487`). `writeDocumentMetadataSnapshot` ← `replaceDocumentMetadata`
only. `folderObjectKey` ← `moveIntoFolder`, `UploadFile`. `setupServiceTestDB`: 204 calls in 32 files.

## Lead rulings (2026-12-08)
- **Batches 1-5 approved as proposed:** A1 (`documentTestContext`), A3 (`UserID`/`CreatedBy` `user-1` at
  `document_reparse_test.go:294`, as `insertTestDoc`), C (`[]string`, the L7 contract), F-R3-4 (assert 2 probes, naming
  both call sites), L34 expectations (QL34: yes, F-R3-3 covers `document_test.go:3397`).
- **QL34 addendum:** check whether `" naive"` is stored trimmed; pin the observed behaviour and record it for U14.
- **QA2-file: option (a)**, the file creator becomes the acting user. D8 (owner = creator) covers it. U14 record: a
  tenant owner no longer deletes a member's file through these routes.
- **QA2-sync: option (a)**, seed a normal `user_tenant` row for the connector owner. U14 record: a connector owner
  outside the tenant is refused at auto-parse (the tag's `IngestDocuments` check).
- **QB: B1**, a per-call counter in the DSN of `setupServiceTestDB`. One helper, all 32 files, proven package-wide by
  pX. B2 would leave the trap for the next lab test that sets up twice. U14 record: the lab's helper deviates from
  the tag's in this one line, and why.
- **QD: keep G2b's single-lookup replace and retarget P-M3e to it.** RC-510's invariant is that a lookup error is never
  read as "absent" ahead of a guarded write. With one lookup, the pin fails that lookup and asserts no clear and no
  write (mutant: read the error as absent). Drop one `…/exists` from the `:499` list. Restoring HEAD's pair would
  revert a reviewed resolution, and the invariant does not need it.
- **Q7: delete the port. The property was a fake-engine artefact, not a merge regression.** HEAD's fake
  `metadataDocEngine.UpdateMetadata` merged into the stored record (`72032afa8 document_test.go:455-468`). The real
  engines replace wholesale: HEAD's own `patchDocumentMetadata` comment says so, and the tag's fake (`:460`) replaces.
  `GetDocumentMetadataByID` is identical at HEAD and in the index (search read). So at HEAD a stale search already led
  to a full replace that drops unseen keys. **Pre-existing finding, lab Go, for the bug register (lead):** "a batch
  metadata update reads by search and writes the full map; a search that has not caught up drops keys it did not see."
  INFERRED by reading; not reproduced on a real engine.
