# U4 step 1: M3 at the tag (2026-12-09, lead)

PLAN §7 U4, first step: apply both M3 hunks (dataset and document kinds only) in a throwaway worktree at the tag and
run `build.sh --test` on `internal/permission`, `internal/service/dataset` and `internal/service/document`.

- **Worktree:** `/home/jo/rf/ragflow_go-u4tag`, detached at `v1.1.0` (`43ee1ef65`). Throwaway; `docker/go-lab-test.sh`
  copied in untracked. `internal/permission` at `4d904b8ed` is byte-identical to the tag (`git diff --stat v1.1.0
  HEAD -- internal/permission` empty), so the hunks apply unchanged to the merged tree.
- **Runner:** `inputs/u3/wp17run.sh test` with `WT=/home/jo/rf/ragflow_go-u4tag` (root `build-wp17`; go.mod pins equal).
- **Hunks** (`build-wp17/u4-work/step1/m3.diff`):
  1. `resolveResourceForUser`, owner branch: for `ResourceKindDataset` and `ResourceKindDocument`, owner access needs
     `checkTenantForUser(ctx, userID, resource.TenantID, TenantMember)`. `ErrMembershipNotFound` falls through to the
     non-owner visibility arms (private: denied; tenant: the same membership check, denied); any other error returns.
  2. The CE dataset listing scope (`QueryScope`, dataset read): `(owner OR (team AND EXISTS member))` becomes
     `(owner OR team) AND EXISTS member`, the same `TenantMember` predicate (valid `user_tenant` row, role
     owner/admin/normal) as `GetMembership` + `membershipSatisfies(TenantMember)` with role membership off.
- **Result** (`build-wp17/u4-work/step1/m3.log`): rc 0. `ok` for `permission`, `permission/response`,
  `service/dataset`, `service/document`. **0 upstream tests broken.**
- **Reach control** (`deny.log`): a mutant that denies owner access for every dataset and document owner turns
  `permission` (2 tests) and `service/dataset` (40+ tests) red. The owner path is exercised with seeded memberships,
  so "0 broken" is not vacuous.
- **Listing-arm reach control** (`listmut.log`, advisor item 1): `EXISTS` → `NOT EXISTS` in hunk 2 turns
  `permission` (2 tests, incl. `TestDatabaseCheckerScopesDatasetsToMembershipAndVisibility`) and `service/dataset`
  (3 `ListDatasets` tests) red. Hunk 2 is exercised.
- **Merged tree, full unit tier** (`wp17_m3_unit.test.log`, advisor item 2): M3 `policy.go` overlaid read-only on
  `ragflow_go-wp17` at `4d904b8ed` (clean tree), `./... -v`: rc 0, 189 `ok`, 0 FAIL/build-failed/panic lines (same
  189 as U3's B2). No lab fixture breaks.
- **Ruling:** the fallback (M3 as a recorded L29 deviation plus an operator item) is not needed. M3 stays a lab check
  at both sites.
- **Third SQL scope checked:** `ListReadableDocumentIDs`'s batch branch needs a `documentReadScope` method that no CE
  policy has; the CE path goes through `QueryScope(Document, parent Dataset)`, which calls `CheckResource(parent)`
  (hunk 1), then the per-resource `Scope` (hunk 1 per document). No owner arm escapes M3.
