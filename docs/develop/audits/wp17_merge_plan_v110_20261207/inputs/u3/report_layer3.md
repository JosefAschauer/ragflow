# U3 layer 3 report (top-level `internal/service`; implementer, saved by the lead)

**State at hand-back:** index tree `318537ef9`, recovery ref `refs/wp17/u3-l3pre` = `b463a9d29`. Two items were
stopped (F1 and F2), and the lead rulings are below. The follow-up round results are appended at the end.

## Work list
- **P17 → (b): done.** P13a/P13b run one baseline and no re-run (`model_type_layout_mysql_integration_test.go:167-206`),
  so P17 is ported as `TestModelTypeLayoutRerunBaselineDecidesOnceOnMySQL`.
  - Cells: interrupted after the layout step or after `MigrateLegacy` × layout cell C and cell E.
  - Mutant M20c (the stored marker is ignored) kills all 4 cells.
  - After a full `MigrateLegacy`, the fork tables also refuse the re-run. Only the layout-step cell proves the marker
    alone.
- **C24: done.** 11 files moved with `git mv` to `package service` (`NewService()` → `newUserDelete()`), and a
  twelfth: the lab tests from `admin/user_delete_test.go` went to the new `service/user_delete_fork_test.go`.
  - The DX-u pins are re-seated.
  - New: `TestDeleteUserFailedForkPurgeKeepsTheUser`.
  - `TestDeleteUserStopsOnStorageCheckError`: the merge already took the tag's file, so it is gone.
- **C23:** the service half was done in U2. `forkBody = nil` belongs in `handler/chat_session.go` → **layer 5**.
- **C26:**
  - `feature_gate_test.go` moved to `datasetartifact` (`TestWikiGraphKeywordSearchGate`);
  - the tag's `ChatCompletions` extra `nil` is fixed;
  - `chunk_image_restore_test.go` → **layer 4**.
- **C37: done.** The pin is now `TestChannelCompletionRefusesForkChatBeforeTheSession`, on
  `PrepareChatChannelCompletion`. Its cells: fork → 102 with no session; upstream → served; fork mode off → served with
  no fork SQL. `forkmode_off_test` row 3 became the off cell.
- **C22: confirmed.** `plain.state = thinkState` is rebound on both failover paths (`chat_pipeline.go:1560,1941`).
  `EnterReasoning` returns `(deltas, entered)`.
- **toctou and `user_delete_test.go:~191`: done.** Three removals; File objects and folder buckets go to
  `releaseFileObjects` (RC-153).
