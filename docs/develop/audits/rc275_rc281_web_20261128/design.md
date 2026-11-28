# RC-275 port + RC-281 — design (lab web, 2026-11-28)

Branch `lab/rc275-web`, worktree `/home/jo/rf/ragflow_go-rc275`, base `da6ea8f89`.

## Hard facts

- Fork fix: `ragflow_p1` `1b086eb2d` (invariant 264). `run-stream` stamps every flush that carries audio with a
  module-wide `audioSeq`; `useSpeech` (`components/message-item/hooks.ts`) feeds on a new string or a new defined id;
  a re-run with unchanged values retries only a feed that found no player.
- Lab `components/message-item/hooks.ts` was byte-identical to the fork's pre-fix file; the fork hunks for
  `message-item/{hooks,group-button,index}.tsx`, `interfaces/database/chat.ts`, `chat-stream/run-stream.ts` and both
  run-stream tests apply cleanly (`git apply`, done in the worktree).
- Lab differs from the fork in one place that matters: the main chat request (`services/chat-completion-stream.ts`)
  sends `question` + `files`, never the message history. So the fork's `omitAudioSeq` request strip has no lab
  target; the fork's strip pin is replaced (see U3).
- Renderers of `message-item` (`useSpeech` with `audioSeq`): main chat `single-chat-box.tsx` (store from
  `run-stream`), multi-chat `next-multiple-chat-box.tsx` (one `useSendSingleMessage` → one `useSendMessageWithSse`
  per box) and the chat share page `share/index.tsx`. The share page passes `showLoudspeaker={false}`, which hides the button
  and the `<audio>` element only: `useSpeech` still builds a `SpeechPlayer` whose element falls back to `new Audio()`
  (`openai-speech-stream-player/lib/cjs/Player.js:38`), so stream audio does play there (sol design r1 F2). `floating-chat-widget.tsx` uses
  `useSendSharedMessage` but does not render `message-item` (no `useSpeech`). So RC-281 reaches the share page and the multi-chat box. Agent pages use `next-message-item`; out of scope (RC-292, as in the fork).
- `useSendMessageWithSse.send` (`logic-hooks.ts:331-389`) calls `setAnswer(prev => ({...d, answer: merge…}))` once
  per SSE frame. `audio_binary` is newest-wins: frames that React batches into one render lose their earlier audio
  (RC-281), and two consecutive renders with the same audio string feed once (RC-275 class). The fork's shared path
  is identical here (RC-281 applies to the fork too; register line to add).
- Consumers copy each committed `answer` into the message list with a passive effect (`addNewestAnswer`, which spreads
  `answer`, so any `audioSeq` field lands on the message).
- No caller passes `chatBoxId` to `send` (grep over `web/src`, non-test); in production each hook instance runs one
  stream at a time (`done` gates `handlePressEnter`; the share page's `fetchSessionId` runs at mount before input is
  possible). In development StrictMode runs `fetchSessionId` twice on one instance (sol r1 F5; dev only).
- Request bodies that can carry `IMessage` objects (sweep of `web/src`): only `use-send-single-message.ts`
  (`messages: [...currentMessages | derivedMessages, message]`). Main chat `requestChatCompletionStream` (send and
  regenerate) sends `question` + `files`; shared chat sends `question`; next-search sends `question`;
  `use-chat-request.ts:368-383` only reads a session. Go decodes `messages` as generic maps (`chat_fork.go:447`,
  `chat_session.go:1105-1135`); whether an unknown key persists was not traced, so strip regardless.
- React `^18.2.0`: `setAnswer` is a plain (default-lane, non-transition) update.
- `use-send-single-message.ts` (multi-chat) sends `messages: [...derivedMessages, message]` to `api.completionUrl`, so
  a client-only field on a derived message reaches the backend unless stripped.
- Tests: Jest only (borrowed `deps-dd5208c0` node_modules), oxfmt, tsc baseline 61 pre-existing errors.

## Units

