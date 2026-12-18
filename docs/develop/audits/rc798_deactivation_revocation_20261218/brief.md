# Implementer brief: RC-798 (deactivation revokes API-key, beta-token and login access; RC-813 column-scoped writers)

Worktree `/home/jo/rf/ragflow_go-rc798`, branch `rc798/fix`, base `a249e8734f` (codegraph-indexed).

The plan is binding: `/home/jo/rf/ragflow_go/docs/develop/audits/rc798_deactivation_revocation_20261218/plan.md` r2.
Read it whole (161 lines). Follow the `production-change` skill. The repository rules are in
`/home/jo/rf/ragflow_go/.claude/CLAUDE.md` (AGENTS.md digest): legacy is liability, so delete rather than shim; no
compatibility wording; GORM binds string ids (`"id = ?"`).

Gate: `/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc798_gate.sh`. Read its header, `ALLOW`,
`CELLS`, `CITED` and `MUT_CELLS`.

## A. Hard facts (verified by the lead on `a249e8734f`)

- **Runner.** Go tests run only through the gate (it calls `wp17run.sh`), never raw `go test` or `go build`. The unit
  tier has no network and no services. The `it` tier runs `internal/forkquery/route` with tag `integration` against
  a throwaway database in the lab MySQL (`docker/go-lab-mysql-it.sh`, dropped on exit). Runs are serialized by
  `flock`; waiting on another unit's run is normal.
- **Code lookup.** CodeGraph first, run in the worktree: `codegraph explore|callers|impact <symbol>`. Serena
  `find_referencing_symbols` for method values (e.g. `r.handler.ChangePassword` in `admin/router.go:71`). Grep and
  Read for literals and prose. Leave `.codegraph/` and `.serena/` alone; never stage them.
- **Every plan anchor was re-checked by the lead and matches** (`service/user.go:333/529/749/764/820`,
  `admin/service.go:121/403/418/434/476/508`, `dao/user.go:122`, `forkquery/route/store.go:292/303/315`,
  `golden_test.go:512`, `chat_channel_key.go:40`, `dao/api_token.go:82`, `handler/user.go:407`, `entity/user.go:35`).
- **Deletion reach (lead, `codegraph callers` + grep):**
  - `UserDAO.Update` (`dao/user.go:122`): callers are only `admin/service.go:403, 444, 476, 508` and
    `service/user.go:785`. No test calls it.
  - `admin.Service.GetUserByToken` (`admin/service.go:120`): 0 callers (the comment in `handler/bot_test.go:1076`
    names it in prose only; leave or adjust that comment, it is not a caller).
  - `UserService.ChangePassword` (`service/user.go:765`) is called only by `UserHandler.ChangePassword`
    (`handler/user.go:423`), which has 0 callers and is not mounted. `service.ChangePasswordRequest`
    (`service/user.go:96`) is used only by those two and by the swagger comment at `handler/user.go:404`. No test
    references any of them. Delete all three together (plan W4).
- **W6 confirmed by the lead:** `UpdateUserSettings` builds `fields` from `password`, `access_token` (an `INVALID_`
  value on a password change), `nickname`, `avatar`, `language`, `color_schema`, `timezone` only
  (`service/user.go:712-743`). `is_active` is never among them. No change.
- **Timestamps.** `Model(&entity.User{}).Where("id = ?", id).Updates(map…)` runs `BaseModel.BeforeUpdate`
  (`entity/base.go:146`), which sets `update_time`/`update_date` as `Save` did. Keep that form; do not use
  `UpdateColumns` (it skips hooks).
- **F3 today:** `completePasswordLogin` (`service/user.go:333-352`) is `Model(&entity.User{}).Where("id = ? AND
  password = ?", user.ID, user.Password).Updates(access_token, last_login_time)` and refuses on `RowsAffected != 1`
  with `CodeAuthenticationError`. Add the `is_active` condition to that WHERE; keep the refusal as is.
- **F1 today:** `resolveAPITokenIdentity` (`:820-840`): user load, then the empty-`access_token` check, then
  `resolveUserAuthTenant`. Put the `IsActive != "1"` refusal right after the user load.
- **F5 today:** `ResolveAccessToken` (`:529-557`) reads the JWT secret with `server.GetSecretKey(ctx, kvrocks.Get())`
  (`server/variable.go:68`). That returns `server.GetConfig().GetSecretKey()` when non-empty, else it goes to the
  store. Existing admin tests swap the global config with `server.SaveConfig()` + `server.Init(...)`
  (`admin/bootstrap_test.go:968-978`, `admin/service_mysql_timeout_test.go:70`). P9 needs a secret: find the
  smallest way (a config the test loads, or an unexported package var in `service/user.go` defaulting to
  `server.GetSecretKey`). Name the form you used in the report. A JWT for the test is built with the helper
  `common/token_test.go` round-trips through (`ExtractAccessTokenContext`, `common/token.go:47`).
