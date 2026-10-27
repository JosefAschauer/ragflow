# Review r1: inv179_design.md (design, TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default), merged with an in-model pass; every finding verified against the code.
Codex raw output: /tmp/ragflow-go-codex-review-inv179-r1-e0213.out. Codex left the tree unchanged (git status checked).

## Impact checked (codegraph callers, CLI)
- Bootstrap <- Run, internal/server/admin/server.go:98 (`adminService.Bootstrap(args.InitSuperUser)`) <- admin.Run, cmd/ragflow_server.go:522. Plus 19 test callers in internal/admin/bootstrap_test.go. The design says the caller is in `cmd/ragflow_server.go`; the direct caller is server.go:98.
- initDefaultAdmin (bootstrap.go:214) <- Bootstrap (:211). createDefaultAdmin (:278) <- initDefaultAdmin (:221).
  addTenantForAdmin (:350) <- createDefaultAdmin (:314), initDefaultAdmin (:250). writeBootstrapPasswordFile (:129) <- createDefaultAdmin (:328).
- Writes reached: user, tenant, user_tenant and the password file, only with --init-superuser (Bootstrap :208-210). newOwnerTenant (service.go:1291) is shared with other admin paths but is not changed here.
- Entities: entity.Tenant and entity.UserTenant have no gorm.DeletedAt, so GORM adds no soft-delete scope. Fork CommonService.get_by_id and Model.query add only the predicates passed in (no status filter).

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | bootstrap_test.go:459, :474-476 | `TestBootstrapKeepsAnExistingTenant` seeds a tenant but no membership and asserts 0 memberships. It is cell C1 (with a status-"0" tenant), not C5, and the design makes it fail. | Turn it into the C1 pin: one owner membership, tenant name "kept" unchanged, no "Added tenant" log. Add a real C5 pin. | VERIFIED |
| 2 | Medium | bootstrap_test.go:424, :428-450 | `TestBootstrapBackfillsTheConfiguredAdminsTenant` seeds an owner membership m0 with no tenant and asserts a SECOND membership. It is C3 (inactive configured admin), not C2, and C3 makes it fail. | Turn it into the C3 pin: exactly one membership (m0); drop the :428 comment. Add a real C2 pin. | VERIFIED |
| 3 | Medium | bootstrap_test.go:728, :755-757 | `TestBootstrapTenantFailureLeavesNoSuperuser` asserts that no password file exists after a failed transaction (both subtests). B2 expects the file to exist. The design does not mention this test. | This test is B2: change the assertion to "file exists", keep the rest (no rows, no "Added tenant", next start writes a new file that verifies). Also assert no success warning. | VERIFIED |
| 4 | Medium | bootstrap_test.go:646, :655-658 | `TestBootstrapPasswordFileFailedReplaceLeavesNoTemporaryFile` expects nil and one superuser after a failed rename. Under the design it returns an error and creates no rows. Not mentioned; it is a second B1 trigger (rename fails, not mkdir). | Change it to: error, 0 users/tenants/memberships, target dir unchanged, no temp file (keep assertOnlyPasswordFile). | VERIFIED |
| 5 | Medium | inv179_design.md shape table; fork auth.py:328 | No cell pins the fork's membership query (tenant_id AND user_id, any status). Mutants nothing kills: (a) add `status = '1'`, which inserts a second owner row next to a status-"0" owner row; (b) filter on tenant_id only, so another user's `normal` row in the admin's tenant suppresses the repair and logs instead; (c) filter on user_id only, so the admin's membership in a different tenant suppresses the repair. | Add cells: C7, owner membership with status "0" → no write. C8, only another user's membership in tenant u1 → owner membership created. C9, admin owns a membership of another tenant only → owner membership created for u1. | VERIFIED |
| 6 | Medium | inv179_design.md item 3; bootstrap.go:241-248; bootstrap_test.go:803-816 | The tenant-read error path is not a cell. If the read moves into addTenantForAdmin (item 2), the error loses the prefix "failed to read the default admin's tenant: " that :811 pins. | Add a C-cell for a tenant read failure (existing :803). State whether the prefix is kept. Recommended: keep it, by wrapping inside addTenantForAdmin or in the existing branch. | VERIFIED |
| 7 | Low | inv179_design.md item 2; fork auth.py:332-337 | "naming the sorted roles" leaves the text open. The fork logs the sorted *set* in Python list repr: `(found roles: ['normal']); fix the user_tenant row manually.` | Pin the exact text in C4, deduplicated, with pyvalue.StrRepr quoting. Add a C4 variant with an owner plus a normal row: no log, no write. | VERIFIED |
| 8 | Low | inv179_design.md item 2 | Logging "Added owner membership ..." from inside addTenantForAdmin runs inside the transaction. A later rollback leaves a log line for a row that was never written. The design defers logTenantAdded through a returned bool but not this line. | Return both "created" flags (or a small result) and log both after commit. | VERIFIED (design text) |
| 9 | Low | inv179_design.md Hard facts | Go line numbers are off by a few lines. Actual: initDefaultAdmin 214-276, existing branch 235-256 (early return 243-244), createDefaultAdmin 278-340, transaction 310-320, password write 328, addTenantForAdmin 350-364. Bootstrap's direct caller is server.go:98. | Correct the numbers in the implementation report. | VERIFIED |
| 10 | Low | inv179_design.md shape table | B1/B2/C1 do not spell out which logs must be absent. B1: the "is NOT recoverable" line is gone. B2: no success warning. C1/C3/C5: "Added tenant" appears only when the tenant is created. | Add these as assertions. Without them the "logTenantAdded only on create" claim has no pin. | VERIFIED |