- **`TestChatChannelRESTStreamDropsThinking`: run and mutated.** M25 first survived; a new cell ("tag text on the end
  marker") kills M25b.
- **The vg1 comment** is fixed.
- **U1 `vlm` emitters: closed, no code change.**
  - They are `HumanReadable()` emitters.
  - The one non-web consumer was the lab pin `TestListModelsForUserInTenantFiltersAndLabelsVisionTypes`, now `vlm`.
  - No service code compares against `vision`/`image2text`.
- **Compile:** `service` and `service/datasetartifact` are clean under no tag, `integration`, `manual`, `e2e` and
  `desktop`.
- **The dao overlay is dropped.** `ingestion_parser_config_runtime_test` passes for real.
- `server/bootstrap` compiles. `server/api` waits on layer 4.

## Code changes
- **`bot.go`, `bot_completion.go`:** `BotService` gets its own `forkGuard` (`forkprofile.Guard(dao.ErrForkChat)`),
  because the tag made `pipeline` a `chatPipelineRunner` interface.
- **`ingestion_task_service.go:814`:** `emitLifecycleEvent` takes the tag's arity.
- **`user_delete.go`:** the vg1 comment.

## Stopped items and lead rulings
- **F1: `guardForkDocuments` × the tag's `TestDeleteUserTxDefersExternalCleanupUntilCommit` hangs.**
  - Cause: the pre-stage profile read used `dao.DB` while the caller's transaction holds the one sqlite connection
    (`user_delete.go:631` ← `preStage :217` ← `DeleteTx :163`).
  - **Ruling:** read through the caller's `db`, with a mutant. U2 decision 2 narrows to the
    `EnginePurger{DB: dao.DB}` writes.
  - Residual: only EE callers pass an outer transaction, and with fork targets on a one-connection pool they would
    block. The one CE caller is `admin/service.go:328` (`dao.DB`).
- **F2: the tag's `TestDeleteUserRemovesOwnedDataAndJoinedDocuments` expects the File-object and folder-bucket logs by
  name (`namedID`).** The lab's RC-153 release logs `bucket`/`key`.
  - **Ruling (a):** adapt the checks to the lab fields. A release pair can be named by several Files.
  - Behaviour change for U14: the per-file name is no longer in the release logs.
- **Unruled decisions, accepted:**
  - `BotService.forkGuard`;
  - the tag fixture additions (`ForkDatasetProfile` in `setupChatChannelServiceTestDB`; `userDeletionTables()` with
    the fork and commit tables; `deletionEngine.Search`; `deletionStorage.ObjectExists`; the lab lock order of the
    files);
  - the `export_test.go` hooks and the `package service_test` move of `commit_mysql_integration_test`;
  - K1's DAO read in place of `GetDocumentStorageAddress` (import cycle), with a comment.
- **Lead additions:**
  - delete the lab-only, caller-less `ChatPipelineService.SetForkGuard`;
  - make the `ingestion_task_gate_test.go:132,147,165` "no event" asserts bite against the tag's async emit, with a
    mutant;
  - mutate `TestDeleteUserRemovesTheDeletedDatasetsVisualGraph`.

## Mutants (overlay; all killed unless noted)
| ID | Mutation | Pin |
|---|---|---|
| M20c | the layout marker is ignored | P17 (4/4 cells) |
| M21/M21b | the chatbot guard error is ignored | chatbot pin (`:1037`) |
| M22 | the channel guard error is ignored | the channel pin, fork cell |
| M26 | `forkprofile.Guard` without `Enabled()` | the channel pin, off cell (tripwire) |
| M23 | drop the `StartToThink` branch | REST stream (2 cells) |
| M25 → M25b | drop the `</think>` end-marker trim | survived first; killed after the new cell |
| M24 | swallow the `Purge()` error | `TestDeleteUserFailedForkPurgeKeepsTheUser` |
| M27 | drop the pre-stage qdrant drop | `TestDeleteUserDropsBeforeTheProfileRowGoes` |
| M28 | drop `dropDatasetStoresAfterDelete` | `…DropsUpstreamStoresAgain…`, `…PostCommitDropFailureIsLogged` |

## Runs
- **Unit, `-v`** over `service`, `datasetartifact` and `dao`, with `-skip` F1: only F2 fails; `datasetartifact` ok; dao
  ok; 1925 PASS lines.
- **MySQL:**
  - P17: 4/4 PASS.
  - `TestCommitAdmissionDuringUserDeleteOnMySQL`: PASS, both orders.
  - `TestRunCreationRacingUserDeleteDoesNotDeadlockOnMySQL` and `TestConcurrentUserDeletesRetryAGapDeadlockOnMySQL`
    **skip** on this tier. They need CREATE DATABASE, and the tier grants one database (as in layer 2).

## Findings outside scope
- The tag comment at `user_delete_toctou_test.go:147` ("the user row must stay for retry") is stale under DX-u.
- In the tag's `onToolDelta`, after a failover, the raw choice checks the original `chatDriver` (from U2).
- The MySQL tier cannot run tests that need CREATE DATABASE. Several dao and service pins never run here.

## Layer debts
- **Layer 4:** `chunk_image_restore_test.go`; the `service/document` and `dataset/search.go:303` compile errors.
- **Layer 5:**
  - the C23 handler half;
  - admin compile and run, including the edited `admin/user_delete_test.go`;
  - `handler/chat_session.go:254` keeps mapping the channel refusal.

## Follow-up round (after the rulings)
- **F1 applied.** `guardForkDocuments(ctx, db, …)`; the residual is in the function comment. Mutant M31 (back to
  `dao.DB`, `-timeout 60s`) is killed: the tag's `TestDeleteUserTxDefersExternalCleanupUntilCommit` times out.
- **F2 applied.** The log checks use `key=own.pdf bucket=own-folder` and `bucket=own-folder`.
- **`ChatPipelineService.SetForkGuard` is deleted**, and the `chat_fork.go` comment is fixed. K1 has an import-cycle
  comment.
- **`ingestion_task_gate_test.go`:** `assertNoEvent` sends a barrier event through the same async path, waits for it
  plus 50 ms, then fails on any other event.
  - M29: killed in `generation_bumped`; `dataset_row_absent` is a path the mutant does not touch.
  - M30: killed in all 6 cells.
  - Residual: the barrier assumes ordering. It is not a strict guarantee.
- **M32** (drop the VG row delete) is killed by `TestDeleteUserRemovesTheDeletedDatasetsVisualGraph`.
- **Runs (implementer):**
  - unit over `service`, `datasetartifact` and `dao`, no `-skip`: rc 0, 1927 PASS;
  - MySQL P17: 4/4;
  - `TestCommitAdmissionDuringUserDeleteOnMySQL`: PASS;
  - the two CREATE DATABASE pins still skip.

## Lead check (2026-12-08)
- `git diff` is empty. Index tree `56df6f025`; its delta from `u3-l3pre` is 6 files, as reported.
- `wp17run.sh test` over `service`, `service/datasetartifact`, `dao`, `migration`, `engine/...` and `common/...`:
  rc 0, 21 `ok`.
- **Snapshot:** `refs/wp17/u3-l3` = `6ae905cb6`.
- **Evidence:** logs and mutant copies for layers 1-3 are copied to `/home/jo/rf/ragflow-go-lab/build-wp17/u3-evidence/`
  (the scratchpad is not durable). `mutate.sh` is there too.
