# Lab deploy: RC-672 U4b (with RC-705) and RC-699, 2026-12-12 (lab session)

- **Code:** spike merge `ec2f045219` (`rc672/u4b` at `79d64bd454`). This deploy also ships RC-699 (`543c08ae8e`),
  which was merged earlier but never deployed. The Go tree equals the gated `79d64bd454` (`git diff --stat 79d64bd454
  HEAD -- internal cmd go.mod go.sum build.sh docker web` is empty), so the branch gates carry over: go 4/4 pins, qdrant
  25/25, mutants 22/22 KILLED (`ragflow-go-lab/build-wp17/rc672u4b-evidence/`).
- **Build:** `wp17run.sh build --go` from the main checkout, exit 0. Binary `5751b44ebf36…`, kept in
  `build-wp17/bin-rc672u4b/`. `readelf -p .comment`: `Ubuntu LLD 20.1.8`. The help of `--api`, `--ingestor`, `--admin`
  and `--migrate` prints usage.
- **No `--migrate`:** the code delta since the live binary (`82a40fd791`, `2956b9f6…`) touches only
  `internal/ingestion/knowledge_compile/` (no templates, entities or migration steps). At startup there was no
  `migrate step pending` line.
- **Preflight:** 0 active `ingestion_task` (COMPLETED 213, FAILED 18, STOPPED 4); compile backlog and inflight 0; all
  8 rows `completed`; `task` rows with progress < 1: artifact_enrichment 31 and visual_graph_due 3, both by design.
- **Backups:** `ragflow-go-lab/backups/ragflow_go.pre-rc672u4b-20261212T154932Z.sql.gz` and
  `ragflow_server.pre-rc672u4b-20261212T154932Z` (`2956b9f6…`).
- **Swap:** stop api, ingestor and admin; write `.new`, then rename; `up -d --no-deps --pull never --force-recreate`.
  All three containers run `5751b44e…` at `/ragflow-go/bin/ragflow_server`, with RestartCount 0.

## After the deploy

| Check | Result |
|---|---|
| A2 re-run (`rc649_acceptance_20261212/a2.sh`, 15:50:31-15:52:50Z; result in `res/a2/`; the pre-fix run moved to `res/a2_prefix_2956b9f6/`) | **PASS**, third ordering again. The killed claim (15:50:42.309, `claim_attempts` 1) held `doc_enabled(d2)`, `doc_deleted(d1)` and `doc_completed(d1)`. The hold was proven (no ack or fail line, token live, 9 stub 500s), then `kill -9` (exit 137). MySQL: `running`/1, the token set, and those three entries inflight. (i) The first claim after the restart, at 15:52:44.123 once the dead lease expired, holds the three in order, followed by `doc_disabled(d3)`. (ii) **0** `reclaimed expired inflight lease` lines and **exactly one** `claim folded unacked inflight entries to the backlog head` line at 15:52:44.122, with `folded_entries` 3 and `claim_attempts` 1. (iii) `claim_attempts` was 2 on that claim and 0 after the ack. (iv) For d1, `chunk_num` 1; a scroll gave 1 source chunk and 8 wiki rows. Fixture restored (d3 re-enabled), W `completed`/0; 0 stub misses. |
| Log scan, api, ingestor and admin since 15:49:55Z (`log_scan.txt`) | old literal 0; fold lines 1 (the A2 line); `inflight not empty after ack` 0; `Qdrant delete verification failed` 0; `batch processing failed` 0; attempt cap 0; `byte drift`, traceback and panic 0; error-level lines 0 |
| MySQL (`scan_mysql.txt`) | `completed` rows with inflight 0; inflight 0; backlog 0; 8 rows `completed`/0 |
| Retrieval smoke (`smoke_result.txt`), Psychology, music and TCM test datasets | code 0, 30 chunks each |

Not run here: RC-672's own lab acceptance on S (handover 12j, next item 2).
