# Handover 2026-12-16a (lab session): U7 deploy plan reviewed in two rounds and folded; V1-V3 done; next the window

This replaces 15m. The next free register number is **RC-775**. The 12c rules still apply:
- scripted steps;
- Sonnet for coding agents;
- Terra or Sol for round 1, Neon for round 2.

The operator said "Proceed" over 15m's STOP. At 16a start, `daily_budget.py` said ok: day 4, weekly 66 %, headroom
+15.8. Run it again before every launch.

## Done this session

- **Plan:** `audits/rc649_u7_deploy_20261216/plan.md`, units V1-V8, with each unit's named failure state.
  - Terra r1: REWORK with 10 findings, all folded (`plan_review_terra_r1.md`).
  - Neon r2: DO NOT SHIP (`plan_review_neon_r2.md` and its brief). The lead verified each finding and folded it; the
    round cap is reached.
  - The fold sections at the end of `plan.md` record what changed and the remaining risk.
- **The A-F rescope (R2-F1, lead-verified).**
  - An API re-parse clears the compiled rows before the compile (`document_parse.go:181-185`), so `StaleIDs` is empty.
  - So the stale-repair `D, C` pair cannot be reached on the lab through the API. It stays pin-only (U7b P2/P6/P8).
  - A-F now checks only the fork completion's in-transaction `doc_completed`.
- **V1:** trunk was merged into `rc649/u7` as **M = `4f5afaead1`** (worktree `-u7`). The non-docs diff to `3890c2615b`
  is empty.
- **V2, at M** (evidence `ragflow-go-lab/build-wp17/u7deploy-evidence/v2/`, copy in `v2_summary.txt`):
  - unit tier: 9/9 touched packages ok;
  - mysql tier: 7/7 ok;
  - the e2e-tag compile of `ingestion/task`: ok.
  - Every FAIL line is in `internal/deepdoc/native`: 43 per run, from the runner's native suite with missing gitignored
    testdata. U7 does not touch it.
- **V3:** T6 `TestRC653S8_StatusEventsReconcileOnQdrant` PASS, both subtests, no SKIP (`v3/t6.log`).
- **V7 sampler:** `v7_sampler.sh` and `v7_holds.py`, run as root and read-only.
  - c0: idle, 0 holders.
  - c1: a 5 s hold, reported [4.95, 5.48].
  - c1b: a 3 s hold, reported [2.92, 3.86], `rows_modified` 0, query visible.
  - `trx_started` has 1 s resolution, so the plan uses bounds.
- **Register:**
  - **RC-774** (prod C, lab D provisional: dataflow debug binds the default embedding first), `7748a55190`;
  - **RC-773** prod class C (relayed), `a91f78311d`. RC-773 is now settled on both sides.
- **Lab DB (read-only, 16a):**
  - orphan queue rows 0; backlog and inflight 0;
  - 7 kc rows of deleted datasets (record only);
  - `golab` has no `PROCESS` grant, so the sampler uses root.

## Checked after the commit (advisor)

- **R2-F1 by call path.** `clearParseResults` (`document_parse.go:~470-560`) has no fork exemption:
  - the `forkGuard` admission and purge run first;
  - then `deleteCompiledProducts` runs whenever the compile store exists, and `deleteFinalCompiledProducts` after
    bump 2.
  - A COMPLETED document is re-parsed only with delete (`Ingest` skips COMPLETED documents without it).

  **So the design's OQ-U7-1 premise does not hold on the API re-parse route.** That premise is that a fork
  completion with stale rows is "the common case". Stale ids arise only when old rows survive into the compile: a
  redelivery, or a non-COMPLETED document re-run without delete. **For the operator:** (b′) is still correct, but it
  covers a rarer case than the design said. The design-record correction (`rc649_u7_design_20261214.md`, OQ-U7-1 row
  and B8) is still to do. It is a correction, not a code defect.
- **V2 SKIPs:** no U7 pin skipped. The two kc-related SKIPs (`TestMigrateKnowledgeCompileQueues_Integration` and one
  more in dao) are pre-existing and DSN-gated (`RAGFLOW_TEST_MYSQL_DSN` unset); U7 does not touch them.
- **`v5_window.sh` after the R2-F4 rewrite: steps 1 and 4 dry-run, read-only.**
  - `act=0 enr=0 dirty=0 ob=0 oi=0`; the 31 `artifact_enrichment` rows are at progress −1, so `enr` counts 0.
  - A failing `SQLR` inside `$(…)` exits only the subshell; the `num` check after each capture stops the window on the
    empty value. Bare `SQLR` calls (the DELETEs and the orphan saves) stop the main shell.
  - Steps 2, 3 and 5-7 have **not run**.
- **Review state:** round 2 ended DO NOT SHIP, and the lead's fold has had no re-review; the round cap is reached. By
  the cap rule the operator decides between running the window with these recorded gaps and another round.

## Next, in order

0. Get the operator's decision on the review cap (above). Without an answer, the default is to run V4/V5: they are
   unchanged in substance by R2 except for the script hardening, which is dry-run checked.

1. **V4.** Trunk moved after M: `7748a55190`, `a91f78311d` and this handover's commit, all docs.
   - Merge trunk into `rc649/u7` again, check the non-docs diff to `3890c2615b` is empty, then ff trunk to it.
   - Build with `wp17run.sh build --go` from the main checkout, copy the binary into `build-wp17/bin-rc649u7`, and
     check the `bin` mtime and LLD 20.
   - Run the help for `--api --ingestor --admin --migrate`.
2. **V5.** Run `TIP=<merge> bash audits/rc649_u7_deploy_20261216/v5_window.sh <sha256>`. It does:
   - the dump;
   - the stop;
   - the in-window orphan check;
   - the install;
   - `--migrate -f /ragflow-go/lab-conf/service_conf.yaml`;
   - the counter check;
   - the start;
   - the in-container sha and state checks.

   Its rollback steps are in the plan.
3. **V6 and V7 together.** The A-T, A-D and A-F scripts are **not written yet**. Write them from `plan.md`
   "Acceptance", on the `rc649_acceptance_20261212/lib.sh` helpers (stub v2 with the default removed). Run
   `v7_sampler.sh` across every batch. Then run `rc736_smoke.sh` and the log scan.
4. **V8.**
   - Ledger entry and register: RC-649 U7 FIXED in lab, with the pair pin-only.
   - RC-767: per V7. Fixture holds are a lower bound only. The trigger stays armed until the operator OKs a real
     `music` measurement, which would use paid models.
   - Then T6 is done (V3), and RC-383 is next.

## Carried

- RC-68's deferred live checks at the P-SYNC syncer deploy.
- RC-748 and RC-749: their prod classes are still to come.
- RC-771's lab residual, not read.
- The optional U7d D3 mutant.
- Merged worktrees can be removed: the 14u list and `-rc68r1`. `-u7` stays until V4.
- MEMORY.md compaction is due.
- The operator's `AGENTS.md` change stays unstaged.

## Notes

- Neon r2: 496 s, exit 0, using the `settings.json` read rules for the main tree, `-u7`, the evidence dir and the
  scratchpad. The scratchpad is volatile; the brief is copied into the plan dir.
- opus/medium was enough for this lead work.