- **F2 today:** `DBStore.authUsers` (`forkquery/route/store.go:299-311`) is `Select("id, access_token").Where(where+"
  AND status = ?", …)`. Add `AND is_active = ?` with `"1"`. Update the comment at `:292-294`: it currently says the
  queries carry the fork's conditions; it must say this one deliberately departs from `_load_user` (RC-798), without
  compatibility wording.
- **F4 writers today** (`admin/service.go`): each does `ListByEmail` → checks → mutates the loaded struct →
  `s.userDAO.Update` (`Save`, full row by id). W3 `ChangePassword` (`:371-408`) returns nil early when the new
  password equals the stored one; W1 `UpdateUserActivateStatus` (`:418-447`) returns nil early when the status is
  unchanged (`:434`); W2 `GrantAdmin`/`RevokeAdmin` (`:455-481`, `:489-513`) return nil early when already in state.
  Keep every early return and every error message.
- **The read/write seam for P7/P8.** Either a package-level test hook called right after the writer's read (the
  `beginLeasePhase2Hook` form, `ingestion/knowledge_compile/restore_lease.go:168-171,214`: an unexported `var …
  func()`, nil in production), or a split into a read and a `write(ctx, id, …)` the test calls with stale input. One
  hook shared by the four writers is fine if each test sets and restores it. Name the form in the report.
- **Fixtures.** `entity.User.IsActive` defaults to `"1"` in the entity and in SQLite AutoMigrate. If an existing test
  breaks because it writes `""` explicitly, fix the fixture, not the guard (plan "Failure states"). The gate lists
  every existing test file you change; give each a one-line reason.
- **P3 harness:** `TestChatChannelRESTExecution` (`service/chat_channel_rest_test.go:14-40`) is the SQLite harness to
  build on. `GetByTenantID` (`dao/api_token.go:82-85`) has no ORDER BY, so C3 (both owners active) shows which key
  comes first; P3 makes that one's owner inactive and asserts the other key is returned.
- **P4 harness:** build P4/C4 on `openTestDB` (`forkquery/route/golden_test.go:512`) with `user` migrated, as a
  shared check function. `openTestDB` is swapped to MySQL **only** inside a test that first calls `mysqlTestDB(t)`
  (`store_mysql_integration_test.go:20-36`); a plain P4 runs on SQLite in every tier. So add the MySQL twins
  `TestRC798P4m_…` and `TestRC798C4m_…` to `store_mysql_integration_test.go` (it carries `//go:build integration`):
  each calls `mysqlTestDB(t)`, migrates what it needs, then runs the same check (the `TestAPITokenUserMySQL` shape,
  `:53`). Gate key `fi` checks P4m/C4m.
- **Reach beyond the five packages:** `upstreamRetrievalIdentity` (`internal/server/api/fork_retrieval.go:289`) calls
  both gated resolvers; gate key `apu` runs `internal/server/api`. `gate wide` runs the plan's recursive scope, and
  `gate compile` compiles every package under `cmd/`, `internal/` and `tools/` with every tag (`test/` imports nothing from `internal`), so a caller of a deleted symbol stops
  the gate.
- If a fact here or in the plan looks wrong against the code, STOP and report it with evidence. Don't work around it.

## B. Changes

Exactly the plan's F1–F5 plus the deletions:

| Fix | File | Change |
|---|---|---|
| F1 | `internal/service/user.go` | `resolveAPITokenIdentity`: after the user load, `if user.IsActive != "1"` → `CodeUnauthorized`, `"user is disabled"` |
| F2 | `internal/forkquery/route/store.go` | `authUsers`: `AND is_active = ?` with `"1"`; comment updated |
| F3 | `internal/service/user.go` | `completePasswordLogin`: WHERE adds `is_active = ?` with `"1"` |
| F4 | `internal/admin/service.go` | W1: `Updates{"is_active": target}` plus `"access_token": INVALID_…` when deactivating; W2: `{"is_superuser": v}`; W3: `{"password": hash}` only. Each `Model(&entity.User{}).Where("id = ?", user.ID).Updates(map[string]any{…})` |
| F5 | `internal/service/user.go` | `ResolveAccessToken`: after the user load, `IsActive != "1"` → `CodeUnauthorized` |
| del | `internal/admin/service.go` | `GetUserByToken` |
| del | `internal/dao/user.go` | `UserDAO.Update` |
| del | `internal/service/user.go`, `internal/handler/user.go` | `UserService.ChangePassword`, `ChangePasswordRequest`, `UserHandler.ChangePassword` with its swagger comment |
| doc | `docs/develop/go_lab_rebase_prompt.md` | new entry `## L114 — Deactivation revokes API keys, beta keys and login; admin user writers are column-scoped (register RC-798, RC-813; 2026-12-18)` after L113, in L113's form: F1, F3, F4, F5 edit upstream-owned code (upstream `origin/main`/`v1.1.0` read `IsActive` only in the email login); F2 departs from the fork's `_load_user`; the deletions; the pins by name and the gate path. Same commit as the code. |

F4 writes the error message `failed to update user: %w` as today.

## C. Pins (test names `TestRC798<cell>_<Description>`; one test per cell)

