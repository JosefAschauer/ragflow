# Stage-2 answer degeneration audit (read-only, 2026-10-22)

**Brief correction first:** the recorded responses do NOT carry the requested cap for the answer call. `cap` is
written only when a call ends in CancelledError (vision_sidecar/harness/w2a_step0.py:700-706); none of the 17 A1
entries has it. The A1 request settings below are derived from code + the dialog row, not from recorded kwargs.

Evidence root: docs/develop/audits/vision_critical_path_20261018/w2a/paid/ (abbrev. P/)

## 0. Raw A1 (answer call) table, all 17 turns (from */paid_responses.txt, row A1)

All 17: site `_async_chat`, client `OpenAI_APIChat`, `stream: false`, model `qwen/qwen3-vl-235b-a22b-instruct`.
`cap` absent in every A1 entry: harness records `cap` only for CancelledError (w2a_step0.py:700-706), so the
recorded data cannot answer "what cap was requested" - derived from code below.

| run | turn | prompt_tok | compl_tok | finish | ms | A1 content chars | final answer chars | DEGEN |
|---|---|---|---|---|---|---|---|---|
| step1_run3 | sinusitis_a | 37152 | 1911 | n/a | 71782 | n/a | 6629 | no |
| step23 | sinusitis_b | 17089 | 1461 | n/a | 38868 | n/a | 5887 | no |
| step23 | lung_qi_herbs | 22924 | 1338 | n/a | 53855 | n/a | 5320 | no |
| step23 | herpes_table | 49106 | 1819 | n/a | 63265 | n/a | 7105 | no |
| step23 | stomach_meridian_chart | 13271 | 991 | n/a | 32943 | n/a | 3981 | no |
| step23 | insomnia_acupoints | 25713 | 2913 | n/a | 112823 | n/a | 15542 | YES |
| step23 | governor_vessel | 33734 | 1308 | n/a | 36602 | n/a | 4993 | no |
| step23 | citri_semen | 42747 | 1301 | n/a | 31308 | n/a | 4806 | no |
| step23c | qi_blood_stagnation | 31957 | 448 | stop | 20878 | 2398 | 1874 | no |
| step23c | nieren_meridian_de | 9988 | 634 | stop | 19250 | 1756 | 1861 | no |
| step23c | low_back_followup | 10127 | 790 | stop | 27231 | 2696 | 2734 | no |
| step23c | sinusitis_a#non_stream | 20840 | 2281 | stop | 94316 | 14281 | 14444 | YES |
| step23c | low_back_followup#non_stream | 10550 | 896 | stop | 132571 | 3251 | 3224 | no |
| rc25_control | herpes_table | 19711 | 1997 | stop | 37156 | 6874 | 7269 | no |
| rc25_control | insomnia_acupoints | 18391 | 1233 | stop | 37485 | 4884 | 5086 | no |
| rc25_control | governor_vessel | 14834 | 5843 | stop | 112948 | 28303 | 28575 | YES |
| rc25_control | qi_blood_stagnation | 25638 | 594 | stop | 21720 | 3142 | 2534 | no |

(step1, step1_run2, step23b, rc25_control_try1 have no A1: grounding-only / stopped before Stage 2.)

Paths below: V = vision_sidecar/vendor/; DS = V/api/db/services/dialog_service.py; VP = V/api/db/services/vision_pipeline.py;
CM = V/rag/llm/chat_model.py; CV = V/rag/llm/cv_model.py; LS = V/api/db/services/llm_service.py.

## 1. What the answer call (A1) sends

Trace (all VERIFIED by reading the code at the current vendor tree):
1. DS:2020 `gen_conf = _llm_generation_config(dialog.llm_setting)`; VP:6052-6064 drops keys starting `vision_`, keys
   ending `enabled`, and None values. Nothing else is filtered here (model_type, rerank_blend_alpha etc. survive).
