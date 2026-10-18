Reviewer: codex gpt-6-astra (profile: default)

Scope: plan_v2.md compared with plan_v1.md (git diff --no-index, commit 8ef8c20be), read against review_plan_v1_r1.md and decisions.md. Round 2 of 2. Codex ran read-only and exited 0. git status afterwards shows only the untracked entries that were already there. I checked Codex's finding at the cited code and added findings 2-4 from my own checks: code reads plus two bounded read-only SELECTs on production that printed key lengths only, never a key.

## Impact checked
CodeGraph is initialized. Codex used CodeGraph explore/callers/node plus Serena find_referencing_symbols (chatPipelineRunner.AsyncChat, ChatCompletions, the channel callback). I re-ran `codegraph callers` myself.
- ChatPipelineService.AsyncChat (chat_pipeline.go:212; fork guard :256-268, the only production use of ErrForkChat, built at :73). Three production callers: chatPipelineRunner.AsyncChat <- ChatSessionService.ChatCompletions (:1517), OpenAIChatCompletions (openai_chat.go:342, method :141), ChatbotCompletion (bot_completion.go:445, method :296). Six tests.
- ChatSessionService.ChatCompletions (:1365). Callers: ChatSessionHandler.ChatCompletions (router POST /chat/completions) and ChatChannelService.HandleIncomingMessage (chat_channel.go:279, call :308; installed as a callback by channels/bootstrap.go:252 startChannel). CLI.ChatCompletions is an HTTP client of the same route. The Python SDK's /chats/{id}/completions is covered by the f3 alias.
- buildSessionPayload (:1234). Five callers: GetSession, CreateSession, UpdateSession, DeleteSessionMessage, UpdateMessageFeedback. It calls formatReferenceChunks (:1341), which calls formatChunks (openai_chat.go:665).
- updateSessionMessages (:2221). Its only caller is ChatCompletions (stream :1540, non-stream :1696). It writes one ConversationHistoryUpdate{Message, QuestionID, Reference, AppendReference:true}.
- ConversationHistoryUpdate / updateConversationHistory (dao/conversation_history.go:51,86): message INSERT at question position+1 and reference row at the same position, in one UpdateByID transaction. Turn start writes only the user message (:1512). initializeReference's placeholder exists only in memory.
- modelEndpoint (route.go ~:735-775, http only, default port 80). Callers: buildConfig and Shell.reachable (:581-583, checks embedding/vision/rerank APIBase against Shell.Endpoints = fork_sidecar.query.endpoints, which is also the worker start frame's allow list).
- Surfaces outside AsyncChat (Codex + me): AgentbotCompletion (bot.go:141) -> RunAgent / runReleasedAgent, guarded by ErrForkRetrieval (retrieval_nlp.go:229, dataset_navigation.go:99). Search/ask goes through AskService.StreamWithOptions. GenerateRelatedQuestions calls the model provider directly.
- Rerank credential path: route.go:534 sets NeedsKey from models.go storedKey (:85-107; any non-empty, non-JSON-dict key counts as keyed). QUERY.md :83-91.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium | plan_v2.md:81, :45, :259; bot.go:141; retrieval_nlp.go:229; fork_profile.go:382 | The route table files "Chatbot / agent bot" under ChatbotCompletion. Agent-bot is AgentbotCompletion -> RunAgent and never reaches AsyncChat, so a refusal placed in ChatbotCompletion never fires for it. A fork dataset in an agent canvas answers ErrForkRetrieval ("fork datasets are retrieved through POST /api/v1/retrieval (Gate Q1)"), not fork_profile_chat. A11's agent-bot check would fail at W7. | Split the row: chatbot = ChatbotCompletion, refused in the caller; agent-bot = unchanged, keeps the agent ErrForkRetrieval contract. Fix A11 and the parking row to match. | VERIFIED (Codex + me) |
| 2 | Medium | plan_v2.md:103-106 (W1), :36 (A2), :158 (W2d config); route.go:534; models.go:85-107; QUERY.md:83-91; production tenant_model_instance of tenant_model 2c38846c... | The production rerank instance has a non-empty api_key (length 1, read-only SELECT). Copied exactly per A2 it makes keyed=true, so Go sends needs_key:true. With no /run/secrets/rerank-model-api-key mounted, every reranked fork retrieval is refused rerank_model_key. W1 mounts only the chat key. The answer worker also needs the rerank key, and QUERY.md says that secret is "readable in query mode only", so answer mode needs its own read admission in canonical_bootstrap. | W1: mount the rerank key secret in the api, or record a keyless lab enrollment as a deliberate deviation from A2. Add a reranked retrieval to W1's verification. W0/W2b: answer mode reads the chat and rerank keys (canonical_bootstrap _MODE_READS). | VERIFIED (code + production key length) |
| 3 | Low | plan_v2.md:43 (A9), :178 (W3), :84 (W0 rule); RFC :29; chat_session.go:1626-1675, :1595-1623 | RFC :29 says Go rechecks "before accepting the terminal event". The plan says only "before persisting". The stream path forwards deltas live and sends the final event (with reference) from the same loop, and nothing says what the client receives when the recheck fails. An implementation could skip the save and still send the final event with citations to a revoked user. | W0 persistence rule and A9: on a failed recheck, withhold the final event and its reference, send a named error, persist nothing. Deltas already streamed are a recorded property of streaming. | VERIFIED (text and code); pre-existing in v1 |
| 4 | Low | plan_v2.md:286 vs :297-298 | The critical path orders W3 -> W4, but the sessions run W4 in S3 before W3 in S4 (same as v1). This is harmless only if W4 does not depend on the W3 persistence rule. W4's final-event handling and W3's save sit in the same stream loop (chat_session.go:1530-1623). | State that W4 and W3 are designed together in W0 (one stream-loop rewrite), or move W4 into S4. | VERIFIED; pre-existing in v1 |

## Round-1 resolution
#1 resolved (f3b, both renderers, totals, S6b). #2 resolved (reload path in W3 and A6). #3 resolved for every real AsyncChat caller; the new agent-bot row is wrong (finding 1). #4 resolved: updateSessionMessages already writes message and reference in one transaction, and the non-stream path already stores the final answer (accumulateNonStreamAnswer resets on Final, :1728-1734), so the rule only changes the stream path's content and is consistent with ConversationHistoryUpdate (the INSERT at question+1 also makes "one call" mandatory). #5, #6, #7, #9, #11-#14 resolved. #8 resolved for reach (the endpoint list feeds both Shell.reachable and the start frame; QUERY.md allows up to 16 configurable entries; the http-only rule is unchanged); the credential side is finding 2. #10: measurement-gated by design.

## Verified clean
- §4 arithmetic: low 179, high 316; lean 171-302 (minus 8-14).
- f3b dependencies: S6b waits for S5 (f1) and S4 (W3).
- No other production path reaches AsyncChat or ChatCompletions for a fork chat. The CLI goes through the HTTP route; agents, search/ask and related questions run elsewhere under their own guards.
- Refusal in HandleIncomingMessage before ChatCompletions avoids the turn-start user-message write (:1512).

## Tests touched
None. Plan review, read-only. Codex made no edits.

## Remaining risk
- Finding 1: regression introduced by v2 (new route-table row).
- Finding 2: pre-existing gap in v1 (no rerank credential), made blocking by v2's #8 fix, which now lets reranked retrievals through the endpoint check.
- Findings 3, 4: pre-existing in v1.
- Pre-existing code defects that the plan schedules (lossy chunksFormat/formatChunks, stream delta persistence): the plan names them, nothing fixes them yet.
- Measurements still open: answer-worker RSS, gateway shape count, production turn latency.

## Verdict
ACCEPT WITH CHANGES. No Highs. Findings 1 and 2 are text changes in W0/W1/A2/A11; findings 3 and 4 can go into the W0 design brief. No further review round is needed for these.
