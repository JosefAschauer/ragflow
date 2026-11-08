# D16 conflict inventory: chat, channel, agent, searchbot, dify (2026-11-07)

Read-only enumeration; no hunk resolved. Worktree `/home/jo/rf/ragflow_go-v100`, `git merge --no-ff --no-commit v1.0.0`
in progress (ours = lab `4a3e80608`, base = rc3 `03c124615`, theirs = v1.0.0 `db1cd5929`). Line ranges are the
conflicted file's marker lines (`<<<<<<<` .. `>>>>>>>`). Decision rules: D15 plan §3 (fork guards stay, upstream
permission/validation checks before them; lab invariant semantics and fork wire win; upstream signatures taken, lab
callers adapt; one implementation path).

## Upstream changes behind these hunks (03c124615..v1.0.0)

| commit | PR | what it does to these files |
|---|---|---|
| `42fc0bac4` | #21892 | permission identity from context: `CheckResource/Scope/FilterResources/ResolveAccess` lose `permission.Subject` |
| `e9b1b6b48` | #21856 | removes permission service wrappers: `service/chat_permission.go`, `chat_channel_permission.go` deleted (`checkChatPermission`, `normalizeChatPermissionError`, `accessibleChatSessionIDs` gone); dify `kbSvc.CheckAccess` -> `permissionChecker.CheckResource` |
| `ff985091f` | #21904 | service identity from context: `ChatCompletions`, `createSessionForCompletion`, `BulkDeleteChats`, `ListChatSessions`, `GetSession`, ... lose `userID`; `userID := permission.UserIDFromContext(ctx)` + `CodeUnauthorized` early return |
| `b9d814f24` | #22005 | removes the remaining identity args: `service.ModelAccess` type deleted; `ResolveInfo/ResolveDefaultInfo/ResolveModelType/NewEmbeddingModel/NewDefaultChatModel(ctx, ...)` read the tenant from `permission.WithTenantID`; `TenantStreamAdapter.TenantID` and `AskService.StreamWithOptions(userID)` gone; `AsyncChat` loses `userID` |
| `a26066c87` | #21858 | response helpers: `ErrorWithCode`, `ResponseWithHttpCodeData`, `ResponseWithCodeData`, `SuccessWithData*` -> `Respond`, `RespondError`, `RespondSuccess`, `RespondSuccessList` (`common/response.go`) |
| `21032357b` | #22031 | channels bind agents: `ChatChannelService.agentRunner`, `chat_channel_agent.go`, `validateChannelBinding`, agent branch in `handleIncomingMessage` |
| `3af179b86` | #22041 | channel streaming: `HandleIncomingMessage(ctx, msg, onDelta)`, `ChatCompletions(..., stream, streamChan)` from channels |
| `c7944bfc3` | #22093 | channel agent sessions pick up saved agent updates (non-conflicting) |
| `e2baf6d51` | #22106 | channel replies strip citations (`stripChannelCitations`) |
| `6aec415a3` | #21740 | model access / tenant defaults consolidation (ModelAccess reshaped; removed by `b9d814f24`) |
| `df647ddaf` | #21766 | dify: empty metadata conditions keep retrieval unscoped (non-conflicting; tests added) |

## Hunk table

