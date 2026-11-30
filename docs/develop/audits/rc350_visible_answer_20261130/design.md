# RC-350 design: fork think form on the chat and ask finals

Status: design r3 = r2 + the "r2 review fold" section at the end, which overrides r2 where they differ. Review cap
(2 rounds) reached; r3 is not reviewed again, the implementation diff gets its own sol review. No code changed. Lab HEAD `9f9ffa4c1`; prod read at
`/home/jo/rf/ragflow_p1` (working tree, 2026-11-30). Input: `enumeration.md` r2 (six sites C1-C6, producers P1, P2).
r1 sol review NEEDS CHANGES (R1-R10, `review_design_r1.md` beside this file); every finding verified against source
and folded below.

## Goal and done

Every lab final that the fork shows with its reasoning carries the fork form `<think>T</think>\n\nA`, and every final
the fork strips stays stripped. Done = one pin per (unit, input shape) cell below passes and fails under its mutant;
`bash build.sh --test ./internal/service/...` green; the help of `--api` runs after the build.

Fork parity is the default (handover 2026-11-30 a). RC-352 (OpenAI stream marker routing) and RC-353 (Ask citations,
nil embedder) stay separate units.

## Facts (verified)

- F1 `decorateAnswer` (`chat_pipeline.go:3070-3078`) splits on exactly one `</think>`, `TrimSpace`s the body and
  returns `think + ans` (`:3281`); fed the fork form it eats the `\n\n`. With a think block in its input it also
  repairs, strips (`!quote`, `:3082`) and cites the reasoning (`:3098-3108`, doc_aggs filter `:3149-3155`): upstream
  Go behaviour (#19899), pinned by `TestDecorateAnswer_CitesThinkBlock` (`chat_pipeline_test.go:386`). The fork's
  `decorate_answer` cites the body only (`dialog_service.py:3625,3629`). Callers: `:1420` (stream), `:1459`
  (non-stream). Today the stream caller passes stripped text, so the think path is reached only by the non-stream
  tool loop.
- F2 `decorateAnswer("")` returns `Answer: ""` (no substitution). The C1 tool path decorates `""` because the tool
  callback never feeds `thinkState`.
- F3 The tool callback's `fullAnswer` (`chat_pipeline.go:1218-1220`) holds the raw tagged text; the fork's tool stream
  also yields literal `<think>` tokens (`rag/llm/chat_model.py:1112,1170`).
- F4 `thinkState.fullText` is the raw text with tags (`think_tag.go:67,80,180,387`). The solo fallback
  (`chat_pipeline.go:1843-1845`) fires whenever the extracted answer is empty: for `A<think>T</think>` it leaks the
  tagged raw text; for short reasoning-only output the text stays buffered and nothing leaks (r1 R8).
- F5 Tool binding needs a Go `modelModule.ToolCallSession` value in kwargs (`chat_pipeline.go:418-426`); JSON cannot
  produce one, the OpenAI route passes nil (`openai_chat.go:600`), fork chats refuse tools (`chat_fork.go:355-357`).
  **No production route reaches the tool path today** (stream or non-stream). Its fixes below are latent-defect fixes
  pinned with an injected session (r1 R5).
- F6 `ExtractVisibleAnswer` strip form is pinned (`think_tag_test.go:153-184`).
- F7 The fork stores the final answer when non-empty (`conversation_service.py:213-217`); on the native SSE path that
  answer is already normalized (`chat_api.py:1857-1858`), on the legacy path it is the decorated raw form. Go stores
  the accumulated stream text unless empty or authoritative (`chat_session.go:1401-1405`).
- F8 The lab search page renders think blocks (`next-search/markdown-content/index.tsx:97,284`).
- F9 Ask accumulates only text deltas (`ask_service.go:254-256`). A reasoning-only inline answer therefore goes out as
  final `T` today (the fork sends `<think>T</think>\n\n`), and rebuilding from markers + deltas loses order: a short
  `T</think>A` buffers `T`, emits the close marker first, then `TA` (`think_tag.go:111-117,266-268`) (r1 R1). Raw text
  is the only faithful input; the fork uses `last_state.full_text` (`dialog_service.py:5253`).
- F10 `**ERROR**` classification reads the whole final answer: persistence (`chat_session.go:1398`), legacy error
  frame (`:1424`), native non-stream save (`:1608`). With reasoning inside `result.Answer`, reasoning that quotes the
  literal would turn a good turn into an error (r1 R3). Authoritative finals already carry reasoning today.
- F11 The fork's OpenAI route always runs `async_chat`, never `rag_agent` (`openai_api.py:334,351`): stream
  `final_content` = decorated final with its think block, non-stream `content` = bundle-stripped `A` (r1 R7). The
  fork's native non-stream `rag_agent(False)` returns the bundle-stripped `A` (`dialog_service.py:5761-5766`); Go
  forwards the authoritative answer with its reasoning (`chat_session.go:1608`, `accumulateNonStreamAnswer`).
- F12 Python `str.strip()` / `lstrip()` also strip U+001C-U+001F; Go `strings.TrimSpace` does not (r1 R9).
- F13 The fork's non-stream bundle strip `_remove_reasoning_content` (`llm_service.py:528-547`) returns the text whole
  when there is no `<think>`, no `</think>`, the last `</think>` precedes the first `<think>`, or it starts with
  `**ERROR**`; else the tail after the last `</think>`, tags in the tail kept. `ExtractVisibleAnswer` strips more
  (r1 R6).

## Decisions

- D1 Helpers in `think_tag.go`. `ExtractVisibleAnswer` keeps the strip form (upstream Go, pinned). New:
  - `ForkVisibleAnswer(raw)` = the fork's `_extract_visible_answer` (`dialog_service.py:4973-4986`) exactly, with a
    Python-whitespace trim (F12): no `</think>` → all tags stripped; else split on the last `</think>`, thought = tags
    stripped + py-strip, answer = tags stripped; blank thought → answer; else
    `"<think>" + thought + "</think>\n\n" + pyLstrip(answer)`.
  - `RemoveReasoningContent(txt)` = the fork's `_remove_reasoning_content` exactly (F13), for U7 only.
  - Delete the `extractVisibleAnswer` wrapper and its "mirrors Python" comment (one caller, C1).
  - Lost: changing `ExtractVisibleAnswer` itself (C5 and the channel need the strip form; the upstream name would
    silently change meaning).
- D2 Citations run on the body only, as the fork's do (F1). The stream final splits the raw text first, decorates the
  body, then joins: `final.Answer = ForkVisibleAnswer(thinkPart + final.Answer)` where `thinkPart` is
  `<think>T</think>` from the raw text. `decorateAnswer` and `TestDecorateAnswer_CitesThinkBlock` stay unchanged
  (upstream Go; only its input changes). Token count and TTS of the stream final then cover the body only (TTS is nil
  there; the token line in the prompt stats differs from the fork's think+answer count: accepted, stated in the
  commit).
- D3 Error classification reads the body: `strings.Contains(ExtractVisibleAnswer(ans), "**ERROR**")` at F10's three
  sites. A real error final has no `</think>`, so it is classified as today. The one blank check (Ask, U5) stays on
  the fork-form text: the fork sends a reasoning-only final, so a non-blank think block is not an error.
- D4 OpenAI and native non-stream follow the fork's route shapes (F11): OpenAI stream `final_content` = the final
  answer (fork form) whether or not authoritative; OpenAI non-stream `content` and native non-stream `answer` = strip
  form whether or not authoritative.

## Units

U1 first; U2-U8 read only U1 and are independent. U2, U3 and U7 share `chat_pipeline.go`; U4 and U8 share
`chat_session.go`: one implementer each file, in unit order.

| Unit | Site | Change | Failure state |
|---|---|---|---|
| U1 | `think_tag.go` | Add `ForkVisibleAnswer`, `RemoveReasoningContent` (D1); delete the wrapper. | A helper pin fails → stop; nothing else started. |
| U2 | C1 `chat_pipeline.go:1414-1424` stream final | Raw = `thinkState.fullText` (no-tool) or the tool callback's `fullAnswer` (tool path, F3, latent per F5). Split raw (D2), decorate the body, join with `ForkVisibleAnswer`. | C1 pin fails → back alone. |
| U3 | C2 `chat_pipeline.go:1842-1845` solo final | `ForkVisibleAnswer(thinkState.fullText)`; delete the `fullAnswer` fallback (F4). | Solo pin fails → back alone. |
| U4 | C3 `chat_session.go:1447` + F10 | Legacy closing fallback `ForkVisibleAnswer(fullAnswer.String())` (fork `chat_api.py:1848`); `**ERROR**` checks at `:1398`, `:1424`, `:1608` on the body (D3). | Legacy or error pin fails → back alone. |
| U5 | C6 `ask_service.go:242-286` Ask final | Accumulate the raw chunks (tee the `ChatStream` channel before `StreamThinkTagDelta`); `visible := ForkVisibleAnswer(raw)`; the blank guard stays on `visible` (D3), so a reasoning-only inline answer sends `<think>T</think>\n\n` as the fork does (today: `T`). | Ask pin fails → back alone. |
| U6 | P1 `agentic_pipeline.go:338-341` authoritative final | `answer = ForkVisibleAnswer(agentSessionMessageContent(final, reasoning))`, before `buildAgenticReference`. | Agentic pin fails → back alone. |
| U7 | `chat_pipeline.go:1428` non-stream tool loop | `answer = RemoveReasoningContent(answer)` (fork bundle, F13; latent per F5). | Non-stream pin fails → back alone. |
| U8 | C4 `openai_chat.go:390-394`, C5 `:480-484`, native non-stream `chat_session.go:1608` | D4: C4 drops the authoritative special case (`TrimSpace(result.Answer)`); C5 and native non-stream apply `ExtractVisibleAnswer` to every final answer. | Route pin fails → back alone. |

## Pins (input shape × unit)

Shapes: S0 `A`; S1 `<think>T</think>A`; S2 `<think>T</think>`; S3 `<think> </think>A`; S4
`<think>T1</think>X<think>T2</think>A`; S5 `<think>T`; S6 `T</think>A`; S7 `<think>T</think>| a | b |`; S8
`A<think>T</think>`; S9 thought with U+001F padding.

| Pin | Cells | Expected |
|---|---|---|
| P-U1a `ForkVisibleAnswer` | S0-S9 + idempotence | fork outputs, computed by running the fork function on the same inputs (r1 ran S0-S7: S1 `<think>T</think>\n\nA`, S2 `<think>T</think>\n\n`, S3 `A`, S4 `<think>T1XT2</think>\n\nA`, S5 `T`, S6 `<think>T</think>\n\nA`, S7 `<think>T</think>\n\n\| a \| b \|`); S9 trims U+001F |
| P-U1b `RemoveReasoningContent` | S0, S1, S4, S5, S6, `**ERROR**: x</think>y`, tags in tail | fork outputs (S6, S5 whole; S1 `A`; error whole) |
| P-U2a C1 no-tool | S1 reasoning channel; S7; `[ID:0]` only in the reasoning | fork form final; citations and `doc_aggs` from the body only |
| P-U2b C1 tool path (injected session) | S1, S0 | non-empty fork-form final; S0 `A` |
| P-U3 C2 solo | S1, S2, S8 | S1, S2 fork form; S8 no tagged leak (fork form of the raw) |
| P-U4 C3/F10 | S1 with empty `result.Answer`; reasoning quoting `**ERROR**` | closing frame fork form; turn saved, no error frame |
| P-U5 C6 Ask | S1, S2, S6 short chunks | fork form for each (no glued `T+A`, no `TA`) |
| P-U6 P1 | reasoning `" R "`, final `"A"`; empty reasoning | `<think>R</think>\n\nA`; `A` |
| P-U7 | via injected session, S1 and S6 | `A`; whole |
| P-U8 | C4 authoritative and not, S1; C5 both; native non-stream authoritative S1 | C4 fork form both; C5 and native `A` |

Every pin is mutation-checked (revert the unit's hunk → pin fails). Existing pins whose expectation changes:
`think_tag_test.go` (unchanged, strip form kept), `chat_session_stream_audio_test.go:262-265` (U4: closing fallback
becomes the fork form), `ask_service_test.go:160` (markers only, extended by P-U5), plus any of
`bot_completion_history_test.go:718`, `chat_channel_test.go:652`, `chat_fork_stream_test.go` that the run turns red;
each changed expectation is named in the commit with its fork citation.

## Impact

- `ExtractVisibleAnswer`: six sites (enumeration); after this design C1, C2, C3, C6 use `ForkVisibleAnswer`; C4 none;
  C5, native non-stream, the channel and D3 checks use the strip form.
- `decorateAnswer`: two callers; unchanged function, the stream caller passes the body (as today).
- `agentSessionMessageContent`: `agentic_pipeline.go:340`, `agent.go:2837`, `agent_persistence_test.go:110`; U6 wraps
  the one call, the function is unchanged.
- `AskService.StreamWithOptions`: `handler/search.go:398`, `handler/searchbot.go:323`, `ask_service.go:140`; both
  handlers render think (F8).
- Changed-final consumers: native final, legacy closing frame, OpenAI `final_content`, bot completion final
  (`bot_completion.go:520-560`), session store (F7: stores the accumulation unless empty or authoritative),
  search page and search bot.

## Out of RC-350 (pre-existing, register candidates from r1)

- Go's tool stream sends no "Running the X tool…" notices; the stream tool loop drops the last call's answer at the
  round limit; Ask does not run the fork's `_normalize_markdown_structure`. Latent where F5 applies.
- O2 Persistence: Go stores the accumulated stream text, the fork the final (F7), so a stored Go turn may lack the
  final's citation markers. Check on a lab turn; register if confirmed.
- RC-352, RC-353.

## Verification

Worktree `/home/jo/rf/ragflow_go-rc350` (`codegraph init` first). `bash build.sh --test ./internal/service/...`, then
build and `--help` of `--api`. Runtime smoke after deploy (chat stub inline-think script): one stream turn on a plain
chat and a fork chat (native final, legacy closing frame), one Ask, one OpenAI stream with `need_reference`, one
OpenAI non-stream. Rebase prompt: one line for `ForkVisibleAnswer` / `RemoveReasoningContent` and their sites.

## r2 review fold (r3; overrides the sections above)

r2 sol review NEEDS CHANGES (G1-G6, `review_design_r2.md`); G1, G4, G5 re-verified against source
(`chat_session.go:1461,1510`, `chat_session_test.go:367-371`, `think_tag.go:168-180`).

- G1 → D3/U4: error classification at **five** sites, `chat_session.go:1399, 1426, 1461, 1510, 1614`, reads
  `strings.Contains(RemoveReasoningContent(ans), "**ERROR**")` (fork bundle order: a reply starting `**ERROR**` stays
  whole, so a real error containing `</think>` is still an error). `bot_completion.go:534` (`HasPrefix`) unchanged.
  P-U4 adds: reasoning quoting `**ERROR**` on the native stream (final frame, saved) and `**ERROR**: x</think>y`
  (still an error).
- G2 → D2/U2: split exactly as the fork's `decorate_answer` (`dialog_service.py:3595-3599`): only when the raw text
  has **exactly one** `</think>` is it split into think part and body; with zero or several, the whole raw text is
  decorated (as `decorateAnswer` already does), then `ForkVisibleAnswer` on the result. P-U2a adds zero-closer and
  multi-closer cells, the multi-closer one with `[ID:n]` in an earlier block.
- G3 → U3/U8: the fork's solo path sends no final, so its OpenAI `final_content` on a solo turn is the body `A`, while
  a regular turn's is the decorated `<think>T</think>A` (no `\n\n`). Go cannot tell the route apart at C4 without a
  new result flag. Decision: C4 sends `TrimSpace(result.Answer)` for every final (fork form). Recorded divergences:
  solo turns gain the think block in `final_content`; regular turns carry the `\n\n`. Pin P-U8 includes a solo turn
  with the recorded expectation.
- G4 → U8: the native non-stream strip moves before `structureAnswerWithConv` (`chat_session.go:1608-1610`) so the
  reply, the stored turn and the non-stream channel agree, and uses `strings.TrimSpace(ExtractVisibleAnswer(…))`
  (U6's `\n\n` would otherwise lead the answer). Fork stores the stripped `A` (`chat_api.py:1919-1922`). The
  agentic non-stream case of `chat_session_test.go:367-371,404` changes expectation to `new answer`.
- G5 → U5: no tee. `StreamThinkTagDelta` exposes the parser's `fullText` (prefix-deduplicated for cumulative chunks)
  when its stream ends; Ask reads that. One production caller (`ask_service.go:251`) plus four tests. P-U5 adds
  cumulative chunks `<think>T</think>` then `<think>T</think>A` → `T` once.
- G6 → P-U5: the fork's Ask also runs `_normalize_markdown_structure` (ends with `.strip()`), so its S2 final is
  `<think>T</think>`; Go sends `<think>T</think>\n\n`. Pre-existing (Go never ran that normalizer), recorded with the
  other out-of-scope gaps, not claimed as fork form in the pin.

Remaining risk after r3 (none reviewed again): G3's recorded OpenAI `final_content` divergences (regression on solo
turns versus today's `A`, by decision); the pre-existing gaps above (O2 persistence, markdown normalizer, Ask
reasoning channel, unreachable tool path).
