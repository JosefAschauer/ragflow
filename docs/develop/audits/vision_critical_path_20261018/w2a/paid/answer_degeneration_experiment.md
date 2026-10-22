# Answer degeneration: replay experiment design (2026-10-22, v1)

Audit: `answer_degeneration_audit.md`. The Stage-2 answer call (A1, `OpenAI_APIChat`, qwen3-vl-235b via OpenRouter) is
sent temperature 0, top_p 0.75, presence_penalty 0.5, frequency_penalty 0.5, `enable_thinking:false`, and no completion
cap. These are the dialog's configured values, the same as production. 3 of 17 W2a answers degenerate into term
lists.

## Provider lookup (done 2026-10-22, free; OpenRouter `/api/v1/generation`, no model call)

- Bad answers: Parasail (insomnia_acupoints step23, sinusitis_a non-stream), Venice (governor_vessel RC-25).
- Healthy answers: 11 on Parasail, 3 on Venice.
- **The provider does not separate them; the audit's "provider route" hypothesis is refuted.**
- Length does separate them. Bad answers produced 2,281, 2,913 and 5,843 completion tokens. Healthy answers produced
  448-1,997, all but one (1,997) at 1,911 or fewer. Production's stored answers are about 700-1,500 tokens.

## Hypothesis and control

H: cumulative presence and frequency penalties (0.5/0.5) push long answers, beyond about 1,500-2,000 tokens, into
rare-token drift. With both penalties at 0 and everything else equal, the same prompts give coherent answers without
new repetition loops.

Replay the recorded Stage-2 request directly against OpenRouter, outside the harness:
- system = the turn record's `events[0].prompt`;
- history = the case's user question (and prior turns for follow-ups);
- same model, temperature 0, top_p 0.75, `chat_template_kwargs.enable_thinking=false`.
- Provider pinned per call (`provider.order=[X]`, `allow_fallbacks=false`), so provider is controlled, not sampled.

| variable | values |
|---|---|
| case | 3 bad (governor_vessel rc25, insomnia_acupoints step23, sinusitis_a#non_stream step23c) + 2 healthy long (herpes_table rc25 1,997 tok; sinusitis_a step1_run3 1,911 tok) |
| penalties | 0.5/0.5 (control: must reproduce the bad tails) vs 0/0 |
| provider | Parasail, Venice |

5 × 2 × 2 = 20 calls, about 0.5 M tokens (prompts 15-25k, completions up to about 6k). Outcome per answer:
- completion tokens;
- tail unique-word ratio and function-word share (audit `fw.py`);
- citations in the last 3,000 chars;
- repeated-paragraph count (loop check for 0/0).

Readout:
- **Control fails** (0.5/0.5 does not reproduce on the bad cases): the replay is not faithful enough. Stop and report.
- **0/0 coherent where 0.5/0.5 drifts:** H confirmed.
- **0/0 loops:** penalties are doing real work; the fix needs a different lever, such as a completion cap with
  windowing, or a repetition guard.

Not decided here: the fix. It is an operator setting (the dialog's penalties, the same in production) or code (the
answer's own sampling in `_multimodal_generation_config`), and comes after the result.
