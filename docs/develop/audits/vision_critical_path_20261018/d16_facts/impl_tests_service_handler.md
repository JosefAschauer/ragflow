# D16 v1.0.0 merge: test adaptation for service, dataset, handler and ingestion/service

Worktree /home/jo/rf/ragflow_go-v100, branch lab/d16-v100, `git merge v1.0.0` in progress. I made no git
add/commit/merge. Only test files changed. Production files were changed only for temporary mutants,
and each one was restored byte for byte (see the end of this report).

## Impact checked
- `codegraph callers` (pre-merge index) on the shared test helpers I edited:
  - `askForkDB` is used by TestSearchBotAskNamesTheForkRefusal and TestSearchCompletionNamesTheForkRefusal.
  - `forkModelWorld` is used by checkWorld, TestForkGuardOnTheVisionPath and TestCreateForkDatasetEmbeddingRefs.
  - `seedChatVisionModels` is used by setupChatRESTUpdateServiceTestDB, which every TestVisionPair* and TestChatPut* test uses.
  - `postChatCompletions` is used by TestChatCompletionsForkRefusalAnswersCode102 and TestChatCompletionsForkRouteBodies.
  - `refusingModelFactory` is used by TestDifyRetrievalRefusesForkProfileDatasets.
  All of these callers pass in the final run.
- No production symbol was changed.

## Environment fact (blocks `go test` without a workaround)
`deps/cl100k_base.tiktoken` is 0 bytes in the worktree and in /home/jo/rf/ragflow_go (sha1 da39a3..., the
empty file). Without a real table, `internal/service` panics in TestAgentMessageDeltaEmitterStreamsInlineThink
on the BPE digest check. Every run below sets `MODEL_ASSETS_DIR=/home/jo/rf/ragflow_go/ragflow_deps`, whose
table has the expected sha1 6494e42d.... I did not change any file under deps/.

## Files changed (test files only)
internal/service/: ask_service_fork_test.go, chat_channel_test.go, chat_duplicate_ids_test.go,
chat_fork_test.go, chat_put_llm_setting_merge_test.go, chat_vision_model_pairs_test.go,
chat_rest_update_test.go, connector_syncer_test.go, model_service_test.go

internal/service/dataset/: create_test.go, fork_create_user_id_test.go (untracked in git status, the same
mechanical edit as the others), fork_embedding_guard_test.go, fork_embedding_test.go,
fork_enrichment_marker_test.go, fork_guard_golden_test.go, fork_routes_integration_test.go,
fork_routes_lockorder_test.go, fork_routes_test.go, fork_routes_vg_marker_test.go,
fork_settings_golden_test.go, fork_settings_test.go, fork_vision_settings_integration_test.go,
fork_vision_settings_test.go, list_test.go, search_fork_test.go, update_test.go

internal/handler/: chat_fork_test.go, dify_retrieval_fork_test.go, document_apply_parser_config_test.go,
fork_embedding_check_test.go, searchbot_fork_test.go

internal/ingestion/service/: fork_admission_test.go

### Kinds of change
1. **Signature drops.** I removed the userID/tenantID argument and put the same identity into ctx:
   - `permission.WithIdentity` in the service root package;
   - `withDatasetTestContext` in the dataset package;
   - `c.Request.WithContext(permission.WithIdentity(...))` in the handlers.

   Methods affected: AsyncChat, ChatCompletions, ChatbotCompletion, OpenAIChatCompletions,
   HandleIncomingMessage (also gets the new `onDelta` argument), BulkDeleteChats, DeleteSessions,
   GetChatChannel, CheckResource/CheckTenant (`permission.Subject` is gone), UpdateChat/PatchChat/Create,
   RebuildConnector, AlterModel, AlterProviderInstance, AddModel, Retriever.RetrievalTest, AskService.Stream,
   dataset GetDataset, ListDatasets, SearchDatasets, UpdateDataset, UpdateMetadataConfig,
   UpdateDocumentMetadataConfig, chunk Parse, and the fakes refusingModelFactory and reparseRequiredService.
   - `ListTenantAddedModels` no longer exists. Its two calls now go to upstream's
     `ListModelsForUserInTenant(ctx, "", filter)`, and the test is renamed
     TestListModelsForUserInTenantFiltersAndLabelsVisionTypes. Its vision-label assertions pass unchanged.
   - `OpenAIChatService` has no `tenantLLMSvc` field any more; I dropped it from the test's struct literal.
