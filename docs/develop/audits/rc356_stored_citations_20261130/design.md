# RC-356 design r1: the stream session writer stores the final answer

## Facts (verified 2026-11-30, HEAD `3c003dad0`, runtime Go `518a61da`)

- Runtime (`probe.py`, `run1/`, `before_think/`, `before_channel/`, upstream-kind throwaway dataset, stub chat):
  | cell | final answer | stored content |
  |---|---|---|
  | plain | `S [ID:0]` | `S` |
  | inline think | `<think>T</think>\n\nS [ID:0]` | `<think>T</think>S` |
  | reasoning channel | `<think>T</think>\n\nS [ID:0]` | `<think>T</think>S` |
- Go writer: `internal/service/chat_session.go:1400-1418` stores `fullAnswer` (accumulated stream deltas with literal
  think tags) unless it is empty or `result.AnswerIsAuthoritative`; then `:1419-1422` replaces `fullAnswer` with the
  authoritative final. This single store block runs for both the native and the legacy stream (before the `legacy`
  split at `:1424`). `compactSessionAssistant` (`:1438`, `:1510`) later sets the in-memory snapshot to the final but
  never writes through to the DAO.
- Fork (`api/db/services/conversation_service.py:213-217`, `structure_answer`): on `is_final`, a non-empty
  `ans["answer"]` replaces the stored turn; an empty one keeps the accumulated content.
- Non-stream (`chat_session.go:1610-1624`) already stores the final via `structureAnswerWithConv`; not changed.
- Fork-profile chats never reach this writer: Go `AsyncChat` refuses them (`TestAsyncChatRefusesForkProfileChats`);
  they run in the sidecar (fork code).

## Enumeration: finals that reach the stream writer (`ChatCompletions` → `pipeline.AsyncChat`)

Error finals (`answerIsError`) are not stored: `chat_pipeline.go` 377, 418, 668, 842, 1092, 1115, 1134, 1296, 1562,
1625; `agentic_pipeline.go` 199, 241, 247, 323. Non-stream-only finals (1348, 1364, 1652, 1675) do not reach it.
Non-error stream finals, each carrying the whole turn text:

| site | answer | deltas before it |
|---|---|---|
| `chat_pipeline.go:592` SQL retrieval | the SQL answer | none |
| `:968` empty-retrieval reply | `emptyResp` | none |
| `:1319-1324` regular stream final | `decorateStreamFinal`: `ForkVisibleAnswer(think + decorated body)` (citations inserted) | answer + reasoning |
| `:1641` solo stream final | `ForkVisibleAnswer(thinkState.fullText)` | answer + reasoning |
| `agentic_pipeline.go:356-360` | authoritative answer (think + compacted citations) | reasoning + answer |

So "store the final's answer when non-empty, else the accumulated text" equals the fork rule and loses no text on any
site. The stored think form becomes the fork's `<think>T</think>\n\nA` (the RC-350 final form), which is what the fork
stores.

## Change

1. `chat_session.go:1402-1405`: `content := result.Answer; if content == "" { content = fullAnswer.String() }`.
2. Delete `AsyncChatResult.AnswerIsAuthoritative` (`chat_pipeline.go:129-133`), its setter
   (`agentic_pipeline.go:360`) and the `fullAnswer` reset (`chat_session.go:1419-1422`): after (1) the flag has no
   reader. The reset only fed the legacy closing frame's fallback (`:1446-1449`), which reads `fullAnswer` only when
   the final answer is empty; without the reset an empty agentic final falls back to the streamed text, as the fork's
   `final_chunk` does (`chat_api.py:1848`). Test fixture `chat_session_test.go:369` drops the field.

## Pins (`fork_visible_answer_test.go`, `runSessionTurn`; native and legacy stream each)

| cell | results | stored |
|---|---|---|
| P1 citation | delta `A`, final `A [ID:0]` | `A [ID:0]` |
| P2 think | start marker, reasoning `T`, end marker + delta `A`, final `<think>T</think>\n\nA [ID:0]` | the final |
| P3 empty final | delta `A`, final `""` | `A` |
| P4 agentic | delta `A`, final `<think>R</think>A [ID:0]` (no flag) | the final |

Existing pins kept: error finals not saved (`TestChatCompletionsErrorMarkerReadsTheBody`), history details
(`TestChatCompletionsPersistsAnswerDetailsForHistory`). Mutants: revert (1) → P1, P2, P4 fail; drop the empty
fallback → P3 fails.

## Acceptance

Package tests `bash build.sh --test ./internal/service/...`; after deploy `probe.py <dir> {plain,think,channel}`: every
cell PASS (stored equals the final, carries `[ID:0]`).
