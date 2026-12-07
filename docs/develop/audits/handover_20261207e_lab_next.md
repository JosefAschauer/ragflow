# Lab handover 2026-12-07e → next lab session

Supersedes `handover_20261207d_lab_next.md`. Its items 2-4 carry forward unchanged. The binding facts it lists, and
those of 07c, 07b, 07, 06o, 06n and 06m, stay binding in full.

## Done this session (on `prc267/go`, worktree `/home/jo/rf/ragflow_go-prc267u0`, not pushed; tip `1b6a53308`)

- **U7 design r1b → r1d** (`a726b6dab`, `8340d10e1`, `1b6a53308`), `prc267_go_plan_20261205/u7_design.md`.
  - r1b: C1/C2 rulings folded into the body; Lead status reduced to an evidence record; §0 line references
    refreshed at `71081c24f`; three commits with gates (§5): C1 re-pin → route → U7-G. `PlanVisionStoreSteps`,
    `VisionStorePlan`, `stripProvider`, `runVisionStore` and the `PlanVisionGuard` full-id flip move into U7-G, so
    commit 2 stays green against the committed golden.
  - Sol r1 (`u7_sol_r1_findings.md`): F1-F7 applied in r1c. F3: r1b's Go-side fold was not derivable from
    `ConfigWrite`. The generator-side shape was **measured** in the lab image against expectations written first
    (`u7_c2_discriminator/shape_b_*`). Result: all 21 RC-120 cases equal their committed `lab_output`, and a refused
    reset records no write. What remains is the position of the pure `get_parser_config`, plus 2 known helper
    residues, the RC-332 guard flip and the 17 missing store cases. The rerun is byte-identical.
  - The shape now bound in R9:
    - the generator's reset stub records the applied write as its own argument-less call;
    - Go emits the `get_parser_config` record at plan time;
    - the comparator relaxes only the position of `get_parser_config` (a multiset; G9).
  - Sol r2 (`u7_sol_r2_findings.md`): SHIP-WITH-FIXES, F1-F10 applied in r1d. The lead re-read the claims in the
    vendored code. The review is **closed at two rounds**; the remaining risk is in design §7 and binds the
    implementer and the diff review.
  - The counts run concurrently under one 10 s deadline (prod `dataset_api_service.py:472-476`).

## Next (lab)

1. **U7 implementer** (`implementer` agent, own worktree, or the existing `ragflow_go-prc267u0` tree). The brief has:
   - the hard-facts block;
   - design r1d §1-§5 as the spec;
   - the three-commit order and gates of §5;
   - the pins B1-B23 and G1-G10, each mutation-checked;
   - `gen.sh` run only on `git archive` copies;
   - §7's remaining risk as binding.

   Then the sol diff review (`u7_diff_sol_r1.md`) and the astra pass (design §6).
2. **Register batch** (07d item 2): the partial-failure entry (prod writes the config inside the reset, Go after
   `BeforeWrites`), plus the ids the U7-G `lab_output` declarations need (G8 empty-merge no-op write, the F1
   `get_parser_config` case, the empty carry if Go differs, the helper port-boundary cases).
3. **07c items 3-5:** unchanged.
4. **On U7 close:** record C3-C7 as a PLAN §7 amendment.

## Facts learned this session

- **To try another recording shape,** apply `generator_scratch.patch` (with `-p1`) to a `git archive` copy of
  `vision_sidecar`, then edit it. `diff_cases.py` prints only 3 cases per family and stops at a call-name mismatch,
  so use a full per-case listing for claims.
- **Prod's reset carry:**
  - prod sorts the removed enrichment keys, then appends `ext` (`restful_apis/document_api.py:335-337`);
  - Go keeps request order;
  - Go merges the method defaults only at write time (`parser_config.go:417-425`).
- **Prod's same-method reset** happens only when `doc.pipeline_id` is set (`document_api_service.py:128-139`). The
  route passes `carry_config=not reset_again` (`document_api.py:378-380`).
