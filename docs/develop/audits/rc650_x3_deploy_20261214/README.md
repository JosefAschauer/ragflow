# RC-650 X3 merge + spike-tip binary deploy (lab, 2026-12-14)

Evidence: `/home/jo/rf/ragflow-go-lab/build-wp17/rc650x3-evidence/` (scripts `window.sh`, `run_suite.sh`,
`it_callers.sh`, `smoke_bound_fork*.sh`, `control_unbound.sh`; logs under `suite/`, `it/`, `smoke*/`, `control/`,
`deploy/`).

## Why the binary shipped with X3

The handover planned a sidecar-only cutover. The live binary was `08827df0` (RC-710, spike `66f6fa23e4`), which holds
no RC-650 Go unit. Design X3 (`rc650_fix_design_20261213.md:293-294`) says X3 lands in the same deploy as X5 or after
it, never before. So the window deployed the spike-tip binary together with the X3 merge. Every RC-650 Go unit since
RC-710 (X1, X1b, X2, X2b, X4, X5, X7, X9) went live in it.

## Before the window

| Check | Result |
|---|---|
| Spike merged into `rc650/x3` in its worktree (`ecadd49b06`), `merge-tree` clean | ok |
| Offline boundary checks (README), at `ecadd49b06` | pytest `test_canonical`, `test_vendor`, `test_canonical_plan`, `test_canonical_admit`: 171 passed, 60 skipped (host-runtime skips); pyright 0 errors; `vendor_tool.py verify` true |
| Full lab-runtime suite, 48 modules, worktree overlay on `/sidecar` (`suite_summary.txt`) | 47 OK. `test_q1e_window` 19 failures, all `production network inspect failed` (no docker in the container, documented in the README). `test_rc650_x3_compile_group_admitted` ran and passed, so the overlay was in effect |
| Binary `d05c623c…c15280`, built by `wp17run.sh build --go` from `ecadd49b06` | Ubuntu LLD 20.1.8; `--api`, `--ingestor`, `--admin`, `--migrate` with `--help` rc 0. Copy: `build-wp17/bin-rc650x3/` |
| Migration need: `66f6fa23e4..ecadd49b06` | no `internal/agent/templates`, entity, schema or migration file changed, so no `--migrate` |
| X7 recorded gap: integration tier of the other `NewQdrantEngineForIntegration` caller packages (mysql runner + qdrant-go) | every test function in every caller file PASS (46 tests in agentic_rag, engine, knowledge_compile, task, datasetartifact, nlp, wikisearch; service/document was X7's gate). Other red: `deepdoc/native` 13 tests (missing golden PNGs, the same failure set as `rc650x5-evidence/integ_en.log`) and `TestDatasetNav_AvailableIntZero_Isolation` (pings Elasticsearch on localhost:1200; file unchanged in the range) |
| X7 recorded gap: help of the changed modes | closed by the help runs above |
| Preflight | 0 active `ingestion_task`; 0 running `task` rows (3 idle `visual_graph_due`) |

## Window (00:42:59-00:43:35Z, `window.txt`)

DB dump `backups/ragflow_go.pre-rc650x3-20261214T004259Z.sql.gz` (27M, completed). Stop api/ingestor/admin. Binary
backup `backups/ragflow_server.pre-rc650x3-20261214T004259Z` (`08827df0`), `.new` + rename. `merge --no-ff rc650/x3`
as `e3b93efbee`; `git diff --stat ecadd49b06 HEAD -- . ':!docs'` empty (the built tree is the deployed tree).
Force-recreate. All three containers on `d05c623c`, RestartCount 0. `canonical_bootstrap.py`, `canonical_plan.py`,
`CANONICAL.md`: md5 host = ingestor `/sidecar` = HEAD.

## After the window

| Check | Result |
|---|---|
| `vendor_tool.py verify` on the main checkout | verified true |
| Deploy-time `wikiMapVectorSizeResolver` check (13y #3) | **PASS.** Throwaway fork dataset bound to group `65688566…` (rc649acc-struct, knowledge_graph template, `llm_id` = chat stub), one PDF (`tight_leading.pdf`). X3 admitted it; the parse settled COMPLETED. The compile passed the size step (`fork_compile_run.go:101-108`, before any model call) and reached the compiler: stub run `rc650x3smk004508` 6 requests (fixture misses, 500). The one `COMPILE-FAILED` line names `fork compile compiler 6d5f…`, not `vector size`; the document stayed COMPLETED (X5's survivable compile failure). `smoke_pdf/result.txt` |
| Retrieval smoke (`g9_smoke/smoke_retrieval.sh`) | Psychology, music, TCM: HTTP 200, 30 chunks each (`deploy/smoke_retrieval.txt`) |
| Log scan api/ingestor/admin since 00:43:10Z | `byte drift`/traceback/panic 0. Error lines: api 0, admin 0, ingestor 2 (the two `.txt` attempts below) |
| Throwaway datasets | 3 deleted (code 0) |

## Observation (not an X3 effect, not investigated)

A `.txt` document on a fork-profile dataset fails at admission with `fork profile: stage not admitted:
parser:naive/DeepDOC`, bound (`smoke/`) or unbound (`control/`, the control run). The first smoke attempt used the
RC-649 `.txt` fixture and hit this; the PDF rerun is the check above.
