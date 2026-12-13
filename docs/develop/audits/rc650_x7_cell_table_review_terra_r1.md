# RC-650 X7 cell table, review round 1 (2026-12-13)

Reviewer: codex gpt-6.1-terra, reasoning effort high (from the run header), profile default (Codex 0.177.4, read-only sandbox). The brief named
this model; it replaces the regular-tier default (gpt-6.2-sol). Every Codex finding was re-read against the
worktree `/home/jo/rf/ragflow_go-rc650x7` at `f879595af8` and re-graded. Findings F1, F3, F5 and F9-F10 are the
verifier's own. Codex graded K4 as a BLOCKER and K9 as a MAJOR; both are downgraded to pre-existing notes (section
"Pre-existing, not X7").
Subject: `docs/develop/audits/rc650_x7_cell_table.md`.

## Impact checked

Checked with the `codegraph callers` CLI from the worktree, plus `impact` on `deleteDocEngineData`. Codex ran it and
the verifier re-ran it for the first two symbols:
- `clearParseResults`: `StartParseDocuments` (`document_parse.go:181`), `clearDocumentParseResults` (`:396`, called
  from `document_ingest.go:303`, delete-only ingest), and tests R8b, R1, R2, N1b.
- `deleteDocEngineData`: `deleteDocumentFull`, `RemoveDocumentKeepFile`. `deleteDocumentFull` is called by
  `deleteDocuments` and `DeleteDocument`. `RemoveDocumentKeepFile` is called by `convertFiles` and, through the
  file-service interface, by `deleteSingleFileRecords`.
- `updateDocumentChunkAvailability`: `BatchUpdateDocumentStatus`, `updateDocumentStatusOnly`, `revertStatusToggle`.
- `documentKnowledgeCompileTypes`: `clearParseResults`, `deleteDocumentFull`, `RemoveDocumentKeepFile`,
  `publishKnowledgeCompileStatusChange`, and 2 tests.
- `forkPatchEffects.Reset`: `DocumentPlan.Execute` through `DocumentEffects.Reset`. `commitReset`:
  `UpdateForkDocument`.
- Literal sweep of `docEngine` in the non-test `service/document` files. Every engine call site is either one of TSV
  rows 133-146 or on the Stays-on-router list (metadata, vision availability, rename at
  `document_dataset_update.go:1027-1183`, images at `document_parse.go:1057`, `imageDocumentID`). Q6: **no site is
  missing.**

## Findings

### F1
- UNIT: K2 / K6 (C1, C5, C6, C7)
- VERDICT: MAJOR (regression the design would introduce)
- REASON: `documentRowStores` picks the store set from the fork profile, not from the handles. If a dataset has a
  profile and `docEngine` is anything other than the router, `compileStore()` is the same handle as `docEngine`, so
  every "both" pass runs twice. The same holds for the K2 gates. This contradicts K2's claim that any non-router
  engine keeps "today's single gate and order exactly". It also breaks a test the gate lists as "green unchanged".
- EVIDENCE: `engine/compile_store.go:19-27` returns `e` unchanged for any engine other than the router.
  `service/document/document_vision_status_test.go:83` seeds a `ForkDatasetProfile` with a plain fake engine, and
  `:116` asserts `len(engine.updateValues) == 2` across off/on. Two stores make that 4. The fork mode is unset in
  the unit tier, which counts as enabled (F5), so `forkprofile.Of` finds the profile. (The `newReparseFixture`
  fixtures build the service with a nil `docEngine` through `testDocumentService`, so they reach this only where a
  test sets an engine.)
- SCOPE: C1 `documentRowStores` and the K2 gate rule. Choose the stores by handle identity: if
  `compileStore() == docEngine`, use one store and read no profile; otherwise use the profile rule. Add one unit cell,
  a profiled dataset on a non-router fake, asserting one call per pass for re-parse, delete and toggle.

