# Handover 2026-12-13j (lab session): RC-710 built, reviewed, lead-verified; merge, deploy, then A6

This replaces 13i. The next free register number is still **RC-713**. The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at start, fan-outs and breaks (on exit 2: commit the handover, no
  handoff tool, tell the operator). At 13i it read day 1, 0.0 of 16.7.
- Sonnet for coding agents when good enough;
- Terra r1 and Neon r2 for reviews.

## Done this session (13j)

- **Implementer (Sonnet):** RC-710 is on `rc710/fix` at `03efb6dfd8` (worktree `/home/jo/rf/ragflow_go-rc710`),
  based on `4922fafa18`. Report: `audits/rc649_acceptance_20261212/res/rc710/impl_report.md`.
- **Terra r1 on the diff:** APPROVE WITH FIXES, no production defects. Two Low test findings were folded by the
  implementer:
  - P7 `rule3_drop_without_the_key` plus M13;
  - the S7 status-0 subtest deleted, the parent renamed `TestRC653S7_DeletionKeepsItsEventClass`.
  - No r2: the folds are test-only.
  - Record: `res/rc710/review_rc710_diff_terra_r1.md` plus `.raw.log`. The raw log is `*.log` and gitignored: it
    is force-added.
- **The lead re-ran the gate on `03efb6dfd8`:** gofmt, unit-kc, pins 13/13 and mutants 13/13 killed. Logs:
  `/home/jo/rf/ragflow-go-lab/build-wp17/rc710-leadverify2/`.
  - The qdrant step (12 PASS) and the mysql step (P0 3/3, F1c 1/1) were run on `45e92594f9`. The amend only touched
    two test files.
- **Trial record:** the RC-710 stage numbers are in `scripted_steps_20261212/trial_record.md`.
- **Worktree removed:** `ragflow_go-rc649`. Its branch `rc649/u5` is kept and is contained in the spike.

## Next

1. **Merge `rc710/fix` into `spike/go-qdrant-rc1`** from the main checkout.
   - `rc710/fix` sits on `rc710/diag`. Check its ancestry against the spike first: `git merge-base`, then
     `git log spike..rc710/fix`. It should contain only the diag commit and the fix commit.
   - Stage named files only. `AGENTS.md` is the operator's change and stays unstaged.
2. **Lab deploy** per `reference_lab_go_binary_deploy`:
   - build with `wp17run.sh`;
   - help per changed mode;
   - `.new` plus rename;
   - recreate the compose go-app.
   - There is no template or migration change in this diff.
   - Preflight: no RUNNING artifact_enrichment task rows.
   - Post-deploy smoke: one retrieval per test dataset. Scan the API and ingestor logs for
     `byte drift|traceback|panic`.
3. **Re-run A6 S-1** (`a6.sh` steps 0-2, re-take the references with d5) to close RC-649 A6. Register RC-710 as
   fixed, with the SHA.
4. U7 stays blocked (OQ11). RC-673 waits on prod's RC-643.

## Open notes

- The removed `engineReader.db` field may be set in the enterprise repository's `*_ee.go` files. Check this at the
  next enterprise sync.
- E3 is the accepted cost: an identical-signature re-parse re-merges every key of the document.
- The M4 failing-test names print blank in the gate's mutant table. This is the known NUL-byte grep defect; the
  verdict is correct.

## State notes

- **Main checkout:** `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. `AGENTS.md` stays unstaged.
