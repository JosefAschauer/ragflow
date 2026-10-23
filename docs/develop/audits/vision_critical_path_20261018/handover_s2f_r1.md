# Handover S2f: D14 (upstream rc2) landed; next R1, then W2c (written 2026-10-23)

Read first: the repository `CLAUDE.md`/`AGENTS.md` and MEMORY index (especially "Go-lab D14 rc2 merged", "rc2 build.sh
wipes native cache", "Rebase history"). Then this file. Then, in this directory: `d14_rc2_merge_log.md` (what the merge
changed and why), `w2b_design.md` §2 (the R1 spec) and §11, and `docs/develop/go_lab_rebase_prompt.md` L36 (rc2
decisions) and L29 (partly superseded).

## State at handover (main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, all local, unpushed)

- **D14 merged and deployed.** Merge `58fc184ee` of upstream `v1.0.0-rc2` (`ac29b4b29`) into `c38ed47c8`, follow-ups to
  the tip. Worktree `/home/jo/rf/ragflow_go-d14-rc2` (branch `lab/d14-rc2`) is merged and removable.
- **Operator decision (2026-10-23):** follow upstream's `internal/permission`. Accepted deviation: a member of a
  disabled tenant keeps access (the fork denies). Members may use, not read, connectors (upstream).
- **Kept against rc2:** L7 metadata merge, L16 count reset, the empty-document duplicate-name refusal, the fork chat
  guard before rc2's agentic branch.
- **Lab runtime after the deploy:** DB marker `v1.0.0-rc2`; backups in `/home/jo/rf/ragflow-go-lab/backups/*20261023*`;
  lab config section `api:` (was `ragflow:`); the shared build root uses office_oxide 0.1.12 (0.1.9 kept as
  `native/office_oxide.rc1-0.1.9`); the shared root's C++ binding (`build/cpp`) was not rebuilt for rc2 — the deployed
  binary came from `/home/jo/rf/ragflow-go-lab/build-rc2`. Before the next build from the main checkout, run
  `build.sh --cpp` in the shared root (or keep using build-rc2), and install a new server binary by rename (the running
  containers bind the file).
- **Verification at deploy:** retrieval smoke 3x HTTP 200 / 30 chunks; logs clean; vendor verify true; step 0 —
  see the merge log's last section for its final result.

## Next steps, in order

1. **R1**: query-mode half of RC-21 per `w2b_design.md` §2 — worker field, Go `WorkerResult.RerankFallback`, WARNING
   log, `/retrieval` envelope `"rerank_fallback": true` next to `code`/`data`. Rollout: the Go decoder is strict, so
   build and restart the api from the R1 worktree **before** the sidecar change reaches the live mount, then merge,
   then restart the api again (its running query workers keep the old sidecar; `w2b_design.md` §12 item 1).
2. **W2c**: Go gateway shapes S26/S27 in `internal/forkquery` — audit, review, implement.
3. End S2 with `handover_s3_go_chat_stream.md`.

## Open items from D14 (not merge regressions)

- rc1-era lab gaps (merge log, "Invariant verification"): tenant chunk_store/metadata_store drops without a guard;
  file-manager rename skips the fork rename probe; `wiki_query` answers empty instead of refusing by name; no
  explicit fork guard in the knowledge-compile consumer. Latent rc2 L12 issue in `agentic_rag/tool_search_metadata.go`
  (matters once agentic chat serves fork datasets).
- Check upstream's sync test scenarios (concurrent revision acks, metadata across revisions) against the L32 design.
- Duplicate-name message text differs from the fork ("Duplicated document name in the same dataset.").
- Migrate lock: a lock-session loss is detected within 2 s; steps already committed in that window are not undone
  (idempotent migrations). Not re-reviewed after the r2 fix (review cap).
- Canvas template seeding warns "No template directories found" in the app container (rc2 moved templates to
  `internal/agent/templates`; the app image mounts only `conf/`).
- Removable merged worktrees: `/home/jo/rf/ragflow_go-{d14-rc2,w2a-step0,section-prefetch,w2a-paid,audit-sendmsg,
  w2a-budget,w2a-record,grounding-timeout,grounding-per-region,answer-penalties,w2b}`.

## Rules that bit in this phase

- A newer tree's `build.sh` deletes a mismatching native lib in the shared build root: one `GO_LAB_BUILD` root per pin set.
- Silent auto-merge blends are the main merge risk: diff every lab-rewritten file against the lab parent, compare
  CodeGraph indexes pre/post, and dry-run `--migrate` on a DB copy before the live one.
- Check every lab compose bind source exists after an upstream merge (rc2 moved `rag/res`).