### F2
- UNIT: K7 / P7.9
- VERDICT: MAJOR (pin gap)
- REASON: `TestForkPatchRenameOnQdrant` builds a bare `*qdrant.DocEngine`. `CompileStore` returns that engine
  unchanged, so the named mutant (`checkRename` asserts on `compileStore()`) is equivalent in that test and survives.
  The router-versus-view distinction stays unpinned.
- EVIDENCE: `service/document/fork_document_update_test.go:473` returns `qdrant.NewDocEngine(client, …)`.
  `document_dataset_update.go:1036` is `probe, ok := s.docEngine.(indexedChunkProbe)`. `compile_store.go:19-27`.
- SCOPE: Pins only. Keep the cited test and add a unit cell with `compileStoreOf` swapped to a fake that has no
  `indexedChunkProbe`. The "no points" rename must succeed; the mutant fails it closed with "cannot report indexed
  chunks".

### F3
- UNIT: P7.7 / P7.8 / P7.10 (pin harness, K10)
- VERDICT: MAJOR (pin design)
- REASON: These pins name a "recording wrapper" but not where it sits. `CompileStore` type-switches on
  `*forkQdrantRouter`, so a wrapper placed around the router as `docEngine` defeats the switch: `compileStore()`
  returns the wrapper and the view is never derived. The harness has to say where each recorder sits, or the pins can
  end up observing one handle as both stores.
- EVIDENCE: `engine/compile_store.go:20-26`. `NewQdrantEngineForIntegration` returns the bare router
  (`qdrant_integration.go:40-43`).
- SCOPE: Pin harness text in the table. The integration pins set `docEngine = rec(router)` and swap
  `compileStoreOf = func(engine.DocEngine) engine.DocEngine { return recView(engine.CompileStore(router)) }`, so the
  two handles are recorded separately.

