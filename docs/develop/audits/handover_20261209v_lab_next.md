# Handover 2026-12-09v (lab session): cite check done; next is U14-D

Supersedes 09u. **Read 09t and 09u first**; everything they list as open still applies (web jest symlink, `AGENTS.md`
unstaged, 09o carried items, the operator's U10 answer, next register number **RC-617**, Neon out until about
2026-12-12 23:00Z). The wp17 tip is still `3bc93af1a`.

## Done this session
- **Cite-check script:** `PLAN dir/inputs/u14/cite_check.py`, with record `report_cite_check.md` and two outputs,
  `cite_check_{scoped,all}_3bc93af1a.md`. PLAN dir is `docs/develop/audits/wp17_merge_plan_v110_20261207`.
  - There is also a third output, `cite_check_leftovers_3bc93af1a.md`: cite-shaped text the table misses. None of it
    names a changed file.
  - The lead checked it against git content: all five SHIFT rows match, a sample of SAME rows is identical, and both
    TOUCHED rows sit on real hunks. The advisor's review led to three parser fixes and a rewritten U14-V check.
  - **Review route:** the U14-D sol brief names `cite_check.py` and its outputs, so Codex reviews them in the same
    run as U14-D.
  - Correction to the `2d69b7c20` message: the `fork_mode_wiring_test.go` +108 shift is U14-T's (`71a56c403`,
    `c2aabebc2`), not U4's.

## Next: U14-D, plus these items from the cite check
- **L108:**
  - `fork_mode_wiring_test.go:304` → `:412`;
  - `ingestion_service.go:1227,1284` → `:1223,1280`;
  - `:1149` → `:1145`.
- **L108 R09 (`:4979-4980`):** the `:2710-2711` comment is TOUCHED by U14-C. Record that U14-C corrected it, and drop
  `:2605-2606` from the claim. That cite itself is SAME.
- **L29 `:2072`:** `policy.go:537-576` is TOUCHED by U4 M3 (11 lines inserted at `:538`). Re-read it at the code as
  part of item 6.
- **New, outside the edit list: L24 `:1354-1355`.** Change `ingestion_service.go:1777` → `:1773`, and `:1801-1816`
  → `:1797-1812`.
- **No `environments.go` line is cited**, so no doc change is owed for it.
- Then do U14-D as in 09t and 09u. Its sol brief also covers U14-C (`b69712df5`, `3bc93af1a`).
- **U14-V:** use the four-step check in `report_cite_check.md` "For U14-V". A rerun alone maps every line U14-D
  edits SAME by construction, so it is not a gate.
