# W2d slice B review r1 (dfce0949c, parent 7a7d5cf5b)

Status: DONE. Reviewer: codex gpt-6-astra (profile: default), every finding re-verified by Claude against the code.
Codex raw output: /tmp/claude-1000/-home-jo-rf-ragflow-go/1a34df31-7f8c-4660-895d-68bf28f95279/scratchpad/codex_w2d_b_r1.out (session scratch).

## Impact checked
- ChatCompletions (service): codegraph callers -> handler ChatSessionHandler.ChatCompletions (stream :266, non-stream :294; one route, router.go:344) and ChatChannelService.HandleIncomingMessage (chat_channel.go:280, forkBody nil). No other production caller.
- HandleIncomingMessage: one caller, channels/bootstrap.go:263 (a closure passed to SetMessageHandler); every platform (discord, telegram, line, whatsapp, feishu, dingtalk, wecom, qqbot) only logs the handler error.
- ChatbotCompletion: guard at bot_completion.go:322-335 precedes the api4_conversation create/persistChatbotQuestion (Codex: CodeGraph + Serena).
- forkGuard: pipeline field read by AsyncChat and now ChatbotCompletion; channel field (new) read by HandleIncomingMessage; NewForkGuard -> AnyForkProfile (SQL IN, collation-matched), no writes.
- forkRoute/forkRefusals/forkTurn: only ChatCompletions -> forkRoute -> forkTurn; writes inside forkTurn after Register: createSessionForCompletion, UpdateByID(history_update).
- route.ParserConfigs (serve + forkTurn), FrameKBs/DelegationFlags (forkTurn only), frameKB/visualGraphEnabled (shared with retrieve; retrieve behaviour equivalent: a spelling mismatch still refuses dataset_id_spelling before Register).
- LabError: built by Refuse/RefuseWith/Failure; read by fail (stream) and handler errors.As(*CodedError) via Unwrap (CodedError has no Is method, so errors.Is(lab, ErrForkChat) is false: no misroute).
- SetForkAnswer: server.go:229-231 only.
- Writers reached: conversation row (createSessionForCompletion), question (UpdateByID history_update), api4_conversation (ChatbotCompletion), channel session (GetOrCreateForChannel). All preceded by the refusals on exact-id inputs; finding 1 is the exception.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High; downgraded: needs a client-stored mis-cased id, and the outcome equals pre-slice behaviour, so an uncovered cell, not a regression) | internal/service/chat_fork.go:84-102 | forkRoute matches rows to dialog ids by exact string; a dialog id spelled differently from the row id (case/accents/trailing space, matched by MySQL collation) is skipped, so an all-fork dialog with such ids gets profiles==0 and runs the upstream path: session row + question written (chat_session.go:1262-1332), then AsyncChat's SQL guard refuses. validateCreateDatasetIDs (chat.go:341-377) stores the client's spelling. | Count Profile over every returned row; if any kbID has no exact row while a returned row carries the profile, refuse by name before any write (dataset_id_spelling, as route.retrieve does) | VERIFIED |
| 2 | Medium | internal/service/chat_fork.go:215 (with handler chat_session.go:240-243) | `"stream": null` -> handler streams (nil *bool => true) while the worker's stream_mode (canonical_answer.py:540, :717-719) reads None as non-stream: §4.3 C1 would send only the end frame and lose final.data. | In forkRefusals refuse (or reject) when the body has `stream` and pyTruthy(body["stream"]) != in.stream, before Register | VERIFIED |
| 3 | Low | internal/service/chat_fork.go:307 | resolveWebSearchProvider accepts brave/exa/firecrawl/linkup/parallel/search1api; the fork's has_web_search_provider (vendor rag/utils/web_search_conn.py:47-59) only tavily/querit/serply/youcom. Such a dialog with internet:true is refused web_search though the fork serves it (without web search). Over-refusal only. | A fork-side predicate mirroring has_web_search_provider | VERIFIED |
| 4 | Low | internal/service/chat_channel.go:266-272 | A fork dialog's channel message now returns the error to the platform handler, which only logs it: the user gets no reply, where before the refusal surfaced as "Sorry, I couldn't process your message right now." | Return the apology text with nil error after logging, as the ChatCompletions error branch does (:296-299) | VERIFIED |
| 5 | Low | internal/service/chat_fork.go:191-206 | decodeNumberList(session.Message/Reference) and encodeNumbers run after Register, the session create and the question write; a failure leaves an orphan question. | Decode/encode session.Message/Reference after the create but before the question UpdateByID (:187), so a decode failure leaves no orphan question | VERIFIED |
| 6 | Low | internal/handler/chat_session.go:169-177 | GetRawData+json.Unmarshal vs ShouldBindJSON (gin v1.12.0 binding/json.go:33-56, single Decoder.Decode): empty body 400 text "EOF" -> "unexpected end of JSON input"; `{...} <trailing value>` was accepted, now 400. Reaches non-fork clients. | Accept as recorded behaviour change (closer to Flask), or decode with json.NewDecoder(bytes.NewReader(body)).Decode to keep gin's semantics | VERIFIED |
| 7 | Low | internal/server/api/server.go:229-231 | Deviation 1: with a fork_sidecar.answer block, every fork turn runs the full worker turn (chat-model calls) and is discarded as turn_relay, leaving a question without answer. Inert while the lab conf has no answer block. | Acceptable on the unpushed branch; make "slice C landed" a merge gate for lab/w2d, or gate SetForkAnswer until C | VERIFIED |

