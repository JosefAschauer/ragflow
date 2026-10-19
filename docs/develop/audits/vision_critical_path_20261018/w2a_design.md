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

## Step 0 harness (settled 2026-10-19, before review)

Facts found while preparing step 0 that change how it runs. Each is a step-0 deviation from W0's runtime design,
not a change to W0.

1. **Answer stub, harness-only.** `vision_sidecar/harness/chat_stub.py` answers only the TOC prompts: `kind_of`
   (:62) knows `levels` and `batch`, `answer_for` (:111) only those, and strict mode hashes the whole body, so every
   chat prompt would be a MISS with HTTP 500. It is also the ingestor's live TOC model (container up 11 days,
   `docker/compose.chat-stub.yml`). It stays unchanged. Step 0 uses a new `harness/answer_stub.py`: an
   OpenAI-compatible `/v1/chat/completions` (stream and non-stream) that classifies each request by its system
   message (keys in `w2a/chat_calls.md`) against the call-site table and returns a reply in the format that call's parser
   expects. A request that matches no row is a recorded MISS (body hash, Python stack from the recorder), answered
   with a fixed `**ERROR**` text so the fork's own error handling runs; a MISS is a finding, not a crash. The table
   is also the pre-run list of paid calls a real turn makes. The stub runs inside the harness container on
   loopback, so no shared network or service changes. The table (11 chat-call rows, each with file:line) gives a
   TCM first turn 0-2 answer-shape calls, G batched grounding calls (regions per batch 1, 6 in parallel, up to 3
   attempts each), 1-3 single-call grounding calls only when batching is not used or fails, 1 Stage-2 answer (non-stream
   while faithfulness is on, `dialog_service.py:3645-3648`) and 0-1 faithfulness calls. A follow-up adds the planner
   (1-2), plus a rewrite and an intent call only when the planner yields no plan. Non-stream requests run the same
   path (`rag_agent` → `async_chat` when reasoning is off, :4766-4769).
   **The unexplained 2026-10-05 call, revised hypothesis.** `kb_prompt selected` is logged only at
   `generator.py:849`. In the vendored code, `async_chat`'s only `kb_prompt` call (:2073) comes *after* the :1686
   locality log, and the only chat calls before :1686 are the follow-up planner's. The production log (read-only,
   `ragflow_server.log` lines 50068-50142 and 50240-50261) shows two **single** turns (`reason=single_turn`, one
   Vision branch, one RRF fusion, no other request interleaved), each with, between RRF fusion and the :1686 log:
   `prompt dedupe kept 10 of 50 chunks (per_doc_allowance=4)` → `kb_prompt selected 10` → `LLMBundle.async_chat
   used_tokens: 6238` (second turn: 22 of 50 → 12090 tokens). So the call is in-turn, takes a `kb_prompt` over
   the 50 retrieved chunks with a per-document cap other than :2073's, and has no vendored call site that the
   code reading found (CodeGraph callers of `kb_prompt`; every `kb_prompt(` literal; the awaits of
   `async_chat` :1380-1690; `Dealer.retrieval` takes no chat model). The pattern appears only on 2026-10-05
   in that log (57 turns 09-24..10-05; the log has no turn after production's 10-08 restart). Candidate: the
   code that process ran differed from both production HEAD and the vendored copy (uncommitted or since
   reverted). Step 0's stack recorder decides whether lab HEAD makes the call at all. If it does not, the
   step-1 expected count drops by one and the report says so.
2. **Model override at one seam.** The real resolution chain runs (P1: `llm_id2llm_type`,
   `get_model_config_from_provider_instance` `tenant_model_service.py:525`, `get_model_config_by_id` :611). The
   harness wraps those two functions only: when a returned config's `api_base` equals TCM's chat instance base URL
   (instance `1f41ff0e…`, the chat and grounding model), it replaces `api_base` with the loopback stub URL and
   `api_key` with a dummy; every other field stays the resolved one. The lab dialog and model rows are not
   changed. The §2.3 step-8 endpoint check allows the stub's loopback host:port in the harness only.
3. **Store reads through a recording stand-in, not Go's gateway.** Go's gateway registers delegations in process
   (`internal/forkquery/registry.go:136`); a standalone container cannot obtain a token, and S26/S27 do not exist
   until W2c. Step 0 therefore points the worker's `gateway_url` at a harness-only recording read-through on
   loopback serving the three routes query mode uses (`canonical_query.py:424` `/documents/exists`, :434
   `/objects/get`, and `/qdrant/*`):
   - `/qdrant/*` with `q1e_qdrant_proxy.py`'s admit rule (GET `/`, `/collections`, `/collections/<n>`,
     `/collections/<n>/exists`; POST `points/query`, `points/scroll`, `points`), forwarded to `qdrant-go:6333`;
     everything else refused 403 with `X-Lab-Refusal`;
   - `/documents/exists` as a SELECT on `document` as `golab_answer`;
   - `/objects/get` from lab MinIO, read only (grounding images: `vision_pipeline.py:5332, 5837`; rerank images:
     `search.py:723, 2068`).
   Every request and response size is logged. The stand-in checks no delegation scope; W2c pins the scope checks.
   Its log of doc-meta requests (S26 retrieve, S27 `/exists` + scroll) from the real fork client is the serialized
   request set W2c pins from (§2.5, §2.6 of W0).
