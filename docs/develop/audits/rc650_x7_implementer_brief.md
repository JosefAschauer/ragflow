# RC-650 X7 implementer brief (lead, 2026-12-13, session 13zf): document-service passes on two stores

X7 builds `rc650_x7_cell_table.md` (binding; it supersedes the X7 page of `rc650_fix_design_20261213.md`) **as
corrected below**. Where this brief and the table differ, the brief wins. Class: RC-650 is A. The work runs under the
scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok` lines or one
`STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only the log it
names.

**Review status (read this).** The table went through two review rounds (Terra r1, Neon r2); both rejected it, every
finding is folded and lead-verified, and the round cap is reached. **K11 (the recording wrappers) was rewritten after
round 2 and has had no reviewer**; L1 below closes its forwarding list. K11 is the narrow question of the X7 diff
review.

**Challenge the brief.** Earlier review findings came from wrong or weak facts in the lead's brief. If a hard fact
below does not match the code, or a prescribed assertion would still let a plausible wrong implementation pass, say so
under "Brief challenges". **Check K11 in particular**: if `recRouter` must forward a method not listed in L1, or a
path asserts on `docEngine` in a way the hard facts do not list, that is a brief challenge. Fix it if the fix stays
inside SCOPE; otherwise stop and report it. An empty section is a valid answer.

## Hard facts (verified by the lead this session at `2e9478af6f`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x7`, branch `rc650/x7`, fast-forwarded to spike `2e9478af6f` (X2b merged),
  CodeGraph synced. The lead ran `wt_setup.sh` with `rc650x7_anchors.txt`: clean, anchors 87/87. Since the table's
  base `f879595af8` only X2b's files changed (`forkprofile/compile_binding.go`, `service/datasetartifact/*`), so every
  line number in the table holds, except `TestForkPatchRenameOnQdrant`, now at `fork_document_update_test.go:486`
  (the table says `:476`), and the plan step: `internal/forksettings/document.go:401-403` (`case StepReset`).
- **Repository rules** (`.claude/CLAUDE.md`, `AGENTS.md` digest): never raw `go test`/`go build`; the gate calls
  `wp17run.sh`, which calls `build.sh` under the shared `build-wp17/.unit.lock`. CodeGraph first for symbols and callers
  (`codegraph callers|impact` in the worktree). Do not activate Serena. Never stage `.codegraph/` or `.serena/`. Never
  push or merge. No `t.Parallel()` in a pin that swaps a package global (`compileStoreOf`, `bumpWikiDirtyRevision`,
  `forkrun.Purgers`, `dao.DB`). No live model.
- **Gate** `$S/x7_gate.sh` (subcommands `go`, `unit [sd|en]`, `it`, `mutants`). Evidence:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x7-evidence/`, mutant patches in `.../mutants/`.
  - `go`: file allowlist (SCOPE), `//go:build integration` on `*_integration_test.go`, gofmt, **TSV rows changed only
    under `service/document/`**, and the two `docEngine` lines of `document_parse.go` that stay (L3), each exactly once.
  - `unit`: whole packages, `sd` = `internal/service/document`, `en` = `internal/engine` (X1P1, X1P2, X1P5).
  - `it`: the whole `internal/service/document` package with tag `integration`, through `wp17run.sh mysql`
    (`docker/go-lab-mysql-it.sh`: throwaway lab MySQL database, test container on `ragflow-go-lab_qdrant-go-private`)
    plus `U7IT_QDRANT_URL`/`U7IT_RUN` and R2's `QDRANT_CONFORMANCE_ENDPOINT=http://qdrant-go:6333`/`_PREFIX`.
  - Pin names are anchored: every pin is a test function `TestRC650X7<id>_<Words>`, cells as `t.Run` subtests. A SKIP
    of an X7 pin fails. **Cited pins** must show `--- PASS: <full name> (` and no SKIP: `sd` R7, F1d, N1b,
    `TestUpdateDocumentChunkAvailabilityTogglesFinalProducts`, both `TestDocumentKnowledgeCompileTypes*`,
    `TestForkPatchRenameOnQdrant`, `TestForkPatchTwoResetsReleaseOnce`, `TestForkResetStopsWithALostLease`,
    `TestDocumentStatusToggleMirrorsToVisionPoints`; `it` R1, R2, F1c, R8b.
