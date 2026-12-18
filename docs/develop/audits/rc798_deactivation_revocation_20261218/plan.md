# RC-798 plan: deactivating a user revokes API-key, beta-token and login access

Status: **r2, accepted.** Review r1 (Codex gpt-6.2-sol, ACCEPT-WITH-FIXES) raised six findings, all applied:
1. F4/W3 writes the password only.
2. Pins P7a–c, P8 and the verification scope.
3. F5 plus a pre-deploy check.
4. P3 in full form.
5. Table corrections.
6. Controls split from the mutation pins.

The findings are in `review_r1.md`. The implementer follows the `production-change` skill. The operator decided on 2026-12-18 that the lab session plans this,
not `Mythos_session`. Lab class **A** (fix before go-live). Branch `spike/go-qdrant-rc1`.

## Hard facts (checked this session)

- The defect: `resolveAPITokenIdentity` (`internal/service/user.go:820-840`) checks that the user exists and has a
  non-empty `access_token`. It never checks `is_active`. Deactivation (`internal/admin/service.go:418-440`) sets
  `is_active = "0"` and rewrites `access_token` to `INVALID_…`. That revokes JWT sessions but not API or beta keys.
- `entity.User.IsActive` is a `string`, `not null; default:1` (`internal/entity/user.go:35`). It is read
  by `LoginByEmail` (`user.go:323`, `== "0"`), by `admin/service.go:130` and `:328`, and by `bootstrap.go:226`.
  None of these is a credential resolver.
- `admin.GetUserByToken` (`admin/service.go:121`) resolves a token to a user, but it has 0 callers. Delete it with
  this unit.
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

| # | Python reader | Lab reach |
|---|---|---|
| R6 | vendored `_load_user` (`vision_sidecar/vendor/api/apps/__init__.py`) | none. No lab mode serves `api.apps`: the compose services run only the Go binary (`--api`, `--ingestor`, `--admin`, `docker/compose.go-app.yml:82,156,193`). The canonical query mode refuses to load `api.apps` (`canonical_answer.py:308`, `canonical_bootstrap.py:766`). The q1e oracle harness imports it offline and sets `g.user` through its own `before_request` hook (`harness/q1e_prod_retrieval.py:702`), so no token is resolved there. |

## Impact: every writer of `is_active` and `access_token`

F1–F3 make `is_active` the only gate on API and beta keys. A writer that puts a stale `is_active = "1"` back
therefore reopens the defect.

| # | Writer | Statement | Routed | Stale write-back possible | In scope |
|---|---|---|---|---|---|
| W1 | `admin.UpdateUserActivateStatus` (`admin/service.go:418-447`) | `ListByEmail` read, then `UserDAO.Update` = `Save(user)`, a full row by id (`dao/user.go:122-123`) | `PUT /users/:username/activate` (`admin/router.go:72`) | yes: it writes back the `password` it read, which undoes a concurrent password change | **yes (F4)** |
| W2 | `admin.GrantAdmin` (`:476`), `admin.RevokeAdmin` (`:508`) | read, then `Save(user)` | `admin/router.go:73-74` | **yes**: a grant that read before a deactivation commits writes `is_active = "1"` and the old `access_token` back. That re-activates the user and revives their JWT. | **yes (F4)** |
| W3 | `admin.ChangePassword` (`:403`) | read, then `Save(user)` | `admin/router.go:71` | **yes**, as in W2 | **yes (F4)** |
| W4 | `UserService.ChangePassword` (`service/user.go:764-789`) | `Save(user)` of the request's user | no route in this tree (`UserHandler.ChangePassword`, `handler/user.go:407`, is not mounted) | yes, if mounted | **yes (F4)**: same DAO call; deleted together |
| W5 | `completePasswordLogin` (`service/user.go:333-345`) | `Updates(access_token, last_login_time)` WHERE `id, password` | `/auth/login` | writes only the token | F3 |
| W6 | `UserService.UpdateUserSettings` (`:749`) | `Updates(fields)` WHERE `id` | settings route | `fields` is built from the request; `is_active` is not among them (to be confirmed by the implementer, cite the line) | no change |
| W7 | `UserDAO.UpdateAccessToken` (`dao/user.go:127`), from `admin/service.go:114` and `service/user.go:562` | `Update("access_token")` by primary key | the admin logout and the user logout; both write `INVALID_` values only | token column only | no change |
| W8 | `admin.CreateUser` / registration (`service/user.go:170`, `admin/service.go:187`), `bootstrap.go:298`, labdata `columns.go:354` | `Create` with `"1"` | yes | new row | no change |

W2/W3 are a lost-update race between admin actions. Registered as **RC-813** (lab C, pre-existing). It is fixed in
this unit because it reopens RC-798.

- **F4**: W1–W3 write only the columns they change, with `Model(&entity.User{}).Where("id = ?", id).Updates(map…)`:
  - W1: `is_active`, plus `access_token` when deactivating. The deactivation writes `access_token`
    unconditionally by id, which F3's race argument needs.
  - W2: `is_superuser`.
  - W3: `password` only. The admin password change does not rotate the token today (`admin/service.go:401-403`).
    Writing the loaded `access_token` would put an old token back over a concurrent deactivation's `INVALID_`
    rewrite, which is review r1 finding 1.
