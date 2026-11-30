# RC-350 caller enumeration: `ExtractVisibleAnswer` vs the fork's `_extract_visible_answer`

Status: enumeration r2 (audit → review → design). No code changed. Lab HEAD `4670a8599`; prod read at
`/home/jo/rf/ragflow_p1` (working tree, 2026-11-30). r1 sol review (INCOMPLETE, E1-E9) folded; findings verified
against source before folding. Review record: `review_r1.md` beside this file.

## The two functions

| Side | Location | `T</think>A` returns |
|---|---|---|
| Lab Go | `internal/service/think_tag.go:370` `ExtractVisibleAnswer` = `stripThinkTags(common.StripThinkTrailing(raw))` | `A` (reasoning dropped) |
| Fork | `api/db/services/dialog_service.py:4973-4986` `_extract_visible_answer` | `<think>T.strip()</think>\n\nA.lstrip()`; `A` when `T` is blank |
| Upstream Python (`origin/1.0.0-rc2:…dialog_service.py:1606`, `origin/0.27.x:1620`) | same shape | `<think>T.strip()</think>A` (the `\n\n` is the fork's) |

Without `</think>` all three strip the tags. `ExtractVisibleAnswer` and the `extractVisibleAnswer` wrapper ("mirrors
Python") are upstream Go (`origin/1.0.0-rc2:internal/service/think_tag.go:370`, `chat_pipeline.go:1474,1814,3627`):
upstream Go already diverges from upstream Python.

Related fork fact: the fork's non-stream `LLMBundle.async_chat` strips everything through the last `</think>`
(`api/db/services/llm_service.py:536-547`, used at `:668`), so fork non-stream answers carry no reasoning.

## Call sites

`grep -rn xtractVisibleAnswer internal cmd` finds exactly six production sites, no method values. CodeGraph
`callers` misses C2 (literal sweep finds it). `StripThinkTrailing` / `stripThinkTags` / `stripChannelThink` callers
are ingestion, agent and auxiliary helpers; none strips a final chat or ask answer (r1 review sweep).

| # | Site | Go input | Go output today | Fork analogue → output | Consumers |
|---|---|---|---|---|---|
| C1 | `chat_pipeline.go:1417` `AsyncChat` **stream** final, via `extractVisibleAnswer` (`:3320`) | `thinkState.fullText` (raw, markers in) on the no-tool path; **empty** on the tool path (the tool callback `:1213-1277` never feeds `thinkState`) | no-tool: `A` → `decorateAnswer`; tool path: `""` → `decorateAnswer("")` (result not checked) | `dialog_service.py:4276-4280` `decorate_answer(thought + full_answer)` keeps the think prefix (`:3595-3598`, `:4171`) → raw `<think>T</think>A`; the native ChatCompletions SSE then applies `_extract_visible_answer` on the final (`chat_api.py:1855-1857`) → `<think>T</think>\n\nA`; OpenAI consumers get the un-normalized form | native final event, legacy closing frame (C3 when `result.Answer` is empty), OpenAI stream `final_content` (C4, non-authoritative), session store, `bot_completion.go:449/520-560` (final frame empty once deltas streamed; turn saved as tagged `rawAnswer`), `chat_channel.go:462-468` (strips think on purpose; fork channel uses non-stream `async_chat`, already stripped) |
| C2 | `chat_pipeline.go:1842` `AsyncChatSolo` stream final; falls back to `fullAnswer` when empty (`:1843-1845`) | `thinkState.fullText` | `A`; when empty, `fullAnswer` = untagged reasoning-channel text plus raw content (`:1725-1745`, `:1768`) | `async_chat_solo` stream (`dialog_service.py:562-575`) → **no final event**, deltas only (+ RC-144 repetition notice delta) | as C1 |
| C3 | `chat_session.go:1447` legacy closing frame, only when `result.Answer == ""` | accumulated legacy `fullAnswer` (markers re-inserted as tags) | `A` | `chat_api.py:1848` `_extract_visible_answer(final_answer.answer or legacy_answer)` → `<think>T</think>\n\nA` | legacy SSE clients (closing frame = final, RC-282) |
| C4 | `openai_chat.go:393` OpenAI stream final, only when `AnswerIsAuthoritative` | P1 text | trimmed `A` → `fullContent` / `final_content` | `openai_api.py:160,210` `final_content = final.answer or full_content`; for `rag_agent` the final answer is `""` (E5), so `full_content` | `final_content`, emitted only with `need_reference` on both sides (Go `openai_chat.go:885`, fork `:203-211`) |
| C5 | `openai_chat.go:482` OpenAI non-stream, only when `AnswerIsAuthoritative` | P1 text | trimmed `A` → `message.content` | `openai_api.py:355` `content = answer["answer"]` from non-stream `async_chat` → `A` (LLMBundle strip above) | `message.content` |
| C6 | `ask_service.go:276` `AskService.run` final | `fullAnswer` built from `ThinkDeltaText` only (`:249-258`); markers go out as `AskDeltaMarker` and are **never appended** | inline `<think>T</think>A` → untagged `T+A` (reasoning glued to the answer); reasoning-channel models → `A` (adapter drops reasoning, `model_chat.go:44`). `InsertCitations` never runs in production: `server.go:323` builds `NewAskService(chunkService, nil, 0, 0)` (nil embedder). Go forces `Thinking:false` (`:234`); the fork does not | `dialog_service.py:5240-5255` `decorate_answer(_extract_visible_answer(full_answer))` (ask's own `decorate_answer` `:5217` inserts citations over the whole text) → `<think>T</think>\n\nA` with citations | Ask / search page (`handler/search.go:408`), shared search bot (`handler/searchbot.go:333`) |

Non-stream pipeline (no `ExtractVisibleAnswer`, `chat_pipeline.go:1424-1458`), which non-authoritative C5 reads:
the regular path returns `resp.Answer` after the driver split (`response_handler.go:229` `extractThinkContent`) →
`A`, matching the fork; the tool-loop path (`models/chat_tools.go:155` `runToolLoop`) prepends `<think>R</think>`,
which `decorateAnswer` keeps and OpenAI non-stream forwards → differs from the fork's `A`.

Related producers, not callers:

| # | Site | Go behaviour | Fork |
|---|---|---|---|
| P1 | `agentic_pipeline.go:338-341` authoritative final | `agentSessionMessageContent("\n\n"+final, reasoning)` = `<think>R</think>\n\nA` (R untrimmed, A not lstripped) when reasoning is non-empty, else bare `final` | production `rag_agent` final sets `answer` to `""`; the text went out in deltas (`dialog_service.py:5746-5749`, `conversation_service.py:374`). The lab relay's canonical answer is lab-only |
| P2 | `chat_pipeline.go:3074-3078` `decorateAnswer` | splits only on exactly one `</think>`, re-prepends `think`, TrimSpaces the body | `decorate_answer` same split, no body trim |

## Consumer facts

- Persistence (`chat_session.go:1401-1405`) stores the accumulated stream text (`<think>` included) unless the
  accumulated text is empty or the final is authoritative; then `result.Answer`. So C1/C2 stored turns keep reasoning
  except when nothing accumulated.
- Lab web chat (`web/src/utils/chat.ts:93-103`) restores the streamed think block (plus `\n\n`) only when the final
  is non-empty, the previous text has `</think>`, and the final has no think tags.
- Clients that render only the final (legacy closing frame, native final, Ask final, rf-chat-go) lose the reasoning
  in the lab on C1/C3/C6 turns; an authoritative final (P1) passes its reasoning through the legacy closing frame and
  the native final.

## Out of RC-350 (register candidates, pre-existing)

- R1 review E4: the Go OpenAI stream routes only `result.Reasoning` to `reasoning_content` (`openai_chat.go:415-425`)
  and has no marker routing; the regular no-tool and solo streams send reasoning as `Answer`
  (`chat_pipeline.go:1295-1305`, `:1725-1738`), so it reaches the client as `content`. The fork routes by the
  start/end markers (`openai_api.py:172-186`).
- R1 review E1: Ask never inserts citations in production (nil embedder at `server.go:323`); the fork does.

## Questions for the design

1. Change the shared helper (six sites) or add a fork-form helper for the sites that need it; either way a rebase
   prompt line.
2. C1 tool path: `thinkState.fullText` is empty, so the final is decorated from `""`. What does the final carry today,
   and should it be built from the tool path's accumulated text?
3. C2: the fork sends no solo final. Keep the Go final in the fork form; keep or drop the untagged `fullAnswer`
   fallback (RC-282 sol r2 R2-1)?
4. C4/C5 authoritative: fork parity gives C4 the streamed body and C5 `A`, so stripping is fork-correct for C5 and
   the question is only the think block in C4's `final_content`. The non-stream tool-loop path (keeps `<think>R</think>`)
   diverges the other way.
5. C6: feed markers into `fullAnswer` so the fork form is reachable; `Thinking:false` is a deliberate Go choice (comment
   at `:229-233`) and limits reach to models that think inline.
6. P1: apply the fork normalization (`R.strip()`, `A.lstrip()`)?
