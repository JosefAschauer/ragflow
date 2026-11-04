# Handover R57: D15 (upstream v1.0.0-rc3) from step 3 (written 2026-11-03)

Read first: `handover_r56_d15_after_merge.md` (state, decisions 1-8, commands; still valid), then the plan
`d15_rc3_plan.md` (r2 + §12) and the merge log `d15_rc3_merge_log.md` in the worktree. Same rules as R56.

## State

- Worktree `/home/jo/rf/ragflow_go-rc3`, branch `lab/d15-rc3`, tip `46093a3ee`. Nothing merged into
  `spike/go-qdrant-rc1`, nothing deployed, and the lab runs rc2.
- R56 steps 1 and 2 are DONE:
  - Step 1 (`a00936514` worktree, `670817a82` main checkout). Hunt item 4 is closed: the lab's only `connector2kb`
    creator (`internal/dao/connector.go:144`) enforces connector tenant = dataset tenant. The check found that the
    fork's `link_connectors` has no ownership check: register RC-84 (lab already enforces it). Item 8 is RC-85. Item
    5 and the empty-`doc_ids` metadata summary are under "Checked and not registered". Lab `ingestion_task` has 0
    duplicates and the unique index already exists, so `repairDuplicateIngestionTasks` is a no-op there.
  - Step 2 (`82c46348f`, `46093a3ee`). §8.4 lock order held by reading.
    `TestUploadRacingDatasetDeleteDoesNotDeadlockOnMySQL` passes on a throwaway MySQL after a fixture fix: the
    owner `user_tenant` row was stale since the permission layer, so the bug predates rc3. Its mutant dies with
    InnoDB 1213. §7a smoke: det+rec inference runs on patch2. The lab's rc2 ORT archive was always the full build
    (no `variant: minimal`), so the lab never lacked Clip@13 and plan §1's sentence on it is wrong. Fix that
    sentence in L38.
- Throwaway MySQL recipe (used in step 2; nothing left running): `docker network create --internal <net>`; mysql at
  the lab image digest (`docker inspect -f '{{.Config.Image}}' ragflow-go-stack-mysql-go-1`) with
  `--network-alias mysql-it`, no ports; a scratch copy of `docker/go-lab-test.sh` with `--network none` replaced by
  that network and `build.sh --test` replaced by `--test-integration`;
  `BUILDER_EXTRA='-e FORKQUERY_TEST_MYSQL_DSN=root:<pw>@tcp(mysql-it:3306)/'`. `internal/deepdoc/native` always
  fails offline under `--test-integration` (testdata fetch); that failure is unrelated.

## Next, in order

1. (R56 step 3) §12.2 apply-parser-config support slice: enumeration, then design, then codex `TIER: complex`, then
   implement, then review. The temporary refusal (`document_apply_parser_config.go`, pin
   `TestApplyDatasetParserConfigRefusesForkDatasets`) is removed by the slice. Never deploy without it.
2. (R56 step 4) §8.6 migrate dry run on a copy of the lab DB (the recipe above, plus the copy) and §8.7 answer
   worker on the migrated copy. `TestConcurrentMigratesRunOneAfterTheOtherOnMySQL`,
   `TestMigrateStopsWhenItsLockSessionDies` and `internal/forkquery/route/store_mysql_integration_test.go` use the
   same DSN. If one touches a dataset permission path, expect the same stale-fixture class (no active owner
   `user_tenant` row) and budget a fixture fix.
3. (R56 step 5) §8.9 codex `TIER: complex` review, cap 2. The brief must cover the whole branch, not the merge
   commit alone: `7030143dd..lab/d15-rc3` and `03c124615..lab/d15-rc3`. Post-merge commits change code too:
   `82c46348f` is a test fixture, and step 1 of this list adds the slice. Then ASK the operator for the deploy
   window (§9).
4. (R56 step 6) Records: ledger checkpoint, L38 (also the §7a correction above), memory `project_rebase_history`,
   register sweep.
