# RC-258 client tools refusal: review round 1

Reviewer: codex gpt-6.2-sol (profile: default; binary 0.172.0), findings verified in-model.
Scope: uncommitted `git diff` in /home/jo/rf/ragflow_go-rc258 (laberror.go, laberror_test.go, chat_fork.go, chat_fork_test.go). Codex left the tree unchanged (git status: only the 4 files + untracked .codegraph/.serena/audit dir).

## Impact checked (codegraph CLI in ragflow_go-rc258; Codex ran impact/callers/callees independently)
- forkRefusals: 1 caller, ChatSessionService.forkTurn (internal/service/chat_fork.go:163).
- forkTurn: 1 caller, ChatSessionService.ChatCompletions (internal/service/chat_session.go:1274), after forkRoute (:1269). Steps before it are reads (permission checks, GetDialogWithColumnTexts, session GetByID).
- AnswerFrame.Request: one production builder, chat_fork.go:239 (`Request: in.body`).
- forkBody: only from ChatSessionHandler.ChatCompletions (internal/handler/chat_session.go:170, c.GetRawData), route POST /completions (router.go:346). The channel entry passes no body, so forkRoute returns dao.ErrForkChat (chat_fork.go:113-114).
- OpenAI-compatible route (internal/service/openai_chat.go:142) goes to pipeline.AsyncChat (:338), which refuses fork datasets via forkGuard (chat_pipeline.go:285-297): it never reaches the answer worker.
- Serena not run: no method-value or callback reach for forkRefusals/forkTurn (both are direct calls; codegraph shows a single caller each).

## Answers
- Q1: yes. The only body-forwarding path is ChatCompletions -> forkTurn. forkRefusals runs before Register, createSessionForCompletion, forkHistory, the question write (UpdateByID) and the frame build (chat_fork.go:163 vs :186-239).
- Q2: order is fine. Earlier refusals (messages, stream_flag, question_and_messages, store/pass history, llm_id) are all pre-write, so a body that also carries tools gets an earlier refusal code and is still refused. Key lookup is exact and case-sensitive on a map[string]interface{} decode (decodeNumbers, chat_fork.go:550), matching Python's kwargs.get. Duplicate JSON keys do not matter: presence is the same in both decoders.
- Q3: web shows the server message from the code-102 envelope, so no i18n entry is needed. vision_sidecar/ANSWER.md:140-142 lists the worker's own boundary codes, and client_tools never reaches the worker, so it needs no entry. The maintained Go refusal inventory in go_lab_rebase_prompt.md does need the new code (F1). The dated W0/W2d design audits are historical and need no change.

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Low | docs/develop/go_lab_rebase_prompt.md:2645-2651 | The rebase prompt's enumerated Go refusal set (W0 §6 + stream_flag) omits `client_tools`. A rebase that restores the listed set could drop RC-258. | Add `client_tools` (`tools`/`toolcall_session` present, any value) to the list. | VERIFIED |
| F2 | Low | docs/develop/production_bug_register.md:4815-4818 | The RC-258 lab line still says forkRefusals "check neither key". | Update the lab status when this lands. | VERIFIED |
| F3 | Low (optional) | internal/service/chat_fork_test.go:543-549 | Missing cells: a new session (every cell uses `existing` with session_id) and `tools:null`. Presence is already mutant-proven per key (`tools:[]` and `toolcall_session:null`), so the value-shape cells add nothing. A new-session cell would pin that the refusal precedes the session create. | Add one `tools` cell with a body that has no session_id (and optionally `tools:null`). | VERIFIED (gap); no defect in code |

No code defects found.

## Verdict
SHIP WITH CHANGES (docs F1/F2; F3 optional pin)
