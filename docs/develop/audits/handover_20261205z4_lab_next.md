# Lab handover 2026-12-05 (z4) → next lab session

Supersedes `handover_20261205z3_lab_next.md`. Its open items carry forward unless settled below.

## Done this session (docs, register and setup; no Go, vendor or manifest change, no deploy)

- **P-RC267 plan r3c approved by the operator** (2026-12-05). This is recorded in PLAN.md §7 (`b20d77cfc`).
  - The gaps in §7 bind the diff review: D7's status table and the lock-order survey, the `pendingVisionStamp`
    clears, and the fork-route-only PageRank port with its upstream-caller pin.
  - R1 is still blocked. The operator kept §3's default route: U1 onward is written and unit-tested on a **local,
    uncommitted trial vendor** of the step-4 files, then rebased onto U0 when R1's vendor commit lands. U0 does not
    take over R1's files.
- **Worktree:** `/home/jo/rf/ragflow_go-prc267`, branch `prc267/go`, created from `b20d77cfc`. CodeGraph is indexed
  there (`codegraph init`, 52 s). No code is in it yet.
- **Register:**
  - `cda1a264c`: prod's status relay for RC-485 and RC-488.
  - `9cb26d79b`:
    - **RC-496** (fork Python, pre-existing, Low, **D**): `delete_chunk_images` stops at the first page without image
      fields.
    - RC-485 records the R2-1a amendment.
    - RC-488 records U3 as committed (`8da920188`) and prod's S11 note.
    - sol r1 answered APPROVE WITH CHANGES, and F1-F4 were applied. Record:
      `audits/register_c3_relay_20261205/rc496_sol_r1.md`.
  - **Next free number: RC-497.**
- **Memory:** the Neon P-RC267 r3 data point is added to `reference_agy_neon_headless_review.md`. Prod was told.
- **Prod state (relayed 2026-12-05, checked in git):**
  - Nothing is in prod main. RC-417 (`8188b2d27`, `rc417/sideways-detector`), C3, C3-F5 Phase A and RC-472 are all
    held for one operator-approved restart.
  - C3-F5: U0 `73a32b6b2` and U3 `8da920188` are on `c3f5/guarded-deletes`. U4, the executor sites including F45
    (needed for RC-489), is next.
  - Prod will message when U4 merges and when RC-417 merges.

## Next (lab)

1. **Start P-RC267 implementation** in `/home/jo/rf/ragflow_go-prc267`, following PLAN.md §3:
   - Use one long-lived `implementer` agent (`feedback_lead_implementer_pipelining`). The lead designs the next unit
     while the implementer builds the approved one.
   - Order: U1 → U2 → {U3 → U4 → U5}, U6, U7 → U8, U9, U10. U12, U11b and U11 come after U0 and the reviews.
   - Write the pins first (§4, one pin per cell) and mutation-check each one.
   - Tests run only through `bash build.sh --test ./pkg/...`. See `reference_go_lab_test_from_worktree.md`
     (`GO_LAB_BUILD`, flock `.unit.lock`).
   - U1 (schema) needs no trial vendor. U2's golden binding reads the vendored path: build the step-4 trial vendor
     before U2's golden test, and keep it uncommitted (the re-vendor enumeration §1-§3: RC-267 step 4 `6a21c9db9`,
     RC-357 `59f92c557`, golden `rc267_vision_collection_name_golden.json`).
   - Every implementer brief opens with the hard-facts block and names the CodeGraph, Serena and impact rules
     (CLAUDE.md).
2. **Diff review** per unit group (§6): agy Neon and sol on a byte-identical brief in the same turn, then one astra
   pass on U7, U8 and U9. Include the §7 binding checks.
3. **R1:** still blocked until prod merges RC-417 into main.
4. **RC-489:** when prod reports C3-F5 U4 merged, plan the re-vendor unit (or attach it to R2).
5. The Phase 8 paid run needs the operator's OK.

## Facts and caveats

- The foreign 4-line `AGENTS.md` change is still unstaged and untouched in the main checkout.
- The register's state tally table is still stale (last updated at RC-444/445).
- `TaskDAO.DeleteIngestionTasksByDocIDs` (`dao/task.go:98-105`) has only test callers, so it is a deletion
  candidate. It is not registered.
