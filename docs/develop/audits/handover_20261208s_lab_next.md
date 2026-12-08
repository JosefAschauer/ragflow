# Handover 2026-12-08s (lab session): C46 design review closed (Neon r1+r2, cap reached); next is the C46 implementer

Supersedes 08r. Read 08n for everything 08r and this file do not replace ("Binding carried forward", the snapshot
recipe, the index danger, the web gates).

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  Working tree == index == tree `99d12454f` == `refs/wp17/u3-l7r2d^{tree}`. Neither Neon run changed it (write-tree
  and the 3607 status lines were compared before and after each run).
- **The C46 design is final:** `wp17_merge_plan_v110_20261207/inputs/u3/c46_web_design_draft.md` (commits
  `bc15489bd`, `2bb7f84e2`, `d22fd606e`).
  - Items 1-6 hold the design and the pin table; item 7 holds the binding implementer constraints from Neon r2 and
    wins over item 6 where they conflict.
  - The rulings made this session:
    - `0976cf30e`'s `canReadWikiPage` hook is **not carried**. At the tag the commit stack is enterprise-only, the
      tree's handler is HEAD fork code, the stub is `!ee` and returns `true`, and Neon r1 could not refute this.
    - A base defect is fixed in the port: identity compares slug only. The port compares `(slug, page_type)` in the
      reset effect, `editorKey`, the version reset and the title sync.
    - A deviation is accepted: a re-select of the open page keeps the version view (pin R3).
    - The success condition is `code === 0` only. Both queries set `retry: false`, and an error state renders
      `message` with a fallback.
    - Locales are closed: `753c8f94e` touched no locale file, and all 14 keys are present.
  - U14 L-section entries to record at U3 end:
    - the direct import at `llm-wiki-view.tsx:22` against `web/AGENTS.md` "Enterprise Overlays";
    - wiki edit numbering (`b305b6561`) not carried;
    - the `0976cf30e` hook not carried (`wikiPageSourceReadable` stays tag-identical and unreferenced);
    - the `ee`-build collision risk of the kept CE commit handler (U2's concern, unverified).
- **The review records** are `review_c46_design_neon_r1.md` and `review_c46_design_neon_r2.md`, each with the lead's
  verification.
  - r1: 451 s, 7/7 valid; one sub-claim was off (the retry default is 2).
  - r2: 458 s, all valid in the spot-checks.
  - Neither run used `search_web`, and neither had a denial.
- **Neon setup** (volatile): `/tmp/claude-1000/s/680791620345/scratchpad/neon/`. It holds `settings.json`,
  `brief.md`, `brief_r2.md` and `neon_extract.py`, and `base/` holds the `753c8f94e^` copies of the ported files,
  hash-checked.

## Next, in order
1. **C46 implementer** (a fresh `implementer` in the background, working in the worktree, which stays uncommitted
   under the index-danger rules of 08m/08n).
   - The brief carries the hard-facts block and points at draft items 1-7. Pins and mutants go in scratch copies
     only.
   - Gates:
     - the ee-stub gate `git diff --quiet 43ee1ef65 -- web/src/ee-stub`;
     - the name-status gate (only new lab files, `llm-wiki-view.tsx`, and the Go wire-fixture test);
     - the touched suites;
     - the full jest run, suite›test ⊆ `web_known_red_tag_v110.txt`;
     - the tsc set gate;
     - the Go test for the fixture via `build.sh --test ./internal/handler/...`.
   - Before launch, check that `git write-tree` == `99d12454f`. Afterwards run the lead gate and take snapshot
     `refs/wp17/u3-c46`.
   - Then one Neon diff review (cap two).
2. 08n items 4-5, unchanged from 08r:
   - the browser smoke of the VLM picker, the fork settings headings and the single upstream Save; add the C46
     history sheet to the smoke;
   - the `chat_api.py:543-547` reach check and the `dialog_service.py` UNCLEAR item;
   - the U3-end bundle copy, including `docs/references/`;
   - delete `l7/r2c/` (about 1.7 GB);
   - remove the `web/node_modules` symlink before the merge commit;
   - then the diff review.

## Notes
- `AGENTS.md` in the main checkout has an uncommitted modification from before these sessions. It is not ours and
  was left alone.
