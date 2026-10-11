# Gate SV — plan v2.1: corrections after the v2 review (2026-10-08)

Applies on top of `gate_sv_plan_v2.md`; review `review_gate_sv_plan_v2.md` (SHIP WITH FIXES; required N1–N3).

- **N1 — one commit for SV-c and SV-d.** The TOC rule "sparse non-empty and different from the source row" refuses
  every TOC point while index mode has no sparse config, so the text sparse config (SV-c) and the TOC rule (SV-d) land
  together. Fixtures re-captured in that commit through `test_canonical_index_toc.py` under the triple
  (`fork_toc_upserts.json`, `toc_cases.json`, `go_toc_index_result.json`); `assert_toc_of` amended to exempt
  `q_sparse_vec`. Order: SV-b (re-vendor, runtime no-op) → SV-a (language adapter) → SV-c+SV-d.
- **TOC shape predicate (item 4):** non-empty; indices strictly ascending, integers in [0, 2**32); values finite and ≥
  the encoder's minimum weight (pinned from the vendored `TokenSparseEmbeddingModel`); and not equal to the source row's
  sparse vector — the gateway keeps, per admitted canonical digest, the source rows' sparse vectors
  (`tocState.canonical` becomes digest → sparse vectors).
  *Withdrawn 2026-10-11 (SV-c+SV-d review): the "not equal to the source row's" part; a correct re-encoding can equal
  it (same token multiset; an inherited `question_kwd`). Shape only; see L28 and `sv_cd_report.md` "Review round 1".*
- **N2 — language anchor on production's path.** Production runs the refactored executor (`TE_RUN_MODE` unset,
  `task_executor.py:3279-3283`); `task_executor_refactor/*` never calls `set_language`; the only setter is the parser
  (`chunk_builder.py:111` `lang=ctx.language` → `rag/app/*` → `rag/nlp/__init__.py:427, 1123`), and nothing on the embed,
  insert, TOC or vision path resets it. The adapter (`set_language(task["language"])` before `embed_chunks` in index
  mode) is therefore what production's process state is; the pin anchors that refactored order.
- **N3 — query time is English.** The fork never sets the language on the query path (no `set_language` in
  `rag/nlp/query.py`, `search.py`, `api/`, `rag/llm/`, `common/`); queries tokenise in English. The query worker needs no
  adapter for that reason; pinned. Fork-defect candidate F-Q-14 (dormant: all production datasets are English).
- **N4 — oracle wording.** The vector oracle re-encodes under the task's language in the lab runtime: it proves the lab
  writes what the fork's encoder produces for that language; it is not `--verify` (English-only) and not a production
  comparison.
- **N5 — production comparison:** exact for any production document parsed after the 08:32 restart (production datasets
  are all English, 318 documents updated since); German behaviour cannot be checked against production.
- **N6 — German pin:** only ASCII tokens are stemmed (`_normalize_token`), so the pin uses ASCII German words whose
  stems differ from the English stemmer's; mutation-checked separately for `sparse` and `text_lexical` (which re-tokenises
  the stemmed `*_tks` fields).
- **N7:** the oracle's English document runs with TOC on.
- **Item 6 — pairing:** same file name (`docnm_kwd` feeds `sparse_source_text` and `title_tks`); the chosen production
  document must have no `question_kwd` (LLM extras are refused in the lab).
- **Item 8 — pins:** `runner_test.go:31,247`, `fork_redelivery_test.go:121-122,188-189`.
- **Item 10 — concurrency:** production runs `MAX_CONCURRENT_TASKS=2`; the shared-tokenizer candidate stays suspected.
- **Item 12 — one validator:** one Python constant and validator for the triple (`canonical_query.py:32` moved to the
  bootstrap and used by both modes); Go sends it in both requests once Q1-d wires the query worker.
- **N8 — bounds of the outcome:** `naive.py:1182` tokenises `title_tks` before the first language-setting call (previous
  task's language in production, English in the lab), and the `text_lexical` migration never sets the language —
  recorded (F-Q-15); the outcome claim for non-English documents excludes `title_tks`.
