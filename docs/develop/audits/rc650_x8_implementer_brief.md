# RC-650 X8 implementer brief (lead, 2026-12-14, session 14b): drop a fork dataset's compile collection

X8 builds the X8 page of `rc650_fix_design_20261213.md` (`### X8. Dataset delete and admin user delete`, lines
583-621), on the X1 view (`internal/engine/compile_store.go`). Class: RC-650 is A. The work runs under the
scripted-steps workflow: run the fixed command list in order. Each gate command prints `ok` lines or one
`STOP step=<name>: <reason>` with a log path. Go back to reasoning only after a STOP, and then open only the log it
names.

**Challenge the brief.** If a hard fact below does not match the code, or a prescribed assertion would still let a
plausible wrong implementation pass, say so under "Brief challenges". Fix it if the fix stays inside SCOPE; otherwise
stop and report it. An empty section is a valid answer.

**Code lookup rules.** CodeGraph first (`codegraph explore/node/callers/impact` in the worktree, indexed), Serena
`find_referencing_symbols` for callbacks and method values, Grep/Read for literals.

## Hard facts (verified by the lead this session at spike `430f89b305`)

- **Worktree** `/home/jo/rf/ragflow_go-rc650x8`, branch `rc650/x8`, at `430f89b305`, CodeGraph-indexed. Not
  bind-mounted anywhere. **This unit ends at a commit on `rc650/x8`.** The lead merges and deploys.
- **The view** (`engine.CompileStore(e)`, `compile_store.go:19-27`): on the lab qdrant router it returns a view whose
  `DropChunkStore`, `ChunkStoreExists`, `DeleteChunks` address the dataset's own `chunks_` collection (the router's
  upstream `ChunkStore`) **whatever the dataset's profile**; for any other engine (and nil) it returns the engine
  itself. So on a fake engine in a unit test, `CompileStore(fake) == fake`: unit pins cannot tell the view from the
  router unless the call goes through a package seam (below).
- **Store semantics on a missing collection** (`qdrant/chunkstore.go:219-236`, `chunkstore_update.go:34-37`):
  `DropChunkStore` returns nil when the collection does not exist; `DeleteChunks` returns `0, nil`. So the view needs
  **no** existence gate before a drop or a delete.
