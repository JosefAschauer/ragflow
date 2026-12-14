# RC-650 X8 brief review, round 1

- Reviewer model: codex gpt-6.1-terra, effort high (profile: default, codex-cli 0.177.4, exit 0). Codex's nine
  findings were each re-checked against the worktree source by the reviewing agent; the agent's own checks are
  merged in. Severities below are the verified ones (some Codex severities lowered, one Codex finding rejected).
- Scope: `docs/develop/audits/rc650_x8_implementer_brief.md` and
  `docs/develop/audits/scripted_steps_20261212/x8_gate.sh`; design `rc650_fix_design_20261213.md:583-621`.
- Base: worktree `/home/jo/rf/ragflow_go-rc650x8`, branch `rc650/x8` at `430f89b305`. Gate not run.

## Impact checked

CodeGraph CLI in `/home/jo/rf/ragflow_go-rc650x8` (`codegraph callers`), Read/grep for literals and test bodies.

- `DatasetService.deleteDataset` (`crud.go:574`): 24 callers, all tests in `service/dataset` (incl. `deleteWithStoreDrop`
  `crud_store_drop_test.go:113`, vision-delete tests, fork-task tests) plus the service's batch delete path.
- `dropUpstreamStoreAfterDelete` (`crud.go:878`): one caller, `deleteDataset:840`.
- `userDeletionData.preStage` (`:209`) <- `DeleteTx` (`:163`); `preStageExternal` (`:229`) <- `preStage` (`:221`).
- `deleteExternalData` (`:439`) <- `CleanupUserExternal` (`:270`) and three toctou tests (non-qdrant `deletionEngine`).
- `dropDatasetStoresAfterDelete` (`:667`) <- `CleanupUserExternal` (`:276`); `CleanupUserExternal` <- `DeleteUser`
  (service) and `admin/service.go:334`, plus six tests.
- `engine.CompileStore` (`compile_store.go:19`): router -> view, view -> itself, anything else (and nil) -> as is.
- Other `DropChunkStore` writers outside the engine: `tenant.go:255` (`TenantService.DeleteChunkStore`, the
  `DELETE /chunk-store` dev route, KB row kept: not a dataset delete), skill/memory stores: not dataset compile stores.
- Existing tests reached by the change on qdrant-typed fakes (where `CompileStore(fake) == fake`): `crud_store_drop_test.go`
  (storeDropEngine), `crud_vision_delete_test.go` (visionDatasetEngine, drop returns nil: unaffected),
  `fork_rename_folder_mysql_integration_test.go` (qdrantTypedDocEngine, drop nil: unaffected),
  `user_delete_router_order_test.go` (recreatingEngine, profileSeeingEngine, qdrantDeletionEngine),
  `user_delete_fork_test.go`, `user_delete_vg_test.go` (Contains-style or no drop assertions: unaffected).

## Findings

### F1. High - dataset: an existing pin asserts the behaviour X8 reverses, and its file is outside ALLOW
- UNIT: brief hard facts (dataset delete) + gate `ALLOW` (`x8_gate.sh:35-39`).
- VERDICT: FAIL (step 4 `unit dd` STOPs; any fix STOPs step 6 `go` on scope).
- REASON: `TestDeleteDatasetKeepsForkDatasetsOffTheStoreDrop` (F5b) requires that a fork dataset's delete on a
  qdrant-typed engine records no `DropChunkStore ragflow_tenant-1 kb-1`. After the prescribed change the guard has no
  profile term and the drop goes to `compileStoreOf(d.docEngine)`, which on the fake is the fake itself, so the event
  appears (pre-commit and post-commit). The brief never names this test; the gate refuses edits to its file.
- EVIDENCE: `internal/service/dataset/crud_store_drop_test.go:135-158` (`:142-145` the fatal check);
  `compile_store.go:19-27` (fake returned as is); `x8_gate.sh:35-39` (file not allowed), `:135` (scope stop).
- SCOPE: brief + gate: add `internal/service/dataset/crud_store_drop_test.go` to ALLOW and prescribe the edit: delete
  F5b's "no drop" half as obsolete (its X8 replacement is X8P87) and keep its R7 half (DeleteChunks and WipeVisualGraph
  before the profile-row delete), or fold that R7 check into X8P87.

### F2. High - service: the added pre-stage drop on the same fake breaks a cited pin and one more existing test
- UNIT: brief hard facts (admin user delete, "pins that must stay green") + prescribed change 2 + gate `CITED[sv]`.
- VERDICT: FAIL (step 4 `unit sv` STOPs on a cited pin; file outside ALLOW).
- REASON: on `recreatingEngine`, `compileStoreOf(docEngine)` is the same `*recreatingEngine`, so the pre-stage now
  drops `own-kb` twice and the post-commit drop makes three.
  `TestDeleteUserDropsUpstreamStoresAgainAfterTheCommit` asserts exactly 2 drops (cited, must stay green).
  `TestDeleteUserPostCommitDropFailureIsLogged` uses `failFrom: 2`: the second drop is now the pre-stage view drop,
  which fails, `preStageExternal` returns the error and `DeleteUser` fails instead of standing.
