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