- **Recreate refusal.** The view's create goes through the router's store, whose `AdmitCreate` is
  `forkQdrantRouter.admitCreate` (`fork_qdrant_router.go:64`, `:122-138`): it needs the knowledgebase row. Once the
  row is committed away, a **new** create is refused; until then an in-flight writer (the X5 compile, the dirty
  worker) can recreate it. That is why each delete drops once before the row transaction and once after the commit.
  Residual (Terra r1 F5, pre-existing for upstream datasets, not X8's to fix): admission is a row read with no lock
  held through the create request (`qdrant/chunkstore.go:154-163`), so a create whose admission read the row just
  before the commit and whose PUT lands after the post-commit drop leaves an orphan collection.
- **Dataset delete** (`service/dataset/crud.go`, `DatasetService.deleteDataset`):
  - `:682` `upstreamStore := forkProfile == nil && d.docEngine != nil && d.docEngine.GetType() == "qdrant"`;
    `:683-687` the pre-commit drop on `d.docEngine` (inventory C20, class `compile`); `:839-841` the post-commit call
    `d.dropUpstreamStoreAfterDelete(ctx, kb)`; `:869-885` that function, drop on `d.docEngine` (C21, `compile`).
  - For an **upstream-kind** dataset the router's drop and the view's drop reach the same collection: switching the
    handle to the view is behaviour-identical there.
  - For a **fork** dataset today neither drop runs; the fork rows leave the tenant collection by
    `deleteDatasetEngineData` (`:1256-1268`, C19, unchanged) and the purge.
  - **`:586` `if forkProfile == nil {`** guards the ingestion stop phase, not a store call (not in the X1 inventory).
    Unchanged; the gate keeps its body line.
  - **Obsolete pin X8 reverses** (Terra r1 F1): `TestDeleteDatasetKeepsForkDatasetsOffTheStoreDrop`
    (`crud_store_drop_test.go:135-158`) asserts no store drop for a fork dataset. Delete its "no drop" loop
    (`:142-146`, replaced by X8P87) and its F5b comment; keep its R7 half (every engine call before the profile row's
    delete) and rename the test for what it then pins.
  - A pre-commit drop error leaves the knowledgebase and document rows (the delete is retryable), but objects, tenant
    rows and the fork purge may already be gone (Terra r1 F6): say "rows stay", never "the dataset stays whole".
  - Existing pins that must stay green (dataset package, unit): `TestDeleteDatasetDropsTheUpstreamStoreAgainAfterTheCommit`
    (`crud_store_drop_test.go:178-202`, the recreate-between-drops cell for upstream datasets, built on
    `deleteWithStoreDrop` and `dropStore.afterDrop`), `TestDeleteDatasetPostCommitDropFailureIsLogged`.
    `datasetDeleteRowsSeam` (`crud.go`, called just before the row transaction) is the seam between the two drops.
- **Admin user delete** (`service/user_delete.go`), engine from `UserDeletionService.backends()` (`:189-200`;
  tests set `service.deleteEngine`):
  - `preStageExternal` `:245-249` (C22, `both`): on qdrant, per dataset of the user, `docEngine.DropChunkStore` on the
    router: a fork dataset's points leave the tenant collection, an upstream dataset's own collection goes.
  - `deleteExternalData` `:572-590` (C24 gate `ChunkStoreExists::2`, C25 `DeleteChunks::2`, both `both`): documents of
    datasets that **survive** the delete: a `{doc_id}` delete under the **router's** existence answer, which for a
    fork dataset is about the tenant collection.
  - `dropDatasetStoresAfterDelete` `:657-676` (C23, `router-on-purpose`): after the commit the profile rows are gone,
    so the router routes every dataset to the upstream store: this already drops a fork dataset's compile collection
    after the commit. **Unchanged.**
  - Existing pins that must stay green (service package, unit): `TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit`,
    `TestDeleteUserDropsBeforeTheProfileRowGoes`, `TestDeleteUserDropsOtherTenantDatasetsPerDataset`
    (`user_delete_router_order_test.go`). Their fake engines count drops (`:135` wants 2; `TestDeleteUserPostCommitDropFailureIsLogged`
    `:141-155` fails from the 2nd drop): an **added** view call on the same fake would break them (Terra r1 F2). Hence
    the `sameEngine` rule below.
  - **`sameEngine`** (X7, `internal/service/document/document.go:88-98`): two handles are one store when equal or
    not comparable. In production the view is a distinct handle from the router; with a fake engine
    `CompileStore(fake) == fake`.
- **Precedent for the seam** (X7): `internal/service/document/document.go:78-86`,
  `var compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }`, swapped by unit
  pins (`rc650_x7_test.go:244-246`). X8 adds the same package var in `service/dataset` and in `service`.
- **Inventory pin** `internal/engine/compile_sites_test.go` (X1P2) scans `service/dataset` and `service/user_delete.go`;
  rows live in `internal/engine/testdata/compile_sites.tsv`, key `<path>::<func>::<form>::<n>`, TAB, class. A new
  `engine.CompileStore` call is a `view-injection` row; a new verb call in a function adds an `::<n+1>` row. Update the
  rows of the two X8 files only (the gate refuses others).
- **Integration fixture precedent** (X7): `internal/service/document/rc650_x7_qdrant_integration_test.go:246-300`
  (`newX7IT`): SQLite fixture, `engine.NewQdrantEngineForIntegrationFenced(endpoint, dbFn, fence)` on
  `U7IT_QDRANT_URL`, tenant `u7it<U7IT_RUN>`, skip when both env vars are unset, refuse a run id not matching
  `^[a-z0-9]{8,24}$`, `t.Cleanup` drops the store. The gate's `it` tier runs through the mysql runner only for its
  network to qdrant-go; X8's integration pins may use SQLite as X7's do.
- **Gate** `$S/x8_gate.sh` (subcommands `go`, `unit [dd|sv|en]`, `it [di|vi]`, `mutants`). Read its header once.
  Lead dry run on base: see "Dry run".

## Prescribed change

1. **`crud.go`**
   - Add `var compileStoreOf = func(e engine.DocEngine) engine.DocEngine { return engine.CompileStore(e) }` with a
     one-line comment (the dataset delete's compile-store handle; unit pins swap it).
   - `:682`: replace `upstreamStore` by `compileStore := d.docEngine != nil && d.docEngine.GetType() == "qdrant"` (no
     profile term). The pre-commit drop calls `compileStoreOf(d.docEngine).DropChunkStore(...)`; its error is returned
     as now (the rows stay; the user's retry is the retry).
   - `:839-841`: `if compileStore { d.dropCompileStoreAfterDelete(ctx, kb) }`; rename the function, its drop on
     `compileStoreOf(d.docEngine)`.
   - Rewrite the two comments (`:677-681`, `:869-877`) for what is true now: on qdrant every dataset's compile store
     (its own `chunks_` collection) goes with it, for a fork dataset too; the tenant collection is never named by it;
     the post-commit drop undoes an in-flight recreate. No history wording.
2. **`user_delete.go`**
   - Add the same `compileStoreOf` var in package `service`, and a package-local `sameEngine` with X7's body and
     comment (no export across packages).
   - `preStageExternal`: inside the existing `GetType() == "qdrant"` block, after the router drop, when
     `view := compileStoreOf(docEngine)` is not `sameEngine(view, docEngine)`, drop
     `view.DropChunkStore(ctx, IndexName(dataset.TenantID), dataset.ID)` for every dataset; its error is returned
     (`remove dataset compile store %s: %w`), like the router drop's. Update the comment.
   - `deleteExternalData`, the surviving-dataset loop: on qdrant and when the view is not `sameEngine` with
     `docEngine`, the `{doc_id}` batches are also deleted on the view, **outside** the router's `exists` gate (the view
     needs none), before that gate. Non-qdrant engines: no change. An earlier error in this function returns before
     the loop (Terra r1 F8, accepted: the caller logs and the whole cleanup is replayable).
   - `dropDatasetStoresAfterDelete`: unchanged.
3. **TSV**: the rows of the two files as the scan reports them (`unit en` prints the mismatch); classes: the new
   `engine.CompileStore` calls `view-injection`; the verb calls on the view `compile`; the router calls keep theirs.
   The `::<n>` of a row follows source order within its function (Terra r1 F9): renumber the router rows if a view
   call precedes them, and keep each router row's class.
4. **Obsolete pin**: `crud_store_drop_test.go` as stated in the hard facts (F1).

## Cells (one pin per cell; test names `TestRC650<cell>_<Words>`)

| Cell | Tier, file | Input | Assert |
|---|---|---|---|
| X8P83 | unit dd `rc650_x8_test.go` | fork dataset and upstream dataset (subtests), qdrant-typed router double R and view double V (distinct, via `compileStoreOf`); V's pre-commit drop errors | delete returns an error wrapping V's; knowledgebase and document rows still there; R got no drop |
| X8P87 | unit dd | fork dataset, R and V as above, event log shared with the row delete (as `storeDropEngine`) | V drop, then the knowledgebase row delete, then V drop; **no** `DropChunkStore` on R |
| X8P89d | unit dd | engine type `elasticsearch` (fake), fork and upstream subtests | `compileStoreOf` never called (count = 0) and no `DropChunkStore` anywhere |
| X8P84u | unit sv `rc650_x8_test.go` | admin delete of a user owning one fork and one upstream dataset; R and V doubles on qdrant | pre-stage: per dataset, R drop then V drop, both before the profile rows go (as `TestDeleteUserDropsBeforeTheProfileRowGoes` observes) |
| X8P85u | unit sv | a document of the user in a surviving fork dataset; R answers `ChunkStoreExists` **false**, V holds rows | V gets the `{doc_id}` delete with exactly that document's id; R gets none |
| X8P89s | unit sv | same two shapes on an `elasticsearch` fake | no `compileStoreOf` call; existing calls unchanged |
| X8P84e | unit sv | as X8P84u; V's pre-stage drop errors | `DeleteUser` returns an error wrapping V's; the user's and the datasets' rows still there |
| X8P88s | unit sv | qdrant-typed fake whose `compileStoreOf` returns the same handle (the default on a fake) | pre-stage: exactly one drop per dataset; surviving document: exactly one `{doc_id}` delete per batch |
| X8P81 | it di `rc650_x8_qdrant_integration_test.go` | real router on qdrant-go; fork dataset (profile row) with a planted compile collection (via the view: create + one row) and one fork row in the tenant collection (through the router, fenced fixture) | after delete: compile collection absent (`view.ChunkStoreExists` false); the dataset's tenant rows gone; the tenant collection still exists |
| X8P81r | it di | as X8P81; between the drops (`datasetDeleteRowsSeam`) recreate the compile collection through the view and insert one row | after delete: compile collection absent |
| X8P82 | it di | fork dataset, no compile collection | delete returns nil; dataset rows gone |
| X8P86 | it di | upstream-kind dataset with its collection (control) | collection absent after delete |
| X8P84 | it vi `rc650_x8_qdrant_integration_test.go` | admin delete, user owns a fork dataset with a planted compile collection and one tenant row | compile collection absent; tenant rows of the dataset gone; tenant collection exists |
| X8P84r | it vi | as X8P84; `compileStoreOf` wraps the real view so that after **its** pre-stage drop the collection is recreated with one row (KB row still there) | compile collection absent after the call returns (C23's post-commit drop) |
| X8P85 | it vi | another user's fork dataset survives; the deleted user's document in it has one tenant row and one compile row; another document of the same dataset has one compile row | the deleted document's rows gone from both stores; the other document's compile row stays |

The integration pins name collections only under tenant `u7it<run>` and drop what they create in `t.Cleanup`.

## Fixed command list

`S=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212`, `WT=/home/jo/rf/ragflow_go-rc650x8`,
`EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc650x8-evidence`.

| # | Command / action | Guard (stop when) |
|---|---|---|
| 1 | `bash $S/wt_setup.sh $WT spike/go-qdrant-rc1` | no `DONE` line |
| 2 | Write the unit pins (X8P83 X8P87 X8P89d X8P84u X8P84e X8P85u X8P88s X8P89s) and the `compileStoreOf` vars only. `bash $S/x8_gate.sh unit dd` and `unit sv`: expect STOP with X8P83, X8P87, X8P84u, X8P84e, X8P85u failing (RED). Copy the FAIL lines | a new pin other than X8P89d/X8P89s/X8P88s passes on base, or an existing test fails: fix the pin (at most three cycles), then stop |
| 3 | The production change (1, 2) | none |
| 4 | TSV rows (3). `bash $S/x8_gate.sh unit` (all three) | STOP: fix, rerun 4 |
| 5 | Integration pins. `bash $S/x8_gate.sh it` | STOP: fix, rerun 5. A SKIP of an X8 cell is a STOP (env not reaching the test) |
| 6 | `bash $S/x8_gate.sh go` | STOP: fix, rerun 6 |
| 7 | Commit, staged by name: "fix(service): RC-650 X8 drop a fork dataset's compile store on dataset and user delete"; body: the compile store is per dataset for every kind, dropped before the row transaction and after the commit; a surviving dataset's deleted documents leave both stores; trailers `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3` | `git status --porcelain --untracked-files=no` not empty |
| 8 | Write the mutants below as patches: edit, `git -C $WT diff > $EV/mutants/<id>.patch`, `git -C $WT checkout -- .` | none |
| 9 | `bash $S/x8_gate.sh mutants` | SURVIVED or PARTIAL: strengthen the pin, amend, rerun 4-9. INVALID: fix the patch |
| 10 | Report | none |

**Stop rule.** At most three fix-and-rerun cycles on one step; then stop and report in the fixed shape: UNIT,
VERDICT, REASON, EVIDENCE (log lines), SCOPE. Never edit the gate script. Never merge or push. Never touch the main
checkout, production containers or `localhost:6333`.

**Mutants** (ids are the gate's `MUT_CELLS`; each must make every listed cell fail).

| id | Mutation |
|---|---|
| `dd-guard-kept` | `compileStore` keeps the `forkProfile == nil &&` term |
| `dd-precommit-on-router` | the pre-commit drop on `d.docEngine` instead of `compileStoreOf(d.docEngine)` |
| `dd-swallow-precommit-error` | the pre-commit drop's error is logged, not returned |
| `dd-view-on-non-qdrant` | `compileStore` without the `GetType() == "qdrant"` term |
| `di-guard-kept` | as `dd-guard-kept` (integration cell) |
| `di-no-postcommit-drop` | the post-commit `dropCompileStoreAfterDelete` call removed |
| `sv-no-view-prestage` | the pre-stage view drop removed |
| `sv-view-doc-delete-under-router-gate` | the view's `{doc_id}` delete moved inside the router's `if exists` |
| `sv-view-on-non-qdrant` | the view's `{doc_id}` delete without the qdrant condition |
| `vi-no-view-doc-delete` | the view's `{doc_id}` delete removed |
| `vi-no-postcommit-drop` | `dropDatasetStoresAfterDelete`'s call in `CleanupUserExternal` removed |
| `sv-swallow-prestage-view-error` | the pre-stage view drop's error is logged, not returned |
| `sv-no-sameengine` | both new user-delete calls without the `sameEngine` check |
| `en-tsv-row` | the class of one new `engine.CompileStore` row changed from `view-injection` to `compile` (X1P2's CLASS-MISMATCH check; a `compile`↔`both` change is not detected by X1P2, Terra r1 F3) |

## Scope

`internal/service/dataset/crud.go`, `internal/service/user_delete.go`, `internal/engine/testdata/compile_sites.tsv`,
`internal/service/dataset/crud_store_drop_test.go` (F1 only), and the four new test files named in the gate's
allowlist. Brief reviewed: `rc650_x8_brief_review_terra_r1.md` (Terra r1, F1-F10 folded). A needed change anywhere else: stop and report it.

## Report

Fixed shape per failure. Otherwise: commit id; the RED lines of step 2; the gate's `ok` lines of steps 4, 5, 6 and 9
verbatim; the mutant table; "Brief challenges"; trial numbers (tool calls, wall time, pins and cells, mutants, STOPs).

## Dry run

Lead dry run on base `430f89b305`, 2026-12-14, `CHECK_NAMES=0`, exit 0: `go` ok (touched none); `unit` dd ok
(cited 2 PASS), sv ok (cited 3 PASS), en ok; `it` di whole package ok (9 SKIP, pre-existing), vi whole package ok
(11 SKIP, pre-existing: the user-delete MySQL pins skip under the runner's one-database grant). Logs under `$EV/`.
An X8 integration cell that SKIPs is a STOP: the env reached the package (the runner sets `U7IT_QDRANT_URL` and
`U7IT_RUN`).
