# Phase 8 figure re-describe: cost estimate (2026-12-04)

Read-only. Nothing was spent. Evidence: `output.txt` (aggregates), `openrouter_pricing.txt`, the `p8_*.py` probes.
Production was read with read-only MySQL sessions in `ragflow_test` under `timeout 60`, and with scroll/retrieve on
production Qdrant (`localhost:6333`, no vectors) under `timeout 120`. Only counts, lengths and flags were recorded.

## Result

| Scope (mimo, tenant `18ae692a`) | Figures (low / mid / high) | $ low | $ mid | $ mid + reasoning | $ high |
|---|---|---|---|---|---|
| active, Q-C yes (7 chat documents out) | 52k / 315k / 579k | 27 | 250 | 524 | 1,977 |
| active, Q-C no | 52k / 316k / 581k | 27 | 250 | 524 | 1,982 |
| all (incl. inactive) | 52k / 316k / 581k | 27 | 250 | 525 | 1,984 |
| the 7 chat documents alone (paid again after T3b if Q-C no) | 49 / 301 / 1,479 | 0 | 0 | 1 | 5 |
| qwen, tenant `3d85f46a`, 35 active PDFs | 245 / 1,507 / 1,128 | 0 | 1 | 1 | 2 |

Modifiers on the high column:
- Retries: up to 3 SDK attempts per figure (F5), so up to ×3, about $5,950. Only failed or timed-out attempts
  repeat, so this is a worst case, not an expectation.
