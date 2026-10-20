# W2a paid implementation review r1 (commit 17f77def8, `git diff HEAD~1`)

Reviewer: codex gpt-6-astra (profile: default), exit 0, read-only; every finding re-verified by the reviewer at file:line.
Tier: complex. Round 1 of max 2.

## Impact checked

CodeGraph initialized in the worktree (Codex: file-scoped `callers`/`callees`/`impact`; reviewer: `codegraph callers`).

| Symbol | Callers / readers found |
|---|---|
| `turn_loop` | `worker_main` (w2a_step0.py:912); tests `loop`, `test_paid_mode_stops_once_the_token_budget_is_spent` |
| `paid_stop`, `turn_tokens` | `turn_loop`; `PaidStopTests` |
| `install_recorders` (+ wrappers `generator`/`coroutine`/`method`, `create`, `create_async`, `record_response`) | `worker_main`; `RecorderInstallTests.setUp`, `PaidRecorderTests.install`; installed dynamically on `LLMBundle`, `openai...Completions.create`, `AsyncCompletions.create` |
| `response_entry`, `caller_class`, `error_text` | `record_response`; `checked` |
| `Recorder.response`, `provider_error`, `begin`, `take` | `record_response`, `checked`/`raised`, `worker_main`/`run_one`/`rerank_after` |
| `evaluate_paid`, `paid_measurements`, `step1_gate` | `report` (1406, 1461); evaluation and gate tests |
| `turns_of`, `paid_endpoint` | `run` (1228, 1239, 1240); selection/endpoint tests |
| `egress_targets`, `probe`, `probe_failures` | `probe`; `run` (1243-1244, 1321); `report` (1367); probe tests |
| `Redactor`, `copy_redacted` | `worker_main` (845), `run` (1259, 1282), `report` (1345); redaction tests |
| `run`, `report`, `main` | `main`; report tests (`run` itself has no test caller) |

