# Implementer brief: WP17 U4, M3 alone (2026-12-09, lead)

## Hard facts (lead-verified this session)
- **Worktree:** `/home/jo/rf/ragflow_go-wp17`, branch `wp17/merge-v110`, HEAD `4d904b8ed` (the v1.1.0 merge commit, not
  pushed). Work and commit **there**. Do not create another worktree. Do not push. The main checkout
  `/home/jo/rf/ragflow_go` is the pre-merge lab tree: do not edit it.
- `internal/permission` at `4d904b8ed` is byte-identical to upstream tag `v1.1.0` (`git diff --stat v1.1.0 HEAD --
  internal/permission` is empty). `git apply --check` of the M3 diff succeeds on the clean tree.
- **The change** is fixed and reviewed (PLAN §1 D8; §8 RV-3; step 1 record `inputs/u4/step1_m3_at_tag.md`). Its two
  hunks are in `/home/jo/rf/ragflow-go-lab/build-wp17/u4-work/step1/m3.diff`. Apply them unchanged:
  1. `resolveResourceForUser` (`internal/permission/policy.go:519`), owner branch. For `ResourceKindDataset` and
     `ResourceKindDocument`, owner access needs `checkTenantForUser(ctx, userID, resource.TenantID, TenantMember)`.
     `ErrMembershipNotFound` falls through to the non-owner arms: private is denied; tenant runs the same membership
     check and is denied. Any other error is returned.
  2. The CE dataset listing scope (`QueryScope`, dataset read, `policy.go:207-212`):
     `(owner OR (team AND EXISTS member))` becomes `(owner OR team) AND EXISTS member`.
- **Step 1 results:** with M3, 0 upstream tests break in `permission`, `service/dataset` and `service/document`. On this
  worktree with M3 overlaid, the full unit tier gives rc 0, 189 `ok` and 0 FAIL. Expect no fixture fallout. If any
  test turns red, stop and report it; do not edit upstream tests.
- **Membership shapes (lead-read, `database_source.go:38-81`, `policy.go:382-397, 707-723`).** `GetMembership` filters on
  `status = valid`. A role other than owner, admin or normal goes through `isTenantRoleID`, which returns false in `!ee`
  (`permission/stub.go:37-39`), so the membership is nil. A missing row, an invalid-status row, an `invite` row and a
  feature-role id all end in `ErrMembershipNotFound` and fall through. A DB error on the membership read is returned.
- **Document resources carry no parent check.** `documentResource` (`database_source.go:1028-1045`) copies the
  dataset's tenant, visibility and operations, but its owner is the document's `user_id` (else `created_by`).
  `CheckResource(Document, …)` does not check the parent dataset. The service layer adds that check. So the document
  pin can be killed inside `permission`.
- **Hunk 1 gates every operation** (read, update, delete, run, …), not only read. A creator who left the tenant loses
  write access to their own datasets and documents too. That is intended (D8 M3).
- **Runner:** `/home/jo/rf/ragflow_go/docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh`:
  `WT=/home/jo/rf/ragflow_go-wp17 bash <runner> test ./internal/permission/...` (it wraps `docker/go-lab-test.sh` with
  the `build-wp17` root and the Go 1.27.4 toolchain, under `flock`). Never run raw `go test`. Run mutants as a read-only
  overlay of a mutated copy, as step 1 did (`build-wp17/u4-work/step1/runs.sh`):
  `BUILDER_EXTRA="--mount type=bind,src=<copy>,dst=/src/internal/permission/policy.go,readonly"`. Then nothing in the
  tree needs reverting. Put the mutant copies and logs under `/home/jo/rf/ragflow-go-lab/build-wp17/u4-work/m3impl/`.
- **Tools:** the worktree has its own CodeGraph index (`codegraph` CLI, run from the worktree). Serena
  `find_referencing_symbols` is for callbacks and method values. Use Grep only for literals.
