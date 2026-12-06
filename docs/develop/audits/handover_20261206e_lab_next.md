# Lab handover 2026-12-06e → next lab session

This handover supersedes `handover_20261206d_lab_next.md`, and that file's open items carry forward. The work is in
the worktree `/home/jo/rf/ragflow_go-prc267` on branch `prc267/go`.

## Done this session (P-RC267 U4, before any code)

- **Trial vendor rebuilt for the step-4 Python** (prod pin `55f918263`). The rebuild is reproducible:
  `python3 -B docs/develop/audits/prc267_go_plan_20261205/u4_trial_vendor/recipe.py` from the worktree root. The
  recipe has three inputs: `paths.txt`, which lists 148 paths; `exclude.txt`; and the hand merge of
  `task_executor.py`. The recipe refuses a tree that has already moved.
  - The trial stays **uncommitted on purpose**: `vision_sidecar/manifest.json` and `vision_sidecar/vendor/**` in
    the worktree. Never stage either one.
  - Backups of the state before the trial are in the old session scratchpad, `manifest.pre_u4trial.json` and
    `vendor.pre_u4trial.tar`. They may be gone; the recipe plus the committed manifest rebuild the trial.
- **Design** `u4_design.md`:
  - r2 is `f71e3fd11`. The sol r1 verdict was APPROVE WITH CHANGES; F1-F10 are applied, and the record is in
    `u4_sol_r1_findings.md`.
  - The §1.4 trial baseline is `0436b6efe`:
    - Go unit tests on the trial: 168 ok, 0 FAIL.
    - Sidecar on the trial: 14 trial-only failures. 9 of them are class (a), the U4 slots: S-PLAN, S-IDX, S-ENR,
      S-VG, S-QRY, S-PRB and the retrieval fixture.
    - The rest are class (b), the R2 re-pin owned by U0, plus U7/U8 work. The base run fails only
      `test_q1e_window`, a pre-existing environment failure.

## Next (lab)

1. **U4 implementation**:
   1. Brief one implementer (an Opus `implementer` agent) in the prc267 worktree, with the hard-facts block, design
      r2 and §1.4.
   2. Its **first deliverable** is the builder enumeration from §3: every test-side request and frame builder, and
      the SUSPECTED list. Review that enumeration before any code.
   3. After the review: pins Q1-Q16 with mutants, the Go and sidecar slots, and the goldens recorded at N≠0.
   4. Then the §6 done criteria: every class-(a) row of §1.4 passes, no new red module, and the class-(b) rows stay
      as listed.
   5. Then the sol diff review. The diff is cross-boundary, so add one narrow astra pass on the wire contract if
      it is warranted.
   - Binding requirements:
     - C1: the plan-request `vision_generation`, for the run and the backfill;
     - C4: the `forkTask` key at `runner.go:508`, `:552` and `:578`, the four goldens, and the open-set reader
       check;
     - G1: the abstain export reads no generation.
2. Then U5-U10 as in PLAN §3.
3. RC-511, the RC-507 remainder (`purge.go:78-150`), the optional trace of the single-document delete routes, and
   the "Unchanged" list: carried over from handover 06d, as written there.

## Facts and caveats

- The suite runner is a session-scratchpad script, `run_suite.sh <repo> <outdir> <trial01>`. It runs each module
  in the lab image, one process per module. A full pass takes about 45-60 minutes, so run the base and the trial in
  parallel.
- The foreign 4-line `AGENTS.md` change is still unstaged in the main checkout. Never stage it.
