## Impact checked

Scope (grounding prompt text audit, W2a, 2026-10-21): read-only. No code changed, no tests run.
Code refs are to the vendored fork `vision_sidecar/vendor` (fork commit d0cfeec38) unless
prefixed `prod:` (`ragflow_test:/ragflow-src`, HEAD 01da3c8fc, 2026-10-21 06:49 UTC). Token
counts I computed use tiktoken cl100k (the fork's `num_tokens_from_string`); provider usage
numbers use the qwen tokenizer, so the two are comparable only approximately.

CodeGraph `callers` for every symbol in the grounding-text path. Only one production caller
exists outside `vision_pipeline.py`: `async_chat` (`api/db/services/dialog_service.py:1157`).
All other callers are unit tests (`test_mixed_evidence_grounding.py`,
`test_dialog_service_prompt_sanitization.py`, `test_group_grounder_specs.py`).

| Symbol (vision_pipeline.py) | Non-test call sites |
|---|---|
| `_multimodal_evidence_summary` :3932 | dialog_service.py:2241 (base), :2516 (per batch), :2639 (single call) |
| `_text_only_chunk_indices` :4660 | dialog_service.py:2257; vision_pipeline.py:4719 (`_text_only_locator_blocks`), :4780 (`_parse_grounded_regions`), :4983 (`_fallback_evidence_blocks`), :5070 (`_index_grounded_evidence`) |
| `_multimodal_locator_text_budget` :2342 | dialog_service.py:2264 |
| `_mixed_locator_token_budgets` :1198 | dialog_service.py:2273 |
| `_multimodal_locator_text_from_source_chunks` :3779 | dialog_service.py:2286 (grounder locator), :2743 (condensed fallback, `cite_by_chunk_index=True`) |
| `_multimodal_supporting_text` :3399 | dialog_service.py:2294 (only when the source-chunk locator is empty) |
| `_text_only_locator_blocks` :4685 | dialog_service.py:2320 (grounder, `region_anchor=True`), :2750 (condensed fallback) |
| `_join_locator_sections_preserving_secondary` :1224 | dialog_service.py:2328, :2333 |
| `_locator_text_for_grounder` :4566 | dialog_service.py:2338 |
| `_has_image_eligible_evidence` :4604 | vision_pipeline.py:3165 (`_build_prompt_image_specs`), :3928 (`_image_eligible_chunk_indices`), :4014 (`_multimodal_evidence_summary`) |
| `text_only_indices` (local) | dialog_service.py:2263, 2275, 2279, 2319, 2558 (batch valid regions), 2726 (single-call valid regions) |

Downstream consumers of the text-only numbering: `_parse_grounded_regions` (:4780 `text_only_k`),
`_fallback_evidence_blocks` (:4983), `_index_grounded_evidence` (:5070, :5110-5111),
`follow_up._EVIDENCE_HEADER_RE` and `EvidenceLedger.from_indexed_evidence` (dialog_service.py:2893),
plus the answer prompt rule S (`rag/prompts/vision_grounded_answer.md:65`) and rule G (:50).
Production `vision_pipeline.py` and `vision_multimodal_grounding.md` are sha256-identical to the
vendor (80d86769…, 95e50d08…). `rag/nlp/search.py` differs (see Q2).

## Headline: the 2026-09-03 baseline was a reranker outage, not normal production behaviour

The production baseline in the hard-facts block (2026-09-03 14:27) ran without the cross-encoder:

- prod log.1:1442 `Post-fusion multimodal rerank failed (… jina-reranker-m0 … Connection refused); falling back to RRF order. Downstream mode selection may differ from rerank-success runs …`
- Fallback order is the RRF fusion with weights 0.25/0.10/0.65 (text/sparse/vision), so the prompt evidence selection was `50 × region` (computed from the `Prompt evidence selection` line), and kb_prompt had 41 vision + 4 vision+text + 2 unlabeled chunks.

Whenever production's cross-encoder worked, it produced the lab's evidence mix and the lab's
grounding token level, before inv-171 (d0cfeec38, 2026-10-08). I tabulated every production
`Grounding route` turn in log and log.1 (rerank outcome, kb_prompt evidence types, per-call used_tokens):

| Production turn (UTC) | Question / case | Rerank | kb_prompt evidence | grounding used_tokens per call |
|---|---|---|---|---|
| 09-03 14:27 | sinusitis_a | **failed → RRF** | vision 41, vision+text 4, None 2 | 12,469-13,861 |
| 09-03 18:47 | "Which Chinese herbal treatment … sinusitis? Include citations" | **failed → RRF** | vision 42, vision+text 3, None 1 | 10,358-15,270 |
| 09-04 11:59 | same question as 18:47 | **CE 250/250** | text 23, page_sparse 9, None 7, vision 5, vision+text 3 | 25,794-30,859 |
| 09-04 13:33 | same | CE | text 22, page_sparse 11, None 9, vision 5, vision+text 3 | 24,309-27,260 |
| 09-04 15:43 | **sinusitis_b** (cases.json create_time 2026-09-04 15:42:56 UTC) | CE | text 22, page_sparse 11, None 9, vision 5, vision+text 3 | up to 28,547 |
| 09-25 17:37 / 18:02 | (TCM) | CE | text 9, vision 20, page_sparse 3, None 5 | 33,962-35,721 |
| 09-26 10:19-12:27 | (TCM) | CE | text 65-67, vision 26 | 14,317-16,566 |

The 09-04 11:59 turn selected `29 × page, 21 × region` units. Lab step1_run2
(worker_stderr.log:111) selected `26 × page, 24 × region`. On the same question, the
18:47 (RRF fallback) → 11:59 (CE) pair moves from vision-only to text-heavy and from about 13k to about 28k
tokens per call. The fork's upstream merge commits are dated 09-03/04, so I do not claim that
no code changed between those two turns. The logs do show the reranker failing on 09-03 and
succeeding on 09-04.

The fork documents why text pages are promoted: F12 in prod `docs/develop/vision_rag_phase1_audit.md:2542-2546`
says pure cross-encoder rerank "over-promote[s] visually-rich pages and demote[s] text-dense
topical pages … herbal-formula text pages". The blend is `blended = blend_alpha * ce_n + (1 - blend_alpha) * rrf_n`
(`rag/nlp/search.py:2229`), with `rerank_blend_alpha` 0.7 set in both dialogs.

## Q1. What text goes into each grounding call

Template: `rag/prompts/vision_multimodal_grounding.md` (10,562 chars, 2,233 cl100k tokens),
with `{{ evidence_summary }}` at :9-10 and `{{ locator_text }}` at :12-13.

**Shared by every batch: `locator_text`.** It is built once (dialog_service.py:2283-2338) and
rendered unchanged into every batch prompt (`locator_text=grounder_locator_text`, :2525) and
into the single-call path (:2648). It has two sections:

1. **Main locator ("navigation hint") section.**
   - `_multimodal_locator_text_from_source_chunks(multimodal_prompt_chunks, source_chunk_payloads, max_matches_per_chunk=1 (2 for extraction), max_tokens=main_locator_budget)` (:2286-2292).
   - It iterates over **all** prompt chunks, not just `image_locator_chunks` (vision_pipeline.py:3830).
   - Source payloads are fetched from the text index for `_multimodal_source_chunk_ids(chunk)` (dialog_service.py:2217-2225). Those ids include the chunk's own `chunk_id`/`id` (vision_pipeline.py:2524-2525), so a text-branch chunk resolves to its own payload.
   - Per block, it uses `_best_locator_excerpt(content, query_terms, max_chars=None)`: the best-matching segment plus neighbours (:1255-1295), trimmed to `max_tokens // len(chunks)`.
   - Headers are `[Page M | locator]`, rewritten to `(navigation hint — page M)` by `_locator_text_for_grounder` (:4566-4581).
   - If this is empty, it falls back to `_multimodal_supporting_text(image_locator_chunks or …)` (dialog_service.py:2293-2298).
2. **Text-only section.**
   - `_text_only_locator_blocks(multimodal_prompt_chunks, max_tokens_per_block=text_only_per_block_tokens, region_anchor=True)` (:2319-2325). Headers are `[Region <chunk_index> | text-only]` (vision_pipeline.py:4735).
   - No `max_chars_per_block` is passed, so `excerpt = content`: **the full chunk text** (:4728), capped only by the per-block token budget.
   - The two sections are joined by `_join_locator_sections_preserving_secondary`, which trims the main section first (:1224-1252; dialog_service.py:2326-2336).

**Per batch: `evidence_summary`.** `_ground_one_batch` re-renders it with `image_specs=specs_b`
(dialog_service.py:2516-2520). With `regions_per_batch=1` it is one `[Region N] image(s) … | Page P | scope=… | source=…`
line (vision_pipeline.py:3976-3993). Text-only chunks are excluded (:3946-3949, :4014).

So in each of the 25 calls, everything except the one-line evidence summary and the 1-2 images is identical.

**What sets the budget (no `llm_setting` key enters it):**

- `vlm_max_tokens = multimodal_mdl.max_length` (dialog_service.py:2212).
- `max_length = model_config["max_tokens"]` (`tenant_llm_service.py:718`), which comes from `tenant_model.extra.max_tokens` (`api/db/joint_services/tenant_model_service.py:597, :668`).
- The grounder is `vision_grounding_id = qwen/qwen3-vl-235b-a22b-instruct@def@OpenAI-API-Compatible`. That row's extra is `{"max_tokens": 262144}` in **both** the lab (`ragflow_go.tenant_model` id 2c389cc2…) and production (tenant 18ae692a…, provider OpenAI-API-Compatible, instance `def`). The tenant's other rows for this model name are 128000 (Tongyi) and 32768 (OpenRouter); the dialog does not select them.
- `_multimodal_locator_text_budget` (vision_pipeline.py:2342-2484):
  - available = max_tokens − base_prompt − 512 − 256 (:2184-2186, :2452-2457)
  - floor = min(available, max(4000, prompt_chunks × 500)) (:2201, :2208, :2237-2245)
  - protected image slots = min(final_limit, image_eligible × 2) × 2000 (:2461, :2469)
  - token_limit = max(floor, available − protected) (:2474)
- `_mixed_locator_token_budgets` gives the text-only section `ceil(budget × text_only / prompt_chunks)` and splits it evenly per block (:1198-1221).
- Lab numbers for this turn (54 prompt chunks, 29 text-only, 25 image-eligible, crops ×2, base prompt ≈ 2.6k):
  - available ≈ 258.8k, floor 27,000, protected 50 × 2000 = 100k, **token_limit ≈ 158.8k**
  - text-only share ≈ 85k (≈ 2.9k per block); main share ≈ 73.5k (≈ 1.36k per chunk)
  - No chunk in this case exceeds about 800 tokens, so **the budget never binds**. It scales with the model's context, not with any vision setting.
- `vision_grounding_max_completion_tokens` (4096) bounds only the output (dialog_service.py:2510-2513).
- These are code-derived values: the fork computes `locator_text_tokens`/`locator_trimmed_by_budget` (:2345-2351) but never logs them.

**Which chunks are eligible:**

- **Text-only section:** every prompt chunk that `_text_only_chunk_indices` (vision_pipeline.py:4660-4682) does not treat as image-backed. Image-backed means `_chunk_has_image` AND (`chunk_is_visual_artifact` [doc_type table/figure/picture/image or `<table`/`<tr` in content, `reference_payload.py:130-145`] OR `vision_scope ∈ {region, page}`), or a GROUP with a panel.
  - So text-branch chunks (`source_branch="text"`, no `vision_scope`) are text-only **even when they carry an `img_id`**. The lab kb_prompt line shows these text chunks with an `image_id` (worker_stderr.log:121).
  - Continuation pull-in successors (no modality/branch) are also text-only.
  - page_sparse and vision chunks (scope page/region + image) are image-backed.
- **Main locator:** all prompt chunks whose source payload is found and page-matched (`_source_chunk_matches_prompt_chunk`, :3768-3776).

**Which list feeds grounding:** `multimodal_prompt_chunks = multimodal_prompt_candidates`
(dialog_service.py:2183-2187), not the token-fitted kb_prompt subset. In the lab that is 54 chunks
(`Multimodal preflight image budget: … prompt_chunks=54`, worker_stderr.log:116), while
kb_prompt kept 47 after dedupe (:120-121).

## Q2. Where the lab's text-branch chunks enter

Pipeline order in `async_chat`:

1. **Retrieval and fusion.** RRF fusion over text / sparse / vision candidates (`rag/nlp/search.py:1183`).
   - Lab: `61 text, 50 sparse, 36 vision; weights=0.25/0.10/0.65` (worker_stderr.log:96).
   - Prod 09-03: `994 text, 50 sparse, 65 vision`. Prod 09-25/26: 41-57 text, 50 sparse, 30 vision.
   - I report these counts without interpreting them.
2. **Post-fusion rerank.** `_rerank_candidates_post_fusion` blends CE and RRF (search.py:2229) with `rerank_blend_alpha=0.7` (dialog llm_setting; default `_default_blend_alpha`, :1905-1916).
   - Lab: `143/143 candidates scored … blend_alpha=0.70` (worker_stderr.log:108).
   - Prod 09-03: rerank failed → RRF order (prod log.1:1442).
   - **This step is the observed switch** between region-only and page-heavy selection (headline table).
3. **Prompt evidence selection.** `_select_prompt_evidence` (dialog_service.py:1760, log at vision_pipeline.py:2067/2130). Lab: 50 units = 26 `page` (text-index chunks) + 24 `region`.
4. **Follow-up enforcement** (dialog_service.py:1772).
5. **Continuation pull-in.** `extend_with_continuation_chunks` (vision_pipeline.py:4181-4266) pulls the next-page successor of a torn chunk from the **text index** (`data_store.search` on `doc_id`, `page_num_int+1`). Called at dialog_service.py:1916.
   - Lab: `appended 9 successor chunk(s)` (worker_stderr.log:113). These are the 9 `modality None` reference chunks: 7 are text-only; 2 are `doc_type=table`, whose image backing I did not verify.
6. **Section groups** (invariant 162). `assemble_section_groups` (dialog_service.py:1927). Lab: walk coverage only (worker_stderr.log:114); I did not see it add chunks.
7. `multimodal_prompt_candidates = prompt_candidates` (:1956) → grounding (Q1).

**Fork changes since 2026-09-03:**

- inv-171 (d0cfeec38, 2026-10-08) attaches text sparse vectors at write time. Production already ran a `50 sparse` branch on 09-03, and it produced text-heavy sets on 09-04 with the reranker up. I did **not** trace whether inv-171's vectors change the fused candidate set for this query. That is not established.
- inv-163 (4274aa7f4, 2026-09-26, "one ranked package feeds kb_prompt and the grounder") and the 2026-09-25/26 navigation and section-group commits (295a82566, f3f9f399c) touch selection. I did not isolate their effect.
- Production search.py vs the vendor: 23 diff hunks, all inv-173..184 fixes (F-Q-4 vision-settings conflict, F-Q-16 visual-graph doc scope, **F-Q-14 query-language tokenisation** `_set_query_language` prod:search.py:824-842/2552, F-R-3 chunk_list, F-Q-10 parent lookup, payload int parsing). None touches RRF weights or the rerank blend. F-Q-14 can change text-branch lexical hits in production.
- All of these are deployed in production. Production HEAD 01da3c8fc is newer than the vendor's d0cfeec38.

## Q3. Text size per call in the lab, and the gap to production

From the lab's final reference for sinusitis_a (step0 rerun, 54 chunks; same chunk count as the
step1_run2 preflight; that run's own chunk contents are not logged), applying the
`_text_only_chunk_indices` predicate:

| Component per call | Size (cl100k) | Source |
|---|---|---|
| Template incl. rules | 2,233 tokens | prompt file |
| Text-only section: 29 blocks (22 `text/text` + 7 pull-in), full content | **57,644 chars ≈ 16,909 tokens** | recomputed |
| Evidence summary (one region) | < 50 tokens | :3976-3993 |
| Main locator excerpts (≤ 54 blocks, best segment each) | not reproducible offline; bounded above by the image-backed content (8,320 tokens) plus text-chunk excerpts | code |
| Images | 1 page + 1 crop, byte-identical to prod | hard facts |

- Provider prompt_tokens per lab call: 25,968-26,992 (paid_responses.txt; spread about 900 tokens, which matches 1 vs 2 images).
- Production per call (used_tokens, including completion): 12,469-13,861. **Gap ≈ 13.0-14.0k tokens per call.**
- The lab's text-only section alone (≈ 16.9k cl100k) is the same order as the gap and is absent in the 09-03 production turn, which had 0-2 text-only chunks: kb_prompt had 2 `None` chunks; all others were region-scope vision.
- Production's entire 09-03 reference was 30,811 chars (≈ 7.7k tokens total). That bounds production's whole locator, while the lab's text-only section alone is 57.6k chars.
- Reconciliation: lab 26.9k − 16.9k text-only ≈ 10k, which ≈ production's about 12.5k minus completion (a few hundred tokens) and minus differences in main-locator content.
- Caveats: tokenizers differ (cl100k vs qwen); main-locator sizes are not logged on either side; production completion tokens per call are not logged. I do not claim the text-only section *equals* the gap.
- Cost multiplier: the shared locator is sent 25 times per turn (`regions_per_batch=1`, `parallel=6`), so about 17k text tokens × 25 ≈ 420k input tokens per turn come from the text-only section alone.

## Q4. Does production today behave like the lab?

**Expected yes, whenever production's reranker is reachable.**

- **Code.** The grounding path is the same: vision_pipeline.py and the grounding prompt are sha256-identical. dialog_service.py differs only in tenant-id ordering (hard facts). search.py differs only in non-fusion fixes (Q2).
- **Settings.** Dialog `llm_setting` is identical in both stores: rerank_blend_alpha 0.7, rrf weights 0.25/0.10/0.65, grounding_topk 25, regions_per_batch 1, parallel 6, vision_topk 30, candidate_k 128, sparse_topk 50, max_completion 4096. The grounder's max_tokens is 262144 in both.
- **Observed production behaviour.** Every production CE-success turn on long TCM questions had text-heavy sets and grounding prompts of 14-36k tokens (headline table: 09-04, 09-20, 09-25, 09-26). Only the 09-03 RRF-fallback turns show the vision-only, about 13k pattern.
- **Unobserved.** Production has logged no grounding turn since 2026-10-05, so the post-inv-171 (10-08) and post-inv-173..184 production state is not observed.

**Read-only production checks (no new turns, since a turn writes conversation rows and spends money):**

1. Re-run my log tabulation (rerank outcome + kb_prompt evidence counter + per-call used_tokens per `Grounding route`) on `ragflow_test:/ragflow-src/logs/ragflow_server.log*` under `timeout 60`. Done here for log.1 + log through 10-05.
2. Confirm the reranker is reachable from production now: look for the most recent `Post-fusion cross-encoder rerank:` vs `rerank failed` line. Only a read; no probe call.
3. Count, read-only in production Qdrant/text index for kb 415b04a6…, the chunks matching the text-only predicate (no `vision_scope`, not a table/figure). That gives the pool the text branch can feed.
4. Limitation: no read-only check can show the locator size directly, because the fork never logs `locator_text_tokens` (dialog_service.py:2346-2351). Only provider usage per call shows it.

## Q5. Candidate control points for "grounding is primarily vision" (no design proposed)

| # | Control point | Where | Readers / callers affected |
|---|---|---|---|
| C1 | Text-only predicate | `_text_only_chunk_indices` vision_pipeline.py:4660 | dialog_service.py:2257 → 2263 (budget), 2275 (split), 2279 (image_locator_chunks), 2319 (section), 2558 / 2726 (valid regions); vision_pipeline.py:4719, 4780 (`text_only_k` in parser), 4983 (batch fallback), 5070 / 5110 (`_index_grounded_evidence`). Changing it renumbers `Text K` everywhere it is read (all callers recompute from the same function). |
| C2 | Whether the text-only section is added to the grounder locator | dialog_service.py:2319-2336 (`_text_only_locator_blocks` :2320) | grounder prompt (all batches); the parser still accepts text-only regions via :2558 / :2726 |
| C3 | Text-only per-block size | :2320-2325 passes no `max_chars_per_block` → full content (vision_pipeline.py:4728) | the text-only section only |
| C4 | Locator token budget | `_multimodal_locator_text_budget` :2342 (driven by model max_tokens, `_MIN_LOCATOR_TOKENS` :2201, `_LOCATOR_TOKENS_PER_SELECTED_CHUNK` :2208); `_mixed_locator_token_budgets` :1198 | dialog_service.py:2264, 2273 only (plus tests) |
| C5 | Main-locator membership | `_multimodal_locator_text_from_source_chunks` called over all prompt chunks at dialog_service.py:2286 (vs `image_locator_chunks` used only by the `_multimodal_supporting_text` fallback :2294) | grounder prompt; the same function is also used by the condensed fallback :2743 with `cite_by_chunk_index` |
| C6 | Which chunks a batch may cite | `valid_regions_b.update(text_only_indices)` :2558; single call :2726 | `_parse_grounded_regions` :4752 (drops regions not in the set, :4795-4797) |
| C7 | Grounding candidate set | `multimodal_prompt_chunks = multimodal_prompt_candidates` :2183-2187, built at :1760 (`_select_prompt_evidence`), :1772, :1916 (`extend_with_continuation_chunks`), :1927 (`assemble_section_groups`), :1956 | also feeds kb_prompt / text answer path, citations, reference payload |
| C8 | Rerank blend / RRF weights | search.py:2229, `_default_blend_alpha` :1905; dialog `rerank_blend_alpha`, `vision_rrf_weights` | all retrieval consumers, not only grounding |
| C9 | Prompt contracts | grounding prompt rule 2 (:17), rule 19 (:47), rule 20 (:48-52); answer prompt rules G (:50) and S (:65); invariant entry prod `docs/develop/vision_rag_rebase_prompt.md:1278` ("MUST stay in lockstep") | parser regex `_GROUNDED_REGION_HEADER_RE` :4744, `follow_up._EVIDENCE_HEADER_RE`, `EvidenceLedger.from_indexed_evidence`, frontend `Text N` chips (prod rebase prompt :1279) |

## Q6. Why the text is there, and what depends on it

**Declared role of each text part (fork's own words):**

- **Main locator, the navigation aid.**
  - Prompt rule 2: "Use the locator text only to find the relevant place in the images. If the locator text disagrees with the image, trust the image." (vision_multimodal_grounding.md:17)
  - Rule 19: `(navigation hint — page N)` is "a pointer to the labeled page in the images" (:47).
  - Rule 10 prefers blocks matching "the user question and locator text" (:32). Rule 8a uses the locator text for identifier verification (:28).
  - `_locator_text_for_grounder` turns headers into prose so the model does not echo them (vision_pipeline.py:4566-4581).
  - Budget comments: "reserve locator guidance so the grounder does not operate blind" (:2471). The per-chunk reservation exists "to tell Stage 1 why it was retrieved, especially when linked continuation pages carry details without repeating the user's exact terms" (:2203-2208). F3/P7 docstrings (:2351-2393) describe locator starvation as the defect they fixed.
- **Text-only section, evidence in its own right.**
  - Prompt rule 20: "excerpts from documents that have no page image attached (reflowable formats such as EPUB, HTML, plain text, or Markdown). For these blocks the text excerpt itself IS the source of truth … the locator content is not a navigation aid but the evidence directly." (:48)
  - Code comment (dialog_service.py:2300-2318, "Fix B, mixed-evidence grounding, 2026-05-19"): without this section such chunks "would only flow into Stage 2 `knowledges` with no identifier discipline and no EvidenceLedger record".
  - Invariant text in prod `vision_rag_rebase_prompt.md:1278` pins the lockstep of `_text_only_locator_blocks`, `_mixed_locator_token_budgets`, `_join_locator_sections_preserving_secondary`, `_index_grounded_evidence`, `_EVIDENCE_HEADER_RE`, prompt rule 20 and answer rule S.
- **Evidence summary, region numbering.** `[Region <chunk_index>]` anchors that the grounder echoes, "so a miscounted position can never mis-target a citation" (vision_pipeline.py:3970-3975; Slice 1, commits 16c75856b/51dda5f47/c2cf04307, 2026-06-21/22).

**Facts that conflict with the declared premise:**

- Rule 20 and commit 550ebb3fe ("text-only ingested docs never carry vision_scope", invariant #81) assume text-only means no page image. The lab's 22 `text/text` chunks are text-index chunks of PDFs in a vision KB and carry an `img_id` (worker_stderr.log:121). They are classified text-only only because they lack `vision_scope` and a visual doc_type (vision_pipeline.py:4668-4682).
- The prompt names both `[Text K | text-only]` (rule 20 opening sentence, :48) and `[Region <region> | text-only]` (:49). The code emits only `[Region N | text-only]` (`region_anchor=True`, :2324 → :4735), and the parser regex accepts only `[Region N …]` (:4744-4749).
- Main-locator blocks for text-only chunks (C5) produce `(navigation hint — page N)` for pages whose image is in no batch, since text-only chunks have no image specs (:3165). This is code-derived and was not observed at runtime.
- In batched mode every one of the 25 batches receives every text-only block and may cite it (`valid_regions_b.update(text_only_indices)`, :2558). Batch results are concatenated without dedupe (:2585-2595). I did not check whether duplicate text-only evidence occurred in the lab run, because the output is not logged.

**What breaks or degrades if text-branch chunks were removed from the grounding prompt (code facts):**

- The Stage-2 grounded answer receives only `grounded_evidence` (+ `domain_context`, a domain-label string: vision_pipeline.py:945-950) via `_render_grounded` (dialog_service.py:2930-2938).
- In the batched path a text-only chunk reaches `indexed_evidence` only if a grounder batch cites its `[Region N | text-only]` block (:2558 → `_parse_grounded_regions` :4752, header `[Evidence N, Text K …]` :4796-4797).
- The batch fallback `_fallback_evidence_blocks` covers only that batch's image chunk indices (`batch_chunk_indices`, :2557, :2566).
- So without the text-only section, text-only chunks would not enter the EvidenceLedger (:2893), could not be cited `[ID:N]` in the grounded answer (answer rule G :50, S :65), and would not count toward `multimodal_evidence_indices` (:2896-2900).
- Unaffected:
  - The condensed fallback (grounding produced nothing) rebuilds its own citeable text from `_multimodal_locator_text_from_source_chunks(..., cite_by_chunk_index=True)` and `_text_only_locator_blocks(..., cite_by_chunk_index=True)` (:2731-2756). It does not read the grounder locator.
  - The `Text K` numbering (`_text_only_chunk_indices` callers :4780, :4983, :5070) is recomputed from the prompt chunks and stays consistent, as long as C1 itself is unchanged.
- Changing C1 instead (reclassifying `img_id`-bearing text chunks as image-backed) would route them into `_build_prompt_image_specs` via `_has_image_eligible_evidence` only if that predicate also changed. The two are kept in lockstep by design (550ebb3fe; docstring :4604-4630, phantom-hash risk for docs without stored images).

## Evidence files

- Lab: `w2a/paid/step1_run2/worker_stderr.log` (lines 96, 108, 111, 113-116, 120-155), `paid_responses.txt`; `w2a/step0/rerun_sendmsg/step0_records.txt` (turn sinusitis_a).
- Production (read-only): `ragflow_test:/ragflow-src/logs/ragflow_server.log.1` (09-03 lines 1430-1530; 09-04 2499-2700) and `ragflow_server.log`; `rf-mysql-1` `rag_flow.dialog` / `tenant_model*` SELECTs (no key columns); `/home/jo/rf/ragflow_p1` git log and docs.
- Lab DB (read-only): `ragflow-go-stack-mysql-go-1` `ragflow_go.dialog`, `tenant_model`.