### F4
- UNIT: K6 / failure state STORE-SET-FAILED (C6, C7)
- VERDICT: MINOR (wording; same state as today's B1 failure)
- REASON: In the delete paths, the profile read "before B1" comes after `forkGuard.Purge()` and
  `cleanupDocumentTask`; `RemoveDocumentKeepFile` has also already deleted the tasks. So "nothing changed in either
  store" is false: the fork store is already purged. A retry is safe, because Purge is idempotent and the compile rows
  and the variant snapshot are untouched.
  In `clearParseResults`, the read comes after admission and `beforePurge`, which clears the sync document's
  `content_hash`. That matches today's DIRTY-BUMP-FAILED, so it is not a regression.
- EVIDENCE: `document_crud.go:384` (purge, full delete), `:465` (purge, keep-file delete) and the task cleanup that
  follows each, `:629-635`. `document_parse.go:473-486`.
  `sync_document.go:294-296`.
- SCOPE: Failure-states text. Either reword it ("before B1: the fork output may already be purged; the compile store
  is unchanged; a retry re-runs the same path"), or resolve the store set in both callers before `Purge` and pass it
  in. With F1's identity rule the read only happens on the router.

### F5
- UNIT: Fact "Fork mode off → Of returns nil without a DB read, so every non-fork unit fixture sees one store" (K6)
- VERDICT: MINOR (fact wrong in the unit tier)
- REASON: The unit tier never calls `forkmode.Init`. An unset mode counts as enabled, so `forkprofile.Of` reads
  `dao.DB` in every unit fixture. `TestUpdateDocumentChunkAvailabilityTogglesFinalProducts` builds its service with
  `testDocumentService` and sets up no DB. The new read would hit `ForkProfileDAO.Get` on whatever `dao.DB` holds
  (`db.WithContext` on a nil DB). That the unit tier leaves the mode unset is VERIFIED: in `service/document` only two
  integration-tag files call `forkmode.Set`. What `dao.DB` holds when that test runs is SUSPECTED: some tests assign
  it without restoring it (`document_ingest_batch_test.go:87`), so it depends on test order.
- EVIDENCE: `forkmode/forkmode.go` (`Enabled()` is `mode.Load() != off`, and unset is not off). `forkprofile.go:46-51`.
  `dao/fork_profile.go:25-27`. `document_test.go:662-677`, `:3909-3918`.
- SCOPE: Fact text. F1's identity rule (no profile read when the two handles are one) removes the read from these
  fixtures.

### F6
- UNIT: K5 / K8 / P7.6
- VERDICT: MINOR (wording plus a missing cell; the shape is pre-existing)
- REASON: One PATCH can plan two `StepReset`s: a same-method `chunk_method` on a pipeline document plus a config reset
  (OCR override or template group). If the second Reset's compiled pass fails, the first Reset has already run
  `resetForkDocument`. "Before `resetForkDocument`" therefore holds per Reset, not per PATCH. `Execute` still writes
  nothing, the retry re-plans both resets (the pipeline is written only in `commitReset`), and every step is
  idempotent. The second Reset reads no variants, so "one `doc_deleted`" holds. Today's second `Purge` failure already
  has this shape.
- EVIDENCE: `forksettings/document.go:569-581` and `:606-613` (two resets); `:388-399` (resets before writes);
  `fork_document_update.go:396-420`.
- SCOPE: Reword the failure state to "per Reset". Add one unit cell: a two-reset PATCH with a compiled fork document
  gives exactly one `doc_deleted` and both resets in the recorded sequence.

### F7
- UNIT: Fact "callers take the snapshot before the call, after `forkGuard.Purge()` (:384, :468)"
- VERDICT: MINOR (fact wrong for one caller; no consequence)
- REASON: `RemoveDocumentKeepFile` takes the snapshot before `GuardForkDocuments` and `Purge`, and its `Purge` is at
  `:465`, not the `:468` the table cites twice (Facts and K3 list). Only
  `deleteDocumentFull` takes it after `Purge`. After X7 the snapshot reads the compile store, which `Purge` does not
  touch, so the order does not matter for X7.
- EVIDENCE: `document_crud.go:453` (snapshot), `:460` (guard), `:465` (purge); for `deleteDocumentFull`, `:373`
  (guard), `:384` (purge), `:401` (snapshot). The table's R2 citation `rc649_cleanup_qdrant_integration_test.go:226`
  for `svc.docEngine = eng` is `:229`.
- SCOPE: Fact text.

### F8
- UNIT: Fact "`shapeAvailability` admits `{id: [...]}` is INFERRED; P7.8 decides it"
- VERDICT: MINOR (now verified)
- REASON: The code settles it. `shapeAvailability` is documented as "id list or a single doc_id", and the `id` case
  rejects only `shapeSearch`.
- EVIDENCE: `engine/qdrant/docengine.go:171` and `:206-216`; `UpdateChunks` at `:617-626`.
- SCOPE: Fact text. Mark it verified; P7.8 stays as an outcome pin.

### F9
- UNIT: Pins (Q7)
- VERDICT: MINOR (cells missing)
- REASON: Three cells have no pin:
  - (a) STORE-SET-FAILED on the toggle. P7.11 covers only re-parse and delete. This cell should cover both callers'
    revert, including the revert's own "text availability restore failed" report.
  - (b) The other half of K4: the router sweep succeeds and the compile sweep fails. Expected: error, no
    `doc_deleted`, and the retry's snapshot still reads the compile-store variants and publishes one `doc_deleted`.
    This is K4's load-bearing case; P7.4o pins only the router-fails half.
  - (c) A profiled dataset on a non-router engine (F1).
  - (d) A never-compiled fork document (no compile collection) on delete, toggle and `Reset`. P7.2 and P7.2u cover
    only re-parse. The ungated view passes are no-ops on a missing collection, VERIFIED: `ChunkStore.Search` skips a
    missing collection (`chunkstore_search.go:226-229`); `DeleteChunks` and `UpdateChunks` return nil
    (`chunkstore_update.go:34-37`, `:203-206`); the zero-id paths never send an empty id list. So no production
    change is needed, only pins.
- EVIDENCE: Table pins P7.4o and P7.11. `document_crud.go:401-405`, `:635-671`. `document_dataset_update.go:141-160`,
  `:251-262`. `document_parse.go:1136-1140`.
- SCOPE: Pin table only.

### F10
- UNIT: table "Impact checked"
- VERDICT: MINOR
- REASON: The section omits `clearDocumentParseResults` (delete-only ingest, `document_parse.go:396`) as a caller of
  `clearParseResults`, and `clearParseResults` as a caller of `documentKnowledgeCompileTypes`. Both reach C2 and C7
  unchanged, so this is completeness only.
- EVIDENCE: `codegraph callers clearParseResults` and `codegraph callers documentKnowledgeCompileTypes` (worktree);
  `document_ingest.go:303`.
- SCOPE: Impact section text.

## Pre-existing, not X7 (no table change)

- **RC-670 / RC-671 (registered, lab class C).** A delete whose variant snapshot is empty or stale publishes no
  `doc_deleted` for a product written between the snapshot and B1/B2. K4 neither claims to close this nor widens it.
  The registered closing option (re-resolve the variants after B1 and B2) stays the fix. Codex graded this as a K4
  BLOCKER; it is not an X7 defect. Evidence: `production_bug_register.md:12222-12229`; U3 brief `:105`.
- **Infinity toggle availability filter (not in the register).** `loadAvailabilityToggleChunkIDs` does not set
  `IncludeUnavailable`, and Infinity applies a default availability filter. An off→on toggle, or a restore after "off",
  therefore cannot find the disabled rows on Infinity. Neither Qdrant store filters by default (`docengine.go:381-383`,
  `chunkstore_search_test.go:77`), so the lab and X7 are unaffected. Evidence: `wiki_refresh.go:71-83`;
  `infinity/chunk.go:1529-1531`. This is a register candidate for the lead (the sole register writer).

## Verified clean

- **K1.** The accessor premise holds: `CompileStore` gives a fresh view on the router, and returns any other engine
  (nil included) unchanged.
- **K3.** Every fork path runs `Purge` before its engine passes (`document_parse.go:490`,
  `fork_document_update.go:405`, `document_crud.go:384`, `:465`). `purgeDocumentAt` deletes `{doc_id}` on
  `engine.Get()`, behind a text-collection existence check (`forkrun/purge.go:149-191`, `Purgers` `:482-489`).
  A router generated delete would be a dead pass.
- **K4.** With the router swept first, a failed router sweep leaves the compile rows and the retry snapshot intact
  (single store failure; see F9b for the other half).
- **K5, single reset.** `recheckWritten` comes first, the fence order is preserved, and the PATCH writes run only
  after every reset (`orderResetsFirst`), so P7.6's "no config row, name or meta_fields" holds. `commitReset`'s
  config-first exception concerns a failure in `commitReset` itself, not in `Reset`.
- **K9.** The revert path is the same function and is idempotent; the status is restored before the text, matching
  today's report shape.
- **K10.** The nil fence in the integration seam is confirmed (`qdrant_integration.go:40-43`), so a fenced seam is
  needed.
- **Facts.** These citations were compared and match, except the two in F7:
  - `clearParseResults` `document_parse.go:441-554` and its steps at `:487`, `:490`, `:505`, `:509-516`;
  - `deleteDocEngineData` / `sweepDocumentChunks` `document_crud.go:629-688`;
  - the toggle `wiki_refresh.go:41-107`;
  - `Reset` `fork_document_update.go:396-420`;
  - `compile_store.go:19-29`;
  - `purge.go:151`, `:191`, `:482-489`;
  - `qdrant_integration.go:40-43`;
  - `docengine.go:617-626`.
  Other cited lines were not checked.
- **TSV.** Rows 133-146 are the document-service rows.

## Verdict

**APPROVE WITH CHANGES.** F1-F3 must be folded before the brief goes out: the identity-based store set, a rename pin
that bites, and recording handles that keep router and view apart. F4-F10 are text corrections and missing cells.
No finding is a BLOCKER. Reviewed by codex gpt-6.1-terra (high effort), verified in-model by the reviewer agent.
