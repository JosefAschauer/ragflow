# Dialog answers that generate citation markers, and grounding, never send presence/frequency penalties (2026-10-22, v2 after review r1; register RC-26)

Operator (2026-10-22): "Both". The lab setting is already 0/0 (D19); this is the code fix, so that no dialog can bring
the defect back. Evidence: `answer_degeneration_audit.md` and `answer_degeneration_experiment.md` (replay: 0.5/0.5 gave
187 well-formed + 29 malformed `[ID:n]` plus word salad; 0/0 gave 545 well-formed, 0 malformed, no loops).

## Hard facts (verified this session)

- The dialog's `llm_setting` flows into answer requests unchanged apart from `_llm_generation_config` (drops `vision_*`
  keys, `*enabled`, None) and the adapter allow-list (`chat_model.py:77`, `Base._clean_conf :359`). Both allow
  `presence_penalty` and `frequency_penalty` (audit Q1). The qwen3 branch of `_apply_model_family_policies`
  (`chat_model.py:262-281`) keeps them.
- Answer call sites in `vision_sidecar/vendor/api/db/services/dialog_service.py`:
  - `async_chat`: `gen_conf = _llm_generation_config(dialog.llm_setting)` (:2020) → `text_answer_gen_conf` (:2183) /
    `multimodal_gen_conf = _multimodal_generation_config(gen_conf)` (:2212) → `final_gen_conf` (:2971-3014). Used by
    the text path `async_chat_streamly_delta(prompt + prompt4citation, …)` (:3786) and the Stage-2 calls (:3802-3842).
    All of these produce `[ID:n]` citations.
  - `async_chat_solo` (:473), a dialog with no KB: no citations. It keeps the user's penalties.
  - The search/ask path: `gen_conf = resolve_llm_setting(search_config.get("llm_setting"))` (:4719) → :4722. It
    decorates with `retriever.insert_citations`; whether its prompt asks for `[ID:n]` is to be enumerated.
  - The agentic/rag-tools path: `gen_conf = dialog.llm_setting or {}` (:4975) → :5102-5219. Whether it cites is to be
    enumerated.
- Production has the same code and the same dialog values (audit Q3).

## Change (v2; enumeration in `review_penalty_r1.md`, "Step-1 enumeration")

Abbreviations: DS = `api/db/services/dialog_service.py`, VP = `api/db/services/vision_pipeline.py`.

1. **Helper.** `strip_answer_penalties(gen_conf) -> (dict, removed)` returns a copy without `presence_penalty` and
   `frequency_penalty`, plus the non-zero values it removed. It never mutates its input and is idempotent.
2. **Where it applies.** At the request, not at DS:2020, which also feeds grounding and uncited answers (r1 F1, F2):
   - Grounded Stage 2 (the `multimodal_gen_conf` → `final_gen_conf` used by DS:3802-3842 and the window answers
     DS:3831): always, because `vision_grounded_answer.md:50-52` (rules G/G2) always asks for `[ID:N]`.
   - The text answer (`text_answer_gen_conf`, also used by the condensed fallbacks DS:2922/2956): only when
     `citation_enabled` (DS:2156-2159). With `quote:false`, no knowledge, or a `passage_extraction_query`, the
     user's penalties are kept.
   - Grounding (`grounding_gen_conf`, DS:2594 and DS:2835, both transports): always. Grounding is verbatim extraction
     with temperature already forced to 0, and penalties would tax copying the source text. A CV grounder already
     drops them; a chat-typed grounder forwards them today (r1 F1).
   - Non-stream `rag_agent` (DS:5217/5219, r1 F10): the outer model's request, because a LiteLLM tool model
     regenerates the cited answer there.
   - Unchanged: solo chat, `async_ask` / embedded search (citations inserted after generation), the agentic inner graph
     (already `{"temperature": 0.3}`), faithfulness, generator helpers.
3. **Disclosure.** One INFO line per turn, written where the first stripped request is built. It names the removed
   non-zero keys and values and the reason ("presence/frequency penalties are not applied to answers that cite or to
   grounding: they suppress repeated citation markers and distort verbatim extraction"). Zero values are removed
   without a log. A direct-answer turn that strips nothing logs nothing.
4. **Settings surface (not in this lab change; register production/lab steps).** Both the lab and the production web
   show the two sliders and resend them per request, and every preset writes non-zero penalties ("Precise" =
   0.5/0.5, top_p 0.75: the TCM values). Follow-up: a help-text sentence on both sliders ("not applied to answers
   with citations or to grounding"), and a decision on the presets. Recorded in the register entry, not part of this
   code change.

Out of scope, to the register: agent components that generate cited text with their own penalties (r1 F6); the dead,
never-consumed stream iterator DS:3786 (r1 F7); the search defaults injecting 0.7/0.4 when `*_enabled:false`
(r1 F5, a silent default substitution); the missing terminal short-circuit in `LiteLLMBase.async_chat_with_tools`
(r1 F10); the Go `openai_chat.go` forwarding (untraced).

Evidence scope (r1 F8): the effect was measured on cited answers only. The mechanism (cumulative taxing of common
tokens) may also hurt long uncited answers; that is not claimed here. Production parity (r1 F9): same answer code
path and dialog values historically (audit Q3); the vendored `chat_api.py` is offset from production HEAD.

## Pins

| Shape | Expected |
|---|---|
| helper: both non-zero / each alone non-zero / zeros / absent / other keys | removed + values reported / the non-zero one reported / removed, none reported / unchanged / untouched; input not mutated; idempotent |
| grounded Stage 2, single window and multi-window, dialog 0.5/0.5 | no penalties in any answer request; one INFO line for the turn |
| text answer with `citation_enabled` (dialog quote on) | no penalties; logged |
| text answer with `quote:false` (dialog setting) / request kwarg `quote=False` / no knowledge / passage-extraction query | penalties kept; no log |
| condensed fallback with citations | no penalties |
| grounding, CV transport and chat transport | no penalties in either request |
| claim-anchor mode (`structured_citation_attribution` on) | Stage 2 still stripped |
| request override (session_completion / OpenAI endpoint merge, `llm_id` branch) sets penalties | stripped at the cited request |
| two turns in a row | each turn logs once |
| non-stream `rag_agent` with a LiteLLM tool model | outer request stripped |
| solo chat, `async_ask` | penalties kept |
| faithfulness verify/repair/revise | unchanged (no penalties) |

Mutation-check each. Verification: vendored tests in the lab image; lab_change RC-26 (plus test files); test_vendor;
vendor verify; merge with no ingestion RUNNING; smoke; then the lab dialog is restored to 0.5/0.5 *temporarily* for one
paid check turn (governor_vessel), to prove the code path strips them (log line plus a coherent answer), and is set
back to 0/0. Operator OK needed for that turn (~0.2 M tokens).

## Review r1 → v2 (`review_penalty_r1.md`, ACCEPT WITH CHANGES; every finding verified by the reviewer against code)

| # | Change |
|---|---|
| F1 | grounding stripped explicitly on both transports; DS:2020 not touched |
| F2 | strip at the request; text path only with `citation_enabled`; log where the call is made |
| F3, F4 | GUI help text and presets in both webs → register follow-up, not this change |
| F5, F6, F7 | register (search defaults, agent components, dead iterator) |
| F8, F9 | evidence and parity claims narrowed |
| F10 | non-stream `rag_agent` outer request stripped; missing terminal handling → register |