- **Rules:** `/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest, verification commands) applies.

## Task
1. **Impact first.** Run `codegraph impact`/`callers` on `resolveResourceForUser` and `communityPolicy.QueryScope`.
   Report the callers that reach the dataset and document kinds, and the write operations among them. These are the
   writers the new guard can fail.
2. Apply `m3.diff` to `internal/permission/policy.go`. This is the only upstream file you touch.
3. **Pins:** one new lab-only test file, `internal/permission/m3_lab_test.go`. Reuse the SQLite fixture helpers of
   `database_source_test.go` (see `TestDatabaseCheckerScopesDatasetsToMembershipAndVisibility`, `:429`, and
   `TestDatasetAndDocumentQueryScopesUseResourceOwners`, `:288`). Write the shape table first. One pin per cell:

   | Pin | Cell | Mutant that must turn it red |
   |---|---|---|
   | M3-a | A creator who left (each shape below) reads their own **private** dataset by id (`CheckResource(Dataset, Read)`): `ErrPermissionDenied` | hunk 1 removed |
   | M3-a-team | The same for a **team** dataset: `ErrPermissionDenied` | hunk 1 removed |
   | M3-w | Write cell: the creator who left updates their dataset (`OperationUpdate`): `ErrPermissionDenied` | hunk 1 removed |
   | M3-b | `QueryScope(Dataset, Read)` for that user, run as SQL directly (not through `ListDatasets`, which re-resolves rows by id): neither their private dataset nor their team dataset is in the result | hunk 2 removed (hunk 1 kept) |
   | M3-c | A document created by the user who left, in another owner's **private** dataset of the tenant: `CheckResource(Document, Read)` gives `ErrPermissionDenied` | hunk 1 limited to `ResourceKindDataset` |
   | M3-parity | For each shape, the by-id answer and the `QueryScope` answer agree (both exclude, or both include for the controls) | either hunk removed |
   | M3-ctl | Controls: the creator is still a member with role owner, admin or normal. Owner access by id to their **private** dataset (all operations) and listed by `QueryScope`. Use the private dataset: on a team dataset the tenant arm would grant the same operations, and the mutant would stay green | `TenantMember` replaced by `TenantNormalMember` in hunk 1 (owner and admin controls go red) |
   | M3-err | A membership read error on the owner path is returned, not mapped to a denial. Use a closed or broken DB the way the existing tests do. If that cannot be seeded in-package, report it rather than faking it | `!errors.Is(...)` branch changed to fall through |

   "Left" shapes: (s1) no `user_tenant` row; (s2) the row has status invalid; (s3) role `invite`; (s4) the role is an
   id that is no tenant role (invalid in `!ee`). Table-drive the shapes through M3-a, M3-b and M3-parity.
4. **Mutation:** run each mutant in the table and record which pins go red. Every pin needs at least one red mutant.
5. **Verification:** first `./internal/permission/...`, `./internal/service/dataset/...` and
   `./internal/service/document/...`, then the full unit tier `./... -v`. Report the rc, the `ok` count and the
   FAIL/panic count, using the greps from `runs.sh`. Expect 189 `ok`, plus 0 for the new file, which is in an existing
   package.
6. **L29 text** in the same commit. Edit `docs/develop/go_lab_rebase_prompt.md`, section L29 (`:2012`): insert this bullet
   after the "v1.1.0 (WP17 U3 …)" bullet and before "Pins:". Fill in the pin names; change nothing else in L29. The
   "five callers" wording elsewhere belongs to a later unit.

   ```
   - M3 (WP17 U4; PLAN §1 D8, §8 RV-3): the lab keeps one check on top of the tag's model. The owner of a dataset or
     document (its `user_id`, else `created_by`) has owner access only while it holds an active `TenantMember`
     membership (a valid `user_tenant` row with role owner, admin or normal) in the resource's tenant. Without one, the
     request is judged as a non-owner's: a private resource is denied, and a team resource needs that same
     membership. One predicate at two sites: the owner branch of `resolveResourceForUser` and the owner arm of the CE
     dataset listing scope (`QueryScope`, dataset read) (`internal/permission/policy.go`). So a creator who left the
     tenant loses the dataset by id, in the listing, and for every operation. A membership read error is returned,
     not taken as a denial. Other kinds (chat, search, agent, file, memory, …) follow upstream's owner rule: their
     creator keeps owner access after leaving the tenant. Pins: `<names>` (`internal/permission/m3_lab_test.go`).
   ```
7. **Commit** on `wp17/merge-v110`, one commit containing `policy.go`, the new test file and the L29 edit. Message:
   `fix(wp17 u4): M3: dataset/document owner access needs tenant membership (both sites); pins; L29`. Author:
   the repository's configured git user. End the message with:
   ```
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_018hJjBY6qbskfo5SUtJFEh3
   ```

## Report
Return the commit id, the impact result (callers and writers), the shape table, every command with its rc and counts,
a mutant × pin matrix, and open risks. Report any failure as UNIT, VERDICT, REASON, EVIDENCE, SCOPE.