2. **These methods kept their tenant argument but now read identity from ctx.**
   - `UpdateForkDataset` checks access through `lockAccessibleDatasetForUpdate(ctx)`, which uses the ctx
     identity. `CreateForkDataset` is treated the same way.
   - 36 dataset tests failed with "User 'tenant-1' lacks permission".
   - Every call now passes `withDatasetTestContext(t.Context(), <tenant arg>, <tenant arg>)`, including the
     integration-tagged fork_vision_settings_integration_test.go:101 and fork_routes_integration_test.go.
3. **Fixtures updated for upstream's schema and lookups** (these failed at runtime, not at compile time):
   - Upstream now looks providers up per user (`tenant_id = ? AND user_id = ?`). The migration backfills
     user_id from tenant_id, so I added `UserID` = tenant to these provider rows:
     chat_rest_update_test.go:100 (provider-b), fork_embedding_test.go:28 and
     fork_routes_integration_test.go:124 (prov-hf). This fixed 7 TestVisionPair/TestChatPut tests and about
     45 fork-embedding tests.
   - The merge dropped the lab's owner llm_id from `insertCreateDatasetTenant`. In
     TestCreateForkDatasetStoresTheValidatedDump I now call upstream's
     `seedCreateDatasetDefaultChatModel(t, db, "tenant-1")`.
   - Upstream's `/searchbots/ask` now resolves the default chat model through
     `ModelFactory.ResolveDefaultInfo` before retrieval. I added a resolvable provider, instance and model
     (TenantLLMID tm-chat) to `askForkDB`, so the stream reaches the retriever.
   - The merged check route answers not_effective only when `answer.NotEffective` is true, and production
     `CheckForkEmbedding` sets it on that branch. The handler fake now sets `NotEffective: true` too
     (fork_embedding_check_test.go:89).

## Strengthened assertions (before → after)
- **service/chat_fork_test.go:67** (AsyncChat with no guard): before, the test only required that the error
  was not ErrForkChat, so any error passed. Now it requires `err.Error() == "chat: fork guard is not configured"`.
- **service/chat_fork_test.go:1007-1043** (L37 TestChannelMessageRefusesForkChatBeforeTheSession):
  - New loop over stream false/true; the true case passes `onDelta != nil`.
  - Each case must return the apology with no error and exactly one guard call.
  - New check: zero deltas sent before the refusal (:1031).
  - Zero session creates or updates.
  - The case with no guard used to accept any error; it now requires
    `err.Error() == "chat channel: fork guard is not configured"` (:1039).
  - The fixture has no explicit grant. The owner tenant-1 owns the dialog's tenant, so upstream's
    `validateChannelBinding(ownerCtx)` passes. Mutants chan_a2 and chan_a3 below show the binding check
    does run.
- **dataset/search_fork_test.go:41** (access comes before the guard): before, the test passed on any error
  other than ErrForkRetrieval, including ErrUnauthenticated. Now it requires `"Permission denied"`, and the
  call runs as user-2.
- **handler/dify_retrieval_fork_test.go** (L30):
  - :30-36 is a new permission-checker mock that returns ErrUnauthenticated unless the ctx carries user1,
    as the real checker would.
  - :49 now checks `code == CodeServerError` together with the named message.
  - :59-69: the half where access comes before the guard now sets `h.permissionChecker`. The old fixture set
    `h.kbSvc`, which no longer gates access. It also checks HTTP 403, `code == CodeForbidden`, that the
    message is not the fork refusal, and that the guard was not called again.
- These already asserted their own error and only needed identity added:
  - L30 searchbot: the stream carries the ErrForkRetrieval text, and no generic text or success frame.
  - L37 handler TestChatCompletionsForkRefusalAnswersCode102: the "lab refused question_and_messages: "
    prefix with code 102.
  - L31 TestCreateDataset_QdrantEngineWritesForkProfile: CodeServerError plus "fork's settings route".
  - The service fork pins: errors.Is ErrForkChat with CodedError 102, and ChatbotCompletion code 102 with
    ErrForkChat.

