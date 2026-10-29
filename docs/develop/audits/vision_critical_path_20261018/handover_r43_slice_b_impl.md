# Handover: D24 slice B implementation (written 2026-10-29)

Supersedes `handover_r42_slice_b_design.md`.

## Hard facts (verified 2026-10-29)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to
  `docs/develop/production_bug_register.md`: `git diff` it before staging, never stage it with other work.
- **Done:** slice B design r3 `r35_3b/slice_b_design.md` (`26db704ed`), Grok reviews r1 (BLOCK, 14) and r2 (SHIP WITH
  FIXES, 6), all verified and applied; re-review cap reached. Remaining risk is listed at the end of the design;
  operator decides between implementing with it recorded and more work. Register **RC-38** (`3d1a5fcf2`): production
  fills `rerank_blend_alpha` 0.7 on chat create/GET; "Tarot" (text-only) runs on 0.7. No code changed; deployed state
  unchanged since slice A.
- Design open check closed by emulation (scratchpad script, not kept): all 116 lab document configs pass the vendored
  `UpdateDocumentReq` through the fork dialog's transform. The D-goldens pin the real TS transform.
- **Still embargoed:** do not save the TCM chat from the lab web until the slice B S-pins pass and one live save of
  the r34 stub stores the shape stated in design B5.
- Grok works again (operator logged in, 2026-10-29). Recipe `reference_grok_readonly_reviewer.md`; build the
  `--allow` list as a bash array (patterns with `rtk <cmd>` contain spaces; an unquoted string word-splits and grok
  exits 2). Grok is the reviewer until 2026-10-31, then codex by tier.
- Web probe environment: `/home/jo/rf/ragflow_go-d24a/web/node_modules` (the main checkout's `web/` has none).

## Next

1. Operator: go-ahead on slice B with the recorded remaining risk.
2. Implement slice B in its own worktree (`/home/jo/rf/ragflow_go-d24b`, `codegraph init` right after creating it;
   never `isolation: worktree`): B1-B7, shape table, goldens, verification and live checks as in the design; diff
   review by Grok; deploy per the r38/r39 recipe.
3. Still open from slice A: the TCM copy's first dataset save (operator decision) and the browser pass in the dev
   server. Then F-SET-4 v2 (`fset4_design.md`), inv-199b, W6 f3 (`rf-chat-go`).

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 RUNNING ingestion before changing `vision_sidecar/` in the main
checkout; never touch `ragflow_p1` or its containers (read-only probes fine, under `timeout`); never push; commit
reviewed work without asking.
