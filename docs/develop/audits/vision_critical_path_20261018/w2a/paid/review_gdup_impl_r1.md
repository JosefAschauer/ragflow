# review_gdup_impl_r1 (7261b3195) — FINAL (SHIP WITH FIXES)
Codex gpt-6-astra running in background; own pass below (verified against worktree code).

## Impact checked (codegraph callers, CLI)
- _multimodal_locator_text_from_source_chunks: prod callers only async_chat (D:2295 main build with chunk_blocks; D:2873 condensed fallback, no chunk_blocks -> unchanged); rest tests.
- _text_only_locator_blocks: async_chat only (+ tests). chunk_blocks keys = prompt chunk idx (V:4783 loop).
- _join_locator_sections_preserving_secondary: async_chat D:2345 (text_only_budget trim) + tests; now wraps _locator_sections_within_budget; oracle pin matches old body.
- _locator_sections_within_budget / _locator_blocks_within / _merge_grounded_parts: async_chat only.
- _parse_grounded_regions: _ground_one_batch (valid = own regions) and single call D:2857 (sent ∪ text-only, unchanged).
- _fallback_evidence_blocks: _ground_one_batch only (whole-call + new per-region).
- Readers of merged evidence: indexed_evidence D:2998 -> EvidenceLedger.from_indexed_evidence (header-split, fine), build_locator_index, catalog demotion (distinct indices), evidence_units split by KNOWLEDGE_SEPARATOR D:3088 -> partition_evidence_windows; used_excerpts D:3479/3678 = grounded_visual_evidence = same merge.
- Template: default render byte-identical (rendered old vs new, 4 modes, trim_blocks+lstrip_blocks env).
- RC-24: text-only calls use the same retry loop: timeout breaks, no retry; error retried.

## Findings (own pass)
1. Low VERIFIED manifest.json: RC-25 overwrote RC-24 plan/reason on dialog_service.py, vision_pipeline.py, test_dialog_service_final_answer.py instead of appending (convention: '; '-joined plans, per-register reasons, cf rag/nlp/search.py, rag/flow/parser/parser.py).
2. Medium VERIFIED: no RC-25 entry in docs/develop/production_bug_register.md (main or worktree); production fix steps not yet written.
3. Low SUSPECTED template: text-only call keeps line 1 and rules 2/4 ("trust the image", "provided images") that contradict new rule 1; risk = NO_RELEVANT_PASSAGE -> fallback (no evidence loss, identifier discipline lost).

## Codex gpt-6-astra (default profile) — completed, exit 0, SHIP WITH FIXES
4. Medium VERIFIED (codex, re-verified by reading D:2370-2397): _grounder_locator_for supporting-text fallback sizes max_tokens = main_locator_share * len(own_chunks), share = main_locator_budget // len(image_locator_chunks). own may include source-routed chunks that _text_only_chunk_indices classifies as text-only (e.g. tier1 GROUP artifacts, empty image_id, image via source payload), so the fallback can exceed main_locator_budget; with_text_only_section=True then appends text_only_kept_section with no shared cap (old path capped via _join_locator_sections_preserving_secondary). Codex repro: shared 6000 -> single-call locator 10001 tokens. Reaches single call + recovery; image batches same sizing without the text-only append.
Tree after codex: clean except new untracked .serena/ (21:03, Serena MCP activation during the codex run; self-gitignored).

## Additional checks (final)
- Zero-image text-only call transport: chat-messages -> convert_last_user_msg_to_multimodal early-returns on [] (D:670); images-kwarg -> cv_model Base._form_history (cv_model.py:146-155) and Ollama-style _form_history (:919-924) both skip image parts on []. Plain text request; clean (code-level, not live-exercised).
- grounding_gaps readers: only logs (D:2698, 2719, 2721-2725, reset 2731); no persistence; deviation 10 is log-only.
- #2 reframed: RC-24 register entry landed in separate docs commits (3f73b4cc4, f73605177) after the code; RC-25 entry is required before merge/deploy, not a defect of this diff.
Verdict: SHIP WITH FIXES (fix #4; #1 manifest provenance; write RC-25 register entry).