## Input-shape table (identity shape × code path, one pin per cell)
| Pin | Authorized identity → refusal path | Identity absent | Identity present but not allowed | Guard or name-propagation removed | Stream variant |
|---|---|---|---|---|---|
| L30 dify | PASS (500, ErrForkRetrieval, guard 1×) | dify_a1 (ctx), dify_a2 (c.Set) | in-test half: 403 CodeForbidden, guard 0× | dify_b | n/a |
| L30 searchbot ask | PASS (stream has the named text) | ask_a | n/a (no access check before the retriever) | ask_b | the SSE stream is the only path |
| L37 channel | PASS for stream false and true | chan_a2 (owner tenant "") | chan_a3 (owner tenant-2) | chan_b1 (result ignored), chan_b2 (block skipped) | in loop; chan_b1 fails stream=true |
| L37 handler chat completions | PASS (102 lab refused …) | hchat_a | n/a | hchat_b | non-stream only (pin as written) |
| L31 dataset create on qdrant | PASS (500 "fork's settings route") | create_a | n/a | create_b | n/a |

## Mutation table (both mutants per pin; every mutant FAILS the pin)
| Pin | Mutant | Observed failure |
|---|---|---|
| L30 TestDifyRetrievalRefusesForkProfileDatasets | a1: ctx identity removed from the request | `:42 status 401 {"code":401,"message":"Authentication required"}` |
| | a2: `c.Set("user")` removed (setupDifyTest) | `status 401 {"code":401,"message":"User not found"}` |
| | b: forkGuard block removed (dify_retrieval_handler.go) | `:78 a refused retrieval resolved the embedding model` |
| L30 TestSearchBotAskNamesTheForkRefusal | a: ctx identity removed | `stream "" lacks the named refusal` (the handler answers jsonInternalError(ErrUnauthenticated)) |
| | b: ErrForkRetrieval text branch removed (ask_service.go) | `stream ... "retrieval failed" lacks the named refusal` and `carries the generic text` |
| L37 TestChannelMessageRefusesForkChatBeforeTheSession | a2: channel owner identity "" | `reply "" error permission: user is required (guard calls 0)` |
| | a3: owner tenant-2, no access to the dialog | `reply "" error permission: access denied (guard calls 0)` |
| | b1: guard result ignored (`false && err != nil`) | `stream=false ... 1 creates` and `stream=true ... 1 creates` |
| | b2: guard block skipped | `reply "Sorry…" error <nil> (guard calls 0)` |
| L37 TestChatCompletionsForkRefusalAnswersCode102 | a: ctx identity removed in postChatCompletions | `200 {"code":401,"message":"permission: user is required"}` |
| | b: RefuseQuestionAndMessages check removed (chat_fork.go) | `200 {"code":102,"message":"lab failure worker_result: ..."}` |
| L31 TestCreateDataset_QdrantEngineWritesForkProfile | a: refusal call with t.Context() (no identity) | `upstream create on qdrant = 401, user id and tenant id are required` |
| | b: ForkSettingsMode refusal skipped (crud.go) | `upstream create on qdrant = 102, parse_type is required` |

**Mutants that survived in the first round, now fixed:**
- dify_a1 passed at first because the mock checker ignored ctx. The new identity-reading mock kills it.
- The first chan_a mutant (owner membership row removed) passed, because the personal-tenant owner needs no
  row. I removed the unneeded membership line, and chan_a2 and chan_a3 now carry the identity mutants.

**Production files were restored.** Before and after all mutants I took sha256 of
`git diff`, `git diff --cached` and the file contents for dify_retrieval_handler.go, ask_service.go,
chat_channel.go, chat_fork.go and dataset/crud.go. The two sets are identical (`diff` exit 0). The mutate
script also checks each file's sha256 after restore, and every one printed "restored=yes".

## Final outputs
Environment for every run: `MODEL_ASSETS_DIR=/home/jo/rf/ragflow_go/ragflow_deps GOMODCACHE=/home/jo/rf/ragflow-go-lab/build/go-mod GOPROXY=off GOFLAGS=-mod=mod GOTOOLCHAIN=local CGO_ENABLED=0`

