# W2a measurement design: read inventory, worker RSS, turn time (2026-10-19)

One page, reviewed before any harness code (coding-rules §1.7). Depends on W0 v3 (`w0_design_v3.md`). The harness
uses v3's access mechanism (fork ORM as a SELECT-only user; frames for conversation, kb and documents). If v3
review changes that mechanism, this design changes with it.

## Claims each number is meant to prove

| # | Claim | Measured as | Decides |
|---|---|---|---|
| C1 | The v3 verdict table (§0.1) covers every DB read on TCM's path | every SQL statement the worker runs (recording `execute_sql` wrapper, not a denial), every `schema_divergent` / gateway / boundary event, per question. Step 0 covers only the branches the stub's replies select; the paid run's recorder is the C1 gate | missing frame fields or gateway shapes for W2b/W2c; whether `llm` / `llm_factories` rows must be copied (v3 §0.3) |
| C2 | One answer worker fits the api's memory | peak and post-turn RSS of the worker process (`/proc/<pid>/status` VmHWM / VmRSS, sampled every 1 s) | `fork_sidecar.answer.max_rss_mib` = observed peak + margin; workers 1 |
| C3 | The answer timeout covers real TCM turns | lab wall time per turn (request → final) | `fork_sidecar.answer.timeout` ≥ max(lab, production) + margin |
| C4 | Lab turns cost what production turns cost | per turn, HTTP attempts and OpenRouter response ids counted separately (a failed or retried attempt has no response id), tokens per call | the operator's spend expectation; a lab call count far from production's points to a lab path difference |