No other importer: literal sweep finds `w2a_step0` only in the harness, its test, the two compose files and a
docstring in `canonical_answer.py:8`. Runtime change confined to the harness; api/ingestor never load it.
Serena was not usable for the Python callback lookup (path ignored); dynamic installation checked by reading source.

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Medium (Codex: High) | vision_sidecar/harness/w2a_step0.py:778-792 vs :1133-1134 | `paid_stop` does not stop on an empty final answer on an ok turn, which `evaluate_paid` counts as a failure; design §3 steps 2-3 says "stop on any failure" (§2.9b's list omits it, a design inconsistency). Scenario: the model returns only a `<think>` block; `dialog_service._extract_visible_answer` (vendor dialog_service.py:4318, used at :4584) yields `""`, the SDK recorder sees non-empty content, so no `empty` flag and no stop; up to 11 more paid turns run after a turn the report fails. Codex reproduced this offline. | In `paid_stop`, return a reason when `ok` and `final_payload(outcome)` has an empty `answer` (same test as :1132-1134); pin it in `test_paid_stop_reasons` and the loop test. | VERIFIED |
| 2 | Medium | docker/compose.w2a-paid.yml:14-17 | The documented steps-2/3 command omits `--token-budget`, so the run gets the default 7 M instead of "7 M minus step 1's total" (§2.9c). Scenario: step 1 spends 500 k; steps 2-3 copied from the header may spend another 7 M (plus one turn's overrun) — total above D15's 7 M. (Design §2.10's own example also omits it.) | Add `--token-budget <7000000 - step-1 total>` to the header command (and §2.10), stating where the step-1 total is read (`paid_summary.txt` "totals"). | VERIFIED |
| 3 | Medium | w2a_step0.py:580-582, :795-796, :1061-1062, :1164-1165 | A response with an id but no `usage` records `usage: {}`, counts as 0 tokens, produces no finding, and the gate still PASSes when other responses have usage; design §2.3 treats "anything without id/usage" as a non-ChatCompletion finding. Scenario: one grounding reply omits `usage` (OpenRouter provider variance); the cumulative budget (§2.9c) and the step-1 projection both undercount, silently. Codex reproduced with a real `ChatCompletion` model object. | Mark a non-stream, non-error response without the three usage ints (e.g. `usage_missing: true`); report it as a finding in `evaluate_paid` and fail `step1_gate` on it. Pin both. | VERIFIED |
| 4 | Medium | vision_sidecar/test_w2a_step0.py (no `s0.run(` call anywhere) | §4 rows "paid config" (no stub url/port, `rewrite` absent, allow list = stand-in + 2 local + openrouter.ai:443, recorder endpoint), "base_url refusal before any probe or worker", "egress_before failing → worker not started" and "unknown id → stops before probes" have no pin at the `run()`/`worker_main` level. `test_a_failed_egress_preflight_fails_without_turns` (:1290) calls `report()` only. The 35 killed mutants therefore cannot have exercised the preflight ordering in `run()` (:1228 → :1239 → :1243-1247 → :1273) or `rewrite = None if paid` (:868). The code is correct by reading today; the guard is unprotected against regression. | Cheapest: the AST pattern already used at test :1240 — assert in `run` that `turns_of`, `paid_endpoint` and the egress-before `return report(...)` precede `subprocess.Popen`, and that the config dict has `stub_url`/`stub_port` None and the allow list shape in paid mode; or factor a `worker_config(mode, chat_endpoint, ...)` helper and pin it directly. | VERIFIED |
| 5 | Low (Codex: Medium) | w2a_step0.py:809-821, :1491 | The token budget is checked only after a turn, so `--token-budget 0` or negative still runs one full paid turn. Only reachable by operator input (the step-1 gate keeps step 1 ≤ 538 k, so the remainder is positive). | Before the loop (or in `main`), refuse a non-positive budget in paid mode; or check `spent >= token_budget` before `run_one`. | VERIFIED |
| 6 | Low | w2a_step0.py:663-669 with :587 | On an SDK exception, `response_entry(None, …)` sets `empty: True` before `update(error=…)`, so every SDK error is also reported as "empty or error-body response None" (failure + stop reason) beside the error finding. Stop-safe, but misleading evidence; and the test fixture at test :1098 (`{"error": "RateLimitError", …}` without `empty`) is a shape the recorder never produces, so the "finding, does not fail" cell does not reflect runtime. | Skip `empty`/`error_body` when `error is not None` (or set both False there); build the fixture from `record_response`. | VERIFIED |
| 7 | Low | vision_sidecar/test_w2a_step0.py:1138-1161 | §4 "one pin per PASS condition, each failing alone" is incomplete: no F1≠1 cell and no S1>1 cell (they share one `if` with A1 at w2a_step0.py:1157, so a mutant dropping either clause survives); the zero-token branch (`not total_tokens`, :1165) and a non-ChatCompletion result (id None → ids≠responses) have no cell; the "A1 2" cell also changes G to 24. The total 27-28 check (:1162) cannot fail alone (rows are restricted to G/A1/F1/S1 with G=25, A1=1, F1=1, S1≤1), and `test_the_total_bound_and_the_case_identity` only asserts the constants. | Add F1, S1, zero-token and id-None cells, each changing one condition; drop or document the redundant total check. | VERIFIED |
| 8 | Low | w2a_step0.py:907 | `traceback.format_exc()[-6000:]` slices before redaction; a tail slice that starts inside a key removes its `sk-or-` prefix, so the remainder escapes both patterns. (Head slices `[:2000]`, `[:200]`, `[:300]` keep the prefix and are fine.) Requires the key to appear in a traceback at all. | Redact the full text, then slice. | VERIFIED (mechanism); reachability SUSPECTED |
| 9 | Low | w2a_step0.py:848 | The worker redacts before `json.dumps(..., default=str)`, so a non-JSON object whose `str()` contains a key is stringified after redaction and lands unredacted in the raw `paid_records.txt` (:1305; `report()` re-redacts its own outputs after `json.loads`). | Serialize with `default=str`, `json.loads`, redact, serialize again (or redact `str(obj)` in a `default` hook). | VERIFIED (mechanism); reachability SUSPECTED |

## Verified clean

- Preflight ordering in `run()`: `turns_of` validation (:1228) precedes the DB read; `paid_endpoint` (:1239) precedes
  the first probe (:1243); a failing paid `egress_before` returns before any `Popen` (:1244-1247); `rerank_before`
  not ok starts no turn (`turn_loop` :805-808) and skips `rerank_after` via the `preflight:rerank_before` boundary.
- No paid turn starts after a §2.9b stop or a boundary (`turn_loop` :813-821); after a boundary the event loop is
  never run again; `rerank_after` (local reranker) is the only post-stop call.
- Recorder cannot raise into a paid call: the SDK and LLMBundle wrappers catch `Exception` only (:633, :645, :657,
  :681, :692) and re-raise, so `SideEffectDenied`/`CancelledError` pass through unchanged; `record_response` has
  its own `try` with a fallback entry; the pre-`try` calls (`vendor_stack`, `caller_class`, `monotonic`) do not
  raise on a method call. `sys._getframe(1)` in `create_async` resolves to the awaiting fork frame; pinned with real
  `AsyncOpenAI`/`OpenAI` clients (test :935). Fork call sites checked: cv_model.py:301 (GptV4.async_chat, inside a
  method of `OpenAI_APICV`), chat_model.py:939 (`Base._async_chat`).
- Caps: chat endpoint compared after httpx default-port fill; extra_hosts keeps `request.url.host` = `openrouter.ai`,
  so hidden SDK retries count as attempts against the 60 cap.
- `step1_gate` thresholds match §3 (G 25, A1 1, F1 1, S1 ≤ 1, total 27-28, projection × 13 ≤ 7 M, ids = calls =
  attempts); MISS covered by the row-set check, non-ChatCompletion by ids = responses.
- Redaction: worker records before `emit`, worker stderr per line (pinned across a 64 KiB boundary), every driver
  evidence file from re-redacted records; JSON stays parseable (pinned). `standin.log` is not redacted, but the
  stand-in never loads the fork ORM or the model key (no key source).
- Stub mode: `turn_loop(paid=False)` reduces to the old boundary-only loop; `chat_endpoint` stays
  `127.0.0.1:18091`; allow list and `stub_rewrite` unchanged; `all_pass` refactor into `run_failures` is equivalent.
  Intentional change: an unknown `--non-stream` id now exits (was skipped), per review r1 #8. New
  `step0_responses.txt` only adds evidence.
- Compose: `compose.w2a-paid.yml` differs from step 0 exactly as the §1 table says. It mounts the main checkout's
  `vision_sidecar`, so it runs the merged code only (pre-merge, main's driver rejects `--mode` in argparse: no spend).

## Tests touched

`vision_sidecar/test_w2a_step0.py` (new classes PaidSelectionTests, PaidEndpointTests, RedactionTests,
PaidRecorderTests, PaidEvaluationTests, Step1GateTests, PaidStopTests, PaidReportTests). Not re-run by the reviewer;
Codex ran 30 selected tests green and saw `test_an_empty_or_error_body_reply_is_flagged` (:999-1006) time out on its
host Python 3.10 (main agent's run on /home/jo/.venv passed; environment difference, not reproduced here).

Side effect: Codex's Serena session created an untracked `.serena/` directory in the worktree (no tracked file
changed; `git status --short` otherwise shows only `.codegraph/` and this file).

## Verdict

ACCEPT WITH CHANGES. No Critical or High after verification. Before step 1: fix #2 (runbook budget) and #3
(missing usage undercounts the spend guards); before steps 2-3: #1 (stop on empty final answer). #4 pins the
preflight against regression; #5-#9 are Low and can ride the same commit.