- `go test -run '^$'` on the four package sets compiles clean untagged and with `-tags integration`,
  `-tags manual` and `-tags e2e`. With CGO_ENABLED=0, files tagged `cgo` are excluded; none of these
  directories has one.
- `go vet` on the same packages produced no output.
- `go test -count=1`:
```
ok   ragflow/internal/service            9.992s
ok   ragflow/internal/service/dataset    8.960s
--- FAIL: TestForkCheckRouteHandsOverAndAnswers (0.00s)
    fork_embedding_check_test.go:95: false: {Code:102 Message:No embedded chunks are available to compare. Data:null}
FAIL ragflow/internal/handler            4.166s
ok   ragflow/internal/handler/components_testpkg
ok   ragflow/internal/ingestion/service  8.688s
```

## Failures
UNIT: internal/handler TestForkCheckRouteHandsOverAndAnswers (the "false" branch)
VERDICT: FAIL. Production wire regression from the merge resolution. I did not weaken the test.
REASON: The merge rewrote `checkForkEmbedding`'s answers, internal/handler/fork_embedding_check.go:95 and
:112-119 (`git diff HEAD`). Before, it called `common.ResponseWithCodeData(c, code, nil, msg)`; now it calls
`common.RespondError(c, code, msg)`. `Respond` omits nil data, so the fork's get_json_result envelope loses
its always-present `"data": null` on refusals.
EVIDENCE: A probe with the test's Fatalf temporarily rewritten (then restored) printed:
`false: code=102 msg="No embedded chunks are available to compare." data=""`, meaning the data key is
absent. The test requires `string(e.Data) == "null"`.
PLAN TIE: inv_chat.md N2 (lines 104-109) limited the `ErrorWithCode`/`ResponseWithHttpCodeData` →
`RespondError`/`Respond` swap to handler/chat_session.go H1/H2 and dify :263-270, whose base envelope was
`{code,message}`. fork_embedding_check.go was not in that list. It used a different helper
(`ResponseWithCodeData`), and its contract is the fork's get_json_result with an always-present `data`. So
the resolution went further than planned; this is not an intended wire change.
SCOPE: production internal/handler/fork_embedding_check.go. The default branch, and the refusal at :95,
should answer through `common.ForkJSONResult(c, http.StatusOK, code, message, nil)`, which always writes
data. That is the call of whoever owns the handler resolution, not a test-file change. The :95 refusal has the
same omission and **no pin covers it**. The owner should add a test (data present and null on the
`embd_id`-required and internal-error refusals) as well as the code fix.

## Open risks and notes
- The integration-tier fork tests in dataset (fork_routes_integration_test.go,
  fork_vision_settings_integration_test.go, search_integration_test.go) compile, but I did not run them:
  they need real services.
- chat_rest_update_test.go, create_test.go, chat_channel_test.go, dify_retrieval_handler_test.go and
  chat_session_test.go show as UU (unmerged) in the index. I only edited the lines listed above. Staging
  their resolution is the caller's job.
- `deps/cl100k_base.tiktoken` is empty in both checkouts. Raw `go test` panics on it. `bash build.sh --test`
  probably does not: its `_ensure_cl100k_table` (build.sh:196-206) only treats a non-empty file as present
  (`[ -s ]`), so it would provision the table from the system copy or by download, which writes deps/. I
  did not run build.sh.
- The channel stream case cannot tell the stream path from the plain path by reply text: both return the
  apology before `onDelta` is wired. The session-write check is what bites (mutant b1 fails stream=true with
  "1 creates"). The delta-count check is a second fence that no mutant tripped, because fakePipeline errors
  before any delta.
- **Required action: `internal/service/dataset/fork_create_user_id_test.go` is untracked (`??`) and must be
  staged** with the resolution. Otherwise TestCreateForkDatasetWritesTheUserID drops out of the merge
  silently.
- I removed the channel pin's membership grant after showing it is not needed in the community build. Under
  `RAGFLOW_GO_TAGS=ee` the permission fixtures are real (grantServiceTestResource is a stub here), so the
  no-grant fixture may behave differently. That is for the ee owner; upstream's own channel tests have the
  same shape.
