# RC-352 design r1: OpenAI stream sends reasoning as `content` (2026-11-30)

## Hard facts (verified this session)

- Runtime evidence `audits/rc350_deploy_20261130/smoke/openai_stream_frames.json` came from an **inline-tag** reply:
  the chat stub (script mode) streams `<think>Stub reasoning line.</think>| a | b |…` as `delta.content`, cut at
  whitespace (`vision_sidecar/harness/chat_stub.py:422`, `stream_pieces`). The stub cannot send
  `reasoning_content`.
- The Go plain stream paths feed content deltas to `BufferAnswerDelta` (`chat_pipeline.go:1340` AsyncChat no-tool,
  `:1776` AsyncChatSolo), which never parses tags (`think_tag.go:434-458`). Only the `reason` channel goes through
  `NextThinkDelta` and produces `StartToThink`/`EndToThink`. So an inline thinker gets **no markers**; its tags reach
  every consumer as literal answer text (`smoke.log:13`: native delta `answer` = `<think>Stub…</think>| a | b |`,
  no marker frame).
- The fork parses one merged stream: the driver yields `<think>` + reasoning + `</think>` + content
  (`rag/llm/chat_model.py:1107-1112`), and `_stream_with_think_delta` (`dialog_service.py:4989`) turns tags in any
  position into marker events (`:4268-4276`). Inline tags in content are therefore markers in the fork too.
- `OpenAIChatCompletions` (`openai_chat.go:376-430`) sends `result.Reasoning` as `reasoning_content` and every
  `result.Answer` as `content`; markers are ignored. Plain-path reasoning rides `Answer` between markers, so even a
  `reason`-channel model leaks reasoning into `content`. The tool path (`chat_pipeline.go:1218-1270`) and agentic
  path (`agentic_pipeline.go:275-300`) put reasoning in `Reasoning` and are already routed correctly.
- Fork routing (`openai_api.py:172-186`): `start_to_think` → in_think, `end_to_think` → out; in-think `answer` →
  `reasoning_content` (content null), else `content`; in-think text counts tokens but stays out of `full_content`.
- `streamChatCompletionSSE` reasoning frame: `content: null`, `reasoning_content: delta` (`openai_chat.go:827-845`).
- Ask (`ask_service.go`) parses content with its own `StreamThinkTagDelta`; not touched.

## Consumer enumeration (all readers of AsyncChat results; `codegraph callers AsyncChat/AsyncChatSolo`)

| # | Consumer | Marker handling today | Effect of U2 for an inline thinker |
|---|---|---|---|
| C1 | `chat_session.go:1538-1570` native stream | marker → `deltaAnswer` "<think>"/"</think>", flags set | delta text identical when joined; tags now arrive on marker frames with `start_to_think`/`end_to_think` true (same as a reason-channel model today) |
| C2 | `chat_session.go:1467-1485` legacy stream | marker → tag into `fullAnswer` | accumulated text identical |
| C3 | `bot_completion.go:567-610` chatbot SSE | marker → own frame, `rawAnswer += tag` | accumulated text identical; marker frames appear |
| C4 | `openai_chat.go:376-430` OpenAI stream | ignored | with U1: think text → `reasoning_content`, no tags in `content` |
| C5 | session persistence / finals (`thinkState.fullText`, `ForkVisibleAnswer`) | — | unchanged: `NextThinkDelta` appends the raw piece, tags included, to `fullText` as `BufferAnswerDelta` did |
| C6 | TTS per delta (`synthesizeTTS`) | — | tags no longer synthesized (marker results carry no text) |

`chat_channel_agent.go` reads canvas events, not AsyncChat results: out of reach.

## Units

