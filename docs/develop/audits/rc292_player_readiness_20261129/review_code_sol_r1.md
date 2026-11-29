# RC-292 code review, sol r1 (2026-11-29)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.172.0; findings verified by the Claude reviewer agent.
Scope: `git diff 1ee18b748..356c159c4` (worktree `ragflow_go-rc292`, branch `lab/rc292-player`), against design v3.
Raw Codex output: scratchpad `codex-rc292-r1.out`. Codex verdict: REVISE. Verdict after verification: SHIP WITH FIXES
(severities of F1-F3 lowered: F1 occurs only in dev builds, F2 is a library path and may not be audible, F3 only adds console noise).

## Impact checked

- `useSpeech` (codegraph callers): only `message-item/group-button.tsx` `AssistantGroupButton` (+ two test harnesses).
  `next-message-item/group-button.tsx:80` uses its own `./hooks` `useSpeech` (untouched, D4).
- `AssistantGroupButton` <- `message-item/index.tsx:137` `MessageItem` (`streaming={loading}`); `MessageItem` rendered by
  single-chat-box, next-multiple-chat-box, next-chats share, agent box, agent explore session-chat, agent share,
  agent-log-detail-modal (grep). Only rows with `audioSeq` (written by the two drivers) change behaviour.
- `nextAudioFlushSeq` (codegraph): `logic-hooks.ts` `send`, `run-stream.ts` `flushAnswer`, the counter test. No other `audioSeq` writer
  (grep `audioSeq`: logic-hooks.ts:402-406, run-stream.ts:73).
- `fedFlushSeqs`, `feedNow`, `concatUnits`, refs `ready`/`pending`/`lastSeen`/`streamingAtMount`: local to `useSpeech`.
- `handleRead` -> `speech` -> `player.current.feedWithResponse` (unawaited); library `Player.js` 1.0.9 read for init/feed/destroy.
- App root wraps in `<React.StrictMode>` (`web/src/main.tsx:48`), React ^18.2.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium (dev builds only) | web/src/components/message-item/hooks.ts:147-150,171-173 | Under StrictMode the second feed-effect run sees `lastSeen.seen === true`, so `atMount` is false. A row that mounts with an unfed id while not streaming is queued and drained by the second player, which breaks D2 (ii). | Mark "present at mount" by the flush id: `seqAtMount = useRef(audioSeq)`, at mount iff `audioSeq === seqAtMount.current`. Ids are unique, so this works under StrictMode. Add a StrictMode + `streaming=false` pin (pin 7 under StrictMode). | VERIFIED (code + React 18 strict-effects semantics; Codex probe: 0 feeds on the first player, 1 on the second) |
| F2 | Low | hooks.ts:233-237; Player.js:93-97,280-292 | On an opened MediaSource player, `destroy()` runs `removeSourceBuffer` and then `sourceBuffer.abort()` on the removed buffer. The `abort()` call throws (caught here), so `sourceBufferCache.splice` never runs. If the unmount comes mid-append, MSE queues `updateend`, and the player's handler then calls `audio.play()` and `appendBuffer` on the removed buffer (an uncaught InvalidStateError in the handler). The code comment says `destroy()` only throws before open; it also throws after. | Correct the comment. Either record this as a library residual, or neutralise the element after destroy (for example `audio.removeAttribute('src'); audio.load()`) so a late `play()` has no source. | Code path VERIFIED; audible playback SUSPECTED (the source buffer has been removed) |
| F3 | Low | hooks.ts:128-133 | `speech()` does not await `feedWithResponse`. After unmount, `player.current` is the destroyed player, so a late response or a later chunk rejects with `ReferenceError: SpeechPlayer has been destroyed`, unhandled. Before this diff nothing destroyed the player. | `.catch(console.warn)` on `feedWithResponse`, or skip the call when cancelled. | VERIFIED (library feed:117-119, feedWithResponse:193) |
| F4 | Low | web/src/components/message-item/__tests__/use-speech-flush.test.ts:309-318 | Pin 11b re-renders with identical props, so React skips the feed effect and the `pending.some` dedupe is never reached. The pin passes without the dedupe. The dedupe mutant is killed by pin 11 (StrictMode re-run), not by 11b. | Drop 11b, or rename it and point it at a shape that reaches the dedupe. Pin 11 owns the dedupe. | VERIFIED |
| F5 | Low | web/src/hooks/__tests__/use-send-message-with-sse-audio.test.tsx:651-652 | Pin 15 reads 'a' and 'b' in separate settled `act`s, so it pins two queued flushes that are then concatenated. It does not pin the design's "joined payload queued before ready" cell, where several frames are committed as one flush. | Add a `read(text('a','aa11'), text('b','bb22'))` (one commit) variant before init. | VERIFIED |

Killed: Codex's claim that pin 14 misses a `nextAudioFlushSeq() + 1` driver. That is a contrived mutant against a source-text pin, so it is a style point, not a defect.

## Verified clean

- Mount ordering: the feed effect runs before the init effect. `ready` is false, so a streaming-mount flush is queued and the init continuation drains it (pin 1).
- StrictMode (streaming): the cleanup keeps `pending`, cancels A and destroys it (the throw before open is caught). The re-run feed effect is deduped by `pending.some`. B drains once, and A's late resolve hits `cancelled`.
- `player.current !== instance` guard together with the per-run `cancelled` flag: a stale init never drains or records (pin 6).
- `feedNow` records ids only after `feed` returns (pin 12). Every id-bearing call happens with `ready` true, so `player.current` exists. The RC-347 path (constructor throws) leaves `ready` false, so nothing is recorded.
- Drain: one `feed` of the concatenated units, in queue order (pins 3, 15).
- Id-less branch: today's string-change rule, nothing queued. A history mount is not fed (pin 9). An id-less copy of a queued flush is not fed (pin 13).
- Drivers: the only change is the id source. Callers pass `loading` as `streaming`.
- Pin 16 only asserts that `destroy` was called. That is acceptable in jsdom for its literal claim, but the design's "`audio.paused` stays true" is not pinned (see F2).

## Tests touched

use-speech-flush.test.ts (RC-275 ids renumbered, RC-292 pins 1-9, 11, 11b, 12, 13, 16, 17), use-send-message-with-sse-audio.test.tsx (pin 15),
utils/audio-flush-seq.test.ts (pin 14). Pin 10 is covered by the existing RC-275 string-change test. The reviewer did not re-run them; the caller reported them green.

## Verdict

SHIP WITH FIXES: F1 (with its StrictMode non-streaming pin), F3, F4. Correct the F2 comment and either fix F2 or record it as a residual. F5 is optional.
