# 3b slice inv-179a/c: the bootstrap password file comes first; owner membership repaired on start (design, 2026-10-27)

Port list items 2 and 3 of `revendor_r34_enumeration.md` (:390-391); fork commit `90ca91295` (inv-176..179).

## Hard facts (verified this session)

- Main checkout `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1` at `4ec0a6fbd`; fork bytes read at
  `9b5b74784`. `admin/server/auth.py` is unchanged between `90ca91295` and `9b5b74784` (empty `git log`).
- Fork `admin/server/auth.py` at `9b5b74784`:
  - `init_default_admin` (:213-306), no superuser, no password env: `_write_bootstrap_password_file` runs **before**
    `UserService.save`; when it returns None, it logs an error and raises `AdminException("Can't init admin: the
    bootstrap password file could not be written.", 500)`. No account is created (:232-243).
  - A failed tenant step removes the half-created rows (`_remove_half_created_admin`, :341-351).
  - Existing configured admin (:276-279): `add_tenant_for_admin` on every start; it is idempotent (:309-338):
    tenant missing → insert; no `(tenant_id=user, user_id=user)` membership → insert the owner membership; a
    membership exists but none has role `owner` → log an error naming the found roles, no repair, no failure.
- Go `internal/admin/bootstrap.go`:
  - `createDefaultAdmin` (:274-337): user + tenant + membership in one transaction (:304-314), then
    `writeBootstrapPasswordFile` (:322); a write failure logs and returns nil, so the account exists with a password
    nobody knows. Pinned by `TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin` (`bootstrap_test.go:369`).
  - `initDefaultAdmin` existing-admin branch (:236-255): returns nil as soon as the tenant row exists; only a
    missing tenant is backfilled, together with a new membership (`addTenantForAdmin`, :345-360). A missing
    membership under an existing tenant is never repaired; a missing tenant with a surviving membership would
    insert a second membership.
- Go's single transaction already gives the fork's "no half-created superuser" (`TestBootstrapTenantFailureLeavesNoSuperuser`, :728).

## Impact checked

- `codegraph callers`: `Bootstrap` ← admin server start (`cmd/ragflow_server.go`, admin mode; to cite exact line in
  the implementation report); `initDefaultAdmin` ← `Bootstrap`; `createDefaultAdmin` ← `initDefaultAdmin`;
  `addTenantForAdmin` ← `createDefaultAdmin`, `initDefaultAdmin`; `writeBootstrapPasswordFile` ← `createDefaultAdmin`.
  Tests in `internal/admin/bootstrap_test.go` (list at :140-850).
- Writers reached: the `user`, `tenant`, `user_tenant` tables at admin start only. No API path calls these.

## Design

1. `createDefaultAdmin`: when no password env is set, write the file first. `""` → log the fork's error text
   (no superuser created; make the logs directory writable or set `ADMIN_DEFAULT_PASSWORD`, then restart) and
   return `errors.New("can't init admin: the bootstrap password file could not be written")`, before any row is
   written. The success warning moves after the transaction unchanged. The env branch is unchanged.
2. `addTenantForAdmin(tx, userID, nickname)` becomes idempotent, as the fork's: create the tenant only when absent;
   read the `(tenant_id = userID, user_id = userID)` memberships; none → create the owner membership; some, none
   `owner` → `logBootstrapError` naming the sorted roles, return nil. It returns whether it created the tenant, so
   `logTenantAdded` keeps firing only then; a created membership logs the fork's info line.
3. `initDefaultAdmin` existing-admin branch: drop the early `return nil` on an existing tenant; always run
   `addTenantForAdmin` in a transaction for the configured admin. Read errors still stop the start.

## Shape table (one pin per cell; SQLite test DB as the existing bootstrap tests)

| # | state before | env | expected |
|---|---|---|---|
| B1 | no superuser | none, file write fails | error; no user, tenant or membership row (flips :369) |
| B2 | no superuser | none, file writable, tenant step fails | error; no rows; the file exists (written first) |
| B3 | no superuser | none, file writable | rows + file (existing :257) |
| B4 | no superuser | `ADMIN_DEFAULT_PASSWORD` | rows, no file (existing :207) |
| C1 | admin + tenant, no membership | — | owner membership created; tenant untouched |
| C2 | admin, no tenant, no membership | — | both created (existing :424) |
| C3 | admin, no tenant, owner membership | — | tenant created; still one membership |
| C4 | admin + tenant, membership role `normal` only | — | nil; no new row; error log names `normal` |
| C5 | admin + tenant + owner membership | — | no writes (existing :459) |
| C6 | admin + tenant, membership read fails | — | error |

Mutants: write the file after the transaction again (B1, B2 fail); return nil on a failed write (B1); keep the
early return on an existing tenant (C1); insert a membership whenever the tenant is created (C3); repair a
non-owner role (C4).

## Verification

`GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh -count=1 ./internal/admin/...`, the
Go all-unit run, build and `--admin --help`. Register: none (the fork fixed it; lab gap).

## Amendments after review r1 (`review_inv179_design_r1.md`, SHIP WITH FIXES; all ten findings verified)

1. Existing tests that change (F1-F4): `TestBootstrapKeepsAnExistingTenant` (:459) is really C1 → reworked as C1
   (one owner membership created, tenant untouched, no "Added tenant" log), and a real C5 is added;
   `TestBootstrapBackfillsTheConfiguredAdminsTenant` (:424) is really C3 → reworked (exactly one membership),
   and a real C2 is added; `TestBootstrapTenantFailureLeavesNoSuperuser` (:728) becomes B2 (file exists, no
   success warning); `TestBootstrapPasswordFileFailedReplaceLeavesNoTemporaryFile` (:646) is a B1 variant
   (error, no rows; temp-file checks kept); `TestBootstrapPasswordFileWriteFailureStillCreatesTheAdmin` (:369)
   becomes B1 and is renamed `...RefusesTheAdmin`.
2. (F5) C7 owner membership with status "0" → no write; C8 only another user's membership in the admin's tenant
   → owner membership created; C9 the admin is a member of another tenant only → created.
3. (F6) C6' tenant-read error keeps the prefix "failed to read the default admin's tenant: " (:803 unchanged).
4. (F7) C4 pins the fork's text `(found roles: ['normal']); fix the user_tenant row manually.` (de-duplicated,
   sorted, Python list repr via `pyvalue.StrRepr`); C4' owner+normal → no log, no write.
5. (F8) `addTenantForAdmin` returns (tenantCreated, membershipCreated); both log lines fire after commit.
6. (F10) Absent-log assertions: B1 no "is NOT recoverable" line (removed), B2 no success warning, "Added tenant"
   only when a tenant was created.
7. (F9) Go line numbers (reviewer): `initDefaultAdmin` 214-276, existing-admin branch 235-256, `createDefaultAdmin`
   278-340, transaction 310-320, password write 328, `addTenantForAdmin` 350-364. Bootstrap caller:
   `internal/server/admin/server.go:98`, reached from `cmd/ragflow_server.go:522`.
8. Tenant read uses `tx.Where("id = ?", userID).Take(&t)` (AGENTS.md GORM trap).
