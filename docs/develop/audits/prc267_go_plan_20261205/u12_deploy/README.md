# P-RC267 U12 lab deploy (2026-12-07)

AUTH: handover `handover_20261207q_lab_next.md` "Next" item 1 (PLAN §3 U12 row; standing lab autonomy). Operator
decision 2026-12-07, this session: no tool rollback of the `2026-10-11-prod4` import is needed, so deploy U12 (after
U12 the tool refuses that rollback; the way back is a fresh export/import or a lab reset).

**Status: DONE.** The window and its checks passed, and U11b (the first step after U12's start) passed on run 2
(`../u11b/README.md`). Rollback validity baseline below; it still holds after U11b (`MAX(vision_generation)` 0).

## Build

- Worktree `/home/jo/rf/ragflow_go-prc267u0`: lab main `spike/go-qdrant-rc1` (`fcb435cd2`, docs only; no file
  shared with the branch; `git merge-tree` clean) merged into `prc267/go` as `dc7968e27`.
- Offline `bash build.sh --go` (README recipe mounts, `build-u2adm` caches, source = the worktree read-only,
  `bin` = `build-u2adm/bin-prc267u12`), rc 0. `ragflow_server` sha256
  `52c0f4529fdf111c9c76a038066e215cda86d25f04cf3cbffc3f5d42414026a6`; `readelf -p .comment`: `Ubuntu LLD 20.1.8`;
  `--entrypoint` help for `--api/--admin/--ingestor/--syncer`: each rc 1 with `Usage: /b/ragflow_server --<mode>`.
- `vendor_tool.py verify` (python3 -B) on the merged worktree: verified, 1452 files; `static_dependency_complete`
  false with the same two `missing_local_imports` as the pre-deploy main checkout (1393 files), so baseline.
- Python deps: the branch's `vendor/pyproject.toml` pins (`transformers==5.23.0`, `tokenizers>=0.23.1,<0.24`,
  `huggingface_hub>=1.31,<2`) are already met by `/lab-python` in the running app image (5.23.0 / 0.23.3 /
  1.33.0), so no image rebuild.

## Window (stop 16:46:45Z, start 16:47:15Z)

Script and full log kept out of the tree (session scratchpad); the steps, in order, each guarded by `set -e`:
1. Guards: main checkout on `spike/go-qdrant-rc1`, `prc267/go` == `dc7968e27`, main HEAD an ancestor of it, new
   binary sha. Preflight 16:46:34Z: active `ingestion_task` 0; open `task` rows other than the 3 idle
   `visual_graph_due` markers: 0.
2. `docker compose -p ragflow-go-app -f docker/compose.go-app.yml stop api ingestor admin`.
3. MySQL backup after the stop: `/home/jo/rf/ragflow-go-lab/backups/ragflow_go_20261207T164634Z_pre_u12.sql.gz`
   (27,410,184 bytes, last line "Dump completed").
4. Binary backup `backups/ragflow_server.pre-u12-20261207T164634Z` (`4c606ffbf60074bd…`, the RC-507 binary).
5. Sidecar bytes: `git merge --ff-only prc267/go` in the main checkout, `fcb435cd2` → `dc7968e27`. The operator's
   uncommitted `AGENTS.md` change is untouched.
6. `git diff dc7968e27 HEAD -- internal cmd go.mod go.sum build.sh vision_sidecar` empty; `vendor_tool.py verify`
   in the main checkout verified (1452 files); no `__pycache__` under `vision_sidecar/vendor`.
7. Binary swap: `.new` + `mv -f` over `ragflow-go-lab/build/bin/ragflow_server`.
8. `docker compose … run --rm --no-deps api --migrate -f /ragflow-go/lab-conf/service_conf.yaml` with the new
   binary: rc 0, "Database migrations completed". (The handover wording lists `--migrate` before the swap; it ran
   after it, on the new binary, which owns the new columns.)
9. `up -d --no-deps --pull never --force-recreate` api, then admin, then ingestor.

## Checks

- `information_schema`: `knowledgebase.vision_generation` and `task.vision_generation` both `int NOT NULL
  DEFAULT 0`.
- **Rollback validity baseline:** `MAX(vision_generation)` 0 on `knowledgebase` (27 rows) and `task` (2296 rows).
  The PLAN U12 rollback (old binary + `fcb435cd2` sidecar bytes; the additive columns stay) is valid only while
  this stays 0 outside a U11b throwaway dataset.
- In-container `sha256sum /ragflow-go/bin/ragflow_server`: `52c0f4529fdf111c` in api, admin, ingestor;
  `md5sum /sidecar/manifest.json` `c6ce6908ad28` in all three = the repo file; RestartCount 0.
- Retrieval smoke (`smoke_retrieval.jsonl`, `w6_f2_gap_20261120/g9_smoke/smoke_retrieval.sh`): Psychology, music,
  TCM each http 200, code 0, 30 chunks (Psychology 28.6 s, the first call after start). The script records counts
  only, not `vision_hit`, so it shows the query path answers, not which branch served it. The g1 vision read is
  proven by U11b step 5. A g0 vision read on these datasets after U12 is not separately shown.
- Logs since 16:47:10Z (`logs_*.txt`, `rtk proxy`): 0 `byte drift|traceback|panic`, 0 tab-separated `error`
  lines. Positive control: 53 / 30 / 42 `info` lines (api / admin / ingestor). `warn` lines are the known startup
  set; "embedding tokenizers unavailable" is in every earlier deploy's ingestor log (e.g. RC-507's).

## Observation (not U12)

- `--migrate` logs `Modifying column type … dialog.top_k from bigint to int`, but the column reads `bigint` after
  the run, as in the pre-deploy dump. A repeated no-op type change, pre-existing; not investigated here.
