# Lab deploy: RC-649 U5 (RC-653) and U6 (RC-654 first half), 2026-12-13 (lab session)

- **Code:** spike at `3be8eab435` (U6 merge `d10292db46`, U5 merge `d155488d10`). The live binary before this deploy
  was built from `ec2f045219` (`5751b44e…`). The Go delta `ec2f045219..HEAD` touches only
  `internal/ingestion/knowledge_compile/`, `internal/ingestion/service/`, `internal/ingestion/task/` (test only),
  `internal/service/document/` and `internal/service/ingestion_task_service*.go`. The Go tree equals the post-merge
  gated `d155488d10` (`git diff --stat d155488d10 HEAD -- internal cmd go.mod go.sum build.sh docker web` is empty), so
  the gates carry over: U5 kc 12/12, ds 6/6, S8 PASS on qdrant-go, mutants 21/21 KILLED; U6 G1-G5 9/9, mutants
  M1/M2/M4/M5 KILLED.
- **Build:** `wp17run.sh build --go` from the main checkout (only `AGENTS.md`, prose, differs from HEAD), exit 0.
  Binary `98d8478a38b6d36cf668bfe269840a976616081e0b7213b48c1ad7a8de0cf95b`, kept in `build-wp17/bin-rc649u5u6/`.
  `readelf -p .comment`: `Ubuntu LLD 20.1.8`. The help of `--api`, `--ingestor`, `--admin` and `--migrate` prints
  usage.
- **No `--migrate`:** `git diff --name-only ec2f045219 HEAD` has no entity, migration, schema,
  `internal/agent/templates`, `web/` or `docker/` path. No `migrate step pending` line at startup (api, ingestor,
  admin: 0).
- **Preflight:** 0 active `ingestion_task` (COMPLETED 214, FAILED 18, STOPPED 4). `task` rows with progress < 1:
  `artifact_enrichment` 31 at progress -1 (failed, not running) and `visual_graph_due` 3 at progress 0 (idle markers),
  the same 31 + 3 as the previous deploy; none in `0 <= progress < 1` is running work. Compile backlog 0, inflight 0, 8 rows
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
| Re-check at 10:19:38Z (about 4 min after start) | api, ingestor, admin: RestartCount 0, running, StartedAt unchanged; error-level, panic, `byte drift` and `migrate step pending` lines 0 |
| Startup lines vs the previous deploy's logs (`cut -f4 \| sort -u`) | no startup line of the old binary is missing; old-only lines are the previous record's A2 activity and its shutdown. New on api: `agent: smart-reasoning compiled-knowledge graph service installed` and the `config` dump lines. The compile consumer logs no startup line, so the logs neither confirm nor rule out that it started. |

**Status:** installed and healthy. The U5 and U6 code paths (status reconcile, corrective event, STOPPED-settle
publish) have **not yet run on the lab**; A6 and A8 are their first live exercise.

**Not run:** the optional live RC-653 check (toggle a test document's status and watch the consumer converge). A
toggle publishes a `doc_enabled`/`doc_disabled` event (`publishKnowledgeCompileStatusChange`), and the consumer claims
it as a dataset batch and re-merges the dataset. The previous record's ingestor log shows that chain (`published
backlog entry` → `claimed dataset batch` → `batch merge`, with the wiki pipeline). The compile fixture is shared with
the RC-649 acceptance scenarios, so the check was left to A6/A8. The behaviour is pinned by S8 on qdrant-go and by
the kc/ds pins.
