# Vision RAG goal: late interaction over page images (operator, 2026-11-09)

## The target

RAGFlow answers from pages the way the operator's "third librarian" does:

1. **Offline, per page:** the page image is cut into patch embeddings (one vector per patch, jina-embeddings-v4,
   128-d), each patch kept as its own witness. No early collapse to one page vector as the final signal.
2. **Per query:** the question is embedded per token, kept at full resolution.
3. **Late interaction:** each query token finds its single best patch on a page (MaxSim), and the page score is the sum
   of those best matches. Pages rank high when many parts of the question each find a precise home, not when the page
   vaguely resembles the question.
4. **Bounded cost:** a cascade keeps it fast (cheap candidate stage → MaxSim → optional visual cross-encoder on a few
   pages), never the exhaustive "read every mark of every page" path.
5. **Answer:** only then a vision-language model looks at the selected page images together with the question and
   writes the grounded, cited answer.

## Where the lab stands (checked 2026-11-09)

- Storage: every lab `*_vision` collection holds `vision_late` (and `vision_dense`) as Qdrant multivectors with
  `max_sim`; some datasets quantize them, some add a pooled `vision_global` vector.
- Query: `vision_sidecar/vendor/rag/utils/qdrant_conn.py` `_query_points_multivector` runs the cascade (global
  prefetch, default 512 → pooled/dense stage 1 → late MaxSim), `rag/nlp/search.py` the optional jina-reranker-m0
  rerank; the text lane (OCR/text-layer chunks, sparse) is fused alongside.
- Answer: VLM grounding (production TCM: qwen3-vl-235b); `patch_grounding.py` can localise the matched patches.
- visual-rag-toolkit (checked 2026-11-10): `visual_rag` 0.2.0 imports in the lab api and ingestor and in production;
  TCM, Psychology and music carry production's settings (`vision_use_toolkit` true, `vision_pool_strategy` auto,
  `vision_autocrop` true, `vision_search_stages` 2). It autocrops at ingest (`task_executor.py:1541`). It does not
  build the dense stage-1 vector for these datasets: with `vision_pool_strategy` auto, `_auto_pool_strategy`
  (`vision_retrieval_model.py:856-867`) picks toolkit pooling only for ColQwen/ColPali/ColSmol names and returns
  `row_mean` for jina-embeddings-v4, so `:837` takes the built-in row mean whether or not the toolkit imports (same
  code in production).
  **Open check closed (2026-11-27, lab session):** the toolkit was available in lab vision parses. Stored page points
  carry an autocrop box (`vision_frame.crop`; 9105 TCM and 183 music points, e.g. TCM `0001eae7-…`, 1187×1591 →
  [97,3,1113,1582]). That box is written only after the toolkit's `crop_empty` ran (`task_executor.py:1188`, gated by
  `is_toolkit_available()` at `:1541-1544`). On 20 stored points in 5 collections, `vision_dense` equals the row mean
  of `vision_late` exactly (max abs diff 0), and not the toolkit's gaussian pooling (cosine 0.969-0.992), as the auto
  rule says. Toolkit pooling as stage 1 is therefore a comparison candidate (set the strategy explicitly), not today's
  behaviour.
- **First measurement (2026-12-10, `audits/vision_measure_20261210/report.md`; label-free plus captured control,
  no corner gold set yet):**
  - The live cascade keeps Fidelity@20 against exhaustive MaxSim of 0.33 on TCM, 0.31 on music and 0.81 on
    Psychology. Stage-1 survival (by point) is 0.23, 0.25 and 0.76. With exact scans, every (c) top-20 point inside
    stage 1 stays in (b), so the point loss is stage 1 (`vision_candidate_k` 128 over the row-mean `vision_dense`;
    `candidate_k` was not varied).
  - On music's captured labels, (c) recovers 0.43 of confirmed pages against 0.13 for (b) (n=11, a control only).
  - Post-hoc lead source-page hit@20: (c) 0.90 / 0.85 against (b) 0.65 / 0.50 (TCM / music).
  - Mechanism to test: stage 1 ranks region crops above their base rate (pooled top 20: TCM 100 % against a 94 %
    base, music 97 % against 71 %), while exhaustive MaxSim ranks page points above theirs (TCM 49 % against 6 %,
    music 60 % against 29 %).
  - Storage pooling and quantization: none on these three datasets (design census), so "detail loss at storage"
    does not apply to them.
