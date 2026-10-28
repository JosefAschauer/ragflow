# Handover: D24 slice B enumeration (written 2026-10-28)

Supersedes `handover_r40_settings_ui_impl.md`.

## Hard facts (verified 2026-10-28)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to
  `docs/develop/production_bug_register.md`: `git diff` it before staging, never stage it with other work.
- **Deployed:** D24 slice A (merge `3274618ec`, binary sha256 `02e7000b…`, ~21:25 UTC; ledger "D24 slice A deployed";
  record `r35_3b/ui_settings_impl.md`). Previous binary `build/bin/ragflow_server.660a6.bak`, DB backup
  `ragflow-go-lab/backups/ragflow_go_20261028_pre_d24a.sql.gz`, lab yaml backup
  `service_conf.go-lab.yaml.20261028_pre_d24a` (new key `fork_sidecar.symbol_map_dirs`). Worktree
  `/home/jo/rf/ragflow_go-d24a` (branch `lab/d24a`, merged) may be removed.
- The fork settings form now states `vision_adaptive_scope: false` on every save (the lab null rule refuses otherwise);
  a dataset's first save takes the vision path. Register RC-36 (stored null vision keys block the fork form's save).
- Web tooling: `npm ci` in `web/`, then `npm install --no-save monaco-editor@0.55.1` before `npm run build` (npm 12
  omits the peer). Baselines: tsc 210 errors, Jest 12 failing suites / 19 tests (all pre-existing).
- Pre-existing, unrelated: `TestIntegrationForkDatasetRoutesWithTheRealValidator` fails on its own `ext.description`
  body (inv-176). Real-validator recipe: record "Verification".

## Open from slice A

1. The TCM copy's first save (adds run keys, F13 id, `use_raptor`/`use_graphrag` true on a dataset with chunks and a
   vision collection): operator decision before running it.
2. Browser pass in the dev server against the lab API (UI only; the API path is verified).

## Next

1. **Slice B enumeration** (document dialogs: chunk-method dialog `vision_batch_size`/`vision_page_dpi`, enrichment
   override `parser_config_reset_keys`, reparse `enable_vision_rag`, change-parser `parser_id`/`parse_type` refused by
   `UpdateDocumentReq`; chat vision panel `VisionChatRetrievalSettings`, `useSelectedDatasetsHaveVision`,
   `llm_setting.vision_*`). Starts with the backend seam: no document response carries the fork document config.
   Check each ported form's defaults against the stored shapes and the lab write rules (slice A's lesson).
   Enumeration reviewed before any design.
2. Then F-SET-4 v2 (`fset4_design.md`), inv-199b (own enumeration), W6 f3 (`rf-chat-go`).

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 RUNNING ingestion before changing `vision_sidecar/` in the main
checkout; never touch `ragflow_p1` or its containers (read-only probes fine); never push; commit reviewed work without
asking. Build/test/deploy recipe as in r38/r39 (binary: atomic copy-and-rename into `build/bin`).