- **Existing tests and the new profile read (K6).** Every existing `service/document` unit test runs on a fake or nil
  `docEngine`: no unit test can build a router (`forkQdrantRouter` is unexported; its test constructor is
  integration-tagged). So `CompileStore` returns the same handle and no profile is read. Under the integration tag:
  - R1 sets the bare router (`rc649_cleanup_qdrant_integration_test.go:95`, `:138`). Its fixture pushes `dao.DB` to a SQLite DB
    that migrates `fork_dataset_profile` (`document_test.go:597`), and fork mode is on (`:94`). There is no profile row,
    so `forkprofile.Of` returns nil (`dao/fork_profile.go:28`) and the store set is `[view]`. The view routes every
    dataset verb to the same ChunkStore (`compile_store.go:39-80`), so R1's outcome is unchanged.
  - F1c sets `&rc649FinalSweepHook{DocEngine: eng}` (`rc649_delete_fence_integration_test.go:200`). `CompileStore`
    returns that wrapper unchanged, so its handles are the same.
  - R2 (bare `qdrant.NewDocEngine`) and R8b (a fake) keep the same handle.
  - Reset tests all use `forkPatchFixture` → `newReparseFixture` → `setupServiceTestDB` + `pushServiceDB`, which
    migrates `wiki_document_dirty` (`document_test.go:617`), so the new bumps succeed. The RC-120 tests' engine is
    `metadataDocEngine` (embeds `fakeChatDocEngine`: `ChunkStoreExists` false, `document_test.go:189-215`), so the new
    compile passes are skipped.
  - **No existing test file is in the allowlist.** If one must change, stop and report.
- **Assertions on `docEngine` along the four entries** (re-parse, delete, toggle, reset). The lead's sweep covered
  named and anonymous interfaces in `service/document`, `ingestion/forkrun` and `engine`:
  - `checkRename` → `indexedChunkProbe` (`document_dataset_update.go:1036`), on the PATCH rename only.
  - `engineVision` → `interface{ VisionStore() *qdrant.Client }` (`forkrun/purge.go:75`), reached from the three
    `forkrun.SetVisionDocAvailability(…, s.docEngine, …)` calls (`document_dataset_update.go:163`, `:258`,
    `document_parse.go:1143`). It **fails open**: an engine without `VisionStore` silently skips the vision toggle.
  - `engine.VisitChunkGroups` → `ChunkGrouper` (`engine/group.go:33`). Neither the router nor the view implements it,
    so the variant read falls back to `Search`.
  - `engine.CompileStore`'s type switch on `*forkQdrantRouter` (`compile_store.go:20-24`).
  - The purge asserts on **its own** engine (`p.Engine`): `ownerDetacher` (`purge.go:200`, which also fails open) and
    `engineVision(p.Engine)` (`:67`). `forkrun.Purgers` builds it from `engine.Get()` (`:483-488`).
  - The router's optional methods are six: `DocumentChunksIndexed`, `ScrollAvailableIDs`, `DetachDocumentOwner`,
    `WipeVisualGraph`, `VisionStore` and `RefuseDatasetFeature` (`fork_qdrant_router.go:377-417`). X1P5 lists five;
    `RefuseDatasetFeature` is the sixth.
- **Qdrant's ChunkStore treats a missing collection as a no-op** for `Search` (`chunkstore_search.go:241`),
  `DeleteChunks` (`chunkstore_update.go:16`) and `UpdateChunks` (`:185`).
