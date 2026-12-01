# Review r1: docs/develop/audits/p_xlang_20261201/ENUMERATION.md

Reviewer: codex gpt-6.2-sol (profile: default), findings verified and extended in-model.
Raw Codex output: /tmp/claude-1000/-home-jo-rf-ragflow-go/4e951930-5913-479d-a536-792534ad1a83/scratchpad/codex_xlang.out
Tree after Codex: clean (only the pre-existing untracked .codegraph/ .serena/ docs/develop/audits/p_xlang_20261201/).

## Impact checked
- forkRefusals (codegraph callers/impact): one caller forkTurn (chat_fork.go:163) <- ChatCompletions (chat_session.go:1290). Only chat-path site of the refusal: chat_fork.go:392-394.
- RefuseCrossLanguages (codegraph callers): forkanswer/laberror.go:86 (alias of route constant, read by refusalReasons :112) and route/answers.go:227 (read by :255; returned at route.go:631). forkLabError (chat_fork.go:280, only caller forkTurn :161/:168) maps route codes from ParserConfigs/FrameKBs only; neither returns cross_languages, so the alias deletion is safe.
- forkRoute callers: ChatCompletions only (+ forkmode_off_test). No other fork chat entry.
- Tests pinning the chat refusal: chat_fork_test.go:555, laberror_test.go:38. Route-side pins (route_test.go:487, adapter_test.go:165, search_fork_served_test.go:256, retrieval_fork_served_test.go:259, q1_deviations.json, gen_retrieval_goldens.py:1369) stay with the route refusal.
- Web: no fork-specific gating or string for cross_languages (web/src grep).
- Sidecar non-vendor: no cross_languages reference except the retrieval goldens harness.

## Findings (records below)

### F1 — UNIT U1 (and U3). VERDICT: FAIL (High; VERIFIED in code; the psychology row's bitmask SUSPECTED) [Codex found the U3 half; the U1 half is the in-model addition]
ADDENDUM: The lab stub row 1cf6ecad has model_type 9, chat plus image bit (memory reference_lab_stub_answer_turns.md:22). So the stub-bound dialog 966f337e's translation also takes the VISION branch, but over http, which admits every type. The stub pins pass and cannot detect the https denial. full_question (generator.py:1045) has the same pattern but is only reached from agent_with_tools.py:293 with chat_mdl set, so the answer path does not already exercise it. SideEffectDenied -> boundary terminal VERIFIED at canonical_answer.py:399-400. Widening HTTPS_MODEL_TYPES is a guard change, so the revision must enumerate every resolution that yields "vision" (resolve_model_config callers with LLMType.VISION: dialog_service.py:511-523, 1287-1299, generator.py:1047, 1292) before the edit.
REASON: "HTTPS_MODEL_TYPES already admits https for those types, so no sidecar change is needed" (ENUMERATION:54-55) is wrong for the canonical `vision` type. A provider-instance config resolved with LLMType.VISION carries model_type "vision". model_endpoint lets only "chat"/"image2text" use https, so an https vision model is denied with SideEffectDenied("model_endpoint").
EVIDENCE: canonical_answer.py:52,215-221; constants.py:96 (LLMType.VISION="vision"); tenant_model_service.py:595 and :666 (model_type = model_type_val); dialog_service.py:1283-1299 (answer model VISION when "chat" not in types); generator.py:1291 (translation takes VISION whenever "vision" is in types, even when "chat" is too). Codex offline check: chat/image2text admitted, vision -> SideEffectDenied model_endpoint for an allow-listed https://api.x.ai.
SCENARIOS: (a) The "Grok Vision" dialog ab668b12 on grok-2-vision (model_type 8 = VISION only) is denied after U3 even though the TLS probes pass. (b) The psychology dialog (qwen3-vl-235b over openrouter): if its bitmask carries VISION, the answer uses CHAT but cross_languages resolves VISION, so the first translated turn ends in FailBoundary. This is independent of U3. Lab bitmask not checked (a lab SELECT settles it).
SCOPE: vision_sidecar/canonical_answer.py HTTPS_MODEL_TYPES (add "vision", the canonical alias of image2text, model_utils.py _LEGACY_MODEL_TYPE_ALIASES) plus a cell in test_canonical_answer.py EndpointCheckTests. Add a pin cell for cross_languages on a vision-typed dialog model. Move the "no sidecar change" claim.

### F2 — UNIT U1 pins. VERDICT: FAIL (Medium, VERIFIED)
REASON: P4 expects "retrieval" in the stub transcript, but the stub records model requests only (chat_stub.py transcripts). Nothing in P4 proves that retrieval used the translated string. P6 names the wrong boundary: the gateway carries Qdrant requests (vectors and filters, gateway.go serveQdrant/shapes.go), never the question text. P5's condition is already settled: script mode picks a reply by `contains` on the request text, so the translate prompt can be matched (chat_stub.py "Scripted replies").
EVIDENCE: vision_sidecar/harness/chat_stub.py:34-60; generator.py:1302-1304 (=== split, \n join); dialog_service.py:2422,2549,2737,3931 (grounding and faithfulness prompts render question_text, the translated string, so a stub transcript CAN show it when the dialog goes through those stages).
SCOPE: Make P6 mandatory: two languages, a reply with `===`, and an assertion that the newline-joined translation reaches a later model request that renders question_text (grounding or faithfulness), or a sidecar unit test at the retriever call. Make P5 unconditional through `contains`. Name the answer path the throwaway dialog takes.

