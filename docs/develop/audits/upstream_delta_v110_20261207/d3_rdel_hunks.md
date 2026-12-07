# R-del part 5: explorer hunk reads (facts only; lead verdicts in rdel_classes.tsv and DESIGN part 5)

Brief:

> # Brief: R-del hunk read (facts only, read-only)
> 
> ## Hard facts (lead, verified this session)
> - Repository: /home/jo/rf/ragflow_go (git worktree on branch spike/go-qdrant-rc1). Run git from there. READ-ONLY:
>   no checkout, no stash, no commit, no edits in the repo. Your only write is your output file.
> - Upstream v1.0.0 = `db1cd5929`. Upstream tag v1.1.0 = `43ee1ef65`. Both are reachable commits in this repo.
> - The community (CE) build is the build without the `ee` tag. Enterprise code (`*_ee.go`, `//go:build ee`) is NOT in
>   this repo; only the `//go:build !ee` stubs are. The build line sits at about line 17, below the licence header.
> - Input table: docs/develop/audits/upstream_delta_v110_20261207/d3_rdel_dellines.tsv. Columns: sha, unit, status,
>   path, deleted=N, v100_present=M, parent line numbers of the v1.0.0-present deleted lines. Rows with status
>   `STUB-A`/`STUB-M` are `!ee` stub files the commit adds or modifies. Other rows are non-stub, non-test Go files from
>   which the commit deletes lines; v100_present counts deleted lines whose blame is at or before db1cd5929.
> - RTK rewrites shell commands and may summarize output. Prefix every git command with `rtk proxy` (e.g.
>   `rtk proxy git show <sha> -- <path>`). Never cap a grep or git output with head/tail when it backs a finding.
> - Code lookup: `git show`, `git grep <pattern> 43ee1ef65 -- internal/` and `git grep ... db1cd5929` are the tools
>   here (codegraph indexes the lab HEAD, not these upstream revisions, so it is not useful for this task).
> 
> ## Task (for each sha assigned to you)
> 1. Stub bodies. For every STUB-A/STUB-M row, read the functions/methods/vars the commit ADDS or CHANGES in that stub
>    file (`rtk proxy git show <sha> -- <path>`). For each, record: name, CE behaviour, class:
>    - `permissive`: returns allow/true/nil error/passes input through/no-op;
>    - `restrictive`: returns an error, false/deny, a "disabled"/"not supported"/feature-disabled response, an empty
>      result where a real one was produced before, or skips work.
>    For each `restrictive` one, list every call site in the commit's `+` lines AND at the tag
>    (`rtk proxy git grep -n '<name>(' 43ee1ef65 -- '*.go'`, uncapped), and say whether the call guards code that
>    existed at db1cd5929 (i.e. a v1.0.0 path now refused or skipped in CE).
> 2. Deletion hunks. For every non-stub row with v100_present > 0, read the hunks (`rtk proxy git show <sha> -- <path>`)
>    and give each hunk one disposition:
>    - `edit`: ordinary edit; the behaviour stays in CE (say in one line what changed);
>    - `relocation`: the deleted code moved elsewhere in CE; give the destination file:line AT THE TAG 43ee1ef65;
>    - `hook-replaced`: the deleted v1.0.0 code is replaced by a call to a hook whose CE (`!ee`) implementation is
>      no-op or restrictive; name the hook, its stub file:line and CE behaviour;
>    - `removed`: the deleted v1.0.0 behaviour has no CE destination at the tag 43ee1ef65 (check the tag, not only the
>      commit, with git grep).
>    Import-only or signature-only hunks may be grouped as one `edit` line per file.
> 3. Do NOT give replaces/yes/no verdicts; facts only. Lead adjudicates.
> 
> ## Output (write incrementally, after each sha, to your named file; markdown)
> Per sha a section `## <sha>` with two tables:
> - stubs: | unit | stub file | name | CE behaviour | class | restrictive call sites (file:line at tag; guards v1.0.0 path? y/n + evidence) |
> - hunks: | unit | file | parent lines | disposition | evidence (file:line at tag, or the quoted deleted/added line) |
> End with a line `DONE <sha list>`. If you cannot settle a hunk, say `unsettled` with what is missing.
> Final reply to the lead: 5 lines max, naming any `restrictive` stub guarding a v1.0.0 path and any `hook-replaced` or
> `removed` hunk. Do not paste the tables in the reply.

# Group A

## cb130032b