- **Stage-1 comparison (2026-12-10, `audits/vision_measure_20261210/report_stage1.md`; offline on the stored
  vectors, agreement with exhaustive MaxSim, not relevance):**
  - `vision_dense` is up to 32 pooled rows per point (the row mean of contiguous `vision_late` groups), not one
    vector. Stage 1 is MaxSim over those rows. Pages average about 23 tokens per row; TCM's stage-1 set, about 1.3.
  - **E24** (regions re-pooled to about 24 tokens per row, pages unchanged) beats today's stage 1 on TCM and on
    music under the paired rule. Survival goes 0.23 → 0.47 on TCM and 0.25 → 0.81 on music; Fidelity@20 goes 0.33 →
    0.52 and 0.31 → 0.81. On TCM it beats every depth up to 2048; on music it beats depth 512, and depth 1024 beats it. It
    costs regions on Psychology (0.93 → 0.82), the control; on TCM region survival is even per question.
  - **Toolkit gaussian smoothing** (G32) of the stored rows loses to today's stage 1 on all three datasets.
  - **A page-gated stage 1** (P) beats plain depth at its own set size on TCM and music. On TCM that set has a
    median of 1,749 points.
  - Per question, the score gap per query row grows with tokens per row; on music, pages and regions at similar
    tokens per row show close gaps. This is consistent with a ratio mismatch as a score-gap association; it does not
    show that the gap causes the survival loss.
  - Open: relevance (the corner gold set), E24's region cost, and E24's write path (re-pool against an ingest change).

## Open questions this goal must answer (not before the vision fork is complete)

Order (operator, 2026-11-09): first implement the vision fork fully in the lab and clear its bugs and uncertainties
(production bug register, P5 runs, open RC items); then measure against this goal.

- **Stage 1 recall:** the candidate stage compares pooled page vectors (the "first librarian"). How many pages whose
  only match is a small detail does it drop before MaxSim sees them?
- **Detail loss at storage:** doc-side token pooling (`pool_multivector_tokens`) and quantization (scalar/binary) save
  storage but blur exactly the small details; which datasets use which, and at what recall cost?
- **Scores:** vision `/retrieval` similarity is rank-derived, not calibrated; no threshold may rely on it.
- **Answer stage:** provider per-request image caps drop all evidence when exceeded; the lab runs a stub chat model.
- **Proof:** a gold set of "answer in a corner" questions (caption, margin note, one diagram part) with the right pages
  labelled; compare (a) pooled vector only, (b) the live cascade, (c) MaxSim over all pages without stage 1, at live
  depth and live scoring. Baseline to beat: tcm-007 anchor recall 0.5.

## Candidates (operator list 2026-11-09; checked on the web the same day, author-reported numbers)

None changes the target; each would fill an existing slot, chosen at measurement time on the corpus gold set. No
multilingual (ru/de/zh) score was found for any model: our gold set must decide.

