# RC-292 design v1 review, round 1 of 2 (2026-11-29)

Reviewer: codex gpt-6.2-sol (profile: default), Codex CLI 0.172.0, read-only sandbox; raw output
`/tmp/claude-1000/-home-jo-rf-ragflow-go/1ff33107-173f-417c-aace-47ec2b06b726/scratchpad/codex_rc292_r1.out`.
Every finding below was re-checked against the code by the Claude reviewer agent. Severities were adjusted
where the code did not support them. Findings marked "(agent)" came from that check, not from Codex.
Target: `design.md` (uncommitted), code at `4d023cd18`.

## Impact checked

| Symbol | Tool | Found |
|---|---|---|
| `useSpeech` (message-item) | `codegraph callers` | `AssistantGroupButton` group-button.tsx:70 (from `MessageItem` index.tsx:137-145, `index !== 0` only); tests use-speech-flush.test.ts, hooks/__tests__/use-send-message-with-sse-audio.test.tsx:103. The second `useSpeech` (next-message-item) is out of scope. |
| `audioSeq` writers | grep (CodeGraph does not follow object-property flow) | run-stream.ts:77 (`++audioFlushSeq`), logic-hooks.ts:397/405/409 (`++sseAudioSeq`, last segment id). No other writer. |
| `audioSeq` readers | grep + reads | logic-hooks.ts:315 (layout-effect trim), hooks.ts:132-150, index.tsx:143, group-button.tsx:49-73, use-send-single-message.ts:77-84 (stripped from the multi-chat history), interfaces/database/chat.ts:155/214 (types). |
| `audioFlushSeq` / `sseAudioSeq` | grep | One increment site each, module-level. `sseAudioSeq` is shared by every `useSendMessageWithSse` instance (one per comparison card, next-multiple-chat-box.tsx:117; shared chat; next-search, which has no playback reader). |
| Player lifecycle | read Player.js 1.0.9 (u7w node_modules) | `init` :55-78, `sourceOpenHandle` :79-112, `feed` :117-132, AudioContext queue :133-188. |

## Q1 mechanism (section 1): confirmed

- `feed` throws `MediaSource not opened` until `sourceOpenHandle` sets `mediaSourceOpened` (Player.js:128). The
  hook sets `fed = Boolean(player.current)`, which is already true after `new SpeechPlayer` (hooks.ts:139), then
  swallows the throw (hooks.ts:142-146). The flush is lost and recorded as fed.
- Trigger (a): the row key is `buildMessageUuidWithRole(message)` (use-virtual-messages.ts:45-48). The
  placeholder's assistant id is built from the local question (utils.ts:56), and the first flush's message from
  `answer.id` (utils.ts:34). `applyAnswer` swaps the question id in the same `set` that adds the flush (store.ts:249-264). The
  old row never renders that flush. The new row mounts with it before any player exists. Trigger (b): the
  virtualizer renders only visible items (use-virtual-messages.ts:45 key; virtual-message-list). Confirmed.
- One correction to section 1: on the AudioContext path a feed is accepted as soon as `init()` has been *called*,
  because `useAudioContext` is set synchronously (Player.js:71). Before the call it throws the same MediaSource
  error.

## Findings