Note for the implementer: the new tenant read inside addTenantForAdmin must use `tx.Where("id = ?", userID).Take(&t)`, never `Take(&t, userID)` (the AGENTS.md GORM trap with UUID ids).

## Verified clean
- Membership column set: the fork queries `tenant_id=user_id=id` with no status filter (auth.py:328; db_models query adds only the passed kwargs). The design's predicate is correct; the gap is only the missing pins (F5).
- File before transaction: on a failed transaction the file stays, holding a password for an account that does not exist. The fork does the same: it writes at auth.py:236 before save, and _remove_half_created_admin (:341-351) deletes only rows. The error stops the admin server (server.go:98-100), and the next start replaces the file with a new password. This is acceptable and matches the fork.
- The mutants are sound once the stated assertions exist: write-after-tx is killed by B1 and B2; nil-on-failed-write by B1; the early return by C1; the unconditional membership insert by C3; role repair by C4.
- Inactive configured admin: Go loops over superusers by email with no is_active filter (bootstrap.go:237), matching the fork (:275). Covered by :424 (u1 inactive); keep it in the C3 pin.
- Tenant status "0" counts as existing in both (fork get_by_id, Go :242); covered by :459's disabled tenant, which stays in the reworked C1 pin.
- No-active-admin refusal (:231-233), identity validation, and Bootstrap(false) are unchanged. TestBootstrapBackfillFailureLeavesNoTenant :773 still passes: the membership read fails, the transaction rolls back, 0 tenants; the next start gives 1+1.
- Hard-fact behaviour claims (Go and fork) are correct apart from the line numbers.

## Tests touched (by the design, as the implementer must handle them)
Flip or rework: :369 (B1), :646 (B1 rename variant), :728 (B2), :424 (C3), :459 (C1). New: C2, C4, C5, C6, C7-C9, the tenant-read error cell (or keep :803). Unchanged: :207, :257, :515, :572, :671, :773, :803 (if the prefix is kept), :821.

## Verdict
SHIP WITH FIXES. Correct the shape table (F1-F6) before code. The design itself is sound and matches the fork.
