# Handover: after D24 slice B (written 2026-10-30)

Supersedes `handover_r43_slice_b_impl.md`.

## Hard facts (verified 2026-10-30)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to
  `docs/develop/production_bug_register.md`: `git diff` it before staging, never stage it with other work.
- **Deployed:** D24 slice B (merge `b9c4011d0`, binary `21c2e5f5…`, 08:58 UTC); record `r35_3b/slice_b_impl.md`,
  ledger "D24 slice B deployed". Previous binary `build/bin/ragflow_server.02e70.bak`, backup
  `ragflow-go-lab/backups/ragflow_go_20261030_pre_d24b.sql.gz`. Worktree `/home/jo/rf/ragflow_go-d24b` (merged) may
  be removed.
- The TCM chat embargo condition is met (live unchanged-save PUT stored the B5 shape on a throwaway; the r34 stub
  chat is deleted). A lab-web save of TCM now stores `tenant_vision_grounding_id` `2c389cc2…` and
  `vision_grounding_budget_mode: "fixed"`, the rest unchanged.
- Production `jina-reranker-m0` (compose project `rf`) was stopped at 2026-10-30 08:24 UTC (exit 137, not OOM); lab
  rerank falls back to the fused order until it is back. Not touched (production).
- Grok is the reviewer until 2026-10-31, then codex by tier. Recipe `reference_grok_readonly_reviewer.md`.
- Live-check technique without a browser: render the real web component in Jest from a live stored row (a scratch
  copy of the page test with the fixture swapped), capture the request body, send it with the tcm-copy token from
  inside `ragflow-go-app-api-1` (rootfs read-only: pipe files through stdin into `/tmp`). Fork stage admission is
  PDF-only.

## Next

1. Operator: the TCM copy's first dataset save (slice A). The rendered body is ready (the form adds `use_raptor: true`
   and its defaults; the dataset update merges, so stored-only `parent_child`, `tenant_llm_id`, `toc_extraction`
   survive); the PUT was blocked by the session's permission check.
2. Browser pass of slices A and B in the dev server (needs a browser; none in the agent session).
3. Lab vocabulary split from review r2: the models catalog answers `HumanReadable` names (`"vision"`), the Go
   `llm_id` resolvers read `String()` names (`"image2text"`); a chat without a stored `model_type` saves the catalog
   token. Decide whether to align (lab-only, pre-existing).
4. Then F-SET-4 v2 (`fset4_design.md`), inv-199b, W6 f3 (`rf-chat-go`).

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 RUNNING ingestion before changing `vision_sidecar/` in the main
checkout; never touch `ragflow_p1` or its containers (read-only probes fine, under `timeout`); never push; commit
reviewed work without asking.
