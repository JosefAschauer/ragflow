# W2a paid implementation review r2 (diff 17f77def8..bf4a2c011)

Reviewer: codex gpt-6.1-sol (profile: default), exit 0, read-only (`git status` afterwards: only untracked
`.codegraph/`, `.serena/` and this file). Tier: regular. Round 2 of max 2 (final). Every finding below re-verified
by the reviewing agent at file:line; the reviewing agent also read the fork stream path independently.

## Impact checked

CodeGraph CLI (worktree index) callers/callees/impact; Serena rejects the Python path (ignored), dynamic recorder
installation traced by reading source.

| Symbol | Callers / readers found |
|---|---|
| `paid_stop` (w2a_step0.py:788) | `turn_loop` (:816, paid only); tests `test_paid_stop_reasons` (:1198), `test_paid_mode_stops_after_an_empty_or_error_body_response` (:1266) |
| `final_payload` (:1004) | `paid_stop`, `evaluate_paid` (:1088), `evaluate_turn` (:1013, stub) |
| `response_entry` (:573) | `record_response` (:671), installed on `Completions.create` / `AsyncCompletions.create` by `install_recorders` |
| `record_response` error branch (:673-677) | `create`, `create_async` exception paths |
| `usage_missing` readers | `paid_stop` (:800-802), `evaluate_paid` (:1105-1106); step-1 gate gets it via `run_failures + turn_failures` (:1483) |
| `evaluate_paid` | `report` (:1363); evaluation tests |
| `record_line` (:161) | `worker_main.emit` (:864); `test_worker_records_are_redacted_after_serialization` (:839) |
| `Redactor.text` | `record_line`, `run_one` error branch (:922-923), `copy_redacted` (:1231), `report` |
| `run` budget guard (:1248) | `main`; `RunOrderTests` (AST) |
| Fork stream path | `canonical_answer.run_turn` (:482-525) streams `dialog_service.async_chat`; non-stream calls `rag_agent(stream=False)` (:528) |

## Findings

