# Lab deploy: RC-649 U5 (RC-653) and U6 (RC-654 first half), 2026-12-13 (lab session)

- **Code:** spike at `3be8eab435` (U6 merge `d10292db46`, U5 merge `d155488d10`). The live binary before this deploy
  was built from `ec2f045219` (`5751b44e…`). The Go delta `ec2f045219..HEAD` touches only
  `internal/ingestion/knowledge_compile/`, `internal/ingestion/service/`, `internal/ingestion/task/` (test only),
  `internal/service/document/` and `internal/service/ingestion_task_service*.go`.
- **Build:** `wp17run.sh build --go` from the main checkout (only `AGENTS.md`, prose, differs from HEAD), exit 0.
  Binary `98d8478a38b6d36cf668bfe269840a976616081e0b7213b48c1ad7a8de0cf95b`, kept in `build-wp17/bin-rc649u5u6/`.
  `readelf -p .comment`: `Ubuntu LLD 20.1.8`. The help of `--api`, `--ingestor`, `--admin` and `--migrate` prints
  usage.
- **No `--migrate`:** `git diff --name-only ec2f045219 HEAD` has no entity, migration, schema,
  `internal/agent/templates`, `web/` or `docker/` path. No `migrate step pending` line at startup (api, ingestor,
  admin: 0).
- **Preflight:** 0 active `ingestion_task` (COMPLETED 214, FAILED 18, STOPPED 4). `task` rows with progress < 1:
  `visual_graph_due` 3 (idle markers by design); `artifact_enrichment` 0. Compile backlog 0, inflight 0, 8 rows
  `completed`/0.
- **Backups:** `ragflow-go-lab/backups/ragflow_go.pre-rc649u5u6-20261213T101537Z.sql.gz` (gzip -t ok, dump completed
  line present) and `ragflow_server.pre-rc649u5u6-20261213T101537Z` (`5751b44e…`).
- **Swap:** stop api, ingestor and admin; write `.new`, then rename; `up -d --no-deps --pull never --force-recreate`
  at 10:15:54Z. All three containers run `98d8478a…` at `/ragflow-go/bin/ragflow_server`, RestartCount 0.

## After the deploy

| Check | Result |
|---|---|
| Log scan, api, ingestor and admin since 10:15:50Z (`log_scan.txt`, logs `log_*.txt`) | inflight reclaim, fold, `inflight not empty after ack`, `Qdrant delete verification failed`, `batch processing failed`, attempt cap, `byte drift`, traceback and panic: 0 each. Error-level lines 0. Warn lines: `Admin server is available` (api, ingestor) and `embedding tokenizers unavailable` (ingestor), the latter also logged by the previous binary and earlier deploys, so not a regression. |
| MySQL (`scan_mysql.txt`) | inflight 0; backlog 0; 8 rows `completed`/0; `ingestion_task` unchanged |
| Retrieval smoke (`smoke_result.txt`), Psychology, music and TCM test datasets | code 0, 30 chunks each (totals 128, 131, 102: the same as the previous deploy) |

**Not run:** the optional live RC-653 check (toggle a test document's status and watch the consumer converge). The
compile fixture is shared with the RC-649 acceptance scenarios, and a toggle would start a compile batch on it. The
behaviour is pinned by S8 on qdrant-go (branch gate) and by the kc/ds pins.