- **Contexts.** `clearParseResults`' engine passes run on `ctx`, not on `leaseCtx` (`document_parse.go:509-552`).
  `Reset` runs everything on `leaseCtx` (`fork_document_update.go:401`). `TestForkResetStopsWithALostLease`
  (`fork_reset_test.go:456`) loses the lease inside `Purge` and requires `errors.Is(err, context.Canceled)`.
- **TSV key format** (`engine/compile_sites_test.go:33-40`, `:385-395`): `path::Func::Form::n<TAB>class`. `Func` is
  `Type.Method` with the pointer stripped, or the variable's name for a package-level `var f = func…`. `Form` is a verb
  (`CreateChunkStore InsertChunks UpdateChunks DeleteChunks DropChunkStore ChunkStoreExists Search GetChunk`) called **on
  any receiver**, or `engine.Get|WalkRows|VisitChunkGroups|CompileStore`. `n` counts within the function. An
  `engine.CompileStore` call must be `view-injection`.
- **Fixtures.**
  - Unit: `newReparseFixture` (`document_reparse_test.go:238`; `forkDataset` `:279` adds the profile),
    `forkPatchFixture` (`fork_document_update_test.go:77`), `seedVisionStatusDoc`/`newVisionStatusEngine`
    (`document_vision_status_test.go:52-87`: a real `qdrant.Client` on `httptest`, which records vision writes), and
    `bumpWikiDirtyRevision` swap (`rc649_cleanup_test.go:221-237`).
  - Integration: `rc649CleanupFixture` (`rc649_cleanup_qdrant_integration_test.go:61`), R1's planting (`:95-140`),
    R2's raw-HTTP planting (`:197-215`). Tenant `"u7it"+U7IT_RUN` with **a distinct kb id per pin** (the gate's sweep
    deletes collections matching `u7it<run>`); refuse a run id that fails `rc649U7ITRun`, as R1 does. The gate's
    `U7IT_RUN` is 10 characters: `ensureTestTenantOwner` writes `user_tenant.id = tenant+"_"+tenant` into a
    32-character column (`document_test.go:772`), so a pin that calls it must not lengthen the tenant beyond
    `"u7it"+run` (base dry run, first attempt: F1c failed with MySQL Error 1406 on a 24-character run id).
  - SQLite under the integration tag is fine (R1 uses it). No X7 cell needs MySQL; the runner provides it for R8b and
    F1c.

## Lead corrections to the table (13zf)

- **L1 (K11) Closed forwarding list, parity cell.** `recRouter` wraps the router (`inner`), records every
  `DocEngine` verb with its condition and ids, and forwards **exactly the router's six optional methods** (above) to
  `inner`. `recView` wraps the view and forwards exactly the view's one optional method, `RefuseDatasetFeature`
  (`compile_store.go:104-114`; Terra r1 F3). The view's comment at `:29`, which says it implements none, is wrong but
  outside X7's scope. The `compileStoreOf` swap is as K11. `forkrun.Purgers`
  returns `EnginePurger{DB, Engine: <the bare router>, Objects: <fake storage>}`, **never the recorder**: the purge's
  calls are not X7 passes, and its own assertions need the real router. **New integration cell P715k:** for each of the
  six interfaces plus `engine.ChunkGrouper` and `types.RowWalker`, `recRouter` satisfies it iff the router does, and
  `recView` iff the real view does. Mutant `si-recrouter-no-vision`.
- **L2 (P7.2d) Mutant.** Given the no-op fact, an "errors on a missing collection" mutant cannot fail on Qdrant. The
  table's harness note "the kill comes from the ungated compile-side calls" is superseded. P7.2d's mutant is
  `si-create-compile-store`: `deleteDocEngineData` calls `compileStore().CreateChunkStore` before S, and P7.2d's
  "compile collection still absent" fails. No existence gate is added to the toggle or the delete paths.
