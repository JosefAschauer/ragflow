# Handover 2026-12-08u (lab session): C46 diff review closed (Neon r1 + fix round 3 + r2, cap reached); next is the rest of U3

Supersedes 08t. Read 08n for everything this file does not replace ("Binding carried forward", the snapshot recipe,
the index danger, the web gates).

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  - Working tree == index == tree **`ddc7d3a6d`** = **`refs/wp17/u3-c46c` (`25d86a3b0`)**.
  - Earlier snapshots: `u3-c46b` = `0b0731e38` (tree `adcfc2d9d`), `u3-c46` = `6d3fa0737`.
- **C46 is done.**
  - Records:
    - `inputs/u3/report_c46.md` (rounds 1-3, every ruling);
    - `review_c46_diff_neon_r1.md` (SHIP WITH CHANGES, 4/4 lead-verified);
    - `review_c46_diff_neon_r2.md` (SHIP, cap reached).
  - Round 3 fixed:
    - F2: the version is cleared during render, not in an effect. This was a C46 regression; its pins were red first.
    - F4: the `/documents` pin.
    - RC-576 (class B): the late-save guard.
  - Lead gate on `ddc7d3a6d` (`l7/c46c_lead/`):
    - jest red set == the known 32 at suite›test level, and all 6 C46 suites pass;
    - tsc == root A's 5 lines;
    - ee-stub, handler, Go and `llm-wiki-view.tsx` are unchanged.
- **Register:** RC-576 (B, lab FIXED in C46, production carry-over written; commits `cece22848`, `e0782f018`).
- **Register numbering, agreed 2026-12-08 with the other lab session (`ragflow-go-88`):**
  - That session writes the prod-relay entries; this one writes the WP17 findings.
  - Before assigning a number: `git log -1 -- docs/develop/production_bug_register.md`, then grep for the highest
    RC. `git diff` the register before staging, and commit right after the edit.
  - The next free number was RC-578.
- The Neon setup for this unit is in `inputs/u3/c46_diff_r1/` (`settings.json`, brief) and `c46_diff_r2/`. Copies of
  the scratch setup sit in the volatile `/tmp/claude-1000/s/910612419293/scratchpad/neon/` (`neon_extract.py`).
  - The first r1 run hit a Neon 429 quota error after 60 s; a rerun after the reset worked.

## Next, in order
0. **Close N1-N3** (`review_c46_diff_neon_r2.md` "End of the review cap"). This is test-only, for an implementer,
   in `wiki-history-detail-content.test.tsx`; each mutant must go red. Do it before the U3 diff review, so that
   review's first round sees the new pins.
   - N1: profiled single-key reset cases (slug, `page_type`, counter);
   - N2: R2 asserts that the dialog closes and Commit/Cancel disappear after B's save, plus the cleared-ref mutant;
   - N3: two documents, exact `ids`, and no `/documents` read without `source_doc_ids`.
   Snapshot it as `u3-c46d`. U3 DONE must state "N1-N3 closed" or "operator-waived".
1. **The rest of U3**, as in 08s item 2:
   - **The browser smoke**, from a fresh bundle of the final tree. Its checks are in `report_c46.md`: "For the browser
     smoke" (round 1), F-a's paint question, and round 3's additions: F2c's editor text after Back to a cached page
     (Q-1), and no frame showing the new page with the old version badge.
   - The U3-end bundle copy, including `docs/references/`.
   - The U14 L-section entries: 08s's list minus the re-select deviation, plus the verbatim AGENTS.md breaks
     (deviation 8).
   - Remove the `web/node_modules` symlink before the merge commit.
   - Then the U3 diff review.

## Open with prod
- RC-576 is live in prod (`ragflow_p1` `use-commit-artifact.ts:60-63`). The production carry-over is in the register
  entry. The prod session was notified by message (2026-12-08), together with the memory notice for
  `reference_agy_neon_headless_review.md`. The prod fix is for prod and the operator to decide.

## Notes
- `AGENTS.md` in the main checkout has an uncommitted modification that predates these sessions and is not ours.
  Leave it alone.
- This session appended to `report_c46.md` once through a shell heredoc. The content was checked; use Edit/Write for
  docs.
