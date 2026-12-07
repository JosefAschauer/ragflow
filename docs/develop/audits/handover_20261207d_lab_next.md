# Lab handover 2026-12-07d → next lab session

Supersedes `handover_20261207c_lab_next.md`. Its items 3-5 carry forward unchanged. The binding facts it lists, and
those of 07b, 07, 06o, 06n and 06m, stay binding in full.

## Done this session (on `prc267/go`, worktree `/home/jo/rf/ragflow_go-prc267u0`, not pushed; tip `71081c24f`)

- **U6-DIFF-01: CLOSED (`2c17a84ee`).**
  - Both U6-R2-03 pins now cancel the request right after the row transaction's commit. The helper is
    `testutil.CancelAtCommit` (`internal/ingestion/testutil/commit.go`), which wraps the test connection pool. Each
    pin also asserts that the cancel fired. Test-only: no production change.
  - Mutants M36 and M37 (an entry `ctx.Err()` check in either drop) are killed; M25 and M29 are still killed.
  - Unit run: 31 `ok`. Sol review `u6_diff01_sol_r1.md`: SHIP (R1-01, cosmetic, fixed). Recorded in
    `u6_implementation.md` §9.
- **U7 C1/C2: RULED** (`ce1903dd2`, `7840ffcf0`, `71081c24f`). Everything is in `u7_design.md` "Lead status"; the
  artifacts are in `u7_c2_discriminator/`.
  - C1:
    - Only `update_document` drifted (`ae97ba30…` against the pin `9542bc59…`); every hunk falls after
      `UpdateDocumentReq(**req)`.
    - `check_routes` passes when re-pinned, and `test_canonical_validate` goes from 1 failure and 24 errors to 31
      OK. The re-pin is sound.
  - C2:
    - The control reproduced the committed golden byte for byte.
    - The tip, re-anchored in scratch: 756 of 809 cases equal, 36 differ, 17 missing (the store helper).
    - Effect test `check_b.py`: the route is 27/27 class (b), and the RC-120 rule retires. The `update_chunk_method`
      helper has 3 residues, all on the default-argument path. The vision guard case is U7's own change.
    - No `PlanDocumentPatch` change; PLAN D8 does not fire.
  - Placement: the harness work **folds into U7** as U7-G, the green gate (C1 re-pin first, then U7's route work,
    then U7-G). It does not land as a predecessor.

## Next (lab)

1. **U7 design r1b:** fold the Lead-status rulings into the body of `u7_design.md`.
   - §1, the golden bullet: U7-G starts from `u7_c2_discriminator/generator_scratch.patch` and adds
     `_vision_change_decision`.
   - The commit order: C1 re-pin → route → U7-G.
   - The U7-G bindings: a two-reset-branch case; helper cases driven with the route's arguments (Go
     `planChunkMethodUpdate`); the stale generator texts; `check_b.py` on the result.
   - Retire §2 C1/C2's "predecessor unit" text, and record C3-C7 as a PLAN §7 amendment when U7 closes.
   - Then the U7 sol pass (design §6), the implementer, the sol diff review and the astra pass (PLAN §6).
2. **Register batch** (07c item 4), plus a new entry: on a reset PATCH, prod writes the config inside the reset,
   while Go writes it after `BeforeWrites`. The partial-failure states differ and the golden cannot see them. Go's
   convergence is pinned at `fork_rc120_test.go:99`; prod's is read from the code only.
3. **07c items 3-5** unchanged: U8, U9, U10, then U12 → U11b → U11; the register follow-ups; the open Go questions.
4. **Operator information (not a gate):** at U7-G the document golden cases change call shape (27 route and 8
   helper cases). The writes and final states on the route are unchanged.

## Facts learned this session

- **The fork-settings generator runs offline in the lab image:** `u7_c2_discriminator/gen.sh <sidecar dir> <out>`.
  Run it on a `git archive` copy, never the live-mounted checkout.
- **The golden's recorded `DocumentService.update_parser_config` call carries no arguments.** Compare writes by
  `stored_after`.
- **`docRecorder` (`internal/forksettings/golden_test.go:362-415`) produces Go's call records**, not the planner.
  A call-shape change there is test-only.
- **The golden replay never runs `meta_fields` or the rename.** The anchors check only their position, so RC-121
  ordering has to be pinned in Go tests (`fork_rc120_test.go`).
