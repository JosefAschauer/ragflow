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
  - Admin 409: Terra r1 `review_admin409_r1.md`. Codex returned SHIP WITH FIXES; the reviewing agent downgraded it
    to SHIP. F1 is registered as RC-804. F2 is open: the handler wiring has no pin, so reverting `handler.go:349` to
    `CodeServerError` fails no test. M0 adds that pin.
- **Never run together:** the dataset and user routes. Each unit's gate ran in its own worktree, so the combined tree
  is untested. Both routes share U1's lease API and the kc tables.

## 2. Units

Review r1 (Terra, `review_merge_plan_r1.md`, SHIP WITH FIXES) is folded in as follows:
- F1: M3 now runs after M2.
- F2: one EV per U.
- F3: a new unit, M0. M0 is new design that r1 did not see, so its shape table and brief get their own Terra
  review.
- F4: §4 checks the binary's hash.
- The nit: the failure state is now "any gate STOP".

**M0, cross-route cell** (before M1; review r1 F3). U1 pins a delete lease against a restore lease
(`rc787_lease_test.go:71`), but there is no pin of a dataset delete racing a user delete of the dataset's owner,
which takes the delete lease of the same dataset.
- First deliverable: a shape table, reviewed before any code. It lists four orders:
  - each route holding the lease while the other arrives (two hold orders);
  - each route's stale snapshot. For example, user delete fixes `data.datasetIDs` before it takes the leases
    (`user_delete.go` pre-stage ~:296-325), and a dataset delete may finish in between. What then does
    `BeginDeleteLease` do with no knowledgebase row, and is a lease or kc row left? The dataset route has the mirror
    case.

  Drop any cell already pinned. Check `rc787_delete_lease_test.go:167` on u2, the U3 equivalents, the gate's
  `CELLS`, and `plan.md`'s residuals.
- Placement: check whether `internal/service/dataset` imports `internal/service`. If it does, a cross-route test
  must live where both routes are reachable without a cycle; `internal/service/document` holds the existing
  precedent.
- Gate: add the new cells and mutant to `CELLS` and `ALL_MUT` in `rc787u23_gate.sh`. Add `TestDeleteUserErrorCode`
  to `CITED` (today `unit au` reports "cited PASS: 0"). Add a handler-level pin of `Handler.DeleteUser`'s
  mapping (admin review F2).
- **17p: the table is `m0_shape_table.md`**, and it supersedes the next three bullets where they differ:
  - The cells live in `internal/service/document`, not `internal/service`: `dataset` imports `service`, so a test
    in `service` would be an import cycle.
  - The pauses are GORM callbacks.
  - Each row has its own outcome. In the stale orders (X3, X4) both routes succeed.
  - The fork-profile variant is excluded as RC-804.
  - The table adds an admin handler pin (A1), a `U=u5` gate mode, and one open decision (§3.1, an orphan idle kc
    row).
- Steps after the table: on a branch `rc787/u5` from `rc787/u3`, merge `rc787/u2` (done 17p, `aeb3d0f4a7`, clean).
  It brings in the dataset route. Then add the MySQL integration cells X1-X4 (§3 of the table). Each runs
  `DeleteDatasets` and `UserDeletionService.DeleteTx` on the same dataset, with a pause point.
- The hold orders (X1, X2) assert four things:
  - exactly one route succeeds;
  - the other gets `ErrDatasetLeaseBusy` (dataset route `CodeConflict`; the user route's mapping is pinned by
    `TestDeleteUserErrorCode` and A1);
  - no lease or kc row is left;
  - a retry of the loser succeeds (user route) or answers `CodeForbidden` because the dataset is gone (dataset
    route).
- One mutant: make `BeginDeleteLease` ignore a live delete lease.
- Implementer: Sonnet, scripted steps. Review: Terra.
- `rc787/u5` then replaces u2 and u3 as the input of M1. It is one `--no-ff` merge, since it carries both.
- Failure state: the cell finds a real cross-route defect. Register it, and fix it on the owning unit's branch
  before M1.

**M1, merge in a dedicated worktree.**
- Input: spike HEAD and `rc787/u5` (after M0).
- Steps:
  1. `git worktree add /home/jo/rf/ragflow_go-rc787m -b rc787/merge spike/go-qdrant-rc1`, then
     `codegraph init` there.
  2. `git merge --no-ff rc787/u5`. That branch carries U1, U2, U3 and M0. Message: "Merge rc787/u5: RC-787 U1
     lease and fence, U2 dataset route, U3 user route + admin 409, M0 cross-route cells".
- Output: `rc787/merge` with one merge commit.
- Failure state: any conflict (the trial says none). Stop, record the paths, and do not resolve by hand without
  reading both sides.

**M2, combined gate on the merged tree** (depends on M1).
- Use `rc787u23_gate.sh` with `WT=/home/jo/rf/ragflow_go-rc787m BASE=12b7d425a4`.
- Give each U its own EV (F2):
  - `U=u2`: `EV=/home/jo/rf/ragflow-go-lab/build-wp17/rc787m-u2-evidence` and
    `MUT=/home/jo/rf/ragflow-go-lab/build-wp17/rc787u2-evidence/mutants`.
  - `U=u3`: `EV=…/rc787m-u3-evidence` and `MUT=…/rc787u3-evidence/mutants`.

  A mismatched pair stops at the gate's checks at :228 and :230.
- Add M0's cells to the runs: `it di` and `unit au` under `U=u5`, plus a `U=u5 mutants` run with its own EV/MUT
  pair.
- Skip the `go` step: its allowlist is per unit and would refuse the other unit's files. Instead run
  `gofmt -l` on the changed Go files.
- Run each key once:
  - `U=u2`: `unit` (all keys) and `it` (all keys), so the U2 cells are checked by name.
  - `U=u3`: `unit su`, `unit au` and `it si`, so the U3 cells are checked by name. These packages are where the U3
    cells live.
- Then re-run both mutant sets against the merged tree, each `mutants` run with its own U/EV/MUT pair.
- Output: the gate logs, with every RC787 cell PASS by name and every mutant KILLED.
- Failure state: any gate STOP. Record it as UNIT, VERDICT, REASON, EVIDENCE, SCOPE. A failure that shows up only
  on the merged tree is a cross-route defect: send it back to the owning unit's branch, and do not fix it on
  `rc787/merge`.

**M3, build and smoke the binary** (depends on M2: the mutants step patches `$WT`, and a parallel build could compile
a mutant, F1).
- First check that `git -C /home/jo/rf/ragflow_go-rc787m status --porcelain` lists nothing but untracked
  `.codegraph/` and `.serena/`.
- Afterwards, record the `ragflow_server` sha256 and the HEAD it was built from.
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
- Before `.new` + rename, check that the binary's sha256 matches M3's record, or rebuild from spike (F4): the shared
  `build-wp17/bin` can be replaced by another worktree's build.
- No `--migrate` (no schema change).
- Then smoke one retrieval per test dataset, plus one dataset delete and one inactive-user delete on throwaway data.
  Scan the API and ingestor logs for `byte drift|traceback|panic`.
