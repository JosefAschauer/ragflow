Reviewer: codex gpt-6.2-sol (profile: default), Codex binary 0.172.0. Every finding below was re-checked against the code by the agent. Severities were adjusted where noted.

# Review r1: RC-275/RC-281 web design (design.md, U1 diff in /home/jo/rf/ragflow_go-rc275)

Path root: all relative paths are under /home/jo/rf/ragflow_go-rc275. `web/src/` is omitted for frontend files, and `internal/` paths are Go.

## Impact checked
- useSendMessageWithSse: CodeGraph `impact` (run in /home/jo/rf/ragflow_go) shows three hooks use it.
  - useSendSingleMessage (use-send-single-message.ts:36), which ChatCard in next-multiple-chat-box uses.
  - useSendSharedMessage (use-send-shared-message.ts:53), which the share page ChatContainer and floating-chat-widget use.
  - useSendQuestion/useSearching (next-search/hooks.ts:335).
  - A literal grep found no other hook call sites.
- addNewestAnswer: CodeGraph `callers` finds two passive effects. Both gate on `if (answer.answer)`.
  - use-send-single-message.ts:50-54
  - use-send-shared-message.ts:124-128
- useSpeech (message-item): CodeGraph `callers` finds only AssistantGroupButton (group-button.tsx:68). next-message-item has its own useSpeech (RC-292, out of scope).
- runChatCompletionStream (Codex, CodeGraph): main-chat sendMessage/regenerate.
- useRegenerateMessage (logic-hooks.ts:680) could forward derived messages. CodeGraph finds 0 callers, so it is a dead export.
- `send` passed as a value: I could not call Serena `find_referencing_symbols` from this agent (deferred MCP tools were not surfaced). This is a GAP. A grep for `\bsend\b` in the three hooks found it only called inside the hooks' own callbacks and listed in useCallback dependency arrays (for example next-search/hooks.ts:361,382). It is never passed to another function.
- Root/runtime: createRoot + React.StrictMode (main.tsx:47-51). Installed react-dom is 18.3.1 (borrowed deps-dd5208c0). No startTransition or useDeferredValue in logic-hooks.ts, next-chats/hooks or chat-box.
- Tree check after Codex: tracked files are unchanged. A new untracked `.serena/` directory appeared in /home/jo/rf/ragflow_go-rc275 during the run. It was not in the first snapshot. I left it in place.

## Findings

### F1
- UNIT: U1
- Severity: Medium
- VERDICT: lab-specific divergence. In the main chat, the first audio-bearing flush of each answer is never fed. This is pre-existing in the lab and is not a regression from U1. Codex rated it High; I downgraded it because it predates U1.
- REASON: The lab sends `question` only, so Go generates the turn id. On the first flush, the store swaps the placeholder id for that server id. The row key `assistant_<id>` changes, so MessageItem remounts. In the new instance, the feed effect runs before the initialize effect creates the player. `player.current` is undefined, so the flush is dropped (`fed=false`). Nothing retries it in production. The fork sends `messages` with the client id, so its key stays stable.
- EVIDENCE:
  - services/chat-completion-stream.ts:70-76 (body has no messages)
  - internal/service/chat_session.go:1714-1717 (the id is generated when absent)
  - chat-stream/store.ts:253-266 (re-keys to answer.id)
  - chat-stream/utils.ts:34,56 (placeholder id is the client uuid; answer id is the server id)
  - hooks/use-virtual-messages.ts:45-48 (row key)
  - message-item/hooks.ts:85-86,129-154 (player created in a later effect than the feed)
  - internal/service/chat_pipeline.go:1177-1179 (TTS on non-final text deltas)
- Coincidence check: the main-chat stream has no audio-less opener frame. The first delta frame carries the text, its TTS audio and the server id (chat_session.go:1551-1561, chat_pipeline.go:1177-1179). run-stream flushes the first chunk immediately (run-stream.ts:103-108), so the id swap and the first audio arrive on the same flush. Exception: with reasoning on, the first frame is a start_to_think marker without audio, so the swap happens there and no audio is lost.
- STATUS: VERIFIED (source) for non-reasoning answers. Codex also ran a production remount probe.
- SCOPE: main-chat row identity (keep the placeholder key, or give the assistant a stable key across the id swap) or a pending-feed retry in useSpeech once the player exists. Plus one main-chat seam cell: first flush carries audio and swaps the id, then assert one feed. This may go to the register as a lab parity gap instead of this branch.

### F2
- UNIT: U2 (design hard fact)
- Severity: Medium
- VERDICT: the reach is wrong. The share page does play stream audio.
- REASON: `showLoudspeaker={false}` hides only the button and the `<audio>` element. AssistantGroupButton still calls useSpeech, which builds `new SpeechPlayer({audio: ref.current!})` with a null ref. The player then falls back to `new Audio()` and calls `audio.play()` on updateend. Both share-page streams (share/index.tsx and useSendSharedMessage) are therefore in RC-281 player reach, not only the multi-chat box.
- EVIDENCE:
  - group-button.tsx:68-72 (unconditional useSpeech)
  - group-button.tsx:95-113 (conditional `<audio>`)
  - message-item/hooks.ts:85-86
  - node_modules/openai-speech-stream-player/lib/cjs/Player.js:38 (`options.audio || new Audio()`)
  - Player.js:96-98 (play on updateend)