**U1 — RC-275 main-chat port (done: fork hunks applied; seam test adapted to the lab's `question` request and the
fork's request-strip cell dropped; 3 suites, 21 passed).** Input: fork diff. Output: `audioSeq` on store messages; `useSpeech`
feed rule. Failure state: a hunk not applying → stop and diff by hand (did not occur).

**U2 — RC-281 shared/multi SSE buffer (`logic-hooks.ts`).** Per-segment buffer in the hook:

- `pendingAudio = useRef<{ seq: number; audio: string }[]>([])`, module-wide counter `sseAudioSeq` (never repeats,
  like `audioFlushSeq`).
- Per frame in `send`: if `d.audio_binary` is non-empty, push `{ seq: ++sseAudioSeq, audio }`. Then compute
  `audio = pendingAudio.map(a => a.audio).join('')` and `seq = pendingAudio.at(-1)?.seq` *outside* the updater, and
  call `setAnswer(prev => ({ ...d, answer: merge…, audio_binary: audio || d.audio_binary, audioSeq: seq, … }))`.
  A frame without audio then still carries the undelivered segments (a final `audio_binary: null` cannot erase them).
- Delivery: `useLayoutEffect(() => { if (answer.answer) drop entries with seq <= answer.audioSeq }, [answer])`.
  The `answer.answer` guard matches every consumer's forward condition (`if (answer.answer) addNewestAnswer(answer)`):
  audio on a commit with empty text stays buffered and rides the next committed text. The joined string is fixed
  when the frame is enqueued; a default-lane (non-transition) render runs render + commit + layout effects in one
  task, so no frame is enqueued between a commit and its drop. The `<=` rule stays correct if a commit carries an
  older seq. The "separate renders" pin guards this assumption.
- At the start of `send`: reset `pendingAudio`, clear the previous stream's 1 s reset timer and set an empty
  answer, so a send within that second neither prepends the old text nor gets blanked mid-stream (sol r1 F4,
  pre-existing text defect, folded here).
- Feed: `useSpeech` sees a new defined `audioSeq` per delivered batch and feeds the joined string (hex of
  concatenated audio bytes, as `mergePendingChunk` already does for the main chat).
- Failure state: a frame whose JSON parse fails is skipped as today (no push).

**U3 — strip `audioSeq` from requests.** `use-send-single-message.ts` maps `messages` through
`omit(m, 'audioSeq')` before `send`. The `chat.ts` comment names the real strip sites. Failure state: none (pure).

**U4 — pins (Jest).**

| Cell | Path | Asserts |
|---|---|---|
| fork `use-speech-flush.test.ts` (7 cells) | `useSpeech` | as fork |
| fork `run-stream-audio.test.ts` RC-275 block (3 cells) | run-stream stamping | as fork |
| `run-stream-audio-seq.test.ts` cell 1 | run-stream → real store | ids on store messages |
| new: batched frames | `useSendMessageWithSse` with a fetch mock whose body delivers 3 audio frames in one read | final committed answer carries all three segments in order, one new `audioSeq` |
| new: separate renders | frames in separate reads, `act` between | each answer carries only its own segment, distinct ids; identical strings get distinct ids |
| new: audio-less final | audio frame + `{audio_binary:null, final:true}` in one read | committed audio kept |
| new: no audio | frames without audio | `audioSeq` undefined on every answer |
| new: seam to the player | `useSendMessageWithSse` + `useSelectDerivedMessages` + the consumers' effect, batched read and two back-to-back reads | each segment lands on the derived assistant message exactly once, with a new `audioSeq` |
| new: audio before text | audio frame with empty answer, then a text frame (separate reads) | the audio reaches the derived message with the text frame |
| new: multi-chat strip | `useSendSingleMessage` | `send` body messages carry no `audioSeq`, keep `audio_binary` |

Mutation checks: remove the stamp, remove the layout-effect drop, newest-wins audio, drop the strip, revert the
`useSpeech` rule → each must fail at least one cell.

## Impact checked

CodeGraph `impact`: `useSendMessageWithSse` → next-search `useSendQuestion`/`useSearching`, `useSendSharedMessage`
(share page, floating widget), `useSendSingleMessage` (multi-chat box). `useSpeech` (message-item) →
`AssistantGroupButton` → `MessageItem` (single, multi, share). `runChatCompletionStream` → `use-send-chat-message`
(`sendMessage`, `regenerateMessage`, `handlePressEnter`), `single-chat-box`. `useSendSingleMessage` → `ChatCard`,
`MultipleChatBox`. Next-search carries no audio: `audioSeq` stays undefined there.

## Out of scope

`next-message-item` / agent driver and `SpeechPlayer` pre-`sourceopen` loss (RC-292); RC-282/283 (Go).

## Review and results

- sol design r1 (`gpt-6.2-sol`): SHIP WITH FIXES. F2, F5 facts corrected above; F4 folded into U2; F6 mechanism
  confirmed; F7 strip site complete; F8 cells added (seam to the real `useSpeech`, share-shaped frames with `id: null`
  and the Go final `{answer:'', audio_binary, final:true}`, reset at send start, second send within 1 s, StrictMode
  run of every U2 cell, strip of caller history and of the box's own messages).
- Not fixed here, recorded under RC-292 (player readiness, the fork's residual for a message that mounts with audio
  present): F1, lab trigger — the main chat's first audio flush also swaps the placeholder id for the server turn id
  (`chat-stream/store.ts:253-266`), the virtualizer key changes, the row remounts and its feed runs before the player
  exists, so that flush is not played (answers without reasoning; the fork keeps its client id); F3 — a streaming row
  scrolled out of view remounts without a player and loses audio fed meanwhile (fork the same).
- Pins: `hooks/__tests__/use-send-message-with-sse-audio.test.tsx` (16 cells: 7 shapes × plain/StrictMode, 2 send-start
  cells), `pages/next-chats/hooks/__tests__/use-send-single-message-audio-seq.test.tsx` (2), plus the ported fork suites
  (3 suites, 21). Mutants M1-M8 (no stamp, no drop, newest-wins, no reset, no strip, drop without the text guard, no
  stale-answer reset, string-only `useSpeech`) all KILLED (`mutants.txt`).
- Full Jest 236/236 suites, 1850 tests; oxfmt clean on touched files; `tsc --noEmit` 61 errors = baseline, none in
  touched files.
- sol code r1 (`review_code_r1_sol.md`): SHIP WITH FIXES, fixes = optional cells; added: a final with full text,
  audio and a server id; two audio frames in one render after a delivered one; the boolean end frame + `[DONE]`; audio
  left pending by an aborted stream. Shape e (overlapping sends on one instance) registered as an RC-281 residual.
  Suite now 20 cells; mutants re-run, M1-M8 KILLED (`mutants.txt`).
