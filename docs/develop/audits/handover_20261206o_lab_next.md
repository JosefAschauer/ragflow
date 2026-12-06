# Lab handover 2026-12-06o → next lab session

Supersedes `handover_20261206n_lab_next.md`. Every open item of 06n carries forward except item 1, which is done.
06n's "Facts learned" and 06m's "Facts and caveats" stay binding in full.

## Done this session

- **PLAN re-review of the three U0-S CHANGED rows** (R3, R20, U6; DESIGN §5.1 on `u0/revendor`). Commit `bee07f00c` on
  `prc267/go` (worktree `/home/jo/rf/ragflow_go-prc267`, docs only, not pushed).
  - Record: `docs/develop/audits/prc267_go_plan_20261205/u0s_changed_rows_rereview.md`. Review:
    `review_sol_u0s_rereview_r1.md` in the same directory, APPROVE WITH CHANGES; F1-F4 (Low, text) were verified and
    applied.
  - Verdict: no decision of D1-D7 changes. The PLAN §3 U0 exit check is closed for these rows.
  - D7 gained one bullet: Go's legacy-points delete fails the delete before the row transaction, on all three
    `forkrun.DropDatasetVision` callers. Prod at `de13f98db` appends the error after its row delete, and the error
    can be cut off behind a success answer. Go is the stricter of the two.
  - u4 §2: `probe_group_gc_indexes` is now its own generation-consuming row. The GC row gained `present=`.

## Next (lab)

1. **Register edit**: 06n item 2, unchanged. Re-check each `u0x_triggers.md` proposed sentence against code first.
2. **Rebase `prc267/go` onto U0**: 06n item 3, plus one new binding item from this re-review. The enrich double's
   `index_exist_strict` must journal the name it is asked. Q4 then needs:
   - the probe cell, which asserts that the probe names `…_gN_vision`;
   - its mutant: `vision_stamp` replaced by another generation for both GC calls, so the vision GC is skipped
     silently. A probe-only mutant is loud: `KeyError` at `artifact_enrichment.py:1918`.
3. **U7/U8 binding, carried over, optional docs unit**: 06n items 4-6, unchanged.

## Facts learned this session

- Go skips the legacy delete for a dataset that has no fork profile or no vision store (`purge.go:293-301`).
  Prod gates only on `DOC_ENGINE_QDRANT`. This is recorded, not a regression, and is not in the register.
- The prc267 worktree carries 148 uncommitted `vision_sidecar/` files: U4's trial vendor. Stage by explicit path only.
