# Handover 2026-12-08q (lab session): layer-7 Neon review r1 done (SHIP WITH FIXES); round 2d briefed; C46 draft items 2-3 closed

Supersedes 08p. Read 08n for everything 08p and this file do not replace ("Binding carried forward", the snapshot
recipe, the index danger, the web gates).

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  Working tree == index == tree `2e9e2e0ae` == `refs/wp17/u3-l7r2c^{tree}` (snapshot `dd3611c03`). The Neon run
  left it unchanged (write-tree and `status --porcelain` compared before and after).
- **Layer-7 Neon review r1** (`wp17_merge_plan_v110_20261207/review_l7_neon_r1.md`, commit `318bf5d76`; summary at the
  end of `inputs/u3/report_layer7_r1.md`):
  - The run: 719 s, 0 denials, 0 `search_web`. Verdict SHIP WITH FIXES.
  - Every production change passes (1a-1e). The lead re-checked 1b, 1e, and 1c (by a literal sweep: the remaining
    `'vision'`/`'image2text'` literals are all in tag-identical files).
  - Findings: F1 (the Go golden is not exhaustive over the bits) and F2 (the hook pin uses a single-type fixture and
    a computed expected value) are valid. F3 is partly valid: (1) and (2) are accepted with no change, and (3)
    needs a check before any rewording.
- **Round 2d briefed, NOT launched:** `/home/jo/rf/ragflow-go-lab/build-wp17/u3-work/l7/brief_r2d.md` (test-only).
  It covers F1 with the Go runner `u3-work/mutate.sh` plus a two-anchor copy step, F2, F3(1)'s guard-drop mutant
  run once, and F3(3) check-then-word.
- **C46 draft** (`inputs/u3/c46_web_design_draft.md`, commits `b3edef6f5`, `9a22eec09`):
  - Item 2 closed: carry `9076d0b87`'s stale-artifact loading guard (skeleton, `aria-busy`) into the page view and
    the version view. The other 9 tag commits are out of scope, each named.
  - Item 3 closed: `WikiPageCommitDetail` matches the base. Errors come back as HTTP 200 with a non-zero `code`,
    and `next-request` notifies but never rejects (`utils/next-request.ts:126-169`), so the port must check `code`.
  - Line refs hold on `2e9e2e0ae`.
  - Two new pin cells: the artifact-switch skeleton, and a non-zero `code` shown as an error.
  - Still open: the pin table review, and the `canReadWikiPage` seam decision (lead leans carry).

## Next, in order
1. **Launch round 2d.** Use a fresh `implementer` (background) on `brief_r2d.md`. First check that `git write-tree`
   == `refs/wp17/u3-l7r2c^{tree}`. Then run the lead gate (the three suites, full jest suite›test ⊆ known-red, the
   tsc set, the Go golden) and take snapshot `refs/wp17/u3-l7r2d`.
2. **Neon r2** on the 2d diff (`git diff 2e9e2e0ae <2d tree>`). This is the last round of the cap, and the question
   is narrow: did F1, F2 and F3(3) close, and are there any new holes in those pins?
   - Rebuild the setup in your own scratchpad. This session's scratchpad (`/tmp/claude-1000/s/071187410952/scratchpad/neon/`)
     is volatile.
   - Copy `settings.json` and `brief.md` if they are still there. Otherwise re-create them per
     `reference_agy_neon_headless_review.md`, with `read_file(<worktree>)` and `read_file(<scratchpad>)` rules.
   - The reference trees: `git archive <rev> web/src internal/entity | tar -x -C <dir>` for `2e9e2e0ae` (start)
     and the 2d tree, then hash-check one file per tree against `git rev-parse <rev>:<path>`.
   - Write the diff with a plain redirect and check `grep -c '^diff --git'`.
   - Add to the brief: "grep and rg are allowed; use them for literal sweeps" (r1 skipped a sweep believing they
     were not).
   - Invoke as in r1, from the worktree: `agy -p "$(cat brief.md)" --model gemini-4-neon-high --sandbox
     --print-timeout 1400s --settings settings.json --add-dir <worktree> --add-dir <scratchpad> --output-format
     stream-json > out.jsonl 2> err.log`.
   - Extract with `neon_extract.py` (copies under older scratchpads, such as
     `/tmp/claude-1000/s/989583534262/scratchpad/`).
3. **C46:** the Neon design review of the draft, then an implementer with pins and mutants. The implementer hold
   lifts only after 2d and Neon r2.
4. 08n items 4-5. **Still open from 08n item 4:** the Go and vendored-sidecar sweep for readers of a saved chat
   `model_type` that compare against `'vision'` (r1's 1c covered only the web). The U3-end bundle copy must include
   `docs/references/`. Delete the scratch copies under `l7/r2c/` (about 1.7 GB) at U3 end.

## Notes
- `AGENTS.md` in the main checkout has an uncommitted modification from before this session. Not ours; left alone.