| # | Severity | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| 1 | Low (regression, this round) | vision_sidecar/harness/w2a_step0.py:161-164 with :131 | Redacting the serialized line loses one case the per-value redactor caught: a non-whitespace control char inside a `Bearer` token becomes `\u00XX` in JSON, and the bearer pattern stops at the backslash, so the token tail after it survives (`"Bearer \x01TOKEN"` per-value -> `Bearer [REDACTED]`; now `Bearer [REDACTED]\u0001TOKEN`, or with the char right after the space the whole token survives). An `sk-or-` key is still caught by its own pattern. Reachability in real evidence: SUSPECTED (needs a control char inside a bearer string). | Per-value redact the record first (as before), then redact the serialized line too (covers `default=str`); or serialize -> `json.loads` -> per-value -> serialize. | VERIFIED (mechanism) |
| 2 | Low (incomplete fix of r1 #3) | w2a_step0.py:597 | `usage_missing` tests only `total_tokens`; r1 #3 asked for all three usage ints. A reply with `total_tokens` but no prompt/completion counts passes silently and under-reports C-measurements. The token budget (which sums `total_tokens`, :813) stays correct. | `usage_missing = any(k not in entry["usage"] for k in ("prompt_tokens","completion_tokens","total_tokens"))`; pin one partial-usage cell. | VERIFIED |
| 3 | Low (pin gap) | vision_sidecar/test_w2a_step0.py (no `format_exc` / `stub_port` reference) | r1 #8 (redact the traceback before the `[-6000:]` cut, w2a_step0.py:922-923) has no pin: Codex reverted it in memory and the redaction/order/stop tests stayed green. `RunOrderTests.test_the_paid_config` (:1326 ff.) pins `stub_url` but not `stub_port: None if paid` (:1292). Runtime code is correct today; `stub_port` is only read under `if not paid` (:899), so its regression would be harmless. | Pin `run_one`'s error branch on source (AST, as for `record_line`) or with a raising fake turn whose message carries `sk-or-` near the 6000-char boundary. | VERIFIED |
| 4 | Low (pre-existing design gap, made visible by #3's rationale) | w2a_step0.py:582-583, :1127-1128 | A streaming SDK result returns before `usage` is read, so it counts 0 tokens and is only a finding (not failure, not stop), although §2.9 b now lists "a response without usage (it would count as 0 tokens)" as a stop. Step 0 saw no streaming result and the step-1 gate fails one (ids != responses), so steps 2-3 are the only exposure. | Either set `usage_missing=True` for stream entries (stop + failure) or state the exception in §2.9 b. | VERIFIED (code); reachability SUSPECTED |
| 5 | Low (evidence only, this round) | w2a_step0.py:922-923 then :164 | The traceback and error text are now redacted twice (in `run_one`, then in `record_line`); `Bearer [REDACTED]` re-matches the bearer pattern, so the worker's `redactions` count (:937) double-counts bearer hits from a traceback. No leak; the count is only reported (:1487). The driver's re-redaction of records already inflated the driver count the same way (pre-existing). | Note in the summary that counts are hits, not distinct keys; or make the bearer pattern skip `[REDACTED]`. | VERIFIED |

## Round-1 disposition

| R1 # | Fixed? | Pinned? |
|---|---|---|
| 1 empty final answer stops | Yes (:803-806, same predicate as `evaluate_paid` :1152-1154, only on ok turns) | Yes (`test_paid_stop_reasons`; removing the check fails it) |
| 2 steps 2-3 budget in runbook | Yes (compose header :14-17, design §2.10) | Docs only |
| 3 usage missing -> failure + stop | Yes for absent `total_tokens` | Yes (recorder test with a real SDK reply, stop + evaluate pins); partial usage -> finding 2 |
| 4 run() order / paid config pins | Yes | Order and budget pins bite; `stub_port` unpinned (finding 3) |
| 5 budget <= 0 refused | Yes (:1248, before DB, probes, Popen) | Yes (AST) |
| 6 SDK error not also empty/usage-less | Yes (:675-677) | Yes (real SDK exception asserts the three flags) |
| 7 gate cells | Yes (F1, S1, zero tokens, id None; consistent records; two-reason cells documented) | Yes |
| 8 traceback redacted before cut | Yes | No (finding 3) |
| 9 redaction after serialization | Yes (`default=str` covered) | Yes; control-char regression (finding 1) |

## Verified clean

- **No wrong stop on a legitimate empty final field (check 2).** `run_turn`'s stream path iterates `async_chat`
  (canonical_answer.py:519-523) and rewrites only the final event's answer via `_extract_visible_answer`. The
  `async_chat` grounded stream ends with `decorate_answer(thought + full_answer, streaming_final=True)` carrying the
  full text (vendor dialog_service.py:3666-3675); thinking markers and deltas carry `final: False` and are excluded by
  `final_payload` (:1008-1010). The only `final["answer"] = ""` in the fork (:5064) is streaming `rag_agent`, which
  `run_turn` never streams (non-stream uses `rag_agent(stream=False)`, whose result carries the answer). The route's
  terminal `data: true` SSE frame is outside `run_turn`'s `emit`. Cases that do give an empty final (think-only reply;
  `full_answer` empty -> no final event at :3671; solo path without KBs, :476-483, no final event) are already
  failures in `evaluate_paid`, so stopping there is the intended behaviour.
- `paid_stop` checks boundary and not-ok first (:791-794), so the new checks only see ok turns; stub mode never
  calls it (`turn_loop` :833). Stub behaviour unchanged.
- `usage_missing` produces no false positive for streaming entries (key absent), LLMBundle records (separate list),
  recorder-fallback entries (no key) or SDK errors (forced False).
- **record_line JSON (check 3):** neither pattern can consume `"` or `\` (:131-132), so a replacement never breaks
  JSON; Codex ran 10,000 synthetic serializations with zero parse failures. Coverage loss limited to finding 1.
- `--token-budget` guard precedes `turns_of`, DB, probes and every `Popen`.

## Tests touched

`vision_sidecar/test_w2a_step0.py`: new `test_worker_records_are_redacted_after_serialization`, `RunOrderTests`,
extended `PaidRecorderTests`, `Step1GateTests` cells, `PaidStopTests`. Main agent's run: 132 passed, 15 skipped.
Codex ran 86 green in its read-only sandbox (file-writing report tests not run; one SDK shape test stalled there, as
in r1 — sandbox, not reproduced).

## Remaining risk

- Finding 1 (bearer + control char escapes redaction in raw `paid_records.txt`): **regression from this round**, Low,
  not observed in real evidence; `sk-or-` keys still caught.
- Finding 5 (redaction count double-counts): **regression from this round**, evidence only.
- Finding 2 (partial usage): **pre-existing, incompletely fixed** in this round; budget unaffected.
- Finding 3 (traceback-before-cut and `stub_port` unpinned): **pin gap from this round's fixes**; code correct.
- Finding 4 (streaming result unmetered, finding only): **pre-existing** design choice; step-1 gate catches it for step 1.

## Verdict

ACCEPT WITH CHANGES. No Critical/High/Medium. Nothing blocks step 1. Before steps 2-3, cheap to fold in: restore
per-value redaction alongside the serialized pass (#1) and decide #4 (stop on a streaming result or document it).
#2, #3, #5 can go to the next commit or be recorded as gaps.
