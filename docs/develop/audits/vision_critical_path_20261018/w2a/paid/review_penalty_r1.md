# review_penalty_r1 — answer_penalty_design.md (RC-26) v1
Reviewer: codex gpt-6-astra (profile: default); every finding below re-verified in-model against the code.
Abbrev (under vision_sidecar/vendor/): DS=api/db/services/dialog_service.py, VP=api/db/services/vision_pipeline.py,
LS=api/db/services/llm_service.py, AG=rag/advanced_rag/agentic_rag_graph.py, AR=rag/advanced_rag/agentic_rag.py, CM=rag/llm/chat_model.py

## Impact checked
- codegraph callers: _llm_generation_config (VP:6052) <- DS.async_chat, DS.async_chat_solo, VP._async_multimodal_chat (:5790), 1 test.
  _multimodal_generation_config (VP:5247) <- DS.async_chat only, 1 test. resolve_llm_setting (LS:41) <- DS.async_ask,
  chat_api.recommendation, bot_api.related_questions_embedded, 2 tests. merge_generation_config <- chat_api.session_completion,
  openai_api.openai_chat_completions. pop_generation_config <- session_completion. Base._clean_conf (CM:359) <- Base async_chat*/with_tools
  (6) + subclass overrides. Serena: Go-only here (vendored Python not indexed by the LSP) - gap; dynamic dispatch read directly.
- Readers reached: grounding derives from the same gen_conf (DS:2594, DS:2835); agent components have their own gen_conf (agent/component/llm.py:72).
- Writers of penalties: dialog row (lab GUI sliders + presets), request-level fields (web chat resends dialog values), search defaults (LS:33-38, web llm-setting-defaults.ts:25-26), agent component params, Go openai_chat.go:577-581.

## Findings
F1 Medium VERIFIED design:37-39,57 - strip at DS:2020 also changes grounding. grounding_gen_conf = _bound_grounding_gen_conf({**multimodal_gen_conf, temperature 0}) at DS:2594/2835; multimodal_gen_conf derives from gen_conf. CV grounders drop penalties (cv_model.py:60-87) but a CHAT-typed VLM grounder (VP:5621 tier-2 chat_mdl; tier-1 by name VP:5592) is a ChatModel (tenant_llm_service.py:315-319) that forwards them via CM:77-98. Hard fact "grounding already sends no penalties" holds only for CV transport. Pin "grounding unchanged" contradicts the chosen strip point.
F2 Medium VERIFIED design:17,37 - strip at DS:2020 precedes citation_enabled (DS:2156): quote:false / no knowledge / passage_extraction_query text answers request no markers but would be stripped. Violates the design's own criterion; also the INFO log would claim "cited answers" on uncited turns.
F3 Medium VERIFIED design:41-42 - lab web DOES expose and send penalties: sliders web/src/components/llm-setting-items/next.tsx:99-106 (default showFields) and :225-249, used by chat settings pages/next-chats/chat/app-settings/chat-basic-settings.tsx:52-58 and search search-setting.tsx:253-258,443; chat sends them per request chat-completion-stream.ts:77-78 (fed from dialog llm_setting, use-send-chat-message.ts:125).
F4 Medium VERIFIED design step 4 - GUI presets write non-zero penalties: web/src/constants/knowledge.ts:82-104 Improvise 0.1/0.1, Precise 0.5/0.5 (= TCM values, with top_p 0.75), Balance 0.3/0.2; same in ragflow_p1 web/src/constants/knowledge.ts:84-98. Every preset choice yields a dialog that the strip overrides; design names only the help text.
F5 Low VERIFIED design:40 - "chat_api defaults carry no penalties" is true (chat_api.py:212 _DEFAULT_LLM_SETTING), but search defaults inject 0.7/0.4 (LS:33-38) and `*_enabled:false` selects the default instead of omitting (LS:47-52); web mirrors (next-search/llm-setting-defaults.ts:25-26). async_ask is insertion-only (ASK_SUMMARY has no [ID:n] request; insert_citations DS:4701) -> no strip by the marker mechanism; silent default substitution is pre-existing -> register.
F6 Low VERIFIED design scope - agent components are cited generation with penalties outside the design: agent/component/llm.py:87-90 (penalties if >0 and enabled), :364-365 citation_prompt when cite; agent_with_tools.py:310-311 and :366 citation_plus pass regenerates the whole answer with markers under the component gen_conf. Title "Cited answers never send..." overclaims; narrow the title or include them.
F7 Low VERIFIED design:16 - DS:3786 creates a stream iterator that is never consumed (overwritten at DS:3802 or abandoned when suppress_stream_for_verifier); not a live request. Pre-existing dead code.
F8 Low VERIFIED design:31 vs experiment - the experiment's own mechanism ("in long answers runs out of common words") is not marker-specific; evidence covers cited answers only. "Penalties hurt only calls whose generated text must repeat the marker tokens" is stronger than the evidence; scope rule OK as a choice, but word it as "measured on cited answers".
F9 Low SUSPECTED design:23 - "Production has the same code" conflicts with audit :297 (vendor chat_api.py offset vs prod); state as historical parity.
F10 Medium VERIFIED (reach: reasoning on + stream=False + LiteLLM-backed tool model) - rag_agent non-stream DS:5217/5219 with gen_conf = raw dialog.llm_setting (DS:4975). Base.async_chat_with_tools returns the terminal `rag` result as-is (CM:682-690), but LiteLLMBase.async_chat_with_tools (CM:2518-2606) has NO terminal short-circuit: the cited rag answer is appended to history and the outer model regenerates the final answer (markers parsed by rag_agent.decorate_answer) under the dialog penalties. Citing path missing from the design. Missing terminal handling itself is pre-existing -> register.
F2 remedy: grounded Stage-2 prompt requests [ID:N] unconditionally (rag/prompts/vision_grounded_answer.md:50-52 rules G/G2); text path requests them iff citation_enabled (DS:2156, also condensed fallbacks DS:2922/2956 via prompt4citation). Strip where final_gen_conf is settled and an answer call is made: text_answer_gen_conf when citation_enabled; multimodal answer config for the grounded Stage-2 branches (DS:2998/3014) but NOT the grounding_gen_conf source (or decide grounding explicitly and pin it). Log there, so a direct_final_answer turn neither strips nor logs; windows reuse the one config -> one log.
F7 confirmed: LLMBundle.async_chat_streamly_delta (LS:686) is an async generator (yield at ~:719), so DS:3786 issues no request unless iterated.

