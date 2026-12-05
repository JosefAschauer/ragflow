# Phase 8 figure re-describe: cost estimate (2026-12-04)

Read-only. Nothing was spent. Evidence: `output.txt` (aggregates), `openrouter_pricing.txt`, the `p8_*.py` probes.
Production was read with read-only MySQL sessions in `ragflow_test` under `timeout 60`, and with scroll/retrieve on
production Qdrant (`localhost:6333`, no vectors) under `timeout 120`. Only counts, lengths and flags were recorded.

## The scope question comes first

`../ENUMERATION.md:299-301` and `:329-332` framed Phase 8 as re-describing the figures that production stores for up
to about 7,800 active documents. **Production stores figures for almost none of them.**
- 7,857 of the 7,960 gated documents have no chunks, no Qdrant points and no `task` rows. 7,353 were never started;
  504 were started once and reset (progress 0, empty message).
- 7,744 of them were uploaded in 2026-02. Of all 11,241 production documents, 244 have points.

Phase 8 in the ledger is a fresh-deployment rehearsal and cutover with no data migration
(`../../../go_migration_execution.md:3008-3009`). No document says which document set it ingests. The operator's
"I assume yes" answered a re-describe of stored figures. Ingesting the unparsed PDFs is a different and much larger
scope, so it needs its own answer:
- **(a)** Only what production has parsed: 23 gated PDFs, 977 figures, about $1.
- **(b)** Every gated PDF, which is a first parse of about 7,300 PDFs (101 GB): the rows below.