- **F5** (review r1 finding 3): `ResolveAccessToken` (`service/user.go:529-557`) also refuses `IsActive != "1"`
  after its user load. Before F3, the login race could leave an inactive row with a live token. A repeat
  deactivation cannot clear it, because it returns early when the status is unchanged (`admin/service.go:434`).
  F2 already gates the forkquery JWT the same way.
  - Pre-deploy read-only check: `SELECT COUNT(*) FROM user WHERE is_active <> '1' AND access_token NOT LIKE
    'INVALID_%'`. Record the count.
- W4 has no route. Delete it with its handler, or convert it the same way if a current caller needs it; the
  implementer cites which.
- `UserDAO.Update` (`Save`) then has no caller and is deleted.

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
- Upstream has no fix. `origin/main` and `v1.1.0` read `IsActive` only in the email login (`user.go:315` and
  `:321`). F1, F3 and F4 edit upstream-owned code, and F2 departs from the fork's `_load_user`. Record all four in
  `docs/develop/go_lab_rebase_prompt.md` in the same commit as the code.
- Deactivation keeps its effect (F4 changes only its write form). Revoking at read time also covers a key that a deactivated user's in-flight
  request mints, and reactivation restores the keys without re-issuing them.

## Pins (one per cell; each mutation-tested by removing its guard)

| Pin | Cell | Expectation |
|---|---|---|
| P1 | `ResolveAPIToken`, owner `is_active = "0"` | `CodeUnauthorized`, nil identity |
| P2 | `ResolveBetaAPIToken`, owner `is_active = "0"` | refused |
| P3 | `chatChannelExecutionKey`: the first key's owner is inactive, the second key's owner is active and permitted | returns the second key |
| P4 | forkquery `DBStore` + `Authenticate`, API token of an inactive user (SQLite, the `api_token_user_test.go` harness) | `""` |
| P5 | `completePasswordLogin` when the row turned `is_active = "0"` after the read | refused; `access_token` unchanged in the DB |
| P7a, P7b, P7c | F4: `GrantAdmin`, `RevokeAdmin` and admin `ChangePassword`, each after the row turned `is_active = "0"` and `access_token = INVALID_x` between the writer's read and its write | the row keeps `is_active = "0"` and `INVALID_x`; only the writer's own column changed |
| P8 | F4: W1 deactivation after a concurrent password change | the new `password` hash survives, `is_active = "0"`, `access_token` starts with `INVALID_` |
| P9 | F5: `ResolveAccessToken` for an inactive row whose `access_token` is still live | `CodeUnauthorized` |

The mutation for each pin removes its guard. For P7 and P8 that means restoring `Save(user)`. P7 and P8 need a
seam between the writer's read and its write. Use a package-level test hook called after the read, like
`beginLeasePhase2Hook` in `knowledge_compile/restore_lease.go`, or split each writer into a read and a
`write(ctx, id, …)` that the test calls with stale input. The implementer names the form used.

P3 uses the full form on the existing `TestChatChannelRESTExecution` SQLite harness
(`service/chat_channel_rest_test.go:14-40`). It includes a control where both owners are active, to show which
key `GetByTenantID` returns first: it has no ORDER BY (`dao/api_token.go:82-85`).

Controls (not mutation-tested, behaviour kept):

- P1, P2, P4 and P9 with an active owner still resolve.
- P5 with an active row logs in.
- An inactive owner in P1, P2 and P4 keeps a non-empty `access_token`, as a real deactivation leaves it. That way
  the existing empty-token check cannot mask the guard.

## Verification

- `WT=/home/jo/rf/ragflow_go bash docs/develop/audits/wp17_merge_plan_v110_20261207/inputs/u3/wp17run.sh test
  ./internal/service/... ./internal/forkquery/route/... ./internal/handler/... ./internal/admin/... ./internal/dao/...`
  green.
- One mutation per fix (F1, F2, F3, F5 and each F4 writer) fails its pin.
- Integration: build P4 on `openTestDB` (`forkquery/route/golden_test.go:512`) and migrate `user`.
  `store_mysql_integration_test.go:23-34` swaps that harness to MySQL, so P4 also runs there in the `integration`
  tier.
- After the build, run the `--api` help. A lab deploy needs the operator's OK. Then smoke the route (one active key
  answers 200) and scan the logs.

## Not addressed

- The enterprise router and enterprise auth (`*_ee.go`) are in the downstream repository.
- A deactivated user's beta share links, bots and chat channels stop working. This is intended:
  `chatChannelExecutionKey` falls through to another member's key, if there is one.
- A request authenticated before the deactivation finishes under the old identity. Auth is request-scoped.
- Prod twin: prod fixes it in its Mythos security plan, including prod's worse login race (`user.save()` writes the
  whole row and re-activates the user). Relay this plan's shape to prod once it has landed.

## Failure states

- A pin cannot be made to fail by its mutation: stop, report the pin and the mutant.
- P3's fixture is too heavy: fall back as described and record the narrower claim.
- A test outside the pins breaks because it builds users without `is_active`: the default is `"1"` in both the
  entity and SQLite AutoMigrate, so such a break means a fixture writes `""` explicitly. Fix the fixture, not the
  guard.
