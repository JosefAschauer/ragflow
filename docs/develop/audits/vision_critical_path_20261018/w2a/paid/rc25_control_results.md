# RC-25 control run (2026-10-22 07:57-08:14 UTC, main `e961fa6c7`, D18 caps 100/150): PASS 4/4

Evidence `rc25_control/` (key scan clean). First attempt `rc25_control_try1/` stopped at D15's 40-call cap
(herpes_table, 40 grounding calls, 139,443 tokens). Same harness, cases and dialog settings as step23/step23c.
Metrics are the audit's scripts (`grounding_dup_audit_scripts/g3.py`, `g4.py`).

| case | run | turn s | calls | tokens | Stage-2 blocks | duplicate blocks | misattributed blocks | citations flagged by g4 |
|---|---|---|---|---|---|---|---|---|
| herpes_table | step23 | 724 | 27 | 575,917 | 230 | 165 | 144 | 1 / 10 |
| herpes_table | RC-25 | 200 | 42 | 180,113 | 60 | 14 | 2 | 2 / 34 |
| insomnia_acupoints | step23 | 551 | 27 | 653,263 | 143 | 87 | 85 | 12 / 27 |
| insomnia_acupoints | RC-25 | 212 | 51 | 195,742 | 52 | 6 | 3 | 0 / 24 |
| governor_vessel | step23 | 379 | 27 | 587,031 | 246 | 191 | 186 | 10 / 32 |
| governor_vessel | RC-25 | 285 | 43 | 171,701 | 80 | 4 | 3 | 0 / 9 |
| qi_blood_stagnation | step23c | 813 | 27 | 888,185 | 143 | 117 | 100 | 0 / 1 |
| qi_blood_stagnation | RC-25 | 295 | 55 | 228,807 | 72 | 4 | 0 | 0 / 12 |

- Totals: 191 calls = 191 response ids = 191 attempts; 776,363 tokens for 4 turns (step23/23c: 2,704,396 for the same
  4). Rerank controls 200 before and after; probes in their wanted state; peak RSS 2,093 MiB.
- Grounding calls: none reached the completion limit (largest completion 2,345 tokens; before, 2-10 per turn hit
  4,096). Slowest grounding call 71 s (before, up to 709 s). The RC-24 timeout did not fire.
- Text-only calls: one refusal (`NO_RELEVANT_PASSAGE`) in 183 grounding calls (insomnia_acupoints); it falls back per
  region. The review-r2 note about template line 1 gives no measurable problem here.
- Remaining duplicates and misattributions (4-14 and 0-3 per turn) are within the design's stated remaining risk
  (same-page relabelling, reassignment, chunks sharing text); not analysed per block.
- Hypothesis (design §Expected effect) holds on all four cases: cross-chunk misattribution about 0, duplicates about 0,
  input tokens down about 3-4×, turn time down about 2-3×, citations pointing to chunks that hold the cited text.

## Finding (pre-existing, not RC-25): the Stage-2 answer degenerates into word salad in 3 of 17 W2a turns

governor_vessel (this run, 28,575 chars, 4 citations, faithfulness failed), insomnia_acupoints (step23, 15,542 chars,
faithfulness failed) and sinusitis_a non-stream (step23c, 14,444 chars, 2 citations): each answer starts on topic,
then runs into an endless list of unrelated terms (statistics, messaging apps, GNSS systems, "projected projections").
It is the answer call (A1, `OpenAI_APIChat`), not grounding: two of the three turns are pre-RC-25. Production's
stored answers for the same 11 cases (July-September) show no such tail. Cause not investigated: candidates are the
answer gen_conf (completion cap, repetition settings) or the provider route. Register candidate.
