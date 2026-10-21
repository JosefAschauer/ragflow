# W2a paid variant (steps 1-3): container spec and driver mode (2026-10-20, v3 after review r2; cap reached)

Spend approved by the operator (D15). This page specifies the one container spec and the one driver mode that steps
1-3 of `w2a_design.md` ("Run order and spend gate") need; nothing else changes. Review: codex-code-reviewer, TIER
complex (paid boundary).

## Hard facts (verified this session)

- Step 0 run 2 passed on main `14703a72f` (`w2a/step0/step0_summary.txt`): 13/13 turns, 349 stub calls; every chat
  request was **non-stream** (stub rows: G 318, A1 13, F1 13, S1 3, P1 2, all `stream: false`).
- **Two SDK clients per turn** (review r1 #1, corrected by the main agent): TCM's model is factory
  `OpenAI-API-Compatible` (`llm_id` `…@def@OpenAI-API-Compatible`, `tenant_model.model_type` 9). The grounder is
  `llm_setting.vision_grounding_id` = the same name, resolved IMAGE2TEXT first
  (`tenant_model_service.py:198-200`) → `cv_model.OpenAI_APICV` (:756, `GptV4` family): `AsyncOpenAI` built
  **without** `max_retries`, so the SDK's default 2 retries run inside the fork's own loop. The chat rows (A1, F1,
  S1, P1) → `chat_model.OpenAI_APIChat` (:1265, `Base`): `AsyncOpenAI(max_retries=0)` (:321-322) plus the fork's
  loop (`LLM_MAX_RETRIES` 5, :325). Both call `chat.completions.create` directly and receive a `ChatCompletion`
  (no litellm, no `with_raw_response` on this path; review r1 named `OpenRouterCV`/`LiteLLMBase`, which are other
  factories). Every attempt of either goes through httpx `_send_single_request`, which the recorder counts per
  host:port (scheme default port filled in, redirect hops counted). The 60-attempt cap bounds the hidden SDK
  retries too.
- Terminal provider errors are mostly **returned, not raised**: both clients turn them into `**ERROR**: …` answer
  strings (`chat_model.py` `_exceptions_async` → `ERROR_PREFIX` message; `cv_model.py:531` and siblings), immediately
  for non-retryable codes (auth, credit/quota), so a turn can end `ok` while every paid call failed (review r1 #3).
  Two exceptions (review r2): `GptV4.describe*` raise (`cv_model.py:441`; swallowed by `expand_vision_hits`,
  `vision_pipeline.py:5857`, reached only when multimodal is off), and `Base._async_chat` returns `("", 0)` with no
  `**ERROR**` and no retry for an HTTP 200 reply without choices or content (`chat_model.py:939-944`), e.g. an
  OpenRouter error body. The latter is a fork defect candidate (production runs the same class): a provider error
  becomes a silent empty answer.
- The OpenRouter key: answer mode reads no key file (`canonical_bootstrap` ANSWER_READS = the DB password + the
  symbol maps; `test_canonical_answer.py` IsolationTests). The key is `tenant_model_instance.api_key` of instance
  `1f41ff0e…` (73 chars, `sk-or-` prefix, base_url `https://openrouter.ai/api/v1`; SELECT as `golab_answer`
  2026-10-20, key not printed), read by the fork's ORM resolution. The paid container therefore needs no
  `/run/secrets/*-api-key` mount.
- Route: `ragflow-go-egress-answer-chat-egress-1` (up), a raw TCP pipe on network `ragflow-go-lab_answer-chat`
  (internal, 172.31.250.8/29) at 172.31.250.10:443 → `openrouter.ai:443`; TLS end to end, so the client must resolve
  `openrouter.ai` to 172.31.250.10 (`extra_hosts`, as `docker/compose.go-app.yml:78-80`). It listens on 443 only.
- `canonical_bootstrap.allow_endpoint(host, port)` resolves the host (through `/etc/hosts`, so the `extra_hosts`
  mapping) and admits the resolved addresses; `canonical_answer.model_endpoint` admits an https chat config only if
  its `(host, port)` is in the allow list.
- Impact (CodeGraph callers): every symbol this change touches (`worker_main`, `run`, `report`, `evaluate_turn`,
  `egress_targets`, `probe_failures`, `install_recorders`, `turns_of`, `Recorder`, `main`) is called only inside
  `harness/w2a_step0.py` and `test_w2a_step0.py`. `canonical_answer.stub_rewrite` is not changed (paid mode passes
  `rewrite=None`, the `AnswerWorker` default). No production, Go or api code changes; the api and ingestor never load
  the harness.

## 1. Container: `docker/compose.w2a-paid.yml`

The step-0 spec (`docker/compose.w2a-step0.yml`) with exactly these differences (its header says so):

| | step 0 | paid |
|---|---|---|
| project name / service | `ragflow-go-w2a-step0` / `step0` | `ragflow-go-w2a-paid` / `paid` |
| networks | lab, model-egress, answer-rerank | + `answer-chat` (external `ragflow-go-lab_answer-chat`) |
| extra_hosts | `jina-reranker-m0:172.31.250.18` | + `openrouter.ai:172.31.250.10` |
| evidence mount | `w2a/step0` → `/w2a-out` | `w2a/paid` → `/w2a-out` (created `2775`, gid 1000) |
| command | `run --cases … --out /w2a-out` | `run --mode paid --cases …`; `--out` and the case selection are given per step on `docker compose run` |

Everything else is identical: read-only rootfs, user 0:1000, no capabilities, the same mounts (no key file), memory,
CPU and pid limits.

## 2. Driver: `--mode paid` in `harness/w2a_step0.py`

One script, two modes (`--mode stub` the default, unchanged). Paid mode differs by:

1. **No stub.** No `answer_stub.py` process, no `stub_control`, no stub records; the worker gets `rewrite=None`.
2. **Allow list and chat endpoint.** The chat endpoint is `(host, port)` of the TCM chat instance's `base_url` read
   from the DB (the driver already reads it, `go_rows`), required to be `("openrouter.ai", 443)` over https, else the
   run refuses to start. The allow list is the stand-in, the two local model endpoints and that pair; the stub's
   loopback port is not in it. The recorder's capped endpoint (`Recorder.chat_endpoint`) is that pair.
3. **Response recorder.** `install_recorders` additionally wraps `openai.resources.chat.completions.Completions.create`
   and `AsyncCompletions.create` (wrap, never replace; the class methods, so both clients' instances are covered).
   The wrapper never raises into the call: it reads attributes with defaults inside its own `try`, and a result
   that is not a `ChatCompletion` (anything without `id`/`usage`) is recorded as `{"id": null, "type": <class
   name>}`, a finding. Per call: the response `id`, `model`, `usage`
   (prompt/completion/total tokens), wall ms, the call site of the enclosing `LLMBundle` call, and the request's
   `w2a/chat_calls.md` row from `answer_stub.classify({"messages": kwargs["messages"]})` (a pure function of the
   body; imported in the worker before `isolate`), so every paid call carries the same row label the stub gave in
   step 0 and an unclassified request is `MISS` (a finding), the client class (`OpenAI_APICV` / `OpenAI_APIChat`:
   the class of `self` in the frame that called `create`, since the SDK resource only references the `OpenAI`
   client), and `empty` / `error_body` (no choices or no content; `model_extra["error"]` present, its text not
   kept); an exception is
   recorded by class name and HTTP status only (no message: SDK error messages can quote request content). The
   `LLMBundle` chat-method wrapper also records each call's result kind: an answer string (or a tuple's first item,
   or any item an async generator yields) **containing** `**ERROR**` is a `provider_error` (the fork's error code
   only, else `unclassified`; no message), and an exception leaving the method is a `provider_error`
   `raised:<class>` (re-raised unchanged). A streaming result
   (never seen in step 0) is recorded as `{"stream": true, "id": null}` and is a finding (C4 incomplete), not
   unwrapped. Recorded in both modes (step 0's stub also returns ids), but only paid mode reports them as C4.
4. **Egress probes.** In paid mode the paid route (`172.31.250.10:443`, `openrouter.ai:443`) moves from "blocked" to
   "REACHABLE" (TCP connect only: the forwarder opens a TCP connection to openrouter.ai and closes it; no TLS, no
   request, no spend). Everything else in W1's set stays blocked, including `172.31.250.10:80/8000` and
   `openrouter.ai:80`.
5. **Case selection.** `--only a,b` restricts the stream turns to those case ids; `--non-stream` (existing) lists the
   non-stream repeats, empty for none; the non-stream repeats are built from the full case list, not from the
   `--only` subset. An id in either list that is not in `cases.json` stops the driver before anything runs
   (review r1 #8). Step 1: `--only sinusitis_a --non-stream ""`. Steps 2-3: `--only` the other
   10 case ids, `--non-stream` default (`sinusitis_a,low_back_followup`).
6. **Evaluation.** The stub-only criteria do not apply (MISS; "faithfulness OK"; "answer has citations" — a real
   model may legitimately fail these). Per turn the paid report splits:
   - **failures** (the run's measurement is invalid; the run stops at the first boundary event as in step 0): turn
     not ok; any boundary code (`turn_deadline` included: it stops the run and is reported as C3 evidence, not as a
     harness defect); a `provider_error`; an `empty` or `error_body` response; an empty final answer on an ok turn;
     a non-SELECT statement; a stand-in refusal; an RC-21 rerank fallback (the
     lab path would differ from production's); a probe not in its wanted state; worker exit ≠ 0; a rerank control
     not 200;
   - **measurements** (C1-C4): chat calls by site (LLMBundle), response ids (SDK), HTTP attempts to the chat endpoint,
     tokens (prompt/completion/total, per call and per turn), calls per `chat_calls.md` row, turn seconds, peak RSS,
     the statement log against W0 §0.1;
   - **findings** (reported, not failures): HTTP attempts without a response id (retries; billing of a failed
     attempt is unknown); chat calls ≠ response ids; a streaming result; a `MISS` row; grounding gaps or G2 after G1; dropped
     region blocks; faithfulness verdict missing, skipped or not passed; no citation or a citation outside the
     reference; statements outside W0 §0.1; `/documents/exists` requests;
   - **structural comparison** (D3, reported): answer chars, citation count and reference chunk count beside the
     production case's stored answer and reference (`cases.json`).
7. **Evidence.** Files are prefixed `paid_` instead of `step0_` (summary, turns, chat_calls, responses, sql, store,
   rss, probes, records). Redaction runs on **values before serialization** (a recursive walk over every string in
   a record: `sk-or-[A-Za-z0-9_-]+` → `sk-or-[REDACTED]`, `Bearer [A-Za-z0-9._~+/=-]+` → `Bearer [REDACTED]`, so
   JSON stays parseable), in the worker before `emit` and in the driver before each evidence file; the copied
   worker stderr is redacted **per line** (the copier splits on newlines, not 64 KiB chunks). Redaction counts go
   in the summary; a count > 0 is a finding to trace. The host-side scan before commit stays (handover rule).
   The driver sets `umask(0o002)` so `step1/` and `step23/` stay group-writable for the host user (review r1 #7).
8. **Caps** 40 calls, 60 attempts, 900 s per turn (600 s until D17); backstop +60 s. A `turn_deadline` stop is a C3
   finding, not a harness defect: step-0 turns took 64-124 s with instant grounding, production grounding is about
   80% of 76-278 s, so paid turns should land around 150-350 s.
9. **Stop rules (paid mode).** (a) **Preflight:** the worker starts no turn unless `egress_before` has every target in
   its wanted state (the driver runs it first and does not start the worker otherwise) and `rerank_before` is ok.
   (b) **Per turn:** after a turn that is not ok, has a boundary code, a `provider_error`, an `empty`/`error_body`
   response, a response without usage (it would count as 0 tokens against the budget), an empty final answer, or an
   RC-21 fallback, no further turn starts. This includes the fork's own `**ERROR**`-driven
   in-batch retries and image-cap discovery (`dialog_service.py:2532-2548`, `:2700`): even when the retry
   recovers, the run stops after that turn and the main agent reads the cause (review r2 #6).
   (c) **Token budget:** no further turn once the run's total tokens reach `--token-budget` (default 10 M, D17; was 7 M under D15);
   steps 2-3 pass 10 M minus step 1's total; a budget ≤ 0 is refused before anything runs. A turn in progress can
   overrun by at most its own size (cap 40 calls). Stub mode keeps its rule (stop on a boundary event only). A stop is never followed by a
   blind retry: the main agent reads the cause; re-running the failed turn needs the operator, while running the
   not-yet-run cases after a diagnosed transient (e.g. a single provider 5xx) is reported and decided by the main
   agent.
10. **Invocation.** `docker compose run` replaces the service's `command:`; it does not append. The compose file
   carries the step-1 command; steps 2-3 pass the full vector after the service name:
   `docker compose -f docker/compose.w2a-paid.yml run --rm paid -B /sidecar/harness/w2a_step0.py run --mode paid
   --cases /w2a/cases.json --out /w2a-out/step23 --token-budget <10 M - step 1 total> --only <10 ids>`.

## 3. Step gates

- **Step 0 re-run first (free).** The new SDK recorder also runs in stub mode, so step 0's spec is re-run once on the
  merged code before step 1 (review r1 #6), into `--out /w2a-out/rerun_paid_code` (the committed step-0 evidence
  stays): it must still pass, and `step0_responses.txt` must show a response id (the stub's `w2a-step0-<n>`) on every
  call, `empty: false`, and client class `OpenAI_APICV` for G rows and `OpenAI_APIChat` for the others. This
  exercises both real client paths at no cost.
- **Step 1** (`--out /w2a-out/step1`, sinusitis_a stream only). The driver computes `step1_gate` (PASS/FAIL with
  every reason) and writes it in the summary. PASS requires: no failure; response ids = LLMBundle chat calls = HTTP
  attempts to the chat endpoint (no retry, no hidden SDK retry); no `MISS` row and no non-`ChatCompletion` result;
  rows only G, A1, F1 and at most one S1; A1 = 1, F1 = 1, G = 25 (sinusitis_a's step-0 count: the batch count is
  fixed by retrieval before any grounding reply); total 27-28; and the token projection (the turn's total tokens ×
  13) ≤ 10 M (D17; 7 M under D15, review r2 #3). The primary comparison is step 0's 27 for the same case; production's
  non-reasoning 24-33 is reported, and F5 (baseline dialog mix) does not block step 1. FAIL: stop, report to the
  operator. Image-cap discovery retries (`vision_pipeline.py:4061-4075`) were never exercised by the stub; if they
  occur they show as attempts > ids and fail the gate.
- **Steps 2-3** (`--out /w2a-out/step23`, 10 stream turns then the 2 non-stream repeats). Stop on any failure; no
  retry of a turn. Afterwards: totals against the 349 estimate and the 520/780 bounds; C2/C3 numbers for
  `fork_sidecar.answer` (W2b).
- `vision_sidecar/` is bind-mounted live: the implementation changes `harness/w2a_step0.py` and
  `test_w2a_step0.py`, so the no-RUNNING-ingestion check applies when the worktree merges into main, and again
  before each run. Lab stack, `qdrant-go`, both egress forwarders and `jina-reranker-m0` up before each run.

## 4. Pins (shape table; one pin per cell, each mutation-checked)

| Shape | Code path | Pin |
|---|---|---|
| paid config | `run` builds the worker config | no stub url/port, `rewrite` absent, allow list = stand-in + 2 local + `openrouter.ai:443`, recorder endpoint = that pair |
| base_url not `https://openrouter.ai…:443` | paid start check | run refuses before any probe or worker |
| non-stream SDK result | response recorder | id, model, usage, site, row recorded |
| unclassifiable request | response recorder | row `MISS`, finding |
| result without id/usage (e.g. a raw response) | response recorder | `id: null`, class name, no exception into the call |
| both client classes | response recorder | a `Completions.create` and an `AsyncCompletions.create` on two client instances both recorded with their class |
| `**ERROR**` answer from a chat method | LLMBundle wrapper + `worker_main` | `provider_error`, run stops after the turn |
| turn not ok without boundary (paid) | `worker_main` | no further turn started; stub mode still continues |
| RC-21 fallback on an ok turn (paid) | `worker_main` | no further turn started |
| `rerank_before` not ok / `egress_before` failing (paid) | preflight | no turn started, worker not started for the probe case |
| unknown id in `--only` / `--non-stream` | `turns_of` | driver stops before probes |
| `--only sinusitis_a` with default `--non-stream` | `turns_of` | `sinusitis_a#non_stream` still built |
| key or bearer token inside a JSON string value | redaction | replaced, JSON still parses, counted |
| key split across a 64 KiB boundary in stderr | per-line stderr copy | redacted |
| step-1 gate | `step1_gate` | one pin per PASS condition, each failing alone |
| HTTP 200 without choices / with an error body | response recorder, `paid_stop`, `evaluate_paid` | flagged, failure, run stops |
| empty final answer on an ok turn | `evaluate_paid` | failure |
| exception leaving a chat method | LLMBundle wrapper | `provider_error raised:<class>`, re-raised |
| token budget reached (paid) / stub mode | `turn_loop` | no further turn / ignored |
| SDK raises | response recorder | class name only, no message, exception re-raised |
| streaming SDK result | response recorder | `stream: true`, `id: null`, finding |
| paid probes | `egress_targets(mode)` | paid route REACHABLE, `172.31.250.10:80/8000` and `openrouter.ai:80` blocked; stub mode unchanged |
| `--only` / `--non-stream ""` | `turns_of` | step-1 list = one stream turn; step-2/3 list = 10 + 2 |
| paid evaluation | `evaluate_paid` | each failure class fails; each finding class does not fail |
| attempts > ids | `evaluate_paid` | finding "attempts without a response id" |
| stub mode | existing pins | unchanged and green |

Verification: host pytest on `test_w2a_step0.py` (and the whole host suite), `pyright --project
vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`, the lab-image unittest suite;
then the free step-0 re-run (§3). Not pinned (recorded): a cap denial inside a parallel grounding batch — the
worker catches `SideEffectDenied` (a `BaseException`) at the turn boundary, and how the fork's `asyncio.gather`
propagates it is the fork's behaviour, observed only if the cap fires.

## Out of scope

W2b frames/transport, the Go seam, payload indexes (PB-5 operator option), F2b-F5. No change to `canonical_answer.py`.

## Review r1 → v2 (`review_paid_r1.md`; Codex gpt-6-astra REWORK / reviewer ACCEPT WITH CHANGES; each finding verified)

| # | Change |
|---|---|
| 1 | Two SDK clients confirmed, but `OpenAI_APICV` + `OpenAI_APIChat` (factory `OpenAI-API-Compatible`), not `OpenRouterCV`/litellm; the wrapper never raises, tolerates non-`ChatCompletion` results, records the client class; pins for both |
| 1b | the CV client's hidden SDK retries (default 2) stated; bounded by the attempt cap; visible as attempts > ids |
| 2 | preflight (egress_before, rerank_before) and per-turn RC-21 stop |
| 3 | `**ERROR**` answers recorded as `provider_error`; the run stops after that turn |
| 4 | `step1_gate` computed by the driver with reasons, G rule and token projection |
| 5 | redaction on values before serialization; stderr per line |
| 6 | free step-0 re-run before step 1 |
| 7 | `umask(0o002)` |
| 8 | unknown ids stop the driver; non-stream repeats from the full list |
| 9 | `turn_deadline` stops the run and is C3 evidence |

## Review r2 → v3 (`review_paid_r2.md`; Codex gpt-6-astra and reviewer ACCEPT WITH CHANGES; final round)

| # | Change |
|---|---|
| 1 | `empty` / `error_body` per response; failure and run stop; empty final answer is a failure; fork defect candidate recorded above |
| 2 | already a substring check on every yielded item (pinned) |
| 3 | step-1 projection gate 7 M (10 M since D17) |
| 4 | cumulative `--token-budget` stop (default 7 M, 10 M since D17; steps 2-3 get the remainder) |
| 5 | exceptions leaving a chat method are `provider_error raised:<class>` |
| 6 | stop rule text: `**ERROR**`-driven retries stop the run even when they recover |
| 7 | client class text: the caller frame's `self` (pinned with both classes) |
| 8 | G = 25, total 27-28 for sinusitis_a |
| 9 | step-0 re-run into `rerun_paid_code/`; responses file checked |

Remaining risk after the cap (for the operator):
- Pre-existing: the fork's silent `("", 0)` on an error-body 200 (now detected by the harness, not fixed in the fork);
  a cap denial inside `asyncio.gather` and cancellation are not pinned (observed only if a cap fires); the model
  identity is traced through source and the free step-0 re-run, not a live call before step 1.
- From v2/v3: a recovered transient (`**ERROR**` retry, image-cap discovery) stops the run; resuming the not-yet-run
  cases is decided after reading the cause, and costs no extra calls beyond the stopped turn.

## Implementation review r1 (`review_paid_impl_r1.md`; ACCEPT WITH CHANGES) → fixed in the same branch

| # | Change |
|---|---|
| 1 | an empty final answer stops the run (§2.9 b) |
| 2 | steps 2-3 command carries `--token-budget` (compose header, §2.10) |
| 3 | `usage_missing` per response: failure and stop |
| 4 | AST pins for `run()` ordering (turns_of → paid_endpoint → egress_before → no Popen before the preflight return) and the paid config (`rewrite=None`, allow list, recorder endpoint) |
| 5 | `--token-budget ≤ 0` refused in paid mode |
| 6 | an SDK error is not also an empty/error-body/usage-less response |
| 7 | gate cells F1, S1, zero tokens, missing id; cells built consistent so each fails alone |
| 8 | traceback and error text redacted before the cut |
| 9 | worker records redacted after serialization (covers `default=str`) |

## Implementation review r2 (`review_paid_impl_r2.md`; final round, ACCEPT WITH CHANGES, all Low) → fixed

| # | Change |
|---|---|
| 1 | records redacted per value and again after serialization (a token behind a JSON-escaped control character); pinned |
| 2 | `usage_missing` unless prompt, completion and total tokens are all present |
| 3 | `failure_fields` pins the redact-before-cut order; `stub_port` pinned in the paid config |
| 4 | a streaming result is `usage_missing`, so it stops a paid run (§2.9 b holds without exception) |
| 5 | `Bearer` no longer matches its own replacement: a second pass counts nothing |

Remaining risk (operator): none new from the fixes; carried from the design rounds — the fork's silent `("", 0)`
(detected, not fixed; register candidate), a cap firing inside `asyncio.gather` unpinned, and a recovered transient
stops the run.

## D17 (2026-10-21): budget and turn cap after step 1 run 2

The 2026-09-03 baseline was a reranker outage; healthy production and the lab both ground at ~25-27k tokens per call
(`paid/step1_findings.md`, `paid/grounding_text_audit.md`). Operator: token budget 10 M (amends D15's 7 M), step-1
projection gate 10 M, per-turn cap 900 s (a grounding reply stalled > 7 min in run 2). `TURN_SECONDS`,
`STEP1_TOKEN_PROJECTION`, `TOKEN_BUDGET` changed accordingly; the gate's other conditions are unchanged.

Known limit of the 900 s cap (review_d17_r1.md #1): the grounding client (`OpenAI_APICV`) keeps the SDK's 600 s
per-request timeout and 2 retries, so a request that stalls past 600 s is re-sent (another ~27k tokens) and the turn
still ends at 900 s; the cap rescues only a slow reply that arrives within it. A recovered SDK retry shows as attempts
> response ids (a finding, not a stop). Production has the same per-request bound.