| Candidate | Slot | Checked facts | Fit |
|---|---|---|---|
| ColQwen3-family, 320-d: TomoroAI `tomoro-colqwen3-embed-4b`/`-8b`, `athrael-soju/colqwen3.5-4.5B-v3` (Apache-2.0) | page and query encoder | ViDoRe V3 NDCG@10 60.2 / 61.6 / 61.5 against jina-embeddings-v4 57.5 (snapshot 2026-04-20, [model card](https://huggingface.co/athrael-soju/colqwen3.5-4.5B-v3)). Not in the vidore HF org; third-party. | **Best upgrade candidate.** +3-4 points; 320-d is 2.5× our 128-d storage; switching re-encodes about 200k TCM pages (drop and rebuild through the vision-settings path). Loader support for colqwen3/3.5 exists (`vision_retrieval_model.py:529-533`); the exact checkpoints are untested. |
| NVIDIA Nemotron ColEmbed V2 (8B/4B/3B) | encoder | V3 63.4 (8B, rank 1), 61.5 (4B); 4096/2560/3072-d per token ([blog](https://huggingface.co/blog/nvidia/nemotron-colembed-v2), [arXiv 2602.03992](https://arxiv.org/abs/2602.03992)); license unconfirmed. | Top score, but 20-32× our per-token storage: low priority. Loader matches `nemotron-colembed` (`:391`). |
| webAI-ColVec1-4b/9b | encoder | V3 62.2 / 63.0, 640/2560-d; license unconfirmed. | Shortlist if licensed. |
| Argus-Retriever 2B/4B/9B ([arXiv 2606.04300](https://arxiv.org/html/2606.04300v1)) | rerank only | The router conditions the document representation on the query (D(q)); only encoder features are cacheable; 1024-d; V1 92.7 (9B). | **Does not fit the index**: cannot be pre-indexed in Qdrant. At most a heavy reranker over candidates. |
| GLIE ([arXiv 2609.11808](https://arxiv.org/abs/2609.11808)) | first stage / compression | Stores 4 vectors per page; a tiny fitted decoder regenerates the set to rescore the top; ~250× fewer vectors at ~80 % of nDCG@5 (ViDoRe V1); frozen encoder, fitted on ~1,000 cached pages in minutes. | **Worth testing without a re-encode**: fits on cached jina-v4 vectors; candidate for stage 1, not for the final MaxSim. |
| PULSAR ([arXiv 2608.28572](https://arxiv.org/abs/2608.28572), EMNLP 2026 Industry; the "Vista" of the list was not found) | engine pattern | Pooled summaries first, exact MaxSim rescoring; 15× lower median latency, <0.01 NDCG@10 loss on V3. | Same shape as our cascade: confirms it; its pooling is a comparison candidate for stage 1. |
| Light-ColPali ([2506.04997](https://arxiv.org/abs/2506.04997)), HPC-ColPali ([2506.21601](https://arxiv.org/abs/2506.21601)), AGC ([2602.21202](https://arxiv.org/abs/2602.21202)) | stored-vector compression | Light: patch merging, 98 % at 12 % memory; HPC: k-means 1-byte codes + pruning, up to 32× smaller, <2 % loss; AGC: learned centroid merging (training need unconfirmed). | Compression trades away the corner detail: comparison candidates against today's `vision_token_pool` mean_2/mean_4 and int8/binary. |
| EVisRAG / VisRAG 2.0 ([arXiv 2510.09733](https://arxiv.org/abs/2510.09733); "E2E-VisRAG" not found) | answer model | RL-trained VLM answering over several page images. | Generator, not retriever; needs training: out of scope. |
| `colpali-engine` | runtime library | README: "now deprecated", Sentence Transformers v6 `MultiVectorEncoder` recommended ([repo](https://github.com/illuin-tech/colpali)). | We import `colpali_engine` (`:595`): a migration item for the encoder runtime, no retrieval gain by itself. |

Added open questions: encoder choice (320-d ColQwen3 family vs jina-v4, on the gold set, priced by the re-encode);
GLIE as stage 1 on cached vectors.

**Stage-1 candidate (operator's external chat, 2026-11-16, checked against the code the same day):** use a trained
single-vector PAGE embedding as stage 1 instead of a vector pooled from the multi-vectors. Keep MaxSim on the existing
multi-vectors and the text lane unchanged.
- The rest of that proposal is already the lab design (`vision_sidecar/vendor/rag/utils/qdrant_conn.py:303-321`):
  `vision_late`/`vision_dense` are MAX_SIM multivectors with HNSW off (`m=0`), optionally quantized; `vision_global` is
  the one HNSW-indexed (`m=16`) vector per page.
- What differs is stage 1. Today it is pooled from the multi-vectors (toolkit or row mean) rather than trained.
- Lowest-risk test: jina-v4's own single-vector image embedding (2048-d, Matryoshka). It is the same model, so there is
  no new runtime and only the global vector is re-encoded. Score it on the gold set against today's pooled vector,
  under "Stage 1 recall" above.
- A second option is Qwen3-VL-Embedding (Apache-2.0, dense only, `audits/deprecated_colpali_20261116/encoder_candidates.md`).
- The chat's claim of 20-30× more storage concerns the Nemotron ColEmbed models only, and was not verified.
- Not before the vision fork is complete in the lab (order above), and nothing switches in production before the lab
  is production-mature (operator, 2026-11-16).
