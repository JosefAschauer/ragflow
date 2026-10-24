# W2d slice B — implementation note

Worktree `/home/jo/rf/ragflow_go-w2d`, branch `lab/w2d`, parent `7a7d5cf5b` (slice A + its review fix), 2026-10-23.
Design: `w2d_design.md` §4.2 (B1-B5), §4.1 A4 (`SetForkAnswer`), §5.2 (B-pins), §2 (fates, writers), §9/§9.1 dispositions
(binding: N1 split chain with hand-off at step (2); r1 #4 Register → Create → question → Stream; r1 #5 UseNumber
question map; N5 `LabError.Unwrap`; N2 `fail`'s LabError branch via `sendOrCancel` and `Sent` skip; r1 #13 injectable
kb-row reader; r1 #9 chatbot via `s.pipeline.forkGuard`, channel with its own guard field). Slice C (stream loop,
persistence, keepalive) and slice L (docs) are not in this commit. Nothing deployed; no container touched;
`vision_sidecar/` unchanged.

## Impact checked (before any edit)

CodeGraph CLI in the worktree (`codegraph callers|impact`); Serena is not exposed to the implementing agent (the CLI
only starts servers), so method values were checked by grep (`\.forkGuard\b`, `ChatCompletions\b` outside `func`
declarations): direct calls only, no method values.

| Symbol | Callers | Change |
|---|---|---|
| `ChatSessionService.ChatCompletions` (`service/chat_session.go:1149`) | `handler/chat_session.go:258, :285`; `chat_channel.go:267`; tests `chat_session_test.go:1006, 1068, 1097, 1135, 1218, 1318, 1841`, `chat_fork_test.go` (3) | new last parameter `forkBody json.RawMessage`; chain split; `fail` LabError branch; hand-off to `forkTurn` |
| `ChatSessionHandler.ChatCompletions` (`handler/chat_session.go:158`) | `router.go:344` via `Setup`; `handler/chat_session_test.go:78` | raw body read once, map decoded from it, bytes passed on |
| `ChatChannelService.HandleIncomingMessage` (`chat_channel.go:238`) | `channels/bootstrap.go:252` | guard after the dialog read, before `GetOrCreateForChannel`; passes `nil` |
| `NewChatChannelService` (`chat_channel.go:38`) | `server.go:112`, `handler/chat_channel.go:46`, 7 tests | wires `forkGuard` |
| `BotService.ChatbotCompletion` (`bot_completion.go:296`) | `handler/bot.go:50`; `chat_fork_test.go:155` | `s.pipeline.forkGuard` before the session branch |
| `dao.ErrForkChat` (`fork_profile.go:385`) | `chat_pipeline.go:73`, `chat_session.go:1162-1163`, `chat_fork_test.go` | text only |
| `createSessionForCompletion`, `normalizeCompletionMessages`, `sendSSECodedError`, `updateSessionMessages` | `ChatCompletions` only | unchanged (`forkTurn` adds a second caller of `createSessionForCompletion`; the coded-frame envelope is shared) |
| `route.Shell.retrieve` kb/frame loop (`route.go:600-632`), `serve`'s parser_config parse (`:347-362`) | `serve`/`retrieve` only | moved into exported `ParserConfigs`, `FrameKBs`, `DelegationFlags`, `RefusalCode` (goldens pin behaviour) |
| `startForkAnswer` (`server/api/fork_answer.go`) | `server.go:221`; `fork_answer_test.go` | returns the service for `SetForkAnswer` |
| `ChatPipelineService.forkGuard` | `NewChatPipelineService`, `SetForkGuard`, `AsyncChat`, tests | unchanged; read by the bot |