- STATUS: VERIFIED.
- SCOPE: correct the hard fact. Add a shared-path cell to U4 (useSendSharedMessage + derived message + useSpeech feed count). No code change in U2 itself.

### F3
- UNIT: U2 (exactly-once claim)
- Severity: Low-Medium, pre-existing
- VERDICT: "fed exactly once" holds only while the assistant row stays mounted.
- REASON: The multi-chat and share lists are virtualized (overscan 4). If a user scrolls the streaming row out of range, the row unmounts. When it comes back, the new useSpeech starts with an empty `lastFed` and no player, so production loses the unseen batch. Under StrictMode in dev, the mount re-run feeds player #1, and then the second initialize replaces it with player #2, so the fed audio is lost or duplicated. This lifecycle is the same before and after U2, and the fork has it too.
- EVIDENCE:
  - next-multiple-chat-box.tsx:265-288
  - virtual-message-list/index.tsx:39-45
  - message-item/hooks.ts:75-86,129-154
  - __tests__/use-speech-flush.test.ts:87-91 (the StrictMode pin counts feeds globally, not per player)
- STATUS: production loss VERIFIED (source). The dev player replacement is VERIFIED by Codex probe; I did not re-run it.
- SCOPE: record the gap in the register. Do not fix it in U2. If pinned, count feeds per player instance.

### F4
- UNIT: U2 (send start)
- Severity: Medium, pre-existing text defect (not audio)
- VERDICT: resetting only `pendingAudio` at send start leaves the previous request's `answer` and its 1 s `resetAnswer` timer alive.
- REASON: Suppose stream B starts within 1 s of A ending or aborting (multi-chat gates on `done`, which turns true before the timer fires). B's first delta merges onto A's text through `mergeAnswerChunk(prev.answer, d)`. A's timer can then fire mid-B and blank B's accumulated prefix, until B's final frame repairs it. U2's audio is safe here, because each updater overwrites `audio_binary` and `audioSeq` from B's own buffer. The visible text is not safe.
- EVIDENCE:
  - logic-hooks.ts:305-313 (timer)
  - logic-hooks.ts:332-334 (send start does not clear it)
  - logic-hooks.ts:366-373 (merge on prev)
  - logic-hooks.ts:385-386
  - use-send-single-message.ts:120
- STATUS: VERIFIED (source). Codex also ran a controlled-reader probe.
- SCOPE: this is a cheap fix inside U2's "reset at send start": clearTimeout(timer.current) and setAnswer({}) together with the pendingAudio reset. Otherwise, add it to the register as pre-existing.

### F5
- UNIT: U2 (design hard fact "one stream per hook instance")
- Severity: Low, dev-only
- VERDICT: the fact is not literally true in development.
- REASON: StrictMode double-runs the share page mount effect, so `fetchSessionId` starts two concurrent `send` calls on one hook instance. Each resets `pendingAudio` and swaps `sseRef` without aborting the other. Production (no double effect) is unaffected. Whether the empty-question handshake carries TTS audio was not traced.
- EVIDENCE: use-send-shared-message.ts:110-122; logic-hooks.ts:301-303,332.
- STATUS: SUSPECTED impact (dev only).
- SCOPE: correct the hard fact. No code change is required.

### F6
- UNIT: U2 core mechanism
- Severity: none
- VERDICT: correct for one active request per hook while the row stays mounted.
- REASON:
  - The joined string and seq are captured outside the updater, so StrictMode's double-invoked updaters are pure.
  - Default-lane updates in React 18.2/18.3 render synchronously (not time-sliced). Render, commit and layout effects run in one macrotask, and reader frames arrive as microtasks, so no frame is enqueued between a commit and its drop.
  - The layout-effect drop runs before the consumers' passive forward of the same commit.
  - React flushes pending passive effects before the next commit, so each committed answer is forwarded before the next one.
  - The drop gate `answer.answer` equals the consumer gate. `answer.answer` is accumulated text, so after the first text it stays truthy. Audio-only commits before any text stay buffered.
  - A Go chatbot final frame with empty `answer` and audio (bot_completion.go:547-562) keeps the accumulated text through mergeAnswerChunk, so it is delivered.
  - Row keys stay stable on both U2 paths:
    - Chatbot (share) frames always carry `"id": nil` (bot_completion.go:107-112), so addNewestAnswer keeps the placeholder id and the share row never re-keys.
    - The multi-chat request sends the client id on the last message (use-send-single-message.ts:77-82,136-141). Go keeps a non-empty message id (chat_session.go:1714-1717), so answer.id equals the placeholder id and the row does not re-key.
    - This is what separates U2's paths from F1.
  - addNewestAnswer spreads `answer` (logic-hooks.ts:518-519), so `audioSeq` reaches the message.
  - Concatenating hex strings matches run-stream's mergePendingChunk (chat-stream/utils.ts:22).