## Verified clean
- Regression vs new: 4 and 6 are regressions this slice introduces; 1 is pre-existing behaviour the slice leaves uncovered; 2, 3, 5, 7 are defects in new code.
- New-session frame: createSessionForCompletion returns the struct with Message = [prologue] and Reference = [] bytes it stored (chat_session.go:1647-1663), so the frame message is [prologue, question] as the row.
- Baseline: go-lab-test.sh ./internal/service/ ./internal/handler/ ./internal/forkanswer/... ./internal/forkquery/route/... ./internal/server/api/... on dfce0949c: all ok.
- Order on exact ids: predicate + refusals precede every write for existing and new sessions (split chain chat_session.go:1244-1261; old else-if equivalence holds since session==nil iff sessionID=="").
- forkTurn: Register before create/question; Release deferred on every return path; UseNumber question map used for both the row (UpdateByID) and the frame; Request = raw body bytes; frame keys = ANSWER.md answer frame; Documents nil; tenants sorted distinct dataset owners; datasets in dialog order; deadline = now+Timeout+WriteMargin, stream ctx = deadline-WriteMargin.
- LabError: Unwrap -> code 102 CodedError (non-stream handler branch); fail's LabError branch uses sendOrCancel and honours Sent.
- Refusal list vs W0 §6 + amendment: reference_metadata and manual meta_data_filter served; auto/semi_auto refused. Deviation 9 correct: _normalize_internet_flag(None) is None (vendor dialog_service.py:273-291).
- Slice C design (§4.3) remains implementable: send, stored, session, token and the error-position carriers are all in place.
- route.go refactor: retrieve behaviour unchanged.

## Pre-existing race (checked)
-race -count=3 -run TestSyncUpsert ./internal/service/document/... on a detached worktree at parent 7a7d5cf5b: FAIL, 2 DATA RACE (TestSyncUpsertInterleavedAttemptsCommitOnePair; document_test.go:114, sync_document.go:86/336, document.go:331). Pre-existing; worktree removed.

## Tests touched / mutants
Spot-checked by overlay (BUILDER_EXTRA, worktree never edited): M1 (predicate skipped for existing session) KILLED by TestChatCompletionsUnservedForkChatRefusesBeforeAnyWrite; M12 (create before Register) KILLED by TestForkTurnOrder + TestForkTurnRegisterFailureWritesNothing; M17a (chatbot guard disabled) KILLED by TestChatbotCompletionRefusesForkChatByName.
No pin covers findings 1, 2, 4, 5.

## Verdict
SHIP WITH FIXES (1, 2 before slice C; 3-5 cheap; 6-7 record or gate).
