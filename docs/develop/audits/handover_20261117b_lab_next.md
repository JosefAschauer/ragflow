# Lab handover 2026-11-17 (late) → next lab session

Read this, then the top ledger entry of `docs/develop/go_migration_execution.md`. The standing rules are in
`.claude/CLAUDE.md`, `AGENTS.md` and the memory index. This session is the only writer of the production bug register;
the prod session is "Ragflow Prod fixes" (reach it with SendMessage).

## State (deployed)

- Branch `spike/go-qdrant-rc1` at the ledger commit after `51b52bb19`. Unit 7b and the `row_id()` fix are merged.
- **api and admin** run binary `2d963c739d6698b2` with the config holding
  `fork_sidecar.embedding_runtime_endpoints: ["model-egress:18080"]`.
- The **ingestor** still runs `f75f2c0c521645dd` with the old config, on purpose: the binary and config were
  installed by write-and-rename, so it keeps the old inodes until it is recreated.
- Backups: `/home/jo/rf/ragflow-go-lab/backups/*pre-u7b-20261117T223841*` (DB dump, binary, config).
- Build: use `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-u2adm` for this branch, because it has office_oxide 0.1.16.
  The default `build/` root has 0.1.9.
  - Build command: `docker/README.go-lab-build.md` with the `build-u2adm` mounts and a scratch `bin`
    (`build-u2adm/bin-u7b2`).
  - The unit tests take `flock /home/jo/rf/ragflow-go-lab/build/.u7b-test.lock`.

## Next

1. **P1 step 6 (open):** naive parse of the queued upstream txt `30f9d8d2bdf141f18270a0be36bf5835`, plus one PDF, in
   dataset `6c2e070eb49f4c1393a4b40569206f17`. Then step 4 must find their chunks.
   - This needs an ingestor recreate:
     `docker compose -p ragflow-go-app -f docker/compose.go-app.yml up -d --no-deps --pull never --force-recreate ingestor`.
   - Before the recreate, count the active `artifact_enrichment` `task` rows: 15 were draining one at a time at
     22:45Z. They spend nothing (stub, cap 0), but a recreate restarts the in-flight one, and it holds the tenant
     index lock.
   - Ask the operator: wait for the backlog, or recreate now.
   - After the recreate, check the ingestor's sha and the config md5 (`c758612c…`).
   - Script: `audits/unit7b_upstream_usable_20261117/p1_u7b/p1_u7b.sh` covers steps 2-5 and 7. Write step 6 beside it.
2. Then delete the throwaway dataset `6c2e070e…` and write the ledger entry. That closes unit 7 P1.
3. Open items in the register: RC-191 (Escape in the apply dialog), RC-192 (11 environment-dependent Jest suites).
4. Later, unchanged from the previous handover:
   - per-field lexical indexing for upstream datasets;
   - text-to-SQL and GraphRAG units;
   - WP17 at the next upstream GA tag.
   - Mythos: nothing until 2026-11-21.
