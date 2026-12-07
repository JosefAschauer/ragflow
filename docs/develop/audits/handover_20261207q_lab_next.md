# Lab handover 2026-12-07q → next lab session

Supersedes `handover_20261207p_lab_next.md`. These stay binding in full:
- 07p's "Next" items 2 and 3, and its "Waiting on the operator";
- 07n's "Open risks carried";
- the facts of 07p, 07o, 07n, 07m, 07l, 07k, 07j and 07i;
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

**U10 is designed, reviewed, implemented and closed.** It is on worktree `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`, tip `2cabbe2aa`. It is not deployed; the deploy is U12.

**Design.** The record is `docs/develop/audits/prc267_go_plan_20261205/u10_design.md` r1.
- The lead amended r0 to r0.1 (`0a9ae1c72`) after an advisor pre-check:
  - CodeGraph impact, which found one extra fixture site;
  - codec parity with prod (identical regex and shared golden);
  - I2 in both directions;
  - E5 (the `ColumnMaps` text);
  - a new question Q4 (is an imported gN dataset settled?).
- A read-only probe compared every strict column map with prod's schema. The only drift is `knowledgebase.vision_generation` (RC-554).
- Neon design r1 (`u10_design_neon_r1.md`): APPROVE WITH CHANGES, 5/5 findings valid. Folded into r1 (`da2ed8eba`):
  - one strict generation parse G (`colReader.int64` coerced NULL and `""` to 0);
  - I2 (c)-(e);
  - Q4 settled, with no code change;
  - pins U10-U12.

**Implementation.**
- Commits: `38f456a08` (code and pins), `c38c1fbcf` (record), fix round `dc237a4b4` (tests only), `aa5486603` (record), `e9554aca6` (diff review record).
- Production changes are in `labdata/` only:
  - `rowVisionGeneration` (G);
  - `Stores(generations)`;
  - E3, where the snapshot reads its own rows;
  - E4, which reads `e.tables`;
  - I1;
  - `checkVisionCollections` (I2 a-e), placed in `plan()` before any write.
- Lead-verified: the labdata package passes 123/123 (baseline 104). The implementer killed all 23 design mutants plus M19, M19e and M20. The lead re-ran M14 and M20 itself.
- Neon diff r1 (`u10_diff_neon_r1.md`): SHIP with 5 notes, all valid.
  - The two multi-dataset mutants that survived were fixed in the fix round.
  - The E4 lax parse is recorded as equivalent at the run level.
- Neon diff r2 on the fix round (`u10_diff_neon_r2.md`, 202 s): SHIP, every r1 note resolved, no new findings. The review cap is reached.
- Lead checks the advisor asked for:
  - the `manual`-tagged files compile (`-list` with `RAGFLOW_GO_TAGS=manual` lists the three manual tests, and labdata prints `ok`);
  - M06's kill is confirmed from its rerun log (RUN 123 / FAIL 2).
- **Journal correction.** My first "no journal" search covered only /home/jo and /tmp, and it was wrong. The real state directories are under `/mnt/backup/ragflow-go-lab/exports/*.state`.
  - `2026-10-10-prod3d` was rolled back.
  - `2026-10-11-prod4` was imported (phase2 done) and never rolled back. Its export lacks the column.
  - So after U12, the tool refuses a rollback or resume of the prod4 import.
  - Recorded decision (`u10_diff_neon_r1.md`): no compatibility branch. If a tool rollback of prod4 is needed, run it with the pre-U12 build before U12. After U12, the way back is a fresh export and import, or a lab reset. **This is a U12 input.**

**Register** (main checkout, `5258ea611`): RC-554's lab status is "fixed on `prc267/go`, lands on main with U12". Two caveats: value formats were not checked, and no import from prod has been run.

**Neon runs since 2026-12-07 (lab):** U10 design r1 and diff r1 are added. The quality notes are in `reference_agy_neon_headless_review.md`. The 3-run reporting window is long past.

## Next (lab)

1. **U12 deploy** (PLAN U12 row). U0-U10 are now all closed on `prc267/go`. Preflight:
   - 0 RUNNING ingestion tasks;
   - 0 running `artifact_enrichment` task rows;
   - a MySQL backup.

   Then stop, `--migrate`, swap the binary and the sidecar bytes, start, run a retrieval smoke per dataset, and scan the logs. The merge of `prc267/go` into the main checkout goes with it.

   Before the deploy, settle one more U12 input: does anyone still need a tool rollback of the prod4 import (see "Journal correction" above)? If yes, it runs with the current build before U12.
2. Then U11b (the gN e2e) → U11 (records). U11 carries the residuals of 07p, plus U10's run-level-equivalent E4 lax-parse mutant (it needs no action, it is a note only).
3. **Pending from prod** (unchanged): commits for RC-535, RC-534's rename half, RC-543, RC-545 and RC-553.

## Waiting on the operator

- The relay of the RC-545 amendment to prod (unchanged since 07l).
- `AGENTS.md` in the main checkout has an uncommitted 4-line change that this session did not make. It was left unstaged.
