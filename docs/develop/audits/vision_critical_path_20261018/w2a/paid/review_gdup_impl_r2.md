# review_gdup_impl_r2 (2ce5a1601 on 7261b3195) — FINAL: SHIP

## Impact checked (codegraph CLI callers)
- _grounder_locator_for (closure in async_chat): callers D:2698 (image batches, with_text_only_section=False) and D:2783 (single call incl. recovery, with_text_only_section=True; extraction uses grounder_locator_text). Text-only calls (D:2704-2707) build their locator from text_only_kept_blocks, not this closure.
- _has_image_eligible_evidence: _build_prompt_image_specs (V:3173, filter at ~V:3205 with the same multimodal_source_chunk_payloads), _image_eligible_chunk_indices, _multimodal_evidence_summary, tests; new use D:2373 (sendable count). Predicate = exact sender predicate -> sendable_chunk_count == chunks that can receive specs.
- _locator_sections_within_budget: _join_locator_sections_preserving_secondary, async_chat (D:2353 joined build, D:2408 new single-call compose), test pin.
- _multimodal_supporting_text: async_chat D:2304 (whole build), _grounder_locator_for D:2394, tests. Cumulative max_tokens check holds the output <= max_tokens.

## Fix verification
- #1 fallback: max_tokens = min(main_locator_budget, share*len(own)) <= main budget (VERIFIED D:2397-2401). Since sender filters by the same predicate, share*len(own) <= budget already in prod; clamp is defence in depth.
- #1 single call: composed via _locator_sections_within_budget(main, text_only_kept_section, max_tokens=locator_text_budget.token_limit) (D:2405-2414); main-only path bounded by main budget (<= limit); recovery reuses the same loop -> covered. None: share None -> max_tokens None; token_limit None -> sections returned untrimmed. Semantics kept.
- #4 template: text-only branch rewrites rules 2 and 4; default branch text identical; rule 19 already gated.
- #2 manifest: RC-24 plan/reason restored and '; '-joined on the three files.

## Mutants (own, lab image, 155 tests of the two touched files)
base 155 passed. A (drop min clamp) killed by ..._never_exceeds_the_main_budget; B (old share denominator) killed by ..._shares_the_budget_over_every_sendable_chunk; C (plain join in single call) and D (max_tokens=None) killed by ..._single_call_with_source_routed_chunks_stays_within_the_shared_budget.

## Codex gpt-6.1-sol (profile default) — exit 0, SHIP, no verified defects (codegraph initialized; static pin check). Tree clean after (only untracked .codegraph/ .serena/).

## Findings (none blocking; all Low)
1. Low VERIFIED, RC-25 (7261b3195, not 2ce5a1601) — template line 1 "grounding a user request against retrieved document images" still renders in text-only calls (intended per implementer). Risk: weak model emits NO_RELEVANT_PASSAGE -> per-region fallback; no evidence loss.
2. Low VERIFIED, test-only — _drive_grounding fake_uris sends any chunk with image_id (test_dialog_service_final_answer.py:1378-1380) while the real _build_prompt_image_specs sends only _has_image_eligible_evidence chunks; the clamp pin (..._never_exceeds_the_main_budget) uses a shape production cannot reach. Pin still bites (mutant A). The clamp is defence in depth.
3. Low VERIFIED, coverage — the cap on the recovery single call is not pinned separately; it runs the same loop/closure (D:2758-2792), so structurally covered.
Pre-existing (not regressions, not in scope): image_eligible_chunk_count = len - text_only (D:2269) undercounts source-routed chunks feeding the locator budget; _locator_text_for_grounder runs after the token trim (same as joined path).

## Verdict: SHIP. Remaining risk all Low; #1 is from RC-25 (7261b3195), #2/#3 test/coverage; none introduced by 2ce5a1601.
