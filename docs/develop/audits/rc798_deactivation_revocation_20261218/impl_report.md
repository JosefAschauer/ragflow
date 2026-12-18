# RC-798 implementation report

Worktree `/home/jo/rf/ragflow_go-rc798`, branch `rc798/fix`, base `a249e8734f`.

**Commit: `408c8029f5`** ("fix(auth): RC-798 deactivation revokes API/beta keys and login; RC-813 column-scoped
admin user writers"). After the commit and the mutant run, `git status --short` shows only `?? .codegraph/`, which was
not staged. Nothing was pushed or deployed. The only lab data touched was the throwaway database that the `it` tier
creates on the lab MySQL (`go-lab-mysql-it.sh`) and drops on exit.

## Gate steps (verbatim)

```
ok   step=scope+gofmt 9 files
existing test files changed (1; each needs a reason in the report): internal/forkquery/route/store_mysql_integration_test.go
ok   step=unit-su whole package ok, cells PASS: P1 P2 P3 P5 P9 C1 C2 C3 C5 C9, cited PASS: 1 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/unit_su.log)
ok   step=unit-fu whole package ok, cells PASS: P4 C4, cited PASS: 1 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/unit_fu.log)
ok   step=unit-au whole package ok, cells PASS: P7a P7b P7c P8, cited PASS: 0 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/unit_au.log)
ok   step=unit-hu whole package ok, cells PASS: none, cited PASS: 0 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/unit_hu.log)
ok   step=unit-dau whole package ok, cells PASS: none, cited PASS: 0 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/unit_dau.log)
ok   step=unit-apu whole package ok, cells PASS: none, cited PASS: 0 (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/unit_apu.log)
ok   step=wide 28 packages ok (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/wide.log)
ok   step=compile every package with every tag (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/compile.log)
ok   step=it-fi whole package ok (tag integration, mysql runner), cells PASS: P4m C4m, 0 SKIP (log /home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/it_fi.log)
ok   step=mutants-control fu: P4
ok   step=mutants-control fi: P4m
ok   step=mutants-control au: P7a P7b P7c P8
ok   step=mutants-control su: P1 P2 P3 P5 P9
ok   step=mutants 9/9 killed by every listed cell
```

The `go`, `unit`, `wide`, `compile` and `it` steps ran on the uncommitted tree. They were not re-run after the commit
because the commit staged exactly the files those steps checked. The `mutants-control` step re-ran every pin cell on
the clean HEAD, and each passed.

## Mutants (`rc798-evidence/mutants.tsv`)

| id | verdict |
|---|---|
| au-f4-activate-save | KILLED (failing: P8) |
| au-f4-chpw-save | KILLED (failing: P7c) |
| au-f4-grant-save | KILLED (failing: P7a) |
| au-f4-revoke-save | KILLED (failing: P7b) |
| fi-f2-no-active-where | KILLED (failing: P4m) |
| fu-f2-no-active-where | KILLED (failing: P4) |
| su-f1-no-active-check | KILLED (failing: P1 P2 P3) |
| su-f3-no-active-where | KILLED (failing: P5) |
| su-f5-no-active-check | KILLED (failing: P9) |

The patches are in `/home/jo/rf/ragflow-go-lab/build-wp17/rc798-evidence/mutants/`, generated against `408c8029f5`. I
read every failure message in `mutant_*.log`. Each one is the pin's own assertion, not a build error:
- P7a, P7b and P7c read `is_active="1"` after the write.
- P8 reads the old password.
- P4 and P4m answer `"rc798-user"`.
- P1, P2 and P9 answer `identity=rc798-user code=0`.
- P3 answers `member-key`.
- P5 answers `code=0`.

Each F4 mutant restores the full-row write inline: it sets the loaded struct's field, then calls
`dao.DB.WithContext(ctx).Save(user)`.

## Impact checked

I ran `codegraph callers` and `codegraph impact` inside the worktree.

- **`resolveAPITokenIdentity`** (`service/user.go:820`)
  - Callers: `ResolveAPIToken` (:802), `ResolveBetaAPIToken` (:817), `chatChannelExecutionKey` (`chat_channel_key.go:40`).
  - Tests: `TestResolveAPITokenIdentity{ResolvesUserByStringID,UnknownUserReturnsUnauthorized}`.
  - Impact: `handler/auth.go` (`ResolveAPIToken`, `ResolveBetaAPIToken`), `handler/searchbot.go` `SearchBotDetail`,
    `server/api/fork_retrieval.go` `upstreamRetrievalIdentity`, `chat_channel_rest.go` `HandleIncomingMessage`,
    `user_beta_test.go` (4 tests).
  - This matches §A and the plan's R1 row.
- **`UserService.ResolveAccessToken`** (`service/user.go:529`)
  - Callers: `upstreamRetrievalIdentity` (`fork_retrieval.go:287`), `handler/auth.go:67` (the resolver behind
    `AuthMiddleware`, `BetaAuthMiddleware` and `ResolveMCPUser`), `admin/stub.go:37` `resolveAdminIdentity` (reached
    from `admin/handler.go` `AuthMiddleware`), `handler/user.go:325` `Logout`.
  - **This differs from the plan's R4 row**, which names only `AuthMiddleware`, `ResolveMCPUser` and
    `upstreamRetrievalIdentity`. F5 also gates:
    - `BetaAuthMiddleware`'s JWT branch;
    - admin authentication: an inactive superuser with a live token is refused. The deleted `GetUserByToken` refused
      that case too, and the admin login already refused it at read time.
    - the user logout: an inactive user with a live token can no longer call logout, but deactivation already rewrote
      that token.
  - I judged these intended, not a STOP.
- **`completePasswordLogin`** (`service/user.go:333`)
  - Callers: `LoginByEmail` (:330), `UserService.Login` (:297).
  - Test: `TestCompletePasswordLoginRequiresUnchangedPassword`.
  - Impact: `handler/user.go` `LoginByEmail` and `Login`, `admin/handler.go` `Login`.
  - This matches the plan's R5 row.
- **`DBStore.authUsers`** (`forkquery/route/store.go:300`)
  - Callers: `UserByID` (:319), `UserByAccessToken` (:315), via the `AuthStore` interface in `auth.go`.
  - This matches §A.
- **`admin.Service.UpdateUserActivateStatus`, `GrantAdmin`, `RevokeAdmin`, `ChangePassword`**
  - Each has exactly one caller, the same-named `admin.Handler` method.
  - The handlers are mounted as method values at `admin/router.go:71-74`. I confirmed this by grep. **Serena
    `find_referencing_symbols` was not run**, because no Serena tool schema surfaced in this session. The
    method-value check rests on grep plus the codegraph `[references]` edges.
- **`UserDAO.Update`** (`dao/user.go:122`)
  - Callers: `admin/service.go:403, 444, 476, 508`, `service/user.go:785`. No test calls it. This matches §A.
- **`admin.Service.GetUserByToken`**: 0 callers. The only other mention is the prose at `handler/bot_test.go:1076`,
  which I left unchanged.
- **`UserService.ChangePassword`, `ChangePasswordRequest`**: used only by `handler/user.go:416, 423` and the swagger
  comment at :404.
- **`UserHandler.ChangePassword`**: 0 callers.
- **Sweep after the deletion:** `rtk proxy grep -rIl -e setting/password -e ChangePasswordRequest -e GetUserByToken`
  over the worktree (excluding `.codegraph`, `node_modules`, `.git` and `docs/develop/audits`) hits only:
  - `internal/handler/bot_test.go`, the prose comment at :1076;
  - `docs/develop/go_lab_rebase_prompt.md`, the new L114 entry.
  No generated swagger file or web client references them.

### Writers the guards reach

- F1, F5 and F2 are read-side refusals and fail no write.
- F3 can fail the login write. It reaches `completePasswordLogin` only, from `LoginByEmail`, `Login` and the admin login.
- F4 changes the write form of W1–W3. W4 is deleted.
- W6 (`UpdateUserSettings`, `service/user.go:670` at HEAD) builds `fields` from `password` and `access_token` (:710-711),
  `nickname` (:720), `avatar` (:726), `language` (:731), `color_schema` (:736) and `timezone` (:741). `is_active` is
  never among them, so W6 needs no change. I re-read this at HEAD, and it confirms §A.

## Shape table (row shape × code path; one pin per cell)

| Row shape | `ResolveAPIToken` | `ResolveBetaAPIToken` | `chatChannelExecutionKey` | forkquery `Authenticate` (SQLite / MySQL) | `completePasswordLogin` | `ResolveAccessToken` | admin writer, concurrent change between read and write |
|---|---|---|---|---|---|---|---|
| owner `is_active="0"`, live `access_token`, status valid | P1 | P2 | P3 (first key's owner) | P4 / P4m | P5 (row inactive, struct read active) | P9 | P7a grant, P7b revoke, P7c password (deactivation between); P8 deactivate (password change between) |
| owner `is_active="1"` | C1 | C2 | C3 (both owners active) | C4 / C4m | C5 | C9 | n/a |

## Existing test files changed

- `internal/forkquery/route/store_mysql_integration_test.go`: adds the MySQL twins `TestRC798P4m_…` and
  `TestRC798C4m_…` as §A requires, because only `mysqlTestDB(t)` in this tagged file swaps `openTestDB` to MySQL. No
  existing test in the file changed.

No other existing test file changed, and no existing fixture broke.

## Seam and secret forms

- **P7/P8 seam:** a package-level hook, `var userWriteHook func()` in `internal/admin/service.go`, nil in production.
  It is called right after `user := userList[0]` in all four writers, in the `beginLeasePhase2Hook` form. Each test
  sets it with `setRC798Hook` and restores the previous value in `t.Cleanup`.
- **F4 write form:** one unexported helper, `updateUserColumns(ctx, id, columns)`, which is
  `dao.DB.WithContext(ctx).Model(&entity.User{}).Where("id = ?", id).Updates(columns)`. It runs
  `BaseModel.BeforeUpdate`. All four writers call it, every early return is kept, and the error message stays
  `failed to update user: %w`.
- **P9 secret:** the config form, with no production variable. The test calls
  `t.Setenv(common.EnvRAGFlowSecretKey, …)`, writes a temporary `service_conf.yaml` (`general: {}`), then runs
  `t.Cleanup(server.SaveConfig())` and `server.Init(conf)`, as in `user_profile_test.go:38-45`. The token comes from
  `common.DumpAccessToken(access, "", secret)`. C9 resolving proves the secret path is used.
- **P3 shape:** the channel binds an agent whose `UserCanvas.Permission` is `team`. Canvas `TenantOperations` include
  Run and Use (`permission/database_source.go:1048-1065`), and members may use the tenant's channels. Both users
  therefore pass with their own keys. A chat binding does not work for this: `chatResource`
  (`database_source.go:1102-1115`) is `VisibilityPrivate` with `OwnerOperations` only and no tenant operations, which
  is why the existing harness denies `aaa-denied`.
  - C3 logged `GetByTenantID order: member-key (user member), owner-key (user owner)` in `unit_su.log`.
  - P3 inactivates the owner of `keys[0]`, whichever key that is.
  - I call `chatChannelExecutionKey` directly rather than through the REST client. Review r1 finding 4 asks for the
    real selector with real users, keys and permission checker on this SQLite harness (no fallback), plus the
    both-active control. It does not ask for the `HandleIncomingMessage` path, so I did not add that.

## Facts challenged

- **Commit trailer:** §D step 7 says `Co-Authored-By: Claude Sonnet 5.5`. I am Opus 5.5, so the commit carries the
  session's attribution lines instead: `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and
  `Claude-Session: …`.
- **Plan R4 reach:** see "Impact checked". F5 also gates admin auth, the user logout and the beta middleware's JWT
  branch. This is not a STOP.
- **P3 is narrower than the plan's wording.** It covers the agent binding (a team canvas) only. A chat binding cannot
  have two permitted key owners in the community build (`chatResource` is owner-only), so for chat channels the
  fallthrough is pinned only as far as P1/P2 pin the resolver refusal. P3 calls the selector directly, not through the
  REST client.
- No anchor in §A was wrong.

## UNVERIFIED and open risks

- The `--api` binary help after a build (plan "Verification") was not run, because the gate builds test binaries
  only. A lab deploy, the route smoke test and the log scan need the operator's OK and were not done.
- The pre-deploy read-only check (`SELECT COUNT(*) FROM user WHERE is_active <> '1' AND access_token NOT LIKE
  'INVALID_%'`) was not run, because the brief did not authorise touching lab data.
- Serena `find_referencing_symbols` was not run, because no tool schema surfaced; see "Impact checked".
- The doc comments on the `AuthStore` interface (`internal/forkquery/route/auth.go:20-31`) still say each query
  carries "the fork's status condition". After F2 they also carry `is_active`. `auth.go` is outside the gate's
  `ALLOW`, so I did not edit it; it is a one-line follow-up.
- `common.ErrNotAdmin` (`internal/common/error_code.go:131`) has no use left after `GetUserByToken` was deleted.
  `common/` is outside `ALLOW`, so I left it; it is a candidate for deletion in a follow-up.
- F4 keeps today's behaviour when the row disappears between the read and the write: `Updates` matches 0 rows and
  returns nil. The old `Save` would have re-inserted the row. RowsAffected is not checked, as the brief asks
  ("keep … as is").
- No external review (codex-code-reviewer) has run on this diff. The route in `.claude/CLAUDE.md` requires one before
  merge.

## Failures

None. No unit failed, so there are no UNIT/VERDICT records.

## Commands run (all from `/home/jo/rf/ragflow_go-rc798`, `G=…/scripted_steps_20261212/rc798_gate.sh`)

| Command | Result |
|---|---|
| `codegraph callers` on the nine symbols, plus `GetUserByToken`, `ChangePasswordRequest`, `Update --file internal/dao/user.go` | as in "Impact checked" |
| `codegraph impact` on `resolveAPITokenIdentity`, `ResolveAccessToken --file internal/service/user.go`, `completePasswordLogin`, `authUsers`, the four admin writers (`--file internal/admin/service.go`), `Update --file internal/dao/user.go` | as in "Impact checked" |
| grep for the deleted symbols and their method values | as in "Impact checked" |
| `bash $G go` | ok (9 files; 1 existing test file) |
| `bash $G unit su` … `unit apu`, one call per key | ok for all 6 keys |
| `bash $G wide` | ok, 28 packages |
| `bash $G compile` | ok |
| `bash $G it` | ok, P4m and C4m PASS, 0 SKIP |
| `git add <10 explicit paths> && git commit` | `408c8029f5` |
| `python3 -B …/scratchpad/mk_mutants.py` (writes 9 patches from HEAD, restores each file) | 9 patches, worktree clean |
| `bash $G mutants` | 9/9 KILLED |
| `git status --short` | `?? .codegraph/` only |