Writers reached by the new guards (design §2.3), each in scope: `createSessionForCompletion` (`Create`), the question
`UpdateByID`, `updateSessionMessages` (slice C's writer); chatbot `api4ConversationDAO.Create`, `persistChatbotQuestion`,
`persistChatbotTurn`; channel `GetOrCreateForChannel` → `Create`. Every refusal precedes every one of them.

## Shape table (input shape × code path, one pin per cell)

Fixtures: `fakeSessionStore` (records `Create`/`UpdateByID`), a fake kb-row reader, a fake registry (records
`Register`/`Release`, can fail), a fake `Answerer` (records the frame and the stream ctx deadline), a shared order log.

| Pin | Input shape | Path | Expected | Test |
|---|---|---|---|---|
| B-P1 | fork dialog, `forkBody == nil` × {existing session, new session} × {stream, non-stream} | predicate `served` false | `ErrForkChat`; stream: one coded frame; no `Create`, no `UpdateByID`, pipeline never called | `TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite` |
| B-P1 | fork dialog, `forkBody` set, no `Answerer` × {stream, non-stream} | answer off | same | same test (`answer off` cells) |
| B-P2 | non-fork rows, `forkBody` set | predicate | upstream path: pipeline called, question written, answerer untouched | `TestChatCompletionsNonForkDatasetsKeepTheUpstreamPath` |
| B-P2 | dialog kb id without a row, no fork row | predicate | upstream | same test |
| B-P3 | mixed rows (one fork, one not; one fork, one missing) | predicate | `lab refused fork_profile`, no write | `TestChatCompletionsMixedDatasetsRefuseForkProfile` |
| B-P4 | `question` + `messages`, stream and non-stream | §6 | `question_and_messages`; stream: one code-102 frame with the lab text, never `**ERROR**`; non-stream: `errors.As` CodedError 102 | `TestForkRefusals/question_and_messages` |
| B-P4 (handler) | same body through `ChatSessionHandler.ChatCompletions`, `stream:false`, real sqlite `dao.DB` | handler → service → `Unwrap` | HTTP 200 `{"code":102,"message":"lab refused question_and_messages: …"}`; 0 `conversation` rows | `handler.TestChatCompletionsForkRefusalAnswersCode102` |
| B-P5 | `store_history: "no"`, `store_history_messages: false`, `pass_all_history: 1`, `pass_all_history_messages: "on"` | flag rule | `no_store_history` ×2, `pass_all_history` ×2, no write | `TestForkRefusals/flags*` |
| B-P6 | body `llm_id` | §6 | `chat_model_override` | `TestForkRefusals` |
| B-P6 | prompt_config `tts`, `use_kg`, `keyword`, `cross_languages`, `toc_enhance` truthy | §6 config source | each its code | same |
| B-P6 | body `reasoning: "0"`; dialog `prompt_config.reasoning: true` with no body key; dialog `reasoning: "0"` (served control) | §6 | `reasoning` ×2; control served | same |
| B-P6 | body `internet: 1` with a configured provider; provider configured, no body key (served control) | §6 | `web_search`; control served | same |
| B-P6 | row parser_config `field_map` non-empty | §6 row source | `sql_retrieval` | same |
| B-P6 | row parser_config `tag_kb_ids` | §6 row source | `tag_kb_ids` | same |
| B-P6 | last message `files`; `files` top-level with `question` | §6 message source | `attachments` | same |
| B-P6 | llm_setting `vision_rerank_id`; `tenant_vision_rerank_id` | §6 | `vision_rerank` | same |
| B-P6 | dialog `meta_data_filter` method `auto`, `semi_auto`; `manual` (served) | §6 | `meta_data_filter_auto` ×2; manual served | same |
| B-P6 | body `reference_metadata: {"include": true}` (served) | §6 amendment | served | same |
| B-P6 | row parser_config `visual_graph_harvest: true` | §6 row source | `visual_graph_harvest` | same |
| B-P7 | `messages` item without `content`; invalid earlier item with a valid last item; stream and non-stream | §4.1 | `invalid_messages` with the fork's text; no write | `TestForkRefusals/invalid_messages*` |
| B-P7 | last item without `role` | normalizer | Go's text, no write | `TestForkRefusals/last_without_role` |
| B-P7 | scalar item (through the handler) | handler bind | 400 before the service | handler test |
| B-P8 | body with `thinking`, `temperature`, prompt parameter `9007199254740993`, option-like key | frame | `Request` equals the client's bytes | `TestForkTurnFrame` |
| B-P9 | stored message with an int > 2^53, reference with fork fields | frame `Conversation` | digits and fields intact | `TestForkTurnFrame` |
| B-P9b | new user message with an int > 2^53 | question row and frame `message[-1]` | digits intact in both | `TestForkTurnFrame` |
| B-P10 | new session | order | `Register → Create → UpdateByID → Stream`; frame `session_id` = new id; message ends with the question; `Release` after | `TestForkTurnOrder` |
| B-P10b | `Register` fails | order | `lab failure delegation`; no `Create`, no `UpdateByID` | `TestForkTurnRegisterFailureWritesNothing` |
| B-P11 | `doc_ids` in body and `messages[-1]` | delegation | `Documents == nil`; frame without `documents` | `TestForkTurnDelegation` |
| B-P12 | two datasets of two tenants, one vision + visual graph | delegation | sorted distinct tenants, dialog-order datasets, flags, kbs parser_config | `TestForkTurnDelegation` |
| B-P13 | `Register` deadline | delegation | `now + Timeout + WriteMargin`; stream ctx deadline `now + Timeout` | `TestForkTurnDelegation` |
| B-P14 | chatbot over a fork dataset without `session_id` | caller | code 102 `ErrForkChat`; 0 `api4_conversation`, 0 message rows | `TestChatbotCompletionRefusesForkChatByName` |
| B-P14 | channel first message over a fork dialog | caller | `ErrForkChat` before `GetOrCreateForChannel`; no `Create` | `TestChannelMessageRefusesForkChatBeforeTheSession` |
| B-P15 | OpenAI route, both modes | backstop | HTTP 200 code 102, new text | existing `TestOpenAIChatCompletionsRefusesForkChatByName` |
| B-P16 | `AsyncChat` over fork datasets | backstop | refused before any model | existing #1, #2 |

Decisions the code forced (recorded):
- A dialog kb id with no `knowledgebase` row at all counts as a non-fork dataset: with a fork row beside it the turn is
  refused `fork_profile`, without one it stays upstream (mixed detection iterates `dialog.kb_ids`, not only rows).
- `web_search`'s "config-enabled, no body key" cell is a served control: `_should_use_web_search` needs the request's
  `internet` to normalise to true (`dialog_service.py:272-290`).
- `reasoning` follows W0 v2 §6 as written (body key present and truthy, `"0"` included → refused; else
  `prompt_config.reasoning` truthy and not `"0"`), stricter than `rag_agent` (`dialog_service.py:4956`).
- `metadata_condition` in the body is not refused: `async_chat` passes `None` for it (`dialog_service.py:1282`).
- A scalar `messages` item cannot reach the service (`[]map[string]interface{}` bind): handler 400.

## Files changed

| File | Change |
|---|---|
| `internal/forkquery/route/datasets.go` (new) | `ParserConfigs`, `FrameKBs`, `frameKB`, `DelegationFlags`, `visualGraphEnabled`, `RefusalCode` |
| `internal/forkquery/route/route.go` | `serve` calls `ParserConfigs`; `retrieve` calls `frameKB` per row and `visualGraphEnabled` (same behaviour, goldens green) |
| `internal/forkanswer/laberror.go` (new), `laberror_test.go` | `LabError{Refusal, Code, Sent}` with `Error`/`Coded`/`Unwrap`, `Refuse`/`RefuseWith`/`Failure`, the chat path's refusal and failure codes and reasons, `Delegations`, `Service{Answerer, Delegations, Timeout, Now}` with `Clock`/`Deadline`/`StreamContext` |
| `internal/dao/fork_profile.go` | `ErrForkChat` text (§2.2) |
| `internal/service/chat_fork.go` (new) | `forkKBReader`, `SetForkAnswer`, `dialogKBIDs`, `forkRoute` (predicate), `forkTurn`, `forkRefusals` and helpers (`forkBoolFlag`, `pyTruthy`, `forkMessagesRefusal`, `forkAttachments`, `forkRowFlag`), `forkQuestion`, UseNumber decode/encode helpers |
| `internal/service/chat_session.go` | `forkKBs`/`forkAnswer` fields; `ChatCompletions(..., forkBody json.RawMessage)`; `sendOrCancel` declared before `fail`; `fail`'s LabError branch (ctx-aware send, `Sent` skip); the session chain split with the hand-off at step (2); `codedSSEFrame` shared with `sendSSECodedError` |
| `internal/service/chat_pipeline.go` | comments only (the guard is the backstop) |
| `internal/service/bot_completion.go` | `s.pipeline.forkGuard` after the dialog load, before the session branch (nil-checked) |
| `internal/service/chat_channel.go` | `forkGuard` field wired in `NewChatChannelService`; called after the dialog read, before `GetOrCreateForChannel`; `ChatCompletions(..., nil)` |
| `internal/handler/chat_session.go` | `GetRawData` once, `json.Unmarshal` into the map, `json.RawMessage(body)` at both service calls |
| `internal/server/api/fork_answer.go`, `server.go`, `fork_answer_test.go` | `startForkAnswer` returns `*forkanswer.Service` (nil when off); `server.go` calls `SetForkAnswer` (closes slice A deviation 1) |
| `internal/service/chat_fork_test.go` | rewritten: #1, #2, #5 (row counts), #6 kept; #3/#4 replaced by B-P1..B-P13 and the channel pin (fates per design §2.1) |
| `internal/service/chat_session_test.go` | seven call sites gain the trailing `nil` |
| `internal/handler/chat_fork_test.go` (new) | B-P4 through the handler on sqlite (code 102, 0 `conversation` rows); scalar `messages` item → 400 |

## What slice B leaves for slice C (interfaces)

- `forkTurn` (`chat_fork.go`) ends after `answer.Answerer.Stream(streamCtx, frame, onEvent)` with a no-op `onEvent`
  and returns `forkanswer.Failure(forkanswer.FailRelay)` (`"lab failure turn_relay: the answer relay is not implemented
  yet (W2d slice C)"`): the stream path sends it as the coded frame through `fail`'s LabError branch, the non-stream
  path answers code 102. C replaces that tail with C1-C5: the `onEvent` relay through `in.send` (the `sendOrCancel` of
  `ChatCompletions`, passed in `forkTurnInput.send`), the keepalive goroutine, `Refused(token)` after the terminal
  (`Delegations.Refused` is already on the `forkanswer.Delegations` interface), persistence via `updateSessionMessages`
  with the UseNumber-decoded `persist`, the end frame / `RouteSuccess` / `RouteError`, and post-stream failures as
  `*LabError{Sent: true}` (the `Sent` field and `fail`'s skip exist). Pool errors map to `forkanswer.Fail*` (the Q1 codes,
  `laberror.go`); `FailRelay` goes away with C.
- `forkTurnInput.stream` is `stream && streamChan != nil`; `in.send` is only valid in that case.
- The handler is unchanged for C's non-stream carrier: C adds the `errors.As(err, &routeSuccess)` arm before the
  `CodedError` branch (design C1).
- `forkanswer.Service.Now` is the injectable clock (B-P13); C's keepalive interval needs its own injectable field.
- `fail`'s `LabError.Sent` skip has **no pin in B**: nothing sets `Sent` yet, so an "ignore `Sent`" mutant would
  survive today. M5c proves only that the branch exists and routes through `sendOrCancel`. C-P15b (design §5.3) is
  the pin, when `forkTurn` first returns `*LabError{Sent: true}`.
- `server.go` wires `SetForkAnswer` when `fork_sidecar.answer` is on, so **a configured `answer` block routes real fork
  turns into the half loop above** (they fail loud as `turn_relay` after the worker ran the turn). The lab conf has no
  `answer` block (slice A deviation 6), so this is inert until C lands and the block is added.

## Deviations from the design (slice B)

1. `forkTurn`'s tail is the `FailRelay` placeholder (above); the design's B3 step 5 only pins the frame and the order.
2. `route.FrameKBs` takes the rows in dialog order (the predicate reorders the store's primary-key rows by
   `dialog.kb_ids`); `retrieve` keeps its own loop (missing-row handling) and shares `frameKB` and `visualGraphEnabled`
   with it rather than calling `FrameKBs`/`DelegationFlags` (its `vision` is the plan's, not the parser_config flag).
3. No exported `SetForkKBs`: the reader is set through the unexported field in package tests; the handler test uses the
   real `route.DBStore` on sqlite. The design's "set like `SetForkGuard`" is met by `SetForkAnswer` only.
4. `fork_profile` for a mixed set is decided in the predicate (before the message checks), so it precedes
   `invalid_messages`/`question_and_messages` in the order; the design's §6 list puts it fourth. Every refusal still
   precedes every write.
5. `forkanswer` owns its own reason texts (chat wording); the route's tables stay private and query-worded. Shared
   codes reuse the route's constants.
6. A refusal of the frame's `kbs` build (`parser_config`, `fork_profile` from an unparsable stored config) is mapped
   through `route.RefusalCode` into a `LabError` (the route's `labError` is private).
7. `metadata_condition` in the body is not refused (inert on the chat route); W0 §6 does not list it either, the
   design's B2 step 2 mentions it beside the served `reference_metadata`.
8. The W0 L30/L37 text and `go_lab_rebase_prompt.md:1617` still quote the old `ErrForkChat` text: slice L.
9. B-P6's `web_search` "config-enabled with no body key" cell is pinned as **served**, not as a refusal: the fork's
   `_should_use_web_search(prompt_config, kwargs.get("internet"))` needs the request's `internet` to normalise to
   true, and `_normalize_internet_flag(None)` is `None` (`dialog_service.py:272-290`); the design's B-P6 row listed the
   cell under the refusals. The body-key cell with a configured provider refuses (`web_search`).

## Commit

`143f33ad4` on `lab/w2d` (parent `7a7d5cf5b`): `feat(lab): W2d slice B — fork chat branch, refusals at callers, turn start`.
17 files, 5 new. Nothing pushed, no container touched, `vision_sidecar/` unchanged; this note lives in the main
checkout's audit directory and is not part of the commit.

## Commands and results

All from the worktree with `LAB_RUNTIME_VISION=/home/jo/rf/ragflow_go/.runtime/vision GO_LAB_BUILD=/home/jo/rf/ragflow-go-lab/build-rc2`.

| Command | Result |
|---|---|
| `bash docker/go-lab-test.sh ./internal/service/... ./internal/handler/... ./internal/forkquery/route/...` (baseline at `7a7d5cf5b`) | exit 0, every package `ok` (23.7 s, cached) |
| `bash docker/go-lab-test.sh ./internal/forkquery/route/...` (after the helper extraction, before anything else) | exit 0, `ok ragflow/internal/forkquery/route` |
| `bash docker/go-lab-test.sh -v ./internal/service/ ./internal/handler/ ./internal/forkanswer/... ./internal/server/api/...` | `ok service 5.224s`, `ok handler 0.968s`, `ok forkanswer 0.013s`, `ok server/api 0.030s`; every fork pin PASS (first run had two test-side mistakes: an escaped `<` literal and a byte comparison of the compact key-sorted `parser_config`; both fixed in the test, no code change) |
| `bash docker/go-lab-test.sh -race -v ./internal/service/... ./internal/handler/... ./internal/forkanswer/... ./internal/forkquery/route/... ./internal/server/api/...` | 2263 `--- PASS`, 2 `--- FAIL`, 1 SKIP; `ok service 89.145s`, `ok service/chunk 8.311s`, `ok service/dataset 84.375s`, **`FAIL service/document 124.303s`** (`TestSyncUpsertInterleavedAttemptsCommitOnePair`, `TestSyncUpsertSupersedingClearFollowsTheCommit`, two `WARNING: DATA RACE` whose frames are all `document/document_test.go:114`, `sync_document_test.go`, `sync_document.go`, `document.go:331`), `ok service/file`, `graph`, `nav`, `nlp`, `wikisearch`, `ok handler 10.440s`, `ok handler/components_testpkg`, `ok forkanswer 1.116s`, `ok forkquery/route 128.503s`, `ok server/api 1.163s`. The document package is untouched by this diff (`git diff 7a7d5cf5b --name-only -- internal/service/document` is empty); the race is in that package's test doubles under `-race` and pre-exists (unrelated finding, not fixed) |
| mutants (below), each as a read-only `BUILDER_EXTRA` overlay with `-run <Test>`; the worktree never edited | 48 of 48 killed |
| `bash build.sh --go` in `ragflow-go-lab-builder:local` (build-rc2 caches, `bin` mounted from the scratchpad, never `build/bin`) | both binaries built; `readelf -p .comment`: `Linker: Ubuntu LLD 20.1.8`; `ragflow_server --help` and `--api --help` print their usage (exit 1, the documented help exit) |
| `gofmt -l internal/` | clean |
| `grep -rn "Gate Q2\|served from Gate" internal/ --include='*.go'` | no match (tests included) |
| `bash docker/go-lab-test.sh ./internal/dao/...` | `ok ragflow/internal/dao 1.023s`, `ok ragflow/internal/dao/transaction 0.003s` |

## Mutants (mutant → failing test)

| # | Pin | Mutant | Result |
|---|---|---|---|
| M1 | B-P1 existing | predicate skipped for an existing session (the old else-if arm) | KILLED `TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite/*existing*` |
| M2 | B-P1 answer off | answer workers off → upstream path | KILLED `…/answer_off_*` |
| M3 | B-P2 | `profiles == 0` no longer upstream | KILLED `TestChatCompletionsNonForkDatasetsKeepTheUpstreamPath/*` |
| M4 | B-P3 | mixed set treated as all-fork | KILLED `TestChatCompletionsMixedDatasetsRefuseForkProfile/*` |
| M5 | B-P4 | `question_and_messages` dropped | KILLED `TestForkRefusals/question_and_messages*` |
| M5b | B-P4 (N5) | `LabError.Unwrap` removed | KILLED `TestForkRefusals/question_and_messages_non-stream` |
| M5b-h | B-P4 handler (N5) | same, through the handler | KILLED `TestChatCompletionsForkRefusalAnswersCode102` |
| M5c | B-P4b (N2) | `fail`'s LabError branch disabled (→ 500 `**ERROR**` frame) | KILLED `TestForkRefusals/question_and_messages_stream` |
| M6a | B-P5 | string flags by plain non-emptiness | KILLED `TestForkRefusals/flag_store_history_no_*` |
| M6b | B-P5 | alias names ignored | KILLED `…/flag_pass_all_history_1_*`, `…/flag_store_history_no_*` |
| M7a-f | B-P6 | each of `chat_model_override`, `tts`, `use_kg`, `keyword`, `cross_languages`, `toc_enhance` dropped | KILLED by its own cell (both modes) |
| M7g | B-P6 | reasoning from body keys only | KILLED `…/reasoning_config_*` |
| M7g2 | B-P6 | body `reasoning: "0"` served | KILLED `…/reasoning_body_0_string_*` |
| M7h-k | B-P6 | `web_search`, `sql_retrieval`, `tag_kb_ids`, `attachments` dropped | KILLED by its own cell |
| M7k2 | B-P6 | top-level `files` with `question` not an attachment | KILLED `…/attachments_question_files_*` |
| M7l | B-P6 | `vision_rerank` dropped | KILLED `…/vision_rerank_*` (4 cells) |
| M7m | B-P6 | `auto`/`semi_auto` served | KILLED `…/meta_data_filter_auto_*`, `…/semi_auto_*` |
| M7m2 | B-P6 | `manual` refused | KILLED `…/meta_data_filter_manual_served_*` |
| M7n | B-P6 | `reference_metadata` refused | KILLED `…/reference_metadata_served_*` |
| M7o | B-P6 | `visual_graph_harvest` dropped | KILLED `…/visual_graph_harvest_*` |
| M7p | B-P6 | route refusals not mapped to `LabError` | KILLED `…/parser_config_*` (4 cells) |
| M8 | B-P7 | last item checked only | KILLED `…/invalid_messages_earlier_item_*` |
| M8b | B-P7 | `content` not checked | KILLED `…/invalid_messages_*` |
| M9 | B-P8 | `Request` re-encoded from the decoded map | KILLED `TestForkTurnFrame` |
| M10 | B-P9 | stored row decoded without UseNumber | KILLED `TestForkTurnFrame` |
| M11 | B-P9b | question map from a float64 decode | KILLED `TestForkTurnFrame` |
| M12 | B-P10, B-P10b | session Create before Register | KILLED `TestForkTurnOrder`, `TestForkTurnRegisterFailureWritesNothing` |
| M12b | B-P10 | frame `session_id` not the created id | KILLED `TestForkTurnOrder` |
| M12c | B-P10 | `Release` not deferred | KILLED `TestForkTurnOrder` |
| M14 | B-P11 | `Documents` derived from `doc_ids` | KILLED `TestForkTurnDelegation` |
| M15a | B-P12 | flags not from parser_config | KILLED `TestForkTurnDelegation` |
| M15b | B-P12 | tenants unsorted (reversed) | KILLED `TestForkTurnDelegation` |
| M15c | B-P12 | datasets in primary-key order | KILLED `TestForkTurnDelegation` |
| M16a | B-P13 | deadline = timeout (no margin) | KILLED `TestForkTurnDelegation` |
| M16b | B-P13 | stream ctx = delegation deadline | KILLED `TestForkTurnDelegation` |
| M17a | B-P14 chatbot | guard disabled (AsyncChat's fires after the writes) | KILLED `TestChatbotCompletionRefusesForkChatByName` (row counts) |
| M17b | B-P14 channel | guard disabled | KILLED `TestChannelMessageRefusesForkChatBeforeTheSession` |
| M18 | B-P16 | `AsyncChat` guard removed | KILLED `TestAsyncChatRefusesForkProfileChats`, `TestAgenticChatIsRefusedBeforeTheAgent/*` |
| M19 | B1 | handler passes `nil` forkBody | KILLED `TestChatCompletionsForkRefusalAnswersCode102` |
| M22 | r1 #13 | nil `dao.DB` not refused by name | KILLED `TestForkRouteWithoutDatabaseErrorsByName` |

B-P15 has no mutant (existing test, text follows `dao.ErrForkChat`). Two first-attempt mutants (M7l, M7m) did not
compile (unused variables) and were re-run as compiling variants.

## Open risks

- `forkTurn`'s `FailRelay` tail: with `fork_sidecar.answer` configured, a fork turn runs in the worker and then fails
  loud as `turn_relay`; inert until the conf block exists (slice A deviation 6). Slice C removes it.
- `-race` on `internal/service/document` fails on two pre-existing sync-upsert test races (above); not this diff's.
- `route.FrameKBs`/`DelegationFlags` have no caller besides the chat branch; `retrieve` shares `frameKB` and
  `visualGraphEnabled` only. The Q1 goldens pin the shared pieces; B-P12 pins the exported pair.
- The handler decodes the map with `json.Unmarshal` instead of `ShouldBindJSON`: a malformed body's 400 text is
  `encoding/json`'s (same class; no test asserted gin's text).
- Slice L still owes the L30/L37 texts and `go_lab_rebase_prompt.md:1617` (old `ErrForkChat` text quoted there).

## Review r1 fixes (`review_w2d_sliceB_r1.md`, codex gpt-6-astra SHIP WITH FIXES; dispositions by the main session)

Impact: the same callers as above (`forkRoute`/`forkRefusals`/`forkTurn` reached only from `ChatCompletions`;
`HandleIncomingMessage` from `channels/bootstrap.go`; the handler from `router.go:344`). Every fix precedes the writes it
guards; no new writer.

| # | Finding | Fix | Pin |
|---|---|---|---|
| 1 | a dialog id matched by collation only (case, accents, trailing space) was skipped, so an all-fork dialog ran the upstream path and wrote the question before `AsyncChat`'s guard | `forkRoute` counts profiles over every returned row; a returned row no dialog id spells exactly is refused `dataset_id_spelling` (the route's code) before any write; unserved stays `ErrForkChat` | `TestChatCompletionsMisspelledDatasetIDRefusesBeforeAnyWrite` (served both modes, unserved, exact + mis-cased pair) |
| 2 | `"stream": null`: the handler streams (nil `*bool`), the worker's `stream_mode` reads `bool(None)` = non-stream (`canonical_answer.py:540`, `:717-719`) | `forkRefusals` refuses `stream_flag` when the body has `stream` and its Python truth value differs from the turn's mode | `TestForkRefusalsStreamFlag`: null/true, false/true, true/false refused; null/false, false/false, true/true and no key served |
| 3 | `resolveWebSearchProvider` admits brave/exa/firecrawl/linkup/parallel/search1api, which the fork's `has_web_search_provider` does not know (`web_search_conn.py:47-59`: youcom keyless; tavily, querit, serply with key) | `forkHasWebSearchProvider` mirrors the fork | `TestForkRefusals/web_search_*`: querit + key and youcom refused; brave + key and tavily without key served |
| 4 | the channel refusal returned an error the platform handlers only log: no reply | after logging, the apology text with a nil error, as the completion's error branch | `TestChannelMessageRefusesForkChatBeforeTheSession` asserts the reply and still no `Create` |
| 5 | the stored row was decoded after the question write: a failure left an orphan question | decode/encode `session.Message`/`Reference` (and the frame's message) before the question `UpdateByID` | `TestForkTurnUnreadableRowWritesNoQuestion` (message, reference): error by name, no `UpdateByID`, no frame, delegation released |
| 6 | `json.Unmarshal` of the raw body changed gin's bind semantics for every client (empty body text, trailing value) | one `Decoder.Decode` over the bytes, as gin's `binding/json.go` | handler test: empty body → 400 `"EOF"`; `{…} 7` → reaches the fork branch (code 102 lab refusal) |
| 7 | `SetForkAnswer` wired before slice C: a configured `answer` block would run full worker turns and discard them as `turn_relay` | no code change; **slice C landing is a merge gate for `lab/w2d`** (recorded here and in the hand-back) | — |

| Mutant | Result |
|---|---|
| F1 spelling refusal removed | KILLED `TestChatCompletionsMisspelledDatasetIDRefusesBeforeAnyWrite` |
| F1b profiles counted over matched rows only (the old predicate) | KILLED `TestChatCompletionsMisspelledDatasetIDRefusesBeforeAnyWrite` |
| F2 stream-flag check removed | KILLED `TestForkRefusalsStreamFlag/{null_stream,false_stream,true_non-stream}` |
| F3 upstream provider set (`resolveWebSearchProvider`) | KILLED `TestForkRefusals/web_search_brave_unknown_to_the_fork_served_*` |
| F3b keyless youcom dropped | KILLED `TestForkRefusals/web_search_youcom_keyless_*` |
| F4 channel returns the error | KILLED `TestChannelMessageRefusesForkChatBeforeTheSession` |
| F5 question written before the row decode | KILLED `TestForkTurnUnreadableRowWritesNoQuestion/{message,reference}` |
| F6 `json.Unmarshal` instead of one `Decode` | KILLED `TestChatCompletionsForkRefusalAnswersCode102` (first variant did not compile: unused import; re-run with a compiling one) |

Plain run after the fixes: `ok ragflow/internal/service 5.528s`, `ok ragflow/internal/handler 1.053s`, `ok ragflow/internal/forkanswer 0.021s`,
`ok ragflow/internal/server/api 0.036s`, `ok ragflow/internal/forkquery/route 10.345s`, `ok ragflow/internal/dao 1.221s`,
`ok ragflow/internal/dao/transaction 0.009s`; `gofmt -l internal/` clean.

Commit `416a8675a` on `lab/w2d` (`fix(lab): W2d slice B review r1 — …`, on `dfce0949c`, the slice B commit with its
trailer amended by the main session). `-race` after the fixes (`./internal/service/ ./internal/handler/ ./internal/forkanswer/...
./internal/forkquery/route/... ./internal/server/api/... ./internal/dao/...`; the pre-existing `service/document` race is
registered by the main session and excluded): exit 0, `ok ragflow/internal/service 84.391s`, `ok ragflow/internal/handler 9.525s`,
`ok ragflow/internal/forkanswer 1.060s`, `ok ragflow/internal/forkquery/route 123.415s`, `ok ragflow/internal/server/api 1.121s`,
`ok ragflow/internal/dao 14.602s`, `ok ragflow/internal/dao/transaction 1.017s`. No mutant left in the tree (`git status` clean
but for `.codegraph/`, `.serena/`).
