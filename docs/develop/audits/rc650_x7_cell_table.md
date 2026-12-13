# RC-650 X7 cell table (lead, 2026-12-13, session 13zc): document-service passes on two stores

Terra r1 (`rc650_x7_cell_table_review_terra_r1.md`, APPROVE WITH CHANGES, F1-F10) verified by the lead and folded
(K6 rewritten, K11-K13 added, pins added). Neon r2 (`rc650_x7_cell_table_review_neon_r2.md`, REVISE, R2-1 to R2-8,
round cap reached): every finding was verified against the code and folded. K11 was rewritten (R2-1 BLOCKER), and
K6's `sameEngine` now uses `reflect.Value.Comparable` (R2-2). P7.11's fault is placed after the guard (R2-3). P7.4s was
added for S2 (R2-4). The failure-state wording, P7.6b, P7.10p and the harness preconditions were corrected
(R2-5 to R2-8).

Source: `rc650_fix_design_20261213.md` `### X7`. This table is binding on the X7 brief and **supersedes the X7 page
where the two differ**: the page was written at `6fee37f7a8`, before X1a/X1b, X5 and X9 merged, and several of its
premises do not hold at spike `f879595af8` (section "Corrections"). Class: RC-650 is A. Worktree
`/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7` from `f879595af8`, CodeGraph-indexed.

## Facts (lead-read at `f879595af8`)

- **`DocumentService`** (`service/document/document.go:34-52`) has one engine field, `docEngine`, set to `engine.Get()`
  in `NewDocumentService` (`:66`). Tests build the service as struct literals (7 `&DocumentService{` in `_test.go`)
  and assign `svc.docEngine = eng` after construction (`rc649_cleanup_qdrant_integration_test.go:229`).
- **The view** (`engine/compile_store.go:19-27`): `CompileStore(*forkQdrantRouter)` returns a new `*compileStoreView`
  on each call; `CompileStore` of any other engine, nil included, returns it unchanged. The view implements no optional
  interface (`:29`), so no `ChunkGrouper` and no `indexedChunkProbe`. Neither does the Qdrant engine have `GroupChunks`
  (only ES `elasticsearch/group.go:45` and Infinity `infinity/group.go:19`). `VisitChunkGroups` therefore falls back to
  `Search` on the view (`engine/group.go:33-63`).
- **`clearParseResults`** (`document_parse.go:441-554`): RUNNING/STOPPING refusal, `GuardForkDocuments`, admission,
  `beforePurge`, bump 1 (`:488`), `forkGuard.Purge()` (`:491`), task reset and counters on `leaseCtx`, preview cleanup,
  then `if s.docEngine == nil { return nil }` (`:505`), **one** `ChunkStoreExists` gate on the router (`:509-516`,
  `!exists` → `return nil`), variant read (`:521`), publish (`:524-528`), compiled delete (`:530`), generated delete
  (`:533`), images (`:536`), source delete (`:539`), bump 2 (`:546`), final compiled delete (`:549`).
- **`deleteDocEngineData`** (`document_crud.go:629-671`): B1, S = `sweepDocumentChunks` (`{doc_id}`, retry once,
  `:673-688`), B2 and S2 detached, `doc_deleted` with the **callers'** variant snapshot if non-empty, then metadata.
  Callers `deleteDocumentFull` (`:401-405`) and `RemoveDocumentKeepFile` (`:453-480`) take the snapshot with
  `documentKnowledgeCompileTypes` before the call: `deleteDocumentFull` after `forkGuard.Purge()` (`:384`),
  `RemoveDocumentKeepFile` before its guard (`:453`) and `Purge` (`:460-465`).
- **Toggle** `updateDocumentChunkAvailability` (`wiki_refresh.go:41-62`) loads ids with
  `loadAvailabilityToggleChunkIDs` (`:71-107`, `{doc_id}` scan, skips nav, TOC, wiki and unknown-kwd rows) and sets
  `available_int` by `{id}` in batches of 1000. Callers: `BatchUpdateDocumentStatus` (`document_dataset_update.go:141`),
  `updateDocumentStatusOnly` (`document_parse.go:1136`), `revertStatusToggle` (`document_dataset_update.go:251`).
  The status event's variants come from `publishKnowledgeCompileStatusChange` → `documentKnowledgeCompileTypes`
  (`knowledge_compile_status.go:37-48`).
