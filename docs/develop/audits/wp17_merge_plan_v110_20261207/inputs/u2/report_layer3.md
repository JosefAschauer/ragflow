# U2 layer 3 report (implementer, 2026-12-08; condensed by the lead from the agent's reply)

**Result:** all 10 `internal/service/` layer-3 paths are resolved and staged, and `git rerere` recorded them.
Nothing is stopped. The lead re-ran the layer check:
- no layer-3 path is unmerged;
- there are no markers in the layer files or in `chat_channel_*.go`;
- `git diff --cached --check` is clean;
- 83 paths are unmerged in total.

## Resolutions
- **`agent.go`, `ask_service.go`, `chunk_types_test.go`, `citation.go`:** unions. `ask_service.go` runs the tag's
  `compliance.ValidateQuestion` first, then the lab's Phase 0 embedding refusal.
- **`chat.go`:**
  - h2/h5 take-tag (`modelType`, DV/D2); h3 keep-lab; h4 the lab's `RefuseMixed`.
  - `llmSettingModelType`, `chatLLMSettingServerKeys` and `preserveServerLLMSetting` are deleted, and so is the
    duplicate `datasetIDs` (C27). No references remain.
- **`chat_channel.go`:**
  - take-tag ×3.
  - **C23:** the fork refusal is re-seated in `chat_channel_context.go` `PrepareChatChannelCompletion`. It sits on the
    chat branch, after the `OperationRun` check and before `GetOrCreateForChannel`, as
    `forkprofile.Guard(dao.ErrForkChat)(ctx, nil, dialogKBIDs(dialog))`.
  - **RC-352:** the `start_to_think`/`end_to_think` handling is in `chat_channel_rest.go`
    `consumeChatChannelRESTStream`.
- **`chat_channel_test.go`:**
  - h1 and h3 take-tag; h2 keeps the lab's membership helper, which already creates the tenant.
  - New pin `TestChatChannelRESTStreamDropsThinking` in `chat_channel_rest_test.go`, covering 3 frame shapes. **It has
    not been run or mutation-checked: U3.**
- **`chat_pipeline.go`:**
  - h1: the lab's fork guard.
  - h3/h4: the tag's group failover. On the tool branch, `RemoveReasoningContent`. On the plain branch, RC-352
    `plainThinkStream.sender`, with the think state reset per attempt. `canRetry` also requires an empty
    `thinkState.fullText`.
  - h4: solo keeps TTS.
- **`chat_session.go`:** h2 keeps the lab block (`sendBounded`, `fail`, the userID check) and adds the tag's comment.
- **`user_delete.go`** (DX-u and D1 overrides applied):
  - **`DeleteTx`:** it runs `data.preStage(...)` before the transaction, then `defer forkGuard.Release()`. The row
    transaction is in `RetryLockConflicts` on the caller's handle, and `result` is rebuilt per attempt. The new
    `s.backends()` replaces `deleteEngine`/`deleteStorage`.
  - **The pre-stage, in order:**
    1. `refuseBlockedTasks`;
    2. the Qdrant memory refusal;
    3. `guardForkDocuments`;
    4. `Purge()`;
    5. per dataset, legacy vision, then on Qdrant `DropChunkStore`;
    6. the RC-153 `survivingFileLinks` pre-read into `data.keptFiles`.

    On a failure after the lease, the guard is released.
  - **Post-commit `CleanupUserExternal`, in order:**
    1. `deleteExternalData` (which skips the per-dataset Qdrant drops, including the owned-dataset
       `dropUserChunkStore`);
    2. on Qdrant, `dropDatasetStoresAfterDelete`;
    3. `dropDatasetVisionAfterDelete`;
    4. `logKeptFiles`;
    5. `releaseFileObjects`, which now returns warnings;
    6. the tag's `PublishDeleted`.
  - h4 keeps the RC-147 helpers, with the tag's signature and comment. h5 drops the probe (L104). h6 keeps the lab
    side: File objects and folder buckets are released only by `releaseFileObjects`.
  - h10 is the HEAD order (documents, then `lockDeletedTasks`), without the CE evaluation removal.
  - **D1:** the `commitIDs` selection is restored and `lockReleasedObjects(…commitIDs…)` is kept. The
    `deleteFileCommitsEE` call is replaced by the lab's three commit deletes. `stub.go` is untouched.
  - The `servicepkg.` qualifiers are fixed.

## Unruled decisions: lead-accepted 2026-12-08
1. **DM** at `chat_session.go:1437`, in a clean-merged region: `content_display` is written only where it differs
   from `content`. This is §1 DM.
2. **Pre-stage handles:** `refuseBlockedTasks` and the links pre-read use the caller's `db`. The guard, the RC-147 keys
   and the profile gate use `dao.DB`. This is res G3 "remaining risk 3", for outer-tx (EE-only) callers: record it in
   L23 (U14).
3. **Per-dataset pre-stage drops run on Qdrant only.** Infinity routes no store by profile row, so its drops stay
   post-commit. A nil engine is not refused in the pre-stage; `guardForkDocuments` still refuses it when fork targets
   exist.
4. **The `survivingFileLinks` pre-read moves to the pre-stage.** It has to, because the transaction's union reads
   `data.keptFiles`.
5. **The re-seated channel refusal returns an error.** `ChatChannelRESTClient.HandleIncomingMessage` turns it into
   the same apology the lab gave. **Binding on layer 5:** `handler/chat_session.go:254` keeps mapping that error
   (`CodeArgumentError`).

**Edits outside the hunks**, which rerere does not record:
- `chat_channel_context.go`, `chat_channel_rest.go` and `chat_channel_rest_test.go`;
- the DM edit in `chat_session.go`;
- in `user_delete.go`: `commitIDs`, the commit deletes, the Qdrant skip, the moved refusal and purge, the
  `releaseFileObjects` signature, the `dao` import;
- the `chat.go` helper deletions.

These are staged in the index.

## U3 items
- **C24:** move the 11 `admin/user_delete_*_test.go` files and the fakes into package `service`.
  - Re-seat these DX-u pins: `TestDeleteUserDropsBeforeTheProfileRowGoes`,
    `…DropsUpstreamStoresAgainAfterTheCommit` (`drops == 2`), `…PostCommitDropFailureIsLogged` and
    `…RemovesTheDeletedDatasetsVisualGraph`.
  - New pin: a failing fork purge leaves the user row.
  - `TestDeleteUserStopsOnStorageCheckError` is obsolete.
- **`service/user_delete_toctou_test.go`:** its "five existence checks" expectations change, now that the h6 loops are
  gone. Check its DB setup for `remainingDocumentKeys`, and check `user_delete_test.go:~191` for file and folder
  removals.
- `forkmode_off_test.go:40` reads the removed `NewChatChannelService().forkGuard`. Re-point it to the
  `PrepareChatChannelCompletion` refusal.
- Run and mutation-check `TestChatChannelRESTStreamDropsThinking`, for example by removing the `StartToThink` branch.
- In the tag's `onToolDelta`, after a failover, the `raw` choice checks the original `chatDriver` (minor; tag code).
- Stale comment in `deleteDatabaseRows` about the vg1 points.
