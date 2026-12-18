# RC-798 plan: deactivating a user revokes API-key, beta-token and login access

Status: r0, draft for review (TIER regular, plan). The operator decided on 2026-12-18 that the lab session plans this,
not `Mythos_session`. Lab class **A** (fix before go-live). Branch `spike/go-qdrant-rc1`.

## Hard facts (checked this session)

- The defect: `resolveAPITokenIdentity` (`internal/service/user.go:820-840`) checks that the user exists and has a
  non-empty `access_token`. It never checks `is_active`. Deactivation (`internal/admin/service.go:418-440`) sets
  `is_active = "0"` and rewrites `access_token` to `INVALID_…`. That revokes JWT sessions but not API or beta keys.
- `entity.User.IsActive` is a `string`, `not null; default:1` (`internal/entity/user.go:35`). Only
  `LoginByEmail` reads it (`user.go:323`, `== "0"`).
- The lab MySQL (17j, read-only) has 4 users, all active, and 2 API tokens owned by active users. The defect is
  latent there.
- The unit tests use in-memory SQLite (`newAPITokenTestDB`, `user_resolve_api_token_test.go:38`). The forkquery
  store has `api_token_user_test.go` and a MySQL integration test (`store_mysql_integration_test.go`).
- The forkquery auth goldens (`auth_goldens_test.go`, `q1_auth_goldens.json`) pin JWT decoding only, not user
  loading. They are unaffected.

## Impact: every reader that turns a credential into a user

| # | Reader | Credential | Reached from | Checks `is_active` today | In scope |
|---|---|---|---|---|---|
| R1 | `UserService.resolveAPITokenIdentity` (`service/user.go:820`) | API key, beta key | `ResolveAPIToken` (`:792`) → `AuthMiddleware` (`handler/auth.go:168`), `BetaAuthMiddleware` (`:114`), `ResolveMCPUser` (`:50`), `upstreamRetrievalIdentity` (`server/api/fork_retrieval.go:289`); `ResolveBetaAPIToken` (`:807`) → `BetaAuthMiddleware` (`:129`), `SearchBotDetail` (`handler/searchbot.go:482`); `chatChannelExecutionKey` (`service/chat_channel_key.go:40`) | no | **yes (F1)** |
| R2 | forkquery `Authenticate` API-token block (`forkquery/route/auth.go:72-89`) → `DBStore.APITokenUser` + `DBStore.UserByID` (`store.go:318-330`) | API key | `forkquery/route/handler.go:48` (fork retrieval route) | no (`status` only, `store.go:303`) | **yes (F2)** |
| R3 | forkquery `jwtUser` → `DBStore.UserByAccessToken` (`store.go:315`) | JWT | same route | no, but the `INVALID_` rewrite revokes it | covered by F2's shared query |
| R4 | `UserService.ResolveAccessToken` (`service/user.go:529`) | JWT | `AuthMiddleware`, `ResolveMCPUser`, `upstreamRetrievalIdentity` | no, but the `INVALID_` rewrite revokes it | no change |
| R5 | `completePasswordLogin` (`service/user.go:333`) | password login, writes a new `access_token` | `LoginByEmail` (`:305`, the only routed login, `/auth/login`, and the admin login), `UserService.Login` (no route in this tree) | read-time only (`:323`); the write is guarded by `id AND password` | **yes (F3)**: the login race |

`api_token.go:62` and `:151` are writes that are scoped to the authenticated caller. They are reached only after
R1 or R4 has authenticated the caller, so F1 covers them. The enterprise router was not read; see "Not addressed".

## Fix

- **F1**: in `resolveAPITokenIdentity`, after the user load, refuse when `user.IsActive != "1"`
  (`CodeUnauthorized`, "user is disabled"). This fails closed on any value other than `"1"`. Every R1 route
  inherits it. `chatChannelExecutionKey` already `continue`s on an error, so it skips a deactivated user's key and
  tries the tenant's next key.
- **F2**: `DBStore.authUsers` adds `AND is_active = ?` with `"1"` to its shared query. Both `UserByID` (the
  API-token block) and `UserByAccessToken` (JWT) then answer no row for an inactive user, so `Authenticate`
  returns `""`. This deliberately departs from the fork's `_load_user`, which does not check `is_active`. Prod
  carries the same RC-798 twin (prod latent B) and fixes it in its own security plan. Update the comment at
  `store.go:292-294`.
- **F3**: `completePasswordLogin` adds `AND is_active = ?` with `"1"` to its `UPDATE … WHERE id = ? AND
  password = ?`. With `RowsAffected != 1` it refuses as it does today. This closes the race:
  - If the deactivation commits first, the login's update matches no row.
  - If the login commits first, the deactivation's `INVALID_` rewrite revokes the new token.
- No change to deactivation itself. Revoking at read time also covers a key that a deactivated user's in-flight
  request mints, and reactivation restores the keys without re-issuing them.

## Pins (one per cell; each mutation-tested by removing its guard)

| Pin | Cell | Expectation |
|---|---|---|
| P1 | `ResolveAPIToken`, owner `is_active = "0"` | `CodeUnauthorized`, nil identity |
| P2 | `ResolveBetaAPIToken`, owner `is_active = "0"` | refused |
| P3 | `chatChannelExecutionKey`: the first key's owner is inactive, the second key's owner is active and permitted | returns the second key |
| P4 | forkquery `DBStore` + `Authenticate`, API token of an inactive user (SQLite, the `api_token_user_test.go` harness) | `""` |
| P5 | `completePasswordLogin` when the row turned `is_active = "0"` after the read | refused; `access_token` unchanged in the DB |
| P6 | Controls: P1, P2 and P4 with an active owner still resolve. P5 with an active row logs in. | unchanged behaviour |

P3 needs the permission checker on SQLite. If its fixture is heavier than the unit, P3 may instead pin the narrower
claim: `resolveAPITokenIdentity` errors and the loop does `continue`. Report which form was used.

## Verification

- `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test
  ./internal/service/... ./internal/forkquery/route/... ./internal/handler/...` green.
- One mutation per guard (F1, F2, F3) fails its pin.
- Integration (`store_mysql_integration_test.go` tier): the F2 query runs on MySQL, where `is_active` is
  `varchar(1)`. Add one inactive-user cell there if the harness takes one cheaply. Otherwise record it as
  UNVERIFIED on MySQL.
- After the build, run the `--api` help. A lab deploy needs the operator's OK. Then smoke the route (one active key
  answers 200) and scan the logs.

## Not addressed

- The enterprise router and enterprise auth (`*_ee.go`) are in the downstream repository.
- A request authenticated before the deactivation finishes under the old identity. Auth is request-scoped.
- Prod twin: prod fixes it in its Mythos security plan, including prod's worse login race (`user.save()` writes the
  whole row and re-activates the user). Relay this plan's shape to prod once it has landed.

## Failure states

- A pin cannot be made to fail by its mutation: stop, report the pin and the mutant.
- P3's fixture is too heavy: fall back as described and record the narrower claim.
- A test outside the pins breaks because it builds users without `is_active`: the default is `"1"` in both the
  entity and SQLite AutoMigrate, so such a break means a fixture writes `""` explicitly. Fix the fixture, not the
  guard.