- **`Reset`** (`fork_document_update.go:396-420`): `recheckWritten` (its refusal says "nothing was purged", `:375`),
  `guard.Purge()`, `resetForkDocument` (task reset + counter transaction, `:494-516`), all on `leaseCtx`. **No bump, no
  variant read, no `doc_deleted`, no compiled delete today.** `e.kb` is the dataset row (`:261`), so `e.kb.TenantID`
  names the tenant.
- **Fork purge deletes every text row of the document in the fork store**: `EnginePurger.purgeDocumentAt`
  `DeleteChunks({doc_id})` (`ingestion/forkrun/purge.go:191`), behind a text-collection existence check (`:151`). The
  purger engine is `engine.Get()`, which is the router (`Purgers`, `:482-489`). Every X7 path runs `Purge` before its
  engine passes: `clearParseResults` `:491`, `Reset` `:405`, `deleteDocumentFull` `:384`, `RemoveDocumentKeepFile`
  `:465`.
- **No compiled row of a fork document exists in the fork store**: the structure compile was refused for fork documents
  until X3 (which merges after X7), and every compile writer addresses the view since X1a/X5 (inventory pin). Any stray
  row there carries the document's `doc_id` and goes with `Purge`.
- **Bounded engine writes need a text-write fence.** `NewQdrantEngineForIntegration` builds the router with a nil
  fence (`engine/qdrant_integration.go:40-43`), so the bounded engine refuses every text write. Bounded `UpdateChunks`
  serves `available_int` by condition (`engine/qdrant/docengine.go:617-626`, `parseChunkCondition(…,
  shapeAvailability)`), then `assertTextWritable` (`:643`). `shapeAvailability` admits `{id: [...]}` (`docengine.go:171`, `:206-216`; Terra r1 F8,
  verified).
- **Fork mode in the unit tier is unset, which counts as enabled** (`forkmode/forkmode.go:43-45`: `Enabled` is
  `mode != off`). A unit fixture with a `ForkDatasetProfile` on a fake engine is therefore a fork dataset on a
  **non-router** engine (`document_vision_status_test.go:75-87`, which expects one text update per toggle, two across off and on; Neon r2 R2-7).
- **One PATCH can run two resets** (`chunkMethodSteps` plus a config reset, `forksettings/document.go:569-581`,
  `:609-617`); each is a `Reset` call. Two resets need a **pipeline document** whose PATCH keeps the same
  `chunk_method` and carries a config reset (`:579-581` with the `PipelineID` step at `:612-614`; as
  `TestForkPatchTwoResetsReleaseOnce`, `fork_reset_test.go:126-131`). A changed `chunk_method` plans one reset.
- **Rename** (`checkRename`, `document_dataset_update.go:1023-1051`) asserts `s.docEngine.(indexedChunkProbe)`; a
  fork document with points is `errRenameIndexed`. `TestForkPatchRenameOnQdrant` (`fork_document_update_test.go:476`)
  pins the qdrant rename with the real adapter.
- **Inventory pin** `engine/compile_sites_test.go` over `engine/testdata/compile_sites.tsv`. The document-service rows
  are 133-146. Classes in use: `compile`, `source`, `both`, `router-on-purpose`, `unreachable-on-fork`, `not-engine`,
  `view-injection`. An `engine.CompileStore` call must be `view-injection`, and a discarded view is a problem
  (`DISCARDED-VIEW`, `:100-113`). A site inside a package-level `var f = func…` takes the variable's name (`:391`).
- **Unit fixtures with fork datasets exist**: `newReparseFixture` (`document_reparse_test.go:238-276`, SQLite
  `setupServiceTestDB`, swappable `forkrun.RunLocks`/`Purgers`/`Admitters`, `forkDataset` adds a `ForkDatasetProfile`).