- **U1 — OpenAI loop routing** (`openai_chat.go` stream goroutine only). Keep `inThink`; on `StartToThink` set it, on
  `EndToThink` clear it, then route the same result's `Answer` by the new state (Go markers may carry text; no
  `continue`). In-think `Answer` → `OpenAIEventReasoning` (tokens counted, not added to `fullContent`); `Reasoning`
  field unchanged. Non-stream and `final_content` unchanged (G3 decision of RC-350).
  Failure state: a stream that ends in-think leaves `fullContent` = body only; the final event still carries the
  pipeline final.
- **U2 — inline tags on the content channel** (`chat_pipeline.go` both plain callbacks). Replace
  `BufferAnswerDelta(thinkState, *answer, 16)` with `NextThinkDelta(thinkState, *answer, 16)` and forward its
  `ThinkDeltaMarker` deltas as `StartToThink` / `EndToThink` results (own result, empty Answer, in order), text as
  before. `BufferAnswerDelta` then has no caller and is deleted (its test cell moves to `NextThinkDelta`). The
  end-of-stream `FlushRemaining` loop already forwards a deferred `</think>`; it must also forward a `<think>` marker
  if one appears (cannot today; pinned). Failure state: unchanged error path (driver error → `**ERROR**` final).
- **U3 — stub reasoning channel** (`chat_stub.py`, harness only). Run spec option `"reasoning_channel": true`: a reply
  of the form `<think>R</think>A` streams R as `delta.reasoning_content` pieces, then A as `content`; non-stream sets
  `message.reasoning_content`. Default off; existing runs unchanged. Gives U1 a runtime repro on the reason channel.

U1 ∥ U3; U2 independent of U1 in code, but acceptance needs both.

## Known parity quirk (not changed)

`NextThinkDelta` keeps the fork's cumulative-stream dedupe (`chunk.startswith(last_model_full)` → only the suffix
is new). On delta streams a chunk that starts with the entire text so far is truncated (e.g. first chunk `The`,
second `There`). The fork carries the same behaviour on its merged stream; Go Ask already uses it on content. Moving
content onto it extends that to chat. Proposed: keep fork parity, register as a prod+lab candidate (Low).
Reviewer: flag if you judge this a blocking regression.

## Pins (one per cell)

U2 (`chat_pipeline` scripted driver tests, both AsyncChat no-tool and AsyncChatSolo):
P1 inline `<think>R</think>A` in one piece → [Start, R, End, A]; P2 tags split across pieces at whitespace (stub
form) and a split inside a tag (`<thi` + `nk>`); P3 reply ending at `</think>` (deferred marker via
`FlushRemaining`); P4 both channels (reason deltas then content with no tags) → unchanged sequence; P5 no tags →
unchanged text and token buffering; P6 `fullText` / final answer identical to today for P1-P5.
U1 (`openai_chat` stream test): Q1 marker-bracketed Answer → `reasoning_content`, `content` null; Q2 marker result
carrying text routes that text by the new state; Q3 `Reasoning` field still reasoning; Q4 `fullContent` excludes
think text; Q5 no markers → unchanged.
Mutation: drop the marker forward in U2; route without toggling in U1; add think text to `fullContent`.

## Acceptance (runtime, after deploy)

Re-run `audits/rc350_deploy_20261130/smoke.py` (inline mode): O1 every `content` delta free of `<think>`, the joined
`reasoning_content` = `Stub reasoning line.`; N, L, A finals byte-identical to the RC-350 run; native deltas join to
the same text. Then once with `reasoning_channel: true`: O1 same result; N final = fork form. Logs clean.

## r2 (sol r1 folded, `rc352_design_r1_review.md` in the session scratchpad; verdict APPROVE WITH CHANGES)

Findings verified against code before folding:

- F1 (blocking, accepted): `EnterReasoning`/`ExitReasoning` append the tag to `fullText` only, so after U2 a content
  chunk that starts with all the reasoning so far is truncated (reason `The`, content `There` → `re`). The fork's
  `last_model_full` contains the driver's `<think>`/`</think>` chunks (`chat_model.py:661-673`). U2 adds: both also
  append the tag to `lastModelFull`. C5 corrected: `NextThinkDelta` appends the deduped suffix to `fullText`.
