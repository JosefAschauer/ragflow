# Handover 2026-12-11a (lab session): U9 merged; deploy and §7 probe next

This handover supersedes 10zb. Every item in 10l's "Carried (binding)" section still holds, and so do 10t's open
caveats. The next free register number is **RC-648**.

## State

- **Main checkout:** `spike/go-qdrant-rc1`; the tip is this file's commit.
  - The U9 merge is `bc7eec92b4`; the records are in `f08175dd8c` (PLAN U9 row and ledger checkpoint "WP17 U9").
  - `.serena/project.yml` md5 is `26876eb1f0c84ef9a0595b7e492d5eee` (unchanged).
  - `AGENTS.md` belongs to the operator: leave it unstaged.
- **Lab app:** unchanged since U8 (binary `3f0e187c…`, web `dist-02c6047b6`). That pair is U9's rollback pair.
- **U9 worktree** `/home/jo/rf/ragflow_go-u9`, branch `lab/u9-preview` at `9e08ba335c`, fully merged.
  - Untracked and never staged: `.codegraph/` and `.serena/`. The Codex review's Serena MCP created `.serena/`; its
    md5 is `8b7fde42…`.
  - Also untracked: the gitignored fixture copy `internal/deepdoc/parser/pdf/testdata/pdfs/03_multipage.pdf`. No test
    reads it any more, so it can be deleted.
  - The `web/node_modules` symlink is still in place. Remove it after the web build, as U8 did.
- **Built binary:** `/home/jo/rf/ragflow-go-lab/build-wp17/bin-u9/ragflow_server`, sha256 `b781929f…`, built from
  the U9 Go. Rounds 2 and 3 changed only Go tests and web.
  - Rebuild from the merged tip `bc7eec92b4` (or this tip; only docs changed) and confirm the same sha256, as U8 did.
- **No `--migrate`:** the U9 diff touches nothing in `internal/agent/templates`, `internal/entity` or `cmd`.

## Done this session

- **RC-646:** relayed to prod. Prod traced it: reach none, because prod serves the route from Python, which accepts
  the array. The register is updated in `1f9da99bb4`.
- **RC-647 (D):** a prod relay; a failed re-parse cleanup on a VIRTUAL document compensates to CANCEL with no store
  wipe. Registered in `66194687f9`, and the number was sent back to prod.
- **U9 implementation:** brief `inputs/u9/brief_u9_impl.md`. The lead ruled that the page-cap fixture is the tracked
  `forkrun/testdata/thirty-pages.pdf`.
  - Code: `4141be2aff`..`bdedc1053d`.
  - Sol diff r1: APPROVE WITH CHANGES. F1-F5 fixed in `6f7c74152a`, with dispositions in
    `review_u9diff_sol_r1_dispositions.md`.
  - Sol r2 (capped): finding 1 (overlapping preview runs) fixed in `9e08ba335c`. The operator chose "fix, then
    merge", with no third review.
  - Evidence: `inputs/u9/res/summary.txt`, `res/report_impl.md` and `res/u9_pin_mutant_table.md`.

## Next, in order

1. **Deploy U9**, as U8 was deployed:
   - Preflight: 0 active `ingestion_task` rows (`feedback_deploy_preflight_task_rows`).
   - Binary: `reference_lab_go_binary_deploy` (a `.new` file plus rename, then the `compose.go-app` recreate for
     api, ingestor and admin). Back up the live binary first.
   - Web: the recipe in `handover_20261210z_lab_next.md`, with `<unit>`=u9 and T = the merged tip. Compare the
     top-level listing and `conf.json` with `dist-02c6047b6` before moving `current`. The served `index.html` md5
     must equal the bundle's.
2. **The design §7 runtime probe (steps 1-7) is part of DONE.**
   - Use a throwaway `dataflow_canvas` with File → Parser → Chunker → Tokenizer, no LLM stage, and a local text
     parser with vision off.
   - The steps: `chat/completions` 200 with chunks; the logs END merge; a malformed-file failure answering
     `CodeServerError` with `data.message_id`; the built-in id still 403; no pipeline log row and no qdrant-go
     chunk; the version-row count +1 and the release flag going false after a **browser** Run; the browser Run, run
     sheet, log sheet and View result; the 3-dataset retrieval smoke; and a log scan for
     `byte drift|traceback|panic`.
   - Record it in `inputs/u9/res/deploy_probes.txt`. A browser script on the U8 model goes in
     `inputs/u9/browser_preview.py`.
   - Then the "U9 DONE" ledger checkpoint and the PLAN row.
3. **Operator items still open:** the corner gold set (C4 in 10l) and the E24 write-path design.
4. **Register:** RC-639, RC-640, RC-644, RC-645 and RC-646 are C with no fix unit. RC-641 (`_store_get` callers)
   still needs a call-path trace. RC-647 is D.
