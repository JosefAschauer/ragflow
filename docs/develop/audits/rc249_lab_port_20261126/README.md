# RC-249 lab port (fork `6c30804bc`, invariant 263), 2026-11-26

Register RC-249; rebase prompt L82. Branch `lab/rc249-port` (`2c7668aa3` fix, `178b6d225` review cells and docs),
merged as `39eb53552`.

## Unit

- `web/src/pages/next-chats/chat-stream/utils.ts`: `mergePendingChunk` byte-equal to the fork's (newest-wins except
  `audio_binary`, whose non-empty segments in one flush window are concatenated in arrival order).
- `run-stream.ts`: the flush buffer calls it instead of the object spread; the comment hunk as the fork's.
- Lab differences kept: `mergeAnswerChunk` comes from `@/utils/chat`; the driver takes `question`/`files`, so the
  fork's pin file has one changed line (`messages: []` → `question: ''`).
- Two pin cells added by the sol r1 review (not in the fork's file): a buffered audio flushed when a non-final chunk
  closes the window by time, and a final's audio appended to audio already buffered.

## Gates

| Check | Result | Evidence |
|---|---|---|
| Pins `chat-stream/__tests__/run-stream-audio.test.ts` | 10/10 | `jest_pin.txt` |
| Mutants M1 old spread, M2 newest audio only, M3 reversed concat, M4 first wins, M5 always set | killed (8 pins) | `jest_mutants.txt` |
| Mutants M1, M6 time flush replaces the buffer, M7 final audio dropped | killed (10 pins; M6/M7 only by the new cells) | `jest_mutants.txt` |
| Full web Jest (before the two cells) | 232/232 suites, 1819 tests | `jest_full.txt` |
| oxfmt on the three files | exit 0 | `oxfmt.txt` |
| tsc | 61 pre-existing, 0 in touched files | `tsc.txt` |
| Review sol r1 (Codex gpt-6.2-sol) | SHIP WITH FIXES: F1, F2 applied (cells); F3 filed as RC-276 | `review_sol_r1.md` |

## Deploy (2026-11-26)

- `vite build --mode production` from the main checkout at `39eb53552` with a temporary deps-dd5208c0 link (removed;
  lockfile md5 `dd5208c0…`) to `/home/jo/rf/ragflow-go-lab/web/dist-39eb53552` (`vite_build.txt`).
- `current` → `dist-39eb53552` (rollback `dist-554587c6a`); `ragflow-go-web-web-1` recreated.
- Checks: `/` 200, `/api/v1/system/version` 200, a missing asset 404; the served `chunk/js/index-DCx_ufDA.js` carries
  the audio concat (the previous dist has none); web log 10 lines, 0 error lines.

## Not verified

- No live spoken answer: fork chats refuse TTS (`chat_fork.go:363`), and the Go stream path drops delta audio before
  it reaches the browser (RC-276). The fix is covered by the driver pins only.
- RC-275 (`useSpeech` feeds on a string change) is unchanged; it waits for the fork's fix.