- Residual risk (Low): the "one task" scheduler assumption cannot be pinned under jsdom/`act`, because act flushes synchronously. The "separate renders" cell pins the buffer logic, not the scheduler, so the design overstates what it guards.
- STATUS: VERIFIED (source).
- SCOPE: none.

### F7
- UNIT: U3
- Severity: none
- VERDICT: the strip site is complete, provided the omit is applied to the assembled array.
- REASON: use-send-single-message.ts:77-82 is the only body that serializes `IMessage` objects. It must cover the explicit `messages` branch (from server currentMessages), the `derivedMessages` fallback, and the appended `message`. Other bodies send only scalars:
  - main chat send/regenerate: chat-store messages, which now carry audioSeq from U1, never enter its body (chat-completion-stream.ts:70-83)
  - shared: use-send-shared-message.ts:73-81
  - next-search: next-search/hooks.ts:361
  - useRegenerateMessage: dead
  - also checked: use-send-chat-message.ts:36-85 and :272-285 only read or return store messages, and use-select-conversation-list.ts:50-70 builds a local list. Neither is a request body.
- STATUS: VERIFIED.
- SCOPE: none beyond U3 as designed.

### F8
- UNIT: U4
- Severity: Medium
- VERDICT: the pin table misses cells.
- REASON: The "seam to the player" cell stops at the derived message. No cell runs the U2 prop sequence through the real useSpeech, and none covers the share path or request lifecycle. Missing cells:
  1. Multi-chat: real useSendSingleMessage + derived message + MessageItem/AssistantGroupButton (real useSpeech, mocked player). Cover batched and back-to-back deliveries, identical segments in separate commits, and an audio-less commit after delivery (no re-feed). Count feeds. Use the real hook, not a replica of the consumer effect.
  2. Shared path (F2): useSendSharedMessage with a null frame id (fallback to the placeholder id), `showLoudspeaker={false}`, and a Go-shaped final frame `{answer:'', audio_binary:X, final:true}` after earlier text. The audio must be delivered once.
  3. Reset at send start: stream 1 leaves undelivered audio (audio with empty text, then EOF or abort). Stream 2's first text commit must not carry it. "Remove the reset" is also missing from the mutation list.
  4. If F4 is fixed in U2: EOF or abort, then a send within 1 s. B's text must not carry A's prefix, and A's timer must not blank B.
  5. StrictMode wrapper on the U2 hook cells. This guards a regression that moves the push or join into the updater, which would duplicate audio.
  6. Multi-chat strip: exercise the `derivedMessages` fallback branch, which is where audioSeq lives (a first stream delivered audio, then a second send), separately from the explicit `messages` branch. Assert on the serialized body.
  7. (Optional, Low) Main-chat first-flush id swap (F1), if F1 is fixed on this branch.
- EVIDENCE: design.md:70-84; use-send-single-message.ts:77-82; bot_completion.go:547-562; use-send-shared-message.ts:124-128.
- STATUS: VERIFIED against the table and code paths.
- SCOPE: U4 test files only, plus the U2 change if F4 is fixed.

## Codex findings rejected or downgraded
- "U1 High": downgraded to Medium (F1). The loss existed before U1, since the old effect also fed `player.current?` at mount. It is a lab parity gap, not a U1 regression.
- "U2 High: exactly-once stops at the derived message (virtual remount, StrictMode replay)": downgraded (F3). This is the pre-existing row lifecycle, not U2 logic.
- "U2 High: isolate the answer and reset timer per request": downgraded (F4). It is a real but pre-existing text defect, and U2's audio is not affected.
- "U2 High: overlapping requests": downgraded to Low (F5). It is dev-only StrictMode.
- "Next-search consumer cell": dropped as low value. The search SSE carries no audio, and the generic "no audio" cell covers `audioSeq` staying undefined.

## Verified clean
- U1 hunks for hooks.ts, group-button.tsx, index.tsx and run-stream.ts are byte-identical to fork 1b086eb2d (+/- line diff is empty). Dropping the fork's `omitAudioSeq` is correct, because the lab body has no `messages`.
- U2 buffer, drop and forward ordering under React 18 createRoot + StrictMode (F6).
- U3 strip completeness (F7).

## Tests touched
None run by this review. Design review only; no files modified.

## Verdict
SHIP WITH FIXES. The U2 mechanism is sound, and no U2 path re-keys its row (F6). The fixes are design and pin edits:
- Correct the share-page reach (F2) and the one-stream fact (F5).
- Add the U4 cells in F8.
- Decide whether F4's timer and answer reset is folded into U2's send-start reset (recommended, one line) or registered.
- Register F1 (main-chat id-swap first-flush loss) and F3 (virtual-row remount) as pre-existing lab gaps, unless F1 is fixed on this branch.

