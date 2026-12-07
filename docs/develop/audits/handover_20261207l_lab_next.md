# Lab handover 2026-12-07l → next lab session

Supersedes `handover_20261207k_lab_next.md`. The following stay binding in full:
- the facts of 07k, 07j and 07i ("Facts settled from the prod port source");
- the binding facts of 07h, 07g, 07f, 07e, 07d, 07c, 07b, 07, 06o, 06n and 06m.

## Done this session

- **U8 diff review closed (two rounds, cap reached).**
  - Range: `5e32962f4..098477b58`.
  - The record is `prc267_go_plan_20261205/u8_implementation.md`, section "U8 diff review", on worktree
    `/home/jo/rf/ragflow_go-prc267u0`, branch `prc267/go`.
  - Review records `u8_diff_neon_r1.md`, `u8_diff_astra.md` and `u8_diff_neon_r2.md` are committed in `d1416abd8`.
  - Neon r1 (553 s): SHIP WITH CHANGES. Its pin gaps were confirmed by lead mutants: n1 (the lock pass drops its
    converge handle) and n3 (the row read has no call timeout) both survived at `098477b58`.
  - The pin round is commit `f5fcabe39`: tests and one test comment, NO production change.
    - Cells: P1/c16, P2a/P2b, P3 (e6 absent vs null) and P4 (sidecar e4 `kb=None`). c16 is a new id; the design
      numbers to c15.
    - Lead rerun at `f5fcabe39`: rc 0 with 216 PASS; n1 and n3 killed.
  - astra (146 s): SHIP WITH FIXES, with one Medium, verified in code. Two overlapping saves whose PageRank store
    calls both fail can restore a value no store call applied, and a resend then skips the store call.
    - Prod's unconditional write-back ends the same way, so this is not a regression.
    - Ruled, with the advisor: recorded, not fixed in U8. It needs per-dataset serialisation or an applied-value
      record. That is design work for U9's lock survey.
  - Neon r2 (415 s, pin diff): SHIP. Two Low test-hygiene notes were recorded as gaps, not fixed.
  - Production code is unchanged since `098477b58`, so the step 8 binary `build-u2adm/bin-prc267u8` (`be5f39a0d979fc41…`)
    still matches it.
- **Register (main checkout, `spike/go-qdrant-rc1`):**
  - `2ac772a9f` amends RC-545 with the two-failure interleaving above. RC-545's fix shape (the compare-and-set) does
    not cover it.
  - `7daea179f` adds RC-550 (prod relay: the G1/G2 transactions run without `connection_context`). Lab class D:
    neither function is vendored, and Go's `resetDocumentForRun` is a GORM `Transaction`. Prod acknowledged it
    (prod main `9c70f60e5`).
- **Corrected risk:** the 07k item "a panic inside `logForkVisionConvergeRecovered` escapes" was wrong. The function
  has its own recover, pinned by m7d.
- **Neon runs since 2026-12-07 (lab): 1 unit / 2 runs.** The quality notes are in `reference_agy_neon_headless_review.md`.
  Prod's three reported runs are complete (prod notice); the lab reported this one to the operator.

## Waiting on the operator

- **Relay of the RC-545 amendment to prod.** Prod has RC-545 queued with the compare-and-set fix shape, and the
  amendment shows that shape is incomplete. The earlier relay was operator-approved, so this one waits for an OK.

## Next (lab)

1. **Merge, deploy and lab smoke of U8**, per the ledger.
   - Read `reference_lab_go_binary_deploy.md` and the deploy preflight first; it counts running
     `artifact_enrichment` task rows.
   - Merge `prc267/go` (`d1416abd8`) as the ledger prescribes. Merge main into the branch first if it moved.
   - The `--api` binary is in `build-u2adm/bin-prc267u8`. Confirm its sha256 against the record before use.
   - The converge runs only where `forkVisionStoreOf` finds a vision store. Smoke one retrieval per test dataset and
     a settings save with a vision-quantization change. Scan the API and ingestor logs for
     `byte drift|traceback|panic` and `RC-357`.
   - Update the ledger checkpoint.
2. **Then U9.** Its design takes up RC-544, R4's lock survey and the RC-545 two-failure residual (serialisation or an
   applied-value record). Then U10, and U12 → U11b → U11. U11's records include Q6 and the A-B-A residual.
3. **Pending from prod:** a commit for each of RC-535, RC-534's rename half, RC-543 and RC-545. When one arrives,
   set that entry's production status.

## Open risks carried

- RC-545: the A-B-A residual (three saves) and the two-failure residual (2026-12-07 amendment).
- Q6/d8: a failed write-back is not repaired by the same request.
- The join waits after the PageRank call.
- The c1(a) mutant is killed by timing.
- A vector config that is not a JSON object reads `mismatch` where prod ends UNKNOWN. This is unpinned.
- The 0-rows WARN text "the newer value stays" is also logged when the row was deleted.
- Neon r2's two hygiene notes: `hangConvergeRowRead`'s cleanup order, and the `fmt.Sprint` nil compare.
- Neon r1 F3: `forkDatasetResponse` does not log its error. This is pre-existing.
- No implementer ran Serena.
