# Review v2: q1e3_prodbug_fix_plan.md (PLAN v2, targeted re-review of the amendments)

- Reviewed: `docs/develop/audits/go_query_seam_20261008/q1e3_prodbug_fix_plan.md` (untracked, PLAN v2), branch
  `spike/go-qdrant-rc1`, HEAD `ba036d966`. Previous review: `review_q1e3_prodbug_fix_plan.md` (R-1..R-12.6).
- Reviewer: codex gpt-6.1-sol (profile: default), `-s read-only`; tree unchanged afterwards (`git status`). Every
  finding below was re-checked against the code by the in-model reviewer, who added V2-5..V2-8. VERIFIED = code read
  at the cited lines; SUSPECTED = not confirmed.

## Findings

| # | Severity | Plan section / code | Issue | Fix | Status |
|---|---|---|---|---|---|
| V2-1 | Medium | §1.3 step 5 "text empty", §1.5 T6, §1.6 PB-1 text; `search.py:2086-2089` vs `2205-2210` | A refused candidate without OCR does **not** keep its RRF position. The `continue` branch omits the payload, but the final `to_rerank.sort(...)` puts every candidate without `blended_score` at the **end of the reranked block** (the code comment at 2202-2204 says so; the comment at 2087 "leave at original position" is wrong). | Either state the real behaviour (moved to the end of the reranked block, in RRF order, ahead of `rrf_tail`, the same as today's no-text/no-image candidate) and pin that in T6, or explicitly preserve unscored slots (that also changes today's no-content case, so it needs its own rationale). The main-session decision "existing cannot-score branch" points to the first option. | VERIFIED |
| V2-2 | Medium | §1.4 transform steps 1-2 and row criteria 1-2; `rerank_model.py:361-370`; `search.py:2086-2090` | The P4 replay transform only removes image parts, but the amended lab path drops a no-OCR refused candidate **entirely**. Production `[A, B(img>200, text ""), C]` becomes `[A, {text:""}, C]`; the lab sends `[A, C]`. The key misses, and S_lab (indices compared position by position) is misaligned. | When removing the image leaves an empty text part, remove the whole document. Record an original-to-transformed index map in T4H and `fq19_transform.json` and use it for S_lab. Add a transform test with a refused no-OCR document between two valid ones. **Response side too:** the oracle production harness still expects N scores, and `_scores_from_vllm_score_response` (rerank_model.py:471-479) raises on `len(rows) != expected_count`, so replaying M's N-1 results makes production fall back to RRF and fails gate (d) and row criterion 3. The plan must either define how the replay re-expands the answer (and what score the removed index gets, which then cannot reproduce the lab's unscored placement) or state that such a case is not equalisable in P4 and how `fq19_row` judges it. (`psy-q7-r1`'s two offenders both have OCR, so the planned run does not exercise this.) | VERIFIED |
| V2-3 | Medium | §3.3 `downstream_fq21_s16` conditions 1-3; `search.py:1565-1568` | Condition 1 accepts any scroll of "the S16 shape (kb_id + doc_id, no similarity)" but never binds it to the triggering query. The real retry reuses the query's `filters` unchanged, so a defective lab retry with a narrower or different scope (other doc_id set, a dropped exclusion) is excused. The rule cannot pass vacuously (production must answer >= 1 point), but it can excuse a real P2 body defect. | Require the scroll's filter to equal the triggering query's filter (normalised, same `must`/`must_not` minus the F-Q-21 clause, same limit/order), bind each S16 to exactly one triggering query, and reject a second S16 for the same trigger. Pin with N7 variants. | VERIFIED |
| V2-4 | Low | §4.3 oracle definition and tests; `vendor_tool.py:148-166`, `lab_imports.py:36-38` | "Start from the current `vision_sidecar/` tree" picks up ignored files. Today `vendor/common/__pycache__/string_utils.cpython-310.pyc` exists (git-ignored), and `verify()` refuses any file outside the manifest set ("File set differs"). Also, `verify()` compares the recomputed dependency closure with `manifest["dependencies"]`; the plan restores only the five file entries, so any import change in the fixes (new external root, dynamic import) makes the oracle refuse. | Materialise `vendor/` from the manifest's file set only (git blobs, no ignored files); restore each entry's `bytes` and `sha256`; recompute or restore `dependencies` for the oracle and check it equals the fork closure. Scope the "exactly five files plus manifest" test to tracked sources. The blocking `activate()` test would catch both, so this fails loudly, not silently. | VERIFIED |
| V2-5 | Low | §3.6 S16 trigger, §3.3 gate (a); `search.py:1569-1583` | The amendment covers only the `doc_id` zero-hit retry. Without `doc_id`, `total == 0` fires a **second similarity query** (`question(min_match=0.1)`, similarity 0.17, with the clause). It is a lab-only unpaired text `points/query` that no attribution covers, so gate (a) fails. Only queries whose above-threshold text candidates are all predicate rows trigger it, so it is unlikely in the 25 cases. | Name it in §3.6 and either attribute it like `downstream_fq21_s16` (same three conditions, retry body = triggering body with the retry's match/threshold) or state that it fails and why that is accepted. | VERIFIED (code path); occurrence SUSPECTED |
| V2-6 | Low | §3.3 "unpaired lab-only S16"; `q1e_driver.py:2811-2860` (`input_attribution` pairs differing bodies per path, n-th with n-th) | The extra lab S16 scroll is only "unpaired" if it is the surplus at the end of the per-path list. When other scroll bodies also differ (neighbour/S25/group scrolls downstream of the different answers), positional pairing matches the S16 with an unrelated production scroll (both fail) and leaves a different lab body unpaired. Fails loudly, but makes the new rule unreliable on exactly the cases it targets. | Identify and remove S16 candidates (by V2-3's binding) from the differing multiset **before** positional pairing, then pair the rest. Add an N7 variant with a second, downstream-different scroll. | VERIFIED |
| V2-7 | Low | §3.3 gate (a); `q1e_driver.py:2735-2738, 3293-3296` | `gate_a_qdrant` yields `downstream` only when every pair's attribution is exactly `"downstream"`. The plan does not say how `downstream_fq21_s16` aggregates, nor that it, too, needs `a_qdrant_p4 = passed` (major-12 rule). §6.3 expects "`passed` or `downstream`, with any S16 attributed". | Specify: the outcome is `downstream` when every pair is `downstream` or `downstream_fq21_s16`, and the major-12 P4 requirement applies to both. | VERIFIED |
| V2-8 | Low | §2.3 "seed pin", §5.4; `q1e_driver.py:1904-1915` (`prod_harness_phase` starts one harness container per phase) | P2 and P4 each start their own production harness container, so "the production harness is one long-lived process" is per phase. `fq20_row` reads P4 responses and must use the **P4** ready frame's seed and `seed_probe`. | Record seed and `seed_probe` per phase; `fq20_row` uses P4's. (The probe approach itself is sound: `PYTHONHASHSEED` is read at interpreter start, `command()` runs `python -B`, not `-I`, and `isolate()` clearing `os.environ` does not reset the hash secret.) | VERIFIED |

## Previous findings: resolution status

| finding | status | reason (plan body, not only the table) |
|---|---|---|
| R-1 | RESOLVED | One `fq21_normalise` used before both `gate_a_qdrant` calls, so `qdrant_bodies` and `inputs()` see normalised entries; `derive-lf` uses it; missing/unexpected recorded and failing; N1-N6, E-M10-12. |
| R-2 | PARTIAL | Normalise-then-existing-attribution is right. The new S16 attribution has V2-3, V2-6 and V2-7; the non-doc_id retry is uncovered (V2-5). |
| R-3 | RESOLVED | Nested predicate follows `chunk_embedding_text`'s inputs; Go admits exactly the fixture clause; markup-only/whitespace/blank-question rows are a stated limit with once-per-run data gates (exact-`"None"` scan, new id fails). Counts show the v1 and v2 sets equal today. |
| R-4 | RESOLVED | No content rewrite; `insert()`/`update()` count and log; Go gateway logs, never refuses (G6, E-M9). Note: in the lab, content edits never reach `update()` (Go `UpdateChunks`, docengine.go:526-560, refuses content patches), so the `update()` counting is a production-side improvement only. Not a defect. |
| R-5 | PARTIAL | No empty-text `/score` document is ever sent (T6). But the "keeps its RRF position" claim is false (V2-1). |
| R-6 | PARTIAL | Durable `fq19_transform.json`, transformed-body key, one R-alone P2 rule: done. The transform does not match the no-OCR path (V2-2). |
| R-7 | RESOLVED | Content equality first, seed-pinned recomputation the only pass, diagnostics never pass, `fq20_row` reclassification defined, F20-1..6 and Z7-Z9. Highlight uses only the first `question()` keywords (search.py:1495, 1587-1598), so recomputing `question()` + `get_highlight(…, "content_with_weight")` covers its inputs. |
| R-8 | RESOLVED | Both golden families regenerated by their generators, `exact: true`, both tests in §6.2. |
| R-9 | RESOLVED | E8 (sparse-only `TEXT_LEXICAL`) reaches `_query_points_sparse` and kills E-M1. |
| R-10 | PARTIAL | The definition (current tree + five fork blobs + five restored entries) is correct, and `activate()` checks the oracle's own manifest. Materialisation details (ignored files, `bytes`, `dependencies`) are missing (V2-4). |
| R-11 | RESOLVED | 25 distinct ids, all present in `q1e3/cases.json` (checked). |
| R-12.1 | RESOLVED | "unreachable on the Qdrant path from `Dealer.search`". |
| R-12.2 | RESOLVED | §3.6 documents the trigger; the attribution weaknesses are V2-3/V2-5/V2-6. |
| R-12.3 | RESOLVED | Golden generated from `wordnet.synsets(tk)` order directly. |
| R-12.4 | RESOLVED | Explicit `docker run -e PYTHONHASHSEED`, `seed_probe` in the ready frame; see V2-8 for the per-phase detail. |
| R-12.5 | RESOLVED | Both silent degradations listed in §7. |
| R-12.6 | RESOLVED | Line references corrected. |

## Verified clean

- **llm_service.py seam.** `LLMBundle` (llm_service.py:64) already delegates `supports_multimodal` (287-294) and
  `score_multimodal` (297) through `self.mdl`; every retrieval caller builds the reranker as an `LLMBundle`
  (`canonical_query.py:575-577`, `dataset_api_service.py:1701, 2102`, `chunk_api.py:542`). Adding `image_refusal`
  there is the narrowest seam that avoids reaching into `rerank_mdl.mdl`. The vendored file equals production
  byte for byte (`diff -q`).
- **Text-only lab payload matches the transformed production body.** With `image=None`, `_score_multimodal_vllm`
  (rerank_model.py:361-370) emits `{"content":[{"type":"text","text":…}]}`, exactly what removing the image part from
  production's document leaves, at the same index (for candidates with OCR).
- **fq21_normalise.** Every textSearchLeaf `must_not` already carries other required conditions (shapes.go:224-225),
  so removing the clause plus one comma never leaves an empty list; the hybrid shares one `query_filter` across both
  prefetches (qdrant_conn.py:612-628), so "one clause per leaf" is the expected lab shape; production's bodies come
  from the same qdrant-client, so raw-byte equality after removal is achievable. Missing/doubled/different clauses
  stay untouched and fail. The hybrid and dense queries use `with_payload=True` (qdrant_conn.py:590, 637, 657), so
  condition 3's predicate check reads real payloads (no vacuous pass from a field never requested).
- **Seed probe.** `Harness.command()` runs `/lab-python/bin/python -B` (no `-I`), so `PYTHONHASHSEED` from
  `docker run -e` is honoured; `isolate()` (canonical_bootstrap.py:217) clears the environment after start-up only.
- **Oracle faithfulness.** The five target files equal production today (sha256 over the manifest). Across the
  whole manifest, 6 vendored files differ from `/home/jo/rf/ragflow_p1` HEAD (`chunk_api.py`, `document_service.py`,
  `task_executor.py`, `artifact_enrichment.py`, `dataset_structure_merger.py`, `sparse_vector.py`); all are explained by
  production commit `26c8d8013` (inv-172) after the manifest's `source_head` `d0cfeec38`, and none is among the five.
  The oracle is therefore faithful to the pre-fix vendored tree every earlier P2 ran under, which is the harness's
  established production proxy; that pre-existing drift is outside this plan.
- **Markup-only limit.** Stated in §3.2 with the one known point; the once-per-run gate fails on any new id.
- **25-case block** and §6.3 acceptance criteria: every id present; criteria name the new artifacts.

## Tests touched

Plan only; no code or tests changed. The fixes above add or alter: T6 (V2-1), a no-OCR transform test (V2-2), N7
variants (V2-3, V2-6), an aggregation test (V2-7), an oracle materialisation test (V2-4).

## Verdict

**ACCEPT-WITH-FIXES.** The amendments genuinely resolve R-1, R-3, R-4, R-7, R-8, R-9, R-11 and R-12. Before
implementation: correct the no-OCR position claim and the matching transform (V2-1, V2-2), bind and pre-extract the
S16 attribution and define its aggregation (V2-3, V2-6, V2-7), and specify oracle materialisation (V2-4). V2-5 and
V2-8 are wording-level. None of the fixes changes the plan's structure.