### F3 — UNIT U1 reachable list. VERDICT: FAIL (Low-Medium, VERIFIED)
REASON: One reachable branch is missing: the no-hit raw-history fallback (dialog_service.py:1664-1669) retrieves with the UNTRANSLATED " ".join(raw_questions) when cross_languages is on, refine_multiturn is on and there is more than one user question. The doc lists only the :1168/:1916 retry. The failure contract is also misstated. SideEffectDenied comes back as a "boundary" terminal, so the client gets FailBoundary ("lab failure boundary") after the question was already written to history (chat_fork.go:227). The model_endpoint code appears only in the Warn log (chat_fork_stream.go:216-219). The doc's "ends the turn by name" is not what the client sees.
SCOPE: ENUMERATION "Vendored behaviour" list and the generator.py:1302-1304 bullet. A pin is optional (fork behaviour).

### F4 — UNIT U2. VERDICT: REVISE (Medium, VERIFIED)
REASON: The fix (budget render takes `pre_translation_question or question_text`) is correct and sufficient to align the question. But in the current tree, evidence_token_budget is only logged: it is assigned at :2695 and :2933 and read only in the log at :2852-2861. Stage-2 packing (_render_grounded/_window_cost at :3420-3450) already measures the real delivery prompt, including domain_context. RC-139's effect is therefore a wrong logged number, not wrong packing. The deploy gate "U1 must not deploy without U2" is unjustified. For the domain_context note (:140-142), "may already absorb it" is confirmed: delivery measures its own prompt.
SCOPE: Restate U2's job and the gate's reason, and add the RC-139 lab line "budget only logged in this tree". Whether U2 rides with U1 is the lead's call. domain_context: the doc's out-of-scope note stands. The budget-site comment (dialog_service.py:2915-2919) renders "with empty evidence/domain" on purpose to measure the evidence-independent base, the value is only logged, and delivery measures its real prompt.

### F5 — UNIT U1 docs. VERDICT: FAIL (Low, VERIFIED)
REASON: go_lab_rebase_prompt.md:3124 is the retrieval adapter's forwarded-refusal list (the route still refuses), not W0 §6. Editing it would misdocument dataset search. Only :2651 changes. :3128 ("runs no ... cross-language rewrite") also describes the retrieval branch and stays.
SCOPE: ENUMERATION U1 item 4.

### F6 — UNIT U3 probes and failure state. VERDICT: FAIL (Medium, VERIFIED)
REASON: "same script" cannot work. l14_probes.sh hardcodes the expect list (model-egress:18080, jina-reranker-m0:8000, openrouter.ai:443) and a fixed block list (:28-36), so a rerun passes with all three forwarders missing. The failure state covers only "non-admitted destination reachable". It has no trigger for an admitted host failing DNS or TLS, and the rollback does not revert the conf endpoints.
SCOPE: Edit the probe script to expect api.x.ai:443, router.huggingface.co:443 and dashscope-intl.aliyuncs.com:443, to block the three hosts on :80 and the new forwarder IPs on other ports, to keep the declared sshd exception, and to add an ingestor-side check that the three hosts are blocked. The failure state must cover positive-probe failure, and the rollback must also restore the conf allow list and the api network attachments.

### F7 — UNIT U3 places and reach. VERDICT: REVISE (Low, VERIFIED)
REASON: (a) The places list omits the egress network definitions (internal /29 with IPAM plus an uplink, compose.go-egress.yml:44-57 pattern) and the api's top-level external network declarations (compose.go-app.yml:45-63 pattern). (b) extra_hosts applies to the whole api container, and to admin through the shared namespace, not only the answer workers. With keys in the lab rows, upstream Go paths (KB-less chat, the OpenAI route, related questions) can call these paid hosts directly. The Q2/Q3 prose records this for OpenRouter (go_lab_rebase_prompt.md:671-674); the amendment and Q1 must state it for the new hosts. (c) The comment the doc cites is at compose.go-egress.yml:41-42, not :79-81.
EVIDENCE: compose.go-app.yml:76-84; go_lab_rebase_prompt.md:666-674.
Per-host /29: sound. It keeps "each internal network holds one forwarder", and forwarders on one network could reach each other. The compose files use only .0/.8/.16 /29s, and docker network inspect at run time is still required.
SCOPE: ENUMERATION U3 "Places", the L14 amendment text and Q1 wording.

### Q3 judgement
U1 does not depend on U3: correct. The stub-bound pins use chat-stub:18090, which is already allowed, and no census cross_languages dialog uses the three hosts. F1(b) is an HTTPS_MODEL_TYPES issue, not an egress one. The route refusal stays: correct. The chat path never reaches route.go:630-631, because the answer worker calls the vendored retriever directly (dialog_service.py:1636ff), and the route's pins and goldens stay valid.

### Unit shapes
U1/U2/U3 each have job, input, output and failure state. U3's failure state is incomplete (F6). U2's gate is mis-justified (F4). The pin table misses the vision-typed model cell (F1) and the translated-retrieval observable (F2).

## Overall verdict: REVISE
