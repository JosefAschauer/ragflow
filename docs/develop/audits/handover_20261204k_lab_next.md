# Lab handover 2026-12-04 (k) → next lab session

Supersedes `handover_20261204j_lab_next.md` (the probe-route notes of (f) still apply). The runtime is unchanged
(binary `20682f60`, sidecar `a481822de`, manifest md5 `3fd4c018`, web `dist-6e07737a9`): T3a is merged, **not
deployed**.

## Done since (j)
- **T3a built and merged** (`b7e6827b4`, branch `t3a/image-egress`, worktree `/home/jo/rf/ragflow_go-t3a`):
  `fork_sidecar.image_model` (default stub) for figure descriptions; `endpointModes` into `admitModels`; standing
  ingestor bind of `/home/jo/rf/config_go/secrets/image-model-api-key` (`create_host_path: false`); API chat-key
  mount removed; override `docker/compose.go-app.image-cloud.yml` (window only); template line in
  `docker/config_go/service_conf.go-lab.yaml.tmpl`. Report with gates, mutation table (M1-M23) and deviations:
  `p_parsers_20261202/t3a_build_report.md`.
  - Reviews: sol r1 APPROVE WITH CHANGES (`review_t3a_build_sol_r1.md`; F1/F2 applied in `f37d5270b`, F3 covered
    by F1's chat-cloud case); astra compose r1 APPROVE (`review_t3a_compose_astra_r1.md`). Two rounds used; none
    further.
  - Lead decision: `TestEnrichmentRulesDigest` re-recorded, `enrichmentRulesVersion` stays 4 (enrich.go passes the
    same chat mode via `endpointModes`; ChatEndpoint change is error text on an unreachable branch; sol concurred).
  - Gates (unit tier via `go-lab-test.sh`): ok for forkrun, ingestion/service, server/..., service/document,
    service/chunk, forkeval/abstain; tagged compile ok; sidecar `test_canonical.py` 73 passed / 8 skipped.
  - Open: M7 survives (no unit pin on `newForkRunner` wiring `ImageMode: sidecar.ImageModel`; same gap as
    ChatMode). Check it in the cloud window: the first figure document's image slot must show mode cloud.
- **Operator audit cleanup** (`7f0301cc4`, outside T3a): es-to-oceanbase-migration `table_exists`, `count_rows`,
  `list_ragflow_indices` now raise on database errors (pins `tests/test_ob_client.py`, `tests/test_es_client.py`;
  sol two rounds APPROVE). The other audit items were reviewed item by item and kept as intentional (sidecar
  never-raise boundaries, `make_gateway_lease` signature mirrors `RedisDistributedLock`, firecrawl helpers).
  **Operator question open:** register the pre-existing migrator defect (verification failure overwrites the
  "completed" checkpoint; `--resume` then overstates `migrated_documents`; migrator.py:175/181/208-211/248/265)?
  Upstream code that neither lab nor prod runs.
- Q-B/Q-C/Q-D/Q-E: still no operator answers.

## Next (lab)
1. **Deploy T3a with `image_model: stub`** (T3A_DESIGN 2.5). Preflight: active `ingestion_task` rows and `task`
   rows (deploy preflight memory; both were 0 at the merge). Order:
   - Build the binary from `b7e6827b4` (lab Go binary deploy reference: offline build, help via `--entrypoint`,
     `.new` + rename).
   - **First** `cp -p /home/jo/rf/config_go/secrets/chat-model-api-key /home/jo/rf/config_go/secrets/image-model-api-key`
     (must be `640 jo:jo`; never `cat`). The mount fails closed: without the file the ingestor cannot be created,
     stub mode included.
   - Add `image_model: stub` below `chat_model: stub` in the live conf `service_conf.go-lab.yaml` (single-file bind
     mount: recreate, check md5 inside api and ingestor equals the host file).
   - Recreate api, ingestor, admin; probes 1-4 of design 2.5 (ingestor `test -r` image key as container user; API
     has no `/run/secrets/chat-model-api-key`; help for `--api`/`--ingestor`; logs for `byte drift|traceback|panic`;
     one throwaway figure document under stub; one retrieval smoke per test dataset).
   - Then remove the worktree `/home/jo/rf/ragflow_go-t3a` and the branch if nothing else needs it.
2. Cloud window only after operator answers Q-B/Q-D (and Q-E for Phase 8); procedure T3A_DESIGN 3.2.
3. Unchanged: wait for prod's RC-417 fix, then the re-vendor pass (RC-410 A, RC-389) and RC-417's reach.
4. Lead item S1 (template regeneration) now unblocked: T3a's template edit has landed.
5. Operator's call: P-PARSERS Go text-layer unit (RC-418/424/428), RC-430/432 unit, oracle user deletion.

Foreign: `AGENTS.md` 4-line modification from another session, never staged. Pre-existing
`vision_sidecar/__pycache__/*.cpython-310.pyc` in the main checkout.
