# RC-292 code review, sol r2 (2026-11-29) — final round (2 of 2)

Reviewer: codex gpt-6.2-sol (profile: default), Codex 0.172.0; findings verified by the Claude reviewer agent.
Scope: `git diff 356c159c4..519b1fdf5` (round-1 fixes), worktree `ragflow_go-rc292`, branch `lab/rc292-player`.
Raw Codex output: scratchpad `codex-rc292-r2.out`. Codex verdict: SHIP. Verdict after verification: SHIP.
Codex left the tree unchanged (`git status --short`: only `.codegraph/`, `.serena/`, this file).

## Impact checked

- `useSpeech` (codegraph callers): `AssistantGroupButton` (message-item/group-button.tsx:73) and the test harnesses
  (use-speech-flush.test.ts `mount` + direct renderHook at 248/257; use-send-message-with-sse-audio.test.tsx `useHarness`:106).
- `handleRead` -> `speech` -> `player.current.feedWithResponse` (library Player.js 1.0.9:193-197, async; each chunk
  goes through `feed`, which rejects once destroyed).
- `nextAudioFlushSeq` writers of `audioSeq` (codegraph callers): `send` (logic-hooks.ts:394, written at 402-406) and
  `flushAnswer` (run-stream.ts:73). Module counter, so ids are unique per page load; no other writer (grep `audioSeq`).
- `seqAtMount`, `previousBinary`: refs local to `useSpeech` (hooks.ts:108-113, read only at 160-178).
- Hydration: `hydrateFromServer` returns early while the session is streaming (chat-stream/store.ts:142-147, read).

## Round-1 findings

| # | Status | Evidence |
|---|---|---|
| F1 | RESOLVED | hooks.ts:112,178: both StrictMode effect runs compare against the same mount id, so an unfed non-streaming mount flush is skipped on both. Pin 11c (id 215, unique in the file; `fedFlushSeqs` is module-global and never reset, so uniqueness matters) fails under the old first-run gate (M12 killed, caller-observed). |
| F2 | RESOLVED (recorded) | design.md:114-116 records the post-open `sourceBuffer.abort()` throw and the queued `updateend` residual; hooks.ts:235-236,242 comment corrected. Matches Player.js:280-292. On the AudioContext path `destroy()` closes the context instead of pausing and does not throw; "may throw" covers it. |
| F3 | RESOLVED | hooks.ts:132-137 awaits `feedWithResponse` in try/catch; a rejection from any chunk of the async loop now lands in the catch. Pin 18 (M13 killed). |
| F4 | RESOLVED | Pin 11b removed; dedupe stays owned by pin 11 (StrictMode re-run before init). |
| F5 | RESOLVED | Pin 15b pushes 'a' and 'b' in one `read` (one act, one render, one flush id), then 'c' while init is gated; asserts one concatenated feed `aa11bb22cc33`. |

## Question 2: new misclassification by the id gate

None found. Cells checked against hooks.ts:159-191:

- Mounted without audio (`seqAtMount` undefined): any later numeric id differs, so it is due (prop-change rule), as before.
- Mounted with X, hydrate drops the id, X restored: the id-less interim run hits the string-change rule (same binary ->
  return). On restore, X equals the mount id: suppressed on a non-streaming mount, governed by `fedFlushSeqs`/`pending` on
  a streaming mount. This differs from the old gate (which would have fed an unfed X on restore, since that run was not
  the first) and the new result is the D2 (ii) intent. The drop-and-restore shape is not reachable during a stream
  (store.ts:147); new audio always gets a fresh id.
- Remount after stream end with X present: new instance, `seqAtMount` = X, `streamingAtMount` false -> not fed, nor on any
  later re-arrival of X. Remount while streaming then stream ends: X due only if unfed and not queued (D2 i).
- StrictMode: refs persist across the simulated unmount/remount; classification and the pending queue are kept.

## Findings

No defect introduced by this diff. Observations, not findings:

- Pin 18's mock `feedWithResponse` always rejects, so the pin proves the catch, not the destroyed state; acceptable for its claim.
- Pin 18 restores the `console.warn` spy outside a `finally`; only matters if the pin already failed.

## Verified clean

- `previousBinary` is updated on every run, as `lastSeen.audioBinary` was; id-less branch behaviour unchanged (pins 9, 13).
- `speech` now resolves after the whole response is fed; `handleRead` does not await it, so UI state timing is unchanged.
- `read()` rejection in `speech` is still unhandled: pre-existing, outside this diff.

## Tests touched

use-speech-flush.test.ts (11b removed, 11c and 18 added, `feedWithResponse` mock, `mockRead`), use-send-message-with-sse-audio.test.tsx
(15b). Not re-run by the reviewer; caller observed focused 62/62, full Jest 237/1873 green, 13/13 mutants killed.

## Remaining risk

- F2 library residual (late `updateend` after destroy mid-append): pre-existing library defect, recorded in design §5; audible effect SUSPECTED.
- R2-3 (final flush committed with stream end on a fresh row) and R2-4 (AudioContext decode order): pre-existing, recorded.
No regression remains from this round.

## Verdict

SHIP