- **L3 (stays on `docEngine`) Guards.**

  | Site | Guard |
  |---|---|
  | `checkRename`'s probe | scope (file not allowlisted) + P79u |
  | rename `UpdateChunks`/`ChunkStoreExists` | scope only. A swap is equivalent on every reachable input: fork datasets cannot reach it (`unreachable-on-fork`), and on a non-fork dataset the view addresses the same ChunkStore |
  | `SetVisionDocAvailability` ×3 | `:163` and `:258` by scope; `document_parse.go:1143` by the gate's KEEP check |
  | metadata calls, `imageDocumentID` | scope |
  | `deleteDocumentChunkImages`' `Search` (`document_parse.go:1057`) | KEEP check + `su-images-on-compile` (P72u) |
  | `deleteSourceChunks` (passes `s.docEngine` under C3) | `su-source-delete-on-compile` (P72u) |
  | `EnginePurger` engine | scope + `en-purger-on-view` (X1P2: a new `CompileStore` site) |

  In P72u the compile fake's `ChunkStoreExists` is false and **every other compile-fake verb returns an error**. The
  router fake answers `ChunkStoreExists` true and has a row with an image. `deleteDocumentChunkImages` returns before
  its `Search` when no storage backend is set (`document_parse.go:1049-1052`; Terra r1 F4), so P72u installs a storage
  fake with `storage.GetStorageFactory().SetStorage(…)` and restores it in `t.Cleanup`, as
  `document_parser_selection_test.go:443-447` does. The cell asserts that `clearParseResults`
  returns nil, the compile fake records no call after `ChunkStoreExists`, and the router fake records the images
  `Search` and the source delete.
- **L4 (K6) Non-comparable handles.** New unit cell P714c: `docEngine` is a DocEngine **value** whose type is not
  comparable (a struct with a map field, passed by value), and `compileStoreOf` is unswapped. Then
  `documentRowStores` returns `[docEngine]` with no `fork_dataset_profile` query (query probe) and no panic. Mutant
  `su-sameengine-plain-eq` (`a == b` without the `Comparable` checks) panics.
- **L5 Contexts and wrapping.** C7 keeps `ctx` for `clearParseResults`' engine passes. Helper A and the final step take
  the context as a parameter; `Reset` passes `leaseCtx`. Every error `Reset` returns wraps its cause with `%w`. After
  X7, `TestForkResetStopsWithALostLease` may meet the cancellation at bump 2 (the lease is lost inside `Purge`), so the
  `%w` is what keeps it green.
