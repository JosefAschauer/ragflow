# RC-356 code r2 review (f5f786a52..b1699cd1c)
Reviewer: codex gpt-6.2-sol (profile: default); every finding re-checked against the code by Claude.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/f088c503-eb2c-412d-9893-fa612df75bcf/scratchpad/rc356_r2_codex.out

## Impact checked
- AnswerIsAuthoritative (grep): writers chat_pipeline.go:1330 (new), agentic_pipeline.go:360; readers chat_session.go:1405,1421 only. No json tag, but AsyncChatResult is never marshalled directly.
- AsyncChat (codegraph callers + grep): ChatCompletions chat_session.go:1382 (reads flag); OpenAIChatCompletions openai_chat.go:338 (result.Answer, ignores flag); ChatbotCompletion bot_completion.go:449 (persists raw deltas, ignores flag). No Ask consumer.
- ChatCompletions callers: handler/chat_session.go:271,303; chat_channel.go:389 (quote=false, stream).

## Findings
F1 Low/Medium VERIFIED regression (stored form; wire pre-existing since RC-350 153d9f0c9): quote=false keeps [ID:n] in the stored think block.
  chat_pipeline.go:1207 strips reasoning deltas; decorateStreamFinal chat_pipeline.go:3119-3126 passes only the body to decorateAnswer, whose !quote strip of think (2879-2881) sees think=""; the raw think is prepended back. Now persisted via the flag (chat_session.go:1405). Reaches chat_channel.go:389 history.
  Scope: decorateStreamFinal / its call site at chat_pipeline.go:1321 + one pin cell.
F2 Low VERIFIED pin gap: no stream pin asserts stored content for final-only (no deltas) turns (SQL path chat_pipeline.go:592). fork_visible_answer_test.go:388-425, chat_session_test.go:1520-1560, chat_fork_test.go:453 check saved/frames only.
F3 Low VERIFIED pin gap: tool path with more than one </think> (one per tool round) unpinned; stored form now ForkVisibleAnswer fold (think_tag.go:428-439). Matches fork len==2 rule, so a cell, not a defect.
F4 Low VERIFIED: chat_session_test.go:1416-1428,1501 kept by design for the unflagged cell but its fixture is the retrieval decorated final with [ID:0]; redundant with new unflagged cell and reads as pinning the before-state.
Pre-existing: error final after partial deltas not stored (fork saves partial in finally, chat_api.py ~1888); bot route persists raw deltas (bot_completion.go:470-489, deliberate).