C5 (Go's stored question against the fork's `deepcopy(request_msg[-1])`) moves to W2b/W2d: W2a runs no Go
normalization or storage, so it could never fail on a Go defect (review r1 #8).

No "does X help" claim is made, so there is no treatment/control pair. Structural comparison with production
answers (D3) is reported, not gated.

## Production baseline (read-only, already measured)

From `ragflow_test` logs (`/ragflow-src/logs/ragflow_server.log`, ends 2026-10-09; explorer report 2026-10-19):
- TCM-class first turns took 76-278 s (slowest observed: 390 s). Grounding was 80% or more of each turn: 25
  batches, 6 in parallel. Stage 2 took 6-89 s; faithfulness 1-5 s.
- Paid chat calls per first turn, **non-reasoning turns only** (recounted 2026-10-19 per turn from the log: the
  23 first turns of 2026-09-26 with `Vision branch: … topk=30`, the dialog's `vision_topk`): 27-28, outliers 24,
  29 and 33; 340-550k tokens per turn. That is G grounding calls (G ≤ `vision_grounding_topk` 25) + 1 Stage-2
  answer + 1 faithfulness check + 0-1 answer-shape classifier. Turns logged with `topk=20` are `reasoning` turns
  (the web client's thinking toggle sends `reasoning: Number(enableThinking)`, production
  `web/src/services/chat-completion-stream.ts:73`): `dialog_service.py:1460` runs DeepResearcher, which retrieves
  without `vision_topk`, `kb_prompt`s the 50 chunks (default per-doc 2, raised to 4 for vision chunks by
  `_effective_evidence_budget`, `generator.py:536-543`) and calls `sufficiency_check` (`generator.py:2148`). That
  is the 6-12k-token call of 2026-10-05 (review r2 #1; also 2026-09-27 11:00:55, the insufficient branch). Answer
  mode refuses `reasoning` (W0 §6), so reasoning turns are not in the baseline and add no expected call.
- A follow-up turn adds the planner: 1 call, 2 if its JSON is invalid. Tokens: about 15-21k per grounding call
  and about 10k for the answer.
- Upper bound per call: up to 3 in-batch retries on `**ERROR**` replies, plus up to 5 HTTP retries on transport
  failures. Production logs show 0 transient grounding errors and 16 "Retrying in" lines in the whole file.

## Variants and inputs

- Questions: 10 recorded production TCM questions, each read read-only from production `conversation` rows of
  dialog `7e44d1a3…` (the lab has 0 `conversation` rows for that dialog and none for `0a26cb0e…`, SELECT
  2026-10-19). `cases.json` carries, per case, the request, the production conversation history and, for the
  follow-up, the prior turn's stored answer and reference (with `turn_state`), so the planner prompt
  (`follow_up.py:714`) is production's. Each keeps its conversation id, so its production answer and reference can be
  compared:
  10 first turns (sinusitis ×2 phrasings, Lung-Qi herb comparison, Herpes treatment table, stomach meridian
  chart, insomnia acupoints, governor vessel, Citri Semen, Qi vs Blood stagnation, the German Nieren-Meridian
  question) plus the one real follow-up (`0a26cb0e…`: low back pain, then "ONLY herbal treatments with their
  formula"). Only non-reasoning production turns are taken (their `Vision branch` line shows `topk=30`, or the turn
  falls outside the log window 2026-09-03 13:05 .. 2026-10-19 and the case says so). **Correction 2026-10-19 (building
  `cases.json`):** the earlier text took Bai Tou Weng Tang from `a8baebc8…`; that conversation is the Lung-Qi question
  asked twice, and both of its turns log `topk=20` (reasoning). In dialog `7e44d1a3…` Bai Tou Weng Tang occurs only in
  `7958187a…` (reasoning); its `topk=30` turns are in another dialog (`844279ca…`). So the Lung-Qi case is
  `c46259ae…` (2026-09-20 12:50, `topk=30`) and the Bai Tou Weng Tang case is replaced by the Herpes table question
  (`7549a2cc…`, 2026-07-03, outside the log). Sinusitis: `8c4fda38…` (2026-09-03 14:27) and `4cbfeca8…`
  (2026-09-04 15:42), both `topk=30`. The final list, its sources, each case's production answer and reference
  (matched by `turn_state.user_query`, because `conversation.reference` gains an entry per completion, regenerations
  included: `conversation_service.py:291-295`), and the stub inputs are in `w2a/cases.json` (sha256 `3f2866f0…`,
  built by `w2a/build_cases.py`, read-only SELECTs). It is not changed after the first run. The follow-up's prior is turn 1's reference (`0a26cb0e…` has a
  second, earlier attempt of the follow-up in its list; production's final attempt therefore started from that
  attempt's reference as `prior_reference` if it went through `:293` or `chat_api.py:1668`, not verified against the
regenerate route; recorded, not reproduced). No case logged an answer shape, so
  the stub answers `focused`; the follow-up's planner mode is production's stored `local_expand`.
- Modes: stream non-legacy for all 11 turns. Non-stream for 2 of them (rf-chat's shape: `question`, `session_id`,
  `stream: false`).
- Controls: the W1 L14 probes before and after; the rerank forwarder up throughout. The RC-21 fault is a
  separate pin (v3 §7), not part of W2a.

## Run order and spend gate

0. **Free stub run first** (no OpenRouter call; harness in "Step 0 harness" below). It runs the 10 first turns
   and the follow-up with a recorder that keeps the Python stack of every `LLMBundle.async_chat` call, every SQL
   statement and every store request. It shows answer assembly end to end for W0 S30's positive cell, records the
   real fork client's doc-meta requests for W2c, and lists every paid call a real turn would make before any is
   made. It does **not** prove
   S32/S35 (Go gateway scope pins with refusal cells; W2c) or S31/S33 unless a case reaches them (pass criteria
   below). Steps 1-3 run only after it passes and the operator approves the spend.
1. Single-question run (sinusitis). Expected: about 28 paid calls, 2-5 min. Check the call count against
   production's non-reasoning 27-28 from the response ids before going on.
2. The other 9 first turns plus the follow-up (10 turns), then the 2 non-stream repeats. The cases are 10 first
   turns (the two sinusitis phrasings are separate cases) + 1 follow-up = 11 turns, so W2a runs 1 + 10 + 2 =
   **13 turns** × 27-30 paid calls ≈ **350-390 OpenRouter calls**, about 5.0-7.0 M tokens (25 grounding calls at
   15-21k + about 10k for the answer + small calls). Upper bound by construction: 40 calls per turn (the cap
   below) = 520 calls, and each call can make up to 6 HTTP attempts (`LLM_MAX_RETRIES` default 5,
   `rag/llm/chat_model.py:325`), so up to 3,120 OpenRouter requests without the attempt cap in step 3. (Review r1 #9 counted 14 from the earlier "(11 turns)" wording, which meant all cases.)
3. The cap is enforced in-process, not after the turn: the recorder denies the 41st chat call of a turn
   (`SideEffectDenied("paid_call_cap")`) and the turn stops; so does the 61st HTTP attempt of a turn, counted at
   the HTTP transport (production's retry setting is kept, so a turn with transport errors stops instead of
   retrying past the bound); a turn over 600 s is stopped the same way. Any boundary
   event stops the run. Stop and report; do not retry blindly. Without the cap the worst case is 25 batches × 3
   in-batch attempts × 6 HTTP attempts per turn.

The operator is told this count before step 1 (handover rule). Spend is bounded by the operator's OpenRouter limit
(D7). No graph building (D6).

## Step 0 harness (2026-10-19; reviews r1 and r2 folded in)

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
   **The 2026-10-05 extra call is explained** (review r2 #1, verified by the main agent): it is DeepResearcher's
   `sufficiency_check` on reasoning turns (see the baseline). It does not occur on answer mode's path, which
   refuses `reasoning`. Step 0 therefore does not trace it; the earlier "different code" hypothesis (f56ecec57)
   was wrong.
2. **Model override at the endpoint check.** The real resolution chain runs unwrapped (P1: `llm_id2llm_type`,
   `get_model_config_from_provider_instance` `tenant_model_service.py:525`, `get_model_config_by_id` :611). Wrapping
   the resolvers would be fragile: `dialog_service.py:52-57` and `vision_pipeline.py:44` bind them by name at
   import, so a wrap installed after loader step 6 misses `dialog_service.py:1174` and `vision_pipeline.py:5626`
   (review r1 #4). The override sits instead at the one construction point every chat-path model passes: the §2.3
   step-8 `LLMBundle` endpoint check. In step 0 only, when a config's `api_base` equals TCM's chat instance base
   URL (instance `1f41ff0e…`, chat and grounding), the check rewrites `api_base` to the loopback stub and `api_key`
   to a dummy before the bundle is built; every other field stays the resolved one. The allow-list check then
   runs on the rewritten config, so the step-0 allow list holds the stub's loopback host:port and omits
   `openrouter.ai:443`, so any construction that escapes the rewrite raises `SideEffectDenied("model_endpoint")`
   instead of a silent connection failure. The lab dialog and model rows are not changed.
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
   It runs in its own process with its own DB connection, so its SQL never enters the worker's statement
   recorder. Answer mode does not reuse query mode's `document_get_by_ids` adapter (W0 §2.1), so a
   `/documents/exists` request in step 0 is a finding, not expected traffic. The driver binds the per-request
   context (`current()`, `canonical_query.py:403, :451`: token and kb rows) around each turn, as the worker's
   request loop will.
   Its log of doc-meta requests (S26 retrieve, S27 `/exists` + scroll) from the real fork client is the serialized
   request set W2c pins from (§2.5, §2.6 of W0).
4. **Zero paid calls by topology.** The step-0 container, spelled out (it is *not* "the api's networks and
   mounts", which include the paid route):
   - networks `ragflow-go-lab_qdrant-go-private` (MySQL, MinIO, `qdrant-go`), `ragflow-go-lab_model-egress`
     (local jina embedding), `ragflow-go-lab_answer-rerank`; all three are `internal: true`, and their forwarders
     each forward to one fixed local target;
   - `extra_hosts` only `jina-reranker-m0:172.31.250.18` (as `docker/compose.go-app.yml:78-80`; without it the
     reranker does not resolve and the fork silently falls back to RRF); no openrouter mapping;
   - mounts: `/sidecar` read-only, `/lab-assets` read-only, `/run/secrets/answer-db-password`, the MinIO read
     credentials for the stand-in; no `/run/secrets/*-api-key`;
   - never `ragflow-go-lab_answer-chat` (the OpenRouter forwarder), so no paid call can leave it whatever the code
     does.
   Controls, recorded as evidence before and after the run: the W1 L14 probe set (`w1/l14_probes.sh`, which targets the
   api container; run with the step-0 container as target, TCP connect only via `harness/egress_probe.py`), with
   the OpenRouter forwarder (172.31.250.10:443), `openrouter.ai:443` and every host listener refused; a positive
   rerank control (one `jina-reranker-m0` score call answering 200) and, per turn, no RC-21 fallback record.
   The paid steps 1-3 use a different container spec: the step-0 one plus `ragflow-go-lab_answer-chat`, the api's
   openrouter `extra_hosts` mapping and `openrouter.ai:443` in the allow list, and no stub rewrite.
5. **Ordering with W2b.** Step 0 needs loader steps 1-9 (W0 §2.3). They are written once, as the first slice of
   `vision_sidecar/canonical_answer.py` (loader, narrowing, adapters, endpoint check, RC-21 recorder) plus the
   route copy of §3.3, and W2b adds frames, transport and tests on top. "W2a before W2b" means the paid measurement
   comes before the frame protocol and its pins, not before any loader code. The step-0 driver
   (`harness/w2a_step0.py`) holds only the stub, the stand-in, the override, the recorders and the case loop.
6. **Inputs.** Without the Go seam the driver builds what Go would send. The conversation (history, and for the
   follow-up the prior answer and reference with `turn_state`) comes from `cases.json`, read read-only from
   production, because the lab has none of these rows (review r1 #3). The kb rows come from the lab: `knowledgebase`
   + `fork_dataset_profile.parser_config` (QUERY.md kb rows). The driver appends the question as Go's turn start
   would (§3.2) without writing it. Nothing is written, so `ConversationService.query` (P3) finds no lab row and
   the follow-up planner sees an empty conversation topic (`name`); its history and prior evidence are
   production's. Recorded as a step-0 deviation; the paid steps run the same way unless W2b's seam is in place.
7. **Stub replies, derived from the request.** Grounding: one `[Region N | Identifier: …]` block per region the
   prompt lists, with N parsed from the prompt (wrong numbers are dropped silently, `vision_pipeline.py:4792`).
   The `Page P` field is omitted: the evidence summary gives no page for GROUP artifacts (`:3987`) and `unpaged`
   for others, the header regex makes it optional (`:4744-4748`) and the parser fills it in (`:4799`). Stage 2: an answer that cites `[ID:n]` for ids present in the prompt's evidence.
   Faithfulness: `OK`. Answer shape: the shape production logged for that case (`Answer-shape classification …
   shape=`), else `focused`. Planner: the mode production logged for the follow-up (`Follow-up plan: mode=`).
   Never `{{CLAIM:cN}}` anchors (they would trigger structured attribution, `citation_attribution.py:947`).
8. **Step-0 pass criteria** (written before code; review r1 #6). Per turn:
   - zero MISS;
   - no grounding gap or fallback: no `dialog_service.py:2611`, `:2613` or `:2621` log line (the text-fallback
     branch :2562-2569 logs nothing itself; its gaps surface in the :2611 warning), and no single-call grounding
     call after a batched one (a G1 raise or empty result switches to G2 and clears `grounding_gaps`, :2612-2623);
   - no dropped region block; `reference.faithfulness_verdict` present, not `skipped`
     (`answer_faithfulness.py:193`), and OK;
   - the final answer keeps its `[ID:n]` citations and the reference lists those chunks;
   - no `SideEffectDenied`, `schema_divergent`, `GatewayRefused`, `model_endpoint` or `paid_call_cap` event, and no
     RC-21 fallback record;
   - the statement log falls inside W0 §0.1's verdict table, or each statement outside it is listed as a finding;
   - S31 is covered only if a case reaches `OutlineCatalog.get` (the recorder says which). S33 is covered only if
     a case reaches `get_flatted_meta_by_kbs` (reached only when no selected kb names a loaded map,
     `vision_pipeline.py:136-146`); otherwise both are recorded as
     not covered and stay W2b/W2c pins.
   The run passes when all 11 turns meet these; a failing turn is a finding to fix before step 1, not a retry.

**Blocking lab gap: operator symbol maps (review r1 #2, verified 2026-10-19).** Production's api reads
`RAGFLOW_SYMBOL_MAP_PATHS=/config/symbol_maps` (`rag/utils/symbol_lexicon.py:1069`), a bind mount of
`/home/jo/rf/config/ragflow/symbol_maps` holding the operator maps `tcm.json`, `music.json`, `tarot.json`
(plus astrology, chemistry, homeopathy, math). The lab api has neither the variable nor the mount, so only the
vendored `rag/res/symbol_maps/` maps load. TCM's `symbol_domain` "tcm" is then unknown in the lab:
`_detect_symbol_domains` (`vision_pipeline.py:103`, from `dialog_service.py:1417`; the fallback runs only when no
selected kb names a loaded map, :136-146) falls through to
`get_flatted_meta_by_kbs` (an S27 doc-meta scan production never runs for TCM), and the query's symbol expansion
differs from production's. This affects every lab turn and retrieval on tcm/music/tarot datasets, not only W2a. The lab
ingestor has neither the variable nor the mount either; whether lab-ingested tcm/music/tarot chunks differ from
production's because of it is a ledger item, outside W2a. The gap was already a recorded deviation of Q1-e
(`vision_sidecar/harness/q1e_driver.py:1425`), so Q1-e's lab TCM retrieval evidence ran without operator maps too;
the ledger item says so.
Until it is closed, a lab TCM turn does not run production's path, so neither step 0 nor the paid steps measure
it. **Operator decision D13 (2026-10-19): copy the three operator maps once, read-only, into the lab's own config tree with
their sha256 recorded (W1 precedent: copied rows, no production mount), mount them at `/config/symbol_maps` with
`RAGFLOW_SYMBOL_MAP_PATHS` in the api and the step-0 container (an api recreate, with no ingestion running), and
record the provenance in the ledger.** The ingestor stays a ledger item. W0's reach statement (§2.3 step 7) gets
the correction (W0 §15).

Lab prerequisites for step 0: D13's maps in place, no ingestion task RUNNING (checked when sidecar files change), a fresh lab DB backup,
`golab_answer` (§2.2). `canonical_answer.py` and the two harness files are new sidecar files, so the ingestion
check applies when they land.

## Environment and evidence

- Runs in the lab image as a one-off container with the spec of "Step 0 harness" item 4 (step 0) or its paid
  variant (steps 1-3), as `golab_answer` (SELECT only, created for W2a/W2b; lab DB backup first).
- No ingestion task may be running while the sidecar files change; W2a changes none.
- Evidence is retained as `.txt` under `w2a/`: the statement log, boundary events, RSS samples, timings, response
  ids and HTTP attempt counts, and the probe results. `*.log` is gitignored. Keys are never printed.

## Out of scope

The Go seam, frames over stdin and persistence are W2b-W2d. W2a calls the fork route copy and `async_chat`
in-process; it stores nothing, and Go writes nothing.

## Review r1 → this version (`review_w2a_r1.md`, Codex gpt-6-astra REWORK; every finding verified by the main agent)

| # | Change |
|---|---|
| 1 | step 0 claims only S30's positive cell plus the request log; S32/S35 stay W2c; S31/S33 covered only if reached (pass criteria) |
| 2 | blocking lab gap "operator symbol maps", operator decision; W0 §15 |
| 3 | `cases.json` carries production history and the follow-up's prior answer/reference; lab has 0 rows |
| 4 | override moved to the step-8 endpoint check; `openrouter.ai:443` off the step-0 allow list |
| 5 | step-0 container spelled out (networks, reranker `extra_hosts`, mounts), L14 probe set + positive rerank control; paid variant separate |
| 6 | stub reply derivation (item 7) and step-0 pass criteria (item 8) |
| 7 | in-process cap (call 41 denied, 600 s); HTTP attempts and response ids counted separately |
| 8 | C5 moved to W2b/W2d |
| 9 | token range corrected; turn count kept at 13 (the "14" read "(11 turns)" as step 2 only) |
| 10 | C1 scoped to the paid run; stand-in SQL kept out of the recorder; `/documents/exists` is a finding; `current()` bound per turn |
| 11 | W0 §15 write-backs (a, b, c, d); RC-23 in the register |
| 12 | `w2a/chat_calls.md` body corrected |

## Review r2 → this version (`review_w2a_r2.md`, final round; Codex gpt-6.1-sol REWORK / verifier ACCEPT WITH CHANGES)

| # | Change |
|---|---|
| 1 | 10-05 call = DeepResearcher `sufficiency_check` on reasoning turns (verified: `dialog_service.py:1460`, `generator.py:536-543`, web client `reasoning: Number(enableThinking)`, log `topk=20`); baseline recounted on non-reasoning turns; no +1; Bai Tou Weng Tang from `a8baebc8…`; W0 §15 (d) corrected |
| 2 | `w2a/chat_calls.md` 10-05 section replaced |
| 3 | pass criteria: zero MISS; no :2611/:2613/:2621 line; no G2 after G1; `reference.faithfulness_verdict` |
| 4 | attempt cap (61st HTTP attempt stops the turn) and the 3,120-request bound stated |
| 5 | grounding blocks without `Page P` |
| 6 | S27 reach = no selected kb names a loaded map (here and W0 §15) |
| 7 | case and turn wording (10 first turns, 11 turns) |
| 8 | rewrite before the allow-list check; stub loopback on the step-0 allow list |
| 9 | Q1-e recorded deviation cited |

Remaining risk after the cap (operator decides): step 0 covers only stub-selected branches (C1 gated on the paid
run, pre-existing); S31/S33 may stay uncovered until W2b/W2c (pre-existing); failed-attempt billing unknown
(pre-existing); the lab ingestor and Q1-e evidence without operator maps (pre-existing, ledger).
