# Review r1: inv179 implementation diff (TIER regular)

Reviewer: codex gpt-6.1-sol (profile: default), merged with an in-model pass; every finding verified against the worktree.
Scope: `git -C /home/jo/rf/ragflow_go-inv179 diff` (internal/admin/bootstrap.go, bootstrap_test.go), base 4ec0a6fbd.
Codex raw output: /tmp/ragflow-go-codex-review-inv179-diff-r1-e0213.out (EXIT 0, verdict SHIP, no defects).
Tree after Codex: the two `M` files unchanged; a new untracked `.serena/` dir appeared in the worktree (Codex's Serena MCP; not source, do not stage).

## Impact checked (codegraph CLI in the worktree index; Codex added Serena find_referencing_symbols for adminRowsAdded)
- Bootstrap <- Run (internal/server/admin/server.go:98, `adminService.Bootstrap(args.InitSuperUser)`) + 19 test functions.
- initDefaultAdmin <- Bootstrap. createDefaultAdmin <- initDefaultAdmin. addTenantForAdmin <- createDefaultAdmin, initDefaultAdmin.
- writeBootstrapPasswordFile <- createDefaultAdmin. logTenantAdded <- adminRowsAdded.log <- both transaction callers (after commit).
- Writers reached: user, tenant, user_tenant rows and the password file, only under --init-superuser.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low | bootstrap_test.go:833-881 (B2), bootstrap.go:378, :400 | Both B2 subtests drop a table, so the failure now comes from the tenant/membership READ, not from an insert; neither `tx.Create` error return in addTenantForAdmin is pinned (a mutant that ignores a Create error survives). | One B2 variant with a SQLite `BEFORE INSERT ... RAISE(ABORT)` trigger on tenant and on user_tenant; or record as a gap. | VERIFIED |
| 2 | Low | bootstrap_test.go:534-535 (C4) | C4 seeds two rows of one role, so dedup is pinned but `sort.Strings` is not; a multi-role line would follow map order. | Make C4's second row another non-owner role and pin the sorted list, e.g. `['admin', 'normal']`. | VERIFIED |
| 3 | Low | bootstrap_test.go:883-911 (C6) | The membership-read failure is pinned only with a missing tenant; C6 as designed (tenant exists, membership read fails) has no pin. (Codex) | Optional extra cell; no implementation defect found. | VERIFIED |
| 4 | Low | bootstrap.go:421 | The role-mismatch error is logged inside the transaction, so in the state "no tenant + non-owner self-row" it precedes the after-commit "Added tenant" line (fork order is tenant line first). The line describes read rows, so it stays true on rollback; order only. | None required. | VERIFIED |

## Verified clean
- Order: no-env path writes the file before any row; failure logs the fork's text byte-for-byte (fork auth.py:238-242) and returns `can't init admin: the bootstrap password file could not be written` (design wording; fork says `Can't init admin: ... written.`, Go error-style casing). No row, no warning (B1 pins both triggers).
- Transactions: user+tenant+membership in one tx; both `added.log` calls run only after `Transaction` returns nil (B2 pins no "Added" and no warning on failure).
- Shadowing: `var err error` inside each closure shadows the outer err, but `added` is assigned with `=` to the outer variable; closure errors propagate via return. No leak.
- Repair semantics vs fork add_tenant_for_admin (:309-338): tenant only if absent (any status), memberships by (tenant_id, user_id) with no status filter, none -> owner insert + fork info line text, any owner -> no log, otherwise error with Python list repr (StrRepr, `", "` join, sorted dedup set).
- `tx.Where("id = ?", userID).Take(&tenant)` (AGENTS.md GORM trap respected).
- Error prefixes: `failed to read the default admin's tenant: ` reaches initDefaultAdmin unwrapped (C6' :913 HasPrefix) and createDefaultAdmin wrapped under `failed to add tenant for admin: ` (B2 :833 HasPrefix).
- Comments accurate; no migration/compat wording.
- UserTenant.Role is `not null` string, so the fork's `str(None)` case cannot arise.

## Cell -> pin
B1 :371 (mkdir) + :748 (rename); B2 :833; B3 :257; B4 :207; C1 :469; C2/C4/C4'/C5/C7/C8/C9 table :518; C3 :433; C6 :883 (tenant missing, see F3); C6' :913. Mutants Q1-Q8 killed per the invoker (not re-run here).

## Verdict
SHIP. Nothing blocks; F1-F3 are coverage gaps (F2 a one-line strengthening), F4 a log-order note. All four are in the new code's tests/logging, not regressions of prior behaviour.
