# review_penalty_impl_r1 — 95bac923c (RC-26), branch lab/answer-penalties
Reviewer: codex gpt-6-astra (profile: default) + in-model verification of every claim
(Codex could not run pytest in its sandbox; the reviewer ran one extra mutant in the lab image).
DS = vision_sidecar/vendor/api/db/services/dialog_service.py; T = vision_sidecar/vendor/test/unit_test/api/db/services/test_dialog_service_final_answer.py
(paths relative to /home/jo/rf/ragflow_go-answer-penalties)

## Impact checked
- codegraph callers strip_answer_penalties / _log_stripped_answer_penalties: CLI reports 0 callers (misses the closure
  and rag_agent call sites; Codex reports it ran impact/callers too). Literal enumeration: strip_answer_penalties <- DS:2190
  (_without_answer_penalties), DS:5259 (rag_agent), tests; _log_stripped_answer_penalties <- DS:2193, DS:5261.
- async_chat (DS:1188) <- chat_api._iter_sse_payloads, openai_api.openai_chat_completions, rag_agent DS:4958/4969/4985
  (each delegation returns, so no second log), conversation_service, tests.
- rag_agent (DS:4953) <- chat_api.session_completion (non-stream at :1808), conversation_service.async_iframe_completion, tests.
- gen_conf flow: DS:2045 -> text_answer_gen_conf DS:2219 -> final_gen_conf DS:2224; multimodal_gen_conf DS:2250 ->
  grounding DS:2632 (batched; retries and RC-25 text-only calls all go through _ground_one_batch DS:2661) and DS:2873/2878
  (single call): both stripped. final_gen_conf is reassigned at DS:3009 (fallback, text conf), DS:3036 (extraction; a direct
  answer, returns at DS:3796 before any answer call) and DS:3052 (grounded). Clamp DS:3257 in place, then strip at DS:3804-3805
  (a copy; the clamp is kept). Every answer call DS:3844-3884 uses final_gen_conf. DS:3828 dead iterator (r1 F7) still raw, never consumed.
- final_answer_cites writes: DS:2226 (= citation_enabled), DS:3053 (True, grounded branch only). citation_enabled is written once, at DS:2181.
- VP:5800 _async_multimodal_chat only filters the conf it is given. Re-injection: chat_model.py:283-284 Moonshot sets 0.0 (neutral).

## Findings
| # | Sev | File:Line | Issue | Fix | Status |
|---|---|---|---|---|---|
| F1 | Medium | docs/develop/production_bug_register.md (no RC-26 entry; RC-24 :573, RC-25 :610) | RC-26 has no register entry, but manifest.json and test_vendor.py cite register RC-26. Design §4 and the out-of-scope list (GUI help text/presets, F5, F6, F7, F10 terminal, Go openai_chat.go) are deferred to "the register entry". So the production fix steps are not recorded anywhere. | Add the RC-26 entry: production steps = this DS hunk, the pins and the follow-ups. | VERIFIED (grep on the branch and on main) |
| F2 | Low | T:2227ff (no cell); DS:2250/3053 | Pin gap: no pin for "grounding requested, no usable evidence, citations off -> text fallback keeps penalties". Mutant `final_answer_cites = True` after DS:2250 SURVIVES rc24/rc25/rc26 (60 passed, lab image). | Add a pin: _drive_grounding with a stalled grounder and knowledges=() (or quote off), dialog 0.5/0.5 -> answer conf keeps both penalties. | VERIFIED (mutant run) |
| F3 | Low | T:1441-1442 | The unconditional `or events[-1:]` fallback in the shared _drive_grounding removes the terminal-event check from every older RC-24/25 pin. Most of them discard the event (T:1495, 1526, 1569, 1582, 1650-2012), so a regression that drops final=True would pass silently. The unflagged event comes from the pre-existing DS:3887-3889 (non-stream branch under a suppressed stream yields no "final"; production DS:3845-3847 is identical). chat_api :1713/:1752 then skip _extract_visible_answer. | Make the fallback opt-in (e.g. allow_unflagged_final=True) only for the multi-window/claim-anchor RC-26 pins. Register the missing final flag as a pre-existing defect. | VERIFIED (code); consumer impact SUSPECTED |

## Verified clean
- Cited answer and grounding requests: none carries penalties (text with citation_enabled, Stage 2, windows, condensed fallback with citations, both grounding sites, retries, RC-25 text-only calls). The direct and extraction answers make no answer call.
- Uncited requests keep penalties: quote off (dialog and request), no knowledge, passage extraction, uncited fallback, solo chat, async_ask.
- The log fires once per turn. It is a per-invocation closure, set before the gather, with no module state. A second turn logs again. rag_agent's delegations to async_chat return, so there is no double log.
- Deviations 1, 2, 4 and 6 are sound. Deviation 5 (unconditional non-stream rag_agent strip) is the only option without changing chat_model. It follows design v2 step 2. Trade-off: a direct, tool-free outer answer also loses its penalties.
- manifest bytes and sha256 match the files. test_vendor LAB_CHANGES fork hashes equal the manifest fork_sha256 values.

## Verdict: SHIP WITH FIXES (F1 before it becomes the production patch; F2 and F3 are test-only)
