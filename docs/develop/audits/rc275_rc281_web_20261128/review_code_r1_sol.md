Reviewer: codex gpt-6.2-sol (profile: default; Codex app binary 0.172.0, read-only sandbox, exit 0, tree untouched apart from the pre-existing `?? .serena/`)

# RC-275/RC-281 web code review, round 1 (ebd854022, `git show ebd854022 -- web/`)

## Impact checked
| Symbol | Tool | Callers / readers found |
|---|---|---|
| useSendMessageWithSse | `codegraph callers` (in /home/jo/rf/ragflow_go) + Codex CodeGraph pass | useSendSharedMessage (use-send-shared-message.ts:53, which serves the share page and floating-chat-widget.tsx:230), useSendSingleMessage (use-send-single-message.ts:36, one instance per ChatCard in next-multiple-chat-box.tsx:117), useSendQuestion (next-search/hooks.ts:335). There are no other callers. |
| send | read of the three consumers | share: sendMessage + fetchSessionId on mount. Multi-chat: sendMessage. Search: sendQuestion. |
| resetAnswer | grep (literal) | Only called inside `send` (logic-hooks.ts:388/427/432). It is exported but no consumer uses it. The agent pages use the separate `resetAnswerList` in use-send-message.ts, which this commit does not touch. |
| answer forward / drop condition | read | share (use-send-shared-message.ts:122-126) and multi-chat (use-send-single-message.ts:50-54) both use `if (answer.answer) addNewestAnswer(answer)`. This matches the layout-effect drop condition (logic-hooks.ts:314-321). |
| useSpeech / audioSeq readers | grep | message-item/group-button.tsx passes audioSeq. It is used by the share page, single-chat-box and the multi-chat box. next-message-item/group-button.tsx:80 calls useSpeech without audioSeq, which is the agent pages only: they use a different SSE hook and keep the string-change rule. The floating widget renders no audio player. |
| Fork hunks (hooks.ts useSpeech, group-button, index.tsx, run-stream.ts) | Codex diff against `ragflow_p1 1b086eb2d` | The added and removed lines are identical, so there is no lab divergence. |

## Findings
| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (Codex: Medium) | web/src/hooks/__tests__/use-send-message-with-sse-audio.test.tsx:85-98, :209-240; web/src/pages/next-chats/hooks/__tests__/use-send-single-message-audio-seq.test.tsx:31 | Coverage gap only, no code defect. The playback harness re-implements the consumers' forward effect instead of mounting useSendSharedMessage/useSendSingleMessage, and some real stream shapes are not pinned. | Optionally add the cells listed under "Missing input shapes" below. No production code change is needed. | VERIFIED |

UNIT: U4 pins. VERDICT: coverage gap. REASON: `useHarness` copies the `if (answer.answer) addNewestAnswer(answer)` effect, so a consumer that changed its forward condition would not fail these pins. The multi-chat pin closes the body immediately, so no audio flows through the real hook. EVIDENCE: the test lines cited above. The forward conditions are currently identical (use-send-shared-message.ts:122-126, use-send-single-message.ts:50-54). SCOPE: test files only.

Missing input shapes (one pin per cell is suggested; none of them shows a defect when traced by hand):
- a) Native multi-chat final frame: the Go path (internal/service/chat_session.go:1500-1510) sends a non-empty authoritative `final:true` answer together with `audio_binary` and a non-null `id`. Traced: mergeAnswerChunk replaces the text, the audio is joined independently, and the drop still applies.
- b) Share terminators: `data: true`, `[DONE]`, then EOF. Traced: the boolean is skipped (logic-hooks.ts:394), `[DONE]` fails JSON.parse and is swallowed, and EOF calls resetAnswer.
- c) Abort then resend: stopOutputMessage aborts mid-stream with audio still pending, then a new send starts. Traced: the reset at send start (logic-hooks.ts:357) clears the pending audio. The existing pin covers close, not abort.
- d) One batch holding two audio frames after an earlier delivered batch. This is partly covered by "feeds identical audio of two separate renders twice", which uses one frame per batch.
- e) Two overlapping sends on one hook instance, e.g. the share page's mount handshake (fetchSessionId, run twice under StrictMode) racing a user send. The state is shared and the second send's reset wipes the first stream's pending audio. This is pre-existing (one shared `answer`), the handshake carries no audio (per Codex, bot_completion.go:372), and the commit does not make it worse.

## Verified clean
- Each segment is delivered once and fed once. The frame computes `segments/audio/audioSeq` outside the updater (logic-hooks.ts:403-405), so StrictMode's double updater call stays pure. The answer carries every undelivered segment under the newest seq. The layout effect drops seq <= delivered only when the commit has text, which is the consumers' forward condition. In React 18.2 (web/package.json:110), a DefaultLane render is non-time-sliced and commits and runs layout effects in one task, so no reader microtask can enqueue between commit and drop. Codex's read-only probe saw one commit carrying `aa11bb22cc33`, then two commits carrying `aa11` with distinct ids, in both plain and StrictMode.
- Audio that arrives before any text is not forwarded (answer.answer is empty) and stays pending until the first text commit. A later text frame without audio leaves audio_binary undefined, and useSpeech does not re-feed it.
- useSpeech (fork verbatim) feeds on a new string or a new defined seq. A StrictMode effect re-run retries only an unfed value.
- The send-start reset (`setAnswer({})`, clearTimeout, `pendingAudio=[]`) breaks no consumer:
  - share/floating widget: `{}` is not forwarded. session_id is read from derivedMessages[0], not from answer. `done` gating is unchanged.
  - multi-chat: the placeholder row is kept and loading follows `done`.
  - next-search: `if (!isEmpty(answer))` ignores `{}`, and sendQuestion already clears currentAnswer itself.
  - Clearing the old 1 s timer fixes the case where a send within 1 s of the previous stream end had its running answer blanked mid-stream (pinned).
- Multi-chat strips `audioSeq` from both history sources and the new message (`.map((m) => omit(m,'audioSeq'))`); there are two pins for this.
- The pins do exercise batched renders. One `read(...)` enqueues all frames in one byte chunk inside one `act`, and the React 18 act queue flushes once at scope exit. The first cell's expected `['aa11bb22cc33']` can only pass if the three frames rendered as one batch: unbatched rendering would yield three feeds.

## Tests touched
- New: web/src/hooks/__tests__/use-send-message-with-sse-audio.test.tsx (7 cells x plain/StrictMode + 2 send-start), web/src/pages/next-chats/hooks/__tests__/use-send-single-message-audio-seq.test.tsx (2).
- Re-run this session: both suites pass (`npx jest <both files>`: 2 suites, 18 tests, exit 0). I did not re-run the full Jest suite or the mutants; I relied on the invoker's observed 236/236 and M1-M8 results.

## Verdict
SHIP WITH FIXES. Codex verdict: SHIP WITH FIXES. The fixes are test-only and optional (shapes a-d). The implementation is correct against the design on every path traced. Shape e is pre-existing and should go to the register if it is wanted. F1/F3 are not made worse by this diff and stay deferred to RC-292.