## Enumeration (step 1)
| call site | function | markers | gen_conf source | strip |
|---|---|---|---|---|
| DS:3802/3807/3809 stream, DS:3835/3840/3842 non-stream (text branch) | async_chat text answer | requested iff citation_enabled (DS:2156-2159); insert_citations DS:3313 repairs | text_answer_gen_conf = gen_conf DS:2020/2183 | yes iff citation_enabled |
| same lines, grounded Stage-2 (DS:2998/3014 final_gen_conf = multimodal_gen_conf) | async_chat Stage-2 | requested unconditionally (vision_grounded_answer.md:50-52) | _multimodal_generation_config(gen_conf) DS:2212 | yes |
| DS:3831 | async_chat window answers | requested (grounded prompt per window) | final_gen_conf | yes (same config, one log) |
| DS:2922/2956 condensed fallback prompts | async_chat fallback | prompt4citation appended | final_gen_conf = text_answer_gen_conf DS:2971 | yes iff citation_enabled |
| DS:3786 | async_chat text stream | - | gen_conf | n/a: iterator never consumed (F7) |
| DS:3833 / GEN:183 | merge_window_answers | preserves markers | no LLM call | n/a |
| DS:2594/2835 -> VP:5807/5809 | grounding via _async_multimodal_chat | locators, not [ID:n] | {**multimodal_gen_conf, temp 0} -> _llm_generation_config; CV client drops penalties, chat-typed VLM grounder forwards them | design decision (F1); currently would be stripped implicitly |
| DS:476-499 | async_chat_solo | none | _llm_generation_config DS:473 | no |
| DS:4722 | async_ask (search/ask; also embedded search via bot_api) | inserted after generation (insert_citations DS:4701); ASK_SUMMARY requests none | resolve_llm_setting DS:4719 (defaults 0.7/0.4 LS:33-38) | no by mechanism (F5 residual) |
| DS:5102/5104 stream | rag_agent outer router | none generated; terminal rag result streamed from inner graph | raw dialog.llm_setting DS:4975 | no |
| DS:5217/5219 non-stream | rag_agent outer | Base: terminal returns rag text as-is (no); LiteLLMBase: outer model relays cited answer (F10) | raw dialog.llm_setting | yes for the relay round (or fix terminal handling) |
| AG:797, AG:1660 (via AR:877 run_agentic_rag(self, messages)) | inner graph cited answer | requested | answer_conf default {"temperature":0.3} AG:811/870/1654; no dialog config | no (already penalty-free) |
| GEN:928..1620 | keyword/full_question/follow-up/rewrite/gen_json | none | fixed or empty confs | no |
| answer_faithfulness.py:164/248/300 | verify/repair/revise | repair/revise keep markers | fixed {"temperature":0.0,...} | no (already penalty-free) |
| chat_api.py:1585, bot_api.py:521 | recommendation / related_questions_embedded | none | resolve_llm_setting | no |
| conversation_service.py:302/312, chat_api session_completion, openai_api.py:291 merge, channels | wrappers -> async_chat / rag_agent | via callee | request overrides merged into dia.llm_setting before async_chat (_generation_params.py:42; llm_id branch chat_api:1679) | covered at callee |
| agent/component/llm.py:364-365, :381-407; agent_with_tools.py:310-311, :366 citation_plus | agent LLM / Agent | requested when cite | component LLMParam.gen_conf (llm.py:72-90) | outside design scope (F6) - narrow title or include |
| internal/service/openai_chat.go:577-581 | Go OpenAI-compatible endpoint | not traced | request fields | GAP: not traced whether it reaches a citing answer |

## Q answers
Q1 propagation yes (nothing in async_chat re-reads penalties from llm_setting; request overrides land before async_chat); placement no (F1, F2); other entry points separate (F10).
Q2 no: penalties act on generated tokens; insert_citations adds markers post hoc. Residual: experiment mechanism not marker-specific (F8).
Q3 missing cells: quote:false (dialog and request kwarg) / no knowledge / passage_extraction_query -> kept; condensed fallback with prompt4citation -> stripped; chat-typed vs CV grounder (explicit policy); request override then strip (session_completion, openai_api, llm_id branch); multi-window -> one log, direct-answer turn -> no log, next turn logs again; each penalty independently non-zero/zero; claim-anchor mode (structured_citation_attribution); rag_agent non-stream LiteLLM relay; async_ask keeps penalties; helper idempotent and non-mutating.
Q4 consistent: a disclosed policy override, not a swallowed failure; condition: log only where a cited answer call happens (F2 placement). The GUI-side disclosure (F3/F4) is what makes it non-hidden for the user who set the slider.
Q5 chat_api defaults none (true); search defaults 0.7/0.4 + enabled:false->default (F5); lab sliders + presets + per-request resend (F3/F4); agent params (F6); Go openai_chat.go (gap).

## Verdict: ACCEPT WITH CHANGES
