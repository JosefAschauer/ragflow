# Handover: after F-SET-4 v2, adaptive scope and EPUB ingestion (written 2026-10-30)

Supersedes `handover_r44_after_slice_b.md`.

## Hard facts (verified 2026-10-30)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to
  `docs/develop/production_bug_register.md`: `git diff` it before staging, never stage it with other work.
- **Deployed 16:11 UTC:** binary `3dd3ee43…` (previous `build/bin/ragflow_server.c809f.bak`, before that
  `.21c2e.bak`), backups `ragflow-go-lab/backups/ragflow_go_20261030_pre_epub.sql.gz` and `…_pre_fset4.sql.gz`. It
  carries: chat `llm_setting.model_type` read in both vocabularies (`2395e43bb`); F-SET-4 v2, the fork's embedding check
  on the fork profile (merge `b5c617d19`, record `r35_3b/fset4_impl.md`); `vision_adaptive_scope` admitted for PDFs
  (merge `e596b05a0`, `adaptive_scope/`); EPUB ingestion, text and region-only vision under adaptive scope (merge
  `80c81b6a5`, `nonpdf_ingestion/`). Ledger entries of 2026-10-30 have the details.
- **Done live:** the TCM copy's first dataset save (slice A) admitted (14:21 UTC; F13 id filled, `vision_patch_snap`
  false added); the F-SET-4 acceptance on lab data passed (14:44 UTC; `fset4_impl.md` § Acceptance).
- The agent session cannot read lab API tokens or write the lab DB (permission classifier). Lab-data steps run as
  operator scripts; examples in the session scratchpad
  `/tmp/claude-1000/-home-jo-rf-ragflow-go/bfd1e96c-77a8-4aa5-b96f-146ffc25b578/scratchpad/` (`tcm_save.sh`,
  `fset4_accept.sh`: throwaway rows with an `acc0f5e4` id prefix, a temporary `api_token` with `source='acc0f5e4'`,
  cleanup at the end). The lab mysql root password is in `MYSQL_ROOT_PASSWORD_FILE`.
- Worktrees `/home/jo/rf/ragflow_go-{fset4,adaptive,epub,d24b}` are merged and may be removed.
- Grok is the reviewer until 2026-10-31 (recipe `reference_grok_readonly_reviewer.md`; the brief must forbid chained
  shell commands, and the worktree must be CodeGraph-indexed), then codex by tier.

## Next

1. EPUB acceptance on a throwaway `ingest-check` dataset (operator OK: lab data and GPU encodes on the runtime that
   production shares): a small EPUB with text and two images, (a) vision off, (b) vision on with the flag off →
   text-only, (c) flag on → region points = image chunks, retrieval returns them; delete the dataset.
2. TCM re-parse is still refused by `artifact_enrichment` and `visual_graph` (deferred refusals): the next vision
   critical-path items if TCM parity matters.
3. Other non-PDF naive branches (docx, markdown, csv/xlsx, html, json, `.doc`): each its own slice
   (`nonpdf_ingestion/design.md` § Scope).
4. Browser pass of slices A and B; inv-199b; W6 f3 (`rf-chat-go`).
5. Pre-existing, unrelated: `internal/ingestion/forkrun/vision_replay_manual_test.go:255` references an undefined
   `servicepkg.NewModelSolver` (manual tier does not build).

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 active ingestion **before** a merge that touches `vision_sidecar/`
(the main checkout is live-mounted); never touch `ragflow_p1` or its containers (read-only probes fine, under
`timeout`); never push; commit reviewed work without asking.
