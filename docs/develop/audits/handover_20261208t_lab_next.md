# Handover 2026-12-08t (lab session): C46 implemented in two rounds and lead-gated; next is the Neon diff review

Supersedes 08s. Read 08n for everything this file does not replace ("Binding carried forward", the snapshot recipe,
the index danger, the web gates).

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  Working tree == index == tree **`adcfc2d9d`** = **`refs/wp17/u3-c46b` (`0b0731e38`)**. The round-1 snapshot is
  `refs/wp17/u3-c46` = `6d3fa0737` (tree `60f338632`). The one before C46 is `u3-l7r2d` (tree `99d12454f`).
- **The C46 record is `inputs/u3/report_c46.md`.** It covers both rounds, the lead gates, every ruling (Q-1..Q-5,
  F-1..F-3, F-a), the nine port deviations, and the correction to design item 7: the legacy transport is
  umi-request over `fetch`.
  - The design's re-select deviation is **withdrawn**. `llm-wiki-view.tsx` now sends a left-panel select counter, which
    restores HEAD's and prod's clear-on-select behaviour, so the U14 entry for it is void.
  - Lead gate on `adcfc2d9d` (logs `build-wp17/u3-work/l7/c46b_lead/`):
    - jest red set == the known-red list at suite›test level, and all 6 C46 suites pass;
    - tsc == root A's 5 lines;
    - the ee-stub and handler-file gates hold, and Go is unchanged since round 1, when its wire tests were run;
    - name-status: 30 `A`, plus `M llm-wiki-view.tsx` (the import, plus the counter and wrapper).
- **The relocation-mutant rule** (memory `feedback_mutation_test_every_pin.md`, from prod R3) is applied. It binds
  later WP17 pin and mutant work too. Prod has the ack.
- **08n item 4 is closed** (`l7/lead/notes.md`): `chat_api.py:543-547` is unreachable in the lab, and
  `dialog_model_vision_capable` is unaffected (bit 1<<3 on both sides).
- The `l7/r2c` and C46 mutant scratch trees are deleted and their logs kept. The Neon setup is copied to the volatile
  `/tmp/claude-1000/s/355805172868/scratchpad/neon/` (`settings.json`, `neon_extract.py`, the r1/r2 briefs).

## Next, in order
1. **One Neon diff review of C46**, regular tier, with a cap of two rounds.
   - Scope: `git diff 99d12454f adcfc2d9d` only (web lab modules, pins, the Go wire-fixture tests,
     `llm-wiki-view.tsx`).
   - The hard-facts block carries: the design items 1-7 path; `report_c46.md` (its deviations, rulings and the
     transport correction); and the gates already observed.
   - Named questions:
     - (a) What happens when a save answer or a commit-detail answer lands after the user has switched page (stale
       invalidation, a stale `setQueryData`, a save to the old target)?
     - (b) Does the counter signal have a path that clears a version the user just picked, such as a graph-tab node
       click or a background refetch?
     - (c) Q-5's unasserted arguments.
   - Record the review as `review_c46_diff_neon_r1.md`, with the lead's verification.
2. **The rest of U3**, as in 08s item 2:
   - the browser smoke, built from a fresh bundle of the final tree. Its checks are listed in `report_c46.md` "For
     the browser smoke" and include F-a's paint question;
   - the U3-end bundle copy, including `docs/references/`;
   - the U14 L-section entries: 08s's list minus the re-select deviation, plus the verbatim AGENTS.md breaks
     (deviation 8);
   - removing the `web/node_modules` symlink before the merge commit;
   - then the diff review.

## Notes
- `AGENTS.md` in the main checkout has an uncommitted modification that predates these sessions and is not ours.
  Leave it alone.
