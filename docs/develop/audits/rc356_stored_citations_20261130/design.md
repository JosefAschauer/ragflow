# RC-356 design r2: the stream session writer stores the final answer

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

(Correction, sol r1 F4: the empty-retrieval reply also sends `emptyResp` as a delta first, `:960-963`; stored the same.)

## r2 (sol design r1 FIX-THEN-SHIP folded; findings in the scratchpad review, all verified against the fork)

- F1 solo: the fork's solo stream yields no final (`dialog_service.py:562-575`), so it stores the accumulated deltas.
  "Final wins when non-empty" would change the solo stored form. The replace signal therefore stays:
  `AnswerIsAuthoritative` is kept and now also set on the retrieval stream final (`chat_pipeline.go`, after
  `decorateStreamFinal`), the one final whose text differs from the deltas (inserted citations). Solo, SQL and the
  empty-retrieval reply stay unflagged (SQL and empty-retrieval store the same text either way).
- F2 legacy think form: the fork's legacy route stores the raw `think + answer` of `decorate_answer` (`chat_api.py:1816-1818`,
  `dialog_service.py:4171`, no `\n\n`), its native route the visible form. Go emits one visible final for both, so the
  legacy route now stores the native form `<think>T</think>\n\nA [ID:0]`. **Accepted divergence** (whitespace after the
  think block only; the alternative is a second raw answer field on every final). Before the fix the legacy route
  stored neither the markers nor the fork form.
- Found while pinning (pre-existing, same writer): an authoritative EMPTY final stored `""` and reset `fullAnswer`, so
  the turn was saved blank and the legacy closing frame lost its streamed fallback. The fork keeps the accumulated
  content (`if ans.get("answer")`). Fixed: both the store and the reset require a non-empty final.

## Change (as implemented)

1. `chat_pipeline.go`: `final.AnswerIsAuthoritative = true` on the retrieval stream final; field comment updated.
2. `chat_session.go` store: `if result.Answer != "" && (content == "" || result.AnswerIsAuthoritative)`; reset only on a
   non-empty authoritative final.

## Pins and mutants

- `TestAsyncChatStreamFinalIsForkVisibleForm` (6 cells: plain, reasoning channel, inline tags, table, tool path): final
  is authoritative. `TestAsyncChatSoloStreamFinalIsForkVisibleForm` (4 cells): not authoritative.
- `TestChatCompletionsStreamStoresAuthoritativeFinal`, native and legacy × {authoritative final, unflagged final,
  authoritative empty final}: stored content; legacy closing frame answer.
- Kept: `TestChatCompletionsStreamFinalCarriesDecoratedReference` (unflagged final stores the deltas),
  `TestChatCompletionsPersistsAnswerDetailsForHistory`, `TestChatCompletionsErrorMarkerReadsTheBody`.
- Mutants (overlay copies, all killed): M1 flag not set on the retrieval final; M2 flag set on the solo final; M3 old
  store condition (empty final stored); M4 unguarded reset (legacy closing frame); M5 flag ignored by the writer.

## Code review (sol, round 2 of 2: FIX-THEN-SHIP, `review_code_r2_sol.md`)

- F1 (quote=false: the stored final keeps a marker inside the think block, the reasoning deltas had it stripped):
  **not changed, by an earlier decision.** The fork's `decorate_answer` leaves the think part untouched
  (`dialog_service.py:3595-3599`, `:4171`) and the fork stores that final, so the stored form is fork parity; RC-350
  pinned it (`TestDecorateStreamFinalCitesTheBodyOnly` "quote off: the think part keeps its marker"). The Go-internal
  mismatch (deltas strip, final keeps) is pre-existing since RC-350: register residual.
- F2 folded: "final only" cell (no deltas, unflagged final stored), native and legacy; mutant M6 (drop `content == ""`)
  killed.
- F3 (tool path with several think blocks): not added; the fold is pinned at the producer by
  `TestDecorateStreamFinalCitesTheBodyOnly` "several closers", and the writer stores the final unchanged.
- F4 folded: `TestChatCompletionsStreamFinalCarriesDecoratedReference` now uses the real retrieval final (fork form,
  flagged) and expects it stored.
- Remaining risk (reviewer): stored turns now carry `[ID:n]` into the next prompt, as the fork does (it strips only
  `##N$$`). Pre-existing, for the register: an error final after partial deltas stores nothing (the fork saves the
  partial answer in `finally`).
- Final pin set: M1-M6 all killed; `./internal/service/... ./internal/handler/... ./internal/server/...
  ./internal/channels/...` rc 0.

## Acceptance

Package tests `bash build.sh --test ./internal/service/...`; after deploy `probe.py <dir> {plain,think,channel}`: every
cell PASS (stored equals the final, carries `[ID:0]`).
