# Lab handover 2026-12-07p → next lab session

Supersedes `handover_20261207o_lab_next.md`. The following stay binding in full:
- 07n's "Open risks carried";
- the facts of 07o, 07n, 07m, 07l, 07k, 07j and 07i;
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

**U9 implemented, reviewed and closed** (worktree `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`, tip
`2cf43b2fe`). Not deployed: the deploy is U12, per PLAN D4. The record is
`docs/develop/audits/prc267_go_plan_20261205/u9_implementation.md`.
- **Commits.**
  - S1 `10f451c0d`, S2 `fd80d5073`, S3 `f3070d7a7` and S4 `2fd4b3224`, plus gofmt `186ac2e73`.
  - The lead added the P13 seam in `a90447822`: `runStamp`, which is pinned and kills its mutant.
  - r1 fixes: `9a1b16c8c` (pins) and `928f65d7e` (record).
  - Review records: `f4dc542df` and `8922daaa0`.
- **Reviews.**
  - astra S2/S3 (`u9_diff_astra.md`) found nothing. No §3.2 cell is reachable with a different outcome, and there is no L18 cycle. The lead re-read the rollback-before-`markFailed` claim.
  - Neon r1 (`u9_diff_neon_r1.md`) was SHIP WITH CHANGES. All 6 findings were lead-verified valid and fixed or recorded.
  - Neon r2 (`u9_diff_neon_r2.md`) was SHIP. The review cap is reached.
- **Lead decisions.** These are in the record's "Lead decisions" section.
  - P13 is pinned at the `runStamp` seam. The run-level bypass stays unpinned: there is no `Runner` interface, and none is added only for a test.
  - P23b's `RowsAffected` mutant is equivalent. The `BeforeUpdate` hook stamps `update_time`, so every update affects one row.
  - `enrichmentRulesVersion` stays 5. S4 only adds a refusal, so no failed row needs the re-run.
- **Evidence trap, caught by Neon r1 and fixed.** The implementer's first post-S4 `-count=20` flake runs used `-run` regexes that matched no test. The lead re-ran them at `928f65d7e` with `-v` and real names: 60/60 and 120/120 RUN with 0 FAIL. All six touched packages are `ok`.
  - Lesson: a flake or repeat claim must show the `=== RUN` count. An `ok` from zero tests is not evidence.
- **Residuals carried to U11's records:**
  - the P13 run-level bypass;
  - the W4-class enrichment-generation overwrite (`rearmRow`, `Finish(Requeue)` and `release` overwrite an enrichment row's `vision_generation`, so the purge read can miss an intermediate generation);
  - the §3.2 W4 residual;
  - RC-493 (07o).

**U10 enumeration and design r0** (`2cf43b2fe` on `prc267/go`): `u10_enum.md` (explorer) and `u10_design.md` (r0, **unreviewed**).
- The lead checked these facts:
  - `visionCollection` hard-codes g0.
  - `colReader.done()` refuses unknown columns.
  - `entity.Knowledgebase.VisionGeneration` exists.
  - The snapshot's `SELECT *` compares every column.
- **Prod already has `knowledgebase.vision_generation`** (read-only probe; all 26 datasets at 0). So the lab-data import refuses every current prod export. This is registered as **RC-554** (lab B, rides with U10).

**Register** (main checkout):
- **RC-553**, `f2d3406a6` (prod relay, lab D): the `test_qdrant_conn.py` lexical stub uses a randomised `hash()`, which causes a collision flake. The prod session has acked it.
- **RC-554**, committed with this handover.

**Prod relays:**
- The C3-F5b twin-check answers were acked by prod. Prod's Neon r1 fixes (`8c33eedc4`) are in the Python-only gate, with no Go twin.

## Next (lab)

1. **U10 design review.** Neon, with §0 of `u10_design.md` as the hard-facts block. Its open questions Q1-Q3 go in the brief. Then one implementer in `/home/jo/rf/ragflow_go-prc267u0`: pins U1-U9, mutation-checked, `labdata` package tests through `go-lab-test.sh` with `-v`, and RUN counts shown. Then the diff review (Neon), and RC-554's lab status once it lands.
2. Then U12 → U11b → U11. These are unchanged from 07n Next 3. U11's records carry the residuals listed above, plus Q6, the A-B-A residual, U8's deferred smoke items and RC-545's residual.
3. **Pending from prod:** a commit for each of RC-535, RC-534's rename half, RC-543, RC-545 and RC-553. When one arrives, set that entry's production status.

## Waiting on the operator

- The relay of the RC-545 amendment to prod (unchanged from 07l).
