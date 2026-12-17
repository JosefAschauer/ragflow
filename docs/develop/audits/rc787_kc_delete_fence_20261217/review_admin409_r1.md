# RC-777 residual: admin user delete 409 mapping (e6e7978e63), review r1

Reviewer: codex gpt-6.1-terra (profile: default), verified in-model against the code.
Scope: `git -C /home/jo/rf/ragflow_go-rc787u3 show e6e7978e63` (internal/admin/handler.go,
internal/admin/delete_user_error_code_test.go). Narrow question only; the rest of U3 not reviewed.

## Impact checked

- `deleteUserErrorCode` (new): CodeGraph (Codex run) -> only caller `Handler.DeleteUser`
  (internal/admin/handler.go:349) and the pin. Route `DELETE /users/:username` (internal/admin/router.go:70).
- `Handler.DeleteUser` -> `Service.DeleteUser` (internal/admin/service.go:302); grep confirms it is the
  only non-test caller of both; `Service.DeleteUser` returns the `DeleteTx` error unwrapped (service.go:328-330).
- `UserDeletionService.DeleteTx` (internal/service/user_delete.go:212) error paths, each read:
  loadUserDeletionData (raw); preStage (user_delete.go:289-335): refuseBlockedTasks `%w`,
  qdrant-memory refusal (plain), guardForkDocuments -> forkrun.HoldGuard (purge.go:491, `%w` ErrLeaseUnavailable),
  BeginDeleteLease (restore_lease.go:203-221: `%w` ErrDatasetLeaseBusy, lock/dup-key contention re-marked Busy),
  RevokeWikiDirtyClaims (wiki_dirty.go:258-262: lock conflict re-marked Busy), preStageExternal (`%w`/raw),
  all through `fail()` -> `leaseStepError` (user_delete.go:124-129, `%w` of the keeper cause);
  `leases.Finish` (lease_keeper.go:241-258: cause or `%w` ErrDatasetLeaseLost, DB error raw) wrapped `%w`
  at user_delete.go:236-238; `dao.RetryLockConflicts` (lock_conflict.go) returning the last attempt's error
  raw, wrapped `%w` at user_delete.go:256-258; inside the tx `CheckDatasetLeaseTx` (restore_lease.go:288-303,
  `%w` ErrDatasetLeaseLost) and lockDeletedTasks/blockedTasksError (descriptive, no sentinel).
  `Release` errors are joined and ignored by DeleteTx; they never reach the handler.
- Consumers of the new code: `common.RespondError` keeps HTTP 200, app code 409 (response.go:56-57);
  the CLI checks `code != 0` (internal/cli/api_command.go:572). No consumer keys on 500.
- Comparator: dataset route `deleteDatasetErrorCode` (/home/jo/rf/ragflow_go-rc787u2/internal/service/dataset/crud.go:62-72).

## Findings

UNIT: admin user delete error mapping (e6e7978e63)
VERDICT: no defect in the diff; one pre-existing residual
REASON:
1. Wrap chain: every path that carries ErrDatasetLeaseBusy, ErrDatasetLeaseLost or a *mysql.MySQLError
   1205/1213 to the handler uses `%w` (or returns raw); the two `%v` sites (restore_lease.go:221,
   wiki_dirty.go:260) drop only the inner MySQL error after re-marking it with the `%w` Busy sentinel, so
   errors.Is still holds. gorm Transaction returns the callback error unchanged. No break found.
2. Completeness vs the question: DeleteTx returns no ErrDatasetChanged analogue (the user delete removes
   all the user's datasets inside one tx; no generation/new-document sentinel exists on this path).
   The only other retriable sentinel is `forkrun.ErrLeaseUnavailable` ("document X is busy ...; stop any
   running parse and retry", purge.go:509-511), reached through guardForkDocuments (user_delete.go:302,
   :788) when forkmode is on. It still answers 500. Severity Low. Pre-existing, not a regression (before
   e6e7978e63 every error was 500), and the dataset route has the same gap: crud.go:617 reaches
   forkrun.GuardForkDocuments and deleteDatasetErrorCode does not map ErrLeaseUnavailable either. Fixing
   it only here would make the two routes diverge.
   The blocked-task refusal (RUNNING/STOPPING task, user_delete.go:897) is a descriptive error with no
   sentinel and stays 500 on both routes; Finish's touch timeout (context.DeadlineExceeded) stays 500,
   deliberately (isLeaseConflict separates a dead DB from contention, restore_lease.go:62-66).
3. Pin: classifier-level table test with single-layer synthetic wraps; errors.Is/As traverse any depth,
   so the real multi-layer shapes are covered by construction. Gaps (Low, not blocking): no case for the
   `%w: %s: %v` re-marked Busy shape or a two-layer wrap, and no handler-level check, so reverting the
   call site at handler.go:349 to CodeServerError would not fail the pin (M1/M2 only mutate the classifier).
EVIDENCE: files and lines above; Codex output /tmp/claude-1000/s/543246232933/scratchpad/codex.out.
SCOPE: none required for this commit. Optional: map forkrun.ErrLeaseUnavailable in both
deleteUserErrorCode and deleteDatasetErrorCode together (register as a pre-existing residual if not done now);
optional pin rows for the re-marked Busy shape.

| # | Severity | File:Line | Issue | Fix | Status |
|---|----------|-----------|-------|-----|--------|
| 1 | Low (pre-existing) | internal/admin/handler.go:364-370 | forkrun.ErrLeaseUnavailable (fork doc run lease busy, says "retry") still answers 500; same gap on the dataset route | Map on both routes together, or register as residual | VERIFIED |
| 2 | Low | internal/admin/delete_user_error_code_test.go:33-51 | Pin tests the classifier only; reverting the handler call site is not caught; re-marked Busy `%v` shape not a row | Optional extra rows / handler-level case | VERIFIED |

## Side note

Codex left the tracked tree unchanged; a new untracked `.serena/` appeared in the u3 worktree during the
run (not present at the start of this review). Do not stage it.

## Verdict

SHIP (findings 1 and 2 are optional/pre-existing; no defect in the diff).
