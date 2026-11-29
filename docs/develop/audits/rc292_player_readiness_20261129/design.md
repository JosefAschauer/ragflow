# RC-292 lab design v3: speech player readiness (2026-11-29)

Status: design v3 (sol r1 REVISE → v2; sol r2 SHIP WITH FIXES, R2-1..R2-4 folded in; review cap reached), not implemented. Code read at lab `4d023cd18`. Scope: the lab side of RC-292 (the stream-flush
drivers that carry a flush id: `run-stream.ts` and the legacy SSE driver in `logic-hooks.ts`, both consumed by
`components/message-item/hooks.ts` `useSpeech`). The fork-side parts (agent audio driver
`pages/agent/chat/use-send-agent-message.ts`, `components/next-message-item/hooks.ts`, no flush id) are prod's;
this design is the shape prod can mirror.

## 1. Facts (read)

- `openai-speech-stream-player` 1.0.9 (`lib/esm/Player.js`): `init()` creates a `MediaSource` and resolves inside
  `sourceOpenHandle` (the `SourceBuffer` is created in the same synchronous handler, so an `await init()`
  continuation sees it). `feed()` before that throws `MediaSource not opened` (MediaSource path); the AudioContext
  fallback (`useAudioContext`) accepts feeds once `init()` resolved.
- `useSpeech` (`message-item/hooks.ts:70-157`): the feed effect is declared before the initialize effect, so on mount
  it runs with `player.current` undefined (`fed = false`; only a re-run with unchanged values retries, i.e.
  StrictMode). After `new SpeechPlayer` but before `sourceopen`, `feed` throws, the hook logs it and records
  `fed = true`: the flush is lost silently.
- Mount triggers (register RC-292): (a) the lab main chat's first flush swaps the placeholder id for the server turn
  id (`chat-stream/store.ts:251-262`), the virtualizer key changes and the row remounts with that flush in its props;
  (b) a streaming row scrolled out of view and back remounts with the latest flush.
- Flush ids: `run-stream.ts:36` `let audioFlushSeq` and `logic-hooks.ts:296` `let sseAudioSeq`, both module-level,
  both start at 0: unique per driver, not across drivers.
- A message without a flush id (history, agent driver) uses the string-change rule; on mount it is never fed today
  (no player yet), so history audio does not autoplay.

## 2. Decisions (v2: sol r1 REVISE, findings 1-8, record `review_sol_r1.md`)

