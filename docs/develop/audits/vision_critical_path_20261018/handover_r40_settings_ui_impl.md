# Handover: D24 slice A implementation, then slice B enumeration (written 2026-10-28)

Supersedes `handover_r39_settings_ui.md`.

## Hard facts (verified 2026-10-28)

- Main `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`; nothing pushed. Another session commits to
  `docs/develop/production_bug_register.md` on the same branch: `git diff` it before staging, never stage it with your work.
- Design: `r35_3b/ui_settings_design.md` r2 (commit `31625b01c`), reviews r1 (gpt-6-astra) + r2 (gpt-6.1-sol), all
  findings applied, review cap reached. No code yet. Lab deployed state unchanged since inv-199a (`2cd50cdcd`).
- Lab DB facts used by the design: 27/27 datasets have a fork profile; tenant `parser_ids` are fork vocabulary;
  `tenant_model` 130 ×2 (duplicate jina-v4 rows, pre-existing), 272 ×1.
- Explorer notes from the design session (may be gone): scratchpad `web_closure.md` (fork web import closure),
  `backend_gaps.md`. The design's hard-facts block carries what matters.

## Next

1. **Slice A implementation** in a new worktree `/home/jo/rf/ragflow_go-d24a` (branch `lab/d24a`; `codegraph init`
   right after creating it; no `isolation: worktree`). Order: Go first (§1 model types + collapse, §2 list keys, §4
   `/symbol_maps`), then web (§5-§9), then the shared goldens. Impact (CodeGraph + Serena) is step one; the shape table
   (M1-M8, L1-L6, S1-S4, R1-R7, W1-W14) is the pin list, each pin mutation-checked. Diff review TIER complex.
   Provenance table of ported fork files in the implementation record. Frontend rules `web/AGENTS.md` (UI lock,
   colour tokens, `__tests__/`, oxfmt/oxlint).
2. **Slice B enumeration** (document dialogs, chat vision panel; starts with the backend seam: no document response
   carries the fork document config). Enumeration reviewed before any design.
3. Then from r39: F-SET-4 v2 (`fset4_design.md`), inv-199b (own enumeration), W6 f3 (`rf-chat-go`).

## Standing constraints

No paid public-LLM or live LLM turn without an explicit OK; lab-data `--apply` needs an operator OK; `python3 -B`
always; no host pytest over `vision_sidecar/`; 0 RUNNING ingestion before changing `vision_sidecar/` in the main
checkout; never touch `ragflow_p1` or its containers (read-only probes fine); never push; commit reviewed work without
asking. Build/test/deploy recipe as in r38/r39.