- **L8 (Terra r1 F2) `Reset` order: `Purge` before the compiled passes.** This supersedes K5's order and the table's
  P7.5o sequence. `Guard.Purge` can refuse (a held visual-graph fence: `ErrLeaseUnavailable`, a 102 that promises
  nothing was written; `TestForkPatchConfigResetRefusedOnceThenRetryEndsReset`, `fork_rc120_test.go:27`). With K5's
  order, helper A would already have published `doc_deleted` and deleted the compiled products. `Purge` deletes only
  fork-store rows, so the compile-store variants are still there after it. The order is now `recheckWritten` → bump 1
  → `Purge` → (if `compileExists`) helper A → bump 2 → (if `compileExists`) the final compiled delete →
  `resetForkDocument`. That is `clearParseResults`' own order. `RESET-COMPILED-PASS-FAILED` keeps its meaning:
  `Purge`, and whatever ran before the failing step, stands, and the re-planned reset purges again (idempotent).
  P75o asserts this sequence. **New unit cell P76r:** a fork PATCH reset whose `Purge` is refused
  (`useHeldVGFence`, `document_test.go:6006`) on a compiled document with distinct router and compile fakes → the 102
  answer, no compile-store call after the gate, no `doc_deleted`, compile rows intact. Mutant
  `su-helper-before-purge` (K5's original order) must fail P75o and P76r.
- **L6 `Reset` scope.** `Reset` reads no store set: its passes are compile-store only (K5). Its one gate is
  `compileStore().ChunkStoreExists` (skipped when `compileStore()` is nil). Bumps 1 and 2 run whatever the gate says, as
  in `clearParseResults`.
- **L7 TSV.** Only rows under `service/document/` may change (gate `go`); the pin decides the rest. Expected:
  - unchanged: `NewDocumentService::engine.Get` `both`, `imageDocumentID::Search` `source`,
    `sweepDocumentChunks::DeleteChunks::1/2` `both`, `applyDocumentRename::*`, `deleteDocumentChunkImages::Search`
    `source`, `documentKnowledgeCompileTypes::engine.VisitChunkGroups` `compile`, `deleteDocumentRows::DeleteChunks`,
    `loadDocumentRowIDs::Search`, `loadAvailabilityToggleChunkIDs::Search` and
    `updateDocumentChunkAvailability::UpdateChunks`, all `both`;
  - changed: `deleteDocumentGeneratedChunks::DeleteChunks` → `compile`;
  - new: `service/document/document.go::compileStoreOf::engine.CompileStore::1` `view-injection`;
  - each `ChunkStoreExists` call of C7/C8: `compile` on the compile handle, `source` on `docEngine`. If two calls share
    one function and one store, they share one key (`::1`, `::2`); there is one row per key, whatever function holds it.

  Any other row change: stop.

## What to build

Exactly the table's C1-C10 with K1-K13, plus L1-L7. Re-read the table rows before each change. Shapes:

- **C1** `document.go`: `var compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }`,
  `func (s *DocumentService) compileStore() engine.DocEngine`, `sameEngine(a, b)` per K6 (`reflect.ValueOf(x).Comparable()`
  on both, else "same"), `documentRowStores(ctx, datasetID) ([]engine.DocEngine, error)` per K6 (nil `docEngine` →
  `nil, nil`; profile read only when the handles differ; router first).
- **C2-C5** as the table. The toggle error message shape is unchanged (the `3022` branch reads it).
- **C6** S and S2 loop the stores router-first. An S error on any store returns before `doc_deleted`.
- **C7/C8** one helper A (variant read → publish → compiled delete → generated delete) and one final step (final
  compiled delete), each called from both `clearParseResults` and `Reset`. `clearParseResults`: store set before
  bump 1 (only when `docEngine != nil`), per-handle gates (K2), and a non-fork dataset keeps today's sequence exactly.
  `Reset`: the L8 order (L6).
- **C9** `NewQdrantEngineForIntegrationFenced(endpoint, db, fence)`. `NewQdrantEngineForIntegration` calls it with
  nil, and the refusal rules for the endpoint stay as they are.
- **C10** rows per L7.

## Pins

Ids: the table's `P7.x` without the dot (`P7.2u` → `P72u`, `P7.10e` → `P710e`). New in this brief: P714c (L4), P715k (L1)
and P76r (L8).

| Id | Tier, file | Cells |
|---|---|---|
| P72u P74o P74p P74s P75o P76 P76b P78f P79u P710e P710p P711t P711 | unit `rc650_x7_test.go` | as the table, with its harness preconditions; P72u per L3; P75o per L8 |
| P76r | unit `rc650_x7_test.go` | L8 |
| P714c | unit `rc650_x7_test.go` | L4 |
| P71 P72 P72d P73 P74 P75 P77 P78 P710 | integration `rc650_x7_qdrant_integration_test.go` (`//go:build integration`) | as the table, through `NewQdrantEngineForIntegrationFenced` with an admitting fence; P77, P78, P710 count calls with `recRouter`/`recView` (L1) |
| P715k | integration, same file | L1 parity |
| P7.9 | cited | `TestForkPatchRenameOnQdrant`, unchanged |
| P7.12 | cited | `TestRC650X1P2_SiteInventory`, with the L7 rows |

Every X7 pin is RED on base because the code does not exist. Confirm RED by the build error in the step-4 log.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x7`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x7-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1 $S/rc650x7_anchors.txt` | no `DONE` line |
| 2 | Impact, in `$WT`: `codegraph callers` for `clearParseResults`, `deleteDocEngineData`, `sweepDocumentChunks`, `updateDocumentChunkAvailability`, `loadAvailabilityToggleChunkIDs`, `deleteDocumentRows`, `loadDocumentRowIDs`, `deleteDocumentGeneratedChunks`, `documentKnowledgeCompileTypes`, `Reset` | a caller the table's "Impact checked" does not list: report it in the fixed shape and stop |
| 3 | Read the table (`docs/develop/audits/rc650_x7_cell_table.md`, whole) and the anchored regions, one `Read` each: `document.go:30-80`, `document_parse.go:430-570`, `:1040-1150`, `document_crud.go:370-480`, `:620-690`, `wiki_refresh.go:30-270`, `knowledge_compile_status.go:30-100`, `fork_document_update.go:255-520`, `document_dataset_update.go:120-270`, `engine/compile_store.go`, `engine/qdrant_integration.go`, `forkrun/purge.go:40-90`, `:140-210`, `:470-490`, `rc649_cleanup_qdrant_integration_test.go:1-240`, `document_reparse_test.go:230-300`, `document_vision_status_test.go:1-120`, `fork_reset_test.go:120-140`, `:450-475` | none |
| 4 | Write both pin files. `bash $S/x7_gate.sh unit sd`: expect a STOP whose log shows a build error naming the missing symbols (RED). Copy the error line | the STOP is something else: fix the fixture (at most three cycles), then stop |
| 5 | Write C1-C10 | none |
| 6 | `bash $S/x7_gate.sh go`, then `bash $S/x7_gate.sh unit` (both keys) | any STOP: fix, rerun 6 |
| 7 | `bash $S/x7_gate.sh it` | STOP: fix, rerun 7 |
| 8 | One commit, staged by name (the allowlisted files): "fix(document): RC-650 X7 document-service passes on both stores (compile view and fork store)". The body names `compileStoreOf`, `documentRowStores`, the per-handle gates, the store order and the `Reset` passes. Trailers: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 9 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 10 | `bash $S/x7_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the pin, amend the commit, rerun 6-10. INVALID: fix the patch |
| 11 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step. After the third failure, stop and report that step in
the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate scripts. If a gate step itself
is wrong, as opposed to your change, report it and stop.

**Mutants** (id = file name; prefix `su` = `sd` unit, `si` = integration, `en` = engine unit; every listed cell must
fail).

| id | Mutation | Must fail |
|---|---|---|
| `si-variants-on-source` | variant read on `docEngine` | P71 |
| `si-compiled-delete-on-source` | `deleteDocumentCompiledChunks` passes `s.docEngine` (inside that function, so both of its calls move; at helper A's call alone the final delete would mask it, Terra r1 F5) | P71 |
| `su-no-compile-gate` | remove the `compileExists` gate | P72u |
| `su-source-delete-on-compile` | `deleteSourceChunks` passes `s.compileStore()` | P72u |
| `su-images-on-compile` | `deleteDocumentChunkImages` searches `s.compileStore()` | P72u |
| `su-sweep-source-only` | S without the compile store (S2 still loops both, so P73/P74's end state cannot catch it; Terra r1 F1) | P74p |
| `su-sweep-order-swapped` | compile store swept first | P74o |
| `su-publish-before-compile-sweep` | `doc_deleted` published before the compile sweep | P74p |
| `su-s2-source-only` | S2 sweeps `docEngine` only | P74s |
| `si-create-compile-store` | `deleteDocEngineData` creates the compile store before S (L2) | P72d |
| `si-reset-no-helper` | `Reset` without helper A | P75 |
| `su-bump2-before-purge` | `Reset`'s bump 2 before `Purge` | P75o |
| `su-helper-before-purge` | helper A before `Purge` (K5's original order) | P75o, P76r |
| `su-reset-continue-after-error` | `Reset` continues after a compiled-pass error | P76 |
| `su-reset-variants-once-per-patch` | the variants are read once per PATCH and reused by the second `Reset` | P76b |
| `si-generated-on-router` | the generated delete goes to the router only | P77 |
| `si-toggle-load-view-update-router` | toggle loads ids on the view and updates on the router | P78 |
| `su-revert-router-only` | the revert restores the router only | P78f |
| `su-rename-probe-on-compile` | `checkRename` asserts on `s.compileStore()` | P79u |
| `si-non-fork-both-stores` | a non-fork dataset gets both stores | P710 |
| `su-gate-source-only` | only the source passes are gated | P710e |
| `su-stores-by-profile-only` | store set by profile only (no handle check) | P710p |
| `su-toggle-swallow-profile-error` | the toggle ignores the profile error | P711t |
| `su-profile-read-after-bump` | the store set is read after bump 1 | P711 |
| `su-sameengine-plain-eq` | `sameEngine` is `a == b` | P714c |
| `si-recrouter-no-vision` | `recRouter` drops its `VisionStore` forward | P715k |
| `en-tsv-row` | delete the `compileStoreOf` row from `compile_sites.tsv` | X1P2 |
| `en-purger-on-view` | `forkrun.Purgers` uses `engine.CompileStore(engine.Get())` | X1P2 |

## Scope

The gate's allowlist: `internal/service/document/{document.go, knowledge_compile_status.go, wiki_refresh.go,
document_crud.go, document_parse.go, fork_document_update.go, rc650_x7_test.go (new),
rc650_x7_qdrant_integration_test.go (new)}`, `internal/engine/qdrant_integration.go`,
`internal/engine/testdata/compile_sites.tsv`. Nothing else. A needed change anywhere else is a design change: stop and
report it.

## Report

Fixed shape per failure (UNIT, VERDICT, REASON, EVIDENCE, SCOPE). Otherwise:
- the commit id;
- the gate's lines of steps 6, 7 and 10, verbatim;
- the RED line of step 4;
- the mutant table;
- the final `compile_sites.tsv` diff;
- "Brief challenges" (K11 first);
- the trial numbers you can see (tool calls, wall time, pins and cells, mutants, STOPs).

## Review record

Terra r1 (`rc650_x7_brief_review_terra_r1.md`; Codex gpt-6.1-terra, high, extended by the reviewer agent):
ACCEPT-WITH-EDITS. The lead verified and folded:
- F1: mutant moved to `su` on P74p.
- F2: L8. The lead verified `Guard.Purge` (`forkrun/purge.go:610-617`) and the refusal pin.
- F3: L1 parity with the real view.
- F4: P72u gets a storage fake.
- F5: placement of the mutant.
- F6: the gate's `mutants` step now runs a control first. Every listed cell must PASS on the clean HEAD in its tier,
  or the step stops.
- F7: KEEP counts non-comment lines only.

Recorded, not fixed:
- F8: the TSV check gates where rows are, not their exact list. The pin decides each row, the report carries the
  final diff, and the diff review reads it.
- F9: the sweep ignores curl failures. It can only leave lab collections behind and changes no verdict.

No second brief round: the verdict is ACCEPT-WITH-EDITS, and the round cap applies.

## Base dry run (lead)

`CHECK_NAMES=0 x7_gate.sh go|unit|it` on `2e9478af6f` (13zf):
- `go`: touched none.
- `unit-sd`: whole package `ok`, 10/10 cited pins PASS.
- `unit-en`: whole package `ok` (X1P1, X1P2 and X1P5 not checked by name at `CHECK_NAMES=0`).
- `it-sd`: whole package `ok` under tag `integration` on lab MySQL and qdrant-go, cited R1, R2, F1c and R8b **PASS by
  name**. There are 3 SKIPs, all pre-existing and outside X7: `TestIntegrationForkDocumentPatchGoldensWithTheRealValidator`,
  `TestIntegrationForkPatchWithTheRealValidator` and `TestIntegrationForkPatchRefusesAChunkMethodOutsideTheForkSet`.
  The first attempt failed F1c on a 24-character `U7IT_RUN` (MySQL Error 1406, see Fixtures); the gate now uses
  10 characters.

Even with `CHECK_NAMES=0`, the cited-pin check stays on.
