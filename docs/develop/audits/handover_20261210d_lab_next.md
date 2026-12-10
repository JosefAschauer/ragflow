# Handover 2026-12-10d (lab session): lab migrated and running the merged build; U13 smokes F7-F16 remain

Supersedes 10c. This file stands alone.
- **PLAN dir:** `docs/develop/audits/wp17_merge_plan_v110_20261207`. The U13 record is `inputs/u13/checklist.md`; tick
  rows there, each with its evidence.
- **wp17 worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, tip `ffdf1d59b`.
  - **FROZEN:** no commit, checkout or reset. Its `conf/` is live-mounted into the lab app.
- **Main checkout:** `spike/go-qdrant-rc1`. Its tip is the commit that holds this handover.

## Done this session
- **U10 gate:** the operator chose to merge with amendment §11's gaps (`42b6552da5`). F4 is binding on the next unit
  that touches `connectionClass`.
- **U13a:** built `607ad247…` (`build-wp17/bin-u13`), LLD 20.1.8, help OK for every mode.
- **Preflight A1-A8:** RC-617 stays C, because the DB was unversioned. Every count is the same as at U1, and there are
  0 dataset-product points.
- **The conf gap:** the app mounts `conf/` from the main checkout, which stays pre-merge until U15. Fixed by a §6
  amendment: steps 6-7 and every app compose call run from the wp17 compose file plus `inputs/u13/compose.u13-conf.yml`.
  - Records: `conf_readers.md`. Sol r1 APPROVE WITH CHANGES (`review_u13conf_sol_r1.md`); F1-F3 applied, no round 2.
- **Dry run:** in a throwaway MySQL. Green and idempotent.
- **Operator OK** for §6.5, 2026-12-10.
- **Deploy:**
  - Dump `backups/ragflow_go-pre-u13-20261210T121432Z.sql`; old binary in `backups/ragflow_server.pre-u13-20261210T121439Z` (`52c0f452…`).
  - Real `--migrate`: EXIT 0, `database_version` 0 and 1.
  - Recreate: sha256 `607ad247…` in all three containers, 0 restarts, wp17 conf mounted.
  - Retrieval smoke 3/3; log scan clean. Records `ae4b627f34`.

## Next, in order (checklist F7-F16, then U15)
1. **F7:** the admin Service Status page shows api and ingestor.
2. **F8:** the `f1-c` agent-tool smoke.
3. **F9:** the R43 Save-path proof.
4. **F10:** the U12 upstream-kind smoke.
5. **F11:** `docker/go-lab-qdrant-it.sh`. Read its target first; it must not reach `localhost:6333`.
6. **F12:** the RC-619 smoke (a), (b), (c), in a throwaway fork dataset.
7. **F13:** C47. Edit `vision_sidecar/test_canonical_answer.py:395` only after checking that no ingestion is RUNNING.
   Note that this edit is to the main checkout, which is mounted.
8. **F14:** L68 `pipeline_replay.mjs`.
9. **F15:** the R32 web red-set gate on the deploy tree.
10. **F16:** update memory `feedback_rc3_server_start_does_not_migrate.md`.
11. **Re-scan** the logs after the smokes.
12. **Then U15,** using the amendment's U15 bullet:
    - merge back;
    - `diff -r` the two `conf/` directories;
    - recreate on the main compose file without the override;
    - re-check the mounts, one retrieval smoke and the log scan;
    - then remove the wp17 worktree.

## Carried (binding)
- **Until U15 or a rollback:**
  - Every `ragflow-go-app` compose call uses the wp17 compose file plus the override.
  - No `q1e_lab_window` and no image-cloud overlay.
  - **Rollback:** `DROP DATABASE`, `CREATE DATABASE`, load the dump, re-run A1, then the old binary on the main compose
    file.
- **Next free register number: RC-625.**
- **Unrelated findings to schedule:** the `chunk.go:2711-2712` comment, and the `canonical_index.py:928` cite.
  - Pre-existing (sol r1 Q4): the merged canvas-template seeder runs only in the baseline, so templates added later
    are never seeded.
- **`AGENTS.md` in the main checkout:** modified and not ours. Leave it unstaged.
- **md5 of `.serena/project.yml`:** main `26876eb1f0c84ef9a0595b7e492d5eee`; wp17 `d6814b433ff906ebda80e2aa1a5791a7`.
- **Before trusting new commits:** `git var GIT_AUTHOR_IDENT` must be Josh66, and `core.worktree` must be unset.
- **Reviewers:** Codex sol. Neon is out until about 2026-12-12 23:00Z.
- **Process notes:**
  - I made several record edits with Python replace scripts instead of Edit. Each asserted that its match was unique.
  - The diff check before committing was a separate command each time, except for the first decision commit.
  - The explorer agent could write only to the scratchpad. Its report was copied into `inputs/u13`.
- **Worktree `ragflow_go-u14t`:** may be removed.