2. DS:2021-2026 `output_reserve` = gen_conf max_tokens / max_completion_tokens, else model_config
   max_completion_tokens, else 0 + log "answer prompt budget: no generation max_tokens; reserving 0 output tokens".
   That line is in every lab turn's worker_stderr.log (all 17) and in 97/97 production occurrences of the same
   log message (ragflow_server.log.1 + .log, 2026-09-03..10-21). => no cap in the dialog setting, lab and prod.
3. DS:2212 `multimodal_gen_conf = _multimodal_generation_config(gen_conf)` (VP:5247: deepcopy + setdefault
   temperature 0.0).
4. Grounded Stage-2 branch DS:3003-3014 sets (extraction branch DS:2998 likewise) `final_gen_conf = multimodal_gen_conf`; DS:3066
   `final_answer_mdl = _resolve_answer_model(chat_mdl)` (VP:5650 returns chat_mdl). Prompt = VISION_GROUNDED_ANSWER_PROMPT
   rendered per window (DS:3078-3086, DS:3118-3151, partition_evidence_windows GEN:146). History = one user message
   "Answer the user request using only the grounded visual evidence." (DS:3059-3064).
5. DS:3217-3218: clamp `max_tokens` only `if "max_tokens" in final_gen_conf` -> not present -> no cap added.
6. Non-stream because faithfulness is on (suppress_stream_for_verifier DS:3795-3800); single window ->
   DS:3835 `final_answer_mdl.async_chat(final_answer_prompt, final_answer_history, final_gen_conf)` (matches the
   recorded stack `dialog_service.py:3835 async_chat` in rc25_control/paid_chat_calls.txt; :3699 in step23c = same
   line before RC-25 code moved it). One A1 per turn in all 17 -> one window in all 17.
7. LS:583-602 LLMBundle.async_chat passes gen_conf unchanged, no extra kwargs from DS.
8. CM:950-963 Base.async_chat -> `self._clean_conf(gen_conf)`; OpenAI_APIChat._clean_conf CM:1275-1291: reads cap
   from max_tokens / max_completion_tokens (none), calls Base._clean_conf CM:359-364 (deletes max_tokens, keeps only
   ALLOWED_GEN_CONF_KEYS CM:77-98), re-adds max_tokens only if cap>0 (it is not).
   ALLOWED keys: temperature, max_completion_tokens, top_p, stream, stream_options, stop, n, presence_penalty,
   frequency_penalty, functions, function_call, logit_bias, user, response_format, seed, tools, tool_choice,
   logprobs, top_logprobs, extra_headers.
   DROPPED for this dialog: model_type, rerank_blend_alpha, answer_faithfulness_check,
   structured_citation_attribution, conversation_memory_context_size. DROPPED by construction (cannot be set from
   llm_setting at all): extra_body, repetition_penalty, top_k, min_p, provider (OpenRouter routing), max_tokens
   (re-added only as the cap).
9. CM:932-939 `_apply_model_family_policies(backend="base")`: "qwen3" in model name -> CM:262-281 adds
   `extra_body={"chat_template_kwargs": {"enable_thinking": False}}` to kwargs. Then
   `async_client.chat.completions.create(model=..., messages=history, **gen_conf, **kwargs)`.
10. Client: CM:316-322 AsyncOpenAI(base_url = instance api_base, timeout LLM_TIMEOUT_SECONDS default 600,
    SDK max_retries 0); adapter retries max_retries (default 5).

Values (dialog 7e44d1a3 llm_setting, docker/config_go/tcm-models.staged.json:120-145; lab row byte-identical to
production per w1/w1_evidence.md "A2 dialog parity"): temperature 0, top_p 0.75, presence_penalty 0.5,
frequency_penalty 0.5, no max_tokens / max_completion_tokens.

