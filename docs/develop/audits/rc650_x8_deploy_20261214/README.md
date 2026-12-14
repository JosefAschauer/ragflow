# RC-650 X8 merge + binary deploy (lab, 2026-12-14)

Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x8-evidence/` (`window.sh`/`window.txt`, `smoke_delete.sh` +
`smoke/`, `smoke_retrieval.txt`, `log_*.txt`, `help--*.txt`, `binary_sha256.txt`, gate logs `unit_*.log`, `it_*.log`,
`mutants.tsv`).

## Before the window

| Check | Result |
|---|---|
| Lead gate rerun on `0ccb79cd7f` (`x8_gate.sh go`, `unit`, `it`) | all `ok`; every X8 cell PASS; SKIPs only pre-existing unrelated tests (di 9, vi 11: OpenGauss, live provider, env-gated) |
| Mutants (implementer run) | 14/14 KILLED (`mutants.tsv`) |
| Brief challenge 2 (service unit pins run with fork mode off) | covered on the fork side by the integration cells X8P84, X8P84r, X8P85, which run with fork mode on and PASS in the lead rerun (`it_vi.log`) |
| Diff review | Terra r1 `rc650_x8_review_terra_r1.md`: SHIP, 0 findings |
| Reference sweep (Serena not activated: it rewrites `.serena/project.yml`) | grep: no stale `dropUpstreamStoreAfterDelete`; three package-local `compileStoreOf` vars, each used only in its package |
| Spike drift since X8's base `e61a9f420c` | docs only; spike merged into `rc650/x8` as `cd4c61f1fa` |
| Binary `097cf47c…62ff51a`, `wp17run.sh build --go` from the worktree at `cd4c61f1fa` | Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin`, `--migrate` `--help` rc 0. Copy: `build-wp17/bin-rc650x8/` |
| Migration need | none (code diff: `service/dataset/crud.go`, `service/user_delete.go`, engine testdata) |
| Preflight | 0 active `ingestion_task`; 0 running `task` rows (3 idle `visual_graph_due`) |

## Window (01:29:03-01:29:41Z, `window.txt`)

DB dump `backups/ragflow_go.pre-rc650x8-20261214T012903Z.sql.gz` (27M, completed). Stop api/ingestor/admin. Binary
backup `backups/ragflow_server.pre-rc650x8-20261214T012903Z` (`d05c623c`, the X3 binary), `.new` + rename.
`merge --no-ff rc650/x8` as `3a042e02d0`; built tree = merged tree (`git diff --stat cd4c61f1fa HEAD -- . ':!docs'`
empty). Force-recreate. All three containers on `097cf47c`, RestartCount 0.

## After the window

| Check | Result |
|---|---|
| Delete smoke (`smoke_delete.sh`, `smoke/result.txt`) | **PASS.** A throwaway fork dataset `907cbbbf…` (fork profile row 1); its `chunks_ragflow_<tenant>_<kb>` collection was created by hand on qdrant-go (private IP) as a compile-leftover stand-in: exists before. `DELETE /datasets`: code 0. After: collection `exists:false`, knowledgebase rows 0 |
| Retrieval smoke (`g9_smoke/smoke_retrieval.sh`) | Psychology, music, TCM: HTTP 200, 30 chunks each |
| Log scan api/ingestor/admin since 01:29:20Z (raw `docker logs`, 159 lines; the smoke dataset id is in `log_api.txt`) | `byte drift`/traceback/panic 0; levels: info 137, warn 3, error 0 |

## Observation (not cleaned up)

qdrant-go holds `chunks_ragflow_18ae692a…_d1dedb1d005346749921afc26b934320`, whose dataset has no knowledgebase row:
an orphan compile collection. `d1dedb1d…` is the X3 PDF smoke dataset (`rc650x3-evidence/smoke_pdf/ids.env`), a fork
dataset whose compile ran and which was deleted before X8, so its compile store was never dropped: the class X8
closes. Left in place; a one-off cleanup is the operator's call.