- EVIDENCE: `internal/service/user_delete_router_order_test.go:96-106` (counter, failFrom), `:135` (`drops != 2`),
  `:141-155` (failFrom 2, expects success); `user_delete.go:245-249` (pre-stage block); `x8_gate.sh:55-56` (cited).
- SCOPE: brief only (no gate change needed if the first option is taken): prescribe X7's `sameEngine` dedupe
  (`internal/service/document/document.go:93-98`) for the two new user-delete calls: run the view drop and the view
  `{doc_id}` delete only when `!sameEngine(compileStoreOf(docEngine), docEngine)`. Unit doubles R and V stay distinct, so
  X8P84u/X8P85u still bite; existing fakes see no extra call; add a mutant for the dedupe (e.g. plain `==`, as X7's
  `su-sameengine-plain-eq`). Alternative: add `user_delete_router_order_test.go` to ALLOW and re-pin the counts.
  The dataset side needs no dedupe (its drop is replaced, not added), but F1 still applies.

### F3. Medium - `en-tsv-row` mutant can survive: X1P2 does not check ordinary verb classes
- UNIT: brief mutant table (`en-tsv-row`) + gate `MUT_CELLS[en-tsv-row]="X1P2"`.
- VERDICT: FAIL (step 9 may STOP wrongly with SURVIVED).
- REASON: X1P2 checks the key set, class validity, and the `engine.CompileStore` <-> `view-injection` pairing only.
  Changing e.g. the new view `DropChunkStore::2` row of `preStageExternal` from `compile` to `both` passes X1P2.
- EVIDENCE: `internal/engine/compile_sites_test.go:315-331`.
- SCOPE: brief only: name the row and the change, e.g. the `service/dataset/crud.go::compileStoreOf::engine.CompileStore::1`
  row from `view-injection` to `compile` (killed by CLASS-MISMATCH).

### F4. Medium - no cell or mutant pins the user-delete pre-stage view drop's error path
- UNIT: brief cell table + mutant table.
- VERDICT: GAP.
- REASON: the brief prescribes "same error shape (`remove dataset compile store %s: %w`)" (returned, user kept), but
  no cell makes V's pre-stage drop fail. A plausible wrong implementation that logs and continues passes X8P84u,
  X8P84, X8P84r (C23 drops the collection after the commit anyway).
