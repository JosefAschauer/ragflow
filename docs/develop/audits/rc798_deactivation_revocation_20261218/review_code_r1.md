Reviewer: codex gpt-6.2-sol (profile: default) — Codex binary 0.179.0; findings verified in-model against /home/jo/rf/ragflow_go-rc798 @ 408c8029f5

# RC-798 code review r1 — diff a249e8734f..408c8029f5

## Impact checked
- resolveAPITokenIdentity (service/user.go:800): ResolveAPIToken -> AuthMiddleware (handler/auth.go:168 fallback), BetaAuthMiddleware, ResolveMCPUser (auth.go:50), upstreamRetrievalIdentity (server/api/fork_retrieval.go:289); ResolveBetaAPIToken -> BetaAuthMiddleware, SearchBotDetail; chatChannelExecutionKey (service/chat_channel_key.go:40, err -> continue to next key). [codegraph (Codex) + grep]
- ResolveAccessToken (service/user.go:524, guard :546): AuthMiddleware (auth.go:166), BetaAuthMiddleware JWT branch (auth.go:108), ResolveMCPUser (auth.go:47), upstreamRetrievalIdentity (fork_retrieval.go:287), admin resolveAdminIdentity (admin/stub.go:37), UserHandler.Logout (handler/user.go:325). Every caller treats err != nil as unauthenticated / falls back to API-key resolution, which also fails for a JWT -> 401. [grep, read]
- completePasswordLogin (service/user.go:327): LoginByEmail (:324, routed /auth/login and admin login) and UserService.Login (:291; only caller UserHandler.Login, unrouted — admin/router.go:51 mounts admin.Handler.Login). [grep]
- DBStore.authUsers (forkquery/route/store.go:302): UserByID, UserByAccessToken. [codegraph (Codex)]
- admin UpdateUserActivateStatus / GrantAdmin / RevokeAdmin / ChangePassword: each reached only by its admin handler; userWriteHook set only by internal/admin/rc798_column_writes_test.go. [grep]
- Deleted UserDAO.Update, admin GetUserByToken, UserService.ChangePassword, ChangePasswordRequest, UserHandler.ChangePassword: no remaining Go, swagger, or web/src references; only a comment in internal/handler/bot_test.go:1076 (upstream text) and docs. common.ErrNotAdmin (common/error_code.go:131) now has no reference in this tree. [grep]
- Remaining access_token writers: completePasswordLogin, admin Logout (admin/service.go:114), UserService Logout (user.go:568), deactivation. [grep]

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | non-blocking (follow-up) | internal/service/user.go:546; internal/handler/user.go:325; internal/admin/service.go:434 | F5 makes logout of an inactive user with a still-live access_token return 401 without rotating the token; a later reactivation (writes is_active only) revives that session. Only reachable when a row was deactivated outside UpdateUserActivateStatus (manual DB edit, e.g. bootstrap.go:232's "update is_active in db manually"), since the admin path already rotates the token. | Either accept and record, or rotate access_token on reactivation (columns["access_token"]="INVALID_"+token when isActive) so reactivation never revives an old session. | VERIFIED (code); affected rows in lab unverified |
| 2 | non-blocking | internal/admin/service.go:125-128 (updateUserColumns), callers :418/:460/:492/:393 | Map-form Updates matching 0 rows returns nil, so a writer whose target was deleted between read and write reports success ("Activation status updated", admin/handler.go:444). The old Save would have re-inserted the deleted row (worse); the column write is the right direction. | Check RowsAffected == 0 and return a not-found error (no-op Updates on unchanged values still affect 1 row on MySQL only with CLIENT_FOUND_ROWS — check the DSN before relying on it; update_time always changes via BeforeUpdate, so RowsAffected is 1 for an existing row). | VERIFIED |
| 3 | non-blocking (doc) | docs/develop/go_lab_rebase_prompt.md:5651, :5655 | (a) "a login racing a deactivation issues no session": if the login UPDATE commits first, a signed token is returned, but deactivation then overwrites access_token, so the session is dead — accurate wording is "no live session". (b) "Upstream reads IsActive only in the email login": origin/main also reads it in admin GetUserByToken, DeleteUser, UpdateUserActivateStatus and bootstrap (admin/service.go:130/374/468/1480) — say "as an auth gate only in the email login". | Edit L114 wording only. | VERIFIED (git grep origin/main) |
| 4 | follow-up | internal/common/error_code.go:131 | common.ErrNotAdmin lost its only user (deleted GetUserByToken). Legacy-is-liability rule says delete; but enterprise code (out of tree) may reference it. | Delete only after checking the enterprise repo; otherwise record. | VERIFIED in-tree; ee unknown |
| 5 | follow-up (pre-existing, upstream text) | internal/handler/bot_test.go:1076 | Comment names GetUserByToken, which no longer exists; the code below it uses ResolveAccessToken. | Comment-only edit, or leave as upstream text. | VERIFIED |

## Narrow questions — answers
1. F3/F4 race: no interleaving leaves an inactive user with a live token through the routed paths. Deactivation first -> login UPDATE (is_active='1' predicate) matches 0 rows -> refused (P5). Login first -> deactivation overwrites access_token with INVALID_ and F5/F2 refuse anyway. Grant/revoke write only is_superuser, admin ChangePassword only password, deactivation only is_active+access_token, login only access_token+last_login_time: no writer puts back a stale is_active or password (P7a-c, P8). Password change before login write -> old-hash predicate fails. Residual, not a defect: UpdateUserActivateStatus's early return (admin/service.go:430) uses the pre-hook read, so two contradictory concurrent admin activate/deactivate commands resolve by ordering — admin-vs-admin, no security effect.
2. F5 reach: refusing inactive users in admin auth, BetaAuthMiddleware JWT branch, MCP and fork retrieval is correct; each falls back to API-key resolution, which also refuses (F1), giving 401 / existing codes. Logout: see finding 1 (narrow).
3. Vanished row: acceptable direction (no resurrection), but false success — finding 2.
4. Deletions: unreferenced (routes, swagger annotations removed with the handler, web/src has no setting/password call, tests none). ErrNotAdmin now dead in-tree — finding 4.
5. Pins: each P1–P9 asserts its cell with a paired control. P3 is adequate: the is_active check sits in resolveAPITokenIdentity, before any binding-type branch, so a chat binding would take the same path; C3 fixes the key order. userWriteHook: nil in production (only a nil check on the hot path), admin package tests do not call t.Parallel, each test restores it via t.Cleanup — no leak or race.
6. Rebase entry: accurate apart from finding 3.

## Verified clean
- Map Updates still writes update_time/update_date via BeforeUpdate (given, entity/base.go:146).
- Unrouted UserService.Login (no IsActive check, only Status) now also refuses inactive users through F3 — tightening, no routed effect.
- LoginByEmail's read check is `IsActive == "0"` while F3 requires `= "1"`: a non-0/1 value would get "invalid email or password" instead of Forbidden; no writer produces such values. Not a finding.

## Tests touched
internal/admin/rc798_column_writes_test.go, internal/forkquery/route/rc798_inactive_user_test.go, internal/forkquery/route/store_mysql_integration_test.go, internal/service/rc798_deactivation_test.go. Not re-run (gate green per brief).

## Side effect
Codex's Serena initialisation created an untracked /home/jo/rf/ragflow_go-rc798/.serena/ directory; no tracked file changed (git status shows only ?? .codegraph/ ?? .serena/). Do not stage it.

## Verdict
ACCEPT-WITH-FIXES — no blocking defect. Fix 3 (doc wording) before merge; decide 1 and 2 (small, local to admin/service.go) or record them; 4 and 5 are follow-ups.
