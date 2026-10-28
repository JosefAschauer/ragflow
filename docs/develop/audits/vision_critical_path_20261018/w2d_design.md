# W2d design: the Go seam for fork chats (answer pool, fork branch, stream loop, stream-path save)

Repository `/home/jo/rf/ragflow_go`, branch `spike/go-qdrant-rc1`, HEAD `0fda1738e`, 2026-10-23. Brief:
`brief_w2d_design.md`. Governing: `w0_design_v3.md` (v3.3) §4-§6, §2.4; `plan_v2.md` W2d/W3/W4; `vision_sidecar/ANSWER.md`
(implemented contract, W2b); `w2c_audit.md` §5, §7; `review_w2c_impl_r1.md` N2; `w2b_design.md` §12. Where plan_v2 and
W0 v3 differ, W0 v3 governs; where W0 v3 and ANSWER.md differ, the implemented contract governs and the difference is
recorded (§0.2). Claims not verified in this session are marked [I]. Code was read in this session (CodeGraph CLI,
Serena, grep); every anchor is `file:line` at HEAD.

Route after this document: codex-code-reviewer `TIER: complex` → implement in a worktree (`codegraph init` first) →
implementation review (cap 2).

## 0. Hard facts (verified 2026-10-23 in this session)

### 0.1 Go code the seam touches

- `ChatSessionHandler.ChatCompletions` (`internal/handler/chat_session.go:158-296`): `ShouldBindJSON` into
  `map[string]interface{}` (:166), `ResolveStoreHistoryMessages` (:170), re-marshal into `ChatCompletionsRequest`
  (:175-183), `genConfig` (:197-227), deletes the known keys from the map (:230-240), `kwargs` = the remainder. Stream:
  `clearResponseWriteDeadline` (:248), SSE headers, goroutine calling the service, `c.Stream` over `streamChan` (:263).
  Non-stream: `clearResponseWriteDeadline` (:283), `CodedError` → `ErrorWithCode`, else HTTP 500. Only one route serves
  it: `router.go:344` `chat.POST("/completions")`. The `/chats/:chat_id/completions` alias W0 §4.1 names is W6 f3 and
  **does not exist yet**.
- `ChatSessionService.ChatCompletions` (`internal/service/chat_session.go:1149-1490`, positional signature :1149-1157):
  `fail` (:1160-1169) routes `dao.ErrForkChat` to `sendSSECodedError` (:1162-1163); normalize (:1192-1199); dialog read
  (:1211) and session checks (:1216-1225); `createSessionForCompletion` (:1226, writes a session row, `:1600-1628`);
  `appendSessionMessage` (:1238, memory only); the question write `UpdateByID(history_update)` (:1295-1298);
  `pipeline.AsyncChat` (:1300); the stream loop (:1305-1470) with `updateSessionMessages` at :1323 and the end frame at
  :1469; the non-stream path (:1472-1490) with `updateSessionMessages` at :1479. Both writes are guarded by
  `ctx.Err() == nil` (:1322, :1478).
- `updateSessionMessages` (:1985-2012): does nothing unless `messages[-1].role == "assistant"`; writes
  `ConversationHistoryUpdate{Message: messages[-1], QuestionID: message["id"], Reference: reference[-1], AppendReference: true}`
  through `ChatSessionDAO.UpdateByID` (`dao/chat_session.go:97-132`, one transaction, `updateConversationHistory`), which
  `json.Marshal`s the message map (`dao/conversation_history.go:155`) — a `json.Number` round-trips unchanged.
- `buildSessionPayload` (:1018-1050) rewrites every stored reference's `chunks` through `formatReferenceChunks` (:1031);
  callers `GetSession` :151, `CreateSession` :181, `UpdateSession` :429, `DeleteSessionMessage` :501,
  `UpdateMessageFeedback` :577, test :1377. Reload pass-through is W3/S4: this design only names the interface (§4.5).
- `ChatPipelineService` (`internal/service/chat_pipeline.go:59-78`): `forkGuard dao.ForkGuard` field (:64), wired
  `dao.NewForkGuard(dao.ErrForkChat)` (:73), `SetForkGuard` (:78); `AsyncChat` (:215) runs the guard at :257-270 after
  the entry checks and before the agentic branch and every model call.
- `dao.ErrForkChat` (`internal/dao/fork_profile.go:383-385`), `AnyForkProfile` (:367-374), `ForkGuard`/`NewForkGuard`
  (:390-412).
- Other chat entries: `BotService.ChatbotCompletion` (`internal/service/bot_completion.go:296`; permission :306, dialog
  :310, **session `Create` :353**, **`persistChatbotQuestion` :432**, `AsyncChat` :435, `persistChatbotTurn` :515);
  `OpenAIChatService.OpenAIChatCompletions` (`internal/service/openai_chat.go:142`; no DAO write before `AsyncChat`
  :344, checked by grep over :142-344); `ChatChannelService.HandleIncomingMessage` (`internal/service/chat_channel.go:238`;
  dialog :254, **`GetOrCreateForChannel` :262** → `Create` at `chat_session.go:1649`, `ChatCompletions` :267 with
  `kwargs {"quote": false}`, non-stream).
- Worker pool (`internal/forkquery/worker`): `Pool.Call` (`pool.go:254-325`): admission (:259-264), request-id head
  (:266-269), start-up budget (:270-275), lease loop (:276-324), `process.call` (:306), result-frame check (:307-320).
  `process.call` (`process.go:216-263`): watchdog goroutine (ctx → `ErrDeadline`, RSS every interval → `ErrMemory`),
  `exchange` (:282-297: one `writeFrame`, one `readFrame(MaxResultFrame)`), post-answer RSS check (:256-260).
  `alive()` (:206) flips only in `reap` (:124-149) or `kill` (:184). `Config.CheckAnswer` (:107-109) checks one result
  frame. `Start` (:71-89) is the query contract; `Contract` (:56-60) is what differs per kind. `Ready` (:34-42) has no
  `masked` field; `json.Unmarshal` ignores unknown keys. Frame bounds `frame.go:11-14`: request 16 MiB, result 64 MiB.
  Stub worker: `pool_test.go` `TestMain`/`fakeWorker` (:24-125), `FAKE_PROTOCOL`/`FAKE_NAME` select the kind (:61-66),
  the retrieve `question` selects the behaviour (:82-121).
- Startup: `startForkRetrieval` (`internal/server/api/fork_retrieval.go:47-150`) builds registry (:77), gateway (:78),
  loopback server (:84-93), query pool (:109-131), shell (:137-141); `startForkAdmission`/`startForkValidate`
  (`fork_admission.go:30, :121`). `server.go:200-220` calls the three; services are built earlier
  (`chatSessionService := service.NewChatSessionService()` :119). `build.sh:798` compiles `cmd/ragflow_server.go
  cmd/deepdoc_server_ee.go` only; no `cmd/fork_*.go` exists (L30 text :1583-1586 says so).
- Config (`internal/server/config/fork_sidecar_config.go`): `ForkQueryConfig` (:62-78) with `Endpoints`,
  `parseForkQuery` (:313-361), `parseForkPool` (:272-305, admit/validate: no endpoints), `configEndpoints` (:393-417,
  `host:port`, lowercase host, ≤ 15). `MySQLConfig` (`database_config.go:31-40`): `DatabaseName, User, Host, Port,
  MaxConnections`; the lab conf has `max_connections: 50` (`/home/jo/rf/config_go/service_conf.go-lab.yaml:25`).
- Route pieces the answer path reuses: `route.DBStore.KnowledgebasesByIDs` (`route/store.go:132`; row type :17-31 with
  `Profile bool` and the fork profile's `ParserConfig`, L18); the parser_config parse (`route.go:347-362`,
  `loadsColumn` → `pyvalue.Dict`, `RefuseProfile` on a row without profile); the `FrameKB` build with `encodePy`
  (`route.go:600-632`, inside the private `Shell.retrieve`); `Register` (:633-637); `Vision` = `enable_vision_rag`
  truthy (`vision.go:47-55`), `VisualGraph` = `visual_graph_enabled` truthy on a vision run (`route.go:609`);
  `Shell.Deadline` (:116-122); result handling incl. `Delegations.Refused(token)` precedence (:650) and the pool error
  map (:655-667); `labError` texts `"lab refused <code>: <reason>"` (`answers.go:140-158`).
- Registry (`internal/forkquery/registry.go`): `Delegation` (:35-61; `Documents` nil = unrestricted), `Register`
  (:142-161), `build` (:163-249; doc-meta collections for every tenant :222-224), `lookup`/`Refused`/`Release`
  (:251-299). Scroll chains (`gateway.go:385-470`, `restartChain` :510-519, `useOffset` :523-535, `settleChain`
  :540-553), keyed per delegation (`delegation.chains` :117-121). Document-restriction sites: `shapes.go:299-307`
  (filter `doc_id` values), `:355-357` (figure names), `:932-937` (`checkPoints`), `gateway.go:368-384`
  (`serveNeighbours` filter). The gateway reads the token from `X-Lab-Token` (`gateway.go:22`); the worker's transport
  sets it from `current().token` (`canonical_query.py:412-419`).

### 0.2 The worker contract as implemented (W2b), where it differs from W0 v3

- `ANSWER_FIELDS` (`canonical_answer.py:52-53`) = `type, request_id, token, chat_id, session_id, message_id,
  tenant_ids, kbs, conversation, request`. **No `documents` key** (ANSWER.md:69-70); W0 §3.2/§4.3 step 3 still derive
  one. The implemented contract governs: Go sends none, and the document scope is only what Go registers (§3.1).
- `START_FIELDS` (:51) = `type, gateway_url, allow, settings, database`; `DATABASE_FIELDS` (:34) = `host, port, name,
  user, max_connections` (1-64, ANSWER.md:40-41). `read_answer_start` :75, `read_database` :61.
- `run_turn` (:476-612) refuses `pass_all_history`, `no_store_history`, `chat_model_override` itself before its first
  await (:496-510), as `boundary` frames; stream events are `out(format_answer(ans))` → `emit(payload["data"])`
  (:552-554); legacy stream :557-585; non-stream = first `rag_agent` yield (:605-609). `persist_of` (:469-473) =
  `{"message": conv.message[-1], "reference": conv.reference[-1]}` or `None`; `structure_answer`
  (`conversation_service.py:188-234`) sets `id = message_id` on the assistant message (:214, :217, :222).
- Frames are compact JSON (`canonical_query.encode_frame` :113-115, `separators=(",", ":")`); `seq` counts written
  frames (`Frames` :721-760); every terminal frame carries `retire` (ANSWER.md:121-142); `retire: true` is followed by
  `os._exit(0)` after the frame (:369-376).
- The endpoint check is worker-side: `model_endpoint` (:165-178, `https` for `HTTPS_MODEL_TYPES`),
  `install_endpoint_check` (:192-203) on every model construction (W0 §2.3 step 8, pin P5). **Go resolves no answer
  model** (W0 §1, §11: v2 §4.4 dropped), so plan_v2's "answer-path endpoint parse with `https` for the chat model"
  has no Go work left; `route.modelEndpoint` (`route.go:748-796`, `http` only) is not on the answer path.
- `vision_sidecar/test_answer_stub.py` tests `harness/answer_stub.py`, the W2a step-0 HTTP **chat-model** stub
  (classification per prompt template). It is not a stub worker; the frame-protocol stub is `pool_test.go`'s.

### 0.3 Lab facts for sizing and deployment

- Answer worker: loader start-up 23.7 s (`w2a/step0_findings.md:9`); peak RSS 2,093-2,280 MiB over 7 TCM turns
  (`w2a/paid/step1_findings.md:128-129`), 2,093 MiB in the RC-25 control run (`w2a/paid/rc25_control_results.md:19`).
- Turn time: 309-724 s per TCM turn before RC-25, one 813 s turn (`step1_findings.md:128`, `rc25_control_results.md`
  table); 200-295 s after RC-25 (same table). Production's slowest logged TCM turn: 390 s (`step1_findings.md:65`,
  read-only). W2a's per-turn cap: 900 s (D17, `decisions.md`).
- Existing api pools: query 3072 + admit 2240 + validate 128 MiB caps (`service_conf.go-lab.yaml:80-104`) under the
  api `mem_limit` 12 g (W0 §0.6).
- Secrets: `/home/jo/rf/config_go/secrets/answer-db-password` exists (32 B); the api compose mounts only
  `chat-model-api-key` and `rerank-model-api-key` (`docker/compose.go-app.yml:97-98`). The MySQL user `golab_answer`
  (SELECT only) exists (ledger `go_migration_execution.md:212`; `vision_sidecar/README.md:186-190`). Symbol maps are
  mounted and named in `fork_sidecar.env` (D13, `compose.go-app.yml:99-101`).