| # | file:lines | function | lab (ours) vs base | upstream vs base (commit) | lab invariant | proposal | risk |
|---|---|---|---|---|---|---|---|
| S1 | service/chat_session.go:26-31 | imports | + `math/big` | blank line (import regroup, `ff985091f`) | none | union: keep `math/big` | - |
| S2 | service/chat_session.go:34-39 | imports | + `ragflow/internal/pyvalue` | + `ragflow/internal/permission` moved into this group (`ff985091f`) | none | union: `pyvalue` + `permission` (once) | - |
| S3 | service/chat_session.go:53-60 | imports | + `ragflow/internal/forkanswer`, keeps `permission` | `permission` -> `permissionresponse "ragflow/internal/permission/response"` (`42fc0bac4`) | L37 (`forkanswer.LabError` in `fail`) | union: `forkanswer` + `permissionresponse`; `permission` only once (S2) | - |
| S4 | service/chat_session.go:1177-1198 | `ChatSessionService.ChatCompletions` entry | deletes rc3's early `fail` (lab defines its own `fail` after `sendOrCancel`/`sendBounded`, with the `ErrForkChat` / `LabError` branches) | keeps rc3 `fail` and adds `userID := permission.UserIDFromContext(ctx)`; empty -> `fail(CodedError(CodeUnauthorized, ErrUnauthenticated))` (`ff985091f`) | L30 ("the chat refusal mapping in `ChatSessionService.ChatCompletions` (`sendSSECodedError`)"), L37 ("Every refusal is decided before any write") | blend: ours (no early `fail`), then take upstream's `userID` derivation + unauthenticated return, placed right after the lab `fail` (it needs `fail`; before step 1 normalize, before any write) | low: the identity check is an upstream validation before the fork route, as the rules want; it must not move below `forkRoute` |
| S5 | service/chat_session.go:1294-1321 | `ChatCompletions` (resolve dialog/session) | splits the session chain: after session checks, `forkRoute(ctx, dialog, forkBody != nil)` then `forkTurn(... userID ...)`, then `if session == nil && storeHistoryMessages { createSessionForCompletion(ctx, chatID, dialog, userID) }` | `} else if storeHistoryMessages { createSessionForCompletion(ctx, chatID, dialog) }` (3-arg, user from ctx, `ff985091f`) | L37 ("the session chain is split: session checks, then the predicate, then the upstream create"), L30 | blend: ours structure; call `createSessionForCompletion(ctx, chatID, dialog)` (3-arg); `forkTurnInput.userID` from S4's local `userID` | med: none new in front of the predicate (both permission checks precede it, unchanged). Adapt `chat_fork.go:190` to the 3-arg call |
| T1 | service/chat_session_test.go:371-377 | `TestChatCompletionsPersistsAnswerDetailsForHistory` | 14-arg call with trailing `nil` forkBody | identity in ctx: `permission.WithIdentity(t.Context(), "user-1", ...)`, no `userID` arg | L37 (signature carries `forkBody`) | blend: upstream ctx form + trailing `nil` | - |
| T2 | service/chat_session_test.go:1213-1219 | `TestChatCompletions_AppendOnly` | same (`nil` forkBody) | same (ctx identity) | L37 | blend: as T1 | - |
| T3 | service/chat_session_test.go:1248-1254 | `TestChatCompletions_AppendOnly` | same | same | L37 | blend: as T1 | - |
| C1 | service/chat.go:470-476 | `resolveCreateLLMID` | `llmSettingModelType(llmSetting)` (lab `2395e43bb`: catalog "vision" and stored "image2text"; the fork's `_validate_llm_id`) with `ModelAccess{TenantID}` | inline `modelType`, `ResolveInfo(permission.WithTenantID(ctx, tenantID), modelType, llmID)` (`b9d814f24`) | none (lab fix, fork parity) | blend: `ResolveInfo(permission.WithTenantID(ctx, tenantID), llmSettingModelType(llmSetting), llmID)`; upstream's inline `modelType` loop stays deleted (one helper) | - |
| C2 | service/chat.go:1234-1240 | `ChatService.resolveRESTLLMID` | as C1 | as C1 | none | blend: as C1 | - |
| C3 | service/chat.go:1520-1580 | `checkDuplicateChatIDs` + `BulkDeleteChats` signature | deletes `checkDuplicateChatIDs` (lab `3efed5570`: `CheckDuplicateIDs(ids, "chat")`, first-occurrence order, the fork's `bulk_delete_chats`); fork-error comment; keeps `userID` arg | keeps `checkDuplicateChatIDs`; `BulkDeleteChats(ctx, req)` without `userID` (`ff985091f`) | none (round-7 fork parity fix) | blend: lab comment + upstream signature `BulkDeleteChats(ctx context.Context, req *BulkDeleteChatsRequest)`; no `checkDuplicateChatIDs` (the auto-merged body already calls `CheckDuplicateIDs`) | - ; adapt `chat_duplicate_ids_test.go:22` |
| CH1 | service/chat_channel.go:41-49 | `ChatChannelService` struct | + `forkGuard dao.ForkGuard` | + `agentRunner chatChannelAgentRunner` (`21032357b`) | L30, L37 ("`ChatChannelService.HandleIncomingMessage` before it creates a channel session") | union: both fields | - |
| CH2 | service/chat_channel.go:57-62 | `NewChatChannelService` | `forkGuard: dao.NewForkGuard(dao.ErrForkChat)` | `agentRunner: NewAgentService()` | L30 | union: both; `NewChatChannelServiceWithAgentService` calls `NewChatChannelService`, so it gets the guard | - |
| CH3 | service/chat_channel.go:407-417 | `handleIncomingMessage`, `ChatCompletions` call tail | `false, nil, nil` (no stream, no forkBody: channels are never served) | `stream, streamChan` (`3af179b86`) | L37 ("channels pass nil, so they are never served") | blend: `stream, streamChan, nil` | med: see note N3 (agent branch and stream mode) |
| CT1 | service/chat_channel_test.go:28-34 | `setupChatChannelServiceTestDB` | AutoMigrate + `Tenant` | AutoMigrate + `UserCanvas` | none | union: `ChatChannel, Chat, UserCanvas, User, UserTenant, Tenant` | - |
| A1 | service/agent.go:26-33 | imports | + `math`, `math/big` | + `permission` moved into the top group (auto-merge removed it from the lower group) | none | union: `math`, `math/big`, `permission` (once) | - |
| H1 | handler/chat_session.go:167-194 | `ChatSessionHandler.ChatCompletions` entry | `GetUser(c)` -> `userID`; then reads the body once (`c.GetRawData`) | drops `GetUser` (identity from ctx, `ff985091f`) | L37 ("The handler reads the body once (`c.GetRawData`) ... passes the bytes ... as `forkBody`") | blend: drop `GetUser`/`userID` (the service reads ctx, the call sites already lost `userID` in the auto-merge); keep the raw-body read, its error through `common.RespondError` | low: an unauthenticated request now fails in the service (code 401, SSE frame on stream) instead of the handler; `AuthMiddleware` rejects it first (verified: `POST /api/v1/chat/completions` sits in `authorized.Group("/api/v1")` under `AuthMiddleware`, lab router.go:248-253/:335 and v1.0.0 router.go:226-232/:314) |
| H2 | handler/chat_session.go:196-205 | `ChatCompletions` decode | `json.NewDecoder(bytes.NewReader(body)).Decode(&rawBody)` + `ErrorWithCode` | `ShouldBindJSON` + `RespondError` (`a26066c87`) | L37 ("decodes the map with one `json.Decoder.Decode` (gin's single-value semantics)") | blend: lab decoder + `common.RespondError` | - (wire equal: `RespondError` writes `{code,message}`, as `errorResponse` did) |
| SB1 | handler/searchbot.go:321-333 | `SearchBotHandler.Ask` | `hadError := false` after `adapter` (D15 fix of rc3's duplicate declaration) with `TenantID: user.ID`, `StreamWithOptions(ctx, adapter, user.ID, ...)` | `adapter{Factory, ModelID}`, `StreamWithOptions(ctx, adapter, question, ...)`; tenant via `permission.WithTenantID(ctx, modelTenantID)` (`b9d814f24`) | L30 ("the `/searchbots/ask` no-success-after-error rule") | theirs (only the declaration order differed; `hadError` declared once) | - : the lab's final frame (`message ""`, only when `!hadError && ctx.Err() == nil`) is outside the hunk and survived the auto-merge (verified: merged :354-355) |
| D1 | handler/dify_retrieval_handler.go:139-164 | `DifyRetrievalHandler` struct | + `forkGuard dao.ForkGuard` | + `permissionChecker resourcePermissionChecker` (`e9b1b6b48`) | L30 ("the dify handler") | union: both fields | - |
| D2 | handler/dify_retrieval_handler.go:179-202 | `NewDifyRetrievalHandler` | `forkGuard: dao.NewForkGuard(dao.ErrForkRetrieval)` | `permissionChecker: permission.NewDatabaseChecker(dao.DB)` | L30 | union: both | - ; order in `Retrieval` already right after auto-merge: `CheckResource` then the guard, before `NewEmbeddingModel` |
| DT1 | handler/dify_retrieval_handler_test.go:160-183 | `setupDifyTest` | + `forkGuard: noForkProfiles` | `kbSvc := &mockKBService{}` shared as `permissionChecker` | L30 (pin `TestDifyRetrievalRefusesForkProfileDatasets`) | blend: upstream fields + `forkGuard: noForkProfiles` | - |

22 hunks: 5 + 3 + 3 + 3 + 1 + 1 + 2 + 1 + 2 + 1. No hunk is a plain "ours"; one plain "theirs" (SB1); the rest are unions or blends.

## Notes

N1. Fork-guard order after the merge (checked in the conflicted files, auto-merged regions included).
- `ChatSessionService.ChatCompletions`: upstream identity check (S4) -> normalize/validate -> chat `CheckResource`
  -> `GetDialogByID` -> session `GetByID` + session `CheckResource` -> `forkRoute` (L37 predicate) -> `forkTurn`
  or the upstream create. No new upstream early return, lock or write lands between the session checks and
  `forkRoute`. Upstream's new default-model branch (`ResolveDefaultInfo(permission.WithTenantID(ctx,
  dialog.TenantID))`, `ff985091f`) and `AsyncChat(ctx, dialog, ...)` both run after the fork hand-off.
- `ChatPipelineService.AsyncChat` (chat_pipeline.go, auto-merged, not in this set): `validateChatDatasetAccess`
  (upstream access) -> fork guard -> agentic branch. L36's order holds (merged :255-295).
- `handleIncomingMessage`: channel lookup -> upstream `validateChannelBinding(ownerCtx, ...)` (permission) ->
  upstream agent branch (returns before the guard, see N3) -> dialog lookup -> fork guard ->
  `GetOrCreateForChannel` (first write). The guard still precedes the first chat-path write.
- dify `Retrieval`: `GetUser` -> bind -> kb lookup -> `permissionChecker.CheckResource` -> fork guard ->
  `top_k` check -> `WithTenantID` + `NewEmbeddingModel`. The guard stays before model resolution.
- searchbot `Ask`: lab's no-success-after-error rule and the fork's `message ""` final frame survived the
  auto-merge; upstream's own `"success"` frame text did not land (upstream keeps it in v1.0.0 :342).

N2. Upstream signature changes that break lab code outside the conflict markers (each must adapt in the
resolution commit; found by CodeGraph callers + grep in the worktree):
- `service/chat_fork.go:190` `createSessionForCompletion(ctx, in.chatID, in.dialog, in.userID)` -> 3-arg. The
  ctx user is the same value the handler's `GetUser` gave: upstream `setAuthIdentity` (handler/auth.go,
  v1.0.0 :221-226) sets `c.Set("user", identity.User)` and `permission.WithIdentity(ctx, identity.User.ID, ...)`
  together, for JWT and API token alike. `forkTurnInput.userID` / `Delegation.UserID` / `Conversation.UserID`
  keep their meaning.
- `service/chat_fork_test.go:336` (`ChatCompletions(ctx, "user-1", ...)`), `:56`, `:65`, `:83`
  (`AsyncChat(ctx, "user-1", ...)`): drop the arg, put the user in ctx (`permission.WithIdentity`).
- `service/chat_fork_test.go:1009-1027` `TestChannelMessageRefusesForkChatBeforeTheSession`:
  `HandleIncomingMessage(ctx, msg)` -> `(ctx, msg, nil)`. Upstream's `validateChannelBinding(ownerCtx)` now
  runs before the guard with the channel owner as identity (`tenant-1`, chat `dialog-fork` of tenant
  `tenant-1`). The fixture must grant that use, or the test fails on a permission error before the guard
  (guard calls 0). Add a stream case (`onDelta != nil`) for the new stream path: same apology, no session write.
- `service/chat_duplicate_ids_test.go:22` `BulkDeleteChats(ctx, "user-1", req)` -> 2-arg + ctx identity.
- `service/chat.go` (lab-only code, auto-merged): `updateChatREST` :1017 calls
  `normalizeVisionModelPairs(ctx, next, userID, ...)` but upstream removed `userID` from `updateChatREST`
  (undefined); `normalizeModelPair` :1363 builds `ModelAccess{TenantID}` and calls the 4-arg `ResolveInfo`
  (type deleted, `b9d814f24`). Adapt to `ResolveInfo(permission.WithTenantID(ctx, tenantID), ...)`. Which tenant is
  OD1.
- `service/fork_index_model.go:39` `ModelAccess{TenantID: tenantID}` (L36 anchor, outside this set): same
  adaptation (`resolveConfig(permission.WithTenantID(ctx, tenantID), ...)`); flag to the owner of that inventory.
- `handler/chat_fork_test.go:76-86` `postChatCompletions` sets only `ctx.Set("user", ...)`. After H1 the service
  reads the ctx identity: set `ctx.Request = ctx.Request.WithContext(permission.WithIdentity(..., "user-1",
  "user-1"))`, else every handler fork pin answers 401 instead of its refusal.
- `handler/searchbot_fork_test.go:65,90,107`: same (upstream `Ask` needs `TenantIDFromContext` or
  `UserIDFromContext`, else `jsonInternalError(ErrUnauthenticated)` before the Ask service), so
  `TestSearchBotAskNamesTheForkRefusal` must put the identity in ctx.
- `handler/dify_retrieval_fork_test.go`: `checkAccessFn` is now `func(ctx, datasetID string, op)` (merged mock
  :59-64); `refusingModelFactory` methods lose `service.ModelAccess` (`NewEmbeddingModel(ctx, ref)`,
  `NewDefaultChatModel(ctx)`); the "access precedes the guard" half must also set `h.permissionChecker`
  (the access check no longer goes through `h.kbSvc`).
- `common.ErrorWithCode` / `ResponseWithHttpCodeData` remain in lab-written lines: handler/chat_session.go H1/H2
  and dify :263-270 (the guard's two answers). Use `common.RespondError` / `common.Respond(c, 500,
  CodeServerError, nil, msg)`. Wire unchanged for these: base `errorResponse` was `{code,message}`; `Respond`
  omits nil data. Dependency: `internal/common/http.go` is itself a conflict file (another inventory); if its
  resolution keeps `ErrorWithCode`/`ResponseWithHttpCodeData`, these lines compile as they are. This proposal
  assumes the v1.0.0 helpers replace them (one implementation path).
- Not changed upstream (checked with `git diff 03c124615 v1.0.0`): `sendSSECodedError`, `codedSSEFrame`,
  `sendSSEError(ctx, ...)`, `dao.ConversationHistoryUpdate` / `ConversationHistoryOptions{IncludeReference}` /
  `ChatSessionDAO.GetByID` / `UpdateByID` (only `historyModel` typed inserts for Vastbase and page constants),
  `forkanswer`, `forkquery`. The fork history read (`chat_fork.go:244`) and persist (`chat_fork_stream.go:295`)
  need no change.

N3. Channel agent bindings (`21032357b`, new). A channel bound to an agent returns through
`handleChannelAgentMessage` -> `agentRunner.RunAgent` before the dialog fork guard. This is not a new retrieval
entry: the agent's retrieval goes through `NLPRetrievalAdapter.Search` (L30 guard, terminal error event). The
agent run writes its agent session before the tool refuses, as any agent run does. Proposal: no new channel guard;
record in L30's entry list that channel agent runs are covered by the adapter. Channel chats now stream
(`3af179b86`): the guard still answers the apology before `ChatCompletions` (forkBody stays nil, so `forkRoute`
refuses `ErrForkChat` as a second line).

N4. Upstream identity check placement (S4). Upstream puts it before `sendOrCancel`; the lab's `fail` is defined
after `sendBounded`. The blend puts the check right after the lab `fail` and before `ctx =
common.WithSessionID(...)`. On stream a missing identity gives one `sendSSEError` frame (default branch), as
upstream does.

## Open decisions

- OD1 (chat.go, tenant for model resolution on PUT/PATCH): upstream `ff985091f` changed `updateChatREST` to
  resolve `llm_id`, `rerank_id` and the decision model in `modelTenantID` (the ctx tenant, else the chat's
  tenant); base and the fork use the user id (`chat_api.py:988,991,994` `_normalize_model_pair(req,
  current_user.id, ...)`, also for `_normalize_vision_model_pairs`). The lab's `normalizeVisionModelPairs` call
  has no tenant variable left. Options: (a) pass `modelTenantID` (one rule with upstream's llm/rerank; differs from
  the fork only for a team member editing another tenant's chat); (b) pass `permission.UserIDFromContext(ctx)` for
  the vision pairs (fork parity, two rules in one function). Proposal (a). No L-number pins this; if fork parity
  is wanted, it has to cover llm/rerank as well, which goes against upstream's fix.
- OD2 (channel agent bindings, N3): accept adapter-level coverage (proposal) or add a channel-level
  refusal for agents over fork datasets.

## Impact checked

- `codegraph callers ChatCompletions`: handler `ChatSessionHandler.ChatCompletions` (handler/chat_session.go),
  service tests in chat_session_test.go; grep adds `chat_channel.go:396`, `chat_fork_test.go:336` (CodeGraph
  missed this test caller). `codegraph callers createSessionForCompletion`: `ChatCompletions`, `forkTurn`
  (chat_fork.go:190). `BulkDeleteChats`: handler chat.go:279 (already upstream form), chat_delete_test.go
  (upstream form), chat_duplicate_ids_test.go:22 (lab, adapt). `HandleIncomingMessage`: chat_channel_agent_test.go
  (upstream, 3-arg), chat_fork_test.go:1022/1029 (lab, adapt). `ChatChannelService{` literals: chat_fork_test.go:1009
  (sets `forkGuard`), chat_channel_agent_test.go:354 (no guard, agent path only: returns before the guard).
- Serena not run: no callback or method-value site in this set (the guards are struct fields set by constructors,
  enumerated above by literal search).