- F2 (accepted): U2 forwards markers from **every** `NextThinkDelta` / `FlushRemaining` loop of both plain callbacks
  (reason loop, reason→content flush, content loop, end flush), in order.
- F3 (accepted, aligned to the fork): `NextThinkDelta` emits the `</think>` marker and the deferred close only when
  `inThink` (`dialog_service.py:5077-5079`). Reaches Ask through `StreamThinkTagDelta` too; the fork's Ask uses the
  same parser, so that is parity. Pinned.
- F4 (recorded, kept): Go-only parser behaviour that stays: think text batched by `minTokens` on the reason channel
  (reasoning enters as answer-section text), `carry` joins a tag split across pieces, a close followed only by
  whitespace is deferred, the fork strips tags from the text after `</think>` (Go re-parses it). Pins state the Go
  sequence explicitly.
- F5 (accepted as **U4**): native stream marker frames carry the tag text in `answer` (`chat_session.go:1541-1546`,
  upstream `44b8d366b`) and the flag; the web merge appends the tag again on the flag (`web/src/utils/chat.ts:110-117`)
  → doubled `<think>` in the live view for reason-channel models today, for inline thinkers too after U2. Fork native
  frames pass `answer` as produced (empty) with the flag (`chat_api.py:1857-1862`). U4: the native marker frame's
  `answer` is the marker result's own text only (empty for a bare marker); `fullAnswer` (persistence) keeps the tags.
  Downstream `consumeChannelStream` (`chat_channel.go:461`) strips tags per frame and is unaffected by empty text.
  Legacy (C2) and chatbot (C3) already send fork form.
- F6 (recorded residual): the tool path matches only whole `<think>`/`</think>` deltas; inline tags in tool-path
  content stay literal. No production route (tools need a Go `ToolCallSession`); register note.
- F7: register RC-352 "Where" names both causes.
- F8: acceptance uses a new `rc352_deploy_<date>/smoke_rc352.py` with failing assertions for both stub modes.
- F9: Q4 tests the no-final path only; `answer_tail` and the overwritten token count are pre-existing (register).
- F10: the `<think>`-from-FlushRemaining sentence is dropped; P7 pins that `FlushRemaining` never yields `<think>`.

Added pins: P8 reason `The` → content `There`; P9 content `<think>x</think>` → reason `y` → content `z` (fork
sequence Start x End Start y End z); P10 `</think>` with no opening tag (no marker, text `A`); P11 unclosed `<think>`
at end (final strips); P12 reason channel + inline `<think>` in content; P13 every U2 cell on AsyncChat and
AsyncChatSolo; U4 N1 native marker frame `answer` empty, `fullAnswer` keeps tags; U1 Q6 tool/agentic sequence
Start, Reasoning, End, Answer.

## As implemented (code reviews r1 + r2 folded)

- Correction to F5 above: `consumeChannelStream` was affected. It tracked think state from tag text only, so
  flag-only marker frames leaked the reasoning to chat channels (code r1 finding 1). It now reads the flags.
- The reasoning channel puts the parser in think (fork: the driver's `<think>` chunk). `EnterReasoning` emits the
  deferred close, the buffered answer and the open marker (unless already in think); `endReasoning` sends one close
  only while the block is open (code r1 2a/2b, code r2 F1/F2). P9 is pinned as P18 with the fork sequence
  S x E S R E A.
- Final pins: P1-P5, P8, P10-P19 on both plain paths, `TestNextThinkDeltaCloseWithoutOpen`, `TestOpenAIStreamEventsRouting`
  (Q1, Q2, Q5, Q6), `TestNativeMarkerFrameCarriesFlagOnly`, channel cells (flag-only, text on markers, tag text).
  Residuals: register RC-369 (prefix dedupe), RC-371 (tool-path inline tags, stray `</think>` in tool reasoning,
  loop-level OpenAI and solo TTS pins, `answer_tail`).
