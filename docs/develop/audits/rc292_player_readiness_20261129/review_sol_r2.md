# RC-292 design v2 review, round 2 of 2 (final) (2026-11-29)

Reviewer: codex gpt-6.2-sol (profile: default), Codex CLI 0.172.0, read-only sandbox, exit 0; raw output
`/tmp/claude-1000/-home-jo-rf-ragflow-go/1ff33107-173f-417c-aace-47ec2b06b726/scratchpad/codex_rc292_r2.out`.
The Claude reviewer agent re-checked every Codex finding against the code. Where the code did not support
a status or severity, it was changed, and the change is marked "(agent)". The tree was clean after the
Codex run (`git status --short` shows no tracked changes).
Target: `design.md` v2 at `cc919c756`. Library: Player.js 1.0.9 (u7w node_modules).

## Impact checked

| Symbol | Tool | Found |
|---|---|---|
| `useSpeech` (message-item) | `codegraph callers` | `AssistantGroupButton` group-button.tsx:70, test harnesses use-speech-flush.test.ts:36/82/89, `useHarness` use-send-message-with-sse-audio.test.tsx:103. The next-message-item `useSpeech` is out of scope. |
| `MessageItem` `loading` (D2 streaming source) | read callers (codegraph traced SingleChatBox, ChatCard, ChatContainer → MessageItem) | single-chat-box.tsx:91-95 (`sendLoading` = `useIsChatStreaming`, use-send-chat-message.ts:38/277); next-multiple-chat-box.tsx:271-275 and share/index.tsx:86-90 (`sendLoading` = `!done`, use-send-single-message.ts:167, use-send-shared-message.ts:163). |
| `applyAnswer` / `beginStream` / `endStream` | read (codegraph misses the destructured zustand call, run-stream.ts:47) | beginStream sets `isStreaming` true (store.ts:210-235) before any flush; applyAnswer keeps it and swaps the question id in the same set (store.ts:237-279); `finally { flushAnswer(); endStream() }` back to back (run-stream.ts:138-143). |
| Legacy driver `done` | read | `setDoneValue(body,false)` before fetch (logic-hooks.ts:363); true after loop exit or catch (logic-hooks.ts:426/430). Messages reach the list in a passive effect one render later (use-send-single-message.ts:50-54, use-send-shared-message.ts:124-128). `chatBoxId` is never set in a body (grep), so `done` is the flag used. |
| Row key | read | `buildMessageUuidWithRole` = `role_id` (utils/chat.ts:79-83, use-virtual-messages.ts:47). Single chat: assistant id = `answer.id` on each flush (chat-stream/utils.ts:34-37). Legacy: `answer.id || previous id` (logic-hooks.ts:567-570). |
| Player construction | read Player.js | `this.audio = options.audio \|\| new Audio()` (Player.js:35-36): with `showLoudspeaker=false` (share/index.tsx:96) the ref is null (group-button.tsx:95-114), so the player gets a detached `Audio`. |

## Q1: r1 findings 1-8

| r1 # | Status | Evidence |
|---|---|---|
| 1 | PARTIAL (agent; Codex: RESOLVED) | Unique ids per pin settle the registry leak (design.md:68-70), and the hydration pin is restated as the D2 (ii) negative cell (design.md:69-71). But the existing pin "feeds audio present at mount once when StrictMode re-runs the effects" (use-speech-flush.test.ts:81-85) calls `useSpeech('text','aa11',1)` with no streaming argument. Under D2 (ii) a mount with an id and streaming false is not due, so that pin goes red (0 feeds, expects 1). design.md:91 says the existing pins stay green. Codex read pin 11 as that pin, but pin 11 is a new row. See finding R2-1. |
| 2 | RESOLVED | D2 (ii) makes a mount-present id due only while the row is streaming (design.md:38-45), and pin 7 covers the stale remount. The three callers' `loading` matches the claim (Q2). The narrower loss that remains is R2-3. |
| 3 | RESOLVED | Recorded in section 5 (design.md:98-99). |
| 4 | RESOLVED | One concatenated drain (design.md:31-33). A ready feed that comes after the drain can still overtake it on AudioContext (R2-4). That is library behaviour and was already true for any two flushes. |
| 5 | RESOLVED (disposition) | D5 names the case (design.md:54-56), and RC-347 is in the register (production_bug_register.md:5438). |
| 6 | RESOLVED | D5 names it (design.md:52-53). Pin 12 covers a throwing feed. |
| 7 | RESOLVED | Recorded in section 5 (design.md:100-101). The pause-on-removal premise does not hold on the share page (R2-2). |
| 8 | RESOLVED | Pin 15 (design.md:89). The harness mounts its `useSpeech` once (use-send-message-with-sse-audio.test.tsx:93-105), so ids arrive by prop change (D2 i) and the cell can hold `init` open. |

