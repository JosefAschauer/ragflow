# A3 residual explanation brief (shared by all four groups)

You are a READ-ONLY explorer for unit A3 of /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/u3_end_plan.md (rev 3; read §0 and the A3 row).

## Hard facts (lead-verified 2026-12-09)
- The merge under test is uncommitted in worktree /home/jo/rf/ragflow_go-wp17 (first parent LAB = 72032afa8, second parent TAG = v1.1.0 = 43ee1ef65, merge base db1cd5929). Current index == worktree, tree 90b2358544c7. NEVER write, checkout, reset, restore, stash or add there. Read with `git -C /home/jo/rf/ragflow_go-wp17 show <rev>:<path>`, `git grep -n <pat> <rev> -- <path>`, `git log`, and reads of worktree files (the merged state).
- Each input row is a line the lab added (db1cd5929..LAB) that the merged worktree file carries fewer times than LAB (`lab_count` → `merged_count`). The mechanical join already removed rows explained by MOVED (net gain elsewhere vs both parents) and RECORDED. What is left needs a verdict at the code.
- The rulings: /home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/PLAN.md §1 (decision IDs D1-D8, G1-a..d, DX, DY, DB, DR, DV, DX-u, DZ, DL, DC, DM, DS, DA, DK, L34), §3 (conflict tables), §4 (C-rows C1-C48), §8 (U1/U2/U3 answers, U3 lead rulings). Layer reports: inputs/u3/report_layer*.md, report_c46.md, lead_log.md; U2 records inputs/u2/; resolution notes inputs/res_G*.md. Use them to cite which ruling took a change.
- CodeGraph (`codegraph` CLI) indexes the MAIN checkout /home/jo/rf/ragflow_go (pre-merge lab code, near LAB): usable for LAB-side orientation only. Cite line numbers from the worktree (merged) or `git show <rev>:` blobs.

## Verdicts (one per row id; a block of rows from one removed/renamed function may share one verdict, but list every id)
- UPSTREAM-SUPERSEDED: the tag rewrote or replaced this code and the merge took the tag's form; the lab behaviour the line carried is still provided (cite the merged path:line that provides it), or was deliberately given up by a ruling (then use RULED).
- RULED: a named ruling (PLAN §1 ID, C-row, or §8 U3 lead ruling, or a layer-report lead ruling) removed or changed it; cite the ruling and the merged path:line that implements it.
- RENAMED-OR-REWORDED: the same lab behaviour/assertion is present in the merged tree in reworded form (cite merged path:line); typical for tests and comments.
- NEEDS-FIX: lab behaviour lost with no ruling and no replacement. Give the evidence (LAB path:line, merged path:line, why nothing replaces it).
- UNSURE: you could not decide; say what you checked.
Never guess a ruling: if no record names it, use NEEDS-FIX or UNSURE.

## Output
A TSV at the path your brief names, header: `id<TAB>verdict<TAB>evidence<TAB>note`, one line per input id (every id exactly once). Evidence = file:line citations (rev-qualified for LAB/TAG). Then return a short summary: counts per verdict and every NEEDS-FIX/UNSURE id with one line each. Write nothing else anywhere.
