# WP9 acceptance

## Deploy (2026-11-11 09:13 UTC)

- Tree: main `b2a066c67` (merge of `lab/wp9-eval` tip `0606c34e2`, U1-U12, onto `dfa04ebd3`). The `vision_sidecar`
  diff is 30 new or non-vendor files; `vendor_tool.py verify` is true after the merge (its two missing local imports
  predate WP9). No entity change; `internal/dao` gains only a read (`DocumentIngestionStatus`). So no `--migrate` and
  no DB backup.
- Preflight (merge at 07:0x and again before the recreate): `ingestion_task` holds only COMPLETED (137, the latest
  4.6 h before the deploy), FAILED (13) and STOPPED (4). `task` rows with a non-empty `task_type` and
  `0 <= progress < 1`: two `visual_graph_due` markers ("a document purge", progress 0, untouched for 14 h and 37 h);
  no `artifact_enrichment` row.
- Build: `build.sh --go` in the offline builder, root `ragflow-go-lab/build-budget`. Binary `f3858e4e4849ad3d…`
  (kept as `build-budget/bin/ragflow_server.wp9-main-b2a066c6-f3858e4e`). In the app image, `--api`, `--admin`,
  `--ingestor`, `--syncer`, `--fork-abstain=export` and `--fork-abstain=ab` with `--help` each printed their usage
  and exited 1.
- Config: the three blocks of `wp9_lab_config.yaml` (`eval_store`, `probe`, `abstain`) added under `fork_sidecar:`
  after `answer:` in `/home/jo/rf/config_go/service_conf.go-lab.yaml`, written in place (same inode). Backup:
  `ragflow-go-lab/backups/service_conf.go-lab.yaml.pre-wp9-20261111T072652`.
- Store: `/home/jo/rf/ragflow-go-lab/eval-store` created 0:1000, mode 0750, on ext4; bound rw into api and ingestor
  at `/ragflow-go/eval-store` by `docker/compose.go-app.yml`.
- Install: old binary `a9f3300f25f8854f…` backed up as `ragflow-go-lab/backups/ragflow_server.pre-wp9-*`; new binary
  copied and renamed into `build/bin/ragflow_server`; `up -d --no-deps --pull never --force-recreate api admin
  ingestor` at 09:13:34Z. The api container reports sha `f3858e4e…`; all three running, 0 restarts.
- Start: the api logged the `fork_sidecar` config with all three blocks, "fork probe workers started" (1), and
  "fork worker ready" for canonical-validate, -admit, -query, -probe (27 s, 1.56 GB RSS) and -answer.
- Smoke (`revendor_r34_step3a/datastep/smoke.sh 2026-11-11T09:13:34Z`): TCM, Psychology, music and TCM-rerank all
  HTTP 200, code 0, 30 chunks. Log scan for `byte drift|traceback|panic`: 0 in api, admin and ingestor.

## Open

- U13 acceptance (the §6 cells, A-mem included) and WP3's A-search cell need a streaming, body-recording chat stub
  first.
