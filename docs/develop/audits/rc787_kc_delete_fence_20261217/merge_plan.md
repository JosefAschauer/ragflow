# RC-787 merge and integration plan (17o, 2026-12-17)

Lead plan. Scope: bring `rc787/u1` (`12b7d425a4`), `rc787/u2` (`4f0e056e2a`) and `rc787/u3` (`1597ecc188` plus the
admin 409 follow-up `e6e7978e63`) into `spike/go-qdrant-rc1`. No push: the spike branch has no upstream, and any
push needs the operator's OK. No lab deploy in this plan; that is its own step (§4).

## 1. Facts (verified 17o)

- **Topology:**
  - U2 and U3 both sit on U1.
  - U1's merge base with spike is `6bcf7caf16`. Spike has 18 commits since then, all under `docs/`:
    `git diff --name-only 6bcf7caf16 spike/go-qdrant-rc1` lists nothing outside `docs/`.
- **Disjoint production files:**
  - U2 changes `internal/service/dataset/crud.go` only.
  - U3 changes `internal/service/user_delete.go` and `internal/admin/handler.go`.
  - Their test files are disjoint as well, as `git diff --name-only 12b7d425a4 rc787/u2` and the same for `rc787/u3`
    show.
- **Trial merge** (`git merge-tree --write-tree`, in memory):
  - spike + u2 is clean (tree `54e78f1a5c`).
  - (spike + u2) + u3 is clean (tree `f9688e0eb9`).
- **No schema change:** U1, U2 and U3 touch nothing under `internal/entity/`, so neither `--migrate` nor a
  MigrateForkSteps step is needed.
- **Reviews closed:**
  - U1: diff r1 and Neon r2.
  - U2/U3: Astra diff r1, SHIP.
  - U4 register: Terra r1, fixes applied.
  - Admin 409: Terra r1 `review_admin409_r1.md`; its fixes must be applied before step 2.
- **Never run together:** the dataset and user routes. Each unit's gate ran in its own worktree, so the combined tree
  is untested. Both routes share U1's lease API and the kc tables.

## 2. Units

**M1, merge in a dedicated worktree.**
- Input: spike HEAD and the three branches.
- Steps:
  1. `git worktree add /home/jo/rf/ragflow_go-rc787m -b rc787/merge spike/go-qdrant-rc1`, then
     `codegraph init` there.
  2. `git merge --no-ff rc787/u2`. This brings U1 along, with the message "Merge rc787/u2: RC-787 U1 lease and fence
     + U2 dataset route".
  3. `git merge --no-ff rc787/u3`. Message: "Merge rc787/u3: RC-787 U3 user route + admin 409".
- Output: `rc787/merge` with two merge commits.
- Failure state: any conflict (the trial says none). Stop, record the paths, and do not resolve by hand without
  reading both sides.

**M2, combined gate on the merged tree** (depends on M1).
- Use `rc787u23_gate.sh` with `WT=/home/jo/rf/ragflow_go-rc787m BASE=12b7d425a4` and
  `EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc787m-evidence`.
- Skip the `go` step: its allowlist is per unit and would refuse the other unit's files. Instead run
  `gofmt -l` on the changed Go files.
- Run each key once:
  - `U=u2`: `unit` (all keys) and `it` (all keys), so the U2 cells are checked by name.
  - `U=u3`: `unit su`, `unit au` and `it si`, so the U3 cells are checked by name. These packages are where the U3
    cells live.
- Then re-run both mutant sets against the merged tree. The mutant patches live in the u2 and u3 evidence dirs, so
  point `MUT` at each.
- Output: the gate logs, with every RC787 cell PASS by name and every mutant KILLED.
- Failure state: any FAIL or SKIP. Record it as UNIT, VERDICT, REASON, EVIDENCE, SCOPE. A failure that shows up only
  on the merged tree is a cross-route defect: send it back to the owning unit's branch, and do not fix it on
  `rc787/merge`.

**M3, build and smoke the binary** (depends on M1; can run in parallel with M2).
- Build through `wp17run.sh` (the merged-tree runner, `bash build.sh --go`).
- Check the selected `ld.lld` (it must be LLD 20, not 18).
- Run the binary's help for each changed mode: `--api` (dataset delete), `--admin` (user delete) and `--ingestor`
  (U1's completion and kc-row guard).
- Failure state: a build failure. Read `build.sh` and `internal/development.md` before changing anything.

**M4, land on spike** (depends on M2 and M3 green).
- In the main checkout, run `git merge --ff-only rc787/merge`.
- If spike has moved since M1 (docs only), first merge spike into `rc787/merge` and confirm the new commits are
  docs-only. A re-gate is needed only if a non-docs path changed.
- The operator's unstaged `AGENTS.md` stays unstaged, and the merge does not touch it.
- Failure state: the ff is refused. Re-check what moved, then repeat this step.

**M5, record** (depends on M4).
- Register:
  - RC-787, RC-777 (lab part) and RC-792 move to DONE for the delete routes, each citing the merge commits.
  - The residuals stay attached as recorded in 17n and 17o.
  - RC-803 stays C with RC-773.
  - Tally re-count.
- Ledger checkpoint and handover.
- Keep the three branches until the lab deploy (§4), then delete them and their worktrees.

## 3. Carried risks (not closed by this plan)

- K3/K4/D10b timing margins (~200 ms) not stress-tested; populated-table lock plans not measured; the U11c
  fork-guard release has no pin.
- RC-803 (one extra delivery, then FAILED) until RC-773's lab fix.

## 4. Lab deploy (separate, after M5)

- Follow `reference_lab_go_binary_deploy`: deploy preflight (no running ingestion or artifact_enrichment task rows),
  `.new` + rename, recreate `compose.go-app`.
- No `--migrate` (no schema change).
- Then smoke one retrieval per test dataset, plus one dataset delete and one inactive-user delete on throwaway data.
  Scan the API and ingestor logs for `byte drift|traceback|panic`.
