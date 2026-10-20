# W2a paid variant (steps 1-3): container spec and driver mode (2026-10-20, v1)

Spend approved by the operator (D15). This page specifies the one container spec and the one driver mode that steps
1-3 of `w2a_design.md` ("Run order and spend gate") need; nothing else changes. Review: codex-code-reviewer, TIER
complex (paid boundary).

## Hard facts (verified this session)

- Step 0 run 2 passed on main `14703a72f` (`w2a/step0/step0_summary.txt`): 13/13 turns, 349 stub calls; every chat
  request was **non-stream** (stub rows: G 318, A1 13, F1 13, S1 3, P1 2, all `stream: false`).
- The fork's chat client: `rag/llm/chat_model.py:321-322` builds `OpenAI`/`AsyncOpenAI` with `max_retries=0`; the
  fork's own retry loop (`LLM_MAX_RETRIES`, default 5, :325) re-calls `chat.completions.create`. Every attempt goes
  through httpx `_send_single_request`, which the step-0 recorder already counts per host:port (scheme default port
  filled in, redirect hops counted).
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
   and `AsyncCompletions.create` (wrap, never replace). Per call: the response `id`, `model`, `usage`
   (prompt/completion/total tokens), wall ms, the call site of the enclosing `LLMBundle` call, and the request's
   `w2a/chat_calls.md` row from `answer_stub.classify({"messages": kwargs["messages"]})` (a pure function of the
   body; imported in the worker before `isolate`), so every paid call carries the same row label the stub gave in
   step 0 and an unclassified request is `MISS` (a finding); an exception is
   recorded by class name only (no message: SDK error messages can quote request content). A streaming result
   (never seen in step 0) is recorded as `{"stream": true, "id": null}` and is a finding (C4 incomplete), not
   unwrapped. Recorded in both modes (step 0's stub also returns ids), but only paid mode reports them as C4.
4. **Egress probes.** In paid mode the paid route (`172.31.250.10:443`, `openrouter.ai:443`) moves from "blocked" to
   "REACHABLE" (TCP connect only: the forwarder opens a TCP connection to openrouter.ai and closes it; no TLS, no
   request, no spend). Everything else in W1's set stays blocked, including `172.31.250.10:80/8000` and
   `openrouter.ai:80`.
5. **Case selection.** `--only a,b` restricts the stream turns to those case ids; `--non-stream` (existing) lists the
   non-stream repeats, empty for none. Step 1: `--only sinusitis_a --non-stream ""`. Steps 2-3: `--only` the other
   10 case ids, `--non-stream` default (`sinusitis_a,low_back_followup`).
6. **Evaluation.** The stub-only criteria do not apply (MISS; "faithfulness OK"; "answer has citations" — a real
   model may legitimately fail these). Per turn the paid report splits:
   - **failures** (the run's measurement is invalid; the run stops at the first boundary event as in step 0): turn
     not ok; any boundary code; a non-SELECT statement; a stand-in refusal; an RC-21 rerank fallback (the lab path
     would differ from production's); a probe not in its wanted state; worker exit ≠ 0; a rerank control not 200;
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
   rss, probes, records). Before writing, every evidence line passes a redaction of `sk-or-[A-Za-z0-9_-]+` and
   `Bearer \S+` (counted in the summary; a count > 0 is a finding to trace). The host-side scan before commit stays
   (handover rule). `worker_stderr.log`/`standin.log` stay `*.log` (gitignored) and are scanned too.
8. **Caps** unchanged (40 calls, 60 attempts, 600 s per turn; backstop +60 s). A `turn_deadline` stop is a C3
   finding, not a harness defect: step-0 turns took 64-124 s with instant grounding, production grounding is about
   80% of 76-278 s, so paid turns should land around 150-350 s.
9. **Stop on any failed turn.** In paid mode the worker starts no further turn after a turn that is not ok, with or
   without a boundary code (a `TurnError` after the fork's retries included); stub mode keeps its rule (stop on a
   boundary event only).
10. **Invocation.** `docker compose run` replaces the service's `command:`; it does not append. The compose file
   carries the step-1 command; steps 2-3 pass the full vector after the service name:
   `docker compose -f docker/compose.w2a-paid.yml run --rm paid -B /sidecar/harness/w2a_step0.py run --mode paid
   --cases /w2a/cases.json --out /w2a-out/step23 --only <10 ids>`.

## 3. Step gates

- **Step 1** (`--out /w2a-out/step1`, sinusitis_a stream only). Proceed to steps 2-3 only if: no failure; response ids
  = chat calls = HTTP attempts (no retry); no `MISS` row; the per-row counts match step 0's for this case (G 25, A1 1,
  F1 1 = 27) up to the G count, which follows the real retrieval (step 0's range over all cases: 20-25). The primary
  comparison is step 0's 27 for the same case; production's non-reasoning 24-33 is secondary and F5 (baseline dialog
  mix) does not block step 1. Any other outcome: stop, report to the operator.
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
| turn not ok without boundary (paid) | `worker_main` | no further turn started; stub mode still continues |
| SDK raises | response recorder | class name only, no message, exception re-raised |
| streaming SDK result | response recorder | `stream: true`, `id: null`, finding |
| paid probes | `egress_targets(mode)` | paid route REACHABLE, `172.31.250.10:80/8000` and `openrouter.ai:80` blocked; stub mode unchanged |
| `--only` / `--non-stream ""` | `turns_of` | step-1 list = one stream turn; step-2/3 list = 10 + 2 |
| paid evaluation | `evaluate_paid` | each failure class fails; each finding class does not fail |
| attempts > ids | `evaluate_paid` | finding "attempts without a response id" |
| key-shaped text in evidence | redaction | replaced, counted |
| stub mode | existing pins | unchanged and green |

Verification: host pytest on `test_w2a_step0.py` (and the whole host suite), `pyright --project
vision_sidecar/pyrightconfig.lab.json`, `python3 -B vision_sidecar/vendor_tool.py verify`, the lab-image unittest suite;
then step 0's spec is not re-run (stub mode unchanged, pinned).

## Out of scope

W2b frames/transport, the Go seam, payload indexes (PB-5 operator option), F2b-F5. No change to `canonical_answer.py`.