- **The integration pins that stay** (none is replaced): `TestRC649R1CleanupOnTheUpstreamChunkStore` (router,
  upstream-kind dataset), `TestRC649R2CleanupOnTheBoundedEngine` (a bare `qdrant.NewDocEngine` with an admitting fence
  as `docEngine`: `CompileStore` returns it unchanged, so it keeps today's behaviour) and
  `TestRC649F1cDocumentDeleteFenceOnTheRealConsumer` (router, upstream-kind dataset). The page's "replaces X12/X15"
  names rows of the RC-649 enumeration, not tests (no test in `service/document` carries those ids).

## Corrections to the X7 page (lead rulings)

| # | Page says | Ruling |
|---|---|---|
| K1 | a second field `compileEngine`, "set where `docEngine` is set" | **no field.** A field goes stale when a test assigns `docEngine` after construction and is nil in struct literals. One accessor derives the view at use: `func (s *DocumentService) compileStore() engine.DocEngine { return compileStoreOf(s.docEngine) }`, with the package var `compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }` (test-swappable, never nil in production). `compileStore()` is nil exactly when `docEngine` is nil, so the existing nil guards hold |
| K2 | the `ChunkStoreExists` gate (C1) "gates the source passes only; the compiled passes run on the view, where a missing collection is a no-op" | that no-op holds for the Qdrant `ChunkStore` only. On ES/Infinity `CompileStore(e)` is `e`, and the gate protects the variant read and deletes from a missing index. **One gate per handle**: `compileExists` from `compileStore().ChunkStoreExists` gates the compiled passes; `sourceExists` from `docEngine.ChunkStoreExists` gates the source passes. For a dataset without a fork profile it is one call (`sourceExists = compileExists`), so a non-fork dataset, and any non-router engine, keeps today's single gate and order exactly. Neither exists → `return nil` before bump 2, as today |
| K3 | the generated delete (`available_int 0`, C5/D2) runs on "both" | **compile store only.** On the fork store every row of the document is gone by `Purge` before this pass (Facts), and `deleteSourceChunks` (hidden source rows included) follows on the router. A router call would be a dead pass. TSV row 142 becomes `compile` |
| K4 | the delete paths' `{doc_id}` sweeps run on "both" in no stated order | both, **router first, compile store last**, for S and for S2. The callers' variant snapshot is read from the compile store before the call, and `doc_deleted` goes only where S succeeded. If the compile store were swept first and the router sweep then failed, the retry would read no variants and never publish `doc_deleted` (the RC-670 shape). With the router first, a failed router sweep leaves the compile rows and the retry's snapshot intact |
| K5 | `Reset` order "bump, variant read, `doc_deleted`, compiled delete, generated delete, `Purge`, bump, final compiled delete" | `recheckWritten` **stays first** (its refusal promises nothing was purged). Then bump 1, then (if `compileExists`) variant read → publish → compiled delete → generated delete, then `Purge`, bump 2, then (if `compileExists`) the final compiled delete, then `resetForkDocument`. All on `leaseCtx`. Any error returns before `resetForkDocument` and before the PATCH's writes (`RESET-COMPILED-PASS-FAILED`); the same PATCH re-plans the same reset |
| K6 | "both" passes decide fork-ness with `forkprofile.Of` (unstated where) | **stores by handle identity first, profile second** (Terra r1 F1). `documentRowStores(ctx, datasetID) ([]engine.DocEngine, error)`: `cs := s.compileStore()`; `docEngine == nil` → `nil, nil`; if `sameEngine(cs, s.docEngine)` → `[s.docEngine]` with **no profile read**. `sameEngine(a, b)`: `reflect.ValueOf(a).Comparable() && reflect.ValueOf(b).Comparable()` (the **Value** method: `Type.Comparable` is true for a struct with an interface field whose dynamic value is not comparable, and `==` then panics; Neon r2 R2-2) and then `a == b`; when either is not comparable, the handles count as **the same**. `CompileStore` returns a new handle only for the router, and that handle is a pointer (comparable), so a non-comparable handle can only be one returned unchanged. Otherwise: else `forkprofile.Of(ctx, dao.DB, datasetID)`: error → returned; no profile → `[cs]`; profile → `[s.docEngine, cs]` (router first, K4). The K2 gates use the same rule (one gate when the handles are the same). So any non-router engine, profiled or not, keeps today's single store and single gate. Read **once per entry**: `clearParseResults` before bump 1 (only when `docEngine != nil`); `deleteDocEngineData` before B1; each `updateDocumentChunkAvailability` call before its first update. Failure state `STORE-SET-FAILED` (below) |
| K7 | P7.9 [unit] rename refusal, new | `TestForkPatchRenameOnQdrant` (`:476`) is re-run, but it uses a bare `qdrant.NewDocEngine` (`:473`), where `CompileStore` is the identity, so the "assert on `compileStore()`" mutant survives it (Terra r1 F2). **New unit cell P7.9u**: `compileStoreOf` swapped to a fake without the probe; a no-points fork rename succeeds (SQL only) and an indexed one is `errRenameIndexed`. Rename stays on `docEngine` |
| K8 | P7.5 template group changed, P7.6 group removed | one code path (`Reset`), so one state pin (P7.5). P7.6 becomes the `RESET-COMPILED-PASS-FAILED` cell, which the page named but did not pin |
| K9 | toggle "keeps one id list per store" | kept. For each store of `documentRowStores`: load ids **on that store**, update **on that store**. The revert path calls the same function, so a partial failure (router flipped, view failed) is reverted on both stores by `revertStatusToggle` (idempotent) |
| K11 | (new) recording wrappers in the pins | **rewritten after Neon r2 R2-1 (BLOCKER, lead-verified).** The r1 fold counted router-side calls with a recording text-write fence. That cannot work: `qdrant.TextWriteFence` is `func(ctx, collection) error` (`docengine.go:47`), so it sees no method, condition or id. It fires only on bounded text writes, so it never fires for an upstream-kind dataset, which the router serves from its `ChunkStore`. P7.10 was vacuous under it, and P7.8's id assertion impossible. **Integration pins that count calls on both sides** (P7.7, P7.8, P7.10) set `docEngine = recRouter(router)`. `recRouter` records every verb with its condition and ids, and forwards `GetType`, `VisionStore()` (`engineVision` asserts it, `forkrun/purge.go:75`) and any optional interface the path asserts. They swap `compileStoreOf` to `func(e) { if w, ok := e.(*recRouter); ok { return recView(engine.CompileStore(w.inner)) }; return engine.CompileStore(e) }`. The view is still derived through the `*forkQdrantRouter` switch, and `sameEngine` is false. **Unit pins** set `docEngine` to a router fake and swap `compileStoreOf` to a distinct compile fake. The switch itself is pinned by `TestRC650X1P1_ViewRouting` (`engine/compile_store_test.go:62`). **P7.10e and P7.10p keep `compileStoreOf` unswapped**: they pin the identity short-circuit |
| K12 | (new) `Reset` "before `resetForkDocument`" | per `Reset` call, not per PATCH (Terra r1 F6): a PATCH with two resets runs K5 twice; the second finds no compiled rows (no variants, no publish). Pre-existing retry shape, unchanged. Cell P7.6b pins one `doc_deleted` across the two |
| K13 | (new) bug register | Terra r1 regrade: `loadAvailabilityToggleChunkIDs` sets no `IncludeUnavailable`, and Infinity filters unavailable rows by default (`infinity/chunk.go:1529-1531`), so an off→on toggle cannot find the disabled rows there. Not reachable in the lab (no Qdrant store filters by default); pre-existing; registered **RC-725** by the lead, not folded into X7 |
| K10 | planted-row integration pins through the router | the seam router has no text-write fence (Facts), so the bounded deletes and updates of P7.1, P7.3, P7.4, P7.5, P7.8 would be refused. **New integration-tag seam** in `engine/qdrant_integration.go`: `NewQdrantEngineForIntegrationFenced(endpoint string, db func() *gorm.DB, fence qdrant.TextWriteFence) (DocEngine, error)`. `NewQdrantEngineForIntegration` calls it with nil, and the tests pass an admitting fence `func(context.Context, string) error { return nil }`, as R2 does. Fork-store rows are planted with raw HTTP (as R2, `rc649_cleanup_qdrant_integration_test.go:197-215`); compile-store rows through the view's `InsertChunks` after `CreateChunkStore`. `forkrun.Purgers` returns `EnginePurger{DB, Engine: router, Objects: <fake storage>}`, so the real `purgeDocumentAt` deletes the fork-store rows |

## Production changes (the only ones)

| Id | Site | Change |
|---|---|---|
| C1 | `document.go` | `compileStore()` accessor and package var `compileStoreOf` (K1); `documentRowStores` (K6). No struct field |
| C2 | `knowledge_compile_status.go:67` `documentKnowledgeCompileTypes` | `engine.VisitChunkGroups(ctx, s.compileStore(), …)`; nil guard on `compileStore()` (same value as today's) |
| C3 | `wiki_refresh.go` `loadDocumentRowIDs`, `deleteDocumentRows` | take the engine as a parameter `de engine.DocEngine`; `deleteDocumentCompiledChunks` passes `s.compileStore()`, `deleteSourceChunks` passes `s.docEngine` |
| C4 | `wiki_refresh.go:254` `deleteDocumentGeneratedChunks` | on `s.compileStore()` only (K3) |
| C5 | `wiki_refresh.go:41`, `:71` toggle | `updateDocumentChunkAvailability` iterates `documentRowStores`; `loadAvailabilityToggleChunkIDs` takes `de` (K9). Error message shape unchanged (the `3022` branch reads it) |
| C6 | `document_crud.go:673` `sweepDocumentChunks` and its two calls in `deleteDocEngineData` | `sweepDocumentChunks` takes `de`; S and S2 each loop the stores router-first (K4). An S error on any store returns as today (no `doc_deleted`); an S2 error is `fenceErr` as today. `documentRowStores` before B1 |
| C7 | `document_parse.go:505-552` `clearParseResults` | stores resolved before bump 1 (K6); per-handle gates (K2). Order after the counters: compiled helper A (variant read, publish, compiled delete, generated delete) if `compileExists`; images and source delete on `docEngine` if `sourceExists`; neither → `return nil`; bump 2; final compiled delete if `compileExists`. For a non-fork dataset this is today's sequence exactly |
| C8 | `fork_document_update.go:396` `Reset` | K5 order, using the same helper A and the same final step as C7 (one implementation of each, called from both) |
| C9 | `engine/qdrant_integration.go` (integration tag) | `NewQdrantEngineForIntegrationFenced` (K10) |
| C10 | `engine/testdata/compile_sites.tsv` | rows 133-146 re-keyed and re-classed for the moved call sites; new `view-injection` row for `compileStoreOf`. Expected classes: `documentKnowledgeCompileTypes` → `compile`; `deleteDocumentGeneratedChunks` → `compile`; `loadDocumentRowIDs`/`deleteDocumentRows` → `both` (one parameterised site serving each store); `sweepDocumentChunks`, toggle sites → `both`; `clearParseResults` gets two `ChunkStoreExists` rows, `compile` (view) and `source` (router). Every other row is unchanged. The brief lists the final rows; the pin decides |

**Stays on `docEngine` (router), each with a swap mutant in the gate:** `checkRename`'s `indexedChunkProbe` assertion
(the view has no probe, so every qdrant rename would fail closed); the rename `UpdateChunks` and its
`ChunkStoreExists`; the three `forkrun.SetVisionDocAvailability` calls; the metadata calls (`document_metadata.go`);
`imageDocumentID`'s `Search`; the images pass `deleteDocumentChunkImages`; `deleteSourceChunks`; the
`EnginePurger` engine.

**Out of scope.** `wiki_contribution:<doc>` and `wiki_map_active:<doc>` rows (the consumer's retraction owns them, on
the view since X1a). N4's Warn. Dataset and user delete (X8). The X5 lost-lease residuals (a), (b): X7's passes are
their backstop and add nothing for them.

## Failure states

- RC-649's, per store: `ROWS-REMAIN` (compile store), `SOURCES-REMAIN` (router), `DIRTY-BUMP-FAILED`,
  `FINAL-BUMP-FAILED`. Unchanged meaning.
- `STORE-SET-FAILED` (new, K6; reachable only when the handles differ): the fork-profile read fails.
  `clearParseResults` and `deleteDocEngineData` return it before bump 1 / B1, before any pass of their own.
  In `clearParseResults` the read sits after admission and `beforePurge` and before bump 1, so neither the bump nor
  `forkGuard.Purge()` (`:491`) nor the task cleanup has run. Only the effects before that point stand: admission, and
  `beforePurge`'s own write (connector sync clears `content_hash`, `sync_document.go:294-296`), which is the state
  today's `DIRTY-BUMP-FAILED` leaves (Neon r2 R2-5). In `deleteDocEngineData` the callers' `Purge` and the task
  cleanup precede the call, so the fork-store text rows are already gone and the compile store is untouched: the state
  today's B1 failure leaves (Terra r1 F4). The retry is safe in both. The toggle returns it before its first update; the caller's
  existing revert path runs. In the revert itself the restore reports it as a text-availability restore failure (today's
  shape).
- `RESET-COMPILED-PASS-FAILED` (new; per `Reset` call, K12): a step of K5 before `resetForkDocument` fails. `Reset`
  returns the error, `Execute` returns at once (`forksettings/document.go:401-404`), the PATCH writes no config, name or
  meta_fields, and the same PATCH re-plans the same reset(s). Steps that ran before the failure stand: a failure at
  bump 2 or the final compiled delete comes after the publish, the compiled and generated deletes and `Purge`; a
  failure in a PATCH's second reset comes after the first reset completed (`Purge` and `resetForkDocument`). The
  re-planned PATCH finds no compiled rows and publishes nothing again (Neon r2 R2-5).

## Pins

Tiers: `unit` = `bash build.sh --test ./internal/service/document/...` with `newReparseFixture`-style SQLite fixtures,
`compileStoreOf` swapped to a second recording fake; `integration` = lab `qdrant-go` through
`NewQdrantEngineForIntegrationFenced` plus MySQL (`mysqltest.Open`), env-gated like F1c. Each pin gets a killed mutant
before merge; the mutant column names it.

| Pin | Tier | Input shape | Asserted outcome | Mutant |
|---|---|---|---|---|
| P7.1 | integration | re-parse (`clearParseResults`) of a fork document with compile-store rows: visible `tree` row, hidden wiki staging row, hidden `nav_doc` leaf; fork-store rows: a source row and a hidden source row; another document's compile row | the document has no row in either store; the other document's row is untouched; exactly one `doc_deleted` with variants from the compile store; bump count 2 | variant read on `docEngine` (no event); compiled delete on `docEngine` (rows remain) |
| P7.2 | integration | re-parse of a never-compiled fork document (no compile collection) | no event, no error, fork-store rows gone, compile collection still absent | none on Qdrant (a missing collection is a no-op there, so a gate mutant survives by design); the gate's mutant is P7.2u's |
| P7.2u | unit | same, with a compile fake whose `ChunkStoreExists` is false and whose `Search`/`DeleteChunks` fail | no compile-store call after `ChunkStoreExists`; source passes run on the router fake | remove the gate |
| P7.3 | integration | `DeleteDocument` (full) of a compiled fork document | no row of the document in either store; one `doc_deleted` with the compile-store variants; document row gone | S without the compile store (rows remain) |
| P7.4 | integration | `RemoveDocumentKeepFile` of a compiled fork document | as P7.3; file row kept | as P7.3 |
| P7.4o | unit | delete path, router sweep fails, compile sweep would succeed (K4) | error returned; no `doc_deleted`; compile fake received **no** delete; a retry with the router healthy reads the variants and publishes one `doc_deleted` | swap the store order |
| P7.4p | unit | delete path, router sweep succeeds, compile sweep fails (K4's other half) | error; no `doc_deleted`; the compile rows remain; a retry reads the variants and publishes one `doc_deleted` | publish before the compile sweep |
| P7.4s | unit | delete path S2 (Neon r2 R2-4): `deleteDocumentFull` with a late compiled row planted in the compile fake at bump 2 (the `TestRC649F1aDocumentDeleteOrder` shape, `rc649_cleanup_test.go:575-580`) | S2 sweeps the router fake, then the compile fake; the late compile row is gone; one `doc_deleted` | S2 sweeps `docEngine` only (S loops both) |
| P7.2d | integration | never-compiled fork document (no compile collection): full delete, toggle off/on, PATCH reset | each succeeds; no event; no compile collection created | a compile-side pass that creates the store or errors on a missing one |
| P7.5 | integration | fork PATCH with a changed template group (reset) on a compiled fork document | compile-store rows gone, one `doc_deleted` with the old variants, fork-store rows gone, task reset | remove the helper call from `Reset` |
| P7.5o | unit | `Reset` order | recorded sequence: `recheckWritten`, bump, variant read, publish, compiled delete, generated delete, purge, bump, final compiled delete, `resetForkDocument` | move bump 2 before `Purge` |
| P7.6 | unit | `Reset` with the compiled delete failing (`RESET-COMPILED-PASS-FAILED`) | error; `Purge` and `resetForkDocument` not called; the PATCH wrote no config row, name or meta_fields; the same PATCH run again with the store healthy completes | continue after the error |
| P7.6b | unit | one PATCH with two resets on a compiled fork **pipeline** document (same `chunk_method` + config reset, Facts) | exactly one `doc_deleted`; both resets complete | the variants are read once per PATCH and reused by the second `Reset` (two events). Neon r2 R2-6: `PublishDeleted` drops empty variants, so the r1 mutant only re-tested P7.5 |
| P7.7 | integration | generated pass: a hidden staged wiki row and a `nav_doc` leaf in the compile store | both deleted; the generated delete sent no call to the router (K3) | send the generated delete to the router only |
| P7.8 | integration | toggle off then on, compiled fork document: a non-wiki final row and a wiki staging row in the compile store; a source row in the fork store | the final row and the source row flip and flip back; the wiki row never changes; no compile-store id was sent to the router (recording wrapper) | load ids on the view, update on the router |
| P7.8f | unit | toggle with the compile store's update failing after the router flipped (K9) | error; `revertStatusToggle` restores `available_int` on both stores; status row restored | revert only the router |
| P7.9 | unit (cited) | rename on the bare qdrant adapter | `TestForkPatchRenameOnQdrant`, re-run | — |
| P7.9u | unit | fork rename with `compileStoreOf` swapped to a fake without `indexedChunkProbe` (K7) | no-points rename succeeds SQL-only; indexed rename is `errRenameIndexed` | `checkRename` asserts on `compileStore()` |
| P7.10 | integration | upstream-kind dataset on the router: re-parse and toggle | exactly one `ChunkStoreExists`, one variant read, one call per pass (recording wrapper); outcome as R1 | call both stores for a non-fork dataset |
| P7.10e | unit | non-router engine (ES-type fake, `ChunkStoreExists` false) | `clearParseResults` returns after the single gate with no other engine call, as today | gate only the source passes |
| P7.10p | unit | fork-profile dataset on a **non-router** fake engine (`document_vision_status_test.go` shape), `compileStoreOf` **not** swapped; re-parse, full delete and toggle off/on | one store per pass, one gate in re-parse, no `fork_dataset_profile` query inside `updateDocumentChunkAvailability` and `deleteDocEngineData` (query probe); one text update per toggle (two across off and on), as that test | select stores by profile only (two updates per toggle) |
| P7.11t | unit | `STORE-SET-FAILED` on the toggle, forward and in `revertStatusToggle` | forward: error before any update, status reverted; revert: reported as a text-availability restore failure | swallow the profile error |
| P7.11 | unit | `STORE-SET-FAILED` in `clearParseResults` and `deleteDocEngineData`, `compileStoreOf` swapped to a distinct fake. In `clearParseResults` the `fork_dataset_profile` fault is installed **inside `reparse.beforePurge`**, after `GuardForkDocuments` has read the profile (`purge.go:460`); a static fault ends the call at the guard and the mutant survives (Neon r2 R2-3) | error before bump 1 / B1; no bump and no engine call recorded; in `clearParseResults` also no `Purge` (recording purger) | read the profile after bump 1 |
| P7.12 | unit | inventory pin `TestRC650X1P2_SiteInventory` with the C10 rows | green | an unclassified site |

**Harness preconditions** (Neon r2 R2-7, lead-checked; binding on the brief):
- P7.2d and P7.11t: `BatchUpdateDocumentStatus` skips the text toggle when `ChunkNum == 0`
  (`document_dataset_update.go:131`). Seed `ChunkNum > 0`, or drive `updateDocumentStatusOnly`. In P7.2d, run the
  three operations on separate documents (or in the order toggle, reset, delete). The kill comes from the ungated
  compile-side calls: delete and toggle `Search`.
- P7.4p: drive `deleteDocumentFull` (or `RemoveDocumentKeepFile`), not `deleteDocEngineData`, so the retry re-reads the
  variants. Fail **S** (`document_crud.go:637`): an S2 failure still publishes.
- P7.9u: the router fake returns `GetType() == "qdrant"` and implements `indexedChunkProbe`. The compile fake also
  returns `"qdrant"`, as `compileStoreView.GetType()` does (`compile_store.go:190`).
- P7.11t: swap `compileStoreOf` to a distinct fake. Isolate the revert leg in its own subtest: the forward update fails
  first, then the profile fault applies during the revert.
- `documentRowStores` returns `nil, nil` for a nil `docEngine` (K6; R2-8).

Existing pins re-run by the gate, expected green unchanged: R1, R2, F1c, R7, F1d, N1b, R8b,
`TestUpdateDocumentChunkAvailabilityTogglesFinalProducts`, `TestDocumentKnowledgeCompileTypes*`,
`TestForkPatchRenameOnQdrant`, the whole `service/document` unit package and the `engine` unit package.

## Impact checked

`codegraph callers` at `f879595af8` (worktree index): `clearParseResults` (`StartParseDocuments`, `clearDocumentParseResults` `document_parse.go:396` (delete-only ingest) + 4 tests),
`deleteDocEngineData` (`deleteDocumentFull`, `RemoveDocumentKeepFile` + R7, F1d), `sweepDocumentChunks`
(`deleteDocEngineData` ×2), `updateDocumentChunkAvailability` (`BatchUpdateDocumentStatus`,
`updateDocumentStatusOnly`, `revertStatusToggle` + 1 test), `loadAvailabilityToggleChunkIDs`, `deleteDocumentRows`
(`deleteSourceChunks`, `deleteDocumentCompiledChunks`), `loadDocumentRowIDs`, `deleteDocumentGeneratedChunks`
(`clearParseResults`), `documentKnowledgeCompileTypes` (`deleteDocumentFull`, `RemoveDocumentKeepFile`,
`publishKnowledgeCompileStatusChange`, `clearParseResults` + 2 tests). Every changed function is unexported in `service/document`; the
exported entries' signatures do not change, so the blast radius is that package, the TSV and the integration seam.
New guard: `STORE-SET-FAILED` reaches the writers `clearParseResults`, `deleteDocEngineData` (both delete paths) and the
toggle (three callers above), all in scope. `Reset` callers: the fork PATCH plan only (`forksettings`). Serena was not
activated.