## Q2: D2 mount gate

- Single chat: `loading` = assistant ∧ `isStreaming` ∧ last row. `beginStream` sets `isStreaming` before any flush. `applyAnswer` swaps the id in a set that keeps `isStreaming` true, and the answer row is the last row (store.ts:249-264). Trigger (a) mid-stream and trigger (b) mid-stream both mount with `loading` true. `endStream` sets it false (store.ts:368-386). Correct.
- Comparison cards and the share page: `loading` = assistant ∧ `!done` ∧ last row. Trigger (a) analogue: a real `answer.id` changes the key in `addNewestAnswer` (logic-hooks.ts:567-570) while `done` is still false, so the remount sees `loading` true, unless EOF is batched with that frame (R2-3). `done` is false from before the fetch until the read loop exits. A scroll-back mid-stream sees true, and a remount after the end sees false. Correct. On the share page, ids are `null`, so the placeholder key is kept (logic-hooks.ts:567-570) and trigger (a) is rare there.
- Classification (i) vs (ii): the first effect run of a new instance is (ii). A StrictMode replay with unchanged values is a re-run, which the within-instance dedupe handles (pin 11). A later change is (i). There is one misclassification, R2-3: a fresh row whose first commit already shows the stream as ended.
- Pin 8 is realistic. In single chat, `flushAnswer(); endStream()` run synchronously back to back (run-stream.ts:141-142) and land in one render. In the legacy driver, the row receives the final answer one passive effect after `done=true`.

## Findings