**Operator decision (2026-12-04): (a), "Just the 23".** Phase 8's figure re-describe covers the 23 gated PDFs that
production has parsed: 977 figures, about $1 (high $3.3; $10 with ×3 attempts; $20 if routed to PrimaLabs).
- Q-C seemed moot: none of the 7 DeepDOC chat documents is among the 23 (superseded by the amendment below).
- The (b) rows stay below as the record of what was not chosen.
- **Amended (operator, same day): add the 7 DeepDOC chat documents, 30 in total.** The list is `scope_30_docs.txt`.
  The 7 are unparsed in production (257 MB), so for them Phase 8 is a first parse, not a re-describe. Their
  figures are estimated, not measured: 146 / 297 / 2,198. Scope total: about 1,274 figures (mid), $1.0 mid,
  $2.1 mid + reasoning, $10.8 high (the row "the 7 chat documents alone" added to row (a)).
  - This answers Q-C "no": the 7 are not held back until T3b. If they are parsed before T3b serves their chat
    slot, they index stub TOC/extras content, and the T3b re-parse pays their figures again (mid $0.2, high $7.5).
  - Chat model per document (read-only probe `p8_chat_model_probe.py`, 2026-12-04; document `llm_id`, else the
    tenant's, `../T2_DESIGN.md` 2.2):
    - 5 resolve to the tenant default mimo on OpenRouter: `16384fe6`, `f9853a3a`, `fa0fb408`, `fb56af06` (TOC and
      keywords), `fa7dbe26` (TOC only). All in dataset `cf42e596`, no document or dataset `llm_id`.
    - 2 resolve to production VLLM `Qwen/Qwen3-VL-8B-Instruct-FP8___VLLM@default@VLLM`, which the lab cannot reach:
      `2522c93e` (extras only) and `4a23c242` (TOC only; its dataset `bacba444` names the same model).
    - So at most the 5 mimo documents can get a real TOC or extras before T3b; the 2 VLLM documents get none until
      P-DEPLOY's production-VLLM decision.
  - **Reversed (operator, 2026-12-05): Q-C "yes".** The 7 stay in scope, but are parsed only after T3b serves their
    chat slot (the 2 VLLM documents also wait for P-DEPLOY), so their figures are paid once. The paid run after the
    re-vendor covers the 23: 977 figures, $0.8 mid, $3.3 high.
- Still required: the RC-389 re-vendor first (281 of the 977 figures span more than one page), and the paid run's
  own OK under Q-E. This decision sets scope only.

## Result

Figures for unparsed documents are extrapolated from the 23 parsed ones. Low and high are the bootstrap 90% bounds
of the per-document and per-MB rates. Mid is the per-document mean. Dollars are central case per column.

| Scope (mimo, tenant `18ae692a`) | Figures (low / mid / high) | $ low | $ mid | $ mid + reasoning | $ high |
|---|---|---|---|---|---|
| (a) only what production has parsed (23 PDFs) | 977 measured | 0.5 | 0.8 | 1.6 | 3.3 |
| (b) active, Q-C yes (7 chat documents out) | 154k / 311k / 861k | 81 | 252 | 523 | 2,951 |
| (b) active, Q-C no | 154k / 311k / 863k | 81 | 252 | 523 | 2,959 |
| (b) all (incl. inactive) | 154k / 312k / 864k | 81 | 252 | 524 | 2,961 |
| the 7 chat documents alone (paid again after T3b if Q-C no) | 146 / 297 / 2,198 | 0.1 | 0.2 | 0.5 | 7.5 |
| qwen, tenant `3d85f46a`, 35 active PDFs | 732 / 1,487 / 2,362 | 0.4 | 1.2 | 1.2 | 4.0 |

Modifiers on the high column of (b):
- Retries: up to 3 SDK attempts per figure (F5), so up to ×3, about $8,900. Only failed or timed-out attempts
  repeat, so this is a worst case, not an expectation.
- Routing: if OpenRouter routes to PrimaLabs (6× Xiaomi's price), the high case is about $18,000.

**Central case for (b): $250–$525. Range: $81 to about $3,000 at listed prices.** The figure count is the widest
input (×5.6 between bounds), and the 23 documents are the ones production happened to parse, not a random sample.
Q-C and the active/all switch each move the total by less than $10. Q-C is a content question (stub TOC output for
7 documents), not a cost question.

## Population (counted)

- The gate (`vision_sidecar/canonical.py:90-107`) reproduces the census: 7,960 documents, 7,771 active
  (`../ENUMERATION.md:55`).
- **The paid scope today is naive DeepDOC PDFs.** The other gated documents are refused by parser in the lab
  (book 294, picture 248, naive doc/docx/md/txt), so they make no figure call in Phase 8 (`../ENUMERATION.md:56`,
  `:74-77`).
  - mimo: 7,339 PDFs (7,332 active, 101 GB), of which 7,316 are unparsed.
  - qwen: 37 PDFs (35 active, 0.2 GB). The tenant has no text collection in production.
  - If the parser refusals lift later, the picture documents add about 1 call each (248) and the book PDFs add calls
    at the PDF rate (107 documents, 1.5 GB).
- **The 19 chat documents:** only 7 are DeepDOC and pass the figure gate (257 MB, none parsed). The other 12 use a
  VLLM layout (7), MinerU (3) or Docling (2). This corrects "all 19 are figure-bearing DeepDOC documents"
  (`../t3_enum/ENUMERATION.md:103`). The 5 extras documents are all DeepDOC, as `../T2_DESIGN.md:162` says.

## Inputs, tagged

| Input | Value | Tag |
|---|---|---|
| Figure filter | `image` points plus `table` points without `<table`, deduped on (`doc_id`, `position_int`): 990 points, 977 figures. Every production `table` point is HTML (10,193). Before ragflow_p1 `b27623a0c` (2026-08-19), a string row without `<tr>` was tagged `image`; today list rows give `image` and strings give `table` (`rag/nlp/__init__.py:1165-1200`). | read + counted |
| Sample | 23 parsed gated PDFs, not random. 977 figures; 5 have none. Per document: median 7, mean 42.5 (bootstrap 90%: 20.9 to 67.5), max 245. Per MB: 5.68 (3.97 to 8.55). | counted |
| Image tokens per call | Crop area at zoom 3 over 32-px patches, PDF figures only: median 360, mean 561, p95 1,981. | area measured; tokenization assumed (mimo's is unknown) |
| Prompt tokens | about 700 (`vision_llm_figure_describe_prompt.md`, 2,982 chars). 2 documents set `image_context_size` > 0. | read |
| Output tokens | 150 / 300 / 600. Stored figure text: mean 1,133 chars (about 280 tokens). 18 of the 23 documents logged "Visual model detected" with no error (July 2026, before `b27623a0c`), so those `image` points are VLM descriptions. The model in use then was not checked. | read + assumed |
| Reasoning tokens | 0 / 1,000 / 2,000. The figure call sends no `extra_body` and no `max_tokens` (`rag/llm/cv_model.py:451-460`), so the provider's default applies. mimo-v2.6-pro lists `reasoning` as a parameter. OpenRouter bills reasoning as output. | assumed |
| Attempts | 1 expected, 3 at most per figure (F5). The `@timeout(30, 3)` wrapper on `process` (`deepdoc/parser/figure_parser.py:291`) starts the call once and only waits (`common/connection_utils.py:29-60`), so it is not a multiplier. | read |
| Price (2026-12-04T20:20Z, public listing, no key sent) | mimo-v2.6-pro per M tokens: Xiaomi $0.435 in / $0.87 out; DeepInfra $0.387 / $0.783; PrimaLabs $2.64 / $5.28. No per-image price field: images are billed as input tokens. qwen3-vl-235b: $0.21 / $1.90. | read |
| Per call | low $0.00053 (DeepInfra, median image, 150 out); mid $0.00081 (Xiaomi, mean image, 300 out); mid+reasoning $0.00168; high $0.00343 (Xiaomi, p95 image, 2,600 out); PrimaLabs high $0.0208 | computed |
| Smoke fit | The same model on the smoke's 2 figures at qwen's price predicts $0.00101 against $0.00081 billed (ratio 1.24). It over-predicts, on a different model and synthetic charts. | computed |

## Sanity ceiling, and why it is weak

- The lab's image key is production's image key. The lab files `image-model-api-key` and `chat-model-api-key` have
  the same hash, and `qa_probe` matched that key to both production image rows (`../t3_enum/t3_probe/output.txt`).
- Lifetime `usage` is $91.70 (credits). `byok_usage` is $304.15, billed by providers on the operator's own keys and
  not in `usage`. Past spend covers the July parses (977 figures) and every other use of the key, chat included, so
  it bounds the cost per figure only loosely (below $0.10).
- **The key has no limit** (`limit: null`).

## Precondition and control

1. **The RC-389 re-vendor comes first** (waiting on RC-417). Of the 977 sampled figures, 281 points span more than
   one page. Without the fix, Phase 8 pays for descriptions of wrong crops (`../t3_smoke/README.md`, Finding).
2. **Optional, $0: narrow the count first.** A stub-mode lab parse of a random, size-stratified sample of about 40
   unparsed production PDFs gives the exact figure-call count (stub requests = figure calls). It needs no egress and
   costs nothing. It is a separate unit with its own plan, because it reads files from production MinIO.
3. **Control during the run** (`../T3A_DESIGN.md` 3.2 step 4):
   - Stop after the first batch.
   - Read `/key`. Record `usage` **and** `byok_usage`: with BYOK routing, the spend lands outside `usage`.
   - Production shares this key, so its own traffic is in the delta. Over a multi-day run that makes the delta an
     upper bound.
   - Divide the delta by the batch's figure count, recalibrate this table, then continue.
4. **Hard ceiling (operator's choice).**
   - A credit limit with `include_byok_in_limit: true` is the only enforced cap: the fork has no limiter on this
     path (F5).
   - A limit on the shared key also stops production's image and chat calls when it is reached.
   - Better: a dedicated Phase 8 key with its own limit (for example, mid + 50%). It also gives a clean `/key` delta.

## Q-C, as asked

Keep the 7 DeepDOC chat documents (not 19) out of Phase 8 until T3b, so their figures are paid once and no stub TOC
or extras content is indexed for them. Cost effect: under $10. Recommended: yes, for the content reason. It matters
only under scope (b): none of the 7 is parsed in production today.

## Not verified

- mimo's image tokenization (the 32-px patch is assumed), its reasoning default, and OpenRouter's routing for this
  key.
- Whether the 23 parsed documents represent the 7,316 unparsed ones (the bootstrap covers sampling noise, not
  selection bias).
- Which image model wrote the stored July descriptions.