4. **Zero paid calls by topology.** The harness container joins `ragflow-go-lab_qdrant-go-private` (MySQL, MinIO,
   `qdrant-go`) and `ragflow-go-lab_model-egress` (local jina embedding) only. It never joins
   `ragflow-go-lab_answer-chat` (the OpenRouter forwarder), so no paid call can leave it whatever the code does.
   It joins `ragflow-go-lab_answer-rerank` for `jina-reranker-m0:8000` (local, free). Control: before the run, a
   probe from the harness to the OpenRouter forwarder's address fails to resolve or connect; the result is part of
   the evidence.
5. **Ordering with W2b.** Step 0 needs loader steps 1-9 (W0 §2.3). They are written once, as the first slice of
   `vision_sidecar/canonical_answer.py` (loader, narrowing, adapters, endpoint check, RC-21 recorder) plus the
   route copy of §3.3, and W2b adds frames, transport and tests on top. "W2a before W2b" means the paid measurement
   comes before the frame protocol and its pins, not before any loader code. The step-0 driver
   (`harness/w2a_step0.py`) holds only the stub, the stand-in, the override, the recorders and the case loop.
6. **Inputs from Go's tables.** Without the Go seam the driver builds what Go would send: the conversation row and
   history from `conversation` + `conversation_message` / `conversation_reference`, the kb rows with
   `fork_dataset_profile.parser_config` (QUERY.md kb rows). For a first turn the conversation holds only the
   question; the driver appends it as Go's turn start would (§3.2) without writing it. Nothing is written, so
   `ConversationService.query` (P3) finds no lab row for a case's conversation id and the follow-up planner sees
   an empty topic. Recorded as a step-0 deviation; the follow-up case therefore checks the planner's call, not its
   topic. The paid steps run the same way unless W2b's seam is in place by then.

Lab prerequisites for step 0: no ingestion task RUNNING (checked when sidecar files change), a fresh lab DB backup,
`golab_answer` (§2.2). `canonical_answer.py` and the two harness files are new sidecar files, so the ingestion
check applies when they land.

## Environment and evidence

- Runs in the lab image as a one-off container on the api's networks, with the same mounts as the api
  (`/sidecar` read-only), as `golab_answer` (SELECT only, created for W2a/W2b; lab DB backup first).
- No ingestion task may be running while the sidecar files change; W2a changes none.
- Evidence is retained as `.txt` under `w2a/`: the statement log, boundary events, RSS samples, timings, response
  ids, and the C5 diff. `*.log` is gitignored. Keys are never printed.

## Out of scope

The Go seam, frames over stdin and persistence are W2b-W2d. W2a calls the fork route copy and `async_chat`
in-process; it stores nothing, and Go writes nothing.
