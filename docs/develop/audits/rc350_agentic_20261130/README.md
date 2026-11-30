# RC-350 residual: agentic end-to-end turns (2026-11-30)

Runtime check of the two RC-350 cells the unit mutation run left alive: M6b (the agentic call site, design r3 U6) and
M8f (the authoritative OpenAI stream final, U8). Runtime: Go `27e0bc2b` (api, ingestor, admin), chat stub.

## Recipe

`probe.py <out> {channel|think}`. It creates a throwaway upstream-kind dataset (one txt, real parse and encode) and a
throwaway chat on the stub with `prompt_config.reasoning = 5`, which selects the agentic route. It then runs four
turns, each with its own stub run: native stream, native non-stream, OpenAI stream (`extra_body.reference` true) and
OpenAI non-stream. The thought is padded (`"  \nRecall the migration notes.\n  "`), so the trim is observable.

- Every turn must log a new api line `agentic turn done`. A turn without it counts as a FAIL, so the regular
  pipeline's identical stream-final form cannot pass in its place.
- After each run the throwaways are deleted.

## Result

| Run | Stub reply | Checks | FAILS |
|---|---|---|---|
| `run1_channel/` | `<think>T</think>A`, T on `reasoning_content` | 28 PASS | 0 |
| `run2_think/` | `<think>T</think>A`, inline tags | 28 PASS | 0 |

- Every turn proved the agentic route (12 `agentic turn done` lines in the api log over the window: 3 runs × 4,
  including a discarded first channel run).
- Native stream final and OpenAI stream `final_content` are `<think>` + trimmed thought + `</think>\n\n` + body, with
  no leading whitespace in the body and no tag in it. The stored session content equals the stream final (RC-356).
- Native non-stream answer and OpenAI non-stream `content` are the body only, with no `<think>`.
- The discarded first channel run failed only its own `prompt_config` read-back (the probe read the wrong response
  shape; fixed), and its route proof passed.
- Leftover scan: no `rc350ag-` chat or dataset. The api log has no `byte drift`, `traceback` or `panic` over the
  window.

## What this shows

These are runtime observations against the deployed binary. No mutant was built. The M6b and M8f definitions were not
recorded with the RC-350 mutation run. The assertions here come from design r3 U6 and U8, and are the ones a mutant
would fail if it dropped `ForkVisibleAnswer` at the agentic call site (no `\n\n`, untrimmed thought) or dropped the
authoritative `final_content` case.

## Observation (not RC-350's contract)

Each turn made one stub call; the stub transcripts under `.runtime/chat-stub/transcripts/rc350ag-*` show no
synthesis call. The agentic thought still holds more than the reply's reasoning. In the channel cell it is T followed
by the answer sentence. In the inline cell it is T, then the sentence, then T again. The streamed thinking deltas come
from the upstream `internal/agentic_rag` event path (`consumeAgentEvents`), not from the RC-350 call site. This was
not investigated further and is not registered.
