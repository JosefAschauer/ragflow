# U4 M3 diff, sol r1 dispositions (2026-12-09, lead)

Review: `../../review_u4m3diff_sol_r1.md`. Verdict: ACCEPT-WITH-FIXES. Codex alone said DO NOT SHIP, but the
merging reviewer showed that its two blocking paths (F1, F3) are pre-existing at the v1.1.0 parent and lie outside
the hunks. The hunks match D8 M3 exactly (Q1).

| F | Disposition |
|---|---|
| F1 | **Accept as a register item.** RC-160 item 4 was added on 2026-12-09: the leaver keeps the dataset-linked File grant. The decision belongs to RC-160 item 1 (operator), so D8's flip condition is not hit. The L29 M3 bullet cites RC-160 (fix round). |
| F2 | **Record, NIT.** The by-id path trims the stored role; the SQL does not. Only a padded role is affected (on MySQL, leading spaces only), and the team arm behaved the same way at the parent. No change. |
| F3 | **Accept as a register item:** RC-609 (C), `loadDatasetNames` without a dataset check. Upstream, pre-existing. |
| F4 | **Accept.** The L29 bullet adds the canvas-dependency reach and the retained File grant (fix round). |
| F5 | **Accept.** Shape s5 (a valid owner row in the user's own second tenant) and a by-id case with that identity tenant are added, plus three mutants: identity tenant, any tenant, and the SQL tenant join (fix round). |
| F6 | **Accept.** A canvas→dataset dependency pin with a member-owner control (fix round). |

Fix round: the implementer adds one commit on top of `a8a27c49d`. The review cap allows a round 2; the lead checks
the fix commit's evidence and decides whether round 2 is needed.
