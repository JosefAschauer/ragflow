# Handover R73: D16 (upstream v1.0.0) merged in the worktree; deploy after P5 (written 2026-11-08)

Read first: `d16_v100_plan.md` (§9 deploy, §10 decisions), `d16_v100_merge_log.md`, L41 in `go_lab_rebase_prompt.md`.

## State

- Worktree `/home/jo/rf/ragflow_go-v100`, branch `lab/d16-v100`: merge `eb7b95f5f` + `12650bad8` (R1 fix, L41, evidence).
  Nothing merged into `spike/go-qdrant-rc1`, nothing deployed; the lab runs rc3 (`4a3e80608`) and P5 run 2 owns the
  ingestor.
- Binary: `/home/jo/rf/ragflow-go-lab/build-v100/bin/ragflow_server`, built from `12650bad8`
  (sha256 `bcd086eb5a614e061ca9c15695d975dd9fcb19c9d14dee1396ee40f7781b6f6f`), LLD 20, mode help checked.
- Verified: native unit tier (155 packages + two adapted upstream tests), tagged tiers typecheck (upstream e2e break
  excepted), web tsc/lint/jest (no new failures vs both sides), astra diff pass SHIP, silent-blend hunt, invariant
  check (R1 fixed), migrate dry run on a lab DB copy (exit 0 twice, fork tables identical, 5 MySQL pins).
- Not run yet: the sidecar answer worker + `LabTenantDefaultsTests` on a migrated copy (plan §7; v1.0.0 changes nothing
  under `vision_sidecar/` and no column the sidecar selects), the sidecar host/lab suites and `vendor_tool.py verify`,
  the wiring suite (both halves). Run them before or in the deploy window.

## Deploy (operator window, after P5's parse drains or the stop rule)

1. Stop admission; wait for no ingestion RUNNING; stop api, ingestor, admin, syncer, every sidecar worker.
2. Back up the binary, the live `conf/` (main checkout, bind-mounted) and the lab DB.
3. Merge `lab/d16-v100` into `spike/go-qdrant-rc1` in the main checkout (brings v1.0.0's `conf/` changes: new model
   JSONs, `system_settings.json`; conf and binary change together). Check `git diff` of
   `docs/develop/production_bug_register.md` first (RC-126 was added there directly; another session edits it).
4. Install the binary; one `--migrate` with the app stopped. Then check: marker `v1.0.0.1`; all 15 names of
   `conf/system_settings.json` present (the seeder only warns on a missing file); `SELECT COUNT(*) FROM connector
   WHERE user_id = ''` = 0.
5. Start api/ingestor/admin/syncer and the workers together. Smoke: one retrieval per test dataset, a fork chat turn,
   token count non-zero, upload of a name over 255 bytes refused on a fork dataset, `cancel_all` on a fork dataset
   (stops like the per-document stop), log scan `byte drift|traceback|panic` (10 min).
6. Rollback = DB restore + old binary + old `conf/` (an rc3 binary does not know marker `v1.0.0.1`).
7. Record: ledger checkpoint (`go_migration_execution.md`), memory `project_rebase_history`.

## Open follow-ups (not part of the merge)

- RC-126: dataset rename orphans the `.knowledgebase` folder (fork and lab `UpdateForkDataset`).
- OBS-1: `SuccessNoMessage` writes `data:null` for nil data (fork omits the key); no known nil-data success caller.
- File-manager upload names take 255 characters (fork has no byte check there either; the sidecar refuses > 255 bytes).
- `build.sh:28-31` upstream comment claims enterprise sources in this tree (inherited).