| # | Severity | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| 1 | Medium · VERIFIED | Pins / existing RC-275 suite | FAIL (contradiction) | The design says the existing pins "stay green", but two of them conflict with D1/D2. (i) "does not feed a hydrated copy of audio that arrived before the player" expects **0** feeds after mounting with id 6. D1 makes that feed happen once after init (it is design pin 1). (ii) The module-level `fedFlushSeqs` survives between tests, and ids `1` are reused (lines 54, 61, 82) while only `mockFeed` is cleared. Under D2 later cells skip id 1 and the result depends on test order. | use-speech-flush.test.ts:47-49, 54, 61, 82, 87-95; design.md:71 | Rewrite pin 87-95 to expect 1 feed, then 0 for the id-less copy. Add a test-only registry reset, or give each cell fresh ids. State this in section 4. |
| 2 | Medium · VERIFIED (code path), precondition stated (agent) | D2, a never-fed id after the stream ended | FAIL | "A flush that arrived while unmounted plays on remount" also fires after the stream has finished. Precondition: the last audio segment shares the final 60 ms flush window with the final chunk. `mergePendingChunk` keeps the audio, so the stored last message keeps `audio_binary` + `audioSeq` (utils.ts:17-39). If the final chunk flushes alone, `audio_binary` is null and nothing happens (run-stream-audio-seq.test.ts:60-71). A second precondition: the row was not mounted when that flush landed. That is the case after navigating away (the store-backed stream keeps running, run-stream.ts:1-5), after a conversation switch, or when the row is scrolled out. On remount the row mounts from the local list and queues the id. `hydrateFromServer` runs from the parent effect (single-chat-box.tsx:56-71), after the child effects, and it drops `audioSeq` from the props. But D1 does not revoke an entry that is already queued, so the drain still plays a mid-answer fragment, possibly minutes later. | design.md:29-37; utils.ts:17-39; run-stream.ts:71-78; store.ts:142-180; single-chat-box.tsx:56-71 | D2 needs a rule for this case. Options: (a) a never-fed id is due on mount only while its message is still streaming (`MessageItem` has `sendLoading`/`isLast`, index.tsx:169, which is unverified on the share and legacy paths); (b) the drain re-checks that the current props still carry the queued id. Pin: remount after the stream ended with an unfed id → not fed. |
| 3 | Low · VERIFIED | D1, unmount before ready with more than one queued flush | RESIDUAL not recorded | When flushes A and B are queued and the instance unmounts before `init` resolves, the per-instance `pending` is dropped. The new row receives only B, or neither if a later flush without audio replaced the props. Codex rated this High. Downgraded: the window is the time until `sourceopen` fires (estimated at milliseconds; not measured) and needs two flushes inside it (`AnswerFlushIntervalMs` = 60, constants.ts:14) plus a second key change, and trigger (a) happens once per turn. | design.md:29-33, 44-45, 76-77; store.ts:249-264 | Record it in section 5 next to the "missed while unmounted" residual. No mechanism change is needed. |
| 4 | Low · VERIFIED (code) | D1 drain on the AudioContext fallback (Q2d) | FAIL (order) | Each `feed` starts its own `decodeAudioData`, and `schedulePlayback` runs in the order the decodes finish. A synchronous drain of several queued units can therefore play them out of order. Codex reports a read-only Node probe that produced playback order 2, 1 (raw log, probe near line 4777). The Player.js reading alone supports the risk. | Player.js:117-127, 133-157, 172-181 | Drain by concatenating the queued units into one `feed` call. This is also safe on the MediaSource path. Pin: two queued units → one feed of the concatenated bytes. |
| 5 | Low · VERIFIED (pre-existing) | `initialize`, MediaSource absent (Q2d) | FAIL | `MediaSource.isTypeSupported(...)` runs in the options literal before `new SpeechPlayer`. In a browser without a global `MediaSource` this throws a ReferenceError. The library's AudioContext fallback is then unreachable, and the effect leaves an unhandled rejection. D5 does not name this case. | hooks.ts:85-100, 152-154; Player.js:60 | Guard the check (`typeof MediaSource !== 'undefined' && ...`) and catch in the effect. D5 failure state: nothing queued plays. Pre-existing: belongs in the production bug register. The fork has the same line (ragflow_p1 web/src/components/message-item/hooks.ts:95 and next-message-item/hooks.ts:87). |
| 6 | Low · VERIFIED | D5, `init` resolved but `addSourceBuffer` threw | GAP | `initResolve` runs before `addSourceBuffer` (Player.js:81-85). If that call throws, `init()` is fulfilled but `mediaSourceOpened` stays false, so every drained feed throws. D5 already handles this correctly (each throw is logged and the id is not recorded). The design text and pin table just do not name the case. Unlikely because the MIME type is pre-checked. | Player.js:79-112, 128 | One sentence in D5; optional pin. |
| 7 | Low · VERIFIED (code); HTML removal-pause rule from the spec, not tested (agent) | D2 wording, "played" vs "fed" | CLARIFY | A recorded id means the flush was handed to the player, not that it played to the end. Removing the row's `<audio>` from the document pauses it (HTML media removal steps). When a row scrolls out mid-segment, the rest of that flush is cut off and the remount skips it by design. | design.md:36-37; group-button.tsx:113 | Record as accepted residual in section 5. |
| 8 | Low · VERIFIED | Pin table, driver integration | GAP | No cell covers a legacy joined payload (`audio_binary` = undelivered segments, `audioSeq` = last id) that is queued before ready and followed by another committed batch. The existing RC-281 harness waits for init before sending. | use-send-message-with-sse-audio.test.tsx:103-107, 278; logic-hooks.ts:305-320, 395-414 | One integration cell in the RC-281 harness, mounted before init resolves. |

