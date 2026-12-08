# Handover 2026-12-08v (lab session): N1-N3 closed (C46 unit d, test-only); next is the rest of U3

Supersedes 08u. Read 08n for everything this file does not replace ("Binding carried forward", the snapshot recipe,
the index danger, the web gates). 08u "Open with prod" and "Notes" still hold.

## State
- **The merge is still uncommitted** in `/home/jo/rf/ragflow_go-wp17` (HEAD `72032afa8`, MERGE_HEAD `43ee1ef65`).
  - Working tree == index == tree **`a8806fc13`** (`a8806fc139e939ea9749b7f85cdd72c28573332d`) = **`refs/wp17/u3-c46d`
    (`cbe352275`)**.
  - Earlier snapshots: `u3-c46c` = `25d86a3b0` (tree `ddc7d3a6d`), `u3-c46b` = `0b0731e38`, `u3-c46` = `6d3fa0737`.
- **N1-N3 closed** (U3 DONE states this).
  - The record is `inputs/u3/report_c46.md`, section "Unit d". The brief is `l7/brief_c46d.md`, the implementer logs
    are in `l7/c46d/` (27 mutant logs in `mut/`), and the lead gate is in `l7/c46d_lead/`.
  - The lead re-ran full jest (red set == the known 32 at suite›test level; all 6 C46 suites pass, the detail-content
    suite went from 30 to 35 tests). tsc's error lines are identical to `c46c_lead`'s.
  - No review round on unit d. The U3 diff review covers the new pins (`review_c46_diff_neon_r2.md` binding).
- Register: nothing new. The next free number was RC-578; check it first (the 08u numbering rule).

## Next, in order (08u item 1 = 08s item 2 = 08n items 4-5; complete list)
1. **The browser smoke**, from a fresh bundle of the final tree:
   - the VLM picker, the fork settings headings, the single Save in the upstream create dialog, and the C46 history
     sheet;
   - from `report_c46.md`: "For the browser smoke" (round 1), F-a's paint question, and round 3's additions: F2c's
     editor text after Back to a cached page (Q-1), and no frame showing the new page with the old version badge.
2. **The open reach checks:** the `chat_api.py:543-547` reach check and the `dialog_service.py` UNCLEAR item. Both
   come from 08n item 4: grep the Go code and the vendored sidecar for readers that compare a saved chat
   `model_type` against `'vision'` (the save body now carries `vlm`), unless U1's "`vlm` consumers" item already
   covers that path.
3. **The U3-end bundle copy**, including `docs/references/`. Delete `l7/r2c/` (about 1.7 GB) if it is still there.
4. **The U14 L-section entries** go into `go_lab_rebase_prompt.md` in the merge commit:
   - 08s's list, without the void re-select deviation;
   - the verbatim `web/AGENTS.md` breaks (report_c46 deviation 8: the raw `<button>` in `version-history-item`, the
     hex diff colours, and the inline `onOk`/`handleClick`).
5. **Remove the `web/node_modules` symlink** before the merge commit.
6. **Then the U3 diff review.**
