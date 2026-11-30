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

These are runtime observations against the deployed binary. No mutant was built, so M6b and M8f are still not killed
by any automated pin. Their definitions were not recorded with the RC-350 mutation run. The assertions here come from
design r3 U6 and U8. Nothing downstream re-applies the fork form to an authoritative final:

- the native closing frame sends `result.Answer` unchanged when it is non-empty (`chat_session.go:1448-1451`);
- OpenAI `final_content` is only `TrimSpace(result.Answer)` (`openai_chat.go:388`).

A mutant that dropped `ForkVisibleAnswer` at the agentic call site would therefore fail the `\n\n` and trim checks.
A mutant that dropped the authoritative `final_content` case would fail the `final_content` checks.

Not exercised: the stub made no tool call, so the agentic final with citations and a reference payload was not
covered.

## Observation, registered as RC-374

Each turn made one stub call (`stub_summaries/*.summary.json`, `"requests": 1`), so no synthesis call ran. The think
block still holds more than the reply's reasoning:

- Channel cell: T, then the answer sentence.
- Inline cell: T, then the sentence, then T again.

Cause, read in source:

- `consumeAgentEvents` streams every assistant turn's content and reasoning as thinking (`internal/agentic_rag/agent.go:682`).
  The source comment says this is intended.
- `Run` then emits the last turn's raw content as the final (`agent.go:628`).
- `agenticFinalAnswer` wraps reasoning and final together, so the answer lands inside the thought.
- In the inline cell the final's own `<think>T</think>` is folded in as well. The frames are in
  `run2_think/native_stream_frames.json`: the streamed thinking is the whole reply, and the last delta is the raw
  reply.
