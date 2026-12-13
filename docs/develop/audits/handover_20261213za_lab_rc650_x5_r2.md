# Handover 2026-12-13za (lab session): X5 review r2 done, test-only fix round 2 done (39/39); next: merge X5

This replaces 13z. The next free register number is **RC-725** (13za added RC-724). The 12c rules still apply:
- scripted steps;
- `python3 ~/.claude/tools/daily_budget.py` at the start, at fan-outs and at breaks (13za: day 1, ok);
- Sonnet for coding agents;
- Terra/Astra for round-1 reviews;
- round-2 reviews go to Neon.

## State

| Unit | Where | State |
|---|---|---|
| X5 code | `/home/jo/rf/ragflow_go-rc650x5`, branch `rc650/x5`, commits A `343196d25f`, B `a308b0a8f8`, C `99d45108bd`, D `7fa19cc347` (base `3c53e14a40`) | **ready to merge**. D is test-only (three pin files). |
| X5 review r2 | `audits/rc650_x5_diff_review_neon_r2.md` (brief `..._brief.txt`) | Neon, 348 s, 0 denials, SHIP. 3/3 findings valid, 0 false claims. Lead check: Neon's 3 named mutants survived C (unit gate `ok` with each applied). Round cap reached. |
| X5 fix r2 | `audits/rc650_x5_fix_r2_brief.md`, operator choice "test-only fix round, acceptance = gate, no further review" | Sonnet implementer, commit D. Gate lines are the implementer's: `go`, unit tk/sv/kc/en and qdrant `ok` (2 pre-existing SKIPs). Mutants: the implementer printed `ok step=mutants 39/39`. **The lead read `$EV/mutants.tsv`: 39 KILLED** (20:48Z), worktree clean. |
| X2b | not started | as 13t |
| X3 | `rc650/x3` `9f6c2f99fc` | merges after X5 and X7. Its DONE list gains the deploy-time `wikiMapVectorSizeResolver` check (13y #3) |

Lead-observed at C (13za): `x5_gate.sh unit` gave `ok` on tk, sv, kc and en.

## Fix round 2 notes (implementer brief challenges, lead-accepted)

- **The R2-1 cell is an A5 (panic) cell.** On a lost lease `runTask` returns at `LeaseLost` (`ingestion_service.go:1073`)
  before any A1/A4 discard, so A5 is the only discard site reachable after the loss. The cell asserts no delete and
  `LeaseLost` true. It does not assert the task status: that status is FAILED, which is the pre-existing **RC-724**.
- The `x5NewRun` fixture inside `synctest` crashed the package: `ChildAdmission.broadcast` is process-wide
  (`forkrun/admission.go:818`). The cell uses the `TestLostRunLeaseCancelsTheRunningAttempt` fixture instead.
- The `tk-structure-not-canonical` patch keeps the `enginetypes` import alive with `_ = enginetypes.CanonicalCompilationKind`.
- 13z's deviation 1 ("lease loss cannot be driven in a test") was wrong. Neon R2-1 found the `synctest` harness, and D's
  comment in the F1 cell is corrected.

## Next

1. Merge X5 into the spike (`spike/go-qdrant-rc1`) by the usual route, and update the ledger
   (`docs/develop/go_migration_execution.md`) with the X5 checkpoint and RC-724. Then X7, then X3.
2. X2b in parallel.

## State notes

- `.serena/project.yml` md5 `26876eb1f0c84ef9a0595b7e492d5eee` (main checkout, unchanged). The X5 worktree has an
  untracked `.serena/`: never stage it, and it goes away with the worktree.
- `AGENTS.md` holds the operator's change and stays unstaged.
- The worktree cleanup is as in 13y. `-rc650x3` and `-rc650x5` are kept until their merges.
- Run `codegraph sync` in a worktree after the implementer's commits, before you brief a reviewer.
