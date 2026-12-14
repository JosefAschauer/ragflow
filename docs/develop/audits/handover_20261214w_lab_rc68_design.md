# Handover 2026-12-14w (lab session): RC-68 R1 design approved; RC-746 registered

This replaces 14v. Next free register number: **RC-747**.

The 12c rules still apply:
- scripted steps;
- `daily_budget.py` at the start, at fan-outs and at breaks;
- Sonnet for coding agents;
- Terra/Sol for round 1 and Neon for round 2.

## State

| Item | State | Next |
|---|---|---|
| Lab binary | `1110a8b4…` unchanged | — |
| RC-68 R1 + RC-745 | Design `audits/rc68_sync_20261214/DESIGN.md`. Terra r1 APPROVE WITH CHANGES, F1-F7 folded (`review_design_terra_r1.md`). Commit `5237b12efb` | Brief the Sonnet `implementer` (scripted steps, hard-facts block from the design). Rebase the worktree `/home/jo/rf/ragflow_go-rc68r1` (branch `rc68/r1`, at `00c6bc5548`, codegraph-indexed) onto main first. Then Neon r2 on the diff, merge, and the RC-68/745 register entries |
| RC-746 | Registered: prod A, lab D | — |
| RC-637 | Closed in prod. Lab D | — |
| RC-383 | Blocked on operator question OQ-R383 | Operator answer |
| RC-411 | Not census-used | Last; a measurement only |
| RC-649 U7, RC-652, RC-654 second half, RC-653 residual | Blocked on OQ11 | — |
| X8 follow-up | The stale comment in `dropDatasetStoresAfterDelete` (`user_delete.go`) | Fold it into the next unit that touches that file |

## Implementer brief inputs (settled)

- Cells:
  - W1-W12: WebDAV connector, unit tests;
  - R1-R3: runner with mock `FetchErrors`, unit tests;
  - IT1-IT4: the real sink, integration tier;
  - G1-G9: RC-745.
- Each "Kill" is a mutation run.
- G pins inject `googleHTTPError` by value. G4 uses the real retry delay of 1.4 s.
- `processDocument`'s mapping must `return …, nil` explicitly, because the shadowed `err` feeds the `[ERROR]` defer.
- README `Fetcher` section: document the sentinel.
- Tests: `bash build.sh --test ./internal/syncer/...`; the IT cells through `--test-integration`, one package per
  prefix (`reference_go_lab_test_from_worktree.md`).
- Deferred to P-SYNC (carried into DONE):
  - a live WebDAV sync with a file that fails to download;
  - a live sync with a file deleted between listing and fetch;
  - one prune run.

## Notes

- Prod queue (relay): RC-643 → RC-596/RC-626 → RC-68/745/746.
- Merged worktrees that can still be removed: the 14u list (`-rc650x*`, `-rc731xsw`).
- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee`. The operator's `AGENTS.md` change stays unstaged.
