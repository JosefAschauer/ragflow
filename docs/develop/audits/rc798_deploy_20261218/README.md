# RC-798 lab deploy (2026-12-18, operator OK for deploy + push; DEPLOYED)

Binary `ragflow-go-lab/build-wp17/bin-rc798/ragflow_server`, sha256
`1d8af6cecf452853138a51e599d5f11580f22acb51ebc28ecbe279a7e888bd27`, built from merge `56d58ebb9f`.
`git diff 56d58ebb9f HEAD -- cmd internal tools docker build.sh` is empty (re-run just before the window).
Live binary today: sha256 `546d0133ba58…`. RC-798 changes no schema and no `internal/agent/templates`, so the
window runs no `--migrate`.

## Read-only preflight (2026-12-18, before staging)

- `ingestion_task` active (CREATED/SCHEDULED/RUNNING/STOPPING): 0.
- Open `task` rows (`0 <= progress < 1`): `visual_graph_due` 4 (idle purge markers; the recipe's note says 3,
  recorded), no others.
- `user` rows with `is_active <> '1'` and a non-`INVALID_` token: 0.
- `ragflow-go-app-{api,ingestor,admin}-1` up.

## Steps

1. `git diff 56d58ebb9f HEAD -- cmd internal tools docker build.sh` empty.
2. `TIP=$(git -C /home/jo/rf/ragflow_go rev-parse HEAD) bash window.sh 1d8af6cecf452853138a51e599d5f11580f22acb51ebc28ecbe279a7e888bd27`:
   preflight, DB dump (`backups/ragflow_go.pre-rc798-<ts>.sql.gz`), stop api/ingestor/admin, back up the live
   binary (`backups/ragflow_server.pre-rc798-<ts>`), install by `.new` + `mv -f`, `up -d --force-recreate`, check
   running, RestartCount 0 and the new sha in each container. The log is teed to
   `build-wp17/rc798-evidence/deploy/window_<ts>.log`. `window.sh` is the reviewed RC-649 U7 window
   (`../rc649_u7_deploy_20261216/v5_window.sh`) minus its queue/orphan step 4 and its migrate step 6;
   `window_vs_u7.diff` is the record.
3. `bash smoke.sh` (copy of `rc736_smoke.sh` with this session's scratchpad): retrieval on music, Psychology and
   TCM with the active tcm-copy API key, plus the chunk list, image and graph routes, plus a log scan. Auth reach:
   fork datasets on `/api/v1/retrieval` are authenticated by the forkquery `Authenticate` (R2, after
   `retrievalByKind` classifies them through `upstreamRetrievalIdentity` → `ResolveAPIToken`, R1); the chunk
   list and graph routes go through upstream's `AuthMiddleware` → `ResolveAPIToken` (R1). Pass = http 200 and code
   0 on each, 0 `byte drift|traceback|panic`, RestartCount 0.

## Failure states

- Stop in preflight or dump (before the stop): nothing changed.
- Stop after the compose stop, before the install: `docker compose -p ragflow-go-app -f docker/compose.go-app.yml
  up -d --no-deps --pull never api ingestor admin` restarts the old binary.
- Failure after the install (start check or smoke): stop the three, restore
  `backups/ragflow_server.pre-rc798-<ts>` by `cp` to `ragflow_server.new` + `mv -f`, `up -d --no-deps --pull never
  --force-recreate api ingestor admin`, check sha `546d0133…`, running and RestartCount 0 in each. No migrate ran,
  so the rollback is complete; the dump is only for damaged data.

## Result (PASS, 2026-12-18)

- Step 1: the diff was empty. Window `20261218T113017Z` → `WINDOW_DONE 11:30:50Z`, exit 0. Preflight active 0, open
  task rows 0, wiki_dirty 0. Dump `backups/ragflow_go.pre-rc798-20261218T113017Z.sql.gz` (27M, `Dump completed`).
  Old binary `546d0133ba5839c2` backed up to `backups/ragflow_server.pre-rc798-20261218T113017Z`. api, ingestor and
  admin each run `1d8af6cecf452853`, restart 0, running. Log
  `build-wp17/rc798-evidence/deploy/window_20261218T113017Z.log`.
- Smoke (11:30:53Z):
  - retrieval returned http 200 / code 0 / 30 chunks on all three datasets: music (7 docs), Psychology (7) and TCM
    (10);
  - the chunk list returned 200 / code 0, with 30 rows, all with an image;
  - both image routes returned 200 `image/jpeg` (85125 bytes);
  - the graph returned 200 / code 0 with 0 nodes, the same as the earlier smokes.
- Log scan: 0 `byte drift|traceback|panic` in api, ingestor and admin; restarts 0. The warn lines are "Admin server is
  available" and the known "embedding tokenizers unavailable", which the ingestor has logged since 2026-11-04. The
  script exits 1 because of its last `grep` (admin has no warn line, and the script runs under `pipefail`); this is
  not a failure. Log `build-wp17/rc798-evidence/deploy/smoke_*.log`.
