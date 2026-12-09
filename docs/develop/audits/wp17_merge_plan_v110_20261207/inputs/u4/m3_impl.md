# U4 M3 implementation (2026-12-09, implementer; lead-checked)

Commit `a8a27c49d` on `wp17/merge-v110` (parent `4d904b8ed`). Brief: `brief_m3_implementer.md`. Logs:
`build-wp17/u4-work/m3impl/`.

## What landed
- `internal/permission/policy.go`: the step-1 hunks, unchanged (lead `cmp` against `step1/policy.m3.go`: identical).
- `internal/permission/m3_lab_test.go` (new, `!ee`): 8 pins:
  - `TestM3LeftCreatorPrivateDatasetDeniedByID`;
  - `…TeamDatasetDeniedByID`;
  - `…CannotUpdateOwnDatasets`;
  - `…DatasetsExcludedFromQueryScope`;
  - `…DocumentInOtherPrivateDatasetDenied`;
  - `TestM3ByIDAndQueryScopeAgree`;
  - `TestM3MemberCreatorKeepsOwnerAccess`;
  - `TestM3OwnerMembershipReadErrorIsReturned`.
- `docs/develop/go_lab_rebase_prompt.md`: the L29 M3 bullet.

## Evidence (lead re-checked the counts from the logs)
- Full unit tier `./... -v`: rc 0, **189 `ok`, 0 FAIL/panic** (`full_unit.log`).
- Five mutants, each a read-only overlay: `h1removed`, `h2removed`, `datasetonly`, `normalmember` and `errfallthrough`.
  All five are red; `--- FAIL` counts 26/10/5/6/1. Every pin is red under at least one mutant (matrix in the
  implementer report).

## Brief departure (lead: accepted)
M3-err injects the `GetMembership` error through a gorm query callback scoped to `*entity.UserTenant`. A closed DB or
a missing table fails earlier, in `loadTenantOwnerIDs`, so that pin would be green for the wrong reason.

## Reach noted, not pinned
- `checkDependencyLoaded` (`policy.go:483`) evaluates a canvas's dataset dependency against the canvas owner. A canvas
  owner who left the tenant now fails `Use` on their own datasets (`retrieval_nlp.go:238`, `dataset_navigation.go:147`,
  `wiki_query.go:87`). This matches D8 M3 ("every operation"). It goes into the diff review question.
- Hunk 2 covers only the CE SQL scope. The id-list `Scope` and `FilterResources` paths depend on hunk 1.

## Fix round (sol r1 F4/F5/F6; dispositions `review_m3diff_dispositions_r1.md`)
- Commit `66e460a7e` on top of `a8a27c49d`: tests and L29 only; `policy.go` is unchanged (lead `cmp` against
  `policy.m3.go`: identical).
- **New shape s5:** the user left `m3-tenant` but holds a valid owner row in their own second tenant. It runs through
  every left-shape pin.
- **New pins:** `TestM3LeftCreatorDeniedUnderOwnTenantIdentity` (the identity tenant is the second tenant) and
  `TestM3CanvasDependencyOnLeftOwnerDatasetDenied` (through `checkDependencyLoaded`, with a member-owner control).
- **New mutants:** `identitytenant`, `anytenant` (an 11-line closest edit) and `nocorrelation`. Each is red on its target
  cells. The old five stay red.
- **Lead re-check of the logs** (`m3impl/r2.*`):
  - `--- FAIL` counts: anytenant 12, datasetonly 7, errfallthrough 1, h1removed 33, h2removed 12, identitytenant 1,
    nocorrelation 4, normalmember 7;
  - full unit tier: 189 `ok`, 0 FAIL.
- **Review round 2: not run (lead decision).** Every r1 finding is dispositioned. The fix touches tests and docs only,
  and its pins are proven by red mutants. Remaining gap: the `CheckCanvasDependencies` wrapper
  (`agent/tool/canvas_ctx.go:75`) is not pinned end to end, only `Checker.CheckDependencies` in-package.
- **M3 is closed** on `wp17/merge-v110` at `66e460a7e`.
