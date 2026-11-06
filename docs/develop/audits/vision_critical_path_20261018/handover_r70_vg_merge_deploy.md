# Handover R70: the VG slice is implemented and reviewed; next is merge and deploy, flag off (written 2026-11-06)

Supersedes R69. R67's "Hard facts" and "Recorded gaps" still apply.

## State
- **Branch:** `feat/vg-followup` in `/home/jo/rf/ragflow_go-vg`, 42 commits on c7303d015, HEAD 7499fb8ed. Not pushed or
  merged. `git merge-tree` against `spike/go-qdrant-rc1` is clean (rc 0, no conflicts).
- **Units:** U1-U15 are all done. Commits by unit are in the worktree's `vg_unit_plan.md` notes, which also hold the
  as-built facts every later step relies on. Plan decisions D-a to D-g are in the same file.
- **Verification (main agent, this session):**
  - `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc3 bash docker/go-lab-test.sh ./internal/...`: 148 packages ok,
    after the review fixes too. Plain `build.sh` fails on this host for missing native libraries.
  - The binary, built into a scratch bin (not `build-rc3/bin`), is linked by LLD 20.1.8, and help works for api,
    admin, ingestor and syncer (exit 1 with usage, by design).
  - Sidecar: host pytest on the named files, pyright clean (with `.runtime` linked), `vendor_tool.py verify`, and
    lab-image unittests for admit, plan and canonical (109 OK) and vg (30 OK).
- **Reviews (sol):**
  - Plan: r1 and r2, at the cap.
  - Diff: r1 (A purge and ledger, B build path) gave SHIP WITH FIXES. Five fixes are in, one of them High: B-F1, an
    empty token that blocked every TCM build.
  - Diff r2 (final) gave SHIP WITH RECORDED GAPS. The gaps are listed under "Diff review" in `vg_unit_plan.md`.
- **Real-data checks, read-only on lab:**
  - All 314,126 TCM `vg1` rows match the point goldens exactly.
  - TCM's vision points are in the per-KB collection.
  - TCM has `visual_graph_harvest` unset, `align_k` 8 and `text_vision_budget` 2000.
- **Register:** RC-118 (fork nav removal skipped in a purge) and the Docling basename-collision candidate are added;
  RC-116 and RC-117 already existed.

## Done after the handover was written (2026-11-06)
- **Operator:** merge and deploy with the flag off; drop `visual_graph_neighbor_k` from the marker key set. That key
  is retrieval-only; the build computes neighbour edges from `knn_k`, `adjacency_radius`, `text_k` and the rest.
  Commit `e2c37eddd`, pinned against the vendored build code.
- **Merged** as `ccd4d316c` and deployed about 13:26 UTC with the binary `600c84d0`.
  - Backups: `*_20261106_pre_vg` under `ragflow-go-lab/backups/`.
  - Smoke: music, Psychology and TCM each returned HTTP 200 with 30 chunks.
  - Log scan clean.
  - Ledger checkpoint: `go_migration_execution.md`, "VG follow-up slice ... deployed".
- **Items 1, 2 and 4 below are closed.**
- **Next is item 3, the flag-on test.** Set `ingestor.visual_graph_sweep: true` in
  `/home/jo/rf/config_go/service_conf.go-lab.yaml` (back it up first), then recreate the ingestor.
  - Expect the sweep to find TCM due at once: it has no build row. Every other VG-on dataset is due too. Check
    which datasets have VG on before you turn the flag on.
  - To run the throwaway dataset first, as the operator ordered, keep TCM from starting before it. Turn VG off on
    TCM for the throwaway step, or set the flag only after the throwaway build has run in isolation. This needs
    a plan.

## Operator decisions (as written before the deploy)
1. **Merge `feat/vg-followup` into `spike/go-qdrant-rc1`.** This is the live switch: the main checkout's
   `vision_sidecar/` is bind-mounted into the lab. Check first that no ingestion task is RUNNING. Expect
   `go_migration_execution.md` to need a look; merge-tree reports no conflict.
2. **Deploy with `ingestor.visual_graph_sweep` off.**
   - Rebuild into a fresh `GO_LAB_BUILD` root or the deploy root as the ledger says; build.sh wipes the native cache.
   - Restart the lab api and ingestor.
   - No `--migrate` is needed (D-a: no schema change).
   - Smoke one retrieval per test dataset, and scan the logs for `byte drift|traceback|panic`.
   - With the flag off, VG datasets are admitted for parsing, purges bump tokens and detach, and markers accrue.
     Nothing builds.
3. **The flag-on test**, in the operator's order: a one-document throwaway dataset, then one TCM document. The TCM
   build is dataset-wide and takes about 16 h. §4 acceptance runs on that build:
   - the CollectionLock hold is ≤ 1 h;
   - no timed-out Qdrant write lands after the wipe's `verify 0`;
   - 0 image encodes;
   - row counts by family, against 314,126 in the lab and 317,399 in production.
4. **`visual_graph_neighbor_k`:** it is read only at retrieval, but a change marks the dataset due (a 16 h rebuild).
   Keep it, or drop it from the key set.

## Then
P5 from A0 (R66 item 2).