- **D1 per-instance readiness.** `useSpeech` keeps `ready` (the current player's `init()` resolved and this effect run
  was not cleaned up) and an ordered `pending: {seq?, units}[]`. A due flush is fed when ready, else queued. After
  `await init()`, if the effect was not cleaned up and `player.current` is still that player, drain `pending` as ONE
  `feed` of the concatenated units (r1 #4: the AudioContext fallback decodes each feed asynchronously and schedules
  in decode-completion order, so separate feeds can play out of order). The initialize effect's cleanup sets a
  cancelled flag (unmount, StrictMode re-run) and does not clear `pending` (StrictMode's second run drains it). A
  cancelled instance never drains or records. The same cleanup silences that run's player (sol r2 R2-2): a player
  without a rendered `<audio>` (share page, `showLoudspeaker=false`) plays through a detached `new Audio()` that an
  unmount does not pause, and v2's mount feed would otherwise overlap it with the next row's player. `pause()` alone
  is not enough (the library's `updateend` handler restarts playback while appends are queued); the cleanup calls
  `destroy()` (pauses, then marks destroyed) inside try/catch, because `destroy()` throws before `sourceopen`.
- **D2 one fed registry across instances, gated on mount by streaming (r1 #2).** Module-level
  `fedFlushSeqs: Set<number>` in `message-item/hooks.ts`; an id is added only when `feed` returned without throwing.
  A flush with an id is due iff its id is not in the set AND either (i) it reached this instance by a prop change
  after mount (today's rule; a final flush batched with the stream's end still plays on a mounted row), or (ii) it
  was present at this instance's mount and the row is streaming. "Streaming" is a new `useSpeech` argument fed from
  `MessageItem`'s existing `loading` prop through `AssistantGroupButton`: every caller that renders flush ids
  (`single-chat-box.tsx:91-95`, `next-multiple-chat-box.tsx:271-275`, `share/index.tsx:86-90`) computes it as
  assistant ∧ `sendLoading` ∧ last row. So trigger (a) (id swap mid-stream) and (b) (scroll back mid-stream) feed an
  unplayed flush once, a played one is skipped, and a row remounted after the stream ended (navigation,
  conversation switch, scroll back) never autoplays a stale fragment. Queued ids are de-duplicated within an instance;
  an id-less copy with the same bytes as a queued or fed id is not due (D4).
- **D3 one id sequence.** Both drivers draw from one module `src/utils/audio-flush-seq.ts` (`nextAudioFlushSeq()`),
  so ids never repeat across drivers; the two local counters are deleted.
- **D4 no flush id: unchanged.** Without an id the string-change rule stays and nothing is queued: a history message
  mounted with audio still does not autoplay; the agent driver (fork side) is untouched.
- **D5 failures.** A `feed` that throws on a ready player is logged and not recorded (no retry in this instance; a
  later remount while streaming may feed it). This covers `addSourceBuffer` throwing inside `sourceopen` after
  `init()` resolved (r1 #6: every later feed throws). `init()` rejection: nothing drains; pending is dropped with the
  instance. No `MediaSource` at all: `MediaSource.isTypeSupported` throws before `new SpeechPlayer`
  (`hooks.ts:95`, fork the same), so the AudioContext fallback is unreachable; pre-existing, registered separately
  (r1 #5), not changed here.
- Bound: the set holds one integer per audio flush of the page session; no cap (a cap would re-open replay).

## 3. Impact

`useSpeech` callers: `message-item/group-button.tsx:70` (props `audioBinary`, `audioSeq` and, new, `streaming` =
`loading` from `message-item/index.tsx:137-145`); rendered by `next-chats` single/multiple chat boxes and share page, agent chat box,
agent explore session chat, agent share, agent log detail modal. Only rows with an `audioSeq` change behaviour. Counter
writers: `run-stream.ts:77`, `logic-hooks.ts:397` (only those two). `next-message-item/hooks.ts` not touched.

## 4. Pins (`message-item/__tests__/use-speech-flush.test.ts` + a counter test; one cell each, each with a mutant)

The registry is module-level and Jest isolates modules per file only: every pin in the file uses ids no other pin
uses (the existing RC-275 pins are renumbered; r1 #1). The existing pin "does not feed a hydrated copy of audio that
arrived before the player" (mount with id 6, not streaming) stays and is now the D2 (ii) negative cell. Mock player:
`init` resolves on a test-controlled deferred; `feed` can be made to throw.

| # | Shape | Expected |
|---|---|---|
| 1 | Mount streaming with an id, before init resolves | Fed once, after init |
| 2 | New flush (prop change) after `new SpeechPlayer`, before init resolves | Queued, fed on init |
| 3 | Two flushes, same string, two ids, both before ready | One feed of both units, in order |
| 4 | Remount streaming with an id fed by the first instance | Not fed again |
| 5 | First instance unmounts before ready; second mounts streaming with that id | Fed once by the second |
| 6 | Unmounted instance whose init resolves late | Does not feed or record |
| 7 | Mount NOT streaming with an unfed id (stream ended while unmounted) | Not fed |
| 8 | Mounted, ready, final flush arrives in the same render as streaming → false | Fed |
| 9 | No id, mounted with audio before ready (history) | Not fed |
| 10 | No id, string change after ready | Fed (rule unchanged) |
| 11 | StrictMode mount streaming with an id | Fed once |
| 12 | `feed` throws on a ready player | Not recorded; a streaming remount feeds it |
| 13 | Id queued before ready, then an id-less copy with the same bytes before ready | Fed once |
| 14 | Both drivers | Draw distinct ids from one sequence |
| 15 | Legacy driver (RC-281 harness): joined payload queued before ready, then a second batch | Each segment fed once, in order |

| 16 | Unmount while the player is playing (no rendered `<audio>`) | Player destroyed; `audio.paused` stays true |
| 17 | Unmount before `sourceopen` | Cleanup does not throw |

Existing RC-275/RC-281 pins stay green after the renumbering, except the existing StrictMode pin
(`use-speech-flush.test.ts:81-85`, mount with id 1, no streaming argument, expects one feed): under D2 (ii) it
becomes pin 11 (streaming, fresh id); sol r2 R2-1.

## 5. Open

- Prod mirror: the agent driver has no flush id; giving it one (D3) is prod's decision.
- A row unmounted for several flushes plays only the latest flush string on remount (the props hold only that);
  earlier flushes missed while unmounted are lost (same as the fork).
- Residual (r1 #3): two flushes queued in an instance that unmounts before `sourceopen` (milliseconds, unmeasured)
  lose all but the one the next row's props carry.
- Residual (r1 #7): "fed" means handed to the player, not finished playing; a row scrolled out mid-segment pauses
  with its `<audio>` element, and the remount skips that segment by design.
- Residual (sol r2 R2-3, pre-existing): when the flush that first carries the server id commits together with the
  stream end (legacy driver: server id first seen on the final frame, EOF in the same task, VERIFIED; single chat
  SUSPECTED), the fresh row mounts not streaming (D2 ii) and its unfed final flush is not played, as today.
- Residual (code review r1 F2, library 1.0.9): on an opened player `destroy()` pauses, then throws at
  `sourceBuffer.abort()` after `removeSourceBuffer`, so its append cache is not cleared; an unmount during an append
  can let a queued `updateend` call `audio.play()` again (audible effect SUSPECTED, not observable in jsdom).
- Implementation notes (code review r1): "present at mount" is decided by the flush id (`seqAtMount`), not by the
  first effect run, because StrictMode re-runs the effect with the mount props (F1); read-aloud's
  `feedWithResponse` is awaited in try/catch, since the player can be destroyed while the speech loads (F3).
- Residual (sol r2 R2-4, pre-existing, library): on the AudioContext path a ready feed can overtake the drained
  concatenation (decode-completion order), as between ordinary flushes today; unreachable until RC-347 is fixed.
