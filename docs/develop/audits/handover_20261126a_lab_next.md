# Lab handover 2026-11-26 (a) → next lab session

Supersedes `handover_20261125b_lab_next.md`. Runtime: api, ingestor and admin run Go `475d3e53` (RC-247) with the
sidecar tree of merge `8f4460622`; web `dist-554587c6a` (unchanged). Rollback binary
`ragflow-go-lab/backups/ragflow_server.pre-rc247-*` (`b2e3405f`, RC-251). This session is the only writer of the
production bug register.

## Since (2026-11-25 b)

- **RC-247 lab port: DONE and DEPLOYED** (record `audits/rc247_lab_port_20261126/README.md`, plan FINAL r2, rebase
  prompt L81). Vendor up to fork `121177aa2`; Go key sets; planner stage step; gateway S23s; live smoke 19/19
  (refused 2→3 on a populated stage-2 dataset, `vision_query_S23s` admitted on a stage-3 turn).
- RC-266..269 lab reach read (register). New lab candidates RC-272 (stored infinite stages), RC-273 (fake gateway
  gaps), RC-274 (kept divergence, chunk-zero schema change over points).
- Worktrees `ragflow_go-rc247`, `ragflow_go-rc247ks`, `ragflow_go-rc247g` (branches `lab/rc247-port`, `lab/rc247-ks`,
  `lab/rc247-g`) are merged; remove them when convenient (`git worktree remove`; their untracked `.codegraph/`
  needs `--force`). The older `ragflow_go-rc251` removal still waits on the operator.

## Next

- RC-249 when prod lands its `run-stream.ts` fix (prod order: after RC-247).
- R-10 (RC-237 residual) if prod takes it up; RC-232b and RC-236 stay parked.
- RC-272..274: no action planned (Low; RC-274 is a decided divergence).

## Notes (carried and new)

- The full sidecar suite needs `internal/forkquery/testdata` mounted: use
  `audits/rc247_lab_port_20261126/run_sidecar_g.sh` (the RC-144 runner plus that mount); ~50 min.
- A vision smoke needs a page with an image: a born-digital text page is not indexed for vision (the fork's
  source-provenance rule). `.runtime/vision/capture/seam-mixed.pdf` works. The Go document listing reports
  `ingestion_status`, not `run`.
- A vendor that changes `vision_rag.py` or `dataset_api_service.py` must also move the source digests in
  `vision_sidecar/testdata/plan_enrichment_golden.json` and `embedding_check_golden.json` (regenerate, check only the
  digest moved): both were missed in RC-247's vendor unit and caught by later test runs.
- Integration tests that share `QDRANT_CONFORMANCE_PREFIX` collide across packages: run each package alone with its
  own prefix.
- A dataset delete keeps its `ingestion_task` rows (59 rows of 50 deleted datasets since 2026-10-07): expected history,
  not smoke leftovers.
- `api.apps` pin files of a vendor's `tests_required` cannot collect in the lab harness (RC-142).
- A Go build from a worktree: offline builder, root `build-u2adm`, output `bin-<topic>`; tests via
  `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
  `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`.
- Lab vision settings live in `fork_dataset_profile`. Lab Qdrant: container IP (`172.20.0.2:6333`), never
  localhost:6333.
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design (D6).
