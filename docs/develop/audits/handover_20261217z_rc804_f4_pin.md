# Handover 2026-12-17z (lab session): RC-804 F4 pin landed

This replaces 17y. **The next free register number is RC-811.** The 12c rules still apply. Run
`python3 ~/.claude/tools/daily_budget.py` before every launch (17z: weekly 91 %, exit 0).

## Done this session

- **Sol F4 closed** in `8863ac7b92`, a test-only change.
  - `TestRC804_BusyRunLeaseAnswersConflict` now drives `DatasetService.DeleteDatasets`. That covers the code at
    `crud.go:580`, which `DatasetsHandler.DeleteDatasets` (`handler/dataset.go:892`) answers unchanged.
  - `rc787KB` is now `0787000000004000a000000000000787`. `DeleteDatasets` rejected `kb-1` as an invalid UUID.
  - The mutant at `crud.go:580` (answer `CodeServerError`) was killed.
  - The full `./internal/service/dataset` unit package passes. The `-tags integration -run TestRC787` MySQL run passes
    in that package (26 PASS, 1 pre-existing SKIP). Sol r1 gave SHIP; its one comment nit is fixed.
  - Not done: the user route (`Handler.DeleteUser`) has no handler-level twin. Its fork guard needs the global
    `engine.Get()`, which has no test setter, so the guard refuses before it reaches the run lease. `TestDeleteUserErrorCode`
    still covers the mapper.
- **Test runner:** `bash build.sh --test` on the host fails because there is no `ld.lld`. Run tests through
  `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test|mysql …`.
  A `mysql` run also runs `internal/deepdoc/native` integration tests. These fail on missing gitignored testdata
  (`dla_real_en_paper.png`, `contours.json`), which is environmental and unrelated.

## Next

1. Push spike only with the operator's OK. It has no upstream.

## Carried (unchanged from 17y)

- The `forkrun` `TestAdmissionWaitsOnHostPressure` flake suspicion still needs a delay-overlay proof.
- The u2 and u3 Terra r1 test nits. The K3, K4 and D10b timing margins. The lock plans for populated tables. No pin
  for the U11c fork-guard release. The phase-2 first-take deadlock pin. `BeginRestoreLease` and `TouchRestoreLease`
  may be dead.
- The 17j carried list: RC-334 (e), RC-68, RC-748/749, RC-771, the U7d D3 mutant, RC-775 and RC-767.
- RC-809 (lab C) is still open.
- `Mythos_session` has not been checked, and the RC-798 plan request is still unsent.
- The operator's `AGENTS.md` change stays unstaged.
- Run `codegraph sync` on the main tree.
