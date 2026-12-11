# Handover 2026-12-11b (lab session): U9 DONE; next unit open

This handover supersedes 11a. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is still **RC-648**.

## State

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - `f9fbdd6782` (web fix) and `2a06c17b9f` (rebase line), ff-merged from `lab/u9-localechunk`. Records:
    `8ca5f1e97a` (PLAN U9 row Done, ledger "WP17 U9 DONE", `inputs/u9/res/deploy_probes.txt`).
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab app:**
  - Binary `b781929f…` (U9) runs in api, ingestor and admin, with 0 restarts.
  - Web `current` → `dist-f9fbdd678`.
  - Rollback pair: `backups/ragflow_server.pre-u9-20261211T055940Z` (`3f0e187c…`) and `dist-02c6047b6`.
- **U9 worktree** `/home/jo/rf/ragflow_go-u9`:
  - Branch `lab/u9-localechunk` (= `2a06c17b9f`, merged); `lab/u9-preview` is merged too.
  - The `web/node_modules` link is removed.
  - Untracked and never to be staged: `.codegraph/` and `.serena/`. Also untracked: the gitignored
    `internal/deepdoc/parser/pdf/testdata/pdfs/03_multipage.pdf`, which can be deleted.
- **Scratch build dirs** `build-wp17/u9-work` and `u9fix-work` can be deleted.

## Done this session

- **U9 deploy and §7 probe, steps 1-7 PASS.** Details are in the ledger checkpoint and `deploy_probes.txt`.
- **A defect U9's gates missed:** the merged-tip bundle crashed at page load. A lab locale file inside vite's
  `src/locales/` `manualChunks` rule made a circular chunk import.
  - Fixed in `f9fbdd6782`; sol r1 SHIP WITH FIXES, and its one Low finding F1 is fixed.
  - Memory: the new `feedback_web_unit_needs_bundle_load.md`, and the web recipe added to
    `reference_lab_go_binary_deploy.md`. Both are announced to prod.
  - **Every future web brief's DONE list needs a vite build and a 0-page-error load.**
- **Observations, not registered (neither is a U9 defect):**
  - A pipeline canvas opened without `?category=dataflow_canvas` renders as an agent, and its autosave sets
    `release=0`. This is the existing autosave semantics.
  - The api warns "unexpected type <nil> for embedding token consumption" on an empty-KB preview.
  - If the operator wants either one tracked, give it a register number.

## Next, in order

1. **Pick the next WP17 unit** from the PLAN table (`audits/wp17_merge_plan_v110_20261207/PLAN.md`) by
   dependency.
2. **Operator items still open:** the corner gold set (C4 in 10l) and the E24 write-path design.
3. **Register:**
   - RC-639, RC-640, RC-644, RC-645 and RC-646 are C, with no fix unit.
   - RC-641 (`_store_get` callers) still needs a call-path trace.
   - RC-647 is D.