| # | Severity | UNIT | VERDICT | REASON | EVIDENCE | SCOPE |
|---|---|---|---|---|---|---|
| R2-1 | Low · VERIFIED (agent) | Section 4, existing RC-275 pins | FAIL (contradiction) | v2 turns the existing StrictMode pin red: it mounts with id 1 and no streaming argument, and expects 1 feed, but D2 (ii) gives 0. design.md:91 says the existing pins stay green. | use-speech-flush.test.ts:81-85; design.md:38-41, 85, 91 | Section 4: the existing StrictMode pin passes `streaming=true` (it becomes pin 11) with a fresh id. No mechanism change. |
| R2-2 | Medium · VERIFIED (code; Codex probe; agent narrowed scope) | D1/D2 on the share page (detached player) | FAIL (new overlap) | With `showLoudspeaker=false` the ref is null, so each instance's player plays through a detached `new Audio()`. That element is not in the document, so the r1 #7 removal pause does not apply, and `useSpeech` has no unmount cleanup that pauses it. When row A is playing, scrolls out, and flush B lands while it is unmounted, the scroll-back now feeds B at mount (D2 ii) into a second player while A is still audible. Today B is lost at mount. The overlap already exists today for a later prop-change flush. v2 adds it at the remount itself, on every scroll-back during playback. | share/index.tsx:96; group-button.tsx:95-114; hooks.ts:75, 85-99, 152-154; Player.js:35-36; design.md:33-35, 100-101 | Outcome: the unmounting instance's player stops making sound, and `pending` is kept as designed. Mechanism (Player.js read, :198-293): `pause()` alone is not enough on MediaSource, because the `updateend` handler (:93-98) runs `audio.paused && audio.play()` while appends are queued. `destroy()` pauses first (:285-286), sets `destroyed` (later feeds throw, :118), clears the cache and closes the AudioContext (:281-283). But it throws before `sourceopen` (`sourceBuffer` undefined, :290-291) and can throw at `abort()` after `removeSourceBuffer`. So the cleanup calls `destroy()` inside try/catch; the pause has already run when it throws. That `destroy()` fully silences a MediaSource player with an append in flight is SUSPECTED (the updateend task after the removal can call `play()` with no buffer). The implementation pins the observable outcome: after unmount, `audio.paused` stays true. On the StrictMode replay, destroying run 1's never-played player is harmless (run 2 sets a new `src`). Section 5 r1 #7 note: removal pauses only an attached `<audio>`. |
| R2-3 | Low · VERIFIED (code path; Codex probe), pre-existing loss (agent: downgraded from Codex Medium) | D2 (ii), first commit already ended | RESIDUAL mis-scoped | The row's first commit can show its id swap and `loading=false` together. Then D2 (ii) rejects an unfed final flush. This is not limited to a "single-flush answer". The exact condition (Codex) is that the flush that first carries the server id is published back to back with `endStream` and commits in the same render. Legacy driver, VERIFIED shape: a server id first seen on the final frame (pinned at use-send-message-with-sse-audio.test.tsx:264-276), with EOF read in the same task, so `done=true` is batched with that answer. Single chat, SUSPECTED widening: every chunk read in one task (the first chunk flushes at once, run-stream.ts:107-111, the rest in `finally` next to `endStream`, :141-142). Which chunk first carries `id`, and whether React commits between, were not checked. Today the same flush is lost (no player at mount), so this is not a regression. | design.md:102-103; run-stream.ts:107-111, 138-143; logic-hooks.ts:382-427, 567-570 | Section 5: reword the residual to "the row's first commit already shows the stream ended (every chunk processed in one task, or a server id first seen on the final frame)". Optional pin: mount not-streaming with the newest id → not fed (already pin 7). |
| R2-4 | Low · VERIFIED (Player.js; Codex probe), pre-existing (agent: downgraded from Codex Medium) | D1 drain then ready feed, AudioContext path | PRE-EXISTING (library) | Each `feed` starts its own `decodeAudioData` and schedules in completion order. A ready flush fed while the drained concatenation is still decoding can play first. The same race exists today between any two flushes about 60 ms apart. The larger drained buffer makes it a little more likely. MediaSource serialises appends via `updateend`. | Player.js:117-127, 133-157, 172-181; design.md:31-33 | No design change needed for RC-292. Record in section 5, or attach to RC-347 (the AudioContext path is unreachable today anyway). |

## Verified clean (v2 only)

- D2 streaming source on all three callers (Q2). There is no trailing list item after the streaming assistant, so "last row" is that assistant row.
- StrictMode: cleanup cancels only that run's drain and keeps `pending`. The second run's player drains (pins 11, 6).
- D3 shared sequence keeps the RC-281 harness ids monotonic within its file, so the module registry in hooks.ts does not collide there.
- Pin 15 is feasible in the existing harness: one `useSpeech` instance, prop-change path, `init` held on a deferred.
- Concatenated drain on the MediaSource path: one `appendBuffer`. Bytes are already joined the same way upstream (mergePendingChunk, legacy join).

## Tests touched

None run (design review). Read: use-speech-flush.test.ts (R2-1), use-send-message-with-sse-audio.test.tsx (pin 15 feasibility, R2-3 shape).

## Remaining risk

- R2-1: regression-from-v2 (pin-contract text only).
- R2-2: regression-from-v2 on the share page (widens a pre-existing overlap that later flushes already cause).
- R2-3: pre-existing (today's loss), residual wording only.
- R2-4: pre-existing (library decode order). AudioContext is unreachable until RC-347.
- RC-347 (no `MediaSource`) remains open in the register, by design.

## Verdict

Codex verdict: REVISE (its three defects all Medium). This verdict differs. Codex #1 is a pre-existing loss, so it becomes residual wording (R2-3, Low). Codex #2 is library behaviour that already exists between ordinary flushes (R2-4, Low). Codex #3 stands as R2-2 (Medium) and has a bounded fix. r1 #1 is PARTIAL here, not RESOLVED (R2-1).

No High findings. R2-2 needs one cleanup line and one pin. R2-1 and R2-3 are text corrections. Round cap reached.

SHIP WITH FIXES