- EVIDENCE: brief lines 89-91 (prescription), 106-114 (cells); `user_delete.go:241-249` (router drop's returned error).
- SCOPE: brief + gate: add a unit sv cell (V's pre-stage drop errors -> `DeleteUser` returns an error wrapping it, the
  user and knowledgebase rows remain) and a mutant `sv-swallow-prestage-view-error` in `MUT_CELLS`.

### F5. Medium (SUSPECTED, pre-existing class) - "nothing recreates the compile collection" after the commit is overstated
- UNIT: brief hard fact "Recreate refusal" (lines 28-31) and comment rewrite (line 84-86).
- VERDICT: SUSPECTED.
- REASON: admission is a row read with no lock held across the create: `ChunkStore` calls `s.admit` and then issues the
  `PUT`; a writer admitted while the row exists can create after the commit and after the post-commit drop. The same
  window already exists for upstream-kind datasets today; X8 extends it to fork compile collections. Whether a fence
  (run lease, compile lease) excludes every compile writer during the delete was not established.
- EVIDENCE: `internal/engine/qdrant/chunkstore.go:154-163` (admit, then PUT); `fork_qdrant_router.go:126-138`
  (row lookup only).
- SCOPE: no X8 code change; weaken the brief's and the comments' wording ("narrows", not "nothing recreates") and
  register the residual if the lead confirms no fence covers it.

### F6. Low - pre-commit drop failure does not leave "the dataset whole" (now reachable for fork datasets)
- UNIT: brief prescribed change 1 (line 80-81, "the dataset stays whole") and X8P83.
- VERDICT: wording.
- REASON: before the pre-commit drop the delete has already purged fork documents, removed objects and the bucket,
  deleted the tenant rows and wiped visual-graph rows; only the DB rows remain. A retry is idempotent, and X8P83's
  row-only assertion is correct; the claim (also in the existing `:677-681` comment) is not.
- EVIDENCE: `crud.go:611-672` (purge, objects, bucket, `deleteDatasetEngineData`, legacy vision, VG wipe) before
  `:682-687`.
- SCOPE: brief + the comment rewrite: say "the rows stay and the delete can be retried".

### F7. Low - gate ignores the runner's exit status
- UNIT: `x8_gate.sh` `unit_run`/`it_run` (`:115-122`) and their callers (`:157`, `:168`, `:184`, `:196`).
- VERDICT: may pass wrongly (environmental only).
- REASON: the verdict is read from the log only. The mysql runner exits 3 when it fails to drop its throwaway DB/user
  after a passing test run; the gate still prints `ok`.
- EVIDENCE: `docker/go-lab-mysql-it.sh:35-45` (cleanup failure -> rc 3); gate does not test `$?` of `it_run`.
- SCOPE: gate (lead): fail the step on a non-zero runner exit, or report it. Shared with `x7_gate.sh`.

### F8. Low - surviving-dataset view delete is skipped after an earlier error in `deleteExternalData`
- UNIT: prescribed change 2 (`deleteExternalData`).
- VERDICT: residual (pre-existing pattern).
- REASON: post-commit cleanup returns at the first error (storage remove, router existence check, router delete), so a
  later view `{doc_id}` delete does not run; the result is a warning and nothing replays it. Same class as the
  router rows today.
- EVIDENCE: `user_delete.go:485-487` (storage remove returns), `:577-590` (router exists/delete return).
- SCOPE: brief: place the view delete before the router's existence check inside the loop (narrows the window), or
  record the residual.

### F9. Low - TSV numbering depends on where the view `DeleteChunks` lands
- UNIT: brief prescribed change 3 + hard fact line 63-64 ("adds an `::<n+1>` row").
- VERDICT: wording.
- REASON: keys count per function and form in source order; a view `DeleteChunks` placed before the router's
  `DeleteChunks::2` takes `::2` and moves the router call to `::3`. X1P2 cannot tell which one is `compile`.
- EVIDENCE: `compile_sites_test.go:160-166`; TSV `:170-172`.
- SCOPE: brief: classify by source position (router call `both`, view call `compile`), not by "n+1".

### F10. Low - brief line cite drift
- UNIT: brief hard facts.
- VERDICT: stale cite.
- EVIDENCE: `preStageExternal` qdrant block is `user_delete.go:245-249` (comment `:241-244`), brief says `:243-250`.
  All other cited lines checked and true: `crud.go:586, 677-687, 698, 839-841, 869-885, 1256-1268`;
  `user_delete.go:189-200, 574-590, 657-676`; `chunkstore.go:219-236`; `chunkstore_update.go:34-37`;
  `fork_qdrant_router.go:64, 122-138`; `document.go:78-86`; `rc650_x7_test.go:244-246`;
  `rc650_x7_qdrant_integration_test.go:246-300`; TSV classes C19-C25.
- SCOPE: brief.

## Rejected Codex finding
- Codex 6 (fork dataset delete leaves tenant rows whose `doc_id` names no document row): `deleteDatasetEngineData`
  is C19, explicitly unchanged by X8 and not a compile-store path; it is a pre-existing behaviour outside the X8
  question. Not an X8 defect; candidate for the register only if the lead wants it traced.
- Codex 2 (duplicate drop/delete on the same collection for upstream datasets) folded into F2 and lowered: in
  production the qdrant engine is always the router (`newQdrantEngine`, `fork_qdrant_router.go:61-66`), the second drop
  on an absent collection is a no-op (`chunkstore.go:219-226`); only an extra request's transient failure is new.

## Q4 gate mechanics checked clean
- `cells_re`/name greps: the `_` after the cell id separates X8P84 / X8P84u / X8P84r; `^--- FAIL: TestRC650[A-Za-z0-9]*_`
  extracts the cell correctly; subtest FAIL/SKIP lines are caught by the unanchored greps.
- `pkg_block`: `ok`/`FAIL` summary lines carry the package in `$2`; one package per run.
- TSV filter (`:143`): only `service/dataset/crud.go::` and `service/user_delete.go::` rows may change; the rename of
  `dropUpstreamStoreAfterDelete` stays inside it.
- KEEP: each of the three lines counts 1 on base (run); the view line `compileStoreOf(docEngine).DropChunkStore(...)`
  does not contain the router literal. KEEP checks text, not reachability (behaviour cells cover the two drops).
- `go_mounts` paths are git-ignored (`.gitignore:55,179,245`), so they do not trip the scope step.
- it-tier env: `U7IT_QDRANT_URL`, `U7IT_RUN` (10 chars, matches `^[a-z0-9]{8,24}$`); no other integration test in the
  two packages reads qdrant conformance env.
- Mutant control: one control run per tier, cells PASS on HEAD required, restore by checkout + clean.

## Cells and mutants traced (Q3)
- Each listed mutant fails its listed cell on the brief's fixture as described, except `en-tsv-row` (F3).
- X8P84 (it) passes without the pre-stage view drop (C23 covers it); only X8P84u catches that: acceptable as listed.
- Optional: add `dd-postcommit-on-router` (post-commit drop on `d.docEngine`) for X8P87.

## Verdict
DO NOT SHIP as written: F1 and F2 make step 4 unpassable inside the allowlist. After F1-F4 are folded in
(F5-F10 wording or recorded), SHIP WITH FIXES.
