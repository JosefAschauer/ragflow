# W2a measurement design: read inventory, worker RSS, turn time (2026-10-19)

One page, reviewed before any harness code (coding-rules §1.7). Depends on W0 v3 (`w0_design_v3.md`). The harness
uses v3's access mechanism (fork ORM as a SELECT-only user; frames for conversation, kb and documents). If v3
review changes that mechanism, this design changes with it.

## Claims each number is meant to prove

| # | Claim | Measured as | Decides |
|---|---|---|---|
| C1 | The v3 verdict table (§0.1) covers every DB read on TCM's path | every SQL statement the worker runs (recording `execute_sql` wrapper, not a denial), every `schema_divergent` / gateway / boundary event, per question | missing frame fields or gateway shapes for W2b/W2c; whether `llm` / `llm_factories` rows must be copied (v3 §0.3) |
| C2 | One answer worker fits the api's memory | peak and post-turn RSS of the worker process (`/proc/<pid>/status` VmHWM / VmRSS, sampled every 1 s) | `fork_sidecar.answer.max_rss_mib` = observed peak + margin; workers 1 |
| C3 | The answer timeout covers real TCM turns | lab wall time per turn (request → final) | `fork_sidecar.answer.timeout` ≥ max(lab, production) + margin |
| C4 | Lab turns cost what production turns cost | paid calls per turn (OpenRouter response ids from the recorder), tokens per call | the operator's spend expectation; a lab call count far from production's points to a lab path difference |
| C5 | The stored question matches the fork's `deepcopy(request_msg[-1])` | field-by-field diff of Go's stored question vs the fork route's appended message (v3 §3.2) | whether the frame needs a field |

No "does X help" claim is made, so there is no treatment/control pair. Structural comparison with production
answers (D3) is reported, not gated.

## Production baseline (read-only, already measured)

From `ragflow_test` logs (`/ragflow-src/logs/ragflow_server.log`, ends 2026-10-09; explorer report 2026-10-19):
- TCM-class first turns took 76-278 s (slowest observed: 390 s). Grounding was 80% or more of each turn: 25
  batches, 6 in parallel. Stage 2 took 6-89 s; faithfulness 1-5 s.
- Paid chat calls per first turn: 27-29. That is G grounding calls (G ≤ `vision_grounding_topk` 25; 24-25
  observed) + 1 Stage-2 answer + 1 faithfulness check + 0-1 answer-shape classifier. An extra 6-12k-token call
  before grounding on 2026-10-05 could not be mapped to a source line; count it as +1 until W2a traces it.
- A follow-up turn adds the planner: 1 call, 2 if its JSON is invalid. Tokens: about 15-21k per grounding call
  and about 10k for the answer.
- Upper bound per call: up to 3 in-batch retries on `**ERROR**` replies, plus up to 5 HTTP retries on transport
  failures. Production logs show 0 transient grounding errors and 16 "Retrying in" lines in the whole file.

## Variants and inputs

- Questions: 10 recorded production TCM questions, each read read-only from production `conversation` rows of
  dialog `7e44d1a3…`. Each keeps its conversation id, so its production answer and reference can be compared:
  9 distinct first turns (sinusitis ×2 phrasings, Lung-Qi herb comparison, Bai Tou Weng Tang, stomach meridian
  chart, insomnia acupoints, governor vessel, Citri Semen, Qi vs Blood stagnation, the German Nieren-Meridian
  question) plus the one real follow-up (`0a26cb0e…`: low back pain, then "ONLY herbal treatments with their
  formula"). The final list and its sources go into `w2a/cases.json` before the first run and are never changed.
- Modes: stream non-legacy for all 10. Non-stream for 2 of them (rf-chat's shape: `question`, `session_id`,
  `stream: false`).
- Controls: the W1 L14 probes before and after; the rerank forwarder up throughout. The RC-21 fault is a
  separate pin (v3 §7), not part of W2a.

## Run order and spend gate

0. **Free stub run first** (no OpenRouter call): the same harness with the dialog's chat model pointed at the lab's
   `chat-stub` (in the harness only; the lab dialog row is not changed). It runs the 10 first turns and the
   follow-up with a recorder that keeps the Python stack of every `LLMBundle.async_chat` call, every SQL statement
   and every gateway request. It proves answer assembly end to end (W0 v3.3 S30-S33) and names the call site of
   production's unexplained 6-12k-token call (2026-10-05). It also lists every paid call a real turn would make
   before any is made. Steps 1-3 run only after it passes and the operator approves the spend.
1. Single-question run (sinusitis). Expected: about 28 paid calls, 2-5 min. Check the call count against
   production's 27-29 from the response ids before going on.
2. The other 9 first turns plus the follow-up (11 turns), then the 2 non-stream repeats. Expected total for W2a:
   13 turns × about 28-30 paid calls ≈ **360-400 OpenRouter calls**, about 6-7 M tokens. Retries would add to
   that.
3. Stop and report if a turn exceeds 40 paid calls or 600 s, or if any boundary event appears; do not retry
   blindly.

The operator is told this count before step 1 (handover rule). Spend is bounded by the operator's OpenRouter limit
(D7). No graph building (D6).

## Environment and evidence

- Runs in the lab image as a one-off container on the api's networks, with the same mounts as the api
  (`/sidecar` read-only), as `golab_answer` (SELECT only, created for W2a/W2b; lab DB backup first).
- No ingestion task may be running while the sidecar files change; W2a changes none.
- Evidence is retained as `.txt` under `w2a/`: the statement log, boundary events, RSS samples, timings, response
  ids, and the C5 diff. `*.log` is gitignored. Keys are never printed.

## Out of scope

The Go seam, frames over stdin and persistence are W2b-W2d. W2a calls the fork route copy and `async_chat`
in-process; it stores nothing, and Go writes nothing.