- Lab conf `fork_sidecar` (`service_conf.go-lab.yaml:69-104`): `python /lab-python/bin/python`, `dir /sidecar`,
  `chat_model: stub`, `chat_stub_url http://chat-stub:18090/v1`, query `endpoints ["model-egress:18080",
  "jina-reranker-m0:8000"]`.
- `vision_sidecar/` is bind-mounted live; **W2d needs no sidecar change** (every frame shape it sends and reads is
  the implemented `fork-answer.v1`).

## 1. Impact checked

CodeGraph CLI (`codegraph callers`) in this session for every symbol W2d changes or adds a caller to; Serena
`find_referencing_symbols` for the method value `forkGuard` and for `Pool.Call` (pool consumers).

| Symbol | Callers found | W2d change |
|---|---|---|
| `ChatSessionService.ChatCompletions` (`chat_session.go:1149`) | `handler/chat_session.go:158` (×2 calls, stream and non-stream), `chat_channel.go:238`, tests `chat_session_test.go:976, 1103, 1161, 1285` (7 calls), `chat_fork_test.go` (3 calls). `internal/cli/cli_http.go:461` is the CLI client's own `ChatCompletions`, unrelated | gains the typed parameter `forkBody json.RawMessage` (§4.2); every call site changes (handler non-nil, channel and tests nil) |
| `ChatSessionHandler.ChatCompletions` (`handler/chat_session.go:158`) | `router.go:344` (via `Setup` :149), `handler/chat_session_test.go:78` | reads the body once (`c.GetRawData`), decodes the map from those bytes, passes them on (§4.2) |
| `ChatPipelineService.AsyncChat` (`chat_pipeline.go:215`) | `openai_chat.go:344`, `bot_completion.go:435`, `chat_session.go:58` (the `chatPipelineRunner` adapter), tests `chat_pipeline_test.go:84, 101, 1683`, `chat_fork_test.go:38, 60` | unchanged; its guard stays as the backstop (W0 §4.1); `ErrForkChat`'s text changes (§2) |
| `ChatPipelineService.forkGuard` (Serena) | `NewChatPipelineService` :72, `SetForkGuard` :77, `AsyncChat` :258/:267, four tests in `chat_fork_test.go` (:39, :66, :153, :171) | unchanged |
| `dao.ErrForkChat` (`fork_profile.go:385`) | `chat_pipeline.go:73`, `chat_session.go:1162-1163`, `chat_fork_test.go` (16 lines) | text updated (§2); the `fail` branch at :1162 stays for the served=false refusal |
| `dao.NewForkGuard` / `AnyForkProfile` | 8 constructors (`chat_pipeline.go:68`, `dataset/service.go:39`, `chunk/chunk.go:122`, `nlp/retrieval.go:50`, `dify_retrieval_handler.go:149`, `retrieval_nlp.go:158`, `dataset_navigation.go:96`, test) / `NewForkGuard`, `document_crud.go:423` | unchanged; the fork branch's predicate reads `route.Knowledgebase.Profile` per row instead (mixed-set detection needs per-kb truth, `AnyForkProfile` is a count) |
| `ChatSessionService.updateSessionMessages` (:1985) | `ChatCompletions` only (:1323, :1479) | unchanged; the fork branch calls it once with `persist` (§4.4) |
| `ChatSessionService.sendSSECodedError` (:1738) | `ChatCompletions` :1163 | unchanged (its bare send stays upstream-only); the fork path reuses its envelope shape and sends through `sendOrCancel` (:1171-1178, r2 N2) |
| `ChatSessionService.buildSessionPayload` (:1018) | `GetSession` :151, `CreateSession` :181, `UpdateSession` :429, `DeleteSessionMessage` :501, `UpdateMessageFeedback` :577, test :1377 | **not changed by W2d** (W3/S4); §4.5 names the interface |
| `BotService.ChatbotCompletion` (`bot_completion.go:296`) | `handler/bot.go:50` (route `router.go:230`), `chat_fork_test.go:150`; handler stub `bot_test.go:78` | refusal moved before `Create` :353 (§4.3) |
| `OpenAIChatService.OpenAIChatCompletions` (`openai_chat.go:142`) | `handler/openai_chat.go:46` (route `router.go:350`), `chat_fork_test.go:166` | unchanged: it writes nothing before `AsyncChat` :344, whose guard refuses |
| `ChatChannelService.HandleIncomingMessage` (`chat_channel.go:238`) | `channels/bootstrap.go:252` (`startChannel`) | refusal between the dialog read :254 and `GetOrCreateForChannel` :262 (§4.3) |
| `worker.Pool.Call` (`pool.go:254`; Serena + CodeGraph agree) | `route/frame.go:40` (`PoolWorker.Retrieve`), `visioncanonical/admit.go:126` (`CallAdmit`), `forksettings/validate/validate.go:231` (`Validate`), tests `pool_test.go:176`, `validate_test.go:211`; fakes `admit_test.go:335`, `visioncanonical/admit_test.go:143` | unchanged; `Pool.Stream` is additive (§4.1). The lease loop :276-305 is shared through a private helper; `Call`'s observable behaviour is pinned by the existing `pool_test.go` cells (S24) |
| `process.call` / `process.exchange` (`process.go:216, :282`) | `Pool.Call` / `call` only | unchanged; `process.stream` is additive and shares the watchdog through a private helper |
| `worker.Config` (`pool.go:91-116`) | `fork_retrieval.go:109`, `fork_admission.go:70, :141`, `visioncanonical.NewAdmitPool`, `validate.NewPool`, tests | gains `CheckTerminal func([]byte) error` (optional; the answer pool's strict terminal decode); `CheckAnswer` unchanged |
| `worker.Ready` (`process.go:34`) | `spawn` :103-108, `Pool.slot` log :201 | gains `Masked json.RawMessage` (optional); logged at ready when non-empty |
| `forkquery.Registry.Register` (`registry.go:142`) | `route/frame.go:70` (interface) ← `route.go:633` | second caller: the fork branch (§4.3); `build` unchanged (doc-meta names already per tenant :222) |
| `startForkRetrieval` (`fork_retrieval.go:47`) | `server.go:200` | returns the gateway port and registry for `startForkAnswer` (§4.1); `startForkAnswer` is a new sibling called at `server.go:~221` after `startForkValidate` |
| `config.ForkSidecarConfig` (`fork_sidecar_config.go:17`) | `parseForkSidecarConfig` :167-215, `GetForkSidecarConfig` :420, the three `startFork*`, `ingestion/forkrun` (ChatModel) | gains `Answer ForkAnswerConfig` (§4.1) |
| `route.Shell.retrieve`'s kb-row/frame build (`route.go:600-632`) | `Shell.serve` only | the `FrameKB` build and the vision/visual-graph flags move into exported helpers `route.FrameKBs(rows, configs)` and `route.DelegationFlags(rows, configs)` that `retrieve` calls (behaviour pinned by the Q1 goldens, `golden_test.go`) |

Writers reached by the new guards and refusals (every one is in scope, §2.3): the three chat-session writers
(`createSessionForCompletion` :1626 `Create`, the question `UpdateByID` :1297, `updateSessionMessages` :2008), the
chatbot's `api4ConversationDAO.Create` :353, `persistChatbotQuestion` :432 and `persistChatbotTurn` :515, the channel
session `Create` (`chat_session.go:1649`). No fork writer is on the path (W0 §0.4; the SELECT-only grant).

Python symbols (read, not changed): `dialog_service.async_chat` S27 callers `:1289` (meta filter loader) and `:1448`
(`_detect_symbol_domains`), `rag_agent :5034`; `doc_metadata_service.get_flatted_meta_by_kbs :905-997`;
`metadata_utils.apply_meta_data_filter :191-277` (`_get_metas` :233-238).

## 2. Enumeration: every `ErrForkChat` test and every writer a guard reaches

### 2.1 Tests (all six live in `internal/service/chat_fork_test.go`; no other test references `ErrForkChat`)

| # | Test (line) | Today | Fate in W2d |
|---|---|---|---|
| 1 | `TestAsyncChatRefusesForkProfileChats` (:37) | `AsyncChat` guard refuses before any model, code 102; a pipeline without a guard errors | **stays** a refusal test: `AsyncChat`'s guard is the backstop for the OpenAI route and any future caller (W0 §4.1). Only the asserted text moves with `ErrForkChat`'s new text (§2.2) |
| 2 | `TestAgenticChatIsRefusedBeforeTheAgent` (:59) | guard before the agentic branch | **stays** (backstop) |
| 3 | `TestChatCompletionsStreamRefusesForkChatByName` (:88) | `fakePipeline{err: ErrForkChat}`; one coded SSE frame, no `**ERROR**` | **splits**: (a) refusal test moved to the predicate: fork datasets with `forkBody == nil` (the channel shape) → one coded frame, and **no session `Create` and no question write** (today the question is written at :1295 before the pipeline refuses); (b) fork-branch stream test through a fake `Answerer` (events forwarded, end frame, one `persist` write) |
| 4 | `TestChatCompletionsNonStreamRefusesForkChatByName` (:114) | coded error | **splits** as #3: (a) predicate refusal with no write; (b) fork-branch non-stream test (`final.data` returned, `persist` written) |
| 5 | `TestChatbotCompletionRefusesForkChatByName` (:149) | refusal "before any frame"; today the guard fires inside `AsyncChat` :435, **after** `Create` :353 and `persistChatbotQuestion` :432 | **stays** a refusal test at its caller, strengthened: asserts no `api4_conversation` row and no message row (the test already runs on a real sqlite `forkChatDB`, :126-147) |
| 6 | `TestOpenAIChatCompletionsRefusesForkChatByName` (:165) | HTTP 200 code 102 JSON in both modes | **stays** unchanged except the text: the OpenAI route keeps the `AsyncChat` guard (writes nothing first) |

New refusal pin without a predecessor: `HandleIncomingMessage` over fork datasets → `ErrForkChat` before
`GetOrCreateForChannel`, no channel session row (S12 of W0 §9; no existing test covers the channel refusal).

### 2.2 `ErrForkChat` text and sites

`fork_profile.go:385` becomes: `"fork-profile chats are served on POST /api/v1/chat/completions (lab refusal
fork_profile_chat)"` — same code 102, same stable label `fork_profile_chat`, and still free of `not_found`, `401`,
`unauthorized` (the texts upstream's mappings react to, :380-382). Sites: `chat_pipeline.go:73` (unchanged wiring),
`chat_session.go:1162` (unchanged), the six tests, L30 text (`go_lab_rebase_prompt.md:1616-1623`, §8).

### 2.3 Writers each new guard or refusal reaches

| Guard / refusal | Placed | Writers after it (all in scope) | Writers before it |
|---|---|---|---|
| fork predicate + §6 refusals in `ChatCompletions` | after the dialog read :1211 and session checks :1216-1225, before `createSessionForCompletion` :1226 | session `Create` (:1626), question `UpdateByID` (:1297), `updateSessionMessages` (:2008) | none |
| `fork_profile_chat` in `ChatbotCompletion` | after the dialog load :310-321, before the `req.SessionID == ""` branch :335 | `api4ConversationDAO.Create` :353, `persistChatbotQuestion` :432, `persistChatbotTurn` :515 | none |
| `fork_profile_chat` in `HandleIncomingMessage` | after the dialog read :254-260, before `GetOrCreateForChannel` :262 | channel session `Create` (`chat_session.go:1649`), then `ChatCompletions`' writers | none |
| `AsyncChat` backstop (unchanged) | :257-270 | none inside `AsyncChat` | the caller's (chatbot: `Create`, question; session: `Create`, question) — which is why the three callers refuse earlier |

Guard reach for the `OpenAIChatCompletions` route: `AsyncChat` :344 is reached with no prior write (grep over
:142-344: no `UpdateByID`, `Create`); the guard stays there.

The fork branch itself adds **one writer**: `updateSessionMessages` with `persist` (§4.4). The gateway's doc-meta and
chunk shapes add no Go writer (reads only).

## 3. The four W2c inputs, decided

### 3.1 `Delegation.Documents` in answer mode: **nil** (dataset-scoped delegation)

Evidence:
- The frame carries no `documents` (§0.2): the worker never learns a Go-side document scope, and the fork derives
  its own `doc_ids` inside `async_chat` (`dialog_service.py:1279-1283` from `kwargs["doc_ids"]` / `messages[-1].doc_ids`).
- The fork's scope is wider than the request's `doc_ids` on three paths production serves: the meta filter adds its
  matches (`metadata_utils.py:225-277`, via `apply_meta_data_filter` :1284-1290); the follow-up planner's
  `hard_doc_ids` fall back **outside** the scope when none of them is inside it (`dialog_service.py:1462-1464`:
  `retrieval_doc_ids = scoped or list(follow_up_plan.hard_doc_ids)`); pinned prior chunks come along (`w2c_audit.md`
  §4). A restriction derived from the request's `doc_ids` would refuse those reads (`RefusalDocScope`) and fail turns
  production answers; ANSWER.md:183-184 records that such a mismatch surfaces as `refused` mid-turn.
- D6: production has no document-level read isolation on the chat path; the lab-only safeguard would be new.
- Dataset scope still holds on every chunk shape: the request filter's `kb_id` (`shapes.go:296`, `:361`) and every
  answer point's `kb_id` (`checkPoints` :922-928) are checked regardless of `docs`.

What each chunk-content shape then does with `e.docs == nil` (the four restriction sites of §0.1):
- `checkScroll`/`checkQuery` filters S16-S23 with a `doc_id` clause (`shapes.go:299-305`): the values are only
  type-checked (`stringList`), not scoped; the fork's own `doc_id` filter still reaches Qdrant unchanged, so the
  worker reads exactly the documents it asked for. Shapes with `docRequiredWhenRestricted` (:306) no longer require
  a `doc_id` clause.
- Figure/group names (`:352-361`, S20-S22): kb checked, document not.
- `checkPoints(documents=true)` (`:932-937`, S16-S25 answers): the `doc_id` branch is skipped; `kb_id` stays.
- S25 neighbours (`gateway.go:368-384`): no neighbour is dropped (the lab fix of fork defect F-Q-16 applies only under
  a restriction; chats behave as production's `_expand_visual_neighbors`, recorded).
- S26/S27/S28 (doc-meta): unchanged, dataset-scoped by design (W2c §4).

Recorded deviation from query mode (Q1 restricts to the request's `doc_ids`, `route.go:634`): **pre-existing**
production behaviour, not a regression. Pin P-D1 (§5): the fork branch registers `Documents: nil` even when the body
carries `doc_ids`; mutant "derive from `doc_ids`" makes a hard_doc_ids-shaped S16 answer point outside the request's
documents refuse.

### 3.2 `restartChain` race (review N2): **cannot happen in answer mode; closed by call order, no new code**

The chain state is per delegation (`delegation.chains`, `registry.go:117-121`); a delegation is one turn's token. For
two identical S27 first pages to run at once under one token, two callers of `get_flatted_meta_by_kbs` would have to
overlap inside one turn. The answer path's callers (CodeGraph/grep over the vendored tree, §1) are:
- `dialog_service.py:1289`: the `metas_loader` lambda of `await apply_meta_data_filter(...)`, called synchronously
  inside the awaited coroutine (`metadata_utils.py:233-238`, `_get_metas`, memoised once per call);
- `dialog_service.py:1448`: `_detect_symbol_domains(dialog.kb_ids)`, a plain synchronous call in `async_chat`, after
  :1289 returned (`vision_pipeline.py:149`, inside `try/except Exception`);
- `dialog_service.py:5034`: the same loader in `rag_agent`, which the non-stream path iterates alone (:605-609).
None is wrapped in `asyncio.gather`, `create_task`, `to_thread` or `thread_pool_exec` (grep over :1270-1470 and
:5020-5040 finds none). Inside one call, `get_flatted_meta_by_kbs` pages in a plain loop (:921-960): each outer page's
`search` returns before the next first page restarts the chain, which `restartChain` admits (P-S27b). The worker
serves one request at a time (`Pool` lease; ANSWER.md:12) and every turn registers its own token; a second answer
worker holds a different token. Other threads of a turn (`thread_pool_exec` grounding, RC-25) read S26 by id, never a
scroll. Conclusion: the race needs two chains of one token in flight, which no answer-path code produces. Residual: a
future vendored change that parallelises the two callers would surface as `RefusalContinuation` → `refused` → a failed
turn, loud, never a wrong answer. Recorded in §6; no pin.

### 3.3 S33 end to end: a lab e2e cell on the W2d binary (not a Go unit pin)

The gateway half is pinned (W2c P-S27a-h). The missing half is a real turn whose `_detect_symbol_domains` falls to
step 2. Conditions (`vision_pipeline.py:136-157`, W0 §15 write-back): no selected kb names a loaded map
(`parser_config.symbol_domain` empty) — in the lab the music dataset, Psychology and the 24 test fixtures (D12); the
operator maps are loaded (D13, `RAGFLOW_SYMBOL_MAP_PATHS` in `fork_sidecar.env`).

How it runs (after slice C is deployed, §7):
1. A throwaway dialog over the lab music dataset bound to the lab stub chat model (the lab tenant's default
   `lab-chat-stub@chat-stub@OpenAI-API-Compatible`, W0 §0.1), so no paid call is made. `fork_sidecar.answer.endpoints`
   must list `chat-stub:18090` besides the production endpoints (the allow list is fixed per worker start) **and the
   api must be on the `chat-stub` network** (A5; today it is not). [I]
   Verify read-only before the run: the music dataset carries a fork profile, its `parser_config` has no
   `symbol_domain`, and `qdrant-go` holds doc-meta points for its tenant
   (`SELECT kb_id, parser_config FROM fork_dataset_profile WHERE kb_id = '<music>'`; `GET /collections/ragflow_doc_meta_<tenant>`).
2. `POST /api/v1/chat/completions {"chat_id": …, "question": "…", "stream": false}` with the lab user's token.
3. Expected: HTTP 200 code 0 with the stub's answer; the api log line for the turn (slice C logs `fork answer turn`
   with request id, outcome `final`, `refusals` = none, `retire`); no `refused` and no `boundary`. The S27 pair is
   observed in the gateway's per-turn admission counter that slice C logs at `final` (`doc_meta_exists`,
   `doc_meta_scroll` ≥ 1).
4. Mutant (manual, one run): start the api with the W2c gateway refusing `/exists` on doc-meta (revert
   `gateway.go`'s doc-meta arm in a scratch build) → the same turn ends `refused` (the `GatewayRefused` escapes
   `index_exist`'s `except Exception`, `w2c_audit.md` §2 R2). This is the only mutant that needs a build; it is run once
   and recorded in `w2d/s33_evidence.md`.

### 3.4 Which delegation `settings.docStoreConn` reads under: **the turn's own**

`read_answer` binds the frame's `token`, `tenant_ids`, `kbs` (`canonical_answer.py:706`, `AnswerBinding` :379-398);
the shared transport puts `current().token` in `X-Lab-Token` on every gateway request (`canonical_query.py:412-419`),
and `settings.docStoreConn` is the gateway-routed connection built on that transport (`canonical_answer.py:294-300`).
So every doc-meta read (S26 from `kb_prompt`, S27 from `_detect_symbol_domains`, S28 from enrichment) carries the
token Go put in the frame. Go therefore registers **one** delegation per turn, before the writes and before
`Pool.Stream` (W0 §4.3 step 4):

```
forkquery.Delegation{UserID: userID, TenantIDs: <sorted distinct owners of dialog.kb_ids>,
  Datasets: <dialog.kb_ids in dialog order with their owner tenants>,
  Vision: any row's fork parser_config enable_vision_rag truthy (route.DelegationFlags, vision.go:47-55),
  VisualGraph: Vision && any row's visual_graph_enabled truthy (route.go:609),
  Documents: nil (§3.1), Deadline: now + answer.timeout + route.WriteMargin}
```

`Registry.build` derives `ragflow_doc_meta_<tenant>` for every tenant (`registry.go:222-224`), which covers the
fork's read of `kb_ids[0]`'s tenant with all kbs in the filter (`w2c_audit.md` §2 R2 note). After the terminal frame
Go reads `Refused(token)` (as `route.go:650`) and fails the turn on any ledger entry, then `Release`s the token after
the persistence write. A worker that keeps running after a kill cannot read: the token is released and later
`lookup`s refuse `RefusalTokenUnknown`.

Over-admission of `Vision` (a vision-enabled kb whose vision model the fork then fails to resolve, "Skip Vision RAG")
is harmless: unused collections. Under-admission would refuse production turns, so the flag follows the parser_config
alone, not a model lookup Go no longer makes.

## 4. Slices (in order; each independently testable and reviewable)

### 4.1 Slice A — answer pool: `Pool.Stream`, answer contract, config, startup

**A1. `worker.Pool.Stream` (additive; `Call`, `call`, `exchange` keep their behaviour).**

```go
// Stream sends one request frame and relays the worker's frames until its
// terminal frame, which it returns. onEvent receives every event frame's
// bytes in order; an onEvent error ends the call and kills the worker.
func (p *Pool) Stream(ctx context.Context, request []byte, onEvent func(frame []byte) error) ([]byte, error)
```
- Admission, request-id head, start-up budget and the lease loop are `Call`'s (`pool.go:259-305`), extracted into a
  private `lease(ctx) (*lease, error)` that `Call` and `Stream` both use; `Call`'s error set (`ErrBusy`, `ErrNotStarted`,
  `ErrDeadline`, `ErrStopped`, dead-lease retry) is unchanged and already pinned in `pool_test.go` (S24).
- `process.stream(ctx, request, onEvent, maxRSS, rssInterval)`: `call`'s watchdog (`process.go:233-251`: ctx end →
  `ErrDeadline` + kill; RSS every interval → `ErrMemory`) extracted into a private `watch` used by both; then one
  `writeFrame(MaxRequestFrame)`, then `readFrame(MaxResultFrame)` in a loop. Per frame: decode the head
  `{type, request_id, seq, retire}`; a foreign `request_id`, a `fatal`, an unknown type, a non-contiguous `seq`
  (1, 2, … across events and the terminal) → kill, `ErrProtocol`. An `event` longer than `MaxEventFrame` (16 MiB,
  new constant = `MaxRequestFrame`; the size is known only after the read, so the reader reads at 64 MiB and checks
  the type's bound after the head decode) → kill, `ErrProtocol`. `onEvent(frame)` error → kill, return it. A terminal
  (`final`, `error`, `refused`, `boundary`) ends the loop; then `Config.CheckTerminal(frame)` (strict decode, §4.1 A2)
  → kill + `ErrProtocol` on failure; then `call`'s post-answer RSS check (:256-260, `ErrMemory`).
- **Retire:** a terminal frame with `retire: true` means the worker exits by itself after the write (ANSWER.md:127-142).
  `alive()` flips only in `reap`/`kill` (§0.1), so `serve` (`pool.go:220-232`) could lend the exiting worker once more
  and the next `Stream` would see `ErrCrashed`. `process.stream` therefore calls `p.kill()` before the lease returns
  whenever `retire` is true (the frame is complete; killing a process already in `os._exit` is a no-op), so the slot
  replaces it. Pin A-P7.
- Events are relayed as raw bytes (`json.RawMessage`); the pool parses only the head. Number preservation is the
  consumer's (§4.4).

**A2. Answer contract and strict decoders, new package `internal/forkanswer`** (the `visioncanonical`/`validate`
precedent: a package owning its contract, `NewPool`, and the frame types):
- `Start{GatewayURL, Allow []worker.Endpoint, Qdrant worker.QdrantSettings, Database{Host, Port, Name, User,
  MaxConnections}}` with `Frame()` = exactly `START_FIELDS` (`type, gateway_url, allow, settings, database`),
  `Protocol() = "fork-answer.v1"`, `Name() = "canonical-answer"` (the stderr grammar of `process.go:30-32` matches
  `canonical-answer: ready …`, `retired <code>`, `frame_write`, `<code>`: `retired [a-z_]+` must be added to
  `stderrGrammar`'s alternatives, else the retire line is dropped and `code()` stays stale — one-line change, pinned).
- `AnswerFrame{Type: "answer", RequestID, Token, ChatID, SessionID, MessageID, TenantIDs []string, KBs []route.FrameKB,
  Conversation{ID, DialogID, Name, UserID string; Message, Reference json.RawMessage}, Request json.RawMessage}` —
  exactly `ANSWER_FIELDS`; no `documents`.
- `Terminal{Type, RequestID string; Seq int64; Retire bool; Data json.RawMessage; Persist *Persist; Phase string;
  HTTPStatus *int; Code, Detail string; RerankFallback []route.RerankFallback}` decoded with
  `DisallowUnknownFields` per type (`final`: data, persist, rerank_fallback, retire; `error`: + phase, http_status;
  `refused`: none; `boundary`: code, optional detail) — `CheckTerminal` for the pool, `DecodeTerminal` for the branch.
  `Event{Type, RequestID string; Seq int64; Data json.RawMessage}`. `Persist{Message, Reference json.RawMessage}`.
- `NewPool(cfg worker.Config)` sets `Start`, `CheckTerminal`; `Answerer` interface
  `Stream(ctx, frame *AnswerFrame, onEvent func(*Event) error) (*Terminal, error)` over the pool (the `route.PoolWorker`
  precedent), so the service holds an interface a test fakes.

**A3. Config `fork_sidecar.answer`** (`fork_sidecar_config.go`): `ForkAnswerConfig{Workers, Queue, StartupBudget,
Timeout, MaxRSSBytes, Endpoints []ForkEndpoint, DBUser string, DBMaxConnections int}`; `Enabled() = Workers > 0`;
`parseForkAnswer` on `parseForkQuery`'s pattern (strict keys: `workers, queue, startup_budget, timeout, max_rss_mib,
endpoints, db_user, db_max_connections`; `endpoints` non-empty when enabled; `db_user` identifier `^[A-Za-z0-9_]{1,32}$`
non-empty when enabled; `db_max_connections` 1-64). Defaults (§6.3 sizing): workers 0 (absent block = off), queue 2,
startup_budget 120 s, timeout 900 s, max_rss_mib 3456, db_max_connections 4. (inv-199a, 2026-10-28: `timeout`
3600 s is the outer cap until a bound or draining frame; new keys `queue_timeout` 900 s and `drain_timeout` 120 s;
`r35_3b/inv199a_design.md`.) `answer.workers > 0` requires
`query.workers > 0` (the gateway and registry are the query route's, A4) and `fork_sidecar.python/dir`; else
start-up fails by name. Deviation from W0 §2.2 ("`max_connections` comes from Go's conf"): Go's `mysql.max_connections`
is 50 (`service_conf.go-lab.yaml:25`), the worker admits ≤ 64 and a SELECT-only worker needs a handful; an explicit
key with default 4 (ANSWER.md's example, `test_canonical_answer.py:373`) is the smaller topology. Recorded.

**A4. Startup `internal/server/api/fork_answer.go`** — `startForkAnswer(cfg, gw *forkGateway) (forkanswer.Answerer,
stop func(), err error)`. `startForkRetrieval` returns, besides the handler and stop, a `*forkGateway{registry
*forkquery.Registry, port int}` (nil when query is off). `startForkAnswer` answers nil when `answer` is off; otherwise
builds the pool with `Executable sidecar.Python`, `Args ["-B", dir/canonical_answer.py]`, `Env sidecar.Env` (carries
`RAGFLOW_SYMBOL_MAP_PATHS`, D13), `Start{GatewayURL "http://127.0.0.1:<port>", Allow [gateway] + answer.endpoints,
Qdrant sidecar.QdrantTextSparse, Database{mysql host, port, name, answer.db_user, answer.db_max_connections}}`, the
query pool's lifetimes (`forkWorker*` constants, `fork_retrieval.go:34-40`). `server.go`: call after
`startForkValidate` (:216-220); `defer stop` (workers end before the gateway: the retrieval stop runs last because it
was deferred first); then `chatSessionService.SetForkAnswer(forkanswer.Service{Answerer, Delegations: gw.registry,
Store: route.DBStore{DB: dao.DB}, Timeout: answer.Timeout})` — the `SetForkGuard` precedent, since the service is
built at :119 before the pools exist. `Ready.Masked` is logged once at ready (`pool.go:201`, `zap.String("masked",
string(w.ready.Masked))`): that is the only place the narrowing's result is visible (ANSWER.md:48-49).
No `cmd/` file: the composition lives in `internal/server/api` (L30 :1583-1586, L36); `build.sh`'s list is unchanged.

**A5. Lab topology for deployment (not code; named here because deploy needs it):** mount
`/home/jo/rf/config_go/secrets/answer-db-password` at `/run/secrets/answer-db-password` in the api service
(`docker/compose.go-app.yml:97-98` pattern, read-only); add the `answer` block to `service_conf.go-lab.yaml` with
`endpoints ["model-egress:18080", "jina-reranker-m0:8000", "openrouter.ai:443", "chat-stub:18090"]` (the chat model
reaches OpenRouter through the W1 TLS-preserving forwarder under the real host name, D2; the stub for S33 and for
turns on stub-bound dialogs), `db_user golab_answer`. **The api joins the `chat-stub` network** (review r1 #6): today
only the ingestor is on it (`compose.go-app.yml:50-53`, api `networks` :72-76, ingestor :105), so `chat-stub` does not
resolve from the api's netns and a stub-bound turn would fail on the model connection, not on what S33 observes. Add
`chat-stub: {}` to the api's `networks`; admin shares the netns and inherits the reach; recorded as an L14 topology
change (§8.3): the stub is lab-internal (`ragflow-go-lab_chat-stub`), so no new egress class. Recreate the api with
no ingestion task RUNNING. The database endpoint is admitted by the worker's `allow_database`, not by `endpoints`
(ANSWER.md:16-19).

**A6. Tests (`pool_test.go` pattern, `FAKE_PROTOCOL=fork-answer.v1 FAKE_NAME=canonical-answer`):** the fake worker
gains an `answer` branch keyed on `request.chat_id` (the question slot of the retrieve frames): `events then final`
(3 events, final with persist, retire false), `retire` (final retire true, then the fake **stays alive — sleeps until
the parent kills it**, never exits on its own, so A-P7's "no kill on retire" mutant cannot pass by `reap` timing;
review r2 N3), `seq gap`, `foreign id`,
`oversize event` (17 MiB), `fatal mid-stream`, `crash mid-stream`, `sleep mid-stream` (ctx kill), `grow then final`
(RSS after terminal), `error generate`, `refused`, `boundary`. Pins §5 A-P1..A-P12. Config pins: `parseForkAnswer`
rejects unknown keys, `db_max_connections 65`, `workers 1` without `query.workers`, without `endpoints`/`db_user`.
Startup pin: `startForkAnswer` on an absent block returns nil and changes nothing (`fork_admission_test.go` pattern).

Verification: `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh ./internal/forkquery/...
./internal/forkanswer/... ./internal/server/config/... ./internal/server/api/...`; a `bash build.sh --go` in the lab
builder and `bin/ragflow_server --help` for `--api` (the only changed mode).

### 4.2 Slice B — the fork branch up to the frame (no streaming yet; the answerer is called but its output only
pinned through the fake)

**B1. Raw body in the handler.** `ChatSessionHandler.ChatCompletions`: `body, _ := c.GetRawData()` once, then
`json.Unmarshal(body, &rawBody)` (same float64 semantics as `ShouldBindJSON`, same error text class) and the existing
flow unchanged; both service calls (:266, :284) pass `json.RawMessage(body)` as the new last parameter `forkBody`.
`HandleIncomingMessage` (:267) and every test pass `nil`. `served := forkBody != nil` is the only source of the
predicate's served flag (W0 §4.1, S13).

**B2. Predicate and refusals, `internal/service/chat_fork.go`.** Placement (review r1 #1): today the session checks
and `createSessionForCompletion` are the two arms of one `if sessionID != "" {…} else if storeHistoryMessages {…}`
chain (:1213-1234), so "after the checks, before the create" names no reachable point and an existing-session turn
would skip it. The chain is **split**: (1) `if sessionID != "" { GetByID, dialog match, permission }` (:1213-1225,
unchanged); (2) the fork predicate and refusals (below), for every turn with `chatID != ""` and a dialog with kb ids,
whether or not a session exists — **and when the turn is a fork turn, `ChatCompletions` hands off to `forkTurn` here
and returns its result** (review r2 N1); (3) `if session == nil && storeHistoryMessages { createSessionForCompletion }`
(:1226-1234, unchanged body), `appendSessionMessage` (:1238), the model-override block (:1260-1284), the question
write (:1295) and `pipeline.AsyncChat` (:1300) serve **only the upstream path** and are never reached by a fork turn.
`forkTurn` owns its own order, `Register → Create → question → Stream` (B3). W0 §4.3 steps 1-2. B-P1 pins both the
existing-session and the new-session shape in both modes; B-P10/B-P10b pin `forkTurn`'s order.
1. `rows := s.forkKBs.KnowledgebasesByIDs(dialog.KBIDs)` — `forkKBs` is an injectable kb-row reader on
   `ChatSessionService` (interface with `KnowledgebasesByIDs`; default `route.DBStore{DB: dao.DB}` resolved at call
   time, set like `SetForkGuard`), independent of `SetForkAnswer`, so the predicate runs before any write whether or
   not answer workers are configured. A nil `dao.DB` with no injected reader is an error by name ("fork chat: no
   database", the `NewForkGuard` pattern `fork_profile.go:396-401`), never a nil dereference (review r1 #13: tests #3/#4
   run without `dao.DB`; `forkChatDB` :126-147 migrates neither `knowledgebase` nor `fork_dataset_profile` — B-P1..B-P3
   either inject a fake reader or extend `forkChatDB` with both tables). No row with `Profile` → upstream
   path unchanged (one extra SELECT per chat over a dialog with datasets; the `AsyncChat` guard's `AnyForkProfile`
   count already costs one). Some `Profile` → `served` false → `dao.ErrForkChat` (the existing `fail` path, one coded
   SSE frame or the coded error). All `Profile` and `served` but **no `Answerer` set** (answer workers off) →
   `dao.ErrForkChat` before any write (today the question is written first; A-S1/B-P1 pin the new order in both
   configurations). All `Profile`, `served`, `Answerer` set → the fork branch. Mixed (some rows without profile) with
   `served` → `fork_profile` refusal.
2. Refusals of W0 §6, each a `*forkanswer.LabError{Refusal bool, Code string}` whose `Error()` is `"lab refused
   <code>: <reason>"` / `"lab failure <code>: <reason>"` (the Q1 route's text form, `answers.go:142-146`) and whose
   `Coded()` is a code-102 `CodedError` and whose **`Unwrap() error` returns that coded error** (review r2 N5), so
   the handler's existing non-stream branch `errors.As(err, &codedErr)` (`handler/chat_session.go:286-293`) answers
   HTTP 200 code 102 with the lab text without a new handler arm; B-P4/B-P7 non-stream cells assert it. **Stream
   routing:** `fail` (:1160-1169) today routes only `dao.ErrForkChat` to `sendSSECodedError` (bare send :1747);
   every other error, `CodedError` included ("Chat not found!" is one), becomes the 500 `**ERROR**` frame (:1165).
   `fail` gains one `errors.As(err, &labErr)` branch, checked **before** the generic branch, that formats the
   `sendSSECodedError` envelope (`sseWrapper{Code: 102, Message, Data: {answer, reference: []}}`) into a string and
   sends it through the ctx-aware `sendOrCancel` (:1171-1178; review r2 N2) — never the bare send; the
   `CodedError` → 500 mapping of upstream's stream envelope is untouched. Pre-stream refusals (nothing sent yet, empty
   buffer) take this path. Post-stream failures are `forkTurn`'s own (C1): `forkTurn` sends its frame itself through
   `sendOrCancel` and returns a `*LabError{Sent: true}`; `fail` skips a `LabError` whose `Sent` is set, so no frame
   goes out twice or bare. Evaluated on the raw
   body decoded with `UseNumber` and on the dialog and rows, **before any write**, in this order: `invalid_messages` (each `messages` item an object with `role` and `content`,
   `chat_api.py:452-462`); `question_and_messages`; `no_store_history` / `pass_all_history` by the fork's flag rule
   (`_get_bool_request_flag`: pops with alias, strings true only for `1/true/yes/on`, else `bool()`); `fork_profile`;
   `chat_model_override` (`llm_id` non-empty); `tts`; `use_kg`; `sql_retrieval`; `web_search`; `reasoning`; `keyword`;
   `cross_languages`; `toc_enhance`; `tag_kb_ids`; `attachments`; `vision_rerank`; `visual_graph_harvest` (a row's fork
   parser_config); `meta_data_filter_*`, `metadata_condition`, `reference_metadata` — **see the decision below**. Go
   never pops keys from the body; the worker applies the route's pops in the fork's order on its own copy.
   - **Decision (W0 §6 vs W2c D2):** W0 §6 keeps `meta_data_filter_auto/_manual` and `reference_metadata` refused;
     W2c D2 admitted S28 because "a chat request alone can turn it on" and R2 names "any dialog with a meta filter"
     as S27's reach (`w2c_audit.md` §2, §5). Keeping the refusals makes S28 unreachable and the D2 work inert; the
     operator's rule for fork features is "serve it, no refusal" (D12, W0 §2.3 step 7). W2d therefore **serves**
     `reference_metadata` / `include_metadata` and the dialog's `meta_data_filter` **`manual`** (S27/S28 reads only,
     `metadata_utils.py:272-276`: the stored conditions, no model), and keeps **`auto` and `semi_auto`** refused:
     both call `gen_meta_filter(chat_mdl, …)` (`metadata_utils.py:245` and `:267`), a paid chat call on a path W2a
     never measured. The dialog column is `entity.Chat.MetaDataFilter` (`entity/chat.go:34`). TCM triggers none
     (`meta_data_filter {"method": "disabled"}`, `reference_metadata.include false`, `w2c_audit.md` §0). Recorded as a
     W0 §6 amendment (§6.1).
3. Message validation order (recorded deviation, W0 §4.1): `normalizeCompletionMessages` (:1196) runs first and
   rejects a last item without `role: user` with Go's text; nothing is written either way.

**B3. Turn start** (`forkTurn` in `chat_fork.go`, called from `ChatCompletions` at chain step (2) of B2 — after the
predicate and refusals, **before** `createSessionForCompletion` :1226, `appendSessionMessage` :1238, the model
override :1260-1284 and the question write :1295, none of which a fork turn reaches; review r2 N1). `forkTurn`
receives the dialog, the rows, the optional existing session, `requestMsg`/`messageID` from the normalizer, the raw
body and the stream channel, and returns `ChatCompletions`' result:
1. `configs` from the rows (`route.go:347-362` parse, exported as `route.ParserConfigs(rows)`); `tenant_ids` sorted
   distinct; `kbs := route.FrameKBs(rows, configs)` (the `:600-632` build; `RefuseParserConfig` → `parser_config`
   refusal); `vision, visualGraph := route.DelegationFlags(rows, configs)`.
2. `Register` (§3.4) with `Deadline = now + Timeout + route.WriteMargin`; `defer Release`. **Before every write**
   (W0 §4.3 step 4; review r1 #4): a `Register` failure (invalid id, past deadline) leaves no session row and no
   question behind and answers `lab failure delegation` (B-P10).
3. The writes, in this order, all inside `forkTurn` after `Register`: `createSessionForCompletion` (the existing
   method, :1600) when no session, then `ctx = common.WithSessionID(ctx, session.ID)` re-applied as :1230-1233 does
   today so the turn's log lines carry the new id (review r2 N1); then the fork path's **own question map** — review r1 #5: the question Go writes today comes from the handler's float64 decode (`ShouldBindJSON` →
   re-marshal → `normalizeCompletionMessages`), so an int > 2^53 inside the new user message (a prompt parameter, a
   `doc_ids`-adjacent field) is rounded in the stored question and in the turn. The fork branch decodes `forkBody`
   with `UseNumber`, applies the same normalization (`messages[-1]` or `{"role": "user", "content": question[,
   "files"]}`, the generated `id`, `created_at`), and uses that map for the question `UpdateByID` (:1295's
   `ConversationHistoryUpdate{Message}`) and for the frame. `appendSessionMessage` (:1238) is not used on the fork
   path (its `parseMessages` is a plain decode, :1668-1677).
4. The frame: `Conversation{ID: session.ID, DialogID: chatID, Name: <*session.Name, "" when nil>, UserID: userID,
   Message: <the row's message bytes as loaded, decoded with UseNumber, plus the step-3 question map, re-marshalled>,
   Reference: <the row's reference bytes as loaded, UseNumber-decoded and re-marshalled; never Go's
   initializeReference slot>}`; `Request: forkBody` (the client's bytes). The row bytes are the ones `GetByID`
   hydrated before :1238; the DAO hop is byte-preserving (`hydrateChatSessions` assembles `Message`/`Reference` from
   the payload strings as `json.RawMessage`, `conversation_history.go:389`, `:380`, no map decode). Pin B-P9 (S5:
   write → `GetByID` → turn-2 frame) and B-P9b (HTTP body → question row → frame, review r1 #5).
5. `Answerer.Stream(ctx with deadline D − WriteMargin, frame, onEvent)`; slice B pins only that the frame is exact and
   that the writes happened in order; the relay is slice C.

**B4. The three callers' refusals.** `ChatbotCompletion`: `BotService.pipeline` is `*ChatPipelineService` in the same
package (`bot.go:46-52`), so the bot calls `s.pipeline.forkGuard(ctx, nil, kbIDs)` (nil-checked: a nil guard is a
configuration error, as in `AsyncChat` :258) after the dialog load (:321) and before the session branch (:335) — one
guard per pipeline, no second field; test #5's injected guard (`chat_fork_test.go:153`) drives the early refusal
(review r1 #9). `HandleIncomingMessage`: `ChatChannelService` holds `chatSessionSvc *ChatSessionService`, whose
`pipeline` is an interface (`chatPipelineRunner`, :58-60) without the guard; the channel service gets a `forkGuard
dao.ForkGuard` field wired `dao.NewForkGuard(dao.ErrForkChat)` in `NewChatChannelService` and calls it after :260,
before `GetOrCreateForChannel` :262. Tests inject `refusingChatGuard` (the existing helper, :22-27).
`OpenAIChatCompletions`: unchanged.

**B5. Tests:** the enumeration's fates (§2.1): #3a/#4a predicate refusals with "no row, no question"; #5 with the row
count; the new channel pin; §5 B-P1..B-P12 on a fake `Answerer` that records the frame and answers a scripted terminal.

Verification: `… go-lab-test.sh ./internal/service/... ./internal/handler/... ./internal/forkquery/route/...` (the
exported helpers keep the Q1 goldens green).

### 4.3 Slice C — the fork-only stream loop, persistence, keepalive, disconnect, RC-21 marker

**C1. The loop** (`forkTurn`, continued; W0 §5.1): no `AsyncChatResult`, `structureAnswer`, `accumulateNonStreamAnswer`
or `compactSessionAssistant`.
- Stream (`stream && streamChan != nil`): `onEvent` sends `"data:" + `{"code": 0, "message": "", "data": ` +
  addJSONSpacesOutsideStrings(event.Data) + `}` + "\n\n"` through `sendOrCancel` — the envelope is assembled by
  concatenation, **never through `json.Marshal`**: `encoding/json` compacts a `RawMessage` and HTML-escapes it
  (`<think>` → `<think>`, `&` → `&`, and always ` `/` `), which the fork's `json.dumps` does not
  (no `SetEscapeHTML` anywhere in `chat_session.go`: upstream's `sseMarshalChunk`/`marshalJSONWithSpaces` :1842 escape
  today, one more reason the fork loop does not reuse them). The worker's frame bytes are compact
  (`encode_frame`, `separators=(",", ":")`, `ensure_ascii=False`); `addJSONSpacesOutsideStrings` (:1850) only inserts
  the fork's `json.dumps` default spaces after `,` and `:` outside strings. So the bytes inside `data` are the
  worker's: numbers, key order, raw non-ASCII, no escaping. A send cancelled by `ctx.Done()` returns an error, so
  `Pool.Stream` kills the worker (W0 §4.4).
  - **Every fork-path send is ctx-aware** (review r1 #3, r2 N2): events, keepalives, the end frame and every coded
    error go through the existing `sendOrCancel(data string) bool` of `ChatCompletions` (:1171-1178, `select { case
    streamChan <- data: case <-ctx.Done(): return false }`; passed into `forkTurn`; one name across C1/C3), never the
    bare `streamChan <-` of `sendSSECodedError` (:1747) or `sendSSEError` (:1760). After a disconnect gin's `Stream`
    stops reading (`context.go:1327`), the 32-slot buffer can be full, and a bare send would block `forkTurn` forever
    (goroutine leak; the token held until `ledgerRetention`). On a cancelled ctx the loop returns without sending;
    `Release` runs from the defer. **Failure frames after the stream started** (`refused`, `boundary`, pool errors,
    a non-empty ledger) are sent by `forkTurn` itself through `sendOrCancel`, and `forkTurn` returns a
    `*LabError{Sent: true}` that `fail` does not re-send (B2 step 2), so no frame is ever bare or duplicated. The
    upstream path keeps its bare sends (pre-existing, out of scope). Pins C-P15, C-P15b.
  - **Keepalive** (review r1 #2, r2 N4): `Pool.Stream` blocks in `readFrame` and calls `onEvent` synchronously, so the
    keepalive is a **goroutine** started before `Pool.Stream` (a turn waiting in the queue gets keepalives too), fed by
    a `reset chan struct{}` **buffered(1)** that `onEvent` signals **non-blocking** (`select { case reset <- struct{}{}:
    default: }`), so `onEvent` never waits on the goroutine and `Pool.Stream` cannot hang on it; the goroutine
    **leaves only on `stop`** (a failed ctx-aware send drops that tick and keeps selecting), with an injectable
    interval (default 15 s, the fork's `_SSE_KEEPALIVE_INTERVAL_SECONDS`, `chat_api.py:107, :145-178`); each tick
    sends `": keepalive\n\n"` through `sendOrCancel`. It is **stopped and joined** (`close(stop)`; `<-done`) before the end frame or error frame is
    sent and before `forkTurn` returns: the handler's goroutine runs `defer close(streamChan)` (:257) when
    `ChatCompletions` returns, and a keepalive still running would send on a closed channel and panic the api process.
    `c.Stream` flushes per step (gin v1.12.0 `context.go:1322-1335`); the handler already clears the write deadline
    (:248). The lab nginx (W6) upstream read timeout is kept alive by the comment frames. Pins C-P11 (interval 20 ms,
    not a 16 s sleep), C-P11b (`-race`: return while the timer fires; no send after return) and C-P11c (`onEvent`
    fires while the goroutine is mid-send on a cancelled ctx: `onEvent` returns at once).
  - Terminal `final`: `persist` written (C2), then the end frame `{"code": 0, "message": "", "data": true}` with
    `"rerank_fallback": true` added when the frame's list is non-empty (C4).
  - Terminal `error` phase `generate`: `persist` written as on success (null → no write), then one `data:` frame with
    the frame's `data` (the fork's `{"code": 500, …, "data": {"answer": "**ERROR**: …", "reference": []}}`), then the
    end frame. Phase `setup`: the frame's `data` as one `data:` frame, **no end frame** (recorded deviation, W0 §5.1).
  - `refused` / `boundary` / pool error (`ErrBusy`, `ErrNotStarted`, `ErrDeadline`, `ErrMemory`, `ErrProtocol`,
    `ErrCrashed`) / `Refused(token)` non-empty: the coded frame of `sendSSECodedError`'s shape, sent by `forkTurn`
    through `sendOrCancel`, with a code-102 `lab failure <code>` `LabError{Sent: true}` returned (the Q1 failure codes
    `answers.go:218-243`, reused through `forkanswer.Failure(code)`), no end frame, no write.
    `Refused(token)` is read after every terminal frame and takes precedence (`route.go:647-652`).
- Legacy stream: identical loop; the worker already shapes legacy payloads (`run_turn` :557-585), so Go has no legacy
  branch of its own (S2).
- Non-stream: `final` → `ChatCompletions` returns `(nil, *forkanswer.RouteSuccess{Body json.RawMessage})` where
  `Body` is assembled by concatenation, `{"code": 0, "message": "success", "data": ` + spaced(final.Data) + `}`
  (ANSWER.md:118-119, the route's `get_json_result`; `addJSONSpacesOutsideStrings` on `data` as on the stream path).
  The handler recognises it with `errors.As` before the `CodedError` branch (:286-293) and writes it with
  `c.Data(200, "application/json", body)`. Why a typed carrier (review r1 #8): `common.SuccessWithData`
  (`common/http.go:685-691`) renders the `message` argument as given and the handler passes `""` (:295); the
  `response` struct (:671-676) has no slot for a top-level `rerank_fallback`; and `c.JSON` HTML-escapes, which the
  fork's `jsonify` does not. The carrier settles all three (C-P3, C-P12). The typed value travels in the error
  position so the positional signature and every upstream caller stay unchanged; the handler is the only reader. `error` → `*forkanswer.RouteError{Status int, Body json.RawMessage}`; the
  handler's non-stream error branch (:286-293) gains `errors.As(err, &routeErr)` → `c.Data(status, "application/json",
  body)` before the `CodedError` branch. `refused`/`boundary`/pool errors → the code-102 `CodedError` (today's branch).

**C2. Persistence (W0 §5.3, one writer):** after `final`, or after `error` phase `generate` in stream mode, when
`persist != null` and `ctx.Err() == nil`: decode `persist.message` and `persist.reference` with `UseNumber` into maps
(`message["id"]` is the question's id, set by `structure_answer`), then `s.updateSessionMessages(ctx, session,
append(stored, message), []interface{}{reference})` — the existing writer takes `messages[-1]` and `reference[-1]`
into `ConversationHistoryUpdate{QuestionID: message["id"], AppendReference: true}` (:2001-2004) and marshals the maps
with `encoding/json` (sorted keys, HTML-escaped strings): the stored row is **number-preserving and semantically
equal** to the worker's `persist`, not byte-identical (review r1 #10). W3's reload pass-through (W0 §5.4) therefore
reads a semantically equal reference, which is what its `vision_scope` rule needs; if W3 wants bytes, it adds a
`RawMessage` path through `ConversationHistoryUpdate` (W3's scope, named in §4.5). The final answer, not concatenated
deltas, is what is saved: Go accumulates nothing. Every other outcome writes nothing (table §6.2). The session row
and the question written at turn start stay.

**C3. Disconnect:** the request context is the handler's `c.Request.Context()`; its end reaches `Pool.Stream`'s
watchdog (`ErrDeadline`, kill) and `sendOrCancel`. No assistant write (`ctx.Err() != nil`). Recorded deviation (W0
§5.3 "client gone"; detached generation parked, plan_v2 §3).

**C4. RC-21 in Go (W0 §7):** a non-empty `rerank_fallback` on `final`/`error` → `common.Warn("fork answer rerank
fallback", session id, kinds)` (the Q1 `warnRerankFallback` precedent, `route.go:645-647`) and the envelope key
`"rerank_fallback": true` on the stream **end frame** (the fork's final event has already been forwarded when the
terminal frame arrives; W0 §7 said "the chat's final event" — recorded as the one place the key can go without
buffering events) and at the top level of the non-stream `RouteSuccess` body (`, "rerank_fallback": true` appended
before the closing brace; the body is concatenated, so the key has a carrier, review r1 #8). Never stored.

**C5. Turn log:** one `common.Info("fork answer turn", request id, session id, outcome, retire, refusals, events)` per
turn, and the gateway's per-delegation admitted-shape counters (`doc_meta_exists`, `doc_meta_scroll`, …, plus
`chains_pending` = `len(e.chains)` at the time of the read, R-8) read through a new `Registry.Admitted(token)
map[string]int` (additive, recorded in `delegation` beside `refusals`) — the S33 evidence (§3.3) and the only
operator-visible trace, since the worker's logs go to `/dev/null`.

**C6. Tests:** §5 C-P1..C-P15 (plus C-P11b, C-P11c, C-P15b) on the fake `Answerer` with scripted frames; the handler's non-stream `RouteSuccess`/`RouteError`
branch with an `httptest` recorder.

Verification: `… go-lab-test.sh ./internal/service/... ./internal/handler/... ./internal/forkanswer/...`; then the lab
deploy (§7) and the S33 cell.

### 4.4 Numbers on the fork path (every reader)

Decode with `UseNumber` or forward bytes: the handler's raw body → `Request` (bytes); the raw body → the fork path's
question map → question row and `Conversation.Message` (UseNumber, B3 step 3; review r1 #5); `session.Message`/
`Reference` → `Conversation` (UseNumber re-marshal); event `data` → SSE (bytes); `final.data` → non-stream `RouteSuccess`
(bytes); `persist.*` → `updateSessionMessages` (UseNumber, semantically equal). Pins B-P9, B-P9b, C-P1, C-P3 (S5): an
int above 2^53 survives every hop with its digits; bytes are preserved on the byte hops (body, events, `final.data`)
and numbers and strings on the map hops (question row, `persist`).

### 4.5 Reload (W3/S4, out of scope; interface only)

`buildSessionPayload` (:1018-1050) keeps rewriting references through `formatReferenceChunks`. W3 implements W0 §5.4
per reference (a reference whose every chunk carries `vision_scope` passes through). W2d stores the fork reference
number-preserving and semantically equal (C2; keys re-ordered and strings HTML-escaped by `encoding/json`), so W3's
rule can be applied to the stored row; a byte-identical store would need a `RawMessage` path through
`ConversationHistoryUpdate` (W3 decides). Until W3 a reload of a fork session shows upstream-shaped chunks
(pre-existing, W3's scope).

### 4.6 Slice L — L30 and documentation text

- `docs/develop/go_lab_rebase_prompt.md` L30 :1616-1623: replace the refusal sentence with the served route
  (§8.1); add the new invariant section **L37** (W0 §8 drafted it as "L35", a number since taken by W2b's answer-mode
  entry at :2145 and L36 the rc2 merge) with the text of §8.2; L14 (:425) gains the database endpoint note
  (W0 §8 "L14"); the RFC `rfc_go_vision_seam.md` :29 amendment (W0 §8).
- `vision_sidecar/ANSWER.md`: no change needed (the Go behaviours it records for W2d — §4.6 of `w2b_design.md`,
  "What Go does with them" — are implemented as written). If the implementation finds a frame-level difference, it is a
  separate sidecar item (none expected).
- `w0_design_v3.md`: a §16 write-back listing §0.2's contract differences and the §6 amendment (B2).
- The ledger `docs/develop/go_migration_execution.md` checkpoint and `handover_s4_citations.md` at the end of S3.

## 5. Pins: input shapes × code paths, one pin per cell, each with the mutation it kills

Rule: a pin is written only after its mutant is applied and seen to fail it (mutation-test every pin). Stream
envelope numbers stay number-preserving (§4.4). Unit tier (no tag), through `go-lab-test.sh`.

### 5.1 Slice A — `Pool.Stream` and the answer contract (fake worker, `pool_test.go` pattern)

| Pin | Input shape | Path | Expected | Mutant it kills |
|---|---|---|---|---|
| A-P1 | 3 events then `final` (persist, retire false) | `Stream` happy path | `onEvent` called 3× in order with the raw bytes; the returned terminal is the `final`; the same pid serves the next request | events parsed and re-encoded (bytes differ); terminal returned before the last event |
| A-P2 | `seq` 1,3 | head check | `ErrProtocol`, worker killed, next request on a new pid | contiguity not checked |
| A-P3 | an event with a foreign `request_id`; a `fatal` frame mid-stream; an unknown `type` | head check | `ErrProtocol` + kill (×3) | request id checked only on the terminal; `fatal` treated as terminal |
| A-P4 | an event of 17 MiB; a terminal of 65 MiB | size bounds | `ErrProtocol` (event over 16 MiB) / `errFrameSize`→`ErrProtocol` (terminal over 64 MiB) | one 64 MiB bound for both |
| A-P5 | worker **silent before its first frame** (`sleep` on receipt), ctx deadline 1 s; second cell: `sleep` after 1 event | watchdog | `ErrDeadline`, worker killed (×2); in the second cell the 1 event was delivered | watchdog started only after the first frame (the first cell bites; review r1 #7) |
| A-P6 | `grow then final` (RSS over cap after the terminal) | post-terminal RSS | `ErrMemory`, killed | post-terminal check omitted (S23) |
| A-P7 | `final` with `retire: true`, then the fake **stays alive** (sleeps; only the parent's kill ends it — a fake that exits 0 lets `reap` mark it dead first and the mutant pass by timing, review r1 #7) | retire | the terminal is returned; the retiring pid is gone (killed); the next `Stream` runs on a **new pid** and never `ErrCrashed` | no kill on retire (the sleeping worker is lent again and the next `Stream` hangs/ErrDeadline) |
| A-P8 | `onEvent` returns an error on event 2 | consumer error | that error returned, worker killed, no further `onEvent` | error ignored |
| A-P9 | `crash mid-stream` (exit 1 after 1 event, stderr `canonical-answer: worker_crash`) | crash | `ErrCrashed` with the code in the message | — (existing `call` behaviour, confirms the shared path) |
| A-P10 | a `final` that `CheckTerminal` rejects (unknown key) | strict decode | `ErrProtocol`, kill | `CheckTerminal` not called |
| A-P11 | `Call` cells of `pool_test.go` | `Call` | unchanged (S24) | — (regression guard for the extracted lease/watchdog helpers) |
| A-P12 | stderr `canonical-answer: retired final` | grammar | `code()` = that line | grammar without `retired` |
| A-C1 | config block with `db_max_connections: 65`; unknown key; `workers: 1` with `query.workers: 0`; no `endpoints`; no `db_user` | `parseForkAnswer`/`parseForkSidecarConfig` | each fails start-up by name | bound/requirement dropped |
| A-C2 | `Start.Frame()` | contract | exactly `START_FIELDS`; `allow[0]` the gateway; `database` without a password key | a password or an extra key in the frame |
| A-S1 | absent `answer` block | `startForkAnswer` | nil answerer, nothing started, `ChatCompletions` keeps `ErrForkChat` for fork dialogs | pool started regardless |

### 5.2 Slice B — predicate, refusals, turn start, frame (fake `Answerer`, fake session store)

| Pin | Input shape | Path | Expected | Mutant it kills |
|---|---|---|---|---|
| B-P1 | fork dialog, `forkBody == nil` (channel/test shape) × {existing `session_id`, new session} × {stream, non-stream} (four cells, review r1 #1); plus `forkBody` set with no `Answerer` configured (two cells) | predicate `served` false / answer off | `ErrForkChat`: one coded SSE frame / coded error; **no session `Create`, no question write** in every cell | predicate inside the `else if storeHistoryMessages` arm (existing-session cells pass the write); predicate after the question write (today's order) |
| B-P2 | dialog over a non-fork dataset, `forkBody` set | predicate | upstream path, pipeline called, today's bytes (S22) | predicate misfires on any dataset |
| B-P3 | mixed fork + non-fork datasets, `forkBody` set | predicate | `fork_profile`, no write | mixed set treated as all-fork |
| B-P4 | body `{"question": "x", "messages": [...]}`, stream and non-stream | §6 | `question_and_messages`, no write; non-stream through the handler: HTTP 200 `{"code": 102, "message": "lab refused question_and_messages: …"}` (review r2 N5) | refusal dropped (S15); `LabError` without `Unwrap` (handler falls to HTTP 500, :293) |
| B-P5 | `store_history: "no"`, `store_history_messages: false`, `pass_all_history: 1`, `pass_all_history_messages: "on"` | flag rule | `no_store_history` ×2 / `pass_all_history` ×2, no write | plain bool parse; alias ignored (S16) |
| B-P4b | any §6 refusal in stream mode | `fail` routing | one coded frame `{"code": 102, "message": "lab refused <code>: …", "data": {"answer": <text>, "reference": []}}`, never `**ERROR**` | refusal raised as a plain `CodedError` (→ the 500 frame) |
| B-P6 | one cell per **trigger source** of each code (W0 v2 §6 trigger table, kept by v3; review r1 #12): body `llm_id` (`chat_model_override`); dialog `prompt_config.tts` / `use_kg` / `keyword` / `cross_languages` / `toc_enhance` truthy; `reasoning`: body key present with any truthy value incl. `"0"`, **and** dialog `prompt_config.reasoning` truthy and not 0/"0" with no body key (the fork reads kwargs then `prompt_config`, `dialog_service.py:4956`); `web_search`: `_should_use_web_search(prompt_config, request.internet)` true (body `internet` with a configured provider; config-enabled with no body key); `sql_retrieval`: a dataset row with a non-empty `field_map`; `tag_kb_ids`: a dataset with tag datasets; `attachments`: last message `files`/images; `vision_rerank`: dialog `llm_setting.vision_rerank_id` or `tenant_vision_rerank_id`; `meta_data_filter` dialog method `auto` and `semi_auto`; `visual_graph_harvest`: a row's fork `parser_config` | §6 (effective values, not body keys) | the named refusal, no write; `reference_metadata` (request over config) and `meta_data_filter` `manual` **served** (frame sent) | one mutant per cell: the config-only cells kill "body keys only"; serving `auto`/`semi_auto`; refusing `manual`/`reference_metadata` (S17, S29) |
| B-P7 | `messages` item without `content`; an invalid earlier item with a valid last item; a scalar item; a last item without `role`; each in stream and non-stream | §4.1 | first two `invalid_messages` with the fork's text (non-stream: HTTP 200 code 102 through the handler's `CodedError` branch, review r2 N5); last two Go's normalizer text; no write in all | last-item check only (S28); `LabError` not unwrapping to the coded error |
| B-P8 | body with `thinking: "enabled"`, `temperature`, a prompt parameter `9007199254740993` and a key named like an option | frame | `Request` is the client's bytes verbatim (S13, S14) | kwargs sent instead of the body |
| B-P9 | stored session message with an int > 2^53 and a reference with fork fields | frame `Conversation` | bytes equal under `UseNumber` (S5 point 3) | plain decode of `session.Message` |
| B-P9b | HTTP body whose new user message carries an int > 2^53 (a prompt parameter) | handler → question row → frame | the question row and `conversation.message[-1]` carry the exact digits (review r1 #5) | question map from the handler's float64 decode |
| B-P10 | new session (no `session_id`) | turn start | **`Register` → session `Create` → the question → `Stream`** (W0 §4.3; review r1 #4), the frame with `session_id` = the new id and `conversation.message` ending with the question (S20) | `session_id` from the request; `Create` before `Register` |
| B-P10b | `Register` fails (fake registry error) | turn start | `lab failure delegation`; **no session row, no question row** | writes before `Register` |
| B-P11 | `doc_ids` in the body and in `messages[-1]` | delegation | `Documents == nil`; no `documents` key in the frame (§3.1, S19) | derive from `doc_ids` |
| B-P12 | two datasets of two tenants, one vision-enabled with `visual_graph_enabled` | delegation | `TenantIDs` sorted distinct, `Datasets` in dialog order, `Vision` true, `VisualGraph` true; `kbs` rows carry the fork `parser_config` | flags from the lab column; unsorted tenants (`Register` error) |
| B-P13 | `Register` deadline | delegation | `Deadline = now + Timeout + WriteMargin`; the stream ctx ends at `now + Timeout` (S9) | deadline = timeout |
| B-P14 | chatbot over a fork dataset without `session_id`; channel first message | callers | `ErrForkChat` before any row: 0 `api4_conversation` rows / no channel session (S12, S27) | guard after `Create` |
| B-P15 | OpenAI route over fork datasets, both modes | caller | HTTP 200 code 102, text updated (existing test) | — |
| B-P16 | `AsyncChat` over fork datasets (existing #1, #2) | backstop | refused before any model | guard removed from `AsyncChat` |

### 5.3 Slice C — stream loop, persistence, errors (scripted terminal frames)

| Pin | Input shape | Path | Expected | Mutant it kills |
|---|---|---|---|---|
| C-P1 | stream: 3 events (`data` with an int > 2^53, a `<think>` delta, a `&` and a non-ASCII string, a final event with `reference`), then `final` with persist | loop | 3 `data:` frames whose `data` equals the event's bytes after the one stated canonicalization (spaces after `,`/`:` outside strings): the int's digits, `<think>`, `&` and the raw non-ASCII intact, no `\u` escapes; then `{"code": 0, "message": "", "data": true}`; one `UpdateByID` with `persist.message` (its `id` = the question id) and `persist.reference` (S1, S4) | envelope through `json.Marshal` (HTML-escaped `<think>`); forward through `AsyncChatResult`/`structureAnswer`; store concatenated deltas; two writes |
| C-P2 | legacy stream, the worker's legacy payloads | loop | forwarded unchanged; same persist (S2) | a Go legacy branch |
| C-P3 | non-stream `final` with `data` (an int > 2^53, `<think>`, non-ASCII) | service `RouteSuccess` + handler `c.Data` | HTTP 200, body `{"code": 0, "message": "success", "data": <data bytes, spaced>}`: digits, `<think>`, non-ASCII intact, `"message": "success"`; persist written (S3; review r1 #8) | `SuccessWithData(result, "")` (message `""`, `<` escaping); take the last event; plain decode |
| C-P4 | stream `error` phase `generate` after 2 events, persist non-null | error path | persist written, then the 500 payload frame, then the end frame (S6) | drop persist |
| C-P5 | stream `error` phase `generate`, persist null | error path | no write, 500 frame, end frame (S7) | write a question-only persist |
| C-P6 | non-stream `error` phase `generate`: bodies for generic / 401 / `index_not_found` / `not_found` with `http_status` 200/401/200/200 | `RouteError` | the frame's body verbatim with its status; no write (S8) | status always 200; coded-error envelope |
| C-P7 | `error` phase `setup` in stream mode (`http_status` 200) and non-stream (401) | setup path | stream: one `data:` frame with the body, **no end frame**; non-stream: body + status; no write (S8b) | end frame sent; `http_status` ignored |
| C-P8 | `refused`; `boundary` (`schema_divergent`, detail); `Refused(token)` non-empty with a `final` | named failures | `sendSSECodedError` code 102 `lab failure <code>` / coded error; no write; no end frame; `Release` called | ledger not read; write on `refused`; failure raised as a plain `CodedError` (→ 500 frame) |
| C-P9 | pool errors `ErrBusy`, `ErrNotStarted`, `ErrDeadline`, `ErrMemory`, `ErrProtocol`, `ErrCrashed` | named failures | each its code (busy, start, deadline, memory, result, worker), no write | one code for all |
| C-P10 | ctx cancelled after event 1 | disconnect | `onEvent` returns an error, `Stream` sees the kill, no write (S10) | write on ctx end |
| C-P11 | keepalive interval injected at 20 ms; fake: silence 100 ms, event, silence 100 ms, `final` | keepalive goroutine | `": keepalive\n\n"` frames in both silences, none between back-to-back events (reset on each event); keepalives also during the queue wait (fake pool delays the lease) | timer absent; not reset by events; started after `Stream` returns the first event |
| C-P11b | interval 1 ms, `final` immediately; run under `-race` 1000× | keepalive stop/join | `forkTurn` returns with the goroutine joined; no send after return (the test closes `streamChan` after return, as the handler does: no panic) | goroutine not joined before return |
| C-P12 | `final` with `rerank_fallback` `[{"kind":"multimodal",...}]`; stream and non-stream | RC-21 | WARN logged; end frame carries `"rerank_fallback": true`; non-stream `RouteSuccess` body carries the top-level key; never in the stored reference (S25) | key stored; key omitted |
| C-P15 | stream channel of capacity 1 left undrained, ctx cancelled, then each of: an event, a `refused`, a pool error, the end frame | ctx-aware send | `forkTurn` returns within the test deadline; nothing sent; `Release` called; no write (review r1 #3) | bare `streamChan <-` (blocks; the test's deadline fails it) |
| C-P15b | through `ChatCompletions` (not `forkTurn` directly): 2 events fill a capacity-2 channel the test never drains, ctx cancelled, then a `refused` terminal | post-stream failure routing (review r2 N2) | `ChatCompletions` returns the `LabError` within the test deadline; the channel holds exactly the 2 event frames (no failure frame, none twice); `Release` called | `fail` re-sends the `LabError` bare (blocks) or via `sendOrCancel` (a duplicate frame when drained) |
| C-P11c | keepalive goroutine mid-`sendOrCancel` on a full channel with ctx cancelled; `onEvent` signals `reset` | non-blocking reset (review r2 N4) | `onEvent` returns at once; the goroutine exits only on `stop`; join completes | blocking `reset` send (the test's deadline fails it) |
| C-P13 | `final` with `retire: true` | loop | identical answer and write; turn log `retire=true` | retire changes persistence |
| C-P14 | two tokens with different traffic against the real gateway (`gateway_test.go` fixtures): token A one S27 pair, token B two S26 reads; a third registered token untouched | `Registry.Admitted` | A: `doc_meta_exists 1, doc_meta_scroll 1`; B: `doc_meta_retrieve 2`, no scroll; C: empty map (review r1 #7) | counters global (A and B equal); counters not reset per token |

### 5.4 Not pinned in Go (recorded)

S33 end to end (§3.3, lab e2e); the worker-side `error`/`boundary` records gap (`w2b_design.md` §12 item 3, R1's
recorded gap); the restartChain race (§3.2, closed by evidence).

## 6. Deviations, open risks, sizing

### 6.1 Deviations recorded by this design (each tagged)

| # | Deviation | Tag |
|---|---|---|
| D-1 | `Delegation.Documents` nil in answer mode: chats are dataset-scoped at the gateway (§3.1) | pre-existing (production has no chat document isolation); query mode keeps its restriction |
| D-2 | W0 §6 amended: `reference_metadata` / `include_metadata` and `meta_data_filter` `manual` are served; `auto` and `semi_auto` stay refused (both call the chat model, §4.2 B2) | design decision (W2c D2); TCM unaffected |
| D-3 | `db_max_connections` is its own key (default 4), not Go's `mysql.max_connections` (W0 §2.2) | design decision |
| D-4 | `rerank_fallback: true` rides the stream **end frame**, not the fork's final event (W0 §7 wording) | design decision; the key is a lab marker either way |
| D-5 | No partial saves while generating; no detached save after a disconnect; no save on `refused`/`boundary`/deadline (W0 §5.3) | regression vs the fork, recorded in W0; detached generation parked (plan_v2 §3) |
| D-6 | Setup-phase error in stream mode: one `data:` frame, no end frame (W0 §5.1) | recorded in W0 |
| D-7 | Go's bind/normalizer texts first for the inputs they reject (W0 §4.1 r2 #8) | recorded in W0 |
| D-8 | The lab keeps the turn-start question on non-stream/setup errors (W0 §5.3 r3 #5, S34) | recorded in W0 |
| D-9 | `fork_profile_chat` text changes; its label and code stay | design decision |
| D-10 | L35 of W0 §8 lands as **L37** (numbers taken by W2b and D14) | documentation |
| D-11 | No Go `https` endpoint parse: the worker checks endpoints (W2b P5); plan_v2's item has no Go work | evidence contradicts plan_v2 |
| D-12 | No `cmd/fork_answer.go`: composition in `internal/server/api` (L30 :1583-1586); plan_v2/W0 §2.4 name a `cmd/` file | evidence contradicts plan_v2 and W0 §2.4 |
| D-13 | `answer.workers > 0` requires `query.workers > 0` (shared gateway and registry) | design decision; reversible |

### 6.2 Persistence outcomes (the §5.3 table of W0 as implemented)

| Outcome | Write |
|---|---|
| `final` (stream, legacy, non-stream) | `persist` once; null → none |
| `error` generate, stream | `persist` once; null → none |
| `error` generate, non-stream; `error` setup (both modes) | none (`persist` null by contract) |
| `refused`, `boundary`, pool error, ledger non-empty, disconnect | none |
| every case | the session row (if new) and the question written at turn start stay |

### 6.3 Sizing: one answer worker

- `max_rss_mib` **3456**: admit's rule (1.5 × peak, rounded up to 64 MiB) on the W2a peak 2,280 MiB
  (`step1_findings.md:128-129`; 2,093 MiB in `rc25_control_results.md:19`). Cap sum in the api: 3072 + 2240 + 128 +
  3456 = **8,896 MiB** of the 12 g `mem_limit`, leaving ~3.1 GiB for the Go process and page cache. Workers 1, queue 2
  (W0 §2.4). A second worker (another 3.4 GiB) or a `mem_limit` raise is a recorded topology change.
- `timeout` **900 s** (superseded by inv-199a: 3600 s outer cap, `queue_timeout` 900 s, `drain_timeout` 120 s, the
  fork's per-unit silence bound on stream turns): lab TCM turns 200-295 s after RC-25, 309-813 s before (`rc25_control_results.md` table);
  production's slowest logged turn 390 s (`step1_findings.md:65`, read-only); W2a's per-turn cap 900 s (D17). The
  delegation deadline is 930 s (`+ route.WriteMargin`); the handler's write deadline is already cleared (:248, :283).
- `startup_budget` **120 s**: loader start-up 23.7 s (`step0_findings.md:9`); the rule max(30 s, 3 × 23.7 s) = 72 s,
  rounded to the query pool's 120 s (same image, larger import set).
- Gateway `http.Server` timeouts stay the query route's (`fork_retrieval.go:86-87`, 600 s per request): doc-meta and
  chunk reads are seconds long; a 900 s turn makes many short gateway requests, none bounded by the turn.

### 6.4 Open risks

| # | Risk | Tag |
|---|---|---|
| R-1 | The lab nginx (W6 f1) and any client proxy may cut a 900 s SSE stream despite keepalives; non-stream turns hold one request open for the whole turn (no keepalive possible) | pre-existing (upstream agentic turns have the same shape); verify in the S33 cell and a 5-minute stub turn |
| R-2 | Memory headroom after the fourth pool (~3.1 GiB) under concurrent query + answer peaks | new; watch `docker stats` in the first deployed turns; `mem_limit` raise is the recorded remedy |
| R-3 | `_hydrate_chunk_vectors` and other `except Exception` sites degrade citations silently (W0 §13 residual) | pre-existing |
| R-4 | A worker-side `error`/`boundary` frame carrying `rerank_fallback` has no worker pin (`w2b_design.md` §12.3); Go pins C-P12 with synthetic frames | pre-existing gap, recorded |
| R-5 | The `restartChain` race reopens if a future vendor change parallelises the S27 callers; it surfaces as a failed turn, not a wrong answer | pre-existing design, closed by evidence (§3.2) |
| R-6 | Reload of a fork session rewrites chunks until W3/S4 (§4.5) | pre-existing (W3 scope) |
| R-7 | The `golab_answer` grant and the secret mount are lab topology outside the diff; a missing mount fails every worker start by name (`ErrStartup`, stderr `canonical-answer: …`) and the pool keeps retrying with backoff while chats over fork dialogs answer `lab failure start` | deployment; §4.1 A5 |
| R-9 | Every retiring terminal (`refused`, `error` phase `generate`, a boundary inside the route, an unclean drain; ANSWER.md:127-140) ends the only answer worker: `fork worker ended` at WARN, and the next fork chat waits for the respawn (~24 s loader start-up, `step0_findings.md:9`) inside its own deadline (or `ErrNotStarted` only before the first-ever ready). Observation: the turn log's `retire=true` count. Remedy if frequent: `workers: 2` within the memory headroom (§6.3; +3.4 GiB cap, a recorded topology change) | new; recorded (review r1 #11) |
| R-8 | `maxChains` = 64 per delegation (`registry.go:84-87`) was sized for one retrieval; a chat turn holds one token across 36-82 section-step page searches plus pinned-chunk scrolls (`step0_findings.md:65-67`). A chain is kept only while an offset is pending (`settleChain` :550-552), so a scroll read to its end settles, but a scroll the fork abandons after page 1 (a `break` on first hit) leaves one pending chain for the turn; 65 such scrolls in one turn → `RefusalContinuation` → a failed turn. W2a's turns ran against the harness's recorder, not the Go gateway (`w2c_audit.md` §0: no Go code starts answer mode before W2d), so no evidence exists either way (0 continuation refusals in the W2a records, which never saw the gateway). First observation: the S33 cell and the first real TCM turn; the turn log's admission counters (C5) include `chains_pending` at `final`. Remedy if seen: raise `maxChains` for answer delegations (a `Delegation` field, additive) | new reach of a pre-existing bound; observe first |

## 7. Verification commands per slice

All Go tests through the lab builder (never plain `build.sh` here: a newer `build.sh` wipes the native cache on a
version mismatch): `GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2 bash docker/go-lab-test.sh <packages>`. A new
worktree needs the empty mountpoints `.cache/`, `internal/binding/cpp/cmake-build-release/`, the empty file
`ragflow_deps/cl100k_base.tiktoken`, `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision`, and `codegraph init`.

| Slice | Commands |
|---|---|
| A | `… go-lab-test.sh ./internal/forkquery/... ./internal/forkanswer/... ./internal/server/config/... ./internal/server/api/...`; mutants A-P1..A-P12 each applied once (BUILDER_EXTRA overlay of the mutated file, the W2c mechanics) and seen failing; then `bash build.sh --go` in the builder and `bin/ragflow_server --help` (the api mode's flags print) |
| B | `… go-lab-test.sh ./internal/service/... ./internal/handler/... ./internal/forkquery/route/...` (Q1 goldens stay green after the helper extraction); mutants B-P1..B-P16 |
| C | `… go-lab-test.sh ./internal/service/... ./internal/handler/... ./internal/forkanswer/...`; mutants C-P1..C-P15 (incl. C-P11b/C-P11c under `-race`, C-P15b); `bash build.sh --go` + `--help` |
| L | `grep -n "fork_profile_chat\|Gate Q2" docs/develop/go_lab_rebase_prompt.md internal/` shows only the new texts; the rebase-invariant verifier run on the merge |
| Deploy (after C) | compose change (A5), api recreate with no ingestion RUNNING, `docker logs` api for `fork worker ready worker=canonical-answer` with `masked`; one TCM retrieval smoke per test dataset; scan api and ingestor logs for `byte drift\|traceback\|panic`; the S33 cell (§3.3) and one TCM turn on the real models (operator OK, paid; D15-D18 caps) |

## 8. Document text (drafts)

### 8.1 L30 sentence (`go_lab_rebase_prompt.md:1616-1623`, replaces "Chats over fork-profile datasets are refused …")

> Chats over fork-profile datasets on `POST /api/v1/chat/completions` run in the answer workers (L37) when
> `fork_sidecar.answer.workers > 0`; without answer workers, and on every other chat entry, they are refused by
> name: `dao.ErrForkChat` (code 102 "fork-profile chats are served on POST /api/v1/chat/completions (lab refusal
> fork_profile_chat)"), from the session service's predicate before any session or question write (one SSE frame
> with code 102 and the text as the answer, or the JSON envelope), from `ChatbotCompletion` before it creates a
> session or writes the question, from `ChatChannelService.HandleIncomingMessage` before it creates a channel
> session, and from the OpenAI route through `ChatPipelineService.AsyncChat`'s backstop guard (JSON code 102 in both
> modes). A mixed fork/upstream dataset set on the served route is refused `fork_profile`.

### 8.2 L37 — fork chats run in the lab's answer workers (W2d)

> When `fork_sidecar.answer.workers > 0` (which needs `query.workers > 0`: the answer pool shares the query route's
> registry and read gateway), session chats over fork-profile datasets on `POST /api/v1/chat/completions`, selected by
> the handler's typed raw-body parameter, run the fork's route steps and `async_chat` in long-lived answer workers
> (`vision_sidecar/canonical_answer.py`, contract `vision_sidecar/ANSWER.md`, `fork-answer.v1`, children of the api;
> `internal/forkanswer`, `internal/server/api/fork_answer.go`). The worker reads the lab MySQL through the fork's ORM
> as `fork_sidecar.answer.db_user` (SELECT only, password from `/run/secrets/answer-db-password`); every fork model is
> narrowed to the lab columns, and the masked set is logged at `ready`. Dataset rows come by frame; chunk and
> document-metadata reads go through the gateway under one delegation per turn, scoped to the dialog's datasets only
> (`Documents` nil). Go decides the route before any write, refuses unserved shapes by name (`lab refused <code>`),
> registers the delegation, writes the session row and the question at turn start as today, relays every `event` as
> `{"code": 0, "message": "", "data": …}` byte-preserving with a `: keepalive` comment every 15 s of silence, and
> writes one assistant/reference row per turn holding the worker's `persist` unchanged (`final`, and `error` phase
> `generate` in stream mode); a disconnect, deadline, worker failure, `refused` or `boundary` writes nothing. A
> non-empty `rerank_fallback` is logged and marked `"rerank_fallback": true` on the end frame or the non-stream
> envelope, never stored. Worker retirement is honoured by the pool (`Pool.Stream` kills a retiring worker before
> its lease returns). Anchors: `forkanswer.Start/AnswerFrame/Terminal`, `worker.Pool.Stream`, `service.forkTurn`,
> `startForkAnswer`. Pins: §5 of `w2d_design.md` (A-P*, B-P*, C-P*).

### 8.3 L14 addition

> The answer workers' allow list is `fork_sidecar.answer.endpoints` plus the gateway; the lab database endpoint
> (`mysql-go:3306`, lab-internal) is admitted separately by the worker's `allow_database`. OpenRouter is reached under
> its real host name through the W1 forwarder (`openrouter.ai:443`). The api (and admin, shared netns) joins the
> lab-internal `chat-stub` network (`ragflow-go-lab_chat-stub`) so answer workers can serve dialogs bound to the lab
> chat stub (`chat-stub:18090`); this is a lab-internal destination, not a new egress class (W2d).

## 9. Review r1 dispositions (`review_w2d_design_r1.md`, codex gpt-6-astra, REVISE, 13 findings)

Every finding was re-verified against the code in this session before acting; all 13 are accepted.

| # | Finding | Disposition | Section changed |
|---|---|---|---|
| 1 | predicate placement inside the `else if storeHistoryMessages` arm skips existing-session turns (`chat_session.go:1213-1234`) | accepted: the if/else-if chain is split (checks → predicate+refusals → `if session == nil && store {create}`) | §4.2 B2; B-P1 gains existing-session × mode cells |
| 2 | keepalive "timer in the loop" has no loop; a goroutine outliving `forkTurn` sends on the closed `streamChan` (`handler/chat_session.go:257`) | accepted: keepalive goroutine started before `Stream`, reset per event, stopped and joined before the end/error frame and return; injectable interval | §4.3 C1; C-P11 (20 ms), C-P11b (`-race`) |
| 3 | `sendSSECodedError`'s bare send blocks forever after a disconnect (`:1748`) | accepted: one ctx-aware send (`sendOrCancel`, r2 N2) for every fork-path frame; upstream's bare sends untouched (pre-existing) | §4.3 C1; C-P15 |
| 4 | B-P10 ordered Create → question → Register against W0 §4.3 / §3.4 | accepted: `Register → Create → question → Stream`; Register-failure cell | §4.2 B3 step 2; B-P10, B-P10b |
| 5 | the new question comes from the handler's float64 decode (`handler:166-183`, `:1566-1573`) | accepted: the fork path builds its question map from a `UseNumber` decode of `forkBody` for the row and the frame | §4.2 B3 step 3-4, §4.4; B-P9b |
| 6 | api not on the `chat-stub` network (`compose.go-app.yml:50-53, :72-76`) | accepted: api joins `chat-stub`, recorded under L14 | §4.1 A5, §3.3 step 1, §8.3 |
| 7 | A-P5, A-P7, C-P14 do not bite | accepted: silent-before-first-frame cell; fake stays alive after the retiring terminal; two tokens + untouched control | §5.1 A-P5, A-P7; §5.3 C-P14 |
| 8 | `SuccessWithData` renders `""`; no carrier for the non-stream `rerank_fallback` (`common/http.go:671-691`) | accepted: typed `RouteSuccess{Body}` assembled by concatenation, written with `c.Data`; the [I]s of the previous text resolved | §4.3 C1 non-stream, C4; C-P3, C-P12 |
| 9 | `BotService.pipeline` is `*ChatPipelineService` in the same package (`bot.go:46-52`); test #5 already injects the guard | accepted: the bot calls `s.pipeline.forkGuard`; no second field. The channel service still needs its own field: its `chatSessionSvc.pipeline` is the `chatPipelineRunner` interface (`chat_session.go:58-60`) | §4.2 B4 |
| 10 | "unchanged"/"byte-for-byte" persistence overstated: `updateSessionMessages` re-marshals maps | accepted: reworded to number-preserving, semantically equal; W3 decides on a `RawMessage` path | §4.3 C2, §4.4, §4.5 |
| 11 | retiring terminals kill the only worker; respawn latency unrecorded | accepted | §6.4 R-9 |
| 12 | B-P6 pinned body keys; W0 v2 §6 triggers are effective values (dialog config, dataset rows, message) | accepted: one cell per trigger source, W0 v2 §6 named per code | §5.2 B-P6 |
| 13 | predicate store not injectable; nil `dao.DB` in tests #3/#4 panics; `forkChatDB` lacks the tables | accepted: injectable kb-row reader (default `DBStore{dao.DB}` at call time), nil DB errors by name, tests inject a fake reader or extend `forkChatDB` | §4.2 B2 step 1 |

### 9.1 Review r2 (`review_w2d_design_r2.md`, codex gpt-6.1-sol REVISE / reviewer SHIP WITH FIXES; cap reached, operator: apply and implement)

| # | Finding | Disposition | Section changed |
|---|---|---|---|
| N1 | B2 step (3) and B3's "in place of `pipeline.AsyncChat`" still put the session `Create` (:1226) and the question (:1295) before `Register` | accepted: the fork branch hands off to `forkTurn` at chain step (2) and returns; step (3), `appendSessionMessage`, the model override (:1260-1284), :1295 and :1300 are upstream-only; `forkTurn` does `Register → Create` (re-applying `common.WithSessionID` as :1230-1233) `→ question → Stream` | §4.2 B2 placement paragraph; §4.2 B3 lead sentence and step 3 |
| N2 | `fail`'s `LabError` branch used the bare `sendSSECodedError`; post-stream failures returned through `fail` would go out bare and possibly twice | accepted: one name `sendOrCancel` (:1171-1178) for every fork-path send; `fail`'s `LabError` branch formats the coded envelope and sends via `sendOrCancel`; `forkTurn` sends its own post-stream failure frames and returns `LabError{Sent: true}`, which `fail` does not re-send | §4.2 B2 step 2; §4.3 C1 (send paragraph, failure bullet); C-P15b |
| N3 | A6's `retire` fixture exited 0 after the terminal, so A-P7's mutant could pass by `reap` timing | accepted: the fixture stays alive until killed | §4.1 A6 |
| N4 | keepalive `reset` channel semantics unspecified (blocking signal could hang `onEvent`) | accepted: `reset` buffered(1), non-blocking signal, goroutine exits only on `stop` | §4.3 C1 keepalive bullet; C-P11c |
| N5 | non-stream §6 refusals: `LabError` is not a `CodedError`, so the handler's `errors.As(&codedErr)` branch (:286-293) would miss it → HTTP 500 | accepted: `LabError.Unwrap()` returns its coded error; the handler is unchanged for refusals | §4.2 B2 step 2; B-P4, B-P7 non-stream cells |