Stubs (all `!ee`; tag lines checked)

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U1_PARSERS | internal/agent/canvas/stub.go:7 | pushFilteredEvent | returns false = "not handled", PushEvent continues (runner.go:455 `if pushFilteredEvent(...) { return }`) | permissive | none |
| U4_DEPLOY | internal/compliance/stub.go | WithOutputFilter | returns ctx, ctx.Err() (nil unless ctx cancelled) | permissive | none |
| U4_DEPLOY | internal/compliance/stub.go:31 | FilterOutput | returns text, ctx.Err() | permissive | none |
| U4_DEPLOY | internal/compliance/stub.go:35 | FilterText | returns text | permissive | none |
| U4_DEPLOY | internal/compliance/stub.go | OutputFilterEnabled | returns false (feature flag query; added in the stub, no `+` call site in this commit's non-stub hunks I read) | permissive (flag=off means no filtering) | n/a |
| U4_DEPLOY | internal/compliance/stub.go:39 | ValidateSetting | returns nil | permissive | none |
| U4_DEPLOY | internal/handler/stub.go | filterSearchResponse | returns true (continue) | permissive | none |
| U4_DEPLOY | internal/handler/stub.go | filterDifyRecords | returns nil | permissive | none |
| U4_DEPLOY | internal/handler/stub.go:40 | filterChunkResponse | returns data, nil | permissive | none |
| U4_DEPLOY | internal/service/stub.go | prepareAgentOutput | returns ctx, ctx.Err() | permissive | none |
| U4_DEPLOY | internal/service/stub.go | filterAgentOutput | returns inputs unchanged | permissive | none |
| U4_DEPLOY | internal/service/stub.go | (*ChatPipelineService).filterChatOutput | returns input channel unchanged | permissive | none |
| U4_DEPLOY | internal/service/stub.go:361 | filterAskOutput | returns input channel unchanged | permissive | none |

Hunks

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U3_CHAT | internal/agent/component/message.go | 265,299,349 | hook-replaced | deleted `exportMessageAttachment(ctx, exportFmt, resolved)`, `Text: rendered`, `AgentResponse: rendered` now use safeResolved/safeRendered = compliance.FilterText (message.go:257-258 at tag); CE FilterText = identity (compliance/stub.go:35), so CE behaviour unchanged |
| U5_INGEST | internal/handler/chunk.go | 96,184,733 | hook-replaced | deleted `common.RespondSuccess(c, resp.Chunk/resp/resp, "success")` now `filterChunkResponse(ctx, ...)` (chunk.go:146,239 at tag) then RespondSuccess; CE stub handler/stub.go:40 returns data,nil. Also AddChunk adds compliance.WithOutputFilter (chunk.go:769) = permissive |
| U3_CHAT | internal/service/ask_service.go | 150 | hook-replaced | deleted `return out` now `return filterAskOutput(ctx, out)` (ask_service.go:155); CE service/stub.go:361 identity |
| U3_CHAT | internal/service/bot_completion.go | 333 | hook-replaced | deleted `prologue := stringFromMap(...)` now `compliance.FilterOutput(ctx, stringFromMap(...))` (bot_completion.go:326); CE returns text, ctx.Err() |

DONE cb130032b

## fc60ae8e7

Stubs

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| OUT | internal/cli/local_parse_license_stub.go | (*CLI).refreshLocalParseFeatures(int, string) | returns nil | permissive | none |
| U4_DEPLOY | internal/handler/pipeline_catalog_stub.go | filterLicensedPipelines | returns catalog unchanged (call at handler/pipeline.go:77 at tag; the function was later moved to handler/stub.go:132, identical body) | permissive | none |
| U1_PARSERS | internal/parser/parser/wps_license_stub.go | checkWPSLicense(string) | returns nil (tag: wps_license_stub.go:7 now takes ctx, still `return nil`); called at tag doc_parser.go:66, docx_parser.go:65, pptx_parser.go:99, xls_parser.go:77, xlsx_parser.go:88 | permissive | none |

Note: the commit also adds utility.ErrFeatureDisabled (internal/utility/feature.go, non-stub, no `!ee` tag); no CE code in this commit produces it (all license stubs return nil). At the tag the error moved to internal/license/errors.go:21; CE producers at the tag outside this commit: handler/stub.go:127, service/bot.go:193, service/agent.go:1799 and :2065 (not assessed, not this sha).

Hunks (all `edit`: the deleted lines are replaced by the same call with an added error return; the new error is only non-nil when ErrFeatureDisabled / license denial, which no CE stub produces)

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U5_INGEST | internal/handler/pipeline.go | 77 | hook-replaced | deleted `RespondSuccess(c, h.registry.List(), "success")`; now `filterLicensedPipelines(h.registry.List())` (tag pipeline.go:77); CE identity (handler/stub.go:132) |
| U1_PARSERS | internal/parser/parser/email_parser.go | 122-127, 654-655, 665, 667, 672, 677, 762 | edit | comment rewrite + `rechunkEmailAttachments` now returns ([]map, error); error only on ErrFeatureDisabled (tag email_parser.go:730,750); `return nil`->`return nil, nil` |
| OUT | internal/service/agentic_pipeline.go | 216, 536, 543, 566 | edit | `convertMessagesToEino` now returns ([]*schema.Message, error); error propagation only |
| U3_CHAT | internal/service/chat_pipeline.go | 607,621,1162,1746,1763,2096,2106,2109,2111,2146,2148,2655,2663,2664,2666,2695,2722,3102,3104,3106,3112,3114 | edit | splitFileAttachments/splitChatAttachments/chatHistoryMessage gain an error return; same behaviour on non-license errors (still warn and fall back) |
| U5_INGEST | internal/service/file/file_content.go | 166,283,286,290,297,301,303 | edit | parseFileContent returns (string, error); fallback to raw `string(data)` unchanged except for ErrFeatureDisabled (tag file_content.go:295,305) |

DONE fc60ae8e7

## 530fbd88c

Stubs

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/dao/model_group_failover_stub.go | MarkGroupMemberInactive | returns (false, nil) = "not treated as a group", no work | permissive (no-op) | tag call sites: dao/model_group_failover_invoke.go:128, ingestion/task/embedder.go:330, service/agentic_pipeline.go:211 (and in the commit: flipChatGroupMember in chat_pipeline.go). All are failover flips behind a gp- group-ref check (common.ParseGroupModelRef); `git grep ParseGroupModelRef MarkGroupMemberInactive db1cd5929` returns nothing, so no v1.0.0 path is guarded: n |
| U1_PARSERS | internal/ingestion/component/dispatch_model_group_stub.go | defaultMarkGroupMemberInactive | returns (false, nil), no-op | permissive (no-op) | the only caller is noteGroupMemberFailure (dispatch_model.go, added by the commit) via package var markGroupMemberInactive; neither name exists at the tag (git grep at 43ee1ef65 finds no hit), so renamed or removed later. Not a v1.0.0 path: n |

Hunks

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U1_PARSERS | internal/ingestion/component/extractor.go | 1663-1668 | edit | deleted inline state/tenant_id read in resolveExtractorChatConfig, extracted into new extractorTenantIDFromCtx (same logic, same early return); the commit's added failure-flip is behind noteGroupMemberFailure (no-op in CE) |
| U3_CHAT | internal/service/chat_pipeline.go | 1318-~1480 (169 deleted lines) | edit | inline stream callbacks (tool-delta and plain-delta in AsyncChat and AsyncChatSolo) lifted unchanged into named closures onToolDelta/onDelta so a retry can reuse them; the new retry blocks run only when ParseGroupModelRef(chat.LLMID) is true and flipChatGroupMember returns early otherwise. I read the whole diff; I compared the moved bodies by eye, not by tool |

DONE 530fbd88c

## 2a1273a3e

Stubs

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U1_PARSERS | internal/ingestion/component/schema/stub.go:20 | ParserGlobalOptions | returns nil map; caller pipeline_params.go:231 then does `globalOptions[pk]` lookups that always miss, so the original cleaning path runs | permissive | none |
| U1_PARSERS | internal/ingestion/component/schema/stub.go:22 | ApplyParserGlobalOptions | empty body; caller component/parser.go:212 | permissive (no-op) | none |
| U1_PARSERS | internal/parser/parser/stub.go | wordParserOptions struct{}, configure(map) | empty no-op | permissive | none |
| U1_PARSERS | internal/parser/parser/stub.go | wordParserOptions.prepareIR | returns (irJSON, false), input passed through | permissive | none (callers: doc_parser.go, docx_parser.go) |
| U4_DEPLOY | internal/service/document/stub.go:49 | inheritFallbackParserOptions | empty body; caller document_parser_selection.go:208 | permissive (no-op) | none |

Hunks

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U1_PARSERS | internal/parser/parser/doc_parser.go | 72,73,74,89 | edit | `extractDocText` call is now wrapped in `if !irChanged`; CE prepareIR always returns false, so extractDocText runs exactly as before. Line 89 `len(sections) > 0` -> `len(sections) > 0 \|\| irChanged`, same in CE |

DONE 2a1273a3e

## 5d67f79a2

Stubs

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U1_PARSERS | internal/ingestion/component/stub.go:31 | attachResumeHook | empty body; ExtractorComponent.resume stays nil, so `resumeOn := c.resume != nil && ...` is false (extractor.go:323 call at tag) | permissive (no-op) | none |
| U1_PARSERS | internal/ingestion/pipeline/stub.go:25 | editionTemplateFS | returns builtinTemplateFS (the same embed.FS DefaultRegistry used at v1.0.0) | permissive (identity) | none |

Hunks

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U1_PARSERS | internal/ingestion/component/extractor.go | 305 | edit | deleted `return &ExtractorComponent{Param: p}, nil`, now `c := &ExtractorComponent{Param: p}; attachResumeHook(c, params); return c, nil` (tag extractor.go:323); hook is additive and a no-op in CE |
| U1_PARSERS | internal/ingestion/component/extractor.go | 785 | edit | deleted `progress.NewSplit(keywordsOn, tagsOn, remainingOn)`, now `NewSplit(resumeOn, keywordsOn, tagsOn, remainingOn)`; NewSplit counts only true entries (progress/fraction.go:86-93 at tag), so with resumeOn=false the windows are identical |
| U1_PARSERS | internal/ingestion/pipeline/builtin_registry.go | 86 | hook-replaced | deleted `NewRegistryFromFS(builtinTemplateFS, "template")`, now `NewRegistryFromFS(editionTemplateFS(), "template")` (tag builtin_registry.go:91); CE hook editionTemplateFS (pipeline/stub.go:25) returns builtinTemplateFS: no-op, same templates |
| U1_PARSERS | internal/ingestion/pipeline/pipeline_params.go | (v100_present=0; deleted lines are post-v1.0.0) | edit | inline slice literal `[]string{"keywords",...}` moved to var extractorParamCloneKeys, same five keys |

DONE 5d67f79a2

## 505623d4e

Stubs (internal/deepdoc/native/device_seam_stub.go, tag `cgo && !ee`; tag line numbers)

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| OUT | device_seam_stub.go:34 | gpuAvailable | false | restrictive (capability flag off) | only normalizeDevice (:40). Not a v1.0.0 path: n |
| OUT | device_seam_stub.go:39 | normalizeDevice | always returns DeviceConfig{} (discards any non-CPU policy) | restrictive (drops GPU settings) | device_seam.go:59 (SetDevice). v1.0.0 had no device setting (`git grep 'DeepdocDevice\|DeepDocDevice\|ParseDevice' db1cd5929` is empty); CPU was the only behaviour: n |
| OUT | device_seam_stub.go:55 | parseDeviceHook | "" or "cpu" -> (DeviceConfig{}, nil); well-formed gpu/gpu:N -> error "not supported in this build: GPU requires the enterprise edition"; malformed -> "invalid device" error | restrictive for gpu specs, permissive for cpu | via native.ParseDevice (device_seam.go:71), only caller internal/server/deepdoc/register_cgo.go:61 (RegisterNativeDeepDoc; spec defaults to "cpu" via resolveDeviceSpec when flag and env are blank, so the default CE start path succeeds). Guards a new option, not a v1.0.0 path: n |
| OUT | device_seam_stub.go:68 | isGPURequest | pure predicate | n/a | only parseDeviceHook |
| OUT | device_seam_stub.go:83 | applyDeviceHook | returns nil, no session option change | permissive (no-op) | caller native/session.go:311 |
| OUT | device_seam_stub.go:85 | registerEPHook | returns nil | permissive (no-op) | caller native_analyzer.go:84 (Register) |

Hunks

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U1_PARSERS | internal/deepdoc/parser/pdf/inference/native_analyzer/native_analyzer.go | 103,104,106 | edit | deleted Serving() comment and `return canServe(registeredModelDir)`; now `canServe(...) && deepdoctype.NativeDocAnalyzerFactory != nil`. In CE registerEPHook returns nil, so the factory is installed whenever Register passes InitORT, same result as before |
| U1_PARSERS | internal/server/deepdoc/server.go | 31 | edit | import-only: `"ragflow/internal/deepdoc/native"` replaced by aliased `native "ragflow/internal/deepdoc/native"` plus `os` import |

DONE 505623d4e

# Group B

## dc9b63ea7

stubs:

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U2_SYNC | internal/syncer/stub.go (`//go:build !ee`, added) | recordTaskEvent(string,int,string,string) | empty body, no-op | permissive | n/a |

hunks:

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U2_SYNC | internal/service/sync_prune_service.go | 48,62 | edit | DeleteStale gains `onDelete func(docID string, err error)` param (nil-safe); `if err = s.deleter.DeleteDocument(...); err != nil` split into assignment + optional callback + `if err != nil`; same behaviour |
| U2_SYNC | internal/syncer/prune_runner.go | 88,92 | edit | `DeleteStale(ctx, taskContext, retain)` -> passes onDelete closure that calls recordTaskEvent (no-op in CE); `return r.taskService.CompletePrune(...)` -> `nextTask, err := CompletePrune(...); if err != nil {recordTaskEvent}; return nextTask, err`; same result |
| U2_SYNC | internal/syncer/sync_runner.go | 313,404 | edit | 313: submit closure `return r.processDocuments(...)` -> calls processDocuments, builds message, recordTaskEvent, returns `stats, err` (same values). 404: processDocument signature gets named return `err` plus deferred recordTaskEvent; body logic unchanged |
| U2_SYNC | internal/syncer/task_worker.go | 200 | edit | `if !failed { scheduleRetry(ctx,id,transientRetryDelay(attempts)) }` -> `if failed {recordTaskEvent} else if attempts > 0 { delay := transientRetryDelay(attempts); recordTaskEvent; w.scheduleRetry(ctx,id,delay) } else { w.scheduleRetry(ctx,id,transientRetryDelay(attempts)) }`; retry scheduling retained in both non-failed branches |

Other files in the commit (task_coordinator.go) only add recordTaskEvent calls, no deleted v1.0.0 lines.

DONE dc9b63ea7

## 2205244c4

stubs (stub file added by commit: internal/service/chat_session_permissions_stub.go; at tag 43ee1ef65 the same functions live in internal/service/stub.go:422-446):

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U3_CHAT | internal/service/chat_session_permissions_stub.go | chatSessionListOwner | returns requestedOwnerID, nil | permissive | n/a (chat_session.go:139 at tag) |
| U3_CHAT | same | chatSessionOwnerFilter | returns requestedOwnerID ("" at the only caller), nil | permissive | n/a (chat_session.go:296 at tag) |
| U3_CHAT | same | authorizeChatSessionOwner | nil session -> permission.ErrResourceNotFound; else checker.CheckResource(ChatSession, session.ID, operation) | restrictive-conditional (delegates to checker; adds a check at GetSession) | chat_session.go:202 (GetSession, tag; commit used OperationUpdate, tag uses Update, or Read when session.Source==EmbedWeb): GUARDS v1.0.0 path = y. GetSession existed at db1cd5929:chat_session.go:179 and checked only ChatSession Read (db1cd5929:195). In CE chatSessionResource (permission/database_source.go:1132-1146 at tag) grants TenantOperations only Read; Update only to owner/creator, so a tenant member who could read a session now gets denied for non-embed sessions. Other sites same op as before: chat_session.go:331 (Delete, was Delete), 544 (Delete, was Update: op changed Update->Delete) |
| U3_CHAT | same | authorizeChatSessionConversation | returns nil | permissive | n/a (chat_session.go:1191 at tag) |
| U3_CHAT | same | authorizeChatSessionFeedback | nil session -> ErrResourceNotFound; else CheckResource(ChatSession, Update) | permissive (same check as v1.0.0 line 610, plus nil-session guard) | chat_session.go:609 at tag; same op as v1.0.0 so no new refusal |

hunks:

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U3_CHAT | internal/entity/chat.go | 65 | edit | json tag `operator_permission,omitempty` -> `operator_permission` |
| U3_CHAT | internal/service/chat_session.go | 215 | edit | CreateSession check op OperationCreate -> OperationUse on same Chat resource |
| U3_CHAT | internal/service/chat_session.go | 281, 539 | edit | blank-line removals |
| U3_CHAT | internal/service/chat_session.go | 290-297, 302-309 | hook-replaced | delete_all: deleted `s.permissionChecker.Scope(ScopeQuery{Kind ChatSession, Parent chat, Operation Delete, Entry chat Read})` + ScopeNone handling + `ListByResourceIDs(..., sessionIDs, ...)`; replaced by hook chatSessionOwnerFilter (stub: internal/service/chat_session_permissions_stub.go, now service/stub.go:426; CE returns requestedOwnerID "") and `ListByResourceIDs(ctx, DB, chatID, nil, "", "", ownerFilter, ...)`. CE effect: no up-front scope filter; all sessions of the chat are listed (tag chat_session.go:296-302); per-session authorizeChatSessionOwner(Delete) still runs in the loop (tag chat_session.go:331), embed-web sessions skipped (tag 304-307) |
| U3_CHAT | internal/service/chat_session.go | 337 | hook-replaced | `CheckResource(ChatSession, sid, Delete)` -> authorizeChatSessionOwner(..., Delete, ...) (tag chat_session.go:331); CE stub performs the same CheckResource(Delete) |
| U3_CHAT | internal/service/chat_session.go | 548 | hook-replaced | `CheckResource(ChatSession, Update)` -> authorizeChatSessionOwner(..., OperationDelete, ...) (tag chat_session.go:544); CE stub does CheckResource with op Delete (op changed Update->Delete) |
| U3_CHAT | internal/service/chat_session.go | 610 | hook-replaced | `CheckResource(ChatSession, Update)` -> authorizeChatSessionFeedback (tag chat_session.go:609); CE stub does CheckResource(Update), same check |
| U3_CHAT | internal/service/memory.go | 633 | edit | `NewDatabaseChecker(db).CheckResource(Memory, Update)` replaced by `checker.CheckFeature(ctx,"memory",ActionWrite)` (CE communityPolicy returns nil, permission/policy.go:53-62 at tag) + `CheckResourcePermission(Manage)` falling back to `(Owner)` + ctx.Err() check. Behaviour stays in CE; check semantics changed (Manage/Owner mask vs Update operation); not compared further |
| U3_CHAT | internal/service/memory.go | 670 | edit | share check uses shared `checker` and `memoryRef`; same op OperationShare |

Impact note: nothing deleted that has no CE destination; no `removed` hunks.

DONE 2205244c4

## ef2e601d7

stubs:

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/admin/stub.go (STUB-M) | deleteEvaluationsEE | REMOVED from admin stub (and gorm import dropped); same body moved verbatim to internal/service/user_delete_stub.go | n/a (removal, moved) | n/a |
| U3_CHAT | internal/service/user_delete_stub.go (STUB-A, `//go:build !ee`) | deleteEvaluationsEE(ctx, *gorm.DB, string, string, *DeleteUserResult) error | returns nil | permissive | n/a (only caller: service/user_delete.go:453 at tag) |

hunks:

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U4_DEPLOY | internal/admin/service.go | 79,80 | relocation | `deleteEngine engine.DocEngine` / `deleteStorage storage.Storage` fields on admin Service removed; now `UserDeletionService{engine, storage}` at internal/service/user_delete.go:46 (tag); zero value falls back to engine.Get() / storage factory as before |
| U4_DEPLOY | internal/admin/service.go | 341-351 | relocation | `DeleteUserResult` struct moved to internal/service/user_delete.go:35 (tag) |
| U4_DEPLOY | internal/admin/service.go | 357, 359 | edit | doc comment and DeleteUser return type -> `*servicepkg.DeleteUserResult` (admin/service.go:344,346 at tag) |
| U4_DEPLOY | internal/admin/service.go | 384 | edit | `return s.deleteUserData(ctx, user)` -> `UserDeletionService{}.Delete(ctx, user)` in commit; at tag admin/service.go:371 uses `deletion := servicepkg.UserDeletionService{}` (later evolved to DeleteTx at service/user_delete.go:86). Same cascading delete in CE |
| U4_DEPLOY | internal/admin/user_delete.go -> internal/service/user_delete.go (rename, 96% similar) | 17 (package), 29 (import servicepkg), 63,68,72 (receiver/field names), 322,325,334,358 (servicepkg.IndexName/MemoryIndexName/BuildMetadataIndexName prefix), 703 | edit | file moved admin->service; `(s *Service) deleteUserData` -> `(s UserDeletionService) Delete`; `servicepkg.` qualifiers dropped. No behaviour deleted |

DONE ef2e601d7

## 0976cf30e

stubs (all permissive; none restrictive):

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/handler/dataset_artifact_permission_stub.go | readableArtifactSources | returns all-true visibility slice, nil | permissive | n/a |
| U4_DEPLOY | same | (h *DatasetArtifactHandler) artifactWriteAllowed | true | permissive | n/a |
| U4_DEPLOY | same | (h *DatasetArtifactHandler) checkArtifactWrite | true | permissive | n/a |
| U4_DEPLOY | same | checkDatasetArtifactWrite | true | permissive | n/a |
| U4_DEPLOY | same | checkDocumentGraphWrite | nil | permissive | n/a |
| U4_DEPLOY | same | wikiPageSourceReadable | true | permissive | n/a (used by file_commit.go canReadWikiPage) |
| OUT | internal/service/compilation_template_group_permission_stub.go | authorizeCompilationTemplateGroupOwner(string, *entity.CompilationTemplateGroup) | nil | permissive | n/a (callers: UpdateGroup / DeleteGroup in compilation_template_group_service.go) |

hunks (dataset_artifact.go line numbers refer to handler at tag 43ee1ef65; the service file moved to internal/service/datasetartifact/service.go at the tag):

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U5_INGEST | internal/handler/dataset_artifact.go | 87,92 | edit | AnyArtifact: `h.svc.HasWiki` + `if has` -> list with source-access callback (readableArtifactSources, CE all-true) in commit; at tag handler:196 `HasWikiWithSourceAccess(..., readableArtifactSources)`. HasWiki itself still exists (datasetartifact/service.go:193) |
| U5_INGEST | internal/handler/dataset_artifact.go | 115 | edit | ListArtifacts: `ListWikiPages` -> `ListWikiPagesWithSourceAccess(..., readableArtifactSources cb)` (tag handler:227-228); CE hook all-true |
| U5_INGEST | internal/handler/dataset_artifact.go | 156-162 | edit | UpdateArtifact: the optional `GetWikiPage` for audit moved earlier and made mandatory (404 if nil); `checkArtifactWrite` (CE true) added. Behaviour for CE: a failing/missing page read now returns error instead of warning (tag handler:~250-258) |
| U5_INGEST | internal/handler/dataset_artifact.go | 292 | edit | ListArtifactTopics: `ListWikiTopics(keywords)` -> commit: pages visible via callback + ListWikiTopics; at tag handler:352-353 `SearchWikiTopicsWithSourceAccess(..., readableArtifactSources)`; CE hook all-true |
| U5_INGEST | internal/handler/dataset_artifact.go | 392 | edit | AnySkill: `HasSkill` -> `SkillSourceDocGroups` + readable filter in commit; tag handler:541 `HasSkillWithSourceAccess`; CE all-true |
| U5_INGEST | internal/handler/dataset_artifact.go | 464, 499 | edit | DeleteSkills/DeleteSkill: `h.svc.DeleteSkills(...c.Param("dataset_id")...)` -> datasetID var, preceded by SkillSourceDocGroups + checkArtifactWrite/checkDatasetArtifactWrite (CE true); delete still executes (tag handler:645-648, 702-705) |
| U5_INGEST | internal/handler/dataset_artifact.go | 587,588,593 | hook-replaced | DeleteDocumentGraph: deleted `_, tenantID, _ := h.datasetOwner(c, datasetID); if tenantID == "" {return}`. datasetOwner (commit 0976cf30e:handler/dataset_artifact.go:52-79, same at db1cd5929) did GetUser + GetKnowledgebaseByID + `permission.NewDatabaseChecker(dao.DB).CheckResource(Dataset, datasetID, OperationRead)`. Replacement (tag handler:796-820) is GetUser + GetKnowledgebaseByID + hook `checkDocumentGraphWrite(c, documentID)` (stub: internal/handler/dataset_artifact_permission_stub.go:20 at tag, CE returns nil). So in CE the dataset Read permission check on this route is no longer performed; no other CE check substitutes (tag handler:796-820 has none) |
| U5_INGEST | internal/handler/file_commit.go | 51,52,53 | edit | struct field alignment + new `wikiPageAccessChecker` field; falls back to wikiPageSourceReadable (CE true) |
| U5_INGEST | internal/service/dataset_artifact_service.go | 180-184,188,280,282,921,922,984,1036,1370-1374,1384,1394-1396,1404-1408,1415,1427,1428 (29 v1.0.0-present lines) | edit | struct field additions (SourceDocIDs, CanEdit), added `source_doc_ids` to select-field lists, populate SourceDocIDs; no behaviour removed. Service later moved to internal/service/datasetartifact/service.go |
| U5_INGEST | internal/service/dataset_structure_graph.go | 280,284 | edit | StructureGraphRelation literals gain `source_doc_ids` |

Not in the input table but in the commit: handler/compilation_template_group.go adds ErrPermissionDenied -> 403 mapping only (no deletions).

DONE 0976cf30e

## d913e2dab

stubs (file names as in commit; at tag 43ee1ef65 handler stubs consolidated into internal/handler/stub.go:114-118 and the service stubs into internal/service/stub.go:87-112):

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/handler/document_operator_permission_stub.go | documentOperatorPermissions | returns nil map, nil error (every document's `operator_permission` reads as 0 in list items) | permissive (no error; note value 0) | n/a (handler/document.go:655 at tag) |
| U4_DEPLOY | same | documentOperatorPermission | returns 0, nil | permissive (note value 0) | n/a (handler/chunk.go:230 at tag) |
| U4_DEPLOY | internal/service/dataset/ingestion_permission_stub.go | readableIngestionLogDocuments | returns nil *gorm.DB, nil error (nil => no `document_id IN` filter in dao/pipeline_operation_log.go) | permissive | n/a (dataset/ingestion.go:319 at tag) |
| U4_DEPLOY | same | checkIngestionLogDocumentRead | nil | permissive | n/a (dataset/ingestion.go:189, 383 at tag) |
| U4_DEPLOY | internal/service/document/stub.go (STUB-M) | (s *DocumentService) stopIngestionTasks | verbatim former body of StopIngestionTasks: `RequestStopMany(ctx, taskIDs, &userID)` | permissive (relocation of v1.0.0 lines) | n/a (document_ingest.go:74 at tag) |
| U4_DEPLOY | internal/service/stub.go (STUB-M) | CheckDocumentWrite(ctx, docID, dsID, datasetOp, documentOp) | if datasetOp != "": CheckResource(Dataset, datasetOp); if documentOp == "": nil; else CheckResource(Document, documentOp). Checker-dependent (returns checker errors); AND of dataset and document checks | delegating (not blanket restrictive) | call sites at tag: chunk.go:775 (Parse, Run,""), 891 (StopParsing, Run,""), 1262, 1408, 1688, 1833, 1925 (Update,Update), document_ingest.go:60 (IngestDocuments Run,""), 144 (Ingest Run,""). Each replaces a v1.0.0 check: either dataset-level Run/Update (equal strength, now evaluated per existing document, see hunks) or `CheckDocumentAccess(Update)`. v1.0.0 CheckDocumentAccess (db1cd5929:internal/service/document_permission.go:13-29) = dataset check, and only on ErrPermissionDenied/ErrMembershipNotFound fell back to the document check (OR). The Update,Update sites now require dataset Update AND document Update. Whether that refuses any case v1.0.0 allowed in CE: unsettled (needs permission/policy.go resolveResource semantics for a user who passes dataset but not a document whose user_id/created_by differs; documentResource at permission/database_source.go:1030-1050 copies the dataset's operation lists but sets OwnerUserID to the document's uploader) |
| U4_DEPLOY | same | CheckDocumentManage | identical body to CheckDocumentWrite ("preserves the community permission checks") | delegating, same note | call sites at tag: handler/document.go:369 (UpdateDocument, Update,Update; was CheckDocumentAccess(Update) at db1cd5929:handler/document.go:356), service/document/document_dataset_update.go:190 (UpdateDatasetDocument, Update,Update; was CheckDocumentAccess(Update) at db1cd5929:document_dataset_update.go:143), service/dataset/metadata.go:28 (UpdateDocumentMetadataConfig, Update,"": dataset Update only, equal to the removed v1.0.0 dataset Update check) |

hunks:

| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U5_INGEST | internal/dao/pipeline_operation_log.go | 134 | edit | GetFileLogsByKBID gains trailing `readableDocuments *gorm.DB` param; `if readableDocuments != nil` adds `document_id IN (?)`; CE passes nil, so no extra filter |
| U5_INGEST | internal/handler/document.go | 371 | edit | UpdateDocument `CheckDocumentAccess(Update)` -> `CheckDocumentManage(Update, Update)` (tag handler/document.go:369); semantics OR -> AND as above, see stub row |
| U5_INGEST | internal/handler/document.go | 710 | edit | list item now sets `item["operator_permission"] = operatorPermissions[doc.ID]` (0 in CE) |
| U5_INGEST | internal/handler/document.go | 1480-1483 | relocation | StartIngestionTask handler: deleted dataset `OperationRun` check; now in service IngestDocuments: per existing doc `CheckDocumentWrite(ctx, docID, datasetID, OperationRun, "")` (internal/service/document/document_ingest.go:60 at tag). Residual: the dataset Run check no longer runs when no listed doc exists (loop `continue`s on not-found) |
| U5_INGEST | internal/handler/document.go | 1568-1572 | relocation | ParseDocuments handler dataset Run check -> `PrepareDocumentWriteCheck(ctx, datasetID, inDataset, OperationRun, "")` at internal/service/document/document_parse.go:477 (tag); PrepareDocumentWriteCheck skips the dataset check when the document list is empty (internal/service/document_permission.go at tag) |
| U5_INGEST | internal/handler/document.go | 1625-1628 | relocation | StopParseDocuments handler dataset Run check -> document_parse.go:539 (ids path) and :650 (cancel_all path) at tag, same PrepareDocumentWriteCheck(Run,"") |
| U5_INGEST | internal/handler/document.go | 1906-1909 | relocation | handleBatchUpdateDocumentMetadatas handler dataset Update check -> internal/service/document/document_metadata.go:798 at tag `PrepareDocumentWriteCheck(ctx, datasetID, ids, OperationUpdate, "")` |
| U5_INGEST | internal/service/chunk/chunk.go | 671-675 | relocation | StopParsing: dataset Run check at entry -> per-document `CheckDocumentWrite(Run,"")` in loop (chunk.go:891 at tag) |
| U5_INGEST | internal/service/chunk/chunk.go | 680, 686, 687 | edit | `kbDAO.GetByID` -> `s.getKnowledgebaseByID`; docs collected before cancel loop; successCount moved |
| U5_INGEST | internal/service/chunk/chunk.go | 775-778 | relocation | Parse: entry `checkDatasetAccess(Run)` -> per-document `CheckDocumentWrite(Run,"")` (chunk.go:775 at tag) |
| U5_INGEST | internal/service/chunk/chunk.go | 1117-1122 | relocation | SwitchChunks: `getAccessibleKnowledgebase(Update)` (= dataset Update check + kb load, db1cd5929:chunk.go:724-733) -> CheckDocumentWrite(Update,Update) (tag chunk.go:1262; dataset op included) + getKnowledgebaseByID |
| U5_INGEST | internal/service/chunk/chunk.go | 1131 | edit | `CheckDocumentAccess(Update)` -> `CheckDocumentWrite(Update, Update)` (OR->AND, see stub row) |
| U5_INGEST | internal/service/chunk/chunk.go | 1230-1236 | relocation | UpdateChunk: same pattern as 1117-1131 (tag chunk.go:1408) |
| U5_INGEST | internal/service/chunk/chunk.go | 1572, 1573 | relocation | RemoveChunks: getAccessibleKnowledgebase(Update)+CheckDocumentAccess(Update) -> CheckDocumentWrite(Update,Update) + getKnowledgebaseByID (tag chunk.go:1688) |
| U5_INGEST | internal/service/chunk/chunk.go | 1705-1709, 1712, 1714, 1723 | relocation | AddChunk: `checkDatasetAccess(Update)` -> CheckDocumentWrite(Update,Update) (tag chunk.go:1833); missing-dataset response changes to CodeNotFound "Resource not found" |
| U5_INGEST | internal/service/dataset/ingestion.go | 315 | edit | GetFileLogsByKBID call gets `readableDocuments` arg (hook readableIngestionLogDocuments, CE nil); new, no v1.0.0 behaviour removed |
| U5_INGEST | internal/service/dataset/metadata.go | 20-23 | relocation | UpdateDocumentMetadataConfig dataset Update check moved after the document fetch as `CheckDocumentManage(ctx, documentID, datasetID, OperationUpdate, "")` (tag metadata.go:28) |
| U5_INGEST | internal/service/dataset/metadata.go | 104 | edit | UpdateMetadataConfig check op Update -> Share (tag metadata.go:104). In CE datasetResource Owner and Tenant ops both include Share and Update (permission/database_source.go:1007,1019-1025 at tag) so no CE difference by op list |
| U5_INGEST | internal/service/dataset/update.go | 728 | edit | lockAccessibleDatasetForUpdate check op Update -> Share (tag update.go:739); same CE op lists note |
| U5_INGEST | internal/service/document/document_dataset_update.go | 64 | edit | BatchUpdateDocumentStatus `CheckDocumentAccess(Update)` -> `CheckDocumentWrite(Update,Update)` (tag uses PrepareDocumentWriteCheck at :59) |
| U5_INGEST | internal/service/document/document_dataset_update.go | 168,171-174 | relocation | UpdateDatasetDocument dataset Update check removed from entry; dataset Update now evaluated inside CheckDocumentManage(Update,Update) (tag :190) |
| U5_INGEST | internal/service/document/document_dataset_update.go | 178,186,190 | edit | not-found messages/codes changed ("can't find this document", CodeNotFound ErrResourceNotFound); CheckDocumentAccess -> CheckDocumentManage |
| U5_INGEST | internal/service/document/document_ingest.go | 30,31 | relocation | StopIngestionTasks body (`userID := ...; RequestStopMany`) moved to hook-site stub `stopIngestionTasks` (internal/service/document/stub.go:35 at tag), identical body; StopIngestionTasks calls it (document_ingest.go:74 at tag) |
| U5_INGEST | internal/service/document/document_ingest.go | 71 | relocation | Ingest: dataset Run check on `kb.ID` -> `CheckDocumentWrite(ctx, docID, doc.KbID, OperationRun, "")` (tag document_ingest.go:144) |
| U3_CHAT | internal/service/model_service.go | 724-734 | edit | findProviderByIDOrNameInCurrentTenant: deleted the extra tenant-owner lookup (`GetOwnerByTenantID`; `provider.UserID != owner.UserID` -> NotFound). Now `provider.UserID != userID && !includeTenantOwner` -> NotFound only; with includeTenantOwner any tenant provider is returned. Loosening; behaviour stays in CE. Check gone, not moved (no hook) |
| U3_CHAT | internal/service/model_service.go | 1162-1168 | edit | ShowProviderInstance: credential metadata (`api_key_configured`, `api_key_config`, `credential_status`, `credential_masks`) no longer gated on `access.Source == Owner || access.Allows(Update)`; always returned. Loosening; gate removed, no hook |

DONE d913e2dab

## 7ae00b872

stubs:

| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U5_INGEST | internal/ingestion/service/evaluation_stub.go (`//go:build !ee`) | (e *Ingestor) handleEvaluationTask(common.TaskHandle, *Heartbeat) bool | returns false ("not handled"); handleAndExecute falls through to the existing non-ingestion-task branch (log "is not an ingestion task" + ack) | permissive (no-op; adds a hook point, no v1.0.0 path touched) | n/a. Only call site: ingestion_service.go:584 at tag (commit adds it at ~line 520, between the memory-task branch and the `TaskType != TaskTypeIngestionTask` check). Grep of db1cd5929 internal/ingestion and internal/common finds no evaluation task type, so no v1.0.0 path is guarded |
| U5_INGEST | same | (e *Ingestor) startEvaluationTaskReconciler() | empty body | permissive (no-op) | n/a (ingestion_service.go:301 at tag, in start() between startMemoryTaskReconciler and startDatasetKnowledgeCompile) |

hunks: none. TSV row is `no-v100-file-deletion`; the commit's only other file (ingestion_service.go) adds 5 lines, deletes none.

DONE dc9b63ea7 2205244c4 ef2e601d7 0976cf30e d913e2dab 7ae00b872

# Group C

# hunks_C: R-del hunk read (facts only)

Method: `rtk proxy git show <sha> --format= -U2/-U3 -- <path>` per row, then `git grep` at tag 43ee1ef65 (and db1cd5929 for ParseGroupModelRef). Rows with v100_present=0 (environments.go, pdfium/text.go, pdfium/vector.go, handler.go in b11a9742d? see below, router.go, ingestor_config.go) were not read per the brief (task 2 covers v100_present > 0 only), except where noted.

## 2c15dfcda
Rows of unit OUT (agent/sandbox/local.go, agentic_rag/config.go, extractor/ner.go) and tools/machorename/main.go skipped, as instructed.

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/handler/stub.go | loginChannels() []LoginChannel | returns nil (no external login providers); caller ListLoginChannels turns nil into `[]` (internal/handler/auth.go:72-77 at commit) | restrictive (empty provider list) | At commit 2c15dfcda: internal/handler/auth.go:73 (new endpoint GET /api/v1/auth/login/channels, router.go:178). Guards v1.0.0 path? n: endpoint, type and stub are all new in this commit. At tag 43ee1ef65 `git grep loginChannels\|LoginChannel` finds no `loginChannels(` function, no `LoginChannel` type and no route in internal/handler (only the unrelated user.LoginChannel entity field): a later commit removed the feature again. |

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U4_DEPLOY | internal/common/password.go | 202,204 | edit | `os.ReadFile("conf/private.pem")` -> `confFilePath("private.pem")`; error text adds path. confFilePath internal/common/resources.go:88 at tag: no RAGFLOW_CONF_DIR -> `conf/private.pem` (same as before). |
| U3_CHAT | internal/dao/api_for_conversation.go | 94,95 | edit | Stats(): dateExpr var; MySQL `DATE_FORMAT(...)` kept, `strftime` only for sqlite dialector. |
| U4_DEPLOY | internal/dao/database.go | 392,525 | edit | line 392 `if migrateDB {` -> `if sqlite {migrateSQLiteStore} else if migrateDB {` (MySQL path unchanged); line 525 `InitProviderManager("conf/models")` -> `filepath.Join(utility.ConfDir(), "models")` (ConfDir internal/utility/path.go:76 at tag, last resort returns "conf"). Plus imports. |
| U4_DEPLOY | internal/dao/model_migration.go | 665-686 | edit | locateLLMFactoriesFile (internal/dao/model_migration.go:669 at tag) now `filepath.Join(utility.ConfDir(),"llm_factories.json")`. Deleted candidate list (cwd, 5 ancestors, exe dir) is covered by ConfDir (internal/utility/path.go:96-131: exe dir, ../, ../../, cwd ancestors up to go.mod, last resort "conf"); ConfDir requires a `models/` subdir to accept a candidate. Not a pure relocation: search depth rule differs (go.mod stop vs 5 levels). |
| U3_CHAT | internal/dao/model_provider.go | 56-66 | edit | findModelConfigDir (internal/dao/model_provider.go:56 at tag): 3 relative candidates -> `ConfDir()/models` single candidate; error text changed. Same ConfDir caveat as above. |
| U4_DEPLOY | internal/dao/system_settings_seed.go | 65-74 | edit | findSystemSettingsSeedFile (internal/dao/system_settings_seed.go:65 at tag): 4 relative candidates -> `ConfDir()/system_settings.json`. |
| U3_CHAT | internal/dao/user_tenant.go | 191 | edit | GetMembersByTenantID: MySQL `DATE_FORMAT` expression kept in a variable, strftime only for sqlite. |
| U1_PARSERS | internal/deepdoc/parser/pdf/pdfium/pdfium.go | 10 | edit | `#cgo LDFLAGS: -lm -lpthread -ldl` -> `#cgo linux LDFLAGS: -lm -lpthread -ldl` plus darwin/windows lines; linux flags unchanged. |
| U3_CHAT | internal/entity/models/model.go | 330,331,333,859-875 | edit (+ relocation) | InitProviderManager reads `filepath.Join(utility.ConfDir(),"all_models.json")` instead of `findRepoRoot()/conf/...`; `findRepoRoot` (cwd walk-up to dir holding conf/all_models.json) deleted; replacement ConfDir internal/utility/path.go:76 at tag (cwd walk-up to go.mod at path.go:~120-131, but accepts a dir by `models/` marker not all_models.json). |
| U4_DEPLOY | internal/server/bootstrap/args.go | 27 | edit | ServerArgs field realignment (gofmt) + new fields DataDir/UI/UIReadyFile. |
| U1_PARSERS | internal/tokenizer/tokenizer.go | 118,120-124 | edit (relocation of default) | `GetEnv(RAGFlowDictPath)` else `/usr/share/infinity/resource` -> `common.ResourceDir()`; internal/common/resources.go:46-56 at tag: env first, then exe-relative/`~/.ragflow/resource` candidates (marker `rag/huqie.trie`), else `SystemResourceDir` = `/usr/share/infinity/resource` (resources.go:26). Same default retained as last fallback. |

## c556a5909

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/dao/transaction/stub.go | PickModelFromGroup(ctx, db, groupID, modelType) | returns `nil, errors.New("model group references are not supported")` | restrictive (error) | Tag 43ee1ef65: internal/ingestion/component/dispatch_model.go:259 (in resolveModelConfigByRef, only inside `if groupID, ok := common.ParseGroupModelRef(modelRef); ok`, line 258); internal/agent/component/llm_credentials.go:375 (inside ParseGroupModelRef branch at :97 region). Guards v1.0.0 path? n: `git grep ParseGroupModelRef db1cd5929 -- '*.go'` returns nothing, so group (`gp-`) references did not exist at v1.0.0. Both call sites sit behind the group-ref parse. (Note: signature at agent site passes `allowedTypes`, stub is called with a single entity.ModelType at dispatch_model.go:259; I did not check how llm_credentials.go:375 compiles against the stub signature; INFERRED handled in a later commit.) |

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U4_DEPLOY | internal/dao/migration.go | 93-96,103,104,112-123 | edit | dropModelGroupTables -> dropAbandonedModelGroupTables (internal/dao/migration.go:113,137 at tag). Behaviour change in CE: mapping table still dropped if present; tenant_model_group dropped only when `tenant_model_group_map` table is absent (always true in CE since map table is created by ee) -> same drop as before in CE. |
| U1_PARSERS | internal/ingestion/component/dispatch_model.go | 98,222,223,226 | edit | `resolveModelConfigByID` -> new `resolveModelConfigByRef` (dispatch_model.go:~255-268 at tag): non-`gp-` refs go straight to resolveModelConfigByID (dispatch_model.go:268). Comment lines changed. |
| U1_PARSERS | internal/ingestion/component/extractor.go | 1639-1641 | edit | condition now `isGroupRef \|\| isBareTenantModelID(...)` (extractor.go:1762 at tag) and calls resolveModelConfigByRef; bare-ID path unchanged. |
| U1_PARSERS | internal/ingestion/component/image_ocr.go | 31,32,33,38 | edit | comment + call to resolveModelConfigByRef (non-group -> ByID). |
| U1_PARSERS | internal/ingestion/component/pdf_vision_dispatch.go | 448,1637,1763,1796,1849,3058 | edit | six call sites ByID -> ByRef; non-group path identical. |

## 80f3d4759

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/observability/stub.go | BeginRetrieval(string) func(*error) | returns no-op func | permissive | n/a |
| U4_DEPLOY | internal/server/admin/stub.go | startMetrics(ctx) func() | returns no-op func | permissive | n/a |

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U3_CHAT | internal/service/nlp/retrieval.go | 110,1023 | edit | Retrieval and GetVector signatures get named returns `(result, err)` and a `defer observability.BeginRetrieval(...)(&err)` line (no-op in CE). Body unchanged. Hook is added, nothing deleted behaviourally. |

## 4ba8d801e

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U4_DEPLOY | internal/ingestion/knowledge_compile/stub.go | withKnowledgeCompileLLMProgress(ctx, fn) (ctx, func()) | returns input ctx and no-op func | permissive | n/a |
| U5_INGEST | internal/ingestion/task/stub.go | newKCLLMProgressReporter(); noopKCLLMProgressReporter.begin / .report | no-op reporter (begin returns no-op func; report does nothing) | permissive (skips progress reporting only, which did not exist at v1.0.0: new feature) | n/a |

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U4_DEPLOY | internal/ingestion/knowledge_compile/consumer.go | 1147 | edit | `deduper.DecideBatch(ctx, batched)` -> `DecideBatch(llmCtx, batched)`, llmCtx from the no-op hook (== ctx in CE); DecideBatch still called. Hook is pass-through, so not a replacement of the call. |
| U5_INGEST | internal/ingestion/task/knowledge_compiler_wiring.go | 605,620-622,688 | edit | struct literal/struct field additions (`llmProgress`); `chatModel.ChatWithMessages` still called, wrapped in closure that calls `llmProgress.begin(ctx)()` (no-op in CE). |

## b11a9742d

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites |
|---|---|---|---|---|---|
| U5_INGEST | internal/ingestion/ingestor/stub.go | SetupEERouter(engine, svc *Service) | signature gains svc param; still returns engine unchanged | permissive | n/a |
| U5_INGEST | internal/ingestion/service/stub.go | shouldRetireWorker, retireIdleWorker | return false (never retire a worker) | permissive (no scaling-down; fixed pool) | n/a |
| U5_INGEST | internal/ingestion/service/stub.go | onWorkerExit, startWorkerScaling, StopScalingReconciler | no-ops | permissive (no dynamic worker scaling/self-heal loop; pool stays at startup size, startWorkerPool internal/ingestion/service/ingestion_service.go:772-780 at tag loops to maxConcurrency) | n/a |

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U5_INGEST | internal/ingestion/service/ingestion_service.go | 223 | edit | `workerQueue: make(chan *worker, maxConcurrency)` -> `make(chan *worker, common.MaxIngestorWorkers)` (ingestion_service.go:221 at tag; MaxIngestorWorkers=256, internal/common/constants.go:139): only channel buffer capacity grows; number of started workers still maxConcurrency (ingestion_service.go:774). |
| U4_DEPLOY | internal/server/ingestor/server.go (moved to internal/ingestion/ingestor/server.go at tag) | 189,213,215,216,223,224 | edit / relocation | line 189 `return err` -> `fmt.Errorf("resolve ingestor endpoint: %w", err)` (edit). 213-216 `defer hb.Wait(); defer hb.Stop()` -> one deferred func calling hb.Stop() then hb.Wait() (server.go:216-217 at tag; order of execution unchanged: Stop then Wait). 223-224 `shutdownCtx 30s` + `srv.Shutdown(...)`/`srv.Close()` fallback + `ingestor.Stop(shutdownCtx)` + "shutdown complete" log -> relocated to `shutdownIngestor` (internal/ingestion/ingestor/server.go:64-86 at tag, called from a defer at :179): HTTP Shutdown now 5s (was 30s), Shutdown error only logged (was returned after srv.Close()), listener closed, then StopScalingReconciler (no-op CE), then ingestor.Stop 30s. Removed outright: `srv.Close()` fallback after a failed Shutdown, returned "shutdown admin server" error, and the "Ingestor %s shutdown complete" log (replaced by "initiating shutdown", server.go:242 at tag). Shutdown now runs on every return path of Run (defer), not only the normal path. |
| U5_INGEST | handler.go, router.go, config/ingestor_config.go | v100_present=0 | not read in detail (no v1.0.0 lines deleted); diff seen incidentally: comments, `HandleMethodNotAllowed = true`, port parse via cast.ToIntE (returns error on bad port) | | |

DONE 2c15dfcda c556a5909 80f3d4759 4ba8d801e b11a9742d

# Group D

# hunks_D

Method: `rtk proxy git show <sha> -- <path>`; call sites by `rtk proxy git grep -n '<name>' 43ee1ef65 -- '*.go'` (uncapped). Class rule used: a stub that records/stores nothing for a feature the commit introduces is `permissive` (no-op); `restrictive` only where CE returns an error/false/empty on a path.

## 4572889e8
Scope: U5_INGEST and OUT non-stub rows skipped (U5 already settled; OUT out of scope). Covered: all STUB rows (incl. engine/stub.go, U5_INGEST-labelled STUB-A) and U4_DEPLOY non-stub rows.

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites (tag) |
|---|---|---|---|---|---|
| U4 | common/task_default_community.go | DefaultTier | comment-only change (task_primary_ee.go -> task_default_ee.go) | permissive | - |
| U4 | dao/stub.go | restoredParseMarkerExists | const "1 = 0" (SQL false) | permissive (new predicate; only reads restored_version rows) | used dao/document.go:195; n (restored_version is new in this commit) |
| U4 | dao/stub.go | requireDatasetVersionColumnEE | nil | permissive | no call at tag besides def stub.go:48 (grep) |
| U4 | dao/stub.go | chunkVersionDataModelsEE, chunkVersionRuntimeModelsEE, datasetVersionDataModelsEE, datasetVersionRuntimeModelsEE | return nil (no history tables) | permissive | - |
| U5 | engine/stub.go | registerChunkHistory, registerMetadataHistory | no-op | permissive | engine/global.go:53-54 |
| U4 | service/chunk/stub.go | recordChunkVersionEE | no-op | permissive | - |
| U4 | service/chunk/stub.go | chunkHistoryVersion | returns 0,nil (callers skip rows) | permissive | chunk.go:1626,1743 (+ commit + lines: SwitchChunks, RemoveChunks, AddChunk); all guard NEW history code |
| U4 | service/chunk/stub.go | chunkEditMovesDataset (true), chunkSwitchMoves (false) | constants | permissive | chunk.go:1618, 1294 (guard new history) |
| U4 | service/chunk/stub.go | beginChunkEditEE | nil,0,nil if expected==nil; else error CodeArgumentError "`expected_version` requires the enterprise edition..." | restrictive | chunk.go:1597 (only caller). Guards NEW `expected_version` request field: no ExpectedVersion in chunk code at db1cd5929 (git grep of internal/ hits only harness/graph/checkpoint). Guards v1.0.0 path? n |
| U4 | service/chunk/stub.go | chunkEmbeddingForEditEE | returns nil,nil ("does not re-embed edited chunks") | restrictive-by-skip (skips embedding) | NO caller at tag 43ee1ef65 (git grep of the name at tag: no hit at all; removed after this commit). Guards v1.0.0 path? n (v1.0.0 UpdateChunk never embedded: deleted block only tokenized, see commit chunk.go diff) |
| U4 | service/chunk/stub.go | annotateChunkVersionsEE | no-op | permissive | chunk.go:1203 |
| U4 | service/chunkversion/stub.go | AppendParseBaseline, AppendEmptyParseBaseline, AppendAddBaseline, AppendTombstones, AppendDocumentTombstones, PurgeDocumentHistoryEE | record/purge nothing | permissive | - |
| U4 | service/chunkversion/stub.go | HasEmptyParseMarker | false,nil | permissive (affects only restored docs) | chunk.go:1162, document_list.go:403; both guarded by `RestoredVersion != nil` (new) n |
| U4 | service/chunkversion/stub.go | OpenChunkIDs, StatesAt, HasAnyHistory | nil/false | permissive (empty result, no v1.0.0 producer) | OpenChunkIDs: ingestion/service/doc_state.go:186 (path new in this commit; doc_state.go is a U5 row) |
| U4 | service/dataset/stub.go | deleteDatasetChunkRuntimeTxEE, deleteDatasetMetadataStatesEE, seedDatasetBaselineVersionTxEE, recordDatasetConfigVersionTxEE (0,nil), datasetConfigBindingsEE (nil,nil), deleteDatasetVersionsTxEE | no-op/zero | permissive | - |
| U4 | service/dataset/stub.go | (removed) datasetTestExtraModels, datasetTestMembershipRole, grantDatasetTestResource, enableDatasetTestModelAccess | test helpers moved to service/dataset/stub_test.go:24,32,36,41 at tag | relocation (tests only) | - |
| U4 | service/datasetversion/stub.go | WithStateSink, WithStateWritesSuppressed, WithActor | ctx pass-through | permissive | - |
| U4 | service/datasetversion/stub.go | FlushStates, PendingStates(0), Snapshot(nil), RecordContentVersion*, RecordVersionWithChangesAtVersion (0,nil) | record nothing | permissive | - |
| U4 | service/datasetversion/stub.go | ReserveVersion | returns 0,nil ("no history to write") | permissive | pipeline_executor.go:214, doc_state.go:196, document_crud.go:230,322,435 (all new/changed code of this commit) |
| U4 | service/document/stub.go | RestoreRemovedDocumentEE | returns false,nil (removed doc cannot come back) | restrictive (refuses restore) | no call at tag besides def stub.go:67 (grep); feature is new; n |
| U4 | service/document/stub.go | keepFileBlobForDocumentRestore | false (blob not kept) | permissive (= v1.0.0 delete behaviour) | document_crud.go:717 `!keepFileBlobForDocumentRestore()` -> blob deleted as before |
| U4 | service/document/stub.go | recordDocumentRemovalEE, recordDocumentMetadataState, recordDocumentMetadataEditEE, recordDocumentVersionMetadata, parkDocumentMetadataState, recordDocumentParserSettingStates, recordDocumentVersionSettings(+Tx), parkDocumentParserSettingStates, RecordReplayed*/RecordDocumentStatusChangesEE | nil/no-op | permissive | recordDocumentRemovalEE document_crud.go:371 |
| U4 | service/document/stub.go | RestoreDocumentMetadataAtEE, RestoreParserSettingsAtEE, RestoreDocumentStatusAtEE | return nil,nil (restore nothing) | restrictive-by-empty, new restore feature | no v1.0.0 producer; n |

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U4 | engine/nats/stream_migrate.go | 29-32 | edit | doc-comment rewrite only; stream-subject migration logic added (equalSubjects), v1.0.0 behaviour kept |
| U4 | entity/dataset.go | 105-118 (13 of 14) | edit | gofmt realignment of Knowledgebase fields; added `Version int64` field |
| U4 | entity/document.go | 19 | edit | `import "time"` -> import block adding `ragflow/internal/common` |

DONE 4572889e8

## 72ea8b06d
Scope: OUT non-stub rows (knowledge_compile/wiki_contribution.go, wiki_dirty.go, writer.go) and the U3_CHAT non-stub row (service/nav_merge_llm.go) skipped. Rows with v100_present=0 need no hunk read (handler/dataset_artifact_wiki_version.go, server/api/server.go, chunkversion/snapshot.go, datasetversion/kind.go, document/document_crud.go): their deleted lines are all post-v1.0.0; one-line glance showed import/package retype, comment rewrites, and document_crud swapping `RecordContentVersionChangesOwnTx` for `ReserveVersion`+`recordDeleteVersion` (both CE no-ops).

### stubs
| unit | stub file | name | CE behaviour | class | restrictive call sites (tag) |
|---|---|---|---|---|---|
| U4 | ingestion/knowledge_compile/stub.go | RecordWikiActiveVersions | nil (no-op) | permissive | ingestion/task/pipeline_executor.go:539 |
| U4 | ingestion/knowledge_compile/stub.go | ReplayWikiActiveStates | returns nil,nil (no pointer) | permissive (restore-only, new; no non-test caller at tag besides def stub.go:47) | none |
| U4 | ingestion/knowledge_compile/stub.go | WriteWikiMapActiveStates | nil (no-op) | permissive | none non-test at tag besides def stub.go:52 |
| U5 | ingestion/task/stub.go | recordWikiActiveVersion | no-op | permissive | ingestion/task/knowledge_compiler_wiring.go:630 |
| U4 | service/chunk/stub.go | beginChunkAddEE | nil,0,nil (no tx) | permissive | chunk.go:2120; insert at chunk.go:2125 still runs |
| U4 | service/chunk/stub.go | beginChunkSwitchEE | nil,0,nil (no tx) | permissive | chunk.go:1315; UpdateChunks loop still runs |
| U4 | service/chunkversion/stub.go | AppendWikiStagingVersions, AppendDatasetArtifactVersions (nil), AppendDatasetArtifactRemovals | record nothing | permissive | wiring.go:150,163,1415; pipeline_executor.go:888 (new code) |
| U5 | service/datasetartifact/stub.go (new) | additionalDatasetStructureKinds | nil map | permissive (identical to the `var` removed from service/stub.go, package moved) | structure_graph.go:717 (map lookup returns "" as before) |
| U4 | service/datasetversion/stub.go | WithSourceVersion | ctx pass-through | permissive | wiring.go:203 |
| U4 | service/document/stub.go | recordDeleteVersion | nil (no-op) | permissive | document_crud.go:239,349,464 (replaced a `RecordContentVersionChangesOwnTx` which was itself a CE no-op stub at 4572889e8) |
| U4 | service/stub.go | (removed) `var additionalDatasetStructureKinds` | moved to datasetartifact/stub.go | relocation | see above |
No `restrictive` stub in this commit.

### hunks
| unit | file | parent lines | disposition | evidence |
|---|---|---|---|---|
| U4 | entity/wiki_document_dirty.go | 29-32 | edit | gofmt realignment of 4 fields; added SourceVersion and Actor columns |
| U5 | handler/dataset_artifact.go | 562,570,781,792 | edit | retype `service.X` -> `datasetartifact.X` (DatasetStructureGraphInput, ErrInvalidStructureKind, DocumentStructureGraphInput/Response); behaviour unchanged |
| U5 | ingestion/task/knowledge_compiler_wiring.go | 355,356,357 (3 of 4) | edit | `SelectFields` for existing-row Search widened (adds content_with_weight, title_kwd, ... source_doc_ids) and gofmt; Search still runs (wiring.go replaceLockedDirtyWikiProducts) |
| U5 | service/chunk/chunk.go | 110 | edit | markWikiDirtyFunc gains `sourceVersion int64` (chunk.go:110) |
| U5 | service/chunk/chunk.go | 1320 | edit | SwitchChunks: `s.markWikiDirty(...)` gains historyVersion arg (chunk.go:1346); the toggle UpdateChunks loop is kept |
| U5 | service/chunk/chunk.go | 1574 | edit | UpdateChunk markWikiDirty gains editVersion (chunk.go:1635) |
| U5 | service/chunk/chunk.go | 1699 | edit | RemoveChunks markWikiDirty gains historyVersion (chunk.go:1760) |
| U5 | service/chunk/chunk.go | 2054,2055 | relocation (same function) | AddChunk `insertChunksForBackground(...)` + insert-chunk error return now after `beginChunkAddEE`: chunk.go:2125 (insert kept in CE; beginChunkAddEE no-op) |
| U5 | service/chunk/chunk.go | 2074 | edit | AddChunk markWikiDirty gains historyVersion (chunk.go:2142) |
| U5 | service/chunk/chunk.go | 2097,2099,2104 | edit | `markWikiDirty` method signature + `markWikiDirtyFunc`/`MarkWikiDocumentDirty` calls gain sourceVersion (chunk.go:2165-2172) |
| U5 | service/dataset_artifact_service.go -> datasetartifact/service.go (R) | 14 | relocation | `package service` -> `package datasetartifact`; file now internal/service/datasetartifact/service.go |
| U5 | same | 456 | edit | UpdateWikiPage `docEngine := engine.Get()` -> `s.compiledSearchEngine()` (service.go:509), which falls back to engine.Get() at service.go:125 |
| U5 | service/dataset_structure_graph.go -> datasetartifact/structure_graph.go (R) | 8 | relocation | `package service` -> `package datasetartifact`; same file renamed |
| U5 | service/document/wiki_refresh.go | 192 | edit | `MarkWikiDocumentDirty(..., nil)` gains trailing `0` sourceVersion (wiki_refresh.go:192) |

No hook-replaced or removed hunks among the v1.0.0 deleted lines in the covered rows.

DONE 4572889e8 72ea8b06d