| Cell | Key | Expectation | Mutant (`MUT_CELLS` id): the guard it removes |
|---|---|---|---|
| P1 | su | `ResolveAPIToken`, owner `is_active="0"` with a non-empty `access_token` → `CodeUnauthorized`, nil identity | `su-f1-no-active-check`: F1 check removed |
| P2 | su | `ResolveBetaAPIToken`, same owner → refused | `su-f1-no-active-check` |
| P3 | su | `chatChannelExecutionKey`: first key's owner inactive, second active and permitted → second key | `su-f1-no-active-check` |
| P5 | su | `completePasswordLogin` with a user struct read as active while the row is `is_active="0"` → refused; the row's `access_token` unchanged | `su-f3-no-active-where`: the WHERE condition removed |
| P9 | su | `ResolveAccessToken` (valid JWT) for an inactive row whose `access_token` is live → `CodeUnauthorized` | `su-f5-no-active-check`: F5 check removed |
| P4 | fu | forkquery `DBStore` + `Authenticate`, API token of an inactive user (non-empty `access_token`) → `""` | `fu-f2-no-active-where` |
| P4m | fi | P4 on MySQL (`mysqlTestDB(t)` first) | `fi-f2-no-active-where` (same patch content as the `fu` one) |
| P7a | au | `GrantAdmin`: between read and write the row becomes `is_active="0"`, `access_token="INVALID_x"` → row keeps both; only `is_superuser` changed | `au-f4-grant-save`: the write restored to a full-row `Save(user)` of the loaded struct |
| P7b | au | `RevokeAdmin`, same | `au-f4-revoke-save` |
| P7c | au | admin `ChangePassword`, same; the new hash is written | `au-f4-chpw-save` |
| P8 | au | W1 deactivation after a concurrent password change between its read and write → the new hash survives, `is_active="0"`, `access_token` starts with `INVALID_` | `au-f4-activate-save` |
| C1, C2, C9 | su | P1, P2, P9 with an active owner still resolve | none (control) |
| C3 | su | P3 with both owners active: records which key `GetByTenantID` returns first, and P3 inactivates exactly that one | none |
| C5 | su | P5 with an active row logs in (token written) | none |
| C4, C4m | fu, fi | P4/P4m with an active owner resolves the user id | none |

Each mutant is the smallest edit that realizes its clause. A mutant for a deleted `UserDAO.Update` writes the full
row inline (`dao.DB.WithContext(ctx).Save(user)`). If a pin cannot be made red by its mutant, STOP and report it
(plan "Failure states"); don't loosen the pin.

## D. Fixed command list (stop on the first failure; reason only on a STOP)

Set `G=/home/jo/rf/ragflow_go/docs/develop/audits/scripted_steps_20261212/rc798_gate.sh` and run every command from
`/home/jo/rf/ragflow_go-rc798`.

1. **Impact first.** `codegraph impact` on `resolveAPITokenIdentity`, `ResolveAccessToken`, `completePasswordLogin`,
   `authUsers`, `UpdateUserActivateStatus`, `GrantAdmin`, `RevokeAdmin`, `Service.ChangePassword` and
   `UserDAO.Update`. Record each production caller and test reached in the report's "Impact checked" section;
   compare with §A and report any difference.
2. Implement §B (code and the L114 entry).
3. Write the pins in §C.
4. `bash $G go`.
5. `bash $G unit` (keys su fu au hu dau apu; or one call per key), then `bash $G wide`, then `bash $G compile`.
6. `bash $G it`.
7. **Commit** with explicit paths, never `git add -A` or `.`: `git add <files> && git commit -m "fix(auth): RC-798
   deactivation revokes API/beta keys and login; RC-813 column-scoped admin user writers"`.
   - Keep the author as configured in the worktree. Trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
   - `.codegraph/` and `.serena/` must not be staged.
8. **Mutants.** Write every mutant in `MUT_CELLS` as a `git diff` patch against the commit, to
   `/home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/mutants/<id>.patch`. Then `bash $G mutants`.
   - Every mutant must be KILLED. On SURVIVED or PARTIAL: fix the pin, re-run steps 4-6, amend, re-run `mutants`.
   - The base dry run (lead, `a249e8734f`, `CHECK_NAMES=0`) was green on every key, `wide` and `compile`: any red is
     yours.
9. `git -C /home/jo/rf/ragflow_go-rc798 status --short` shows no tracked changes. Then report.

Never edit the gate or a file under test while a gate run is in flight: bash reads the script as it runs.

## E. Report

Write it to `/home/jo/rf/ragflow_go/docs/develop/audits/rc798_deactivation_revocation_20261218/impl_report.md`, then
return a short summary. It contains:
- the commit SHA;
- every gate step's `ok` or `STOP` line, verbatim;
- the mutants table (`rc798-evidence/mutants.tsv`);
- the "Impact checked" section;
- every existing test file changed, each with a one-line reason;
- the seam form for P7/P8 and the secret-key form for P9;
- any fact you challenged;
- anything UNVERIFIED;
- failures in the fixed shape: UNIT, VERDICT, REASON, EVIDENCE (file:line or command output), SCOPE.