- Routing: if OpenRouter routes to PrimaLabs (6× Xiaomi's price), the high case is about $12,000.

**Expectation: a few hundred dollars (mid $250–$525). The range is wide, $27 to about $2,000, because the figure
count is extrapolated from 23 documents.** Q-C and the active/all switch each move the total by less than $5. Q-C is a
content question (stub TOC output for 7 documents), not a cost question.

## What the population is (counted)

- The gate (`vision_sidecar/canonical.py:90-107`) reproduces the census: 7,960 documents, 7,771 active
  (`../ENUMERATION.md:55`).
- **Production has parsed almost none of them.** 7,857 of the 7,960 gated documents are `run 0` with
  `chunk_num 0` and no Qdrant points. Of all 11,241 documents, 244 have points.
  - So Phase 8 is a first parse of about 7,300 PDFs, not a re-describe of stored figures.
  - The stored figure count (the planned "floor") covers 103 documents only.
- **The paid scope today is naive DeepDOC PDFs.** Most of the gated non-PDFs are refused by parser in the lab (book 294, picture 248, naive
  doc/docx/md/txt), so they make no figure call in Phase 8 (`../ENUMERATION.md:56`, `:74-77`).
  - mimo: 7,339 PDFs (7,332 active, 101 GB), of which 7,316 are unparsed.
  - qwen: 37 PDFs (35 active, 0.2 GB). The tenant has no text collection in production.
  - If the parser refusals lift later, the picture documents add about 1 call each (248) and the book PDFs add calls
    at the PDF rate (107 documents, 1.5 GB).
- **The 19 chat documents:** only 7 are DeepDOC and pass the figure gate (257 MB, all unparsed). The other 12 use a
  VLLM layout (7), MinerU (3) or Docling (2). This corrects "all 19 are figure-bearing DeepDOC documents"
  (`../t3_enum/ENUMERATION.md:103`). The 5 extras documents are all DeepDOC, as `../T2_DESIGN.md:162` says.

## Inputs, tagged

| Input | Value | Tag |
|---|---|---|
| Figure filter | `image` points plus `table` points without `<table`. In production, every `table` point is HTML (10,193). Figures are list rows, which give `image` (`rag/nlp/__init__.py:1165-1200`, the same in ragflow_p1). The smoke's described figures were `table`/non-HTML. Production has 0 non-HTML `table` points. | read + counted |
| Sample | 23 parsed gated PDFs: 990 figures. 5 have none. Median 7, mean 43, max 245 per document; 5.75 per MB. | counted |
| Figure count, low / mid / high | 990 measured + unparsed × median 7 / × mean 43 / × 5.75 per MB of unparsed size | low and mid assumed per document; high assumed per MB |
| Image tokens per call | Crop area at zoom 3 over 32-px patches: median 319, mean 520, p95 1,945. The smoke fits this: about 870 per figure. | measured (area); tokenization assumed |
| Prompt tokens | about 700 (`vision_llm_figure_describe_prompt.md`, 2,982 chars). Context prompts: 2 documents with `image_context_size` > 0. | read |
| Output tokens | 150 / 300 / 600. Stored figure text: mean 1,133 chars (about 280 tokens). 18 of the 23 documents logged "Visual model detected" with no error (July 2026); the model at that time was not checked. | read + assumed |
| Reasoning tokens | 0 / 1,000 / 2,000. The figure call sends no `extra_body` and no `max_tokens` (`rag/llm/cv_model.py:451-460`), so the provider's default applies. mimo-v2.6-pro lists `reasoning` as a parameter. OpenRouter bills reasoning as output. | assumed |
| Attempts | 1 expected, 3 at most per figure (F5). The `@timeout(30, 3)` wrapper on `process` (`deepdoc/parser/figure_parser.py:291`) starts the call once and only waits (`common/connection_utils.py:29-60`), so it is not a multiplier. | read |
| Price (2026-12-04T20:20Z, public listing, no key sent) | mimo-v2.6-pro per M tokens: Xiaomi $0.435 in / $0.87 out; DeepInfra $0.387 / $0.783; PrimaLabs $2.64 / $5.28. No per-image price field: images are billed as input tokens. qwen3-vl-235b: $0.21 / $1.90. | read |
| Per call | low $0.00051 (DeepInfra, median image, 150 out); mid $0.00079 (Xiaomi, mean image, 300 out); mid+reasoning $0.00166; high $0.00341 (Xiaomi, p95 image, 2,600 out); PrimaLabs high $0.0207 | computed |

Not scaled from the smoke: the smoke ran qwen on 2 synthetic charts ($0.00081053). Its image token count fits the
area model above. Its total cannot calibrate mimo.

## Sanity ceiling, and why it is weak

- The lab's image key is production's image key. The lab files `image-model-api-key` and `chat-model-api-key` have
  the same hash, and `qa_probe` matched that key to both production image rows (`../t3_enum/t3_probe/output.txt`).
- Lifetime `usage` is $91.70 (credits). `byok_usage` is $304.15, billed by providers on the operator's own keys and
  not in `usage`. Past spend covers the July parses (990 figures) and every other use of the key, chat included, so
  it bounds the cost per figure only loosely (below $0.10).
- **The key has no limit** (`limit: null`).

## Precondition and control

1. **The RC-389 re-vendor comes first** (waiting on RC-417). Of the 990 sampled figures, 281 span more than one
   page. Without the fix, Phase 8 pays for descriptions of wrong crops (`../t3_smoke/README.md`, Finding).
2. **Optional, $0: narrow the count first.** The figure count is the widest input (×11). A stub-mode lab parse of a
   random, size-stratified sample of about 40 production PDFs gives the exact figure-call count (stub requests =
   figure calls). It follows the smoke's stub path, needs no egress and costs nothing. It is a separate unit with
   its own plan, because it reads files from production MinIO.
3. **Control during the run** (`../T3A_DESIGN.md` 3.2 step 4):
   - Stop after the first batch.
   - Read `/key`. Record `usage` **and** `byok_usage`: with BYOK routing, the spend lands outside `usage`.
   - Divide the delta by the batch's figure count (from the stub-free run's chunks), recalibrate this table, then
     continue.
4. **Hard ceiling (operator's choice):** set a credit limit on the key with `include_byok_in_limit: true`, sized
   from the recalibrated figure (for example, mid + 50%). That is the only enforced cap: the fork has no limiter on
   this path (F5).

## Q-C, as asked

Keep the 7 DeepDOC chat documents (not 19) out of Phase 8 until T3b, so their figures are paid once and no stub TOC
or extras content is indexed for them. Cost effect: $0 to $5. Recommended: yes, for the content reason.
