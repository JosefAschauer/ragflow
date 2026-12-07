# Lab handover 2026-12-07j → next lab session

Supersedes `handover_20261207i_lab_next.md`. Its "Facts settled from the prod port source" section stays binding.
So do the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m, in full.

## Done this session

- **U8 design: written, ruled on, reviewed.** The file is `prc267_go_plan_20261205/u8_design.md` on `prc267/go`
  (worktree `/home/jo/rf/ragflow_go-prc267u0`, not pushed).
  - `7fd77a571`: r1, the Fable planner's draft.
  - `8bfeaa0f4`: r1b, the lead's rulings (§6). It records two explorer sweeps:
    - no run-side reader of live quantization;
    - the reach of Binding 5;
    - prod's 10 s client timeout;
    - prod's impl ledger.
  - `5e32962f4`: r1c, sol r1 applied (§7, with `u8_sol_r1_findings.md`). The reviewer's verdict after its own checks
    was SHIP WITH FIXES. Round 1 of 2. No design r2: the fixes are local and checked in code, and the diff review
    covers them.
  - **Read order for the implementer:** §7, then §6, then §1-§5. A later section overrides an earlier one.
  - Amendments A1-A10 against PLAN. The ones that change PLAN text:
    - A1: the 10 s bound is on the route's wait, not on the converge;
    - A3: the shared PageRank helper's body is split, its behaviour unchanged;
    - A4: a new golden sub-unit, U8-G;
    - A5: `vision_quantization` leaves `visionRunKeys`;
    - A6 and A9: code 102 for the PageRank failure and the response-read failure;
    - A8: the PageRank write-back is a compare-and-set, with an A-B-A residual (§7 F1).
- **Register (main checkout, `spike/go-qdrant-rc1`):**
  - `31f0c7a0d`: the relay of RC-534's rename half, RC-535 and RC-543 recorded. It also settles 07h item 2:
    - RC-541 and RC-542 now say "not searched";
    - RC-544's `clientFoundRows` clause is checked: the lab DSN has none, `dao/database.go:331`.
  - `7b443b626`: RC-545 (prod's unconditional PageRank write-back; lab B through U8).
  - `93d41a6e5`: RC-546 (C, the syncer publish budget), RC-547 (C, a delete before the response read), and RC-545's
    A-B-A residual.
- **Relay (operator-approved 2026-12-07):** RC-535, RC-534's rename half and RC-543 are sent to prod. Prod
  acknowledged and queued them behind C3-F5b, and will send back a prod commit for each entry. When it arrives, set
  each entry's production status from it.

## Next (lab)

1. **U8 implementation.** One implementer agent (Opus) in the `prc267u0` worktree, briefed with:
   - a hard-facts block: the facts settled in the 07i handover, design §6 "Facts closed after the draft", and
     `qdrant-go` by container IP (`localhost:6333` is prod);
   - the design (§7 > §6 > §1-§5).
   Order (§6 "Order"):
   - U8-G's control run, plus one case per helper family. When a family cannot be cut, that family alone falls
     back, as §6 Q5 says;
   - the upstream PageRank tolerance pins d4 and d5, green on today's code;
   - U8-e, U8-a, the rest of U8-G, U8-b, U8-c, U8-d.
   The generator runs only on a `git archive` copy (`u7_c2_discriminator/gen.sh`), never on the live-mounted sidecar.
   Every pin is mutation-checked.
   Then the reviews (PLAN §6):
   - sol plus agy Neon on the diff, with one byte-identical brief;
   - then the single astra pass. U8 is on its list: U8-b and U8-c are concurrent code and a state machine.
2. **Operator decision, open: relay RC-545 to prod.** Its fix shape is in the entry. Do not relay without the
   operator's OK.
3. Then U9 (its design takes up RC-544 and R4's lock survey), U10, U12 → U11b → U11. U11's records include U8's
   recorded gaps: Q6 (a failed write-back is not repaired by a retry) and F1's A-B-A residual.

## Facts learned this session

- Prod's PageRank update on an absent text collection returns `False`, read in code, not run. `update`
  (`qdrant_conn.py:1870`) skips its schema checks when `index_exist` is false, then scrolls the missing collection.
  `_iter_scroll_points` has no existence guard, so the scroll fails; the error is caught and `update` returns
  `False`.
- Prod detects a PageRank change on the unlocked pre-read row (`dataset_api_service.py:1047`). The store call and
  the write-back (`:1110`) run after the locked save returns.
- `VisionName` does not check the id shape; `ParseVisionName` needs 32-hex ids (`vision_name.go:28-53`). The
  `IsVisionCollection` check is the `_vision` suffix only (`:118`).
- `installVisionFakes` has three callers: `visionFixture`, `fork_routes_test.go:652` and
  `fork_routes_integration_test.go:184`.