## Verified clean

- Q2a: comparison cards each have their own `useSendMessageWithSse`, so each has its own `pendingAudio`. The
  module-level counter keeps ids distinct across cards and across drivers once D3 is in. Two cards with the same
  bytes still get different ids, so the D2 set does not merge them. StrictMode: the feed effect re-run is deduped
  within the instance, A's cleanup cancels it (and with the same `<audio>` its object URL is overwritten anyway),
  and B drains. This works on condition that cleanup cancels only the drain and does not clear `pending`; pin 9
  guards that.
- Q2b: the cancelled flag plus the `player.current === thisPlayer` check covers a late `init` (pin 6).
- Q2c: the layout effect trims segments up to the delivered id before the next frame is assembled
  (logic-hooks.ts:314-320), so a later joined payload never re-carries a segment whose id the consumer already
  saw. A commit without answer text is not forwarded (`if (answer.answer) addNewestAnswer`), so its id is never
  fed. "Id fed ⇒ skip" is therefore exact for the joined flush.
- Q2e: only the two counter writers exist. `use-send-single-message.ts:77-84` strips `audioSeq` from what is sent
  to the server, and nothing persists it, so ids do not outlive the module and the set cannot collide with ids
  from an earlier page load.
- D4: the id-less paths (history, hydrated copy) are unchanged. Because the string is unchanged, the id-less copy
  of an id-bearing flush is not due (hooks.ts:133-136).

## Tests touched

None run (plan review). The existing suites read are use-speech-flush.test.ts (it conflicts with D1/D2, finding 1),
run-stream-audio-seq.test.ts (it asserts only relative ids, `second > first`, so D3's shared counter keeps it
green), and use-send-message-with-sse-audio.test.tsx (asserts only `audioSeq` undefined/defined at :207-211 and waits
for init before sending at :103-107; it keeps working, but because of the shared registry its ids must not collide
with those in use-speech-flush within one Jest worker. Jest gives each file its own module registry, so the files
cannot collide with each other).

## Pin cells missing (Q3)

Findings 1 (rewrite the existing hydration pin and isolate the registry), 2 (remount after the stream ended), 4
(two queued units become one concatenated feed), 5 (`MediaSource` undefined: no throw, nothing queued plays), and
8 (legacy joined payload queued before ready). One more: a flush with an id queued before ready, followed by an id-less
copy with the same bytes before ready → fed exactly once.

## Verdict

No High findings. Finding 2 needs a new D2 rule, which is a design decision. Finding 1 needs the
pin-contract sentence corrected. Findings 3-8 are one-line additions. Codex's High (finding 3) was downgraded to Low.

REVISE
