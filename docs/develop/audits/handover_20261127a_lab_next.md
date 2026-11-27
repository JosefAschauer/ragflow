# Lab handover 2026-11-27 (a) → next lab session

Supersedes `handover_20261126b_lab_next.md`. Runtime: api, ingestor and admin run Go `c441ccdb` (RC-158/171/172) with
the sidecar tree of merge `8f4460622`; web `dist-39eb53552` (RC-249; rollback `dist-554587c6a`). Rollback binary
`ragflow-go-lab/backups/ragflow_server.pre-txgroup-20261127T091309` (`475d3e53`, RC-247). This session is the only
writer of the production bug register.

## Since (2026-11-26 b)

- **Transaction group RC-158, RC-171, RC-172: DONE and DEPLOYED** (record `audits/rc158_171_172_tx_20261127/README.md`,
  rebase prompt L83, merge `6e38808aa`). U1's head-read strategy changed after the plan-review cap (fork shape) and was
  checked by pins, MySQL pins and the astra code pass, not by a third plan review. New RC-277 (async skill-space delete).
- Register from prod: RC-248 fixed in prod (test-only, lab no reach); RC-278, RC-279 filed (prod candidates, lab no
  reach). Prod adopted the two RC-249 lab pin cells (`138d67202`).
- Worktrees `ragflow_go-rc249` and `ragflow_go-txgroup` removed (branches `lab/rc249-port`, `lab/tx-group` kept,
  merged). `ragflow_go-rc251` still waits on the operator.
- Open residual on RC-172 (register): a refused dataset delete leaves the dataset hollowed (the cleanup runs before
  the refusal); needs a design.

## Next

Lab-only register work that needs nothing from prod (verify each entry's lab status line before starting):

1. Mixed fork + upstream dataset selection: RC-174 (Dify retrieval HTTP 500), RC-175 (dialog and search-app saves
   accept the mix).
2. RC-276 (small Go fix: forward `result.AudioBinary` on the delta event; upstream PR candidate).
3. RC-277 (keep a skill space in the deleting state on a retryable folder-delete error).
4. RC-193 (commit-target ancestors not checked for tenant/kind; apply the fork's rule to the lab), RC-127 (check the Go
   dataset merge for the unanchored split).
5. Design first: RC-183 (no Go writer of `parser_config.field_map`), RC-126 (`.knowledgebase` rename, D16
   follow-up), RC-129/131 (`_text_merge` joins boxes without a space; not fixed in the fork either).
6. Lab harness: RC-214, RC-215, RC-216, RC-271; RC-270 re-target the stale dtype pin.
7. Vision goal open check (`vision_rag_goal.md`, operator "when convenient"): prove the visual-rag-toolkit pooling,
   not the row mean, ran in a lab parse.
8. Register hygiene: RC-120's lab line still says "merge after the TCM build" though `fix/rc120-reset-retry` is
   merged; RC-152's lab side may be fixed by the merged `lab/userdel-keep`. Verify and correct.

Waiting on others: R-10 (prod), RC-275 (fork fix), RC-252..269, RC-278, RC-279 (prod candidates, not scheduled),
RC-112, RC-124, RC-148, RC-159, RC-160 (operator or prod design), RC-181, RC-186, RC-187 (upstream PR candidates).
RC-232b and RC-236 parked; RC-272..274 no action.

## Notes (carried and new)

- Go deploy: build `build.sh --go` with the offline builder (root `build-u2adm`, output `bin-<topic>`; the full
  `docker run` is in `docker/README.go-lab-build.md` with the root and bin mount swapped); `--help` per mode via
  `docker run --entrypoint /b/ragflow_server ragflow-go-lab-app:local`; the container binary is the single-file mount
  `ragflow-go-lab/build/bin/ragflow_server` (write `.new`, rename, then recreate with
  `docker compose -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate api ingestor admin`).
- MySQL integration tests: `docker/go-lab-mysql-it.sh -v -run '<Test>' ./internal/<pkg>/` (throwaway database and
  user on the lab MySQL). The shared pause points skip statements that end in an error (record-not-found included);
  a pause on such a read needs its own callback.
- Lab web build: link `/home/jo/rf/ragflow-go-lab/web/deps-dd5208c0/node_modules` (lockfile md5 `dd5208c0…`), `npx
  vite build --mode production --outDir /home/jo/rf/ragflow-go-lab/web/dist-<commit>`, remove the link, re-point
  `current`, `docker compose -f docker/compose.go-web.yml up -d --force-recreate`.
- The full sidecar suite needs `internal/forkquery/testdata` mounted: `audits/rc247_lab_port_20261126/run_sidecar_g.sh`
  (~50 min).
- A vision smoke needs a page with an image (`.runtime/vision/capture/seam-mixed.pdf`). The Go document listing
  reports `ingestion_status`, not `run`.
- A vendor that changes `vision_rag.py` or `dataset_api_service.py` must also move the source digests in
  `vision_sidecar/testdata/plan_enrichment_golden.json` and `embedding_check_golden.json`.
- Integration tests sharing `QDRANT_CONFORMANCE_PREFIX` collide across packages: one package per prefix.
- A dataset delete keeps its `ingestion_task` rows (expected history).
- `api.apps` pin files of a vendor's `tests_required` cannot collect in the lab harness (RC-142).
- Go tests from a worktree: `docker/go-lab-test.sh` with `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` and
  `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`.
- Lab vision settings live in `fork_dataset_profile`. Lab Qdrant: container IP (`172.20.0.2:6333`), never
  localhost:6333. Lab MySQL: `docker exec ragflow-go-stack-mysql-go-1` with the golab secret.
- 31 `artifact_enrichment` rows at progress -1 in TCM KB `415b04a6…` are by design (D6).
