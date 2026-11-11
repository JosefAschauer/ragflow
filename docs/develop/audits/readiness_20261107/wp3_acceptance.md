# WP3 deploy and acceptance (2026-11-11)

Design: `wp3_design.md` §7 (acceptance cells) and §5 U10.

## Deploy (2026-11-11 ~03:12 UTC)

- Tree: main `c77ec9768` (WP3 merged as `e503065be`, agentic weights `09912fafe`, fake-storage race `b6ac6da45`).
  Since the deployed binary (merge `ec50787d8`, `40983357…`), the changes are Go only. There is no `vision_sidecar`
  change and no entity change; `internal/dao` changed only in `fork_profile.go` (Classify, a read). So no
  `--migrate` and no DB backup.
- Preflight: 0 active `ingestion_task` (CREATED/SCHEDULED/RUNNING/STOPPING). The U2 re-parse of `f9478b05` had
  completed at 02:27:38Z.
- Build: `build.sh --go` in the offline builder, root `ragflow-go-lab/build-budget`. Linker `-fuse-ld=lld`
  (builder's LLD 20.1.8). Binary `a9f3300f25f8854f…`. In the app image, `--api`, `--admin`, `--ingestor` and
  `--syncer` with `--help` each printed their usage and exited 1 (the binary's help convention).
- Install:
  - Previous binary backed up as `ragflow-go-lab/backups/ragflow_server.pre-wp3-20261111-40983357`.
  - New one copied in and renamed over `build/bin/ragflow_server`.
  - api, admin and ingestor recreated (`docker compose -f docker/compose.go-app.yml -p ragflow-go-app up -d --no-deps
    --pull never --force-recreate api admin ingestor`).
  - All three run `a9f3300f…` (sha256 inside each container).
  - The live config was not changed.
- Smoke (`revendor_r34_step3a/datastep/smoke.sh`):
  - 4 fork workers ready;
  - TCM 10.2 s, Psychology 4.0 s and music 1.5 s: HTTP 200, code 0, 30 chunks each;
  - TCM with jina-reranker-m0 23.1 s, top 0.996;
  - `byte drift|traceback|panic` in api, admin and ingestor: 0, 0, 0.

## Acceptance cells

See below once run.