=> A1 request body = {model: "qwen/qwen3-vl-235b-a22b-instruct", messages: [system (rendered grounded prompt),
user (fixed line)], temperature: 0, top_p: 0.75, presence_penalty: 0.5, frequency_penalty: 0.5,
extra_body: {chat_template_kwargs: {enable_thinking: false}}}. NO completion cap, NO repetition_penalty, NO
provider routing, NO seed. VERIFIED from code + dialog row snapshot; the request kwargs themselves were not
recorded (harness records `cap` only on CancelledError, w2a_step0.py:700-706, so the "recorded cap field" is empty for
every A1). Provider-side default output limit applies (unknown; the longest A1 was 5,843 tokens, finish_reason stop).

Contrast check (script /tmp/claude-1000/-home-jo-rf-ragflow-go/9d12d45a-8797-47d0-a20e-ccf2f09c11e5/scratchpad/scripts/gfw.py):
grounding replies with content: step23c 113 (8 finish_reason "length" at 4,096 tokens), rc25_control 183, step23b 23,
rc25_control_try1 40 (all "stop"). The 8 capped step23c replies (qi_blood_stagnation 6, sinusitis_a 2) are long
transcriptions; where their function-word share falls late it is index-page text ("ear pain, 112, 117-119 ...
headache, 175"), on topic; the inspected tails show no off-topic drift and no broken markup. So same model, same
OpenRouter key and endpoint, same temperature 0 / top_p 0.75, outputs up to 4,096 tokens WITHOUT penalties stayed
coherent, while 3 of 17 penalised A1 replies drifted after ~500-1,000 tokens. VERIFIED for the inspected tails
(not every capped reply read in full); tasks differ (image transcription vs synthesis).

Contrast, grounding (G1, client OpenAI_APICV): GptV4.async_chat CV:524 -> CV:291-308 -> `_cv_chat_create_kwargs`
CV:60-87 forwards ONLY temperature, top_p, stop, the cap (as max_tokens) and timeout. Grounding sends no
penalties (see the contrast check above). A1 is the only call that carries
presence/frequency penalties.

prompt_tokens per A1: see table §0 (9,988 .. 49,106).

## 2. What separates the 3 degenerate turns from the 14 healthy ones

| factor | degenerate (3) | healthy (14) | separates? |
|---|---|---|---|
| prompt_tokens | 14,834 / 20,840 / 25,713 | 9,988 .. 49,106 (herpes_table step23 49,106, citri 42,747, sinusitis_a run3 37,152 all healthy) | no |
| Stage-2 windows | 1 | 1 (one A1 per turn) | no |
| A1 transport | non-stream (`stream: false`), site DS async_chat single-window line | same for all 17 (the "#non_stream" label is the request mode; A1 is non-stream either way) | no |
| answer function / client | `_async_chat`, OpenAI_APIChat | same | no |
| answer mode / evidence chars (worker_stderr "Using grounded multimodal final answer") | qa / 80,438 (insomnia step23), qa / 57,582 (sinusitis step23c), qa / 43,554 (governor rc25) | qa 22k..143k, one catalog (nieren) | no |
| gen_conf | identical (§1) | identical | no |
| run / date | step23 (10-21 09:28), step23c (10-21 16:37), rc25 (10-22 07:57) | same runs | no |
| case | insomnia, sinusitis_a, governor | the SAME cases are healthy in other runs: governor step23 (1,308 tok), insomnia rc25 (1,233 tok), sinusitis_a step1_run3 (1,911 tok) | no: not case-determined at temperature 0 |
| response model field | "qwen/qwen3-vl-235b-a22b-instruct" | same | no |
| provider | NOT RECORDED (harness keeps id, model, usage, finish_reason, content; OpenRouter's `provider` lives in `model_extra`, read only for `error`, w2a_step0.py:611-613) | not recorded | unknown |
| throughput (completion tok / s) | 52, 26, 24 | 7..54 (low_back#non_stream 896 tok in 132 s) | no; wide spread suggests varied routing (SUSPECTED) |
| completion tokens | 5,843 / 2,913 / 2,281 | 448 .. 1,997 | yes, but a consequence (the tail is the extra length) |

Shape of the degeneration (VERIFIED from content; script
/tmp/claude-1000/-home-jo-rf-ragflow-go/9d12d45a-8797-47d0-a20e-ccf2f09c11e5/scratchpad/scripts/fw.py, function-word
share / [ID:n] count per 1,000-char window):
- governor_vessel rc25: 0.34/7 0.15/12 0.18/2 0.07/0 then 0.00-0.06 with 0 citations to 28k chars. Last [ID:n] at
  char 2,139. Ends in Chinese statistics terms, "Stan PyMC ArviZ TensorBoard ..." and "*(Final Absolute Terminal End
  Note - No Further Content ...)*".
- sinusitis_a#non_stream step23c: 0.23/3 0.19/3 0.16/3 0.11/0 0.08/0 then ~0. Last [ID:n] at char 2,187. Ends in
  messaging apps and GNSS acronyms.
- insomnia step23 (persisted answer): 0.29/1 0.26/12 0.28/12 0.14/1 0.03/1 then ~0. Function words vanish
  ("Center plantar surface midline foot Indicated specifically for insomnia according foot acupuncture ..."),
  citation markup breaks apart ("[ID:9] , ID :14 ] , ID :18 ] , ID :20 ] , ID :42 ]"), then an open-ended
  association chain (essential oils, trees ...) and finally "projected projections" x ~25.
- Healthy answers keep function-word share >= ~0.1 in prose windows (tables and German are lower) and keep citing to
  the end.
The progressive loss of the most frequent tokens (articles, prepositions, "[", "ID") while rare tokens keep coming
is what cumulative OpenAI-style presence + frequency penalties do over a long output: each reuse of a token lowers
its logit by 0.5 x count (+0.5 once). Citation markers and function words are the most reused tokens in these
answers. This is CONSISTENT with the penalties being the driver (SUSPECTED mechanism, not proven). Under a strict additive
OpenAI-style penalty, a token like "the" used ~100 times in a 1,500-token answer carries about -50 logit, so every
healthy 1,000-2,000-token answer should have collapsed too. That 14 stayed fluent means whatever served them did not
apply 0.5/0.5 cumulatively in that way. Better reading: the penalties are a sufficient trigger only on a reply path
that applies them strictly (or differently scaled), and per-reply provider routing is the gate (OpenRouter routes
the same model id to different providers; no routing is sent). The closing "projected projections" loop (25-fold
repeat) fits a provider whose penalty handling differs from the others too. Both parts SUSPECTED. The single
discriminating follow-up is CP6: the provider of the 3 degenerate `gen-...` ids vs the 14 healthy ones (a
credentialed, non-LLM OpenRouter lookup, for the operator).

## 3. Production

Same code path and settings:
- Dialog: lab row byte-identical to production (w1_evidence.md A2, 2026-10-19). Same model instance row copied
  with ids (same api_base / provider factory OpenAI-API-Compatible). VERIFIED (by that record).
- No cap in production: "answer prompt budget: no generation max_tokens; reserving 0 output tokens" 97 of 97
  "answer prompt budget" lines (logs 2026-09-03..10-21). VERIFIED.
- Production web client (ragflow_p1 web/src/services/chat-completion-stream.ts:41-85, called from
  pages/next-chats/hooks/use-send-chat-message.ts:125 with `currentDialog.llm_setting`) sends temperature, top_p,
  frequency_penalty, presence_penalty, max_tokens from the dialog's own llm_setting; chat_api.py:1618
  pop_generation_config + :1687 merge_generation_config merge them back into the same values. So the web UI sends the
  same 0 / 0.75 / 0.5 / 0.5, no max_tokens. VERIFIED for the current HEAD; not checked for the July-September
  frontend builds. NOTE (separate finding): a request carrying `llm_id` REPLACES dia.llm_setting with only the
  request's generation keys (vendor chat_api.py:1675-1679; production ragflow_p1 chat_api.py:1680-1684 - the line offset itself means the vendored chat_api.py is not byte-equal to production HEAD, not checked further), dropping every vision_* setting.
- Answer-path code differences between the Sept production build (c1820fc3fd, 2026-09-23) and HEAD/vendor for
  OpenAI_APIChat: ALLOWED_GEN_CONF_KEYS identical; OpenAI_APIChat._clean_conf identical (9387e7a93, 2026-08-19,
  already in); Base._async_chat identical except the fork's empty-choices error (2026-10-20). One request change:
  upstream 76edf7f3e (2026-08-31, #17592) moved the Qwen3 switch from `extra_body={"enable_thinking": false}` to
  `extra_body={"chat_template_kwargs": {"enable_thinking": false}}`. It reached production only with the v0.27.2
  merge 8226e37e9 (2026-09-26); first production build containing it: d0cfeec380 (deployed 2026-10-08). All 11
  stored production answers (2026-07-03..09-20) predate it; every lab turn has it. VERIFIED (git merge-base). Its
  effect on an OpenRouter instruct model is SUSPECTED to be none (non-thinking model), unverified.
- Other changes in the window: vision_grounded_answer.md +3 lines (f3f9f399c 2026-09-26, inv-162 section note);
  grounding/RC-25 and prompt composition changes (dialog_service.py +403/-?, generator.py +377 since c1820fc3fd).
  Not individually tied to the answer sampling.
- Production prompts are smaller: same-case production A1 totals (prompt+completion) sinusitis_a 7,997,
  sinusitis_b 20,150, lung_qi_herbs 13,727 (log 09-03 14:28, 09-04 15:47, 09-20 12:53) vs lab prompt_tokens
  20,840-37,152 / 17,089 / 22,924. Production evidence chars 13,134 / 54,383 / 32,174 (catalog) vs lab
  57,582-118,251 / 51,438 / 70,713 (qa). Over all 88 production Stage-2 answers in the log: A1 total tokens p50
  12,953, p90 25,239, max 35,544; 20/88 >= 20k.
- Production log evidence for length/degeneration (counts only): 87 Stage-2 answers with a matching A1 line;
  A1 latency p50 20.5 s, p90 46.6 s; 6 >= 60 s; 2 >= 90 s (one 1,811 s / 23,309 tokens on 2026-09-08 - ambiguous,
  likely a stall or another call; one 110 s / 3,315 tokens - not a long answer). 6 faithfulness REJECT lines
  2026-09-18..26, none about incoherent text. No completion-token or finish_reason logging exists in production, so
  degeneration cannot be counted from logs; latency is a weak proxy (lab low_back#non_stream took 132 s for 896
  tokens). Production's stored answers for the 11 cases: 2,465-5,770 chars, no tail (rc25_control_results.md).
- Conclusion for production: same settings (penalties, no cap), same endpoint and model id, older thinking switch,
  smaller prompts. Absence of degeneration in 11 stored answers is weak evidence at a 3/17 lab rate
  (P(0 of 11 | p=3/17) = 0.12).

## 4. Degeneration triggers the code could control

| trigger | what the code does now | evidence | status |
|---|---|---|---|
| presence_penalty 0.5 + frequency_penalty 0.5 on A1 | sent on every A1 (dialog llm_setting -> _llm_generation_config -> ALLOWED_GEN_CONF_KEYS) | §1; the degenerate tails lose the most-reused tokens first (function words, "[", "ID") and citations stop | SENT: VERIFIED. Driver of the degeneration: SUSPECTED (strongly consistent shape) |
| grounding gets no penalties | CV path forwards only temperature/top_p/stop/cap | CV:60-87; 359 grounding replies with content (step23c, step23b, rc25, rc25_try1), incl. 8 at the 4,096 cap, no drift in the inspected tails | VERIFIED (the contrast); causal reading SUSPECTED |
| completion cap on A1 | none; dialog has no max_tokens; DS:3217 clamps only an existing max_tokens | worker_stderr "no generation max_tokens" in all 17 turns; prod 97/97 | VERIFIED. A cap would bound the tail (length, cost, 113 s) and trigger _length_stop (CM:946-947) but would not prevent onset (onset at ~500-1,000 tokens, below any useful cap) |
| temperature 0 + top_p 0.75 | sent | §1 | VERIFIED sent. Greedy decoding raising loop risk for Qwen3: SUSPECTED (external guidance, not checked this session) |
| repetition_penalty / top_k / min_p | cannot be sent: not in ALLOWED_GEN_CONF_KEYS, extra_body dropped by Base._clean_conf | CM:77-98, CM:359-364 | VERIFIED (not controllable today) |
| provider routing / quantization pin | none sent; not plumbable through llm_setting for the OpenAI-API-Compatible factory (extra_body dropped); LiteLLM OpenRouter factory has a routing path (CM:2882-2884, test_litellm_openrouter_qwen3_preserves_routing_and_thinking_payload) but TCM uses OpenAI-API-Compatible | §1 | VERIFIED no routing; provider variance as cause: SUSPECTED |
| Qwen3 thinking switch | lab: extra_body.chat_template_kwargs.enable_thinking=false; prod July-Sept: extra_body.enable_thinking=false | 76edf7f3e, merge-base checks | VERIFIED difference; effect SUSPECTED none |
| post-generation guard | _dedupe_repetitive_answer (DS:3540, DS:3672 in decorate_answer DS:3220) removes only identical paragraphs; faithfulness F1 (max_tokens 96, 20 s) returned OK for the 14,444-char sinusitis salad; its two REJECTs name factual details and miss the tail entirely (governor rc25: "Du 13 Taodao location specified as T1/2 but no clinical indications given in evidence"; insomnia step23, persisted notice: "Zhu Xin Xue's insomnia indication lacks corroborating evidence beyond single mention") | paid_responses F1 rows; step23c summary has no faithfulness finding for sinusitis_a#non_stream | VERIFIED: no reliable degeneration guard exists |
| prompt rule G2 "cite all corroborating evidence" (a514e1c09, 2026-07-10) | in the template for lab and for 9 of 11 production answers | git log | VERIFIED present; interplay with the frequency penalty on reused "[ID:" tokens SUSPECTED |

## 5. Control points (readers, writers, pins)

CP1 Dialog generation penalties (`llm_setting.frequency_penalty`, `presence_penalty`).
- Writers: dialog row (UI chat settings; production row copied to lab in W1); request-level
  `pop_generation_config`/`merge_generation_config` (V/api/apps/restful_apis/_generation_params.py:33,42; callers
  chat_api.session_completion :1600, openai_api.openai_chat_completions :246); `llm_id` in the request replaces the
  whole llm_setting (chat_api :1679).
- Readers: `_llm_generation_config` (VP:6052) <- DS.async_chat (:1163, A1 and text answer), DS.async_chat_solo
  (:428), VP._async_multimodal_chat (:5790; penalties then dropped by the CV client). `resolve_llm_setting` (LS:41,
  defaults frequency 0.7 / presence 0.4; search/ask paths, not this one). Note `_llm_generation_config` drops
  `*enabled` keys without honouring them (VP:6059), unlike `resolve_llm_setting` (LS:47-52).
- Pins: test_dialog_service_prompt_sanitization.py::test_llm_generation_config_strips_vision_settings_but_keeps_user_generation_controls
  (no penalty case), test_clean_conf_whitelist.py::test_litellm_preserves_known_generation_params (LiteLLM only),
  test_dialog_service_final_answer.py (search_config enabled flags, async_ask). No pin asserts what A1 sends.

CP2 A1 completion cap (`max_tokens` / `max_completion_tokens` in gen_conf).
- Writers: dialog llm_setting, request `max_tokens` via merge_generation_config. None today.
- Readers: DS:2021-2026 output_reserve -> derive_prompt_budget (grounded_limit DS:3089, send_limit
  DS:3197) -> partition_evidence_windows: a cap shrinks the prompt budget and can split Stage 2 into more
  windows (more A1 calls); DS:3217 clamp; OpenAI_APIChat._clean_conf CM:1275-1291 (sends max_tokens); also reaches
  async_chat_solo and grounding (overridden there by _bound_grounding_gen_conf VP:5253).
- Pins: test_clean_conf_whitelist.py::test_openai_api_compatible_keeps_max_tokens_from_completion_cap,
  ::test_openai_api_compatible_does_not_invent_a_cap, ::test_max_tokens_is_dropped_on_both_backends;
  test_generator_prompt_budget.py (output_reserve / windows).

CP3 Request allow-list (`ALLOWED_GEN_CONF_KEYS` CM:77, `Base._clean_conf` CM:359).
- Readers: every Base-derived chat adapter's async_chat / async_chat_streamly (all OpenAI-compatible factories);
  LITELLM_ALLOWED_GEN_CONF_KEYS is a superset (CM:105). Writers: none at runtime.
- Pins: test_clean_conf_whitelist.py (whole file: test_base_drops_model_type, test_base_drops_litellm_reasoning_controls,
  test_litellm_whitelist_is_superset_of_base, test_model_type_not_whitelisted_anywhere), test_empty_tools_request.py.
  Adding repetition_penalty / extra_body here changes every provider's request.

CP4 Model-family policy (`_apply_model_family_policies` CM:177, qwen3 branch CM:262-281).
- Callers: 24 (CodeGraph), incl. Base._async_chat CM:932, Base._async_chat_streamly, LiteLLM
  _construct_completion_args. Pins: test_chat_model_thinking_policy.py (qwen3 cases), test_chat_model_qwen3_transport.py
  ::test_qwen3_openai_sdk_sends_nested_transport_json. Place where model-specific sampling (e.g. penalties for qwen3)
  could be set; also upstream-owned code (rebase surface).

CP5 Stage-2 gen_conf derivation (`_multimodal_generation_config` VP:5247; DS:2212, DS:2998/3014).
- Only reader DS.async_chat. Pin: test_multimodal_generation_config_defaults_temperature_zero. Narrowest seam to give
  the grounded answer its own sampling without touching other chat paths.

CP6 Provider observability (harness): `response_entry` w2a_step0.py:585-617 does not keep `model_extra.provider` or
  the request's sampling kwargs; `requested_cap` (:620) is recorded only for CancelledError (:700-706). Readers:
  paid summaries, grounding_dup_audit_scripts g3/g4. No pins found for the harness. The OpenRouter generation ids
  (`gen-...`) of the 3 degenerate A1 replies are recorded, so their provider could be looked up later (a credentialed,
  non-LLM OpenRouter request; not done in this read-only audit).

CP7 Post-generation detection: decorate_answer (DS:3220; _dedupe_repetitive_answer DS:3540/3672; F1 verify_answer_faithfulness
  answer_faithfulness.py:163, max_tokens 96). Pins: tests for _dedupe_repetitive_answer / faithfulness not
  enumerated here (not needed for the cause).

CP8 Production logging gap: production logs only `LLMBundle.async_chat used_tokens` (total) - no completion tokens,
  finish_reason, or provider. Degeneration rate in production cannot be measured from logs.

## Impact checked

- CodeGraph callers: _multimodal_generation_config (DS.async_chat, 1 test), _llm_generation_config (DS.async_chat,
  DS.async_chat_solo, VP._async_multimodal_chat, 1 test), _apply_model_family_policies (24 callers incl. tests),
  merge_generation_config (chat_api.session_completion, openai_api.openai_chat_completions),
  pop_generation_config (session_completion), partition_evidence_windows (DS.async_chat, 1 test),
  _dedupe_repetitive_answer (decorate_answer). codegraph_explore on OpenAI_APIChat/_clean_conf/_async_chat
  (dynamic base->override dispatch at CM:1017/CM:1360 noted), LLM4Tenant.model_instance (no routing kwargs).
- Serena not used: the affected code is Python (Serena is Go-only here); callbacks/method values: LLMBundle wraps
  mdl.async_chat via functools.partial (LS:597) - read directly.
- No code was changed.

## Summary

| claim | evidence | status |
|---|---|---|
| A1 sends temperature 0, top_p 0.75, presence 0.5, frequency 0.5, extra_body.chat_template_kwargs.enable_thinking=false, no cap, no routing | §1 trace + staged llm_setting + W1 A2 parity + "no generation max_tokens" log in all 17 turns | VERIFIED (code + config; request bytes not recorded) |
| The harness's `cap` field cannot show the A1 cap | w2a_step0.py:700-706 records it only on CancelledError | VERIFIED |
| Grounding sends no penalties; only A1 does | CV:60-87 vs CM:77-98 | VERIFIED |
| No factor in the recorded data separates the 3 degenerate turns (prompt size, windows, stream, function, mode, case, settings) | §2 table | VERIFIED |
| Same case is healthy in another run | governor step23, insomnia rc25, sinusitis_a step1_run3 | VERIFIED |
| Provider per reply is unknown | harness drops model_extra.provider | VERIFIED |
| Degenerate tails lose function words and citation markup first | fw.py windows; insomnia "[ID:9] , ID :14 ]" | VERIFIED |
| Presence/frequency penalties drive the degeneration | shape consistent; "projected projections" loop and 14/17 healthy do not fit a pure penalty model | SUSPECTED |
| Provider-dependent handling (routing) explains which turns degenerate | throughput spread 7-54 tok/s; no routing sent | SUSPECTED |
| Production used the same penalties and no cap | byte-identical dialog; 97/97 no-max_tokens log lines; web client resends the dialog's values (HEAD) | VERIFIED for Sept-Oct logs and HEAD client; July builds not checked |
| Production July-Sept differed in the Qwen3 thinking field only (answer request) | 76edf7f3e first in production d0cfeec380 (2026-10-08) | VERIFIED; effect SUSPECTED none |
| Production Stage-2 prompts were smaller for the same cases | log A1 totals 7,997 / 20,150 / 13,727 vs lab prompts 20,840-37,152 / 17,089 / 22,924 | VERIFIED; relevance SUSPECTED (in-lab prompt size does not separate) |
| Production shows no degeneration | 11 stored answers clean; logs cannot measure it | VERIFIED for the 11; rate unknown (P(0/11 at 3/17) = 0.12) |
| Faithfulness check is not a degeneration guard | F1 returned OK for the 14,444-char sinusitis tail; both REJECTs cite factual details, not the tail | VERIFIED |
| Long grounding replies without penalties (up to 4,096 tokens) stay coherent | gfw.py on 359 grounding replies; 8 capped replies' tails are on-topic index transcriptions | VERIFIED (tails inspected) |
| repetition_penalty / provider pin cannot be set from llm_setting today | ALLOWED_GEN_CONF_KEYS, extra_body dropped | VERIFIED |

## Separate findings (not part of the cause; for the register or a later brief)

- `_llm_generation_config` (VP:6052-6064) drops `*enabled` keys without honouring them: a dialog with
  `frequency_penalty_enabled: false` still sends `frequency_penalty`. `resolve_llm_setting` (LS:41-57) honours them.
  Not triggered by TCM (no `*_enabled` keys in its llm_setting).
- A completion request carrying `llm_id` replaces the whole `dia.llm_setting` with the request's generation keys
  (vendor chat_api.py:1675-1679), dropping every `vision_*` setting for that turn.
- vendor chat_api.py is offset by 5 lines from production HEAD (`dia.llm_setting = chat_model_config` at vendor :1679
  vs ragflow_p1 :1684), so it is not byte-equal to production HEAD; not investigated.
