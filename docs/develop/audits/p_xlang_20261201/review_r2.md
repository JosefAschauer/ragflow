# Review r2 (final, cap 2): docs/develop/audits/p_xlang_20261201/ENUMERATION.md

## Impact checked (codegraph CLI; Serena not used)
- model_endpoint: callers = `checked` inside install_endpoint_check (canonical_answer.py:244) + tests (test_canonical_answer.py:253-278).
- install_endpoint_check: callers = load_answer_modules (:312) + tests; load_answer_modules: caller AnswerWorker.__init__ (:336).
- HTTPS_MODEL_TYPES: referenced only at canonical_answer.py:52,215. Query/index/vg/abstain/enrich workers call canonical_index._model_endpoint with their own scheme tuples (canonical_query.py:204, canonical_index.py:121,151,908-914, canonical_vg.py:101,493, canonical_abstain.py:85,402, canonical_enrich.py:249,1058) — untouched by U1b.
- Importers of canonical_answer outside tests: harness/w2a_step0.py (the step-0 harness drives the same AnswerWorker) — same scope.

## F1-F7 resolution
F1 RESOLVED (U1b + census + P6). F2 RESOLVED (P4 mandatory, P5 unconditional, gateway note) — one stale sentence (R2-1). F3 RESOLVED. F4 RESOLVED. F5 RESOLVED. F6 RESOLVED. F7 RESOLVED.

## New findings
(see final report)

Codex r2 raw: /tmp/claude-1000/-home-jo-rf-ragflow-go/4e951930-5913-479d-a536-792534ad1a83/scratchpad/codex_xlang_r2.out (verdict REVISE; agrees on U1b scope and stub feasibility).

### R2-1 UNIT U1 pins (P4). VERDICT: FAIL (Low-Medium, VERIFIED)
REASON: (a) The reply "<de text> === <en text>" parses to "<de text> \n <en text>". generator.py:1306 removes newlines, splits on "===", keeps pieces whose strip() is non-empty and does not strip them. So the exact expectation "<de text>\n<en text>" fails. (b) P4(c) and :3423 only bite if the turn reaches grounded Stage 2. With the stub's plain-text grounding reply only the grounding-failure path runs (memory reference_lab_stub_answer_turns.md, "Limits"), and on that path the answer request carries the original question anyway. So (c) passes without exercising :3423.
SCOPE: Reply "<de text>===<en text>", or assert after whitespace normalisation. For (c), either script a valid grounding reply by `contains` on the grounding prompt, or downgrade (c) to "answer request carries the original question" and leave :3423 to the U2 unit pin.

### R2-2 UNIT U1 pins (P4/P5 matcher). VERDICT: PASS with a precision note (VERIFIED)
REASON: Script mode matches the first reply whose `contains` occurs in the joined message text, system message included (chat_stub.py:121-131, :322-325; chat_model.py:724-725 inserts the system prompt). Name the phrase: "A streamlined multilingual translator" occurs only in cross_languages_sys_prompt.md. Do not use the user template's "**Output:**" or "**Input:**": both also occur in related_question.md and full_question_prompt.md. Later requests carry the question but not that phrase, so they fall to their own reply or the default. P5 must assert the original question in a grounding or faithfulness request, because the answer request carries the original in every case.

### R2-3 UNIT U3 probes. VERDICT: FAIL (Medium, VERIFIED; found by Codex)
REASON: The probe is a TCP connect only (l14_probes.sh header; egress_probe.py). A forwarder that accepts locally passes `--expect` even when its upstream TLS fails. ENUMERATION:263 promises a TLS handshake check, but item 6 has no step for it.
SCOPE: Add a gating per-host TLS handshake through the forwarder IP (SNI = host name, certificate verified, no request body). From the ingestor, also probe the new forwarder IPs on :443, not only the host names.

### R2-4 UNIT deploy. VERDICT: FAIL (Low-Medium, VERIFIED)
REASON: "Order, worktree and deploy" (:273-277) names the U1 binary and the U2 recreate but not U1b. canonical_answer.py is bind-mounted live, sits outside the manifest, and long-lived answer workers load it at start. U1b reaches the workers only by merge plus an api recreate, and the U1 binary must not go live before U1b, or psychology's first translated turn fails. If U2 is reverted alone, the api recreate is still needed for U1b.
SCOPE: Deploy step 2: U1b ships with the U1 binary in the same api recreate. Merge U1b only after the RUNNING-task preflight.

### R2-5 UNIT U1 text. VERDICT: FAIL (Low, VERIFIED)
REASON: :107-108 still says the worker "sends the translated question through the gateway frame", which contradicts :149-150 (the gateway carries vectors and filters only). :120-122 should add the fallback's last condition, that the expanded query differs from the primary one (dialog_service.py:1670). :193-197 can state as fact that delivery packing measures the real prompt, domain_context included, instead of "may already absorb it".
SCOPE: Prose only.

### U1b scope: CORRECT (VERIFIED)
Widening reaches only AnswerWorker model constructions (install_endpoint_check <- load_answer_modules <- AnswerWorker.__init__) and the step-0 harness that drives the same worker. It only admits more: the host:port allow list still applies, and vision_retrieval stays http-only (test_canonical_answer.py:613,650 still denies). "The four listed sites" is better phrased as "every answer-worker construction whose config carries model_type 'vision'". The four are the known resolution sites.

## Verdict: REVISE (round 2 of 2, cap reached)
Remaining risk if merged with these as recorded gaps:
- R2-1 and R2-2: a pin that passes without biting on :3423, or that fails on whitespace. Test-only and new in this plan.
- R2-3: U3 could go live with a forwarder whose upstream TLS is broken. Operational, new in this plan; no consumer today.
- R2-4: a deploy-order regression that breaks psychology turns if U1 ships before U1b. A regression risk introduced by this package.
- R2-5: prose.
Pre-existing, not regressions: the https denial for "vision" (fixed by U1b), the untranslated raw-history fallback, and the RC-139 diagnostic.
